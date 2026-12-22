from odoo import http
from odoo.exceptions import UserError
from odoo.http import request

from odoo.addons.hotel_pos.models.pos_order import MAX_QTY, hotel_money


class HotelRoomService(http.Controller):
    """The room's page on the guest's phone, opened from its QR card: requests, food and drinks. The room comes only from
    the signed token in the address."""

    def _room(self, token):
        room = request.env['hotel.room']._hotel_from_qr_token(token)
        if not room:
            raise UserError(request.env._("This QR card is no longer valid. Please ask the front desk for a new one."))
        return room

    def _orders(self, room):
        booking = room._hotel_room_service_booking()
        orders = request.env['pos.order'].sudo().search([
            ('hotel_booking_id', '=', booking.id), ('hotel_room_id', '=', room.id), ('source', '=', 'mobile'),
        ], order='date_order desc', limit=20)
        return {'orders': orders._hotel_room_service_status()}

    def _menu(self, config):
        """Categories of an outlet with the guest price (tax included) of each dish."""
        Order = request.env['pos.order']
        currency = config.currency_id
        products = Order._hotel_room_service_products(config).sorted(lambda p: (p.pos_sequence, p.name))
        shown = config.iface_available_categ_ids if config.limit_categories else products.pos_categ_ids
        categories = {}
        for product in products:
            category = (product.pos_categ_ids & shown).sorted('sequence')[:1]
            price = config.pricelist_id._get_product_price(product, 1.0, currency=currency) if config.pricelist_id else product.lst_price
            taxes = config.default_fiscal_position_id.map_tax(product.taxes_id._filter_taxes_by_company(config.company_id))
            # Tax included, per quantity and rounded like the till rounds a line, so the cart adds up to the order.
            totals = [taxes.compute_all(price, currency, qty, product)['total_included'] for qty in range(1, MAX_QTY + 1)]
            categories.setdefault(category, []).append({
                'id': product.id,
                'name': product.display_name,
                'totals': totals,
                'price_label': hotel_money(request.env, totals[0], currency),
                'image': product.image_128 and f'/web/image/product.template/{product.product_tmpl_id.id}/image_512',
            })
        return [{'name': category.name or request.env._("More"), 'products': items}
                for category, items in sorted(categories.items(), key=lambda item: (not item[0], item[0].sequence))]

    @http.route('/room-service/<string:token>', type='http', auth='public', sitemap=False)
    def room_service(self, token):
        company = request.env.company
        try:
            room = self._room(token)
            company = room.company_id
            booking = room._hotel_room_service_booking()
        except UserError as error:
            return request.render('hotel_pos.room_service_closed', {'company': company, 'message': error.args[0]}, status=403)
        outlets = request.env['pos.order']._hotel_room_service_outlets(company)
        currency = company.currency_id
        return request.render('hotel_pos.room_service_page', {
            'company': company,
            'room': room,
            'token': token,
            'lantern': booking._hotel_lantern(),
            'requests': booking._hotel_request_page(room),
            'requests_url': f'/room-service/{token}/requests',
            'outlets': [{
                'id': config.id,
                'name': config.name,
                'open': config.current_session_id.state == 'opened',
                'categories': self._menu(config),
            } for config in outlets],
            'money': {'symbol': currency.symbol, 'after': currency.position == 'after', 'digits': currency.decimal_places},
        })

    @http.route('/room-service/<string:token>/orders', type='jsonrpc', auth='public')
    def room_service_orders(self, token):
        return self._orders(self._room(token))

    @http.route('/room-service/<string:token>/order', type='jsonrpc', auth='public')
    def room_service_order(self, token, outlet_id, items, note='', uuid=None):
        room = self._room(token)
        config = request.env['pos.config'].sudo().browse(outlet_id if isinstance(outlet_id, int) else 0).exists()
        request.env['pos.order']._hotel_room_service_create(room, config, items, note, uuid)
        return self._orders(room)

    @http.route('/room-service/<string:token>/requests', type='jsonrpc', auth='public')
    def room_requests(self, token):
        room = self._room(token)
        return room._hotel_room_service_booking()._hotel_request_page(room)

    @http.route('/room-service/<string:token>/requests/submit', type='jsonrpc', auth='public')
    def room_request_submit(self, token, type_id, quantity=1, note='', wanted_at=None, **_kwargs):
        room = self._room(token)
        booking = room._hotel_room_service_booking()
        booking._hotel_request_submit(type_id, quantity, note, wanted_at, room, source='qr')
        return booking._hotel_request_page(room)

    @http.route('/room-service/<string:token>/requests/cancel', type='jsonrpc', auth='public')
    def room_request_cancel(self, token, request_id):
        room = self._room(token)
        booking = room._hotel_room_service_booking()
        booking._hotel_request_cancel(request_id)
        return booking._hotel_request_page(room)
