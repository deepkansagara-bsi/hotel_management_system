import logging
import secrets
import time
from datetime import datetime, timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from .hotel_channel_adapter import ADAPTERS, render_ical, to_date

_logger = logging.getLogger(__name__)

SITES = [
    ('booking_com', 'Booking.com'), ('agoda', 'Agoda'), ('makemytrip', 'MakeMyTrip'), ('goibibo', 'Goibibo'),
    ('expedia', 'Expedia'), ('airbnb', 'Airbnb'), ('other', 'Other site'),
]
MANAGER = 'hotel_base.group_hotel_manager'
SOLD_STATES = ('confirmed', 'checked_in', 'checked_out')
HOLDING_STATES = ('draft', 'confirmed', 'checked_in')
MAX_DAYS = 730
LOG_KEEP_DAYS = 90
SYNC_BUDGET = 90  # seconds for one run of the sync cron; sites left over wait for the next run


def _new_token():
    return secrets.token_urlsafe(32)


class HotelChannel(models.Model):
    _name = 'hotel.channel'
    _description = 'Booking Site'
    _inherit = ['mail.thread']
    _order = 'sequence, name'

    name = fields.Char(required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    site = fields.Selection(SITES, required=True, default='other', tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one(
        'res.users', string="Responsible", default=lambda self: self.env.user, tracking=True,
        help="Gets a to-do when a reservation of this site cannot be placed.")
    state = fields.Selection([('draft', 'Setting up'), ('live', 'Live'), ('paused', 'Paused')],
                             default='draft', required=True, tracking=True)
    adapter = fields.Selection(
        selection=lambda self: [(code, adapter.name) for code, adapter in ADAPTERS.items()],
        string="Connection", default='manual', required=True)
    commission_percent = fields.Float(string="Commission (%)", tracking=True, help="Share of the room price the site keeps.")
    pricelist_id = fields.Many2one(
        'product.pricelist', string="Rate Plan Sold", domain=[('hotel_is_rate_plan', '=', True)], tracking=True,
        help="Prices published to the site and used for its bookings. Empty: the room types' own night price.")
    horizon_days = fields.Integer(string="Days Published", default=365, help="How far ahead the feeds reach.")
    room_line_ids = fields.One2many('hotel.channel.room', 'channel_id', string="Rooms Sold", copy=True)
    reservation_ids = fields.One2many('hotel.channel.reservation', 'channel_id')
    log_ids = fields.One2many('hotel.channel.log', 'channel_id')
    feed_token = fields.Char(groups=MANAGER, copy=False, readonly=True, default=lambda self: _new_token())
    api_token = fields.Char(string="API Key", groups=MANAGER, copy=False, readonly=True, default=lambda self: _new_token())
    ari_url = fields.Char(string="Availability and Rates (JSON)", compute='_compute_urls', groups=MANAGER)
    api_url = fields.Char(string="Reservation API", compute='_compute_urls', groups=MANAGER)
    calendar_links = fields.Html(string="Calendars", compute='_compute_urls', groups=MANAGER, sanitize=False)
    last_sync_date = fields.Datetime(string="Last Sync", readonly=True, copy=False)
    last_feed_date = fields.Datetime(string="Feeds Last Read", readonly=True, copy=False)
    last_error = fields.Char(readonly=True, copy=False)
    booking_count = fields.Integer(compute='_compute_figures')
    revenue = fields.Monetary(string="Room Revenue", compute='_compute_figures', help="Room price of the stays sold, before tax.")
    commission_amount = fields.Monetary(string="Commission", compute='_compute_figures')
    revenue_net = fields.Monetary(string="Revenue after Commission", compute='_compute_figures')
    overbooked_count = fields.Integer(compute='_compute_figures')
    attention_count = fields.Integer(compute='_compute_figures')

    _commission_range = models.Constraint(
        'CHECK(commission_percent >= 0 AND commission_percent <= 100)', "Commission is a percentage from 0 to 100.")

    def _compute_urls(self):
        for channel in self:
            base = f"{channel.get_base_url()}/hotel/channel"
            feeds = f"{base}/{channel.feed_token}"
            channel.ari_url = f"{feeds}/ari.json"
            channel.api_url = f"{base}/reservations"
            rows = Markup().join(
                Markup('<div class="o_hms_feed_row"><a href="%s" target="_blank">%s</a><span>%s</span></div>') % (
                    f"{feeds}/type/{line.room_type_id.id}.ics", line.room_type_id.name,
                    Markup(' ').join(Markup('<a href="%s" target="_blank">%s</a>') % (f"{feeds}/room/{room.id}.ics", room.name)
                                     for room in line.room_type_id.room_ids))
                for line in channel.room_line_ids if line.room_type_id)
            channel.calendar_links = Markup('<div class="o_hms_feeds">%s</div>') % rows if rows else False

    def _compute_figures(self):
        lines = self.env['hotel.booking.line'].search(
            [('booking_id.channel_id', 'in', self.ids), ('state', 'in', SOLD_STATES)])
        counts = dict(self.env['hotel.channel.reservation']._read_group(
            [('channel_id', 'in', self.ids), ('state', 'in', ('overbooked', 'error'))], ['channel_id'], ['__count']))
        overbooked = dict(self.env['hotel.channel.reservation']._read_group(
            [('channel_id', 'in', self.ids), ('state', '=', 'overbooked')], ['channel_id'], ['__count']))
        for channel in self:
            sold = lines.filtered(lambda line: line.booking_id.channel_id == channel)
            channel.booking_count = len(sold.booking_id)
            channel.revenue = sum(sold.mapped('price_total'))
            channel.commission_amount = channel.currency_id.round(channel.revenue * channel.commission_percent / 100)
            channel.revenue_net = channel.revenue - channel.commission_amount
            channel.overbooked_count = overbooked.get(channel, 0)
            channel.attention_count = counts.get(channel, 0)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_go_live(self):
        if empty := self.filtered(lambda channel: not channel.room_line_ids):
            raise UserError(self.env._("Choose the room types %(site)s may sell first.", site=empty[0].name))
        self.state = 'live'

    def action_pause(self):
        """Stop selling: the feeds show every night as closed until the channel is live again."""
        self.state = 'paused'

    def action_renew_feed_token(self):
        self.feed_token = _new_token()
        self.message_post(body=self.env._(
            "New feed addresses: give them to the site again. The old addresses no longer work."))

    def action_renew_api_token(self):
        self.api_token = _new_token()
        self.message_post(body=self.env._("New API key: the old key no longer works."))

    def action_sync(self):
        """Pull reservations through the channel's connection (and push availability if it can)."""
        self.ensure_one()
        if not self.room_line_ids.filtered('ical_url') and self.adapter == 'manual':
            raise UserError(self.env._(
                "Nothing to pull: no iCal address of the site is set in Rooms Sold. Reservations of %(site)s "
                "arrive by the reservation API or are entered by hand.", site=self.name))
        # The site may be slow: the cron does the network calls, never the user's request.
        self.env.ref('hotel_base.ir_cron_hotel_channel_sync').sudo()._trigger()
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'info', 'title': self.name,
            'message': self.env._("The sync runs in the background. Its result appears in the sync log in a minute."),
        }}

    def action_view_reservations(self):
        return self.reservation_ids._get_records_action(
            name=self.env._("Reservations from %s", self.name), domain=[('channel_id', '=', self.id)],
            context={'default_channel_id': self.id})

    def action_view_bookings(self):
        bookings = self.env['hotel.booking'].search([('channel_id', '=', self.id)])
        return bookings._get_records_action(name=self.env._("Bookings from %s", self.name),
                                            domain=[('channel_id', '=', self.id)], context={'create': False})

    # ------------------------------------------------------------------
    # Inventory: what the hotel has free, and what this site may sell
    # ------------------------------------------------------------------
    def _hotel_env(self):
        """The channel as the system sees it, in the hotel's company and timezone (feeds and imports)."""
        return self.sudo().with_company(self.company_id).with_context(
            tz=self.company_id.partner_id.tz or self.env.user.tz or 'UTC')

    def _hotel_nights(self, start=None, days=None):
        start = to_date(start) if start else fields.Date.context_today(self)
        return [start + timedelta(days=offset) for offset in range(min(days or self.horizon_days or 1, MAX_DAYS))]

    def _hotel_occupancy(self, nights):
        """({(room type id, night): rooms free}, {night: busy room ids}) for the channel's room types."""
        self.ensure_one()
        Line = self.env['hotel.booking.line']
        company = self.company_id
        windows = {night: (Line._hotel_datetime(night, company.hotel_checkin_time),
                           Line._hotel_datetime(night + timedelta(days=1), company.hotel_checkout_time)) for night in nights}
        start, end = windows[nights[0]][0], windows[nights[-1]][1]
        busy = {night: set() for night in nights}
        unassigned = {}
        for line in Line._search_overlapping(start, end):
            first = Line._hotel_local_date(line.check_in) - timedelta(days=1)
            for offset in range((Line._hotel_local_date(line.check_out) - first).days + 1):
                night = first + timedelta(days=offset)
                if night in windows and line._overlaps(*windows[night]):
                    if line.room_id:
                        busy[night].add(line.room_id.id)
                    else:
                        unassigned[line.room_type_id.id, night] = unassigned.get((line.room_type_id.id, night), 0) + 1
        for block in self.env['hotel.room']._search_overlapping_blocks(start, end):
            for night, (night_start, night_end) in windows.items():
                if block.date_from < night_end and block.date_to > night_start:
                    busy[night].add(block.room_id.id)
        free = {
            (room_type.id, night): len(set(room_type.room_ids.ids) - busy[night]) - unassigned.get((room_type.id, night), 0)
            for room_type in self.room_line_ids.room_type_id for night in nights
        }
        return free, busy

    def _hotel_sold_here(self, nights):
        """{(room type id, night): rooms of this site's bookings that hold the night}, for allotments."""
        Line = self.env['hotel.booking.line']
        sold = {}
        for line in Line.search([('booking_id.channel_id', '=', self.id), ('state', 'in', HOLDING_STATES),
                                 ('check_out', '>', Line._hotel_datetime(nights[0], 0)),
                                 ('check_in', '<', Line._hotel_datetime(nights[-1] + timedelta(days=1), 0))]):
            for night in nights:
                if Line._hotel_local_date(line.check_in) <= night < Line._hotel_local_date(line.check_out):
                    sold[line.room_type_id.id, night] = sold.get((line.room_type_id.id, night), 0) + 1
        return sold

    def _hotel_availability(self, nights, occupancy=None):
        """{(room type id, night): rooms this site may sell}, after its hold-back or allotment rules."""
        self.ensure_one()
        free, _busy = occupancy or self._hotel_occupancy(nights)
        sold = self._hotel_sold_here(nights) if 'allotment' in self.room_line_ids.mapped('rule') else {}
        result = {}
        for line in self.room_line_ids:
            for night in nights:
                key = (line.room_type_id.id, night)
                count = {
                    'hold_back': free[key] - line.rule_rooms,
                    'allotment': min(free[key], line.rule_rooms - sold.get(key, 0)),
                }.get(line.rule, free[key])
                result[key] = max(count, 0) if self.state != 'paused' else 0
        return result

    def _hotel_stay_rules(self, room_type, night):
        """Stay rules published for a night. Hook: rate rules (minimum stay, closed to arrival) extend it."""
        return {'min_stay': 1, 'closed_to_arrival': False, 'closed_to_departure': False}

    def _hotel_ari(self, start=None, days=None):
        """Availability, rates and stay rules per room type and night, as published to the site."""
        self.ensure_one()
        nights = self._hotel_nights(start, days)
        available = self._hotel_availability(nights)
        company = self.company_id
        pricelist = self.pricelist_id

        def rate(product, night):
            price = pricelist._get_product_price(product, 1.0, date=night) if pricelist else product.lst_price
            return company.currency_id.round(price)
        return {
            'hotel': company.name,
            'channel': self.name,
            'status': self.state,
            'currency': company.currency_id.name,
            'rate_plan': pricelist.name or self.env._("Standard"),
            'rates_include_tax': False,
            'generated': fields.Datetime.now().isoformat() + 'Z',
            'room_types': [{
                'code': line.site_room_code or line.room_type_id.code or str(line.room_type_id.id),
                'name': line.room_type_id.name,
                'max_adults': line.room_type_id.max_adults,
                'max_children': line.room_type_id.max_children,
                'days': [{
                    'date': night.isoformat(),
                    'available': available[line.room_type_id.id, night],
                    'rate': rate(line.room_type_id.product_id, night),
                    **self._hotel_stay_rules(line.room_type_id, night),
                } for night in nights],
            } for line in self.room_line_ids],
        }

    def _hotel_ical(self, room=None, room_type=None):
        """iCal of the nights closed to this site, for one room (taken, or its type sold out) or one room type."""
        self.ensure_one()
        room_type = room_type or room.room_type_id
        if room_type not in self.room_line_ids.room_type_id:
            return None
        nights = self._hotel_nights()
        occupancy = self._hotel_occupancy(nights)
        available = self._hotel_availability(nights, occupancy)
        closed = [night for night in nights
                  if not available[room_type.id, night] or (room and room.id in occupancy[1][night])]
        name = f"{self.company_id.name} - {room.name if room else room_type.name}"
        uid = f"hotel-{self.id}-{'room' if room else 'type'}-{(room or room_type).id}"
        return render_ical(name, uid, closed, fields.Datetime.now())

    def _hotel_feed_read(self):
        """Note when the site last read a feed (at most every ten minutes, to spare the database)."""
        now = fields.Datetime.now()
        if not self.last_feed_date or now - self.last_feed_date > timedelta(minutes=10):
            self.last_feed_date = now

    # ------------------------------------------------------------------
    # Reservations in
    # ------------------------------------------------------------------
    def _hotel_room_type(self, value):
        """The room type a site means: its room code on this channel, our code, id or name."""
        for line in self.room_line_ids:
            room_type = line.room_type_id
            if str(value) in (line.site_room_code, room_type.code, str(room_type.id), room_type.name):
                return room_type
        raise UserError(self.env._("Room type %(value)s is not sold on %(site)s.", value=value, site=self.name))

    def _hotel_import(self, payloads, method):
        """Apply reservations sent by the site, idempotently by site reference: new ones become bookings,
        changes move them, cancellations cancel them. Logs the batch; returns one result per payload."""
        self.ensure_one()
        Reservation = self.env['hotel.channel.reservation']
        results = []
        for payload in payloads:
            ref = str(payload.get('ref') or '').strip() if isinstance(payload, dict) else ''
            try:
                with self.env.cr.savepoint():
                    vals = Reservation._hotel_vals(self, payload, method)
                    reservation = Reservation.search([('channel_id', '=', self.id), ('external_ref', '=', vals['external_ref'])])
                    if reservation and reservation.state in ('applied', 'cancelled') and reservation._hotel_same(vals):
                        results.append(reservation._hotel_result('unchanged'))
                        continue
                    if reservation:
                        reservation.write(vals)
                    else:
                        reservation = Reservation.create(vals)
                    known = reservation.state == 'applied' and reservation.booking_id
                    reservation._hotel_apply()
                    results.append(reservation._hotel_result(
                        'modified' if known and reservation.state == 'applied' else reservation.state))
            except (UserError, ValueError, KeyError, TypeError) as error:
                results.append({'ref': ref, 'result': 'error', 'booking': None, 'message': str(error.args[0] if error.args else error)})
        self._hotel_log('in', method, results)
        return results

    def _hotel_sync(self):
        """One sync: pull reservations, push availability when the connection can. Errors are logged, not raised."""
        for channel in self:
            adapter = ADAPTERS[channel.adapter](channel)
            try:
                with self.env.cr.savepoint():
                    channel._hotel_import(adapter.pull_reservations(), 'ical' if channel.adapter == 'manual' else 'pull')
                    if (summary := adapter.push_ari(channel._hotel_ari())) is not None:
                        channel._hotel_log('out', 'push', summary=summary)
            except Exception as error:  # noqa: BLE001 - any failure of a site's server is logged on the channel
                _logger.info("Channel %s: sync failed", channel.id, exc_info=True)
                channel._hotel_log('in', 'ical' if channel.adapter == 'manual' else 'pull', state='error',
                                   summary=self.env._("Sync failed: %s", error))

    def _hotel_log(self, direction, method, results=None, state='ok', summary=''):
        self.ensure_one()
        _ = self.env._
        detail = ''
        if results is not None:
            count = {key: sum(1 for result in results if result['result'] == key)
                     for key in ('applied', 'modified', 'cancelled', 'unchanged', 'overbooked', 'error')}
            labels = {'applied': _("new"), 'modified': _("changed"), 'cancelled': _("cancelled"),
                      'unchanged': _("unchanged"), 'overbooked': _("overbooked"), 'error': _("with errors")}
            summary = ", ".join(f"{value} {labels[key]}" for key, value in count.items() if value) or _("No reservations")
            state = 'error' if count['error'] else 'warning' if count['overbooked'] else 'ok'
            detail = "\n".join(f"{result['ref']}: {result['message']}" for result in results if result['message'])
        log = self.env['hotel.channel.log'].sudo().create({
            'channel_id': self.id, 'direction': direction, 'method': method, 'state': state,
            'summary': summary, 'detail': detail,
        })
        self.sudo().write({'last_sync_date': log.create_date, 'last_error': summary if state == 'error' else False})
        return log

    @api.model
    def _cron_sync(self):
        started = time.monotonic()
        # The site waiting longest goes first, so a slow site cannot starve the others.
        for channel in self.search([('state', '=', 'live')]).sorted(lambda channel: channel.last_sync_date or datetime.min):
            if time.monotonic() - started > SYNC_BUDGET:
                break
            channel = channel._hotel_env()
            if channel.adapter != 'manual' or channel.room_line_ids.filtered('ical_url'):
                channel._hotel_sync()
                self.env.cr.commit()  # one site's failure must not undo the others
        self.env['hotel.channel.log'].sudo().search(
            [('create_date', '<', fields.Datetime.now() - timedelta(days=LOG_KEEP_DAYS))]).unlink()


class HotelChannelRoom(models.Model):
    _name = 'hotel.channel.room'
    _description = 'Room Type Sold on a Booking Site'
    _order = 'channel_id, sequence, id'

    channel_id = fields.Many2one('hotel.channel', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='channel_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    room_type_id = fields.Many2one('hotel.room.type', required=True, ondelete='cascade',
                                   domain="[('company_id', '=', company_id)]")
    room_count = fields.Integer(related="room_type_id.room_count", string="Rooms in Hotel")
    site_room_code = fields.Char(string="Site's Room Code", help="The site's id of this room, as sent in its reservations.")
    rule = fields.Selection([
        ('all', 'Every free room'), ('hold_back', 'Hold back rooms'), ('allotment', 'Allotment'),
    ], string="Sells", default='all', required=True,
        help="Every free room: the site sees all free rooms of the type.\n"
             "Hold back rooms: keeps this many free rooms for other sellers.\n"
             "Allotment: the site sells at most this many rooms a night.")
    rule_rooms = fields.Integer(string="Rooms Held or Allotted")
    ical_url = fields.Char(string="Site's iCal Address", groups=MANAGER,
                           help="The calendar the site exports for this room type; its reservations are imported.")

    _room_type_unique = models.Constraint('unique(channel_id, room_type_id)', "Each room type is listed once per site.")
    _rule_rooms_positive = models.Constraint('CHECK(rule_rooms >= 0)', "The number of rooms cannot be negative.")


class HotelChannelLog(models.Model):
    _name = 'hotel.channel.log'
    _description = 'Booking Site Sync Log'
    _order = 'id desc'
    _rec_name = 'summary'

    channel_id = fields.Many2one('hotel.channel', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='channel_id.company_id', store=True)
    create_date = fields.Datetime(string="When", readonly=True)
    direction = fields.Selection([('in', 'Reservations in'), ('out', 'Availability out')], required=True)
    method = fields.Selection([
        ('ical', 'iCal import'), ('api', 'Reservation API'), ('manual', 'Entered by hand'),
        ('pull', 'Pulled from site'), ('push', 'Sent to site'),
    ], required=True)
    state = fields.Selection([('ok', 'Done'), ('warning', 'Overbooked'), ('error', 'Error')], required=True)
    summary = fields.Char()
    detail = fields.Text()

    def _hotel_notification(self):
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': {'ok': 'success', 'warning': 'warning', 'error': 'danger'}[self.state],
            'title': self.channel_id.name, 'message': self.summary, 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
        }}
