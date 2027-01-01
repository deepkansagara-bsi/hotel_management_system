from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelRewardWizard(models.TransientModel):
    """The front desk's dialog for points and vouchers: use them on a booking, or sell a gift voucher."""
    _name = 'hotel.reward.wizard'
    _description = 'Points and Gift Vouchers'

    booking_id = fields.Many2one('hotel.booking', readonly=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', compute='_compute_company_id')
    currency_id = fields.Many2one(related='company_id.currency_id')
    # use on a booking
    points = fields.Integer(string="Points of the Guest", compute='_compute_points')
    points_worth = fields.Monetary(string="Worth", compute='_compute_points')
    to_pay = fields.Monetary(string="Left to Pay", compute='_compute_points')
    used = fields.Monetary(string="On This Booking", related='booking_id.hotel_rewards_amount')
    code = fields.Char(string="Voucher or Friend Code")
    # sell a gift voucher
    partner_id = fields.Many2one('res.partner', string="Bought By")
    amount = fields.Monetary()
    to_name = fields.Char(string="For")
    email = fields.Char(string="Email It To", help="Empty: the buyer gets it.")
    message = fields.Text()
    journal_id = fields.Many2one(
        'account.journal', string="Payment Method", compute='_compute_journal_id', store=True, readonly=False,
        precompute=True, domain="[('id', 'in', allowed_journal_ids)]")
    allowed_journal_ids = fields.Many2many('account.journal', compute='_compute_allowed_journal_ids')

    @api.depends('booking_id')
    @api.depends_context('company')
    def _compute_company_id(self):
        for wizard in self:
            wizard.company_id = wizard.booking_id.company_id or self.env.company

    @api.depends('booking_id')
    def _compute_points(self):
        for wizard in self:
            booking = wizard.booking_id
            balance = booking.partner_id.with_company(booking.company_id)._hotel_points() if booking else {}
            wizard.points = balance.get('points', 0)
            wizard.points_worth = balance.get('worth', 0)
            wizard.to_pay = booking and booking.sudo()._hotel_reward_room()

    @api.depends('company_id')
    def _compute_allowed_journal_ids(self):
        Journal = self.env['account.journal']
        for wizard in self:
            wizard.allowed_journal_ids = Journal.search(Journal._hotel_front_desk_domain(wizard.company_id))

    @api.depends('company_id')
    def _compute_journal_id(self):
        Journal = self.env['account.journal']
        for wizard in self:
            wizard.journal_id = Journal.search(Journal._hotel_front_desk_domain(wizard.company_id), limit=1)

    def _done(self, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success', 'message': message,
            'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def _took(self, amount):
        return self._done(self.env._("%s taken off the bill.", self.booking_id._hotel_money(amount)))

    def action_use_points(self):
        self.booking_id.check_access('write')
        card = self.booking_id.partner_id.with_company(self.company_id)._hotel_points()['card']
        if not card:
            raise UserError(self.env._("This guest has no points yet."))
        return self._took(self.booking_id._hotel_use_card(card))

    def action_use_code(self):
        booking = self.booking_id
        booking.check_access('write')
        kind, record, refusal = booking._hotel_code(self.code, booking.partner_id, booking.company_id)
        if not kind:
            raise UserError(refusal)
        if kind == 'voucher':
            return self._took(booking._hotel_use_card(record))
        if booking.state not in ('draft', 'confirmed', 'checked_in'):
            raise UserError(self.env._("A friend's code goes on a booking before check-out."))
        booking.referred_by_id = record
        return self._done(self.env._("Invited by %s: both get points after this first stay.", record.name))

    def action_give_back(self):
        self.booking_id.check_access('write')
        if self.booking_id.state not in ('draft', 'confirmed', 'checked_in'):
            raise UserError(self.env._("Points and vouchers are used before check-out."))
        self.booking_id._hotel_give_back_rewards()
        return self._done(self.env._("Given back to the guest."))

    def action_sell(self):
        self.ensure_one()
        company = self.company_id
        if not self.partner_id or not self.journal_id or self.journal_id not in self.allowed_journal_ids:
            raise UserError(self.env._("Choose who buys the voucher and how they pay."))
        order = self.env['sale.order']._hotel_new_voucher(
            company, self.partner_id, self.amount, self.to_name, self.email, self.message)
        # as for a booking: cash finds its shift when it is posted; cards go on without one
        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.partner_id.id,
            'amount': order.amount_total, 'journal_id': self.journal_id.id, 'memo': order.name,
            'hotel_voucher_order_id': order.id,
            'hotel_shift_id': self.journal_id.type != 'cash' and self.env['hotel.shift']._hotel_current(company).id,
        })
        payment.action_post()
        return order._hotel_issue_voucher(payment)._get_records_action(name=self.env._("Gift Voucher"))
