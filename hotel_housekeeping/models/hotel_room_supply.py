from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare

from .hotel_room_sale import MAX_QUANTITY, UNDO_MINUTES

LINEN_STEPS = ('back', 'damaged', 'new')


class HotelRoomSupply(models.Model):
    """How many of what belongs in a room of a type: the drinks of its minibar and its set of linen."""
    _name = 'hotel.room.supply'
    _description = 'Hotel Stock'
    _order = 'room_type_id, kind desc, id'

    room_type_id = fields.Many2one('hotel.room.type', required=True, index=True, ondelete='cascade')
    product_id = fields.Many2one(
        'product.product', required=True, ondelete='cascade',
        domain="[('is_storable', '=', True), ('hotel_room_sale', '!=', 'laundry')]")
    quantity = fields.Integer(required=True, default=1, aggregator=None)
    kind = fields.Selection([('minibar', 'Minibar'), ('linen', 'Linen')], compute='_compute_kind', store=True)
    company_id = fields.Many2one(related='room_type_id.company_id', store=True, index=True)

    _type_product_unique = models.Constraint(
        'UNIQUE(room_type_id, product_id)', "This item is listed for the room type already.")
    _quantity_positive = models.Constraint('CHECK(quantity > 0)', "A room has at least one of it.")

    @api.depends('product_id.hotel_room_sale')
    def _compute_kind(self):
        for supply in self:
            supply.kind = 'minibar' if supply.product_id.hotel_room_sale == 'minibar' else 'linen'

    @api.depends('room_type_id.name', 'product_id.name', 'quantity')
    def _compute_display_name(self):
        for supply in self:
            supply.display_name = f"{supply.room_type_id.name} · {supply.quantity} × {supply.product_id.name}"

    @api.constrains('product_id', 'room_type_id')
    def _check_product(self):
        for supply in self:
            product = supply.product_id
            if not product.is_storable or product.hotel_room_sale == 'laundry':
                raise ValidationError(self.env._(
                    "%s is not kept in stock. Choose goods with \"Track Inventory\" ticked.", product.name))
            product.product_tmpl_id._check_hotel_tracking()
            if product.company_id and product.company_id != supply.company_id:
                raise ValidationError(self.env._("%s belongs to another hotel.", product.name))

    # ------------------------------------------------------------------
    # Shortages
    # ------------------------------------------------------------------
    @api.model
    def _hotel_shortage_rows(self):
        """[(product, on hand, to get)]: reordering rules below their minimum (what is ordered counts), and what the
        store or the linen shelf owes because it was used before it was counted in."""
        self.check_access('read')
        companies = self.env.companies
        rows, ruled = [], set()
        for rule in self.env['stock.warehouse.orderpoint'].sudo().search([('company_id', 'in', companies.ids)]):
            ruled.add((rule.company_id.id, rule.location_id.id, rule.product_id.id))
            if float_compare(rule.qty_forecast, rule.product_min_qty, precision_rounding=rule.product_uom.rounding) < 0:
                rows.append((rule.product_id, rule.qty_on_hand,
                             max(rule.product_max_qty, rule.product_min_qty) - rule.qty_forecast))
        for company in companies:
            products = self.sudo().search([('company_id', '=', company.id)]).product_id | \
                self.env['product.product'].sudo().search([
                    ('hotel_room_sale', '=', 'minibar'), ('is_storable', '=', True),
                    ('company_id', 'in', (company.id, False))])
            if not products or not company.sudo().hotel_linen_location_id:
                continue
            places = company._hotel_stock_places()
            for place in (places['store'], places['linen']):
                for product in products.with_company(company).with_context(location=place.id):
                    if (company.id, place.id, product.id) not in ruled and product.qty_available < 0:
                        rows.append((product, product.qty_available, -product.qty_available))
        return rows

    @api.model
    def _hotel_shortages(self):
        return [{'product': product.display_name, 'left': left, 'needed': needed, 'unit': product.uom_id.name}
                for product, left, needed in self._hotel_shortage_rows()]

    @api.model
    def _hotel_attention(self):
        if not self.env.user.has_group('hotel_base.group_hotel_manager'):
            return []
        return [{
            'key': f'stock-{product.id}-{index}', 'tone': 'danger' if left <= 0 else 'warning', 'icon': 'fa-cubes',
            'title': self.env._("Low stock: %s", product.display_name),
            'text': self.env._("%(left)s %(unit)s left, %(needed)s to get", left=f"{left:g}", needed=f"{needed:g}",
                               unit=product.uom_id.name),
            'due': False, 'room_id': False, 'booking_id': False, 'res_model': 'product.product', 'res_id': product.id,
        } for index, (product, left, needed) in enumerate(self._hotel_shortage_rows())]

    # ------------------------------------------------------------------
    # Housekeeping phone screen (housekeepers have no stock rights: checked here, moved as superuser)
    # ------------------------------------------------------------------
    def _hotel_check_housekeeper(self):
        if not self.env.user.has_group('hotel_housekeeping.group_hotel_housekeeper'):
            raise AccessError(self.env._("Only hotel staff move the hotel's stock."))

    @api.model
    def _hotel_to_refill(self, sales):
        """{product: quantity} to put back into one room after ``sales``: what was used, at most what belongs there."""
        used = defaultdict(int)
        for sale in sales:
            used[sale.product_id] += sale.quantity
        fits = {supply.product_id: supply.quantity for supply in self.sudo().search(
            [('room_type_id', '=', sales[:1].room_type_id.id)])}
        return {product: min(quantity, fits.get(product, quantity)) for product, quantity in used.items()}

    @api.model
    def _hotel_phone_data(self):
        """Minibars waiting to be refilled, floor by floor, and where the linen is."""
        self._hotel_check_housekeeper()
        company = self.env.company
        sales = self.env['hotel.room.sale'].sudo().search([
            ('company_id', '=', company.id), ('kind', '=', 'minibar'), ('refilled', '=', False)])
        sales = sales.filtered(lambda sale: sale.product_id.is_storable)
        floors, take = {}, defaultdict(int)
        for room in sales.room_id.sorted(lambda room: (room.floor_id.sequence, room.floor_id.id, room.sequence, room.name)):
            mine = sales.filtered(lambda sale: sale.room_id == room)
            items = self._hotel_to_refill(mine)
            for product, quantity in items.items():
                take[product] += quantity
            floor = floors.setdefault(room.floor_id.id, {
                'id': room.floor_id.id, 'name': room.floor_id.name or self.env._("No floor"), 'rooms': []})
            floor['rooms'].append({
                'id': room.id, 'name': room.name, 'sale_ids': mine.ids,
                'items': [{'name': product.name, 'quantity': quantity} for product, quantity in items.items()]})
        linen = []
        products = self.sudo().search([('company_id', '=', company.id), ('kind', '=', 'linen')]).product_id
        places = products and company._hotel_stock_places()
        if places:
            counts = {key: {p.id: p.qty_available for p in products.with_company(company).with_context(location=places[key].id)}
                      for key in ('linen', 'laundry')}
            linen = [{
                'id': product.id, 'name': product.name, 'clean': counts['linen'][product.id],
                'laundry': counts['laundry'][product.id],
                'image': f'/web/image/product.product/{product.id}/image_256' if product.image_128 else False,
            } for product in products.sorted('name')]
        return {
            'floors': list(floors.values()),
            'take': [{'name': product.name, 'quantity': quantity} for product, quantity in take.items()],
            'linen': linen,
        }

    @api.model
    def action_hotel_refilled(self, sale_ids, token=None):
        """The minibars behind these counts are full again: the goods go from the main store to the minibars."""
        self._hotel_check_housekeeper()
        sales = self.env['hotel.room.sale'].sudo().browse(sale_ids).exists().filtered(
            lambda sale: sale.company_id in self.env.companies)
        sales.lock_for_update()  # two phones on the same room: it is filled once
        sales = sales.filtered(lambda sale: not sale.refilled and sale.kind == 'minibar' and sale.product_id.is_storable)
        key = token and self._hotel_refill_key(token)
        for room in sales.room_id:
            mine = sales.filtered(lambda sale: sale.room_id == room)
            places = mine[:1].company_id._hotel_stock_places()
            if not places:
                continue
            for product, quantity in self._hotel_to_refill(mine).items():
                self.env['stock.move']._hotel_move(
                    product, quantity, places['store'], places['minibar'], mine[:1].company_id,
                    origin=" ".join(filter(None, (self.env._("Refill of room %s", room.name), key))))
        sales.write({'refilled': True, 'refill_token': key})

    @api.model
    def _hotel_refill_key(self, token):
        return f"[refill:{self.env.uid}:{str(token)[:40]}]"

    @api.model
    def action_hotel_refill_undo(self, token):
        """Take back a "refilled" the user tapped a moment ago: the goods return to the store, the rooms to the list."""
        self._hotel_check_housekeeper()
        key = self._hotel_refill_key(token)
        sales = self.env['hotel.room.sale'].sudo().search([
            ('refill_token', '=', key), ('write_date', '>=', fields.Datetime.now() - timedelta(minutes=UNDO_MINUTES))])
        sales.lock_for_update()
        if not sales:
            return
        for move in self.env['stock.move'].sudo().search([('origin', '=like', f'%{key}')]):
            self.env['stock.move']._hotel_move(
                move.product_id, move.product_uom_qty, move.location_dest_id, move.location_id, move.company_id,
                origin=self.env._("%s, taken back", move.origin))
        sales.write({'refilled': False, 'refill_token': False})

    @api.model
    def action_hotel_linen(self, step, items, token):
        """``items``: [[product id, quantity]]. ``step``: 'back' from the laundry, 'damaged' (out of use: what is in the
        laundry first, then from the shelf) or 'new' from the main store."""
        self._hotel_check_housekeeper()
        company = self.env.company
        places = company._hotel_stock_places()
        origin = f"linen:{self.env.uid}:{str(token)[:40]}"
        if step not in LINEN_STEPS or not places:
            raise UserError(self.env._("That cannot be done with the linen."))
        Move = self.env['stock.move']
        if Move.sudo().search_count([('origin', '=', origin)], limit=1):
            return  # sent twice by a phone with a weak signal
        linen = self.sudo().search([('company_id', '=', company.id), ('kind', '=', 'linen')]).product_id
        for product_id, quantity in items:
            product = linen.filtered(lambda product: product.id == int(product_id))
            quantity = int(quantity)
            if not product or not 0 < quantity <= MAX_QUANTITY * 4:
                raise UserError(self.env._("That cannot be done with the linen."))
            if step == 'back':
                Move._hotel_move(product, quantity, places['laundry'], places['linen'], company, origin=origin)
            elif step == 'new':
                Move._hotel_move(product, quantity, places['store'], places['linen'], company, origin=origin)
            else:
                cost = product.with_company(company).standard_price
                in_laundry = product.with_company(company).with_context(location=places['laundry'].id).qty_available
                first = min(quantity, max(int(in_laundry), 0))
                for place, part in ((places['laundry'], first), (places['linen'], quantity - first)):
                    if part:
                        Move._hotel_move(
                            product, part, place, product.with_company(company).property_stock_inventory, company,
                            origin=origin, hotel_kind='linen', hotel_cost=part * cost)
