from odoo import api, fields, models

FRONT_DESK_CASH_CODE = 'HCSH'


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    hotel_booking_id = fields.Many2one('hotel.booking', string="Hotel Booking", index=True, copy=False)


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    @api.model
    def _hotel_front_desk_domain(self, company):
        """Journals the front desk takes guest payments in (the first one is the default)."""
        return [('type', 'in', ('cash', 'bank')), ('company_id', '=', company.id)]

    @api.model
    def _hotel_setup_front_desk_cash(self):
        """The hotel's own cash drawer: restaurant and bar cash stay with their tills. Created once per hotel with a chart."""
        for company in self.env['res.company'].search([('chart_template', '!=', False)]):
            if not self.search_count([('code', '=', FRONT_DESK_CASH_CODE), ('company_id', '=', company.id)]):
                self.create({
                    'name': self.env._("Front Desk Cash"), 'code': FRONT_DESK_CASH_CODE, 'type': 'cash',
                    'company_id': company.id, 'sequence': 1,  # the first payment method offered
                })
