import base64
import secrets

import qrcode
import qrcode.image.svg

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import consteq, hmac

FRONT_DESK = 'hotel_base.group_hotel_receptionist'


class HotelRoom(models.Model):
    _name = 'hotel.room'
    _inherit = ['hotel.room', 'pos.load.mixin']

    # Signed into the room's QR token: renewing it makes every printed card of the room stop working.
    hotel_qr_key = fields.Char(
        string="QR Key", copy=False, groups=FRONT_DESK, default=lambda self: secrets.token_urlsafe(12))
    hotel_room_service_url = fields.Char(
        string="Room Service Link", compute='_compute_hotel_room_service_url', groups=FRONT_DESK,
        help="The address on the room's QR card: guests open it to ask for something and to order food and drinks.")

    def _compute_hotel_room_service_url(self):
        for room in self:
            room.hotel_room_service_url = room.id and f"{room.get_base_url()}/room-service/{room._hotel_qr_token()}"

    def _hotel_qr_signature(self):
        return hmac(self.env(su=True), 'hotel-room-service', (self.id, self.sudo().hotel_qr_key))[:32]

    def _hotel_qr_token(self):
        self.ensure_one()
        return f"{self.id}-{self._hotel_qr_signature()}"

    @api.model
    def _hotel_from_qr_token(self, token):
        """The room a QR token was signed for (as superuser); empty when the token is forged or was renewed."""
        room_id, _sep, signature = (token or '').partition('-')
        room = self.sudo().browse(int(room_id)).exists() if room_id.isdigit() else self.sudo()
        return room if room.active and consteq(signature, room._hotel_qr_signature()) else self.sudo()

    def _hotel_qr_image(self):
        """QR code of the room-service link as an SVG data URI, for the printed card."""
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
        qr.add_data(self.sudo().hotel_room_service_url)
        qr.make(fit=True)
        svg = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).to_string()
        return 'data:image/svg+xml;base64,' + base64.b64encode(svg).decode()

    def _hotel_room_service_booking(self):
        """Booking of the guest in house in this room, who may ask and order from it; raises otherwise."""
        self.ensure_one()
        line = self.env['hotel.booking.line'].sudo().search(
            [('room_id', '=', self.id), ('state', '=', 'checked_in')], order='check_in desc', limit=1)
        if not line:
            raise UserError(self.env._("The page of room %(room)s opens when a guest checks in.", room=self.name))
        if line.booking_id.partner_id.hotel_is_blacklisted:
            raise UserError(self.env._("Room service cannot be charged to this room. Please call the front desk."))
        return line.booking_id

    def _hotel_renew_qr_key(self):
        for room in self.sudo():
            room.hotel_qr_key = secrets.token_urlsafe(12)

    def action_renew_qr(self):
        """New key: the printed cards of these rooms stop working; the new cards open for printing."""
        self._hotel_renew_qr_key()
        return self.env.ref('hotel_pos.action_report_room_qr').report_action(self)

    # POS data: rooms are fetched on demand when picked for an order, none at start-up.
    @api.model
    def _load_pos_data_domain(self, data, config):
        return False

    @api.model
    def _load_pos_data_fields(self, config):
        return ['id', 'name']
