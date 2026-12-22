from odoo import api, fields, models


class HotelFloor(models.Model):
    _name = 'hotel.floor'
    _description = 'Hotel Floor'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    block = fields.Char(help="Optional block or wing, e.g. 'A Wing'.")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    room_ids = fields.One2many('hotel.room', 'floor_id')
    room_count = fields.Integer(compute='_compute_room_count')

    @api.depends('room_ids')
    def _compute_room_count(self):
        for floor in self:
            floor.room_count = len(floor.room_ids)
