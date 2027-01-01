from odoo import api, fields, models
from odoo.exceptions import UserError

FRONT_DESK_CASH_CODE = 'HCSH'


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    hotel_booking_id = fields.Many2one('hotel.booking', string="Hotel Booking", index=True, copy=False)
    hotel_shift_id = fields.Many2one('hotel.shift', string="Cashier Shift", index='btree_not_null', copy=False, readonly=True)
    hotel_group_id = fields.Many2one('hotel.group', string="Hotel Group", index='btree_not_null', copy=False, readonly=True)

    hotel_reservation_id = fields.Many2one(
        'hotel.reservation', string="Table, Spa or Car", index='btree_not_null', copy=False, readonly=True)

    def _hotel_for(self):
        """What the money is for, on the day close and the shift report: the booking, the group, the gift voucher or the
        table, spa or car."""
        self.ensure_one()
        payment = self.sudo()  # the desk has no rights on the sales order behind a voucher
        return payment.hotel_booking_id.name or payment.hotel_group_id.reference or payment.hotel_reservation_id.display_name or (
            payment.hotel_voucher_order_id and self.env._("Gift voucher %s", payment.hotel_voucher_order_id.name))

    def _hotel_apply_to(self, invoices):
        """Reconcile these posted payments with the open ``invoices`` of the same customer."""
        payment_lines = self.move_id.line_ids.filtered(
            lambda aml: aml.account_type == 'asset_receivable' and aml.parent_state == 'posted' and not aml.reconciled)
        for invoice in invoices.filtered(
                lambda move: move.state == 'posted' and move.move_type == 'out_invoice' and move.payment_state != 'paid'):
            invoice_lines = invoice.line_ids.filtered(
                lambda aml: aml.account_type == 'asset_receivable' and not aml.reconciled)
            credits = payment_lines.filtered(
                lambda aml: not aml.reconciled and aml.account_id == invoice_lines.account_id
                and aml.partner_id.commercial_partner_id == invoice.commercial_partner_id)
            if credits and invoice_lines:
                (credits + invoice_lines).reconcile()

    def action_post(self):
        """Cash of the front desk needs somebody who answers for the drawer, also when it is taken on an invoice. A payment
        that is corrected and posted again stays with the shift that took it."""
        for payment in self.filtered(lambda payment: payment.state == 'draft' and not payment.hotel_shift_id):
            journal = payment.journal_id
            if journal.type == 'cash' and (payment.hotel_booking_id or payment.hotel_group_id or payment.hotel_voucher_order_id
                                           or journal.code == FRONT_DESK_CASH_CODE):
                payment.hotel_shift_id = self.env['hotel.shift']._hotel_current(payment.company_id)
                if not payment.hotel_shift_id:
                    raise UserError(self.env._("No shift is open. Count the cash in the drawer and open one first."))
        result = super().action_post()
        self.filtered(lambda payment: payment.payment_type == 'outbound' and payment.journal_id.type == 'cash'
                      ).hotel_shift_id.sudo()._hotel_check_drawer()
        return result


class AccountBankStatementLine(models.Model):
    _inherit = 'account.bank.statement.line'

    hotel_shift_id = fields.Many2one('hotel.shift', string="Cashier Shift", index='btree_not_null', readonly=True)


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    @api.model
    def _hotel_front_desk_domain(self, company):
        """Journals the front desk takes guest payments in (the first one is the default)."""
        return [('type', 'in', ('cash', 'bank')), ('company_id', '=', company.id)]

    @api.model
    def _hotel_setup_front_desk_cash(self):
        """The hotel's own cash drawer: restaurant and bar cash stay with their tills. Created once per hotel with a chart.
        Its payments go straight to its cash account, unless the bookkeeper chose another one: the books show what is counted."""
        for company in self.env['res.company'].search([('chart_template', '!=', False)]):
            journal = self.search([('code', '=', FRONT_DESK_CASH_CODE), ('company_id', '=', company.id)]) or self.create({
                'name': self.env._("Front Desk Cash"), 'code': FRONT_DESK_CASH_CODE, 'type': 'cash',
                'company_id': company.id, 'sequence': 1,  # the first payment method offered
            })
            methods = journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids
            methods.filtered(lambda method: not method.payment_account_id).payment_account_id = journal.default_account_id
