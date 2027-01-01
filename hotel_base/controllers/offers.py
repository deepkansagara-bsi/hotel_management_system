"""The "no more offers" link of an offer email: no sign-in, one click and a confirmation."""
from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request


class HotelOffers(http.Controller):

    @http.route('/offers/stop/<int:partner_id>/<string:token>', type='http', auth='public', website=True, sitemap=False,
                methods=['GET', 'POST'])
    def stop(self, partner_id, token, **post):
        guest = request.env['res.partner']._hotel_offers_guest(partner_id, token)
        if not guest:
            raise NotFound()
        done = request.httprequest.method == 'POST'  # a mail scanner opening the link changes nothing
        if done:
            guest._hotel_offers_stop()
        return request.render('hotel_base.offers_stop', {'done': done, 'company': request.env.company.sudo()})
