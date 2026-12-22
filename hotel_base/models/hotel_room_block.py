from odoo import api, fields, models
from odoo.exceptions import ValidationError


class HotelRoomBlock(models.Model):
    _name = 'hotel.room.block'
    _description = 'Out-of-Order Room Block'
    _order = 'date_from desc'

    room_id = fields.Many2one('hotel.room', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='room_id.company_id', store=True)
    date_from = fields.Datetime(required=True, default=fields.Datetime.now)
    date_to = fields.Datetime(required=True)
    reason = fields.Selection([
        ('maintenance', 'Maintenance'), ('owner', 'Owner Use'), ('other', 'Other'),
    ], required=True, default='maintenance')
    note = fields.Char()

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        if any(block.date_to <= block.date_from for block in self):
            raise ValidationError(self.env._("The block must end after it starts."))
