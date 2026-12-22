import re
from datetime import date, timedelta
from urllib.parse import urlencode

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import format_amount, format_date, format_datetime, html2plaintext

from .hotel_rate_rules import GUEST_DATE

BOOKING_STATES = [
    ('draft', 'Tentative'), ('confirmed', 'Confirmed'), ('checked_in', 'Checked In'),
    ('checked_out', 'Checked Out'), ('cancelled', 'Cancelled'), ('no_show', 'No Show'),
]
BOOKING_SOURCES = [
    ('walk_in', 'Walk-in'), ('phone', 'Phone'), ('email', 'Email'), ('website', 'Website'),
    ('corporate', 'Corporate'), ('ota', 'Booking Site'),
]
MANAGER = 'hotel_base.group_hotel_manager'
# Guest messages: key -> (mail template, company switch). Each is sent at most once per booking.
GUEST_MESSAGES = {
    'confirmation': ('hotel_base.mail_template_hotel_booking_confirmation', 'hotel_msg_confirmation'),
    'prearrival': ('hotel_base.mail_template_hotel_prearrival', 'hotel_msg_prearrival'),
    'welcome': ('hotel_base.mail_template_hotel_welcome', 'hotel_msg_welcome'),
    'thankyou': ('hotel_base.mail_template_hotel_thankyou', 'hotel_msg_thankyou'),
    'cancellation': ('hotel_base.mail_template_hotel_cancellation', 'hotel_msg_cancellation'),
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
    guest_names = fields.Text(string="Other Guests", copy=False, help="One name per line.")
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
            company_share = sum(booking.folio_id.order_line.filtered('hotel_booking_line_id').mapped(
                'price_total')) if booking.bill_to_partner_id else 0.0
            booking.amount_guest_due = booking.amount_due - company_share

    @api.depends('state', 'amount_guest_due', 'line_ids.price_total')
    def _compute_amount_to_pay(self):
        for booking in self:
            closed = booking.state in ('checked_out', 'cancelled', 'no_show')
            booking.amount_stay = booking.amount_total + (0.0 if closed else booking._hotel_unposted_total())
            booking.amount_to_pay = booking._hotel_amount_to_pay()

    def _hotel_tz(self):
        """The booking in the hotel's timezone, for dates shown to guests."""
        return self.with_context(tz=self.company_id.partner_id.tz or self.env.user.tz or 'UTC')

    def _hotel_taxed(self, product, price, quantity=1.0):
        """Total of ``quantity`` of ``product`` at ``price``, taxes included. A confirmed booking keeps the fiscal
        position of its folio: what the guest accepted does not change when the guest's country is edited later."""
        self.ensure_one()
        return product.with_company(self.company_id)._hotel_taxed(
            price, quantity, self.partner_id, self.folio_id.fiscal_position_id if self.folio_id else None)

    def _hotel_unposted_total(self):
        """Charges of the stay that are agreed but not on the folio yet, taxes included."""
        self.ensure_one()
        posted = sum(self.folio_id.order_line.filtered(
            lambda line: line.product_id.hotel_product_type in ('room_night', 'day_use')).mapped('price_total'))
        return max(sum(line._hotel_price_taxed() for line in self.line_ids) - posted, 0.0)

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
            today = self.env['hotel.booking.line']._hotel_datetime(fields.Date.context_today(self), 0)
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
        today = fields.Date.context_today(self)
        for booking in self:
            if booking.line_ids.filtered(lambda line: not line.room_id):
                raise UserError(self.env._("Assign a room to every line of %(booking)s before check-in.", booking=booking.name))
            if not booking.partner_id.hotel_id_number:
                raise UserError(self.env._(
                    "Record the ID number of %(guest)s before check-in.", guest=booking.partner_id.display_name))
            if fields.Datetime.context_timestamp(self, booking.check_in).date() > today:
                raise UserError(self.env._(
                    "%(booking)s arrives later. Change the dates to check in early.", booking=booking.name))
        self.write({'state': 'checked_in'})
        now = fields.Datetime.now()
        self.line_ids.filtered(
            lambda line: line.stay_type == 'night' and now < line.check_in,
        )._hotel_post_company_charge('hotel_early_checkin_product_id')
        self._hotel_send_guest_message('welcome')
        if len(self) == 1 and self.online_checkin_date:
            # Signed online: hand the guest the printed card with their signature.
            return self.env.ref('hotel_base.action_report_hotel_registration_card').report_action(self)

    def action_check_out(self):
        """Post the remaining charges, then check out if the guest's share of the balance is settled.
        Otherwise open the payment dialog, which checks out once the payment is registered."""
        self._hotel_check_state('checked_in')
        now = fields.Datetime.now()
        lines = self.line_ids
        lines._hotel_post_nights(date.max)
        lines._hotel_post_day_use(now)
        lines.filtered(
            lambda line: line.stay_type == 'night' and now > line.check_out,
        )._hotel_post_company_charge('hotel_late_checkout_product_id')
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
        for booking in self:
            booking._hotel_close(booking._hotel_penalty(no_show=True), self.env._("No-show charge"))
        self.write({'state': 'no_show', 'closed_on': fields.Datetime.now()})

    def _hotel_add_service(self, product, quantity, price_unit=None, service_date=None):
        """Post a service on the folio; without ``price_unit`` the folio's rate plan prices it."""
        self.ensure_one()
        if self.state not in ('confirmed', 'checked_in'):
            raise UserError(self.env._("Services can be added to confirmed or in-house bookings only."))
        vals = {
            'order_id': self.folio_id.id,
            'product_id': product.id,
            'product_uom_qty': quantity,
            'hotel_service_date': service_date or fields.Date.context_today(self),
        }
        if price_unit is not None:
            vals['price_unit'] = price_unit
        return self.env['sale.order.line'].create(vals)

    def _hotel_after_checkout(self):
        """Hook called after check-out (hotel_housekeeping creates cleaning tasks)."""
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
                fields.Datetime.context_timestamp(self, self.check_in).date()
                - fields.Date.context_today(self)).days >= policy.free_cancel_days:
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
            payment_lines = booking.deposit_payment_ids.move_id.line_ids.filtered(
                lambda aml: aml.account_type == 'asset_receivable' and aml.parent_state == 'posted' and not aml.reconciled)
            for invoice in booking.folio_id.invoice_ids.filtered(
                    lambda move: move.state == 'posted' and move.move_type == 'out_invoice' and move.payment_state != 'paid'):
                invoice_lines = invoice.line_ids.filtered(
                    lambda aml: aml.account_type == 'asset_receivable' and not aml.reconciled)
                credits = payment_lines.filtered(
                    lambda aml: not aml.reconciled and aml.account_id == invoice_lines.account_id
                    and aml.partner_id.commercial_partner_id == invoice.commercial_partner_id)
                if credits and invoice_lines:
                    (credits + invoice_lines).reconcile()

    def _hotel_register_payment(self, amount, journal, memo=None):
        """Register a posted customer payment (deposit or settlement) on the booking; a negative
        ``amount`` refunds the guest. Applied to open invoices of the booking. Returns the payment."""
        self.ensure_one()
        if self.currency_id.is_zero(amount):
            raise UserError(self.env._("Enter a payment amount."))
        if self.currency_id.compare_amounts(amount, self.amount_to_pay) > 0:
            raise UserError(self.env._(
                "%(amount)s is more than the guest owes (%(due)s). Enter at most the amount due.",
                amount=format_amount(self.env, amount, self.currency_id),
                due=format_amount(self.env, max(self.amount_to_pay, 0.0), self.currency_id)))
        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'inbound' if amount > 0 else 'outbound',
            'partner_type': 'customer',
            'partner_id': self.partner_id.id,
            'amount': abs(amount),
            'journal_id': journal.id,
            'memo': memo or self.name,
            'hotel_booking_id': self.id,
        })
        payment.action_post()
        self._hotel_reconcile_payments()
        return payment

    # ------------------------------------------------------------------
    # Night audit and scheduled jobs
    # ------------------------------------------------------------------
    @api.model
    def _hotel_night_audit(self, audit_date=None):
        """Close ``audit_date`` (default today): post its room nights for in-house guests, mark unarrived
        night bookings as no-shows and release expired holds. Idempotent."""
        audit_date = audit_date or fields.Date.context_today(self)
        next_day = audit_date + timedelta(days=1)
        self.search([('state', '=', 'checked_in')]).line_ids._hotel_post_nights(next_day)
        self.search([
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
        audit_date = fields.Date.context_today(self)
        self._hotel_night_audit(audit_date)
        return self.env.ref('hotel_base.action_report_night_audit').report_action(
            None, data={'audit_date': fields.Date.to_string(audit_date)})

    @api.model
    def _cron_night_audit(self):
        """Daily: close yesterday unless the night audit already ran for it."""
        yesterday = fields.Date.context_today(self) - timedelta(days=1)
        if (self.env.company.hotel_last_audit_date or date.min) < yesterday:
            self._hotel_night_audit(yesterday)

    @api.model
    def _cron_hourly(self):
        """Hourly: release expired holds, mark day-use bookings not arrived after the grace period and send
        the pre-arrival messages."""
        self._hotel_release_expired_holds()
        self._hotel_send_prearrival()
        now = fields.Datetime.now()
        for company in self.env['res.company'].search([]):
            self.search([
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

    def _hotel_mail_facts(self):
        """[(label, value)] of the stay for guest messages, in the hotel's time and the reader's language."""
        self.ensure_one()
        _ = self.env._
        tz = self.company_id.partner_id.tz or 'UTC'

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
        return format_amount(self.env, amount, self.currency_id).replace('\N{NO-BREAK SPACE}', '')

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

    def _hotel_message_attachments(self, key):
        """[(file name, content)] to attach to a guest message: the thank-you carries the guest's own invoices."""
        self.ensure_one()
        if key != 'thankyou':
            return []
        invoices = self.folio_id.invoice_ids.filtered(
            lambda move: move.state == 'posted' and move.partner_id == self.partner_id)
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
            booking.message_post_with_source(template, subtype_xmlid='mail.mt_comment', attachment_ids=[
                Command.create({'name': name, 'raw': raw, 'res_model': 'mail.compose.message'})
                for name, raw in booking._hotel_message_attachments(key)])

    @api.model
    def _hotel_send_prearrival(self):
        """Pre-arrival message as online check-in opens, for confirmed bookings arriving later."""
        template = self.env.ref(GUEST_MESSAGES['prearrival'][0], raise_if_not_found=False)
        for company in self.env['res.company'].search([('hotel_msg_prearrival', '=', True)]):
            Line = self.env['hotel.booking.line'].with_context(tz=company.partner_id.tz or 'UTC')
            opens_until = fields.Date.context_today(Line) + timedelta(days=company.hotel_online_checkin_days + 1)
            self.search([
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
    # Smart buttons
    # ------------------------------------------------------------------
    def action_view_folio(self):
        return self.folio_id._get_records_action()

    def action_view_invoices(self):
        return self.folio_id.action_view_invoice()

    def action_view_payments(self):
        return self.deposit_payment_ids._get_records_action(name=self.env._("Payments"))
