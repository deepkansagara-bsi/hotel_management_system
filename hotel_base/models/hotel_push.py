"""Messages to the guest's phone (Odoo's web push). The phones subscribe on the website (hotel_website); here is what is
said to them. Messages wait in Odoo's push queue until the staff's action is saved, so they never hold it up or break it."""
import json
import re
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import api, fields, models

READY = ('clean', 'inspected')
BODY_MAX = 300  # a phone shows a few lines, and a push message may not be large
# The services that carry messages to phones: Chrome, Edge and Samsung (Google), Safari, Firefox and Windows. The server
# posts to the address a phone gives, so no other address is taken. The whole "host:port" part must match: nothing that
# one library reads as the host and another does not (user, backslash, other port) gets through.
PUSH_HOSTS = re.compile(
    r'([a-z0-9-]+\.)*(fcm\.googleapis\.com|push\.apple\.com|push\.services\.mozilla\.com|notify\.windows\.com)(:443)?')


def is_push_address(endpoint):
    try:
        url = urlsplit(endpoint)
    except ValueError:
        return False
    return url.scheme == 'https' and bool(PUSH_HOSTS.fullmatch(url.netloc.lower()))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _hotel_push(self, title, body, url):
        """Send to every phone of the guest; ``url`` (a page of the website) opens at a tap. False when there is none."""
        # Odoo lets a user store any address, so it is checked again before the server posts to it
        devices = self.env['mail.push.device'].sudo().search([('partner_id', 'in', self.ids)]).filtered(
            lambda device: is_push_address(device.endpoint))
        if not devices:
            return False
        payload = json.dumps({'title': title, 'options': {'body': (body or '')[:BODY_MAX], 'data': {'url': url}}})
        self.env['mail.push'].sudo().create([{'mail_push_device_id': device.id, 'payload': payload} for device in devices])
        self.env.ref('mail.ir_cron_web_push_notification').sudo()._trigger()
        return True


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    app_ready_told = fields.Boolean(string="Told That the Room Is Ready", copy=False)

    def _hotel_push_guest(self, title, body, anchor=''):
        """To the guest of this booking, opening their stay page. ``title`` and ``body``: called with the guest's
        translator, so the words are in the guest's language."""
        self.ensure_one()
        booking = self.sudo()
        _ = booking.with_context(lang=booking.partner_id.lang).env._
        # The path only: the phone opens it on the address it knows the website by
        page = urlsplit(booking._hotel_guest_links().get('booking', ''))
        url = f'{page.path}?{page.query}{anchor}' if page.path else '/app'
        return booking.partner_id._hotel_push(title(_), body(_), url)

    def _hotel_push_room_ready(self):
        """Tell guests who arrive today, once, that all their rooms are clean and empty."""
        for booking in self.sudo().filtered(lambda b: b.state == 'confirmed' and not b.app_ready_told):
            if booking.group_id and not booking.group_guest_name:
                continue  # in the organiser's name: not a message for every room of the group
            hotel, rooms = booking._hotel_tz(), booking.line_ids.room_id
            if (fields.Datetime.context_timestamp(hotel, booking.check_in).date() != fields.Date.context_today(hotel)
                    or not rooms or booking.line_ids.filtered(lambda line: not line.room_id)
                    or any(room.housekeeping_state not in READY for room in rooms)
                    or self.env['hotel.booking.line'].sudo().search_count(
                        [('room_id', 'in', rooms.ids), ('state', '=', 'checked_in')], limit=1)):
                continue
            names = ", ".join(rooms.mapped('name'))
            booking.app_ready_told = booking._hotel_push_guest(
                lambda _: _("Your room is ready"), lambda _: _("Room %s is waiting for you.", names))

    @api.model
    def _hotel_cron_rooms_ready(self):
        """Rooms that were clean all along: said when check-in time comes (see _cron_hourly)."""
        now = fields.Datetime.now()
        self.search([('state', '=', 'confirmed'), ('app_ready_told', '=', False), ('check_in', '<=', now),
                     ('check_in', '>', now - timedelta(days=1))])._hotel_push_room_ready()


class HotelReservation(models.Model):
    """A table, treatment, trip or car: the guest hears what the hotel did with it, never what they just did themselves."""
    _inherit = 'hotel.reservation'

    @api.model_create_multi
    def create(self, vals_list):
        reservations = super().create(vals_list)
        reservations.filtered(lambda r: r.source == 'desk' and r.state == 'confirmed')._hotel_push_news(
            lambda _: _("Your booking is confirmed"))
        return reservations

    def write(self, vals):
        before = {reservation: (reservation.state, reservation.start, reservation.activity_id) for reservation in self}
        result = super().write(vals)
        for reservation, (state, start, activity) in before.items():
            if reservation.state == 'cancelled' and state == 'confirmed':
                reservation._hotel_push_news(lambda _: _("Your booking is cancelled"))
            elif reservation.state == 'confirmed' and state == 'cancelled':
                reservation._hotel_push_news(lambda _: _("Your booking is confirmed"))
            elif reservation.state == 'confirmed' and (reservation.start, reservation.activity_id) != (start, activity):
                reservation._hotel_push_news(lambda _: _("Your booking has changed"))
        return result

    def _hotel_push_news(self, title):
        now = fields.Datetime.now()
        for reservation in self.sudo():
            guest = reservation.partner_id
            if not guest or guest == self.env.user.partner_id or reservation.start <= now:
                continue
            theirs = reservation.with_context(lang=guest.lang)
            guest._hotel_push(title(theirs.env._), theirs.env._(
                "%(what)s, %(when)s", what=theirs.activity_id.name, when=theirs._hotel_when()),
                f'/my/experiences#r{reservation.id}')


class HotelRequest(models.Model):
    _inherit = 'hotel.request'

    def _hotel_push_status(self):
        for request in self.sudo():
            theirs = request.with_context(lang=request.partner_id.lang)  # in the guest's language, not the staff's
            request.booking_id._hotel_push_guest(
                lambda _: theirs._hotel_label(), lambda _: theirs._hotel_status(), '#ask')

    def _hotel_push_reply(self):
        for request in self.sudo().filtered('reply'):
            request.booking_id._hotel_push_guest(
                lambda _: _("A message from the front desk"), lambda _: request.reply, '#ask')
