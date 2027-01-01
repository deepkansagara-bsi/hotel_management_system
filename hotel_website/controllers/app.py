"""The guest app: the website installed on the guest's phone. Manifest, service worker, its front page /app and the
switch for messages on the phone."""
import hashlib

from markupsafe import Markup
from werkzeug.exceptions import BadRequest

from odoo import http
from odoo.http import request
from odoo.tools import file_open

from odoo.addons.hotel_base.controllers.webmanifest import NIGHT, app_icons
from odoo.addons.hotel_base.models.hotel_push import is_push_address
from odoo.addons.hotel_base.tools import lantern

from .main import hotel_values

PHONES_PER_GUEST = 10


def _source(name):
    with file_open(f'hotel_website/static/src/app/{name}') as file:
        return file.read()


class HotelApp(http.Controller):

    def _offline_page(self):
        company = request.website.company_id.sudo()
        return request.env['ir.qweb']._render('hotel_website.app_offline', {
            'company': company, 'html_lang': request.env.lang.replace('_', '-'),
            'style': Markup(_source('offline.css')), 'script': Markup(_source('offline.js'))})

    @http.route('/app/manifest.webmanifest', type='http', auth='public', website=True, multilang=False, sitemap=False,
                readonly=True)
    def app_manifest(self):
        name = request.website.company_id.sudo().name
        return request.make_json_response({
            'name': name, 'short_name': name, 'id': '/app', 'start_url': '/app', 'scope': '/', 'display': 'standalone',
            'background_color': NIGHT, 'theme_color': NIGHT, 'icons': app_icons('any maskable'),
        }, {'Content-Type': 'application/manifest+json'})

    @http.route('/app-sw.js', type='http', auth='public', website=True, multilang=False, sitemap=False, readonly=True)
    def app_service_worker(self):
        """At the root, so that it serves the whole website. Its cache is named after what it keeps: a changed offline page
        (or worker) is fetched anew."""
        script = _source('sw.js')
        version = hashlib.sha1((script + str(self._offline_page())).encode()).hexdigest()[:12]
        return request.make_response(f'const CACHE = "hotel-app-{version}";\n{script}', [
            ('Content-Type', 'text/javascript'), ('Cache-Control', 'no-cache')])

    @http.route('/app/offline', type='http', auth='public', website=True, multilang=False, sitemap=False, readonly=True)
    def app_offline(self):
        """The one page the phone keeps: nothing private is in it; it shows what the phone saved itself."""
        return request.make_response(self._offline_page(), [('Content-Type', 'text/html; charset=utf-8')])

    @http.route('/app', type='http', auth='public', website=True, sitemap=True)
    def app_home(self, **kwargs):
        user = request.env.user
        Booking = request.env['hotel.booking']
        booking = Booking.sudo().browse() if user._is_public() else Booking._website_current(user.partner_id)
        values = hotel_values()
        if booking:
            booking = booking._hotel_tz()
        response = request.render('hotel_website.app_page', {
            **values, 'booking': booking, 'guest': not user._is_public(), 'first_name': (user.name or '').split(' ')[0],
            'company': booking.company_id or values['hotel_company'],
            'tiles': Booking._hotel_app_tiles(booking), 'now': booking._hotel_app_next() if booking else {},
            'lantern_svg': booking and Markup(lantern.svg(booking._hotel_lantern_key())),
        })
        response.headers['Cache-Control'] = 'no-store'
        return response

    # ------------------------------------------------------------------
    # Messages on the phone (mail.push.device, as Odoo's own web push)
    # ------------------------------------------------------------------
    @http.route('/app/push/key', type='jsonrpc', auth='user', website=True)
    def app_push_key(self):
        return request.env['mail.push.device'].get_web_push_vapid_public_key()

    @http.route('/app/push/subscribe', type='jsonrpc', auth='user', website=True)
    def app_push_subscribe(self, endpoint, keys, vapid_public_key):
        if not is_push_address(str(endpoint)) or len(endpoint) > 1000 \
                or not isinstance(keys, dict) or not all(isinstance(keys.get(name), str) for name in ('p256dh', 'auth')):
            raise BadRequest()
        devices = request.env['mail.push.device']
        devices.register_devices(endpoint=endpoint, keys={name: keys[name][:200] for name in ('p256dh', 'auth')},
                                 vapid_public_key=vapid_public_key)
        # The oldest phones of somebody who has had very many are forgotten
        devices.sudo().search([('partner_id', '=', request.env.user.partner_id.id)], order='id desc',
                              offset=PHONES_PER_GUEST).unlink()
        return True

    @http.route('/app/push/unsubscribe', type='jsonrpc', auth='user', website=True)
    def app_push_unsubscribe(self, endpoint):
        request.env['mail.push.device'].sudo().search(
            [('endpoint', '=', str(endpoint)), ('partner_id', '=', request.env.user.partner_id.id)]).unlink()
        return True
