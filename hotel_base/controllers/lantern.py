from odoo import http
from odoo.http import request

from odoo.addons.hotel_base.tools import lantern


class HotelLantern(http.Controller):

    @http.route('/hotel/lantern/<string(length=16):key>.<any(svg,png):kind>', type='http', auth='public', sitemap=False,
                save_session=False, readonly=True)
    def lantern(self, key, kind):
        """The lantern of a key (hotel.booking._hotel_lantern_key). The key tells nothing about the booking, so anyone with the
        picture's address may see it, also a mail program; it never changes, so browsers keep it."""
        content = lantern.svg(key) if kind == 'svg' else lantern.png(key)
        return request.make_response(content, [
            ('Content-Type', 'image/svg+xml' if kind == 'svg' else 'image/png'),
            ('Cache-Control', 'public, max-age=31536000, immutable')])
