from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import clean_context, format_amount, format_datetime

LONG_SHIFT_HOURS = 14


class HotelShift(models.Model):
    """Who answers for the cash of the front desk, from one count of the drawer to the next. A hotel has one open shift at
    most. The staff only read shifts: every step goes through the methods below, so that nobody changes a count later."""
    _name = 'hotel.shift'
    _description = 'Cashier Shift'
    _inherit = ['mail.thread']
    _order = 'opened_on desc, id desc'
    _rec_names_search = ['user_id']

    user_id = fields.Many2one('res.users', string="Cashier", required=True, default=lambda self: self.env.user, index=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection([('open', 'Open'), ('closed', 'Closed')], default='open', required=True)
    opened_on = fields.Datetime(string="Opened", required=True, default=fields.Datetime.now)
    closed_on = fields.Datetime(string="Closed")
    closed_by = fields.Many2one('res.users')
    opening_cash = fields.Monetary(string="Opening Count")
    opening_difference = fields.Monetary(help="Counted at the opening, less what the shift before had counted.")
    payment_ids = fields.One2many('account.payment', 'hotel_shift_id', string="Payments")
    cash_line_ids = fields.One2many('account.bank.statement.line', 'hotel_shift_id', string="Cash In and Out")
    cash_taken = fields.Monetary(string="Cash from Guests", compute='_compute_figures', store=True)
    other_taken = fields.Monetary(string="Card and Bank", compute='_compute_figures', store=True)
    cash_in = fields.Monetary(compute='_compute_figures', store=True)
    cash_out = fields.Monetary(compute='_compute_figures', store=True)
    expected_cash = fields.Monetary(string="Should Be in the Drawer", compute='_compute_figures', store=True)
    counted_cash = fields.Monetary(string="Closing Count")
    difference = fields.Monetary()
    handover_note = fields.Text()

    _one_open = models.UniqueIndex("(company_id) WHERE state = 'open'", "A shift is open already. Close it first.")

    @api.depends('opening_cash', 'payment_ids.state', 'payment_ids.amount_company_currency_signed', 'cash_line_ids.amount')
    def _compute_figures(self):
        """Stored, so that a payment writes on its shift: when another desk closes that one at the same moment, one of the two
        is done again by Odoo. A closed shift keeps its figures, whatever the bookkeeper changes later."""
        for shift in self:
            if shift.state == 'closed':
                continue
            payments = shift.payment_ids.filtered(lambda payment: payment.state in ('in_process', 'paid'))
            cash = payments.filtered(lambda payment: payment.journal_id.type == 'cash')
            moves = shift.cash_line_ids.mapped('amount')
            shift.cash_taken = sum(cash.mapped('amount_company_currency_signed'))
            shift.other_taken = sum((payments - cash).mapped('amount_company_currency_signed'))
            shift.cash_in = sum(amount for amount in moves if amount > 0)
            shift.cash_out = sum(amount for amount in moves if amount < 0)
            shift.expected_cash = shift.opening_cash + shift.cash_taken + sum(moves)

    @api.depends('user_id', 'opened_on')
    def _compute_display_name(self):
        for shift in self:
            shift.display_name = f"{shift.user_id.name} · {format_datetime(self.env, shift.opened_on, dt_format='d MMM, HH:mm')}"

    # ------------------------------------------------------------------
    # The shift of the desk
    # ------------------------------------------------------------------
    @api.model
    def _hotel_desk(self, company):
        """sudo: everybody at the desk of a hotel works with its open shift, whoever opened it. Without the defaults of the
        context, which come from the browser."""
        if not self.env.su and company not in self.env.user.company_ids:
            raise AccessError(self.env._("This is the drawer of another hotel."))
        return self.sudo().with_context(clean_context(self.env.context))

    @api.model
    def _hotel_current(self, company=None):
        company = company or self.env.company
        return self._hotel_desk(company).search([('company_id', '=', company.id), ('state', '=', 'open')])

    @api.model
    def _hotel_last(self, company=None):
        company = company or self.env.company
        return self._hotel_desk(company).search([('company_id', '=', company.id), ('state', '=', 'closed')],
                                                order='closed_on desc, id desc', limit=1)

    @api.model
    def _hotel_open(self, counted, company=None):
        company = company or self.env.company
        if self._hotel_current(company):
            raise UserError(self.env._("A shift is open already. Close it first."))
        last = self._hotel_last(company)
        shift = self._hotel_desk(company).create({
            'company_id': company.id, 'opening_cash': self._checked(counted),
            'opening_difference': company.currency_id.round(counted - last.counted_cash) if last else 0.0,
        })
        shift._book_difference(shift.opening_difference)
        shift._tell(self.env._("Shift opened"), counted)
        return shift

    def _hotel_move_cash(self, amount, reason):
        """Cash put in (positive) or taken out of the drawer (negative) that is not a payment of a guest."""
        self.ensure_one()
        if self.currency_id.is_zero(amount) or not (reason or '').strip():
            raise UserError(self.env._("Enter an amount and what it is for."))
        self._book(amount, reason.strip(), self._cash_journal(), hotel_shift_id=self.id)
        if amount < 0:
            self._hotel_check_drawer()
        self.message_post(body=self.env._("Cash in %(amount)s: %(reason)s", amount=self._money(amount), reason=reason) if amount > 0
                          else self.env._("Cash out %(amount)s: %(reason)s", amount=self._money(-amount), reason=reason))

    def _hotel_check_drawer(self):
        """After cash went out: not more than there was."""
        for shift in self.filtered(lambda shift: shift.state == 'open'):
            if shift.currency_id.compare_amounts(shift.expected_cash, 0) < 0:
                raise UserError(self.env._(
                    "There is not enough cash in the drawer: %s are missing.", shift._money(-shift.expected_cash)))

    def _hotel_close(self, counted, note=''):
        self.ensure_one()
        difference = self.currency_id.round(self._checked(counted) - self.expected_cash)
        self.write({
            'state': 'closed', 'closed_on': fields.Datetime.now(), 'closed_by': self.env.uid,
            'counted_cash': counted, 'difference': difference, 'handover_note': (note or '').strip(),
        })
        self._book_difference(difference)
        self._tell(self.env._("Shift closed"), counted)

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------
    @api.model
    def _hotel_note(self):
        """What the last cashier wrote for the next one, for a day."""
        last = self._hotel_last()
        if not last.handover_note or last.closed_on < fields.Datetime.now() - timedelta(days=1):
            return ''
        return self.env._("%(cashier)s wrote: %(note)s", cashier=last.closed_by.name, note=" ".join(last.handover_note.split()))

    @api.model
    def _hotel_attention(self):
        shift = self._hotel_current()
        if not shift or shift.opened_on > fields.Datetime.now() - timedelta(hours=LONG_SHIFT_HOURS):
            return []
        return [{
            'key': f'shift-{shift.id}', 'tone': 'warning', 'icon': 'fa-calculator',
            'title': self.env._("Shift still open"), 'text': shift.display_name, 'due': False,
            'room_id': False, 'booking_id': False, 'res_model': self._name, 'res_id': shift.id,
        }]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _checked(self, counted):
        if counted < 0:
            raise UserError(self.env._("Enter the cash you counted, zero or more."))
        return counted

    def _money(self, amount):
        return format_amount(self.env, amount, self.currency_id)

    def _book(self, amount, label, journal, **values):
        """A line of the front desk's cash journal, as the tills of the restaurant book theirs."""
        self.env['account.bank.statement.line'].with_context(no_retrieve_partner=True).create({
            'journal_id': journal.id, 'date': self.env.company._hotel_today(), 'amount': amount, 'payment_ref': label, **values,
        })

    def _book_difference(self, amount):
        if self.currency_id.is_zero(amount):
            return
        journal = self._cash_journal()
        account = journal.profit_account_id if amount > 0 else journal.loss_account_id
        if not account:
            raise UserError(self.env._("Set the profit and loss accounts of the journal %s first.", journal.name))
        self._book(amount, self.env._("Cash difference, shift %s", self.display_name), journal, counterpart_account_id=account.id)

    def _cash_journal(self):
        Journal = self.env['account.journal']
        journal = Journal.search([*Journal._hotel_front_desk_domain(self.company_id), ('type', '=', 'cash')], limit=1)
        if not journal:
            raise UserError(self.env._("The hotel has no cash journal for the front desk."))
        return journal

    def _tell(self, title, counted):
        text = self.env._("%(cashier)s, %(amount)s counted", cashier=self.env.user.name, amount=self._money(counted))
        self.message_post(body=f"{title}: {text}")
        # Without the record: most colleagues may not open a closed shift
        self.env['hotel.frontdesk'].with_company(self.company_id)._hotel_live('shift', title, text, quiet=True)
