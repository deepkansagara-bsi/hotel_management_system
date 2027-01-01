from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelRoomMoveWizard(models.TransientModel):
    _name = 'hotel.room.move.wizard'
    _description = 'Room Move'

    line_id = fields.Many2one('hotel.booking.line', required=True, readonly=True, ondelete='cascade')
    currency_id = fields.Many2one(related='line_id.currency_id')
    current_room_id = fields.Many2one(related='line_id.room_id', string="Current Room")
    room_type_id = fields.Many2one(
        'hotel.room.type', string="New Room Type", required=True,
        compute='_compute_room_type_id', store=True, readonly=False, precompute=True)
    available_room_ids = fields.Many2many('hotel.room', compute='_compute_available_room_ids')
    room_id = fields.Many2one('hotel.room', string="New Room", required=True, domain="[('id', 'in', available_room_ids)]")
    reprice = fields.Boolean(
        string="Re-price Stay", help="Charge the new room type's rate. Unchecked keeps the agreed price.")
    price_total = fields.Monetary(string="New Price", compute='_compute_price_total')

    @api.depends('line_id')
    def _compute_room_type_id(self):
        for wizard in self:
            wizard.room_type_id = wizard.line_id.room_type_id

    @api.depends('line_id', 'room_type_id')
    def _compute_available_room_ids(self):
        for wizard in self:
            line = wizard.line_id
            rooms = self.env['hotel.room']._get_available_rooms(
                wizard.room_type_id, line.check_in, line.check_out, line.ids) - line.room_id
            if line.state == 'checked_in':
                rooms = rooms.filtered(lambda room: room.occupancy_state not in ('occupied', 'departing'))
            wizard.available_room_ids = rooms

    @api.depends('line_id', 'room_type_id', 'reprice')
    def _compute_price_total(self):
        for wizard in self:
            line = wizard.line_id
            wizard.price_total = line._hotel_quote(room_type=wizard.room_type_id)['total'] \
                if wizard.reprice and wizard.room_type_id else line.price_total

    def action_move(self):
        line = self.line_id
        old_room = line.room_id
        if self.reprice:
            line.night_prices = False
        line.write({
            'room_type_id': self.room_type_id.id,
            'room_id': self.room_id.id,
            **({} if self.reprice else {'price_total': line.price_total}),
        })
        if line.state == 'checked_in':
            old_room.housekeeping_state = 'dirty'
        line.booking_id.message_post(body=self.env._(
            "Room moved from %(old)s to %(new)s.", old=old_room.name or line.room_type_id.name, new=self.room_id.name))


class HotelStayChangeWizard(models.TransientModel):
    _name = 'hotel.stay.change.wizard'
    _description = 'Extend or Shorten Stay'

    line_id = fields.Many2one('hotel.booking.line', required=True, readonly=True, ondelete='cascade')
    currency_id = fields.Many2one(related='line_id.currency_id')
    check_in = fields.Datetime(related='line_id.check_in')
    current_check_out = fields.Datetime(related='line_id.check_out', string="Current Check-out")
    check_out = fields.Datetime(
        string="New Check-out", required=True, compute='_compute_check_out', store=True, readonly=False, precompute=True)
    price_total = fields.Monetary(string="New Price", compute='_compute_price_total')

    @api.depends('line_id')
    def _compute_check_out(self):
        for wizard in self:
            wizard.check_out = wizard.line_id.check_out

    @api.depends('check_out')
    def _compute_price_total(self):
        for wizard in self:
            line = wizard.line_id
            valid = wizard.check_out and wizard.check_out > line.check_in
            wizard.price_total = line._hotel_quote(check_out=wizard.check_out)['total'] if valid else 0.0

    def action_apply(self):
        line = self.line_id
        if line.state == 'checked_in' and self.check_out <= fields.Datetime.now():
            raise UserError(self.env._("The new check-out must be in the future."))
        old = line.check_out
        line.check_out = self.check_out
        line.booking_id.message_post(body=self.env._(
            "Stay of %(room)s changed: check-out %(old)s → %(new)s.",
            room=line.room_id.name or line.room_type_id.name,
            old=line.company_id._hotel_clock(old).strftime('%d %b %H:%M'),
            new=line.company_id._hotel_clock(self.check_out).strftime('%d %b %H:%M')))


class HotelBookingCancelWizard(models.TransientModel):
    _name = 'hotel.booking.cancel.wizard'
    _description = 'Cancel Booking'

    booking_id = fields.Many2one('hotel.booking', required=True, readonly=True, ondelete='cascade')
    currency_id = fields.Many2one(related='booking_id.currency_id')
    cancel_policy_id = fields.Many2one(related='booking_id.cancel_policy_id')
    policy_note = fields.Text(related='booking_id.cancel_policy_id.note')
    penalty = fields.Monetary(
        string="Cancellation Charge", compute='_compute_penalty', store=True, readonly=False,
        help="Computed from the cancellation policy; it is posted on the folio and invoiced to the guest.")
    reason = fields.Char()

    @api.depends('booking_id')
    def _compute_penalty(self):
        for wizard in self:
            wizard.penalty = wizard.booking_id._hotel_penalty()

    def action_cancel(self):
        if self.penalty < 0:
            raise UserError(self.env._("The cancellation charge cannot be less than zero."))
        self.booking_id.action_cancel(penalty=self.penalty)
        if self.reason:
            self.booking_id.message_post(body=self.env._("Cancelled: %(reason)s", reason=self.reason))


class HotelAddServiceWizard(models.TransientModel):
    _name = 'hotel.add.service.wizard'
    _description = 'Add Service to Folio'

    booking_id = fields.Many2one('hotel.booking', required=True, readonly=True, ondelete='cascade')
    currency_id = fields.Many2one(related='booking_id.currency_id')
    product_id = fields.Many2one(
        'product.product', string="Service", required=True,
        domain="[('sale_ok', '=', True), ('hotel_product_type', '=', 'service')]")
    quantity = fields.Float(compute='_compute_quantity', store=True, readonly=False, digits='Product Unit')
    price_unit = fields.Monetary(string="Unit Price", compute='_compute_price_unit', store=True, readonly=False)
    service_date = fields.Date(required=True, default=lambda self: self.env.company._hotel_today())

    @api.depends('product_id')
    def _compute_quantity(self):
        for wizard in self:
            booking = wizard.booking_id
            wizard.quantity = wizard.product_id._hotel_service_qty(
                max(booking.line_ids.mapped('nights'), default=0), booking.adults + booking.children)

    @api.depends('product_id')
    def _compute_price_unit(self):
        for wizard in self:
            wizard.price_unit = wizard.booking_id._hotel_service_price(wizard.product_id)

    def action_add(self):
        if self.quantity <= 0 or self.price_unit < 0:
            raise UserError(self.env._("Enter a quantity above zero and a price of zero or more."))
        self.booking_id._hotel_add_service(self.product_id, self.quantity, self.price_unit, self.service_date)


class HotelPaymentWizard(models.TransientModel):
    _name = 'hotel.payment.wizard'
    _description = 'Register Hotel Payment'

    booking_id = fields.Many2one('hotel.booking', required=True, readonly=True, ondelete='cascade')
    company_id = fields.Many2one(related='booking_id.company_id')
    currency_id = fields.Many2one(related='booking_id.currency_id')
    group_id = fields.Many2one('hotel.group', readonly=True, ondelete='cascade')
    amount_to_pay = fields.Monetary(compute='_compute_amount_to_pay')
    amount = fields.Monetary(required=True, compute='_compute_amount', store=True, readonly=False, precompute=True)
    journal_id = fields.Many2one(
        'account.journal', string="Payment Method", required=True,
        compute='_compute_journal_id', store=True, readonly=False, precompute=True,
        domain="[('id', 'in', allowed_journal_ids)]")
    allowed_journal_ids = fields.Many2many('account.journal', compute='_compute_allowed_journal_ids')
    shift_missing = fields.Boolean(compute='_compute_shift_missing', store=True, readonly=False, compute_sudo=False)  # as shown
    opening_cash = fields.Monetary(
        string="Cash in the Drawer", compute='_compute_opening_cash', store=True, readonly=False,
        compute_sudo=False, help="Count it before you add this payment.")
    memo = fields.Char()
    checkout = fields.Boolean(help="Check the guest out once the payment is registered.")

    @api.depends('booking_id', 'group_id')
    def _compute_amount_to_pay(self):
        for wizard in self:
            wizard.amount_to_pay = wizard.group_id.amount_due if wizard.group_id else wizard.booking_id.amount_to_pay

    @api.depends('booking_id', 'group_id')
    def _compute_amount(self):
        for wizard in self:
            wizard.amount = wizard.group_id.amount_due if wizard.group_id \
                else wizard.booking_id._hotel_amount_to_pay()

    @api.depends('company_id')
    def _compute_allowed_journal_ids(self):
        Journal = self.env['account.journal']
        for wizard in self:
            wizard.allowed_journal_ids = Journal.search(Journal._hotel_front_desk_domain(wizard.company_id))

    @api.depends('allowed_journal_ids', 'booking_id', 'group_id')
    def _compute_journal_id(self):
        """Money goes back the way it came."""
        for wizard in self:
            journals = wizard.allowed_journal_ids._origin
            if wizard.amount < 0:
                payments = (wizard.group_id.payment_ids or wizard.booking_id.deposit_payment_ids).filtered(
                    lambda payment: payment.payment_type == 'inbound' and payment.state in ('in_process', 'paid'))
                journals = payments._origin.sorted('id', reverse=True).journal_id & journals or journals
            wizard.journal_id = journals[:1]

    def _needs_shift(self):
        return self.journal_id.type == 'cash' and not self.env['hotel.shift']._hotel_current(self.company_id)

    @api.depends('journal_id')
    def _compute_shift_missing(self):
        for wizard in self:
            wizard.shift_missing = wizard._needs_shift()

    @api.depends('company_id')
    def _compute_opening_cash(self):
        for wizard in self:
            wizard.opening_cash = self.env['hotel.shift']._hotel_last(wizard.company_id).counted_cash

    def action_register(self):
        if not self.currency_id.compare_amounts(self.amount, 0):
            raise UserError(self.env._("Enter the amount received."))
        if self._needs_shift():
            if not self.shift_missing:
                raise UserError(self.env._("The shift was closed in the meantime. Close this window and start again."))
            self.env['hotel.shift']._hotel_open(self.opening_cash, self.company_id)
        self.booking_id._hotel_register_payment(self.amount, self.journal_id, self.memo, group=self.group_id)
        if self.checkout:
            return self.booking_id.action_check_out()


class HotelShiftWizard(models.TransientModel):
    """The dialogs of a shift: open, cash in, cash out, count and close."""
    _name = 'hotel.shift.wizard'
    _description = 'Cashier Shift Step'

    step = fields.Selection([('open', 'Open'), ('in', 'Cash In'), ('out', 'Cash Out'), ('close', 'Close')], required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    known_cash = fields.Monetary(compute='_compute_known_cash', store=True, readonly=False, compute_sudo=False)  # as the cashier saw it
    is_first = fields.Boolean(compute='_compute_is_first')
    amount = fields.Monetary(compute='_compute_amount', store=True, readonly=False, compute_sudo=False)
    difference = fields.Monetary(compute='_compute_difference')
    note = fields.Text()

    def _cash_now(self):
        """What must be in the drawer: the last count, or what the open shift expects."""
        Shift = self.env['hotel.shift']
        return Shift._hotel_last(self.company_id).counted_cash if self.step == 'open' else (
            Shift._hotel_current(self.company_id).expected_cash)

    @api.depends('step', 'company_id')
    def _compute_known_cash(self):
        for wizard in self:
            wizard.known_cash = wizard._cash_now()

    @api.depends('step', 'company_id')
    def _compute_is_first(self):
        for wizard in self:
            wizard.is_first = wizard.step == 'open' and not self.env['hotel.shift']._hotel_last(wizard.company_id)

    @api.depends('step', 'known_cash')
    def _compute_amount(self):
        for wizard in self:
            wizard.amount = wizard.known_cash if wizard.step == 'open' else 0.0

    @api.depends('amount', 'known_cash', 'is_first')
    def _compute_difference(self):
        for wizard in self:
            wizard.difference = 0.0 if wizard.is_first else wizard.currency_id.round(wizard.amount - wizard.known_cash)

    def action_confirm(self):
        Shift = self.env['hotel.shift']
        if self.step in ('open', 'close') and self.currency_id.compare_amounts(self.known_cash, self._cash_now()):
            raise UserError(self.env._(
                "Cash came in or went out while you were counting. Close this window and start the count again."))
        if self.step == 'open':
            Shift._hotel_open(self.amount, self.company_id)
            return
        shift = Shift._hotel_current(self.company_id)
        if not shift:
            raise UserError(self.env._("No shift is open."))
        if self.step == 'close':
            shift._hotel_close(self.amount, self.note)
        elif self.amount < 0:
            raise UserError(self.env._("Enter an amount above zero."))
        else:
            shift._hotel_move_cash(self.amount if self.step == 'in' else -self.amount, self.note)
