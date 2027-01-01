from odoo import Command, api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # The main store is the warehouse's stock itself; these three stand beside it.
    hotel_minibar_location_id = fields.Many2one('stock.location', string="Minibars", readonly=True)
    hotel_linen_location_id = fields.Many2one('stock.location', string="Clean Linen", readonly=True)
    hotel_laundry_location_id = fields.Many2one('stock.location', string="In the Laundry", readonly=True)

    def _hotel_stock_places(self):
        """{'store', 'minibar', 'linen', 'laundry'}: the stock places of the hotel, made the first time they are needed;
        None for a company without a warehouse."""
        self.ensure_one()
        company = self.sudo()
        warehouse = company.env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            return None
        places = {'store': warehouse.lot_stock_id}
        for key, name in (('minibar', self.env._("Minibars")), ('linen', self.env._("Clean Linen")),
                          ('laundry', self.env._("In the Laundry"))):
            field = f'hotel_{key}_location_id'
            if not company[field]:
                company[field] = company.env['stock.location'].create({
                    'name': name, 'usage': 'internal', 'location_id': warehouse.view_location_id.id,
                    'company_id': company.id})
            places[key] = company[field]
        return places

    @api.model
    def _hotel_setup_stock_places(self):
        for company in self.search([('chart_template', '!=', False)]):
            company._hotel_stock_places()


class StockWarehouseOrderpoint(models.Model):
    _inherit = 'stock.warehouse.orderpoint'

    # Odoo removes what it proposed itself (made by the system, by hand, nothing to order). A line with a minimum or a
    # maximum is the hotel's own rule, whoever made it: it stays and warns again next time.
    def action_replenish(self, force_to_max=False):
        return super(StockWarehouseOrderpoint, self.with_context(hotel_keep_rules=True)).action_replenish(force_to_max)

    @api.autovacuum
    def _unlink_processed_orderpoints(self):
        removed = super(StockWarehouseOrderpoint, self.with_context(hotel_keep_rules=True))._unlink_processed_orderpoints()
        return removed - removed.exists()

    def unlink(self):
        if self.env.context.get('hotel_keep_rules'):
            self = self.filtered(lambda rule: not rule.product_min_qty and not rule.product_max_qty)
        return super().unlink()


class StockMove(models.Model):
    _inherit = 'stock.move'

    hotel_kind = fields.Selection([('minibar', 'Minibar'), ('linen', 'Linen')], string="Room Cost", readonly=True)
    hotel_room_type_id = fields.Many2one('hotel.room.type', string="Room Type", readonly=True, index='btree_not_null')
    hotel_cost = fields.Float(string="Cost", digits='Product Price', readonly=True,
                              help="What was used up or thrown away, at the cost price of that day.")

    @api.model
    def _hotel_move(self, product, quantity, source, destination, company, **values):
        """Move goods now (superuser). Short stock never stops the work: the place goes below zero and shows it."""
        product = product.sudo().with_company(company)
        move = self.sudo().with_company(company).create({
            'product_id': product.id, 'product_uom_qty': quantity, 'product_uom': product.uom_id.id,
            'location_id': source.id, 'location_dest_id': destination.id, 'company_id': company.id, 'picked': True,
            'move_line_ids': [Command.create({
                'product_id': product.id, 'quantity': quantity, 'product_uom_id': product.uom_id.id,
                'location_id': source.id, 'location_dest_id': destination.id, 'company_id': company.id,
            })],
            **values,
        })
        move._action_done()
        return move

    @api.model
    def _hotel_minibar_used(self, product, quantity, company, room_type_id, sale_line=None):
        """``quantity`` of ``product`` drunk or eaten in a room; negative: taken back."""
        places = company._hotel_stock_places()
        if not places or not quantity:
            return
        guest = self.env.ref('stock.stock_location_customers')
        back = quantity < 0
        cost = quantity * product.sudo().with_company(company).standard_price
        self._hotel_move(
            product, abs(quantity), guest if back else places['minibar'], places['minibar'] if back else guest, company,
            hotel_kind='minibar', hotel_room_type_id=room_type_id, hotel_cost=cost,
            sale_line_id=sale_line.id if sale_line else False, to_refund=back,
            origin=sale_line.order_id.name if sale_line else False)
