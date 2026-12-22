from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelBooking(models.Model):
    _name = 'hotel.booking'
    _inherit = ['hotel.booking', 'pos.load.mixin']

    pos_order_ids = fields.One2many('pos.order', 'hotel_booking_id', string="POS Orders", groups='point_of_sale.group_pos_user')
    pos_charge_amount = fields.Monetary(string="POS Charges", compute='_compute_amounts')

    @api.depends('pos_order_ids.hotel_room_charge', 'pos_order_ids.state')
    def _compute_amounts(self):
        # POS revenue stays in POS accounting: the booking only shows the room charges,
        # which sit on the guest's receivable and are settled with it at check-out.
        super()._compute_amounts()
        for booking in self:
            booking.pos_charge_amount = sum(booking._hotel_pos_charge_orders().mapped('hotel_room_charge'))
            booking.amount_total += booking.pos_charge_amount
            booking.amount_due += booking.pos_charge_amount

    def _hotel_pos_charge_orders(self):
        """Paid POS orders charged to this booking (read as superuser: the front desk may lack POS rights)."""
        return self.sudo().pos_order_ids.filtered(lambda order: order.state in ('paid', 'done') and order.hotel_room_charge)

    def action_check_out(self):
        # An open restaurant or room-service order of the stay would leave the hotel unpaid.
        if open_orders := self.sudo().pos_order_ids.filtered(lambda order: order.state == 'draft'):
            raise UserError(self.env._(
                "%(booking)s still has open orders at %(outlets)s. Ask the outlet to charge them to the room or cancel them first.",
                booking=open_orders[0].hotel_booking_id.name, outlets=", ".join(open_orders.config_id.mapped('name'))))
        return super().action_check_out()

    def _hotel_after_checkout(self):
        super()._hotel_after_checkout()
        # A photo of the room's QR card must not order to the next guest's bill: the card is reprinted per stay.
        self.line_ids.room_id._hotel_renew_qr_key()

    def action_view_pos_orders(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('point_of_sale.action_pos_pos_form')
        action['domain'] = [('hotel_booking_id', '=', self.id)]
        return action

    @api.model
    def get_pos_in_house_rooms(self):
        """Rooms of checked-in bookings, for the POS 'Charge to Room' picker."""
        lines = self.env['hotel.booking.line'].search(
            [('state', '=', 'checked_in'), ('room_id', '!=', False)], order='room_id')
        return [{
            'booking_id': line.booking_id.id,
            'booking': line.booking_id.name,
            'room_id': line.room_id.id,
            'room': line.room_id.name,
            'guest': line.booking_id.partner_id.name,
            'vip': line.booking_id.partner_id.hotel_is_vip,
            'blacklisted': line.booking_id.partner_id.hotel_is_blacklisted,
            'blacklist_reason': line.booking_id.partner_id.hotel_blacklist_reason or '',
            'check_in': line.check_in,
            'check_out': line.check_out,
        } for line in lines]

    # POS data: records are fetched on demand when a room is picked, none at start-up.
    @api.model
    def _load_pos_data_domain(self, data, config):
        return False

    @api.model
    def _load_pos_data_fields(self, config):
        return ['id', 'name', 'partner_id']
