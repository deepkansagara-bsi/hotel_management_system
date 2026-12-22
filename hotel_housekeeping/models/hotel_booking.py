from odoo import fields, models


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    def _hotel_after_checkout(self):
        super()._hotel_after_checkout()
        # Stay-over cleaning ends with the stay: the checkout clean replaces it.
        self.env['hotel.housekeeping.task'].sudo().search([
            ('room_id', 'in', self.line_ids.room_id.ids), ('task_type', '=', 'stayover'),
            ('state', 'in', ('todo', 'in_progress'))]).unlink()
        self.env['hotel.housekeeping.task'].create([
            {'room_id': room.id, 'task_type': 'checkout'} for room in self.line_ids.room_id
        ])
        for room in self.line_ids.room_id:
            self.env['hotel.frontdesk']._hotel_live(
                'housekeeping', self.env._("Room %s is free to clean", room.name), self.env._("The guest has checked out."),
                room=room, group='hotel_housekeeping.group_hotel_housekeeper')


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    do_not_disturb = fields.Boolean(
        string="Do Not Disturb", copy=False,
        help="The guest asked not to be disturbed: housekeeping skips the room. Ends with the stay.")
