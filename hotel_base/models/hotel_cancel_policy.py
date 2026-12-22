from odoo import fields, models

PENALTY_TYPES = [('none', 'No Charge'), ('nights', 'Nights'), ('percent', 'Percent of Stay')]


class HotelCancelPolicy(models.Model):
    _name = 'hotel.cancel.policy'
    _description = 'Cancellation Policy'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    free_cancel_days = fields.Integer(help="Cancellation is free until this many days before arrival. 0: never free.")
    penalty_type = fields.Selection(PENALTY_TYPES, default='nights', required=True)
    penalty_value = fields.Float(default=1.0)
    noshow_penalty_type = fields.Selection(PENALTY_TYPES, default='nights', required=True)
    noshow_penalty_value = fields.Float(default=1.0)
    note = fields.Text(translate=True)
