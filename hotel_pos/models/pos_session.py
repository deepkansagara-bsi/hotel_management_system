from odoo import api, models


class LoyaltyProgram(models.Model):
    _inherit = 'loyalty.program'

    @api.model
    def _load_pos_data_fields(self, config):
        return super()._load_pos_data_fields(config) + ['hotel_kind']


class PosSession(models.Model):
    _inherit = 'pos.session'

    @api.model
    def _load_pos_data_models(self, config):
        return super()._load_pos_data_models(config) + ['hotel.booking', 'hotel.room']

    def _get_split_receivable_vals(self, payment, amount, amount_converted):
        """A room charge of a group whose organiser pays everything is the organiser's debt, not the guest's."""
        vals = super()._get_split_receivable_vals(payment, amount, amount_converted)
        group = payment.pos_order_id.hotel_booking_id.group_id
        if payment.payment_method_id.hotel_charge_to_room and group.billing == 'organiser':
            payer = self.env['res.partner']._find_accounting_partner(group.partner_id)
            vals.update(partner_id=payer.id, account_id=payer.property_account_receivable_id.id)
        return vals

    def _reconcile_account_move_lines(self, data):
        res = super()._reconcile_account_move_lines(data)
        self.order_ids.hotel_booking_id.group_id._reconcile()  # the organiser may have paid before the till closed
        return res
