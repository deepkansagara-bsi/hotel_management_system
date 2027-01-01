from datetime import timedelta

from odoo import SUPERUSER_ID, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHotelStock(TransactionCase):
    """Minibar and linen: every piece leaves the stock exactly once."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.room_type = cls.env['hotel.room.type'].create({'name': 'Stock Test Type'})
        cls.room = cls.env['hotel.room'].create({'name': 'STK1', 'room_type_id': cls.room_type.id})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Stock Guest', 'email': 'stock@example.com', 'hotel_id_type': 'passport', 'hotel_id_number': 'ST1'})
        Product = cls.env['product.product']
        cls.cola = Product.create({
            'name': 'Test Cola', 'type': 'consu', 'is_storable': True, 'invoice_policy': 'order', 'list_price': 3,
            'standard_price': 1, 'hotel_product_type': 'service', 'hotel_room_sale': 'minibar'})
        cls.shirt = Product.create({
            'name': 'Test Shirt Wash', 'type': 'service', 'invoice_policy': 'order', 'list_price': 4,
            'hotel_product_type': 'service', 'hotel_room_sale': 'laundry'})
        cls.towel = Product.create({'name': 'Test Towel', 'type': 'consu', 'is_storable': True, 'standard_price': 5})
        Supply = cls.env['hotel.room.supply']
        Supply.create({'room_type_id': cls.room_type.id, 'product_id': cls.cola.id, 'quantity': 2})
        Supply.create({'room_type_id': cls.room_type.id, 'product_id': cls.towel.id, 'quantity': 3})
        cls.places = cls.company._hotel_stock_places()
        cls.housekeeper = new_test_user(cls.env, 'st_anna', groups='hotel_housekeeping.group_hotel_housekeeper')
        cls.manager = new_test_user(cls.env, 'st_boss', groups='hotel_base.group_hotel_manager')
        today = fields.Datetime.start_of(fields.Datetime.now(), 'day')
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id,
            'line_ids': [(0, 0, {
                'room_type_id': cls.room_type.id, 'room_id': cls.room.id,
                'check_in': today - timedelta(hours=10), 'check_out': today + timedelta(days=1, hours=12),
            })],
        })
        cls.booking.action_confirm()
        cls.booking.action_check_in()
        cls.task = cls.env['hotel.housekeeping.task'].create({'room_id': cls.room.id, 'task_type': 'stayover'})

    def _on_hand(self, product, place):
        product.invalidate_recordset()
        return product.with_context(location=self.places[place].id).qty_available

    def _leave(self):
        self.booking._hotel_register_payment(
            self.booking.amount_to_pay, self.env['account.journal'].search(
                [('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1))
        self.booking.action_check_out()

    def test_tap_lowers_the_stock_once_and_undo_gives_it_back(self):
        task = self.task.with_user(self.housekeeper)
        task.action_room_sale([[self.cola.id, 2], [self.shirt.id, 1]], 'a')
        task.action_room_sale([[self.cola.id, 2]], 'a')
        self.assertEqual(self._on_hand(self.cola, 'minibar'), -2, "used before it was filled: shown, not blocked")
        self.assertEqual(self._on_hand(self.cola, 'store'), 0)
        self.assertFalse(self.booking.folio_id.picking_ids, "no delivery order on top")
        line = self.booking.folio_id.order_line.filtered(lambda line: line.product_id == self.cola)
        self.assertEqual((line.product_uom_qty, line.qty_delivered), (2, 2))
        moves = self.env['stock.move'].search([('product_id', 'in', (self.cola + self.shirt).ids)])
        self.assertEqual((len(moves), moves.hotel_cost, moves.hotel_room_type_id), (1, 2, self.room_type))
        task.action_room_sale_undo('a')
        self.assertEqual(self._on_hand(self.cola, 'minibar'), 0)
        self.assertEqual(sum(self.env['stock.move'].search([('product_id', '=', self.cola.id)]).mapped('hotel_cost')), 0)
        self.assertFalse(self.booking.folio_id.order_line.filtered(lambda line: line.product_id == self.cola))

    def test_desk_charge_and_changed_quantity(self):
        line = self.booking._hotel_add_service(self.cola, 3)
        line.product_uom_qty = 1
        self.assertEqual((self._on_hand(self.cola, 'minibar'), line.qty_delivered), (-1, 1))
        line.product_uom_qty = 2
        self.assertEqual((self._on_hand(self.cola, 'minibar'), line.qty_delivered), (-2, 2))
        self.assertFalse(self.booking.folio_id.picking_ids)

    def test_cancelled_folio_gives_the_stock_back(self):
        line = self.booking._hotel_add_service(self.cola, 2)
        self.booking.folio_id._action_cancel()
        self.assertEqual((self._on_hand(self.cola, 'minibar'), line.qty_delivered), (0, 0))

    def test_bill_line_from_before_is_left_alone(self):
        line = self.booking._hotel_add_service(self.cola, 2)
        line.qty_delivered_method = 'manual'
        moved = self.env['stock.move'].search_count([('product_id', '=', self.cola.id)])
        line.product_uom_qty = 3
        self.assertEqual(self.env['stock.move'].search_count([('product_id', '=', self.cola.id)]), moved)
        self.assertFalse(self.booking.folio_id.picking_ids)

    def test_charge_after_check_out(self):
        self._leave()
        task = self.env['hotel.housekeeping.task'].search(
            [('room_id', '=', self.room.id), ('task_type', '=', 'checkout')]).with_user(self.housekeeper)
        task.action_room_sale([[self.cola.id, 1]], 'b')
        self.assertEqual(self._on_hand(self.cola, 'minibar'), -1)
        task.action_room_sale_undo('b')
        self.assertEqual(self._on_hand(self.cola, 'minibar'), 0)

    def test_refill_from_the_store(self):
        self.task.with_user(self.housekeeper).action_room_sale([[self.cola.id, 3]], 'c')
        Supply = self.env['hotel.room.supply'].with_user(self.housekeeper)
        room = [room for floor in Supply._hotel_phone_data()['floors'] for room in floor['rooms']
                if room['id'] == self.room.id]
        self.assertEqual(room[0]['items'], [{'name': 'Test Cola', 'quantity': 2}], "no more than fits in the minibar")
        Supply.action_hotel_refilled(room[0]['sale_ids'])
        Supply.action_hotel_refilled(room[0]['sale_ids'])
        self.assertEqual((self._on_hand(self.cola, 'store'), self._on_hand(self.cola, 'minibar')), (-2, -1))
        self.assertNotIn(self.room.id, [r['id'] for f in Supply._hotel_phone_data()['floors'] for r in f['rooms']])

    def _to_refill(self):
        Supply = self.env['hotel.room.supply'].with_user(self.housekeeper)
        return [(item['name'], item['quantity']) for floor in Supply._hotel_phone_data()['floors']
                for room in floor['rooms'] if room['id'] == self.room.id for item in room['items']]

    def test_desk_charge_is_on_the_refill_list(self):
        line = self.booking._hotel_add_service(self.cola, 2)
        self.assertEqual(self._to_refill(), [('Test Cola', 2)])
        line.product_uom_qty = 1
        self.assertEqual(self._to_refill(), [('Test Cola', 1)])
        line.product_uom_qty = 0
        self.assertEqual(self._to_refill(), [])

    def test_refilled_can_be_undone(self):
        self.task.with_user(self.housekeeper).action_room_sale([[self.cola.id, 1]], 'r')
        Supply = self.env['hotel.room.supply'].with_user(self.housekeeper)
        sales = self.env['hotel.room.sale'].search([('token', '=', 'r')])
        Supply.action_hotel_refilled(sales.ids, 'tap')
        self.assertEqual((self._on_hand(self.cola, 'store'), self._to_refill()), (-1, []))
        Supply.action_hotel_refill_undo('tap')
        Supply.action_hotel_refill_undo('tap')
        self.assertEqual((self._on_hand(self.cola, 'store'), self._on_hand(self.cola, 'minibar')), (0, -1))
        self.assertEqual(self._to_refill(), [('Test Cola', 1)])

    def test_room_goods_are_not_tracked_by_lot(self):
        for product in (self.cola, self.towel):
            with self.assertRaisesRegex(ValidationError, "lot or serial"):
                product.tracking = 'lot'

    def test_linen_round(self):
        self.task.with_user(self.housekeeper).action_done()
        self.task.action_inspect()
        self.assertEqual((self._on_hand(self.towel, 'linen'), self._on_hand(self.towel, 'laundry')), (-3, 3))
        Supply = self.env['hotel.room.supply'].with_user(self.housekeeper)
        Supply.action_hotel_linen('new', [[self.towel.id, 5]], 'x')
        Supply.action_hotel_linen('back', [[self.towel.id, 2]], 'y')
        Supply.action_hotel_linen('back', [[self.towel.id, 2]], 'y')
        self.assertEqual((self._on_hand(self.towel, 'linen'), self._on_hand(self.towel, 'laundry')), (4, 1))
        Supply.action_hotel_linen('damaged', [[self.towel.id, 2]], 'z')
        self.assertEqual((self._on_hand(self.towel, 'linen'), self._on_hand(self.towel, 'laundry')), (3, 0))
        self.assertEqual(sum(self.env['stock.move'].search(
            [('product_id', '=', self.towel.id), ('hotel_kind', '=', 'linen')]).mapped('hotel_cost')), 10)

    def test_low_stock_and_purchase(self):
        vendor = self.env['res.partner'].create({'name': 'Test Drinks Vendor'})
        self.cola.seller_ids = [(0, 0, {'partner_id': vendor.id, 'price': 1})]
        rule = self.env['stock.warehouse.orderpoint'].with_user(self.manager).create({
            'product_id': self.cola.id, 'location_id': self.places['store'].id, 'product_min_qty': 10,
            'product_max_qty': 30, 'trigger': 'manual'})
        Supply = self.env['hotel.room.supply'].with_user(self.manager)
        mine = [row for row in Supply._hotel_shortages() if row['product'] == 'Test Cola']
        self.assertEqual(mine, [{'product': 'Test Cola', 'left': 0, 'needed': 30, 'unit': self.cola.uom_id.name}])
        self.assertIn(self.cola.id, [item['res_id'] for item in Supply._hotel_attention()])
        self.assertFalse(self.env['hotel.room.supply'].with_user(self.housekeeper)._hotel_attention())
        rule.action_replenish()
        self.env.invalidate_all()
        order = self.env['purchase.order'].with_user(self.manager).search([('partner_id', '=', vendor.id)])
        self.assertEqual(order.order_line.product_qty, 30)
        self.assertNotIn(self.cola.id, [item['res_id'] for item in Supply._hotel_attention()], "ordered already")
        order.button_confirm()
        order.picking_ids.move_ids.quantity = 30
        order.picking_ids.button_validate()
        self.assertEqual(self._on_hand(self.cola, 'store'), 30)

    def test_order_keeps_the_minimum(self):
        """Rules made by the system (example data, an import): Odoo takes them for its own proposals."""
        vendor = self.env['res.partner'].create({'name': 'Test Drinks Vendor'})
        self.cola.seller_ids = [(0, 0, {'partner_id': vendor.id, 'price': 1})]
        Rule = self.env['stock.warehouse.orderpoint']
        place = {'location_id': self.places['store'].id, 'trigger': 'manual'}
        rule = Rule.create({**place, 'product_id': self.cola.id, 'product_min_qty': 10, 'product_max_qty': 30})
        proposal = Rule.create({**place, 'product_id': self.towel.id, 'product_min_qty': 0, 'product_max_qty': 0})
        self.assertEqual((rule | proposal).create_uid.id, SUPERUSER_ID)
        rule.with_user(self.manager).action_replenish()
        self.env.invalidate_all()
        self.assertEqual((rule.exists(), rule.qty_to_order, rule.product_max_qty), (rule, 0, 30))
        removed = (rule | proposal).with_user(self.manager)._unlink_processed_orderpoints()
        self.assertEqual((removed.ids, rule.exists(), proposal.exists()), (proposal.ids, rule, Rule))
        rule.with_user(self.manager).unlink()
        self.assertFalse(rule.exists(), "The manager can still delete it")

    def test_rights(self):
        Supply = self.env['hotel.room.supply']
        with self.assertRaises(AccessError):
            Supply.with_user(self.housekeeper).search([], limit=1).write({'quantity': 9})
        with self.assertRaises(AccessError):
            self.env['stock.move'].with_user(self.housekeeper).search([])
        portal = new_test_user(self.env, 'st_portal', groups='base.group_portal')
        for call in (lambda s: s.search([]), lambda s: s._hotel_phone_data(), lambda s: s.action_hotel_refilled([1]),
                     lambda s: s.action_hotel_linen('back', [[self.towel.id, 1]], 'p')):
            with self.assertRaises(AccessError):
                call(Supply.with_user(portal))
        with self.assertRaises(ValidationError):
            Supply.create({'room_type_id': self.room_type.id, 'product_id': self.shirt.id})
