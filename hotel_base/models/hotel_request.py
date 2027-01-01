import time
from datetime import timedelta, timezone

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime

from ..tools import sky
from .hotel_frontdesk import one_hotel

REQUEST_STATES = [('new', 'New'), ('accepted', 'On the Way'), ('done', 'Done'), ('cancelled', 'Cancelled')]
OPEN_STATES = ('new', 'accepted')
REQUEST_MAX_QUANTITY = 10
TEAMS = [('front_desk', 'Front Desk'), ('housekeeping', 'Housekeeping'), ('maintenance', 'Maintenance')]


def epoch_ms(moment):
    """Milliseconds the browser counts in, from a naive UTC datetime."""
    return moment and int(moment.replace(tzinfo=timezone.utc).timestamp() * 1000)


def clock_ms():
    """This moment; the browser sets its time rings by it."""
    return int(time.time() * 1000)


class HotelRequestType(models.Model):
    _name = 'hotel.request.type'
    _description = 'Guest Request Type'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    description = fields.Char(translate=True, help="One line the guest reads under the name.")
    icon = fields.Char(default='fa-bell-o', required=True, help="Font Awesome class.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    team = fields.Selection(TEAMS, required=True, default='front_desk')
    target_minutes = fields.Integer(string="Done Within (minutes)", default=20, required=True)
    ask_time = fields.Boolean(string="Guest Picks a Time", help="Wake-up calls, taxis: the clock runs to the time the guest chose.")
    rings = fields.Boolean(
        string="Rings at the Front Desk", help="Wake-up calls: at the chosen time it rings on the screens of the front desk until someone has called.")
    ask_quantity = fields.Boolean(string="Guest Picks a Quantity")
    ask_note = fields.Boolean(string="Guest Has to Explain", help="The request cannot be sent without a note: what is broken, where the taxi goes.")
    note_hint = fields.Char(string="Question for the Note", translate=True, help="Shown to the guest in the note field, e.g. Where would you like to go?")
    product_id = fields.Many2one(
        'product.product', string="Charge", domain="[('hotel_product_type', '=', 'service')]",
        help="Added to the room bill when the request is done. The guest sees the price before asking.")
    company_id = fields.Many2one('res.company', index=True)

    _target_positive = models.Constraint('CHECK(target_minutes > 0)', "A request needs at least one minute to be done.")

    @api.onchange('rings')
    def _onchange_rings(self):
        self.ask_time = self.ask_time or self.rings

    @api.model
    def _hotel_offered(self, company):
        return self.sudo().search([('company_id', 'in', (False, company.id))])

    def _hotel_tile(self, booking):
        """The type as a guest of ``booking`` sees it."""
        self.ensure_one()
        price = self.product_id and self._hotel_price(booking)
        return {
            'id': self.id, 'name': self.name, 'description': self.description or '', 'icon': self.icon, 'minutes': self.target_minutes,
            'ask_time': self.ask_time, 'rings': self.rings, 'ask_quantity': self.ask_quantity,
            'ask_note': self.ask_note, 'note_hint': self.note_hint or '',
            # Tax included, for each quantity, as the folio rounds it
            'prices': [booking._hotel_money(booking._hotel_taxed(self.product_id, price, quantity))
                       for quantity in range(1, REQUEST_MAX_QUANTITY + 1 if self.ask_quantity else 2)] if price else [],
            'team': self.team,
        }

    def _hotel_price(self, booking):
        """Price of one, before taxes, as the folio of ``booking`` charges it."""
        product, pricelist = self.product_id, booking.folio_id.pricelist_id
        return pricelist._get_product_price(product, 1.0) if product and pricelist else product.lst_price


class HotelRequest(models.Model):
    _name = 'hotel.request'
    _description = 'Guest Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'deadline, id'

    type_id = fields.Many2one('hotel.request.type', required=True, index=True, ondelete='restrict', tracking=True)
    team = fields.Selection(related='type_id.team', store=True)
    booking_id = fields.Many2one('hotel.booking', required=True, index=True, ondelete='cascade')
    partner_id = fields.Many2one(related='booking_id.partner_id', store=True)
    room_id = fields.Many2one('hotel.room', compute='_compute_room_id', store=True, readonly=False, index=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection(REQUEST_STATES, default='new', required=True, index=True, tracking=True, copy=False, group_expand=True)
    quantity = fields.Integer(default=1)
    note = fields.Text(string="Guest's Note")
    reply = fields.Char(string="Answer to the Guest", tracking=True, copy=False, help="The guest reads it on the phone at once.")
    source = fields.Selection([('qr', 'Room QR Card'), ('stay', 'My Stay Page'), ('desk', 'Front Desk')], default='desk', required=True)
    user_id = fields.Many2one('res.users', string="Taken By", index=True, tracking=True, domain=[('share', '=', False)])
    wanted_at = fields.Datetime(string="Wanted At", help="The time the guest chose; empty: as soon as possible.")
    clock_start = fields.Datetime(compute='_compute_clock', store=True, help="The time ring starts: when it was asked, or shortly before the chosen time.")
    deadline = fields.Datetime(compute='_compute_clock', store=True, index=True)
    accepted_on = fields.Datetime(readonly=True, copy=False)
    done_on = fields.Datetime(readonly=True, copy=False, index=True)
    escalated = fields.Boolean(readonly=True, copy=False, help="The front desk was told that it is late.")
    price_unit = fields.Monetary(
        string="Agreed Price", compute='_compute_price_unit', store=True, precompute=True,
        help="Price of one before taxes, as shown to the guest who asked.")
    folio_line_id = fields.Many2one('sale.order.line', string="Charge", readonly=True, copy=False)
    minutes_to_take = fields.Float(compute='_compute_minutes', store=True, aggregator='avg')
    minutes_to_done = fields.Float(compute='_compute_minutes', store=True, aggregator='avg')
    in_time = fields.Float(string="Done in Time (%)", compute='_compute_minutes', store=True, aggregator='avg')

    @api.depends('type_id', 'room_id')
    def _compute_display_name(self):
        for request in self:
            request.display_name = " · ".join(filter(None, (request.room_id.name, request.type_id.name)))

    @api.depends('booking_id')
    def _compute_room_id(self):
        for request in self:
            rooms = request.sudo().booking_id.line_ids.room_id
            request.room_id = request.room_id if request.room_id in rooms else rooms[:1]

    @api.depends('wanted_at', 'type_id')
    def _compute_clock(self):
        for request in self:
            target = timedelta(minutes=request.type_id.target_minutes)
            asked = request.create_date or fields.Datetime.now()
            wanted = request.wanted_at
            if not wanted:
                request.clock_start, request.deadline = asked, asked + target
            elif request.type_id.rings:  # calls start at the chosen time
                request.clock_start, request.deadline = wanted, wanted + target
            else:  # everything else is there at the chosen time
                request.clock_start, request.deadline = max(asked, wanted - target), wanted

    @api.depends('type_id', 'booking_id')
    def _compute_price_unit(self):
        for request in self:
            request.price_unit = request.type_id._hotel_price(request.sudo().booking_id)

    @api.depends('accepted_on', 'done_on')
    def _compute_minutes(self):
        for request in self:
            def minutes(moment):
                return max((moment - request.clock_start).total_seconds() / 60, 0.0) if moment else False
            request.minutes_to_take = minutes(request.accepted_on)
            request.minutes_to_done = minutes(request.done_on)
            request.in_time = request.done_on and 100.0 * (request.done_on <= request.deadline)

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        for request in requests:
            if request.source != 'desk' or request.team != 'front_desk':  # the desk knows what it wrote itself
                request._hotel_live_note('request', request._hotel_label(), 'info')
        requests._hotel_changed()
        return requests

    def write(self, vals):
        if 'wanted_at' in vals:  # a new time: late is told again
            vals = {'escalated': False, **vals}
        return super().write(vals)

    # ------------------------------------------------------------------
    # The staff's steps
    # ------------------------------------------------------------------
    def _hotel_work(self):
        """The requests for one of the steps below: whoever may read them (their team, the front desk) may take
        them, and only these steps write for someone without write access (housekeepers)."""
        self.check_access('read')
        return self.sudo()

    def action_accept(self):
        """"I'll do it": the first one who taps has it."""
        self = self._hotel_work()
        if taken := self.filtered(lambda request: request.state != 'new'):
            raise UserError(self.env._(
                "%(request)s: %(name)s already has it.", request=taken[0].display_name, name=taken[0].user_id.name) if taken[0].state == 'accepted'
                else self.env._("%s is closed already.", taken[0].display_name))
        self.write({'state': 'accepted', 'user_id': self.env.uid, 'accepted_on': fields.Datetime.now()})
        self._hotel_changed()
        self._hotel_push_status()

    def action_release(self):
        """Give it back to the team."""
        self = self._hotel_work()
        self.filtered(lambda request: request.state == 'accepted').write({'state': 'new', 'user_id': False, 'accepted_on': False})
        self._hotel_changed()

    def action_done(self):
        now = fields.Datetime.now()
        requests = self._hotel_work().filtered(lambda request: request.state in OPEN_STATES)
        for request in requests:
            request.write({
                'state': 'done', 'done_on': now, 'accepted_on': request.accepted_on or now, 'user_id': request.user_id.id or self.env.uid})
            if request.price_unit:
                request._hotel_charge()
        requests._hotel_changed()
        requests._hotel_push_status()

    def action_reopen(self):
        """Undo a "Done" tapped by mistake. What is on the bill already is corrected on the bill."""
        self = self._hotel_work()
        if self.folio_line_id:
            raise UserError(self.env._("It is on the room bill already. Correct the bill instead."))
        self.filtered(lambda request: request.state == 'done').write({'state': 'accepted', 'done_on': False})
        self._hotel_changed()

    def action_cancel(self):
        self._hotel_work().filtered(lambda request: request.state in OPEN_STATES).state = 'cancelled'
        self._hotel_changed()

    def action_snooze(self):
        """Nobody answered the wake-up call: it rings again in five minutes."""
        self._hotel_work().write({'wanted_at': fields.Datetime.now() + timedelta(minutes=5)})
        self._hotel_changed()

    def action_reply(self, text):
        self._hotel_work().reply = (text or '').strip()[:300]
        self._hotel_changed()
        self._hotel_push_reply()

    def _hotel_charge(self):
        """Put the agreed price on the room bill, once."""
        self.ensure_one()
        booking = self.booking_id.sudo()  # housekeepers finish requests without rights on bookings
        product = self.type_id.product_id
        if self.folio_line_id or not product:
            return
        if booking.state in ('confirmed', 'checked_in'):
            self.sudo().folio_line_id = booking._hotel_add_service(product, self.quantity, self.price_unit)
        else:
            self.env['hotel.frontdesk']._hotel_live(
                'request_charge', self.env._("Not on the bill: %s", self.type_id.name), self.env._(
                    "Room %(room)s: the guest has checked out. %(amount)s is still open.", room=self.room_id.name,
                    amount=booking._hotel_money(booking._hotel_taxed(product, self.price_unit, self.quantity))),
                record=self, room=self.room_id, booking=booking, tone='danger')

    # ------------------------------------------------------------------
    # Live
    # ------------------------------------------------------------------
    def _hotel_staff_group(self):
        """Who does this request. Extension point: hotel_housekeeping sends its team's requests to the housekeepers."""
        self.ensure_one()
        return 'hotel_base.group_hotel_receptionist'

    def _hotel_changed(self):
        """Screens that show requests read them again, without a note popping up (hotel_request_service.js)."""
        for group, requests in self.grouped(lambda request: request._hotel_staff_group()).items():
            self.env.ref(group).sudo()._bus_send('hotel.request', {'ids': requests.ids})

    def _hotel_live_note(self, kind, title, tone, group=None):
        self.ensure_one()
        booking = self.booking_id.sudo()
        self.env['hotel.frontdesk']._hotel_live(
            kind, title, " · ".join(filter(None, (
                self.room_id and self.env._("Room %s", self.room_id.name), booking.partner_id.name, self._hotel_when(),
                self.note and f'"{self.note}"'))),
            record=self, room=self.room_id, booking=booking, tone=tone, group=group or self._hotel_staff_group())

    @api.model
    def _cron_overdue(self):
        """Every minute: tell the front desk once about each request that is late."""
        late = self.search([('state', 'in', OPEN_STATES), ('deadline', '<', fields.Datetime.now()), ('escalated', '=', False)])
        late.escalated = True
        for request in late:
            request._hotel_live_note(
                'request_late', self.env._("Late: %s", request._hotel_label()), 'danger', 'hotel_base.group_hotel_receptionist')
        late._hotel_changed()

    @api.model
    def _hotel_attention(self):
        """Requests that wait for someone, or are late (see the front desk screen)."""
        if not self.has_access('read'):
            return []
        now = fields.Datetime.now()
        waiting = self.search([
            ('state', 'in', OPEN_STATES), ('clock_start', '<=', now), '|', ('state', '=', 'new'), ('deadline', '<', now)], limit=50)
        result = []
        for request in waiting:
            title = self.env._("Room %(room)s: %(what)s", room=request.room_id.name or '?', what=request._hotel_label())
            result.append({
                'key': f'request-{request.id}',
                'tone': 'danger' if request.deadline < now else 'warning',
                'icon': request.type_id.icon,
                'title': title,
                'text': " · ".join(filter(None, (request.partner_id.name, request._hotel_when(), request.note))),
                'due': fields.Datetime.to_string(request.deadline),
                'room_id': request.room_id.id, 'booking_id': request.booking_id.id,
                'res_model': self._name, 'res_id': request.id,
                'action': {
                    'method': 'action_done', 'label': self.env._("Done"), 'done': self.env._("%s is done", title),
                } if request.state == 'accepted' else {
                    'method': 'action_accept', 'label': self.env._("I'll do it"), 'done': self.env._("%s is yours", title),
                },
            })
        return result

    # ------------------------------------------------------------------
    # Words and data for the screens
    # ------------------------------------------------------------------
    def _hotel_label(self):
        return f"{self.type_id.name} ×{self.quantity}" if self.quantity > 1 else self.type_id.name

    def _hotel_when(self, moment=None):
        """The chosen time in the hotel's time: "today, 06:30"; empty without one."""
        moment = moment or self.wanted_at
        if not moment:
            return ''
        booking = self.booking_id.sudo()._hotel_tz()
        day = fields.Datetime.context_timestamp(booking, moment).date()
        clock = format_datetime(self.env, moment, tz=booking.env.context['tz'], dt_format='HH:mm')
        days = (day - fields.Date.context_today(booking)).days
        if days in (0, 1):
            return self.env._("today, %s", clock) if not days else self.env._("tomorrow, %s", clock)
        return format_datetime(self.env, moment, tz=booking.env.context['tz'], dt_format='EEE d MMM, HH:mm')

    def _hotel_status(self):
        """Where the request stands, in one calm sentence for the guest."""
        self.ensure_one()
        _ = self.env._
        name = (self.user_id.sudo().name or '').split(' ')[0]
        when = self._hotel_when()
        if self.state == 'cancelled':
            return _("Cancelled")
        if self.state == 'done':
            return _("Done %s", self._hotel_when(self.done_on))
        if self.escalated:
            return _("Taking a little longer than planned. The front desk has been reminded.")
        if self.state == 'accepted':
            if self.team == 'front_desk':
                return _("%(name)s is arranging it for %(when)s", name=name, when=when) if when else _("%s is taking care of it", name)
            return _("%s is on the way", name)
        if when:
            return _("We will call your room %s", when) if self.type_id.rings else _("Set for %s", when)
        return _("We have it. Someone will be with you soon.")

    def _hotel_guest_view(self):
        """The request as the guest follows it. Times in milliseconds: the time ring runs in the browser."""
        self.ensure_one()
        _ = self.env._
        return {
            'id': self.id, 'name': self._hotel_label(), 'icon': self.type_id.icon, 'state': self.state,
            'note': self.note or '', 'reply': self.reply or '', 'room': self.room_id.name or '', 'status': self._hotel_status(),
            'steps': [_("Received"), _("Being arranged") if self.team == 'front_desk' else _("On the way"), _("Done")],
            'start': epoch_ms(self.clock_start), 'deadline': epoch_ms(self.deadline), 'late': self.escalated,
        }

    def _hotel_card(self):
        """The request as the staff see it on their board."""
        booking = self.booking_id.sudo()
        return {
            **self._hotel_guest_view(),
            'team': self.team, 'rings': self.type_id.rings, 'when': self._hotel_when(),
            'guest': booking.partner_id.name, 'vip': booking.partner_id.hotel_is_vip,
            'lantern': booking._hotel_lantern(), 'booking_id': booking.id,
            'user_id': self.user_id.id, 'user': self.user_id.sudo().name or '',
            'done_at': epoch_ms(self.done_on), 'late': bool(self.done_on and self.done_on > self.deadline),
            'price': self.price_unit and booking._hotel_money(booking._hotel_taxed(self.type_id.product_id, self.price_unit, self.quantity)) or '',
            'charged': bool(self.folio_line_id),
        }

    @api.model
    @one_hotel
    def get_board_data(self, team=False):
        """Open requests and those done today, for the board and the housekeepers' phone; ``team`` limits it to one team."""
        domain = [('team', '=', team)] if team else []
        midnight = self.env['hotel.booking.line']._hotel_datetime(self.env.company._hotel_today(), 0)
        done = self.search(domain + [('state', '=', 'done'), ('done_on', '>=', midnight)], order='done_on desc')
        waiting = self.search(domain + [('state', 'in', OPEN_STATES)])
        now = fields.Datetime.now()
        tomorrow = now + timedelta(days=1)
        planned = waiting.filtered(lambda request: request.wanted_at and now < request.clock_start and request.wanted_at < tomorrow)
        return {
            'now': clock_ms(),
            'requests': [request._hotel_card() for request in waiting + done[:80]],
            # The calls, taxis... of the next 24 hours on the sky over the hotel
            'story': bool(planned) and sky.story(self.env, self.env.company, now, tomorrow, [{
                'at': request.wanted_at, 'key': f'request-{request.id}', 'icon': request.type_id.icon,
                'label': request.display_name, 'detail': '',
            } for request in planned]),
            'done_today': len(done),
            'average': round(sum(done.mapped('minutes_to_done')) / len(done)) if done else False,
        }

    @api.model
    @one_hotel
    def get_calls(self):
        """Wake-up calls of the next day, which the screens of the front desk ring at their time."""
        calls = self.search([('state', 'in', OPEN_STATES), ('type_id.rings', '=', True),
                             ('wanted_at', '<=', fields.Datetime.now() + timedelta(days=1))], order='wanted_at')
        return {'now': clock_ms(), 'calls': [call._hotel_card() for call in calls]}

    @api.model
    @one_hotel
    def get_rooms_in_house(self):
        """Who can be helped, for the front desk's "New request" dialog."""
        lines = self.env['hotel.booking.line'].search([('state', '=', 'checked_in'), ('room_id', '!=', False)]).sorted(
            lambda line: (line.room_id.sequence, line.room_id.name))
        return [{
            'id': line.room_id.id, 'name': line.room_id.name, 'booking_id': line.booking_id.id,
            'guest': line.booking_id.partner_id.name, 'lantern': line.booking_id._hotel_lantern()['url'],
        } for line in lines]

    @api.model
    def get_offered(self, booking_id):
        """What this guest can be brought, with the prices of the stay, and the days to choose a time on."""
        booking = self.env['hotel.booking'].browse(booking_id)
        booking.check_access('read')
        return {
            'types': [request_type._hotel_tile(booking) for request_type in self.env['hotel.request.type']._hotel_offered(booking.company_id)],
            'story': booking._hotel_sky_story(),
        }

    @api.model
    def create_for_guest(self, booking_id, room_id, type_id, quantity=1, note='', wanted_at=None):
        """The front desk writes down what a guest asked by phone or in person."""
        booking = self.env['hotel.booking'].browse(booking_id)
        booking.check_access('write')
        return booking._hotel_request_submit(type_id, quantity, note, wanted_at, room_id, source='desk').id
