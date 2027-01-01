from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Minibar items were services: they become goods with a stock. Bills written so far keep their way of counting what
    was delivered, and nothing already cleaned or used is moved after the fact."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['product.template'].with_context(active_test=False).search(
        [('hotel_room_sale', '=', 'minibar'), ('type', '=', 'service')]).write({'type': 'consu', 'is_storable': True})
    env['hotel.room.sale'].search([]).refilled = True
    env['hotel.housekeeping.task'].search([('state', 'in', ('done', 'inspected'))]).linen_moved = True
