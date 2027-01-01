import json
import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_amount, format_datetime

MAX_QTY = 20


def hotel_money(env, amount, currency):
    """Amount as the rest of the guest site writes it: $17.83, no space."""
    return format_amount(env, amount, currency).replace('\N{NO-BREAK SPACE}', '')


class PosOrder(models.Model):
    _inherit = 'pos.order'

    hotel_booking_id = fields.Many2one('hotel.booking', string="Hotel Booking", readonly=True, index='btree_not_null')
    hotel_room_id = fields.Many2one('hotel.room', string="Room", readonly=True)
    hotel_room_charge = fields.Monetary(
        string="Charged to Room", compute='_compute_hotel_room_charge', store=True,
        help="Part of the order paid with a Charge to Room method.")

    @api.depends('payment_ids.amount', 'payment_ids.payment_method_id')
    def _compute_hotel_room_charge(self):
        for order in self:
            order.hotel_room_charge = sum(
                order.payment_ids.filtered('payment_method_id.hotel_charge_to_room').mapped('amount'))

    def action_pos_order_paid(self):
        if self.hotel_room_charge:
            booking = self.hotel_booking_id
            if booking.state != 'checked_in':
                raise ValidationError(self.env._("Only a checked-in guest can charge to the room. Choose an in-house room."))
            if booking.partner_id.hotel_is_blacklisted:
                raise ValidationError(self.env._("%(guest)s is blacklisted: room charges are not allowed.", guest=booking.partner_id.name))
            if self.partner_id != booking.partner_id:
                raise ValidationError(self.env._(
                    "A room charge must be billed to the booking guest, %(guest)s.", guest=booking.partner_id.name))
            group = booking.sudo().group_id  # sudo: a waiter has no rights on groups
            if self.to_invoice and group.billing == 'organiser':
                raise ValidationError(self.env._(
                    "The organiser of %(group)s pays for this room: charge it without an invoice.",
                    group=group.name))
        return super().action_pos_order_paid()

    # ------------------------------------------------------------------
    # Room service ordered by the guest from the room's QR code (public pages run as superuser)
    # ------------------------------------------------------------------
    @api.model
    def _hotel_room_service_outlets(self, company):
        """Tills that take room charges: their menus are offered in the rooms."""
        return self.env['pos.config'].sudo().search([
            ('company_id', '=', company.id), ('payment_method_ids.hotel_charge_to_room', '=', True)])

    @api.model
    def _hotel_room_service_products(self, config):
        """What the guest may order from an outlet: its self-order products, without combos."""
        templates = self.env['product.template'].sudo().search(Domain.AND([
            self.env['product.template']._load_pos_data_domain({}, config),
            [('self_order_available', '=', True), ('type', '!=', 'combo')],
        ]))
        return templates.product_variant_ids

    @api.model
    def _hotel_menu(self, config, most=MAX_QTY):
        """Categories of an outlet with the guest price (tax included) of each dish, for 1 to ``most`` of it."""
        currency = config.currency_id
        products = self._hotel_room_service_products(config).sorted(lambda p: (p.pos_sequence, p.name))
        shown = config.iface_available_categ_ids if config.limit_categories else products.pos_categ_ids
        categories = {}
        for product in products:
            category = (product.pos_categ_ids & shown).sorted('sequence')[:1]
            price = config.pricelist_id._get_product_price(product, 1.0, currency=currency) if config.pricelist_id else product.lst_price
            taxes = config.default_fiscal_position_id.map_tax(product.taxes_id._filter_taxes_by_company(config.company_id))
            # Tax included, per quantity and rounded like the till rounds a line, so the cart adds up to the order.
            totals = [taxes.compute_all(price, currency, qty, product)['total_included'] for qty in range(1, most + 1)]
            categories.setdefault(category, []).append({
                'id': product.id,
                'name': product.display_name,
                'totals': totals,
                'price_label': hotel_money(self.env, totals[0], currency),
                'image': product.image_128 and f'/web/image/product.template/{product.product_tmpl_id.id}/image_512',
            })
        return [{'name': category.name or self.env._("More"), 'products': items}
                for category, items in sorted(categories.items(), key=lambda item: (not item[0], item[0].sequence))]

    @api.model
    def _hotel_room_service_create(self, room, config, items, note='', order_uuid=None):
        """Open a room-service order in the outlet's till for the guest in house in ``room``.

        Only product ids and quantities come from the guest; the room comes from the signed QR token,
        prices from the outlet's pricelist. The waiter charges it to the room when it is served."""
        booking = room._hotel_room_service_booking()
        if config not in self._hotel_room_service_outlets(room.company_id):
            raise UserError(self.env._("This menu does not serve the rooms."))
        if config.current_session_id.state != 'opened':
            raise UserError(self.env._("%(outlet)s is closed right now.", outlet=config.name))
        try:
            order_uuid = str(uuid.UUID(order_uuid))
        except (TypeError, ValueError, AttributeError):
            order_uuid = str(uuid.uuid4())
        if existing := self.sudo().search([('uuid', '=', order_uuid), ('hotel_room_id', '=', room.id)], limit=1):
            return existing  # the guest's phone sent the same order twice
        menu = self._hotel_room_service_products(config)
        quantities = {}
        for item in items or []:
            product = menu.filtered(lambda p: p.id == item.get('product_id'))
            qty = item.get('qty')
            if not product or not isinstance(qty, int) or isinstance(qty, bool) or not 0 < qty <= MAX_QTY:
                raise UserError(self.env._("Something in your order is no longer on the menu. Please check it again."))
            quantities[product] = quantities.get(product, 0) + qty
        if not quantities:
            raise UserError(self.env._("Your order is empty."))

        reference, tracking = config._get_next_order_refs()
        session = config.current_session_id
        Order = self.sudo().with_company(config.company_id)
        result = Order.sync_from_ui([{
            'uuid': order_uuid,
            'session_id': session.id,
            'company_id': config.company_id.id,
            'user_id': session.user_id.id,
            'pricelist_id': config.pricelist_id.id,
            'fiscal_position_id': config.default_fiscal_position_id.id,
            'partner_id': booking.partner_id.id,
            'hotel_booking_id': booking.id,
            'hotel_room_id': room.id,
            'source': 'mobile',
            'state': 'draft',
            'pos_reference': reference,
            'tracking_number': f"R{tracking}",
            'ticket_code': uuid.uuid4().hex[:5],  # printed on the receipt, to ask for an invoice
            'floating_order_name': self.env._("Room %s", room.name),  # as the till names room-service orders
            'general_customer_note': (note or '').strip()[:500],
            'date_order': fields.Datetime.to_string(fields.Datetime.now()),
            'amount_tax': 0, 'amount_total': 0, 'amount_paid': 0, 'amount_return': 0,
            'lines': [(0, 0, {
                'uuid': str(uuid.uuid4()),
                'product_id': product.id,
                'qty': qty,
                'price_unit': 0, 'price_subtotal': 0, 'price_subtotal_incl': 0,
                'tax_ids': [(6, 0, product.taxes_id._filter_taxes_by_company(config.company_id).ids)],
                'full_product_name': product.display_name,
            }) for product, qty in quantities.items()],
        }])
        order = Order.browse(result['pos.order'][0]['id'])
        order.recompute_prices()
        config._notify('HOTEL_ROOM_SERVICE', {'room': room.name})
        return order

    def _hotel_room_service_status(self):
        """What the guest sees of their room-service orders."""
        labels = {
            'received': self.env._("Received"),
            'preparing': self.env._("Being prepared"),
            'served': self.env._("Served · on your room bill"),
            'cancelled': self.env._("Cancelled"),
        }
        result = []
        for order in self.sorted('date_order', reverse=True):
            if order.state == 'cancel':
                status = 'cancelled'
            elif order.state != 'draft':
                status = 'served'
            else:
                sent = json.loads(order.last_order_preparation_change or '{}').get('lines')
                status = 'preparing' if sent else 'received'
            result.append({
                'id': order.id,
                'outlet': order.config_id.name,
                'time': format_datetime(self.env, order.date_order, tz=order.company_id._hotel_tz_name(), dt_format='HH:mm'),
                'items': [f"{line.qty:g} × {line.product_id.name}" for line in order.lines],
                'total': hotel_money(self.env, order.amount_total, order.currency_id),
                'status': status,
                'label': labels[status],
            })
        return result
