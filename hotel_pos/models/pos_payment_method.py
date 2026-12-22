from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    hotel_charge_to_room = fields.Boolean(
        string="Charge to Room",
        help="Charge the order to a checked-in guest: the amount goes to the guest's account, "
             "shows on the hotel bill and is settled at check-out.")

    @api.constrains('hotel_charge_to_room', 'journal_id', 'split_transactions')
    def _check_hotel_charge_to_room(self):
        if any(method.hotel_charge_to_room and (method.journal_id or not method.split_transactions) for method in self):
            raise ValidationError(self.env._(
                "Charge to Room must be a Customer Account method: leave the journal empty and enable 'Identify Customer'."))

    @api.model
    def _load_pos_data_fields(self, config):
        return super()._load_pos_data_fields(config) + ['hotel_charge_to_room']


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    @api.model
    def _hotel_front_desk_domain(self, company):
        """The cash of the restaurant and bar stays with their tills: the front desk does not book into it."""
        till_cash = self.env['pos.payment.method'].sudo().search([('journal_id.type', '=', 'cash')]).journal_id
        return super()._hotel_front_desk_domain(company) + [('id', 'not in', till_cash.ids)]
