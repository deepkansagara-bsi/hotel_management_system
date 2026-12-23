from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestRoomServices(TransactionCase):
    """Minibar, laundry and lost and found from the housekeeping phone."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.room_type = cls.env['hotel.room.type'].create({'name': 'Sale Test Type'})
        cls.room = cls.env['hotel.room'].create({'name': 'MBT1', 'room_type_id': cls.room_type.id})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Minibar Guest', 'email': 'guest@example.com', 'hotel_id_type': 'passport', 'hotel_id_number': 'MB123456'})
        cls.water = cls.env['product.product'].create({
            'name': 'Test Water', 'type': 'service', 'invoice_policy': 'order', 'list_price': 3,
            'hotel_product_type': 'service', 'hotel_room_sale': 'minibar'})
        cls.housekeeper = new_test_user(cls.env, 'mb_anna', groups='hotel_housekeeping.group_hotel_housekeeper')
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

    def _lines(self):
        return self.booking.folio_id.order_line.filtered(lambda line: line.product_id == self.water)

    def test_sale_goes_on_the_bill_once_and_can_be_undone(self):
        task = self.task.with_user(self.housekeeper)
        task.action_room_sale([[self.water.id, 2]], 'a')
        task.action_room_sale([[self.water.id, 2]], 'a')
        self.assertEqual(self._lines().product_uom_qty, 2)
        sale = self.env['hotel.room.sale'].search([('token', '=', 'a')])
        self.assertEqual((sale.state, sale.user_id), ('charged', self.housekeeper))
        task.action_room_sale_undo('a')
        self.assertFalse(self._lines())
        self.assertFalse(sale.exists())

    def test_guest_left_is_kept_for_the_desk(self):
        self.booking._hotel_register_payment(
            self.booking.amount_to_pay, self.env['account.journal'].search(
                [('type', '=', 'cash'), ('company_id', '=', self.booking.company_id.id)], limit=1))
        self.booking.action_check_out()
        checkout = self.env['hotel.housekeeping.task'].search(
            [('room_id', '=', self.room.id), ('task_type', '=', 'checkout')])
        checkout.with_user(self.housekeeper).action_room_sale([[self.water.id, 1]], 'b')
        sale = self.env['hotel.room.sale'].search([('token', '=', 'b')])
        self.assertEqual((sale.state, sale.booking_id), ('missed', self.booking))
        self.assertFalse(self._lines())
        self.assertIn(sale.id, [entry['res_id'] for entry in self.env['hotel.room.sale']._hotel_attention()])

    def test_only_room_items_and_no_access_for_housekeepers(self):
        other = self.env['product.product'].create({'name': 'Test Tour', 'type': 'service'})
        with self.assertRaises(UserError):
            self.task.with_user(self.housekeeper).action_room_sale([[other.id, 1]], 'c')
        for model in ('hotel.room.sale', 'hotel.lost.item', 'hotel.booking'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.housekeeper).search([])

    def test_find_is_matched_with_the_guest_report(self):
        item_id = self.env['hotel.housekeeping.task'].with_user(self.housekeeper).action_found_item(
            {'name': 'Blue sunglasses'}, self.task.id)
        find = self.env['hotel.lost.item'].browse(item_id)
        self.assertEqual((find.booking_id, find.found_by), (self.booking, self.housekeeper))
        report = self.env['hotel.lost.item']._hotel_report_lost(self.booking, 'Sunglasses', 'blue frame')
        self.assertEqual(report, self.env['hotel.lost.item']._hotel_report_lost(self.booking, 'sunglasses'))
        self.assertIn(find, report.suggestion_ids)
        report.with_context(hotel_match_id=find.id).action_hotel_match()
        self.assertEqual((find.state, report.active), ('told', False))
        self.assertIn('blue frame', find.guest_report)

    def test_housekeepers_only_take_the_steps_of_a_request(self):
        request = self.booking._hotel_request_submit(self.env.ref('hotel_base.request_type_towels').id)
        mine = request.with_user(self.housekeeper)
        with self.assertRaises(AccessError):
            mine.write({'price_unit': 100})
        mine.action_accept()
        mine.action_done()
        self.assertEqual((request.state, request.user_id), ('done', self.housekeeper))

    def test_repair_and_request_follow_each_other(self):
        request = self.booking._hotel_request_submit(self.env.ref('hotel_base.request_type_broken').id, note='Tap drips')
        repair = request.maintenance_request_id
        request.action_done()
        self.assertTrue(repair.done)
        request.action_reopen()
        self.assertFalse(repair.done)
        other = self.env['hotel.room'].create({'name': 'MBT2', 'room_type_id': self.room_type.id})
        self.booking.line_ids.room_id = other
        self.assertEqual(request.room_id, self.room, "the repair stays where it is")
        repair.archive = True
        self.assertEqual(request.state, 'cancelled')

    def test_email_of_a_find_without_a_stay(self):
        item = self.env['hotel.lost.item'].create({'name': 'Umbrella'})
        body = self.env.ref('hotel_base.mail_template_hotel_lost_found')._render_field('body_html', item.ids)
        self.assertIn('Umbrella', body[item.id])
