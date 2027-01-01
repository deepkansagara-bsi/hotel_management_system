import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from pytz import UTC

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import format_amount, format_date, format_datetime, hmac, html2plaintext
from odoo.tools.translate import LazyTranslate

from ..tools import lantern, sky
from .hotel_rate_rules import GUEST_DATE
from .hotel_request import OPEN_STATES, REQUEST_MAX_QUANTITY, clock_ms

_lt = LazyTranslate(__name__)

BOOKING_STATES = [
    ('draft', 'Tentative'), ('confirmed', 'Confirmed'), ('checked_in', 'Checked In'),
    ('checked_out', 'Checked Out'), ('cancelled', 'Cancelled'), ('no_show', 'No Show'),
]
BOOKING_SOURCES = [
    ('walk_in', 'Walk-in'), ('phone', 'Phone'), ('email', 'Email'), ('website', 'Website'),
    ('corporate', 'Corporate'), ('ota', 'Booking Site'),
]
MANAGER = 'hotel_base.group_hotel_manager'
REQUESTS_PER_HOUR = 10  # of one stay: enough for every real wish, too few to flood the desk
# Guest messages: key -> (mail template, company switch). Each is sent at most once per booking.
GUEST_MESSAGES = {
    'confirmation': ('hotel_base.mail_template_hotel_booking_confirmation', 'hotel_msg_confirmation'),
    'prearrival': ('hotel_base.mail_template_hotel_prearrival', 'hotel_msg_prearrival'),
    'welcome': ('hotel_base.mail_template_hotel_welcome', 'hotel_msg_welcome'),
    'thankyou': ('hotel_base.mail_template_hotel_thankyou', 'hotel_msg_thankyou'),
    'cancellation': ('hotel_base.mail_template_hotel_cancellation', 'hotel_msg_cancellation'),
    'unfinished': ('hotel_website.mail_template_hotel_unfinished', 'hotel_msg_unfinished'),
}

# Guest services shown as buttons on the booking when it has any: model -> (icon, label)
GUEST_SERVICES = {
    'hotel.request': ('fa-bell-o', _lt("Requests")),
    'hotel.foreign.guest': ('fa-globe', _lt("Foreign Guests")),
    'hotel.lost.item': ('fa-suitcase', _lt("Lost and Found")),
    'hotel.reservation': ('fa-calendar-check-o', _lt("Tables and Spa")),
}


class HotelBooking(models.Model):
    _name = 'hotel.booking'
    _description = 'Hotel Booking'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'check_in desc, id desc'
    _rec_names_search = ['name', 'partner_id']

    name = fields.Char(string="Reference", required=True, copy=False, readonly=True, default='/')
    state = fields.Selection(
        BOOKING_STATES, default='draft', required=True, tracking=True, copy=False, index=True,
        group_expand='_group_expand_state')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one('res.users', string="Booked By", default=lambda self: self.env.user)
    partner_id = fields.Many2one('res.partner', string="Guest", required=True, tracking=True, index=True)
    partner_blacklisted = fields.Boolean(related='partner_id.hotel_is_blacklisted')
    partner_blacklist_reason = fields.Char(related='partner_id.hotel_blacklist_reason')
    guest_phone = fields.Char(related='partner_id.phone', readonly=False, string="Phone")
    guest_email = fields.Char(related='partner_id.email', readonly=False, string="Email")
    guest_id_type = fields.Selection(related='partner_id.hotel_id_type', readonly=False)
    guest_id_number = fields.Char(related='partner_id.hotel_id_number', readonly=False)
    guest_nationality_id = fields.Many2one(related='partner_id.hotel_nationality_id', readonly=False)
    guest_is_vip = fields.Boolean(related='partner_id.hotel_is_vip')
    guest_preferences = fields.Text(related='partner_id.hotel_preferences', readonly=False)
    guest_tier_id = fields.Many2one(related='partner_id.hotel_tier_id', string="Loyalty Tier")
    guest_tier_benefits = fields.Text(related='partner_id.hotel_tier_benefits')
    guest_nights = fields.Integer(related='partner_id.hotel_nights')
    bill_to_partner_id = fields.Many2one(
        'res.partner', string="Bill To", tracking=True,
        help="Company paying the room charges. Extras stay with the guest.")
    source = fields.Selection(BOOKING_SOURCES, default='phone', required=True)
    channel_reservation_ids = fields.One2many('hotel.channel.reservation', 'booking_id', string="Site Reservations")
    channel_id = fields.Many2one(
        'hotel.channel', string="Booking Site", compute='_compute_channel', store=True, index=True)
    channel_ref = fields.Char(string="Site Reference", compute='_compute_channel_ref')
    channel_overbooked = fields.Boolean(compute='_compute_channel_ref')
    pricelist_id = fields.Many2one('product.pricelist', string="Rate Plan", tracking=True)
    cancel_policy_id = fields.Many2one(
        'hotel.cancel.policy', tracking=True, compute='_compute_cancel_policy_id', store=True, readonly=False)
    hold_expiry = fields.Datetime(
        default=lambda self: fields.Datetime.now() + timedelta(days=1),
        help="A tentative booking is released after this time.")
    line_ids = fields.One2many('hotel.booking.line', 'booking_id', string="Rooms", copy=True)
    check_in = fields.Datetime(compute='_compute_stay', store=True, index=True)
    check_out = fields.Datetime(compute='_compute_stay', store=True, index=True)
    room_count = fields.Integer(compute='_compute_stay', store=True)
    adults = fields.Integer(compute='_compute_stay', store=True)
    children = fields.Integer(compute='_compute_stay', store=True)
    room_ids = fields.Many2many('hotel.room', string="Room Numbers", compute='_compute_rooms')
    room_type_ids = fields.Many2many('hotel.room.type', string="Room Types", compute='_compute_rooms')
    room_type_names = fields.Char(compute='_compute_rooms')
    unassigned_count = fields.Integer(string="Rooms to Assign", compute='_compute_rooms')
    nights = fields.Integer(compute='_compute_rooms')
    has_day_use = fields.Boolean(compute='_compute_rooms')
    folio_id = fields.Many2one('sale.order', string="Folio", copy=False, readonly=True)
    folio_line_ids = fields.One2many(related='folio_id.order_line', string="Charges")
    invoice_count = fields.Integer(related='folio_id.invoice_count')
    deposit_payment_ids = fields.One2many('account.payment', 'hotel_booking_id', string="Deposits")
    payment_count = fields.Integer(compute='_compute_payment_count')
    amount_total = fields.Monetary(compute='_compute_amounts')
    amount_paid = fields.Monetary(compute='_compute_amounts')
    amount_due = fields.Monetary(compute='_compute_amounts')
    amount_guest_due = fields.Monetary(compute='_compute_amount_guest_due')
    amount_stay = fields.Monetary(
        string="Stay Total", compute='_compute_amount_to_pay',
        help="Posted charges plus the nights still to be posted, taxes included.")
    hotel_upsell_amount = fields.Monetary(
        string="Extra Sales", readonly=True, copy=False,
        help="What the guest added after booking (better room, early or late hours, extras), before taxes.")
    amount_to_pay = fields.Monetary(
        string="To Pay", compute='_compute_amount_to_pay',
        help="What the guest still pays for the whole stay. Negative: refund the guest.")
    stay_rules_override = fields.Boolean(
        string="Override Stay Rules", tracking=True, groups='hotel_base.group_hotel_manager',
        help="Confirm this booking although it breaks a minimum stay or a date closed to arrival or departure.")
    blacklist_override = fields.Boolean(
        string="Accept Blacklisted Guest", tracking=True, copy=False, groups='hotel_base.group_hotel_manager',
        help="Confirm and check in this booking although the guest is blacklisted. The change is logged in the chatter.")
    stay_rule_warning = fields.Text(compute='_compute_stay_rule_warning')
    special_requests = fields.Text()
    note = fields.Html(string="Internal Notes")
    guest_signature = fields.Binary(copy=False, attachment=True)
    guest_signed_by = fields.Char(string="Signed By", copy=False)
    arrival_time = fields.Char(string="Expected Arrival", copy=False)
    guest_ids = fields.Many2many(
        'res.partner', 'hotel_booking_guest_rel', 'booking_id', 'partner_id', string="Other Guests", copy=False,
        help="Everyone staying besides the main guest. Their identity is kept on their own contact.")
    online_checkin_date = fields.Datetime(
        string="Checked In Online", copy=False, readonly=True,
        help="When the guest gave their details and signed the registration card online.")
    sent_template_ids = fields.Many2many(
        'mail.template', string="Guest Messages Sent", copy=False, readonly=True,
        help="Each guest message goes out once per booking.")
    review_rating = fields.Selection(
        [('0', "Not rated"), ('1', "Poor"), ('2', "Fair"), ('3', "Good"), ('4', "Very good"), ('5', "Excellent")],
        string="Rating", copy=False, groups=MANAGER)
    review_text = fields.Text(string="Review", copy=False, groups=MANAGER)
    review_date = fields.Datetime(string="Reviewed On", copy=False, readonly=True, groups=MANAGER)
    closed_on = fields.Datetime(string="Cancelled / No-show On", copy=False, readonly=True)
    guest_lantern = fields.Json(string="Lantern", compute='_compute_guest_lantern')
    sky_story = fields.Json(string="Stay", compute='_compute_sky_story', help="The stay on the sky ribbon, with what happens in it.")
    sky_strip = fields.Json(string="Nights", compute='_compute_sky_strip', help="Days and nights of the stay, for lists and cards.")
    next_step = fields.Char(compute='_compute_next_step')
    guest_services = fields.Json(compute='_compute_guest_services')
    request_ids = fields.One2many('hotel.request', 'booking_id', string="Guest Requests")

    @api.depends('line_ids.check_in', 'line_ids.check_out', 'line_ids.adults', 'line_ids.children')
    def _compute_stay(self):
        for booking in self:
            lines = booking.line_ids
            booking.check_in = min(lines.mapped('check_in'), default=False)
            booking.check_out = max(lines.mapped('check_out'), default=False)
            booking.room_count = len(lines)
            booking.adults = sum(lines.mapped('adults'))
            booking.children = sum(lines.mapped('children'))

    @api.depends('state', 'line_ids.check_in', 'line_ids.check_out', 'line_ids.room_type_id', 'line_ids.stay_type')
    def _compute_stay_rule_warning(self):
        for booking in self:
            booking.stay_rule_warning = booking.state == 'draft' and "\n".join(
                booking._hotel_tz().line_ids._hotel_stay_rule_errors()) or False

    @api.depends('channel_reservation_ids.channel_id')
    def _compute_channel(self):
        for booking in self:
            booking.channel_id = booking.channel_reservation_ids.channel_id[:1]

    @api.depends('channel_reservation_ids.external_ref', 'channel_reservation_ids.state')
    def _compute_channel_ref(self):
        for booking in self:
            reservations = booking.channel_reservation_ids
            booking.channel_ref = ", ".join(reservations.mapped('external_ref'))
            booking.channel_overbooked = 'overbooked' in reservations.mapped('state')

    @api.depends('name', 'partner_id.name')
    def _compute_display_name(self):
        """Guest first: people look for a name in breadcrumbs, the calendar and links."""
        for booking in self:
            booking.display_name = " · ".join(filter(None, (
                booking.partner_id.name, self.env._("New booking") if booking.name == '/' else booking.name)))

    @api.depends('line_ids.room_id', 'line_ids.room_type_id.name', 'line_ids.nights', 'line_ids.stay_type')
    def _compute_rooms(self):
        for booking in self:
            lines = booking.line_ids
            booking.room_ids = lines.room_id
            booking.room_type_ids = lines.room_type_id
            booking.room_type_names = ", ".join(lines.room_type_id.mapped('display_name'))
            booking.unassigned_count = len(lines.filtered(lambda line: not line.room_id))
            booking.nights = max(lines.mapped('nights'), default=0)
            booking.has_day_use = 'day_use' in lines.mapped('stay_type')

    def _group_expand_state(self, states, domain):
        """Kanban columns: every step of a stay, unless the list is already filtered on the status."""
        steps = () if any(condition.field_expr == 'state' for condition in Domain(domain).iter_conditions()) else (
            'draft', 'confirmed', 'checked_in', 'checked_out')
        return [state for state, _label in BOOKING_STATES if state in states or state in steps]

    @api.depends('pricelist_id', 'company_id')
    def _compute_cancel_policy_id(self):
        for booking in self:
            booking.cancel_policy_id = booking.pricelist_id.hotel_cancel_policy_id or booking.company_id.hotel_cancel_policy_id

    @api.depends('deposit_payment_ids')
    def _compute_payment_count(self):
        for booking in self:
            booking.payment_count = len(booking.deposit_payment_ids)

    @api.depends('folio_id.amount_total', 'deposit_payment_ids.amount', 'deposit_payment_ids.state')
    def _compute_amounts(self):
        """Extension point: hotel_pos adds POS room charges here."""
        for booking in self:
            payments = booking.deposit_payment_ids.filtered(lambda p: p.state in ('in_process', 'paid'))
            paid = sum(p.amount if p.payment_type == 'inbound' else -p.amount for p in payments)
            booking.amount_total = booking.folio_id.amount_total
            booking.amount_paid = paid
            booking.amount_due = booking.amount_total - paid

    @api.depends('amount_due', 'bill_to_partner_id', 'folio_id.order_line.price_total')
    def _compute_amount_guest_due(self):
        """The guest's share of the balance: room charges belong to the bill-to company, if any."""
        for booking in self:
            due = booking.amount_due
            if booking.bill_to_partner_id:  # the folio's part of it is what the guest's own invoice will say
                due += booking._hotel_lines_total(booking.folio_id.order_line.filtered(
                    lambda line: not line.display_type and not line.hotel_booking_line_id)) - booking.folio_id.amount_total
            booking.amount_guest_due = booking.currency_id.round(due)

    def _hotel_lines_total(self, lines):
        """Folio ``lines`` with their taxes, rounded together as the folio and the invoice round them. Adding up each
        line's own rounded total can be a cent off."""
        AccountTax = self.env['account.tax']
        base_lines = [line._prepare_base_line_for_taxes_computation() for line in lines]
        AccountTax._add_tax_details_in_base_lines(base_lines, self.company_id)
        AccountTax._round_base_lines_tax_details(base_lines, self.company_id)
        return AccountTax._get_tax_totals_summary(base_lines, self.currency_id, self.company_id)['total_amount_currency']

    @api.depends('state', 'amount_guest_due', 'line_ids.price_total')
    def _compute_amount_to_pay(self):
        for booking in self:
            closed = booking.state in ('checked_out', 'cancelled', 'no_show')
            booking.amount_stay = booking.amount_total + (0.0 if closed else booking._hotel_unposted_total())
            booking.amount_to_pay = booking._hotel_amount_to_pay()

    def _hotel_tz(self):
        """The booking in the hotel's timezone, for dates shown to guests."""
        return self.with_context(tz=self.company_id._hotel_tz_name())

    def _hotel_taxed(self, product, price, quantity=1.0):
        """Total of ``quantity`` of ``product`` at ``price``, taxes included. A confirmed booking keeps the fiscal
        position of its folio: what the guest accepted does not change when the guest's country is edited later."""
        self.ensure_one()
        return product.with_company(self.company_id)._hotel_taxed(
            price, quantity, self.partner_id, self.folio_id.fiscal_position_id if self.folio_id else None)

    def _hotel_unposted_total(self):
        """Charges of the stay that are agreed but not on the folio yet, taxes included."""
        self.ensure_one()
        total = 0.0
        for line in self.line_ids:
            posted = self.folio_id.order_line.filtered(
                lambda sol: sol.hotel_booking_line_id == line and sol.product_id.hotel_product_type in ('room_night', 'day_use'))
            # Compared before taxes, night by night: the folio rounds each posted night, which must not leave a cent open
            if len(posted) >= (line.nights or 1):
                continue
            billed = sum(sol.price_unit * sol.product_uom_qty for sol in posted)
            if billed:
                billed = self._hotel_taxed(line.room_type_id.product_id, billed)
            total += max(line._hotel_price_taxed() - billed, 0.0)
        return total

    def _hotel_amount_to_pay(self):
        """What the guest still has to pay for the whole stay. Negative on a closed booking: a refund is due."""
        self.ensure_one()
        if self.state in ('checked_out', 'cancelled', 'no_show'):
            return self.amount_guest_due
        unposted = 0.0 if self.bill_to_partner_id else self._hotel_unposted_total()
        return self.currency_id.round(max(self.amount_guest_due + unposted, 0.0))

    @api.onchange('partner_id')
    def _onchange_partner_id_blacklist(self):
        if self.partner_id.hotel_is_blacklisted:
            return {'warning': {
                'title': self.env._("Blacklisted guest"),
                'message': self.partner_id.hotel_blacklist_reason or self.env._("This guest is on the blacklist."),
            }}

    @api.onchange('partner_id')
    def _onchange_partner_id_member_rate(self):
        if self.state == 'draft' and (member_rate := self.partner_id.hotel_tier_id.pricelist_id):
            self.pricelist_id = member_rate

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hotel.booking') or '/'
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------
    def _hotel_check_state(self, *states):
        if invalid := self.filtered(lambda booking: booking.state not in states):
            raise UserError(self.env._(
                "%(booking)s is %(state)s; this action is not possible in that state.",
                booking=invalid[0].name, state=dict(BOOKING_STATES)[invalid[0].state]))

    def _hotel_check_blacklist(self):
        for booking in self.filtered(lambda b: b.partner_id.hotel_is_blacklisted and not b.sudo().blacklist_override):
            raise UserError(self.env._(
                "%(guest)s is blacklisted: %(reason)s\nA hotel manager can accept this booking with the "
                "\"Accept Blacklisted Guest\" switch on the booking.",
                guest=booking.partner_id.name, reason=booking.partner_id.hotel_blacklist_reason or '-'))

    def action_confirm(self):
        self._hotel_check_state('draft')
        self._hotel_check_blacklist()
        if empty := self.filtered(lambda booking: not booking.line_ids):
            raise UserError(self.env._("Add at least one room to %(booking)s.", booking=empty[0].name))
        # Managers may enter stays that already started (guests in house at go-live).
        if not self.env.su and not self.env.user.has_group('hotel_base.group_hotel_manager'):
            today = self.env['hotel.booking.line']._hotel_datetime(self.env.company._hotel_today(), 0)
            if past := self.filtered(lambda booking: booking.check_in < today):
                raise UserError(self.env._(
                    "The arrival date of %(booking)s is in the past. Correct it, or ask a hotel manager to confirm.",
                    booking=past[0].name))
        for booking in self.filtered(lambda booking: not booking.sudo().stay_rules_override):
            if errors := booking._hotel_tz().line_ids._hotel_stay_rule_errors():
                how = self.env._("Ask a hotel manager: in the walk-in screen a manager can still pick a room type that breaks a rule.") \
                    if self.env.context.get('hotel_walkin') else self.env._(
                        "A hotel manager can tick 'Override Stay Rules' on the booking to confirm it anyway.")
                raise UserError("\n".join(errors + [how]))
        self.line_ids._check_availability()
        self.write({'state': 'confirmed', 'hold_expiry': False})
        self.line_ids._hotel_freeze_prices()
        for booking in self:
            booking.folio_id = self.env['sale.order'].create({
                'partner_id': booking.partner_id.id,
                'company_id': booking.company_id.id,
                'user_id': booking.user_id.id,
                'client_order_ref': booking.name,
                'hotel_booking_id': booking.id,
                **({'pricelist_id': booking.pricelist_id.id} if booking.pricelist_id else {}),
            })
        self.folio_id.action_confirm()
        self._hotel_send_guest_message('confirmation')

    def action_check_in(self):
        self.filtered(lambda booking: booking.state == 'draft').action_confirm()
        self._hotel_check_state('confirmed')
        self._hotel_check_blacklist()
        today = self.env.company._hotel_today()
        for booking in self:
            if booking.line_ids.filtered(lambda line: not line.room_id):
                raise UserError(self.env._("Assign a room to every line of %(booking)s before check-in.", booking=booking.name))
            if not booking.partner_id.hotel_id_number:
                raise UserError(self.env._(
                    "Record the ID number of %(guest)s before check-in.", guest=booking.partner_id.display_name))
            if booking.company_id._hotel_clock(booking.check_in).date() > today:
                raise UserError(self.env._(
                    "%(booking)s arrives later. Change the dates to check in early.", booking=booking.name))
        self.line_ids._check_room_vacated()
        self.write({'state': 'checked_in'})
        self._hotel_tell_desk('check_in', self.env._("Checked in"))
        now = fields.Datetime.now()
        self.env['sale.order.line'].create(self.line_ids.filtered(
            lambda line: line.stay_type == 'night' and now < line.check_in,
        )._hotel_company_charge_vals('hotel_early_checkin_product_id'))
        self._hotel_send_guest_message('welcome')
        if len(self) == 1 and self.online_checkin_date:
            # Signed online: hand the guest the printed card with their signature.
            return self.env.ref('hotel_base.action_report_hotel_registration_card').report_action(self)

    def action_check_out(self):
        """Post the remaining charges, then check out if the guest's share of the balance is settled.
        Otherwise open the payment dialog, which checks out once the payment is registered."""
        self._hotel_check_state('checked_in')
        # A guest who checks out online leaves at the time they started: paying does not make them late.
        now = self.env.context.get('hotel_leaving_at') or fields.Datetime.now()
        self.env['sale.order.line'].create(self.line_ids._hotel_checkout_vals(now))
        if due := self.filtered(lambda b: b.currency_id.compare_amounts(b.amount_guest_due, 0) > 0):
            if len(self) > 1:
                raise UserError(self.env._("Settle the balance of %(booking)s before check-out.", booking=due[0].name))
            return {
                **self.env['ir.actions.act_window']._for_xml_id('hotel_base.action_hotel_payment_wizard'),
                'context': {'default_booking_id': self.id, 'default_checkout': True, 'dialog_size': 'medium'},
            }
        self.write({'state': 'checked_out'})
        self.line_ids.room_id.housekeeping_state = 'dirty'
        self._hotel_invoice()
        self._hotel_after_checkout()
        self._hotel_tell_desk('check_out', self.env._("Checked out"))
        # Of a group: not the organiser once per unnamed room, and nobody when the organiser pays everything
        for booking in self.filtered(lambda b: not b.group_id or b.group_guest_name and b.group_id.billing != 'organiser'):
            booking._hotel_push_guest(
                lambda _: _("Your bill is ready"), lambda _: _("Thank you for staying with us. Have a safe journey."), '#bill')

    def action_cancel(self, penalty=None):
        """Cancel and post the policy charge; ``penalty`` overrides the policy (cancel dialog)."""
        self._hotel_check_state('draft', 'confirmed')
        confirmed = self.filtered(lambda booking: booking.state == 'confirmed')
        for booking in self:
            booking._hotel_close(
                booking._hotel_penalty() if penalty is None else penalty, self.env._("Cancellation charge"))
        self.write({'state': 'cancelled', 'closed_on': fields.Datetime.now()})
        confirmed._hotel_send_guest_message('cancellation')  # an unpaid hold that lapses was never confirmed

    def action_mark_no_show(self):
        self._hotel_check_state('confirmed')
        today = self.env.company._hotel_today()
        if early := self.filtered(lambda b: fields.Datetime.context_timestamp(b._hotel_tz(), b.check_in).date() > today):
            raise UserError(self.env._(
                "%(booking)s arrives later: it cannot be a no-show yet. Cancel it if the guest is not coming.",
                booking=early[0].name))
        for booking in self:
            booking._hotel_close(booking._hotel_penalty(no_show=True), self.env._("No-show charge"))
        self.write({'state': 'no_show', 'closed_on': fields.Datetime.now()})

    def _hotel_service_price(self, product):
        """Unit price of a service for this booking, before taxes: the one its rate plan gives."""
        pricelist = self.folio_id.pricelist_id or self.pricelist_id
        return pricelist._get_product_price(product, 1.0) if pricelist and product else product.lst_price

    def _hotel_add_service(self, product, quantity, price_unit=None, service_date=None):
        """Post a service on the folio; without ``price_unit`` the folio's rate plan prices it."""
        self.ensure_one()
        if self.state not in ('confirmed', 'checked_in'):
            raise UserError(self.env._("Services can be added to confirmed or in-house bookings only."))
        vals = {
            'order_id': self.folio_id.id,
            'product_id': product.id,
            'product_uom_qty': quantity,
            'hotel_service_date': service_date or self.company_id._hotel_today(),
        }
        if price_unit is not None:
            vals['price_unit'] = price_unit
        return self.env['sale.order.line'].create(vals)

    def _hotel_open_outlets(self):
        """Names of the outlets with an order of this stay that is still open. Extension point: hotel_pos."""
        return []

    def _hotel_extra_charges(self):
        """[(date, label, amount)] charged to the stay outside its folio. Extension point: hotel_pos."""
        return []

    def _hotel_after_checkout(self):
        """Hook called after check-out (hotel_housekeeping creates cleaning tasks)."""
        # Towels and wake-up calls end with the stay; a taxi, luggage help or a repair does not.
        self.request_ids.filtered(lambda request: request.team == 'housekeeping' or request.type_id.rings).action_cancel()
        self._hotel_send_guest_message('thankyou')

    def action_auto_assign_rooms(self):
        Room = self.env['hotel.room']
        for line in self.line_ids.filtered(lambda line: not line.room_id):
            line.room_id = Room._get_available_rooms(line.room_type_id, line.check_in, line.check_out, [line.id])[:1]
        if missing := self.line_ids.filtered(lambda line: not line.room_id):
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'type': 'warning',
                'message': self.env._("No free room for: %(types)s", types=", ".join(missing.room_type_id.mapped('name'))),
            }}

    # ------------------------------------------------------------------
    # Charges, invoices and payments
    # ------------------------------------------------------------------
    def _hotel_penalty(self, no_show=False):
        """Cancellation (or no-show) charge of the booking's policy. Tentative bookings are free."""
        self.ensure_one()
        policy = self.cancel_policy_id
        if self.state == 'draft' or not policy:
            return 0.0
        if no_show:
            kind, value = policy.noshow_penalty_type, policy.noshow_penalty_value
        elif policy.free_cancel_days and (
                self.company_id._hotel_clock(self.check_in).date()
                - self.company_id._hotel_today()).days >= policy.free_cancel_days:
            return 0.0
        else:
            kind, value = policy.penalty_type, policy.penalty_value
        if kind == 'percent':
            return sum(self.line_ids.mapped('price_total')) * value / 100
        if kind == 'nights':
            return sum(line.price_total * min(value, line.nights or 1) / (line.nights or 1) for line in self.line_ids)
        return 0.0

    def _hotel_penalty_taxes(self):
        """Taxes of a cancellation / no-show charge: the ones of the stay, as the folio applies them."""
        self.ensure_one()
        product = self.line_ids[:1].room_type_id.product_id.with_company(self.company_id)
        return self.folio_id.fiscal_position_id.map_tax(product.taxes_id._filter_taxes_by_company(self.company_id))

    def _hotel_penalty_taxed(self, penalty):
        """Charge of ``penalty`` with the taxes it is posted with (the guest is not refunded tax on it)."""
        self.ensure_one()
        taxes = self._hotel_penalty_taxes()
        return taxes.compute_all(penalty, self.currency_id, 1.0, partner=self.partner_id)['total_included']

    def _hotel_close(self, penalty, label):
        """Post and invoice a cancellation / no-show charge, or cancel the empty folio."""
        self.ensure_one()
        if self.currency_id.compare_amounts(penalty, 0) > 0:
            self.env['sale.order.line'].create({
                'order_id': self.folio_id.id,
                'product_id': self.env.ref('hotel_base.product_hotel_penalty').id,
                'name': f"{label} - {self.name}",
                'price_unit': penalty,
                'tax_ids': [Command.set(self._hotel_penalty_taxes().ids)],
            })
            self._hotel_invoice()
        elif self.folio_id and not self.folio_id.order_line:
            self.folio_id._action_cancel()

    def _hotel_invoice(self):
        """Invoice the folio (room charges to the bill-to company, extras to the guest) and apply payments."""
        for booking in self.filtered('folio_id'):
            # The front desk invoices without holding accounting rights: only this hotel action runs as superuser.
            booking.folio_id.sudo()._hotel_create_invoices(booking.bill_to_partner_id).action_post()
        self._hotel_reconcile_payments()

    def _hotel_reconcile_payments(self):
        """Reconcile the booking's posted payments with its open invoices of the same customer."""
        for booking in self.sudo():
            booking.deposit_payment_ids._hotel_apply_to(booking.folio_id.invoice_ids)

    def _hotel_register_payment(self, amount, journal, memo=None, group=None):
        """Register a posted customer payment (deposit or settlement) on the booking; a negative
        ``amount`` refunds the guest. Applied to open invoices of the booking. Returns the payment.
        With ``group`` (hotel.group of this booking) it is the organiser's payment for the whole group: it counts
        on the group's bill, not on this room's."""
        self.ensure_one()
        if self.currency_id.is_zero(amount):
            raise UserError(self.env._("Enter a payment amount."))
        if amount < 0:
            # Only money paid above what the whole stay costs the guest goes back to them
            if group:
                owed = group.amount_due
            else:
                owed = self.amount_guest_due
                if self.state not in ('checked_out', 'cancelled', 'no_show') and not self.bill_to_partner_id:
                    owed += self._hotel_unposted_total()
            if self.currency_id.compare_amounts(-amount, max(-owed, 0.0)) > 0:
                raise UserError(self.env._(
                    "%(amount)s is more than can be refunded (%(most)s). Enter at most that.",
                    amount=self._hotel_money(-amount), most=self._hotel_money(max(-owed, 0.0))))
        else:
            to_pay = group.amount_due if group else self.amount_to_pay
            if self.currency_id.compare_amounts(amount, to_pay) > 0:
                raise UserError(self.env._(
                    "%(amount)s is more than the guest owes (%(due)s). Enter at most the amount due.",
                    amount=format_amount(self.env, amount, self.currency_id),
                    due=format_amount(self.env, max(to_pay, 0.0), self.currency_id)))
        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'inbound' if amount > 0 else 'outbound',
            'partner_type': 'customer',
            'partner_id': (group.partner_id if group else self.partner_id).id,
            'amount': abs(amount),
            'journal_id': journal.id,
            'memo': memo or (group.reference if group else self.name),
            'hotel_group_id' if group else 'hotel_booking_id': (group or self).id,
            # cash finds its shift when it is posted; cards go on without one
            'hotel_shift_id': journal.type != 'cash' and self.env['hotel.shift']._hotel_current(self.company_id).id,
        })
        payment.action_post()
        if group:
            group._reconcile()
        else:
            self._hotel_reconcile_payments()
        said = self.env._("Paid %s", self._hotel_money(amount)) if amount > 0 \
            else self.env._("Refunded %s", self._hotel_money(-amount))
        if group:
            self.env['hotel.frontdesk']._hotel_live('payment', said, group.display_name, record=group, tone='success', quiet=True)
        else:
            self._hotel_tell_desk('payment', said)
        return payment

    # ------------------------------------------------------------------
    # Night audit and scheduled jobs
    # ------------------------------------------------------------------
    @api.model
    def _hotel_night_audit(self, audit_date=None):
        """Close ``audit_date`` (default today): post its room nights for in-house guests, mark unarrived
        night bookings as no-shows and release expired holds. Idempotent."""
        audit_date = audit_date or self.env.company._hotel_today()
        next_day = audit_date + timedelta(days=1)
        hotel = [('company_id', 'in', self.env.companies.ids)]  # the system user is not held back by record rules
        self.search(hotel + [('state', '=', 'checked_in')]).line_ids._hotel_post_nights(next_day)
        self.search(hotel + [
            ('state', '=', 'confirmed'), ('line_ids.stay_type', '=', 'night'),
            ('check_in', '<', self.env['hotel.booking.line']._hotel_datetime(next_day, 0)),
        ]).action_mark_no_show()
        self._hotel_release_expired_holds()
        self.env.companies.sudo().hotel_last_audit_date = audit_date

    @api.model
    def _hotel_release_expired_holds(self):
        self.search([('state', '=', 'draft'), ('hold_expiry', '<=', fields.Datetime.now())]).action_cancel()

    @api.model
    def action_run_night_audit(self):
        # The menu is the managers' only; a direct call must be refused as well
        if not self.env.su and not self.env.user.has_group('hotel_base.group_hotel_manager'):
            raise AccessError(self.env._("Only a hotel manager can run the night audit."))
        # the current hotel, also when the switcher has several active: the report shows one hotel
        audit_date = self.env.company._hotel_today()
        self.with_context(allowed_company_ids=self.env.company.ids)._hotel_night_audit(audit_date)
        return self.env.ref('hotel_base.action_report_night_audit').report_action(
            None, data={'audit_date': fields.Date.to_string(audit_date)})

    @api.model
    def _cron_night_audit(self):
        """Daily: every hotel closes its own yesterday, unless that night is closed already."""
        def close(env):
            yesterday = fields.Date.context_today(env['hotel.booking']) - timedelta(days=1)
            if (env.company.hotel_last_audit_date or date.min) < yesterday:
                env['hotel.booking']._hotel_night_audit(yesterday)
        self.env['hotel.owner.report']._each_hotel(self.env._("Night audit"), close)

    @api.model
    def _cron_hourly(self):
        """Hourly: release expired holds, mark day-use bookings not arrived after the grace period and send
        the pre-arrival messages."""
        self._hotel_release_expired_holds()
        self._hotel_send_prearrival()
        self._hotel_cron_rooms_ready()
        self.env['hotel.foreign.guest']._hotel_remind()
        now = fields.Datetime.now()
        for company in self.env['res.company'].search([]):
            self.with_company(company).search([
                ('company_id', '=', company.id), ('state', '=', 'confirmed'),
                ('line_ids', 'not any', [('stay_type', '=', 'night')]),
                ('check_in', '<', now - timedelta(minutes=company.hotel_dayuse_grace_minutes)),
            ]).action_mark_no_show()

    # ------------------------------------------------------------------
    # Guest messages and online check-in
    # ------------------------------------------------------------------
    def _hotel_guest_links(self):
        """Links shown in guest messages, e.g. {'checkin': url, 'review': url}. hotel_website provides them."""
        return {}

    def _hotel_mail_offers(self):
        """[(name, text, price)] of the best offers for the pre-arrival message. hotel_website provides them."""
        return []

    def _hotel_mail_facts(self):
        """[(label, value)] of the stay for guest messages, in the hotel's time and the reader's language."""
        self.ensure_one()
        _ = self.env._
        tz = self.company_id._hotel_tz_name()

        def when(value):
            return format_datetime(self.env, value, tz=tz, dt_format=f'{GUEST_DATE}, HH:mm')
        rooms = ", ".join(f"{line.room_type_id.name} {line.room_id.name}" if line.room_id else line.room_type_id.name
                          for line in self.line_ids)
        guests = _("%s adults", self.adults) if self.adults != 1 else _("1 adult")
        if self.children:
            guests += ", " + (_("%s children", self.children) if self.children != 1 else _("1 child"))
        return [(_("Booking"), self.name), (_("Arrival"), when(self.check_in)), (_("Departure"), when(self.check_out)),
                (_("Rooms") if len(self.line_ids) > 1 else _("Room"), rooms), (_("Guests"), guests)]

    def _hotel_money(self, amount):
        """Amount as guests read it everywhere: $17.83, no space."""
        return self.company_id._hotel_money(amount)

    def _hotel_mail_money_facts(self):
        """[(label, value)] of what the stay costs and how long it can be cancelled free, for the confirmation."""
        self.ensure_one()
        _ = self.env._
        facts = [(_("Total, tax included"), self._hotel_money(self.amount_stay))]
        if self.amount_paid:
            facts.append((_("Paid"), self._hotel_money(self.amount_paid)))
        policy = self.cancel_policy_id
        if policy:
            last_day = fields.Datetime.context_timestamp(self._hotel_tz(), self.check_in).date() - timedelta(days=policy.free_cancel_days)
            facts.append((_("Free cancellation"), _("Until %s", format_date(self.env, last_day, date_format=GUEST_DATE))
                          if policy.free_cancel_days else _("Non-refundable")))
        return facts

    def _hotel_online_checkin_open(self):
        """Online check-in runs from the set number of days before arrival until the front desk checks in."""
        self.ensure_one()
        booking = self._hotel_tz()
        arrival = fields.Datetime.context_timestamp(booking, self.check_in).date()
        return self.state == 'confirmed' and fields.Date.context_today(booking) >= (
            arrival - timedelta(days=self.company_id.hotel_online_checkin_days))

    def _hotel_guest_invoices(self):
        """The posted invoices made out to the guest, not those of a company that pays."""
        self.ensure_one()
        return self.folio_id.invoice_ids.filtered(lambda move: move.state == 'posted' and move.partner_id == self.partner_id)

    def _hotel_message_attachments(self, key):
        """[(file name, content)] to attach to a guest message: the thank-you carries the guest's own invoices."""
        invoices = self._hotel_guest_invoices() if key == 'thankyou' else ()
        return [(f"{invoice.name.replace('/', '-')}.pdf",
                 self.env['ir.actions.report'].sudo()._render_qweb_pdf('account.account_invoices', invoice.ids)[0])
                for invoice in invoices]

    def _hotel_send_guest_message(self, key):
        """Email a guest message (see GUEST_MESSAGES) once per booking, when the hotel has it switched on.
        It is logged in the chatter."""
        xmlid, switch = GUEST_MESSAGES[key]
        template = self.env.ref(xmlid, raise_if_not_found=False)
        if not template:
            return
        for booking in self.filtered(lambda b: b.partner_id.email and b.company_id[switch]):
            if template in booking.sent_template_ids:
                continue
            booking.sent_template_ids = [Command.link(template.id)]
            # A guest who books, cancels or checks out online is the author of their own message: it must still reach them.
            booking.message_post_with_source(template, subtype_xmlid='mail.mt_comment', notify_author_mention=True, attachment_ids=[
                Command.create({'name': name, 'raw': raw, 'res_model': 'mail.compose.message'})
                for name, raw in booking._hotel_message_attachments(key)])

    @api.model
    def _hotel_send_prearrival(self):
        """Pre-arrival message as online check-in opens, for confirmed bookings arriving later."""
        template = self.env.ref(GUEST_MESSAGES['prearrival'][0], raise_if_not_found=False)
        for company in self.env['res.company'].search([('hotel_msg_prearrival', '=', True)]):
            Line = self.env['hotel.booking.line'].with_company(company).with_context(tz=company._hotel_tz_name())
            opens_until = company._hotel_today() + timedelta(days=company.hotel_online_checkin_days + 1)
            self.with_company(company).search([
                ('company_id', '=', company.id), ('state', '=', 'confirmed'), ('partner_id.email', '!=', False),
                ('check_in', '>', fields.Datetime.now()), ('check_in', '<', Line._hotel_datetime(opens_until, 0)),
                ('sent_template_ids', 'not in', template.ids),
            ])._hotel_send_guest_message('prearrival')

    def _hotel_whatsapp_number(self):
        """The guest's phone in international digits, as wa.me wants it."""
        phone = (self.partner_id.phone or '').strip()
        digits = re.sub(r'\D', '', phone)
        if phone.startswith('+') or not digits:
            return digits
        if digits.startswith('00'):
            return digits[2:]
        country = self.partner_id.country_id or self.company_id.country_id
        return f"{country.phone_code or ''}{digits.lstrip('0')}"

    def action_whatsapp(self):
        """Click-to-chat: opens WhatsApp on this computer with the guest's number and the message of the stay's
        current step filled in. The hotel has no WhatsApp connection: the receptionist presses Send in WhatsApp."""
        self.ensure_one()
        number = self._hotel_whatsapp_number()
        if not number:
            raise UserError(self.env._("Add the guest's phone number first."))
        key = {
            'confirmed': 'prearrival' if self._hotel_online_checkin_open() else 'confirmation',
            'checked_in': 'welcome', 'checked_out': 'thankyou', 'cancelled': 'cancellation',
        }.get(self.state, 'confirmation')
        template = self.env.ref(GUEST_MESSAGES[key][0])
        body = template._render_field('body_html', self.ids, compute_lang=True)[self.id]
        return {
            'type': 'ir.actions.act_url', 'target': 'new',
            'url': f"https://wa.me/{number}?{urlencode({'text': html2plaintext(body)})}",
        }

    # ------------------------------------------------------------------
    # The guest's lantern and the sky of the stay
    # ------------------------------------------------------------------
    def _hotel_lantern_key(self):
        """Key of the lantern this booking always gets (tools/lantern.py); the reference cannot be read from it."""
        self.ensure_one()
        return hmac(self.env(su=True), 'hotel-lantern', self.name)[:16]

    def _hotel_lantern(self):
        """{'url', 'png', 'name'} of the booking's lantern. Emails use the PNG with the full address."""
        key = self._hotel_lantern_key()
        return {'url': f'/hotel/lantern/{key}.svg', 'png': f'{self.get_base_url()}/hotel/lantern/{key}.png', 'name': lantern.name(key)}

    def _hotel_moments(self):
        """Moments of the stay pinned on the sky ribbon (see tools/sky.py). Extension point: extras, requests, orders."""
        self.ensure_one()
        _ = self.env._
        rooms = ", ".join(self.line_ids.room_id.mapped('name'))
        moments = [{'at': self.check_in, 'key': 'arrival', 'icon': 'fa-key', 'label': _("Check-in"), 'detail': rooms and _("Room %s", rooms)},
                   {'at': self.check_out, 'key': 'departure', 'icon': 'fa-sign-out', 'label': _("Check-out"), 'detail': ''}]
        # Requests with a time of their own, those still open and those of the last day: the ribbon stays readable
        yesterday = fields.Datetime.now() - timedelta(days=1)
        requests = self.request_ids.filtered(lambda request: request.state != 'cancelled' and (
            request.wanted_at or request.state in OPEN_STATES or request.done_on > yesterday))
        moments += [{'at': request.wanted_at or request.create_date, 'key': f'request-{request.id}', 'icon': request.type_id.icon,
                     'label': request._hotel_label(), 'detail': ''} for request in requests]
        # Services put on the bill during the stay, at that minute; what was added together is one moment
        services = self._hotel_service_lines() - requests.folio_line_id
        for minute, lines in services.grouped(lambda line: line.create_date.replace(second=0, microsecond=0)).items():
            moments.append({'at': minute, 'key': f'service-{lines[0].id}', 'icon': 'fa-plus', 'label': lines[0].product_id.name,
                            'detail': _("and %s more", len(lines) - 1) if len(lines) > 1 else ''})
        return moments

    def _hotel_service_lines(self):
        """Folio lines pinned on the ribbon at the minute they were added. Extension point: a module that pins one better drops it."""
        return self.folio_id.order_line.filtered(
            lambda line: line.product_id.hotel_product_type == 'service' and self.check_in < line.create_date < self.check_out)

    def _hotel_sky_story(self):
        """Data of the sky ribbon for this stay."""
        self.ensure_one()
        return sky.story(self.env, self.company_id, self.check_in, self.check_out, self._hotel_moments())

    def _hotel_first_evening(self):
        """Sun and moon of the first evening in words, for guest messages."""
        return sky.first_evening(self.env, self._hotel_sky_story())

    @api.depends('name', 'state')
    def _compute_guest_lantern(self):
        """The guest lights the lantern by booking; a cancelled stay keeps it dark."""
        for booking in self:
            booking.guest_lantern = booking.name != '/' and {
                **booking._hotel_lantern(), 'lit': booking.state in ('confirmed', 'checked_in', 'checked_out')}

    @api.depends('line_ids.check_in', 'line_ids.check_out', 'line_ids.room_id')
    def _compute_sky_story(self):
        for booking in self:
            booking.sky_story = booking.check_in and booking.check_out and booking._hotel_sky_story()

    @api.depends('line_ids.check_in', 'line_ids.check_out')
    def _compute_sky_strip(self):
        for booking in self:
            booking.sky_strip = booking.check_in and booking.check_out and sky.story(
                self.env, booking.company_id, booking.check_in, booking.check_out)

    # ------------------------------------------------------------------
    # What the front desk does next
    # ------------------------------------------------------------------
    @api.depends('state', 'partner_id.hotel_id_number', 'line_ids.check_in', 'line_ids.check_out',
                 'line_ids.room_id.housekeeping_state', 'hold_expiry', 'amount_to_pay')
    def _compute_next_step(self):
        for booking in self:
            booking.next_step = booking._hotel_tz()._hotel_next_step()

    def _hotel_next_step(self):
        """The one thing to do next for this stay, in a sentence."""
        self.ensure_one()
        _ = self.env._
        if not self.partner_id or not self.check_in or not self.check_out:
            return _("Choose the guest and add a room.")
        money = self._hotel_money(abs(self.amount_to_pay))
        if self.state in ('checked_out', 'cancelled', 'no_show'):
            if self.amount_to_pay > 0:
                return _("Still to collect: %s.", money)
            return _("Refund %s to the guest.", money) if self.amount_to_pay < 0 else _("Nothing left to do: everything is settled.")
        today = self.company_id._hotel_today()
        arrival, departure = (self.company_id._hotel_clock(moment).date() for moment in (self.check_in, self.check_out))
        if self.state == 'checked_in':
            if departure <= today:
                return _("Collect %s, then check out.", money) if self.amount_to_pay > 0 else _("Nothing left to pay: check out.")
            return _("Night %(night)s of %(nights)s. Leaves on %(date)s.", night=(today - arrival).days + 1,
                     nights=(departure - arrival).days, date=format_date(self.env, departure, date_format=GUEST_DATE))
        if self.state == 'draft':
            return _("Confirm the booking before %s, or the room is released.", format_datetime(
                self.env, self.hold_expiry, dt_format=f'{GUEST_DATE}, HH:mm')) if self.hold_expiry else _("Confirm the booking.")
        if self.unassigned_count:
            return _("Give every guest a room number.")
        if not self.sudo().partner_id.hotel_id_number:
            return _("Add the guest's ID: it is needed before check-in.")
        if arrival > today:
            rooms = ", ".join(self.room_ids.mapped('name'))
            return _("Arrives tomorrow, room %s is set aside.", rooms) if (arrival - today).days == 1 else _(
                "Arrives in %(days)s days, room %(rooms)s is set aside.", days=(arrival - today).days, rooms=rooms)
        if taken := self.room_ids.filtered(lambda room: room.occupancy_state in ('occupied', 'departing')):
            return _("The last guest has not left room %s yet.", ", ".join(taken.mapped('name')))
        if waiting := self.room_ids.filtered(lambda room: room.housekeeping_state in ('dirty', 'cleaning')):
            return _("Room %s is not clean yet.", ", ".join(waiting.mapped('name')))
        return _("Everything is ready: check the guest in.")

    def _hotel_tell_desk(self, kind, title):
        """A step of the staff, on the front desk screens at once. As superuser it is the guest, or the system: the code that
        lets a guest do it online tells the staff about it in its own words."""
        for booking in self if not self.env.su else ():
            self.env['hotel.frontdesk']._hotel_live(
                kind, title, booking.partner_id.name, record=booking, room=booking.line_ids.room_id[:1], booking=booking,
                tone='success', quiet=True)

    @api.model
    def _hotel_attention(self):
        """Guests past their check-out time and today's arrivals whose room is not ready (see hotel.frontdesk._attention)."""
        _ = self.env._
        now = fields.Datetime.now()
        midnight = self.env['hotel.booking.line']._hotel_datetime(self.env.company._hotel_today() + timedelta(days=1), 0)

        def item(booking, key, tone, icon, title, text, due, action=False):
            return {'key': f'{key}-{booking.id}', 'tone': tone, 'icon': icon, 'title': title, 'text': text, 'due': due,
                    'room_id': booking.line_ids.room_id[:1].id, 'booking_id': booking.id, 'res_model': self._name,
                    'res_id': booking.id, 'action': action}

        def rooms(records):
            return ", ".join(records.mapped('name'))
        arrivals = self.search([('state', '=', 'confirmed'), ('check_in', '<', midnight), ('check_out', '>', now)], order='check_in')
        items = []
        for booking in self.search([('state', '=', 'checked_in'), ('check_out', '<', now)]):
            next_guest = arrivals.filtered(lambda arrival: arrival.line_ids.room_id & booking.line_ids.room_id)[:1]
            items.append(item(
                booking, 'late', 'danger' if next_guest else 'warning', 'fa-sign-out', _("%s not left yet", rooms(booking.line_ids.room_id)),
                " · ".join(filter(None, [
                    next_guest and _("%s needs the room", next_guest.partner_id.name), booking.partner_id.name,
                    booking.amount_guest_due > 0 and _("%s to pay", booking._hotel_money(booking.amount_guest_due))])),
                booking.check_out, {
                    'method': 'action_check_out', 'label': _("Check out"), 'done': _("%s checked out", booking.partner_id.name)}))
        for booking in arrivals:
            tone = 'warning' if booking.check_in < now + timedelta(hours=1) else 'info'
            waiting = booking.line_ids.room_id.filtered(lambda room: room.housekeeping_state in ('dirty', 'cleaning'))
            if booking.unassigned_count:
                items.append(item(booking, 'room', tone, 'fa-key', _("No room number yet"), booking.partner_id.name, booking.check_in,
                                  {'method': 'action_auto_assign_rooms', 'label': _("Assign"),
                                   'done': _("Room assigned to %s", booking.partner_id.name)}))
            elif waiting:
                items.append(item(booking, 'clean', tone, 'fa-paint-brush', _("%s is not clean", rooms(waiting)),
                                  _("%s arrives", booking.partner_id.name), booking.check_in))
        return items

    def _compute_guest_services(self):
        """Smart buttons of the guest services this stay really has (see GUEST_SERVICES)."""
        services = {booking: [] for booking in self}
        for model, (icon, label) in GUEST_SERVICES.items():
            if model in self.env and self.env[model].has_access('read'):
                for booking, count in self.env[model]._read_group([('booking_id', 'in', self.ids)], ['booking_id'], ['__count']):
                    services[booking].append({'model': model, 'icon': icon, 'label': str(label), 'count': count})
        for booking in self:
            booking.guest_services = services[booking]

    # ------------------------------------------------------------------
    # Guest requests (template hotel_base.guest_requests; the page that shows it checks who the guest is)
    # ------------------------------------------------------------------
    def _hotel_request_refusal(self):
        """Why this guest cannot ask online right now; empty when they can."""
        self.ensure_one()
        if self.state != 'checked_in':
            return self.env._("You can ask for things here from check-in to check-out.")
        if self.partner_id.hotel_is_blacklisted:
            return self.env._("Please call the front desk. They will help you.")
        return ''

    def _hotel_request_page(self, room=None):
        """What template hotel_base.guest_requests and its JavaScript show, as plain JSON: the types on offer, and the open
        and recent requests of the stay. ``room`` (hotel.room) limits it to one room of the booking (its QR card);
        a repair asked for before a room move shows on every page of the stay."""
        self.ensure_one()
        booking = self.sudo()
        now = fields.Datetime.now()
        refusal = booking._hotel_request_refusal()
        rooms = room or booking.line_ids.room_id
        requests = booking.request_ids.filtered(lambda request: (
            not room or request.room_id == room or request.room_id not in booking.line_ids.room_id
        ) and (
            request.state in OPEN_STATES or (request.done_on or request.write_date) > now - timedelta(hours=6)))
        return {
            'message': refusal,
            'now': clock_ms(),
            'types': [] if refusal else [
                request_type._hotel_tile(booking) for request_type in self.env['hotel.request.type']._hotel_offered(booking.company_id)],
            'rooms': [{'id': each.id, 'name': each.name} for each in rooms] if len(rooms) > 1 else [],
            'requests': [request._hotel_guest_view() for request in requests.sorted(
                lambda request: (request.state not in OPEN_STATES, -request.id))[:12]],
            'story': booking._hotel_sky_story(),
        }

    def _hotel_request_submit(self, type_id, quantity=1, note='', wanted_at=None, room=None, source='stay'):
        """Ask for something. ``type_id``, ``quantity``, ``note`` and ``wanted_at`` come from the browser and are checked here.
        ``wanted_at``: 'YYYY-MM-DDTHH:MM' in the hotel's time. ``room``: a room of the booking (record or id), default the first.
        Returns the request; asking the same again within two minutes (a double tap, a lost connection) returns the first one."""
        self.ensure_one()
        _ = self.env._
        booking = self.sudo()
        # Two taps at once: the second waits here, and Odoo then repeats it with the first one in view.
        self.env.cr.execute("UPDATE hotel_booking SET id = id WHERE id = %s", (self.id,))
        by_guest = source != 'desk'
        if booking.state != 'checked_in' or by_guest and booking._hotel_request_refusal():
            raise UserError(booking._hotel_request_refusal())
        request_type = self.env['hotel.request.type']._hotel_offered(booking.company_id).filtered(lambda offered: offered.id == type_id)
        if not request_type:
            raise UserError(_("This is not offered at the moment. Please call the front desk."))
        rooms = booking.line_ids.room_id
        room = rooms.filtered(lambda each: each.id == (room if isinstance(room, int) else room and room.id)) or rooms[:1]
        quantity = min(max(quantity, 1), REQUEST_MAX_QUANTITY) if request_type.ask_quantity and isinstance(quantity, int) else 1
        note = str(note or '').strip()[:500]
        if request_type.ask_note and not note:
            raise UserError(request_type.note_hint or _("Please add a few words, so that we bring the right thing."))
        wanted_at = booking._hotel_request_time(wanted_at) if request_type.ask_time else False
        now = fields.Datetime.now()
        asked = booking.request_ids.filtered(lambda request: request.create_date > now - timedelta(hours=1))
        if same := asked.filtered(lambda request: (
                request.state == 'new' and request.create_date > now - timedelta(minutes=2) and request.type_id == request_type
                and (request.room_id, request.quantity, request.note or '', request.wanted_at) == (room, quantity, note, wanted_at))):
            return same[0]
        if by_guest and len(asked.filtered(lambda request: request.source != 'desk')) >= REQUESTS_PER_HOUR:
            raise UserError(_("That is a lot to carry in one hour. Please call the front desk, they will sort it out with you."))
        return self.env['hotel.request'].sudo().create({
            'booking_id': self.id, 'room_id': room.id, 'type_id': request_type.id, 'quantity': quantity, 'note': note,
            'wanted_at': wanted_at, 'source': source,
        })

    def _hotel_request_time(self, value):
        """The time a guest chose, as naive UTC; it lies ahead and no later than the last day of the stay."""
        try:
            local = datetime.fromisoformat(value)
            moment = self._hotel_tz().env.tz.localize(local).astimezone(UTC).replace(tzinfo=None)
        except (TypeError, ValueError):
            raise UserError(self.env._("Please choose a time.")) from None
        now = fields.Datetime.now()
        if moment < now - timedelta(minutes=2):
            raise UserError(self.env._("This time has passed. Please choose a later one."))
        if local.date() > fields.Datetime.context_timestamp(self._hotel_tz(), max(self.check_out, now)).date():
            raise UserError(self.env._("Please choose a time during your stay."))
        return moment

    def _hotel_request_cancel(self, request_id):
        """The guest takes a request back, as long as nobody is on the way."""
        self.ensure_one()
        request = self.sudo().request_ids.filtered(lambda each: each.id == request_id)
        if request.state == 'accepted':
            raise UserError(self.env._("%s. Please call the front desk to stop it.", request._hotel_status()))
        request.action_cancel()

    # ------------------------------------------------------------------
    # Smart buttons
    # ------------------------------------------------------------------
    def action_view_folio(self):
        return self.folio_id._get_records_action()

    def action_view_invoices(self):
        return self.folio_id.action_view_invoice()

    def action_view_payments(self):
        return self.deposit_payment_ids._get_records_action(name=self.env._("Payments"))
