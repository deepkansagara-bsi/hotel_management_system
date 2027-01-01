from odoo import api, fields, models
from odoo.addons.hotel_base.models.hotel_frontdesk import one_hotel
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

    def _hotel_open_outlets(self):
        return self.sudo().pos_order_ids.filtered(lambda order: order.state == 'draft').config_id.mapped('name')

    def _hotel_extra_charges(self):
        return [(self.company_id._hotel_clock(order.date_order).date(), order.config_id.name, order.hotel_room_charge)
                for order in self._hotel_pos_charge_orders()]

    def action_check_out(self):
        # An open restaurant or room-service order of the stay would leave the hotel unpaid.
        for booking in self:
            if outlets := booking._hotel_open_outlets():
                raise UserError(self.env._(
                    "%(booking)s still has open orders at %(outlets)s. Ask the outlet to charge them to the room or cancel them first.",
                    booking=booking.name, outlets=", ".join(outlets)))
        return super().action_check_out()

    def _hotel_guest_links(self):
        """The room's own menu, for a guest in house where an outlet serves the rooms: {'room_service': {room: url}}."""
        rooms = self.line_ids.room_id if self.state == 'checked_in' else self.line_ids.room_id.browse()
        if not rooms or not self.env['pos.order']._hotel_room_service_outlets(self.company_id):
            return super()._hotel_guest_links()
        return {**super()._hotel_guest_links(), 'room_service': {room.name: room.hotel_room_service_url for room in rooms}}

    def _hotel_after_checkout(self):
        super()._hotel_after_checkout()
        # A photo of the room's QR card must not order to the next guest's bill: the card is reprinted per stay.
        self.line_ids.room_id._hotel_renew_qr_key()

    def _hotel_moments(self):
        """Meals and drinks of the stay on the sky ribbon, at the time they were ordered."""
        # sudo: the front desk and the guest see their own orders without point of sale rights
        return super()._hotel_moments() + [{
            'at': order.date_order, 'key': f'pos-{order.id}', 'icon': 'fa-cutlery', 'label': order.config_id.name,
            'detail': self._hotel_money(order.amount_total),
        } for order in self.sudo().pos_order_ids if order.state != 'cancel' and self.check_in < order.date_order < self.check_out]

    def action_view_pos_orders(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('point_of_sale.action_pos_pos_form')
        action['domain'] = [('hotel_booking_id', '=', self.id)]
        return action

    @api.model
    @one_hotel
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
            'blacklist_reason': line.booking_id.partner_id.sudo().hotel_blacklist_reason or '',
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


class HotelGroup(models.Model):
    _inherit = 'hotel.group'

    def _billing_is_fixed(self, billing):
        # A closed till has booked its room charges to the guest or to the organiser (see pos.session).
        return super()._billing_is_fixed(billing) or 'organiser' in (self.billing, billing) and any(
            order.session_id.state == 'closed' or order.account_move
            for booking in self.booking_ids for order in booking._hotel_pos_charge_orders())

    def _reconcile(self):
        """The organiser's payments also close the room charges a till has booked to them."""
        super()._reconcile()
        for group in self.sudo().filtered(lambda group: group.billing == 'organiser'):
            payer = self.env['res.partner']._find_accounting_partner(group.partner_id)
            charges = group.booking_ids.pos_order_ids.session_id.move_id.line_ids.filtered(
                lambda line: line.partner_id == payer and line.debit and not line.reconciled)
            for charge in charges:
                credits = group.payment_ids.move_id.line_ids.filtered(
                    lambda line: line.account_id == charge.account_id and line.parent_state == 'posted'
                    and not line.reconciled)
                if credits:
                    (charge + credits).reconcile()
