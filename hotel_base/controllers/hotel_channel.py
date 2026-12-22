import json

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request
from odoo.tools import consteq

NO_STORE = [('Cache-Control', 'no-store'), ('X-Robots-Tag', 'noindex')]


class HotelChannelController(http.Controller):
    """Feeds that booking sites read, and the reservation API a channel manager service calls.
    Each channel has two secret, renewable keys: one in the feed addresses (read only), one for the API."""

    def _channel(self, token, field):
        if not token or len(token) < 32:
            return None
        channel = request.env['hotel.channel'].sudo().search([(field, '=', token)], limit=1)
        return channel._hotel_env() if channel and consteq(channel[field], token) else None

    def _feed_channel(self, token):
        channel = self._channel(token, 'feed_token')
        if not channel:
            raise NotFound()
        channel._hotel_feed_read()
        return channel

    @http.route('/hotel/channel/<string:token>/ari.json', type='http', auth='public', methods=['GET'],
                csrf=False, sitemap=False)
    def ari(self, token, start=None, days=None):
        channel = self._feed_channel(token)
        try:
            days = int(days) if days else None
            if days is not None and days < 1:
                raise ValueError
            ari = channel._hotel_ari(start, days)
        except ValueError:
            return request.make_json_response({'error': 'start must be YYYY-MM-DD, days a number from 1'}, status=400)
        return request.make_json_response(ari, headers=NO_STORE)

    @http.route(['/hotel/channel/<string:token>/room/<int:room_id>.ics',
                 '/hotel/channel/<string:token>/type/<int:type_id>.ics'],
                type='http', auth='public', methods=['GET'], csrf=False, sitemap=False)
    def calendar(self, token, room_id=None, type_id=None):
        channel = self._feed_channel(token)
        room = channel.env['hotel.room'].browse(room_id).exists() if room_id else None
        room_type = channel.env['hotel.room.type'].browse(type_id).exists() if type_id else None
        text = (room or room_type) and channel._hotel_ical(room=room, room_type=room_type)
        if not text:
            raise NotFound()
        return request.make_response(text, headers=[('Content-Type', 'text/calendar; charset=utf-8'), *NO_STORE])

    @http.route('/hotel/channel/reservations', type='http', auth='public', methods=['POST'], csrf=False, sitemap=False)
    def reservations(self):
        """POST {"reservations": [{ref, status, room_type, check_in, check_out, rooms, adults, children,
        guest: {name, email, phone}, amount, note}]} with the header "Authorization: Bearer <API key>"."""
        auth = request.httprequest.headers.get('Authorization', '')
        channel = self._channel(auth[7:].strip() if auth[:7].lower() == 'bearer ' else '', 'api_token')
        if not channel:
            return request.make_json_response({'error': 'invalid API key'}, status=401, headers=NO_STORE)
        try:
            body = json.loads(request.httprequest.get_data(as_text=True))
            payloads = body['reservations'] if isinstance(body, dict) else body
            if not isinstance(payloads, list) or len(payloads) > 500:
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return request.make_json_response(
                {'error': 'send JSON: {"reservations": [...]}, at most 500 at a time'}, status=400, headers=NO_STORE)
        return request.make_json_response({'results': channel._hotel_import(payloads, 'api')}, headers=NO_STORE)
