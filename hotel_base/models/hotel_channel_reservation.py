import json
from datetime import date

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from .hotel_channel_adapter import to_date
from .hotel_rate_rules import GUEST_DATE

# What the site tells us; a change in any of these is a modification of the reservation.
SITE_FIELDS = ('site_status', 'room_type_id', 'check_in', 'check_out', 'rooms', 'adults', 'children',
               'guest_name', 'guest_email', 'guest_phone', 'amount', 'note')
OPEN_STATES = ('draft', 'confirmed')


def _plain(value):
    """Comparable form of a field value or an incoming value."""
    if isinstance(value, models.BaseModel):
        return value.id or False
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, str):
        return value.strip() or False
    return value or False


class HotelChannelReservation(models.Model):
    _name = 'hotel.channel.reservation'
    _description = 'Reservation from a Booking Site'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'state_order, check_in desc, id desc'
    _rec_name = 'external_ref'

    channel_id = fields.Many2one('hotel.channel', string="Site", required=True, index=True, tracking=True,
                                 domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related='channel_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    external_ref = fields.Char(string="Site Reference", required=True, tracking=True)
    site_status = fields.Selection([('booked', 'Booked'), ('cancelled', 'Cancelled')], string="On the Site",
                                   default='booked', required=True, tracking=True)
    state = fields.Selection([
        ('new', 'To place'), ('applied', 'Placed'), ('cancelled', 'Cancelled'),
        ('overbooked', 'Overbooked'), ('error', 'Needs attention'),
    ], default='new', required=True, readonly=True, tracking=True, index=True)
    state_order = fields.Integer(compute='_compute_state_order', store=True)
    method = fields.Selection([
        ('ical', 'iCal import'), ('api', 'Reservation API'), ('manual', 'Entered by hand'), ('pull', 'Pulled from site'),
    ], string="Received By", default='manual', readonly=True)
    room_type_id = fields.Many2one('hotel.room.type', tracking=True, domain="[('company_id', '=', company_id)]")
    check_in = fields.Date(string="Arrival", tracking=True)
    check_out = fields.Date(string="Departure", tracking=True)
    nights = fields.Integer(compute='_compute_nights')
    rooms = fields.Integer(default=1, tracking=True)
    adults = fields.Integer(string="Adults per Room", default=2)
    children = fields.Integer(string="Children per Room")
    guest_name = fields.Char(string="Guest", tracking=True)
    guest_email = fields.Char(string="Email")
    guest_phone = fields.Char(string="Phone")
    amount = fields.Monetary(string="Room Price", help="Room price of the whole stay before tax, as sold by the site. "
                                                       "Empty: the channel's rate plan prices it.")
    price = fields.Monetary(compute='_compute_commission', string="Room Price (Placed)",
                            help="The site's price, or the rate plan's price of the booking placed.")
    commission_amount = fields.Monetary(compute='_compute_commission', string="Commission")
    note = fields.Text(string="Guest Requests")
    booking_id = fields.Many2one('hotel.booking', readonly=True, copy=False, index=True, tracking=True)
    booking_state = fields.Selection(related='booking_id.state', string="Booking Status")
    line_ids = fields.One2many(related='booking_id.line_ids', string="Rooms Booked")
    message = fields.Text(readonly=True, copy=False)
    payload = fields.Text(string="Received Data", readonly=True, copy=False)
    ical_line_id = fields.Many2one('hotel.channel.room', readonly=True, copy=False, ondelete='set null')

    _ref_unique = models.Constraint('unique(channel_id, external_ref)', "A site reference is received once per site.")

    @api.depends('state')
    def _compute_state_order(self):
        order = {'overbooked': 0, 'error': 1, 'new': 2}
        for reservation in self:
            reservation.state_order = order.get(reservation.state, 3)

    @api.depends('check_in', 'check_out')
    def _compute_nights(self):
        for reservation in self:
            reservation.nights = (reservation.check_out - reservation.check_in).days \
                if reservation.check_in and reservation.check_out else 0

    @api.depends('amount', 'booking_id.line_ids.price_total', 'channel_id.commission_percent')
    def _compute_commission(self):
        for reservation in self:
            price = reservation.amount or sum(reservation.booking_id.line_ids.mapped('price_total'))
            reservation.price = price
            reservation.commission_amount = reservation.currency_id.round(price * reservation.channel_id.commission_percent / 100)

    @api.depends('external_ref', 'guest_name', 'channel_id')
    def _compute_display_name(self):
        for reservation in self:
            reservation.display_name = " · ".join(filter(None, (
                reservation.channel_id.name, reservation.external_ref, reservation.guest_name)))

    # ------------------------------------------------------------------
    # Incoming data
    # ------------------------------------------------------------------
    @api.model
    def _hotel_vals(self, channel, payload, method):
        """Field values of a reservation payload, checked. Raises ValueError / UserError on bad data."""
        _ = self.env._
        if not isinstance(payload, dict):
            raise ValueError(_("A reservation must be an object."))
        ref = str(payload.get('ref') or '').strip()
        if not ref:
            raise ValueError(_("A reservation needs the site's reference (ref)."))
        status = str(payload.get('status') or 'booked').lower()
        if status not in ('booked', 'new', 'modified', 'confirmed', 'cancelled', 'canceled'):
            raise ValueError(_("Unknown status %s.", status))
        vals = {
            'channel_id': channel.id, 'external_ref': ref, 'method': method,
            'site_status': 'cancelled' if status.startswith('cancel') else 'booked',
            'payload': json.dumps(payload, indent=1, default=str)[:20000],
        }
        if method == 'ical' and payload.get('ical_room_line'):
            vals['ical_line_id'] = payload['ical_room_line']
        if vals['site_status'] == 'cancelled':
            return vals
        check_in, check_out = to_date(payload['check_in']), to_date(payload['check_out'])
        if check_out <= check_in:
            raise ValueError(_("The departure must be after the arrival."))
        if check_in < fields.Date.context_today(channel) and not self.search_count(
                [('channel_id', '=', channel.id), ('external_ref', '=', ref)]):
            raise ValueError(_("The arrival %s is in the past: new reservations must start today or later.",
                               format_date(self.env, check_in, date_format=GUEST_DATE)))
        guest = payload.get('guest') or {}
        guest = guest if isinstance(guest, dict) else {'name': str(guest)}
        room_type = channel._hotel_room_type(payload.get('room_type'))
        amount = payload.get('amount')
        rooms = int(payload.get('rooms') or 1)
        if not 1 <= rooms <= 20:
            raise ValueError(_("Rooms must be between 1 and 20."))
        return {
            **vals,
            'room_type_id': room_type.id, 'check_in': check_in, 'check_out': check_out, 'rooms': rooms,
            'adults': int(payload.get('adults') or room_type.base_adults or 1),
            'children': int(payload.get('children') or 0),
            'guest_name': str(guest.get('name') or '').strip()[:200],
            'guest_email': str(guest.get('email') or '').strip()[:200],
            'guest_phone': str(guest.get('phone') or '').strip()[:64],
            'amount': float(amount) if amount not in (None, '') else 0.0,
            'note': str(payload.get('note') or '')[:5000],
        }

    def _hotel_same(self, vals):
        """True when ``vals`` changes nothing the site told us before."""
        self.ensure_one()
        return all(_plain(self[key]) == _plain(vals[key]) for key in SITE_FIELDS if key in vals)

    def _hotel_result(self, result):
        return {'ref': self.external_ref, 'result': result, 'booking': self.booking_id.name or None,
                'message': self.message or ''}

    # ------------------------------------------------------------------
    # Applying a reservation to the bookings
    # ------------------------------------------------------------------
    def action_apply(self):
        for reservation in self:
            reservation._hotel_apply()
            reservation.channel_id._hotel_log('in', 'manual', [reservation._hotel_result(reservation.state)])

    def action_site_cancelled(self):
        self.site_status = 'cancelled'
        self.action_apply()

    def action_view_booking(self):
        return self.booking_id._get_records_action()

    def _hotel_apply(self):
        """Make the booking match what the site says. A reservation that finds no free room is marked
        overbooked and its responsible gets a to-do; nothing is ever dropped silently."""
        for reservation in self:
            reservation = reservation.sudo().with_company(reservation.company_id).with_context(
                tz=reservation.company_id.partner_id.tz or self.env.user.tz or 'UTC')
            try:
                with self.env.cr.savepoint():
                    state, message = reservation._hotel_apply_one()
            except UserError as error:
                state, message = 'error', error.args[0]
            if state == 'error' and reservation._hotel_short_of_rooms():
                state, message = 'overbooked', reservation._hotel_overbooked_message()
            reservation.write({'state': state, 'message': message})
            if state == 'overbooked':
                reservation._hotel_alert()
            elif reservation.activity_ids:
                reservation.activity_ids.action_feedback(feedback=self.env._("Resolved: %s", dict(
                    self._fields['state']._description_selection(self.env))[state]))

    def _hotel_apply_one(self):
        """Apply the reservation; return (state, message). Raises on a failure to roll back."""
        _ = self.env._
        booking = self.booking_id
        if self.site_status == 'cancelled':
            if booking.state in OPEN_STATES:
                booking.action_cancel(penalty=0.0)  # the site charges its own cancellation terms
            elif booking.state in ('checked_in', 'checked_out'):
                return 'error', _("The site cancelled this reservation, but %(booking)s has already checked in. "
                                  "Settle it with the site.", booking=booking.name)
            return 'cancelled', False
        if not (self.room_type_id and self.check_in and self.check_out):
            return 'error', _("Room type, arrival and departure are needed.")
        if booking.state in ('checked_in', 'checked_out', 'no_show'):
            state = dict(booking._fields['state']._description_selection(self.env))[booking.state]
            return 'error', _("%(booking)s is %(state)s: change it by hand to match the site.",
                              booking=booking.name, state=state)
        if booking.state in OPEN_STATES:
            self._hotel_update_booking(booking)
        else:
            self._hotel_create_booking()
        return 'applied', False

    def _hotel_stay(self):
        Line = self.env['hotel.booking.line']
        company = self.company_id
        return (Line._hotel_datetime(self.check_in, company.hotel_checkin_time),
                Line._hotel_datetime(self.check_out, company.hotel_checkout_time))

    def _hotel_line_vals(self):
        start, end = self._hotel_stay()
        return {'room_type_id': self.room_type_id.id, 'check_in': start, 'check_out': end,
                'adults': self.adults or 1, 'children': self.children}

    def _hotel_create_booking(self):
        channel = self.channel_id
        self.booking_id = self.env['hotel.booking'].create({
            'partner_id': self._hotel_guest().id,
            'company_id': self.company_id.id,
            'source': 'ota',
            'pricelist_id': channel.pricelist_id.id,
            'special_requests': self.note,
            'line_ids': [Command.create(self._hotel_line_vals()) for _room in range(self.rooms)],
        })
        self._hotel_finish(self.booking_id)
        self.booking_id.action_confirm()

    def _hotel_update_booking(self, booking):
        lines = booking.line_ids
        vals = self._hotel_line_vals()
        start, end = vals['check_in'], vals['check_out']
        lines[self.rooms:].unlink()
        kept = lines[:self.rooms]
        busy = self.env['hotel.room']._get_busy_room_ids(start, end, kept.ids)
        kept.filtered(lambda line: line.room_type_id != self.room_type_id or line.room_id.id in busy).room_id = False
        kept.write(vals)
        booking.write({
            'special_requests': self.note,
            'line_ids': [Command.create(vals) for _room in range(self.rooms - len(kept))],
        })
        self._hotel_finish(booking)

    def _hotel_finish(self, booking):
        """The site's price when it sent one, and a free room for every line."""
        if self.amount:
            booking.line_ids.price_total = self.amount / len(booking.line_ids)
        booking.action_auto_assign_rooms()

    def _hotel_guest(self):
        Partner = self.env['res.partner']
        partner = self.guest_email and Partner.search(
            [('email', '=ilike', self.guest_email), ('company_id', 'in', (False, self.company_id.id))], limit=1)
        return partner or Partner.create({
            'name': self.guest_name or self.env._("%(site)s guest %(ref)s", site=self.channel_id.name, ref=self.external_ref),
            'email': self.guest_email or False,
            'phone': self.guest_phone or False,
        })

    def _hotel_free_rooms(self):
        """Rooms of the type free for the stay (the booking's own rooms count as free), None when there is no stay."""
        if not (self.room_type_id and self.check_in and self.check_out) or self.site_status == 'cancelled':
            return None
        start, end = self._hotel_stay()
        own = self.booking_id.line_ids.filtered(lambda line: line.state in OPEN_STATES).ids
        return self.room_type_id._get_availability(start, end, own)[self.room_type_id.id]

    def _hotel_short_of_rooms(self):
        free = self._hotel_free_rooms()
        return free is not None and free < self.rooms

    def _hotel_overbooked_message(self):
        _ = self.env._
        free = max(self._hotel_free_rooms(), 0)
        text = _("Only %(free)s of the %(rooms)s %(type)s rooms that %(site)s sold are free from %(arrival)s to "
                 "%(departure)s: %(short)s are missing.", type=self.room_type_id.name,
                 arrival=format_date(self.env, self.check_in, date_format=GUEST_DATE),
                 departure=format_date(self.env, self.check_out, date_format=GUEST_DATE),
                 site=self.channel_id.name, rooms=self.rooms, free=free, short=self.rooms - free)
        if self.booking_id.state in OPEN_STATES:
            text += " " + _("%(booking)s still holds the earlier dates.", booking=self.booking_id.name)
        return text + " " + _("Free a room (move a stay, end an out-of-order block) or find the guest another "
                              "hotel, then press Try Again.")

    def _hotel_alert(self):
        """A to-do for the channel's responsible, once per overbooking."""
        if not self.activity_ids:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=(self.channel_id.user_id or self.env.user).id,
                summary=self.env._("Overbooked: %(site)s %(ref)s", site=self.channel_id.name, ref=self.external_ref),
                note=self.message)
