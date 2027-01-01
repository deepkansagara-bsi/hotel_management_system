import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import new_test_user, tagged

from odoo.addons.point_of_sale.tests.common import TestPoSCommon
from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon


class HotelPosCommon:

    @classmethod
    def _setup_hotel(cls):
        cls.env.user.group_ids |= cls.env.ref('hotel_base.group_hotel_manager')
        cls.room_pm = cls.env['pos.payment.method'].create({
            'name': 'Charge to Room', 'split_transactions': True, 'hotel_charge_to_room': True})
        cls.guest = cls.env['res.partner'].create({'name': 'Hotel Guest', 'hotel_is_vip': True})
        room_type = cls.env['hotel.room.type'].create({
            'name': 'Deluxe',
            'product_id': cls.env['product.product'].create({'name': 'Deluxe Night', 'type': 'service'}).id,
        })
        cls.room = cls.env['hotel.room'].create({'name': '204', 'room_type_id': room_type.id})
        now = fields.Datetime.now()
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id,
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'room_id': cls.room.id,
                'check_in': now - timedelta(days=1), 'check_out': now + timedelta(days=2),
            })],
        })
        cls.booking.state = 'checked_in'


@tagged('post_install', '-at_install')
class TestHotelPos(TestPoSCommon, HotelPosCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.basic_config
        cls._setup_hotel()
        cls.sandwich = cls.create_product('Club Sandwich', cls.categ_basic, 20.0)

    def _sync_order(self, payments, customer=None, booking=None):
        booking = self.booking if booking is None else booking
        return self._create_orders([{
            'pos_order_lines_ui_args': [(self.sandwich, 2)],
            'payments': payments,
            'customer': self.guest if customer is None else customer,
            'pos_order_ui_args': {'hotel_booking_id': booking.id, 'hotel_room_id': self.room.id},
        }]).popitem()[1]

    def test_charge_to_room_needs_customer_account_method(self):
        with self.assertRaises(ValidationError):
            self.env['pos.payment.method'].create({
                'name': 'Room (bank)', 'hotel_charge_to_room': True, 'split_transactions': True,
                'journal_id': self.company_data['default_journal_bank'].id,
            })
        with self.assertRaises(ValidationError):
            self.env['pos.payment.method'].create({'name': 'Room (anonymous)', 'hotel_charge_to_room': True})

    def test_room_charge_order_sync_and_booking_amounts(self):
        folio = self.env['sale.order'].create({
            'partner_id': self.guest.id,
            'order_line': [Command.create({'product_id': self.sandwich.id, 'price_unit': 100.0, 'tax_ids': False})],
        })
        self.booking.folio_id = folio
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)

        order = self._sync_order([(self.room_pm, 30.0), (self.cash_pm1, 10.0)])
        self.assertEqual(order.state, 'paid')
        self.assertEqual(order.hotel_booking_id, self.booking)
        self.assertEqual(order.hotel_room_id, self.room)
        self.assertEqual(order.hotel_room_charge, 30.0, "Only the room-charge payment counts.")
        self.assertEqual(self.booking.pos_charge_amount, 30.0)
        self.assertEqual(self.booking.amount_total, 130.0)
        self.assertEqual(self.booking.amount_due, 130.0)
        self.assertEqual(folio.amount_total, 100.0, "POS revenue is never added to the folio.")

        # Closing the session books the room charge on the guest's own receivable.
        self.pos_session.post_closing_cash_details(10.0)
        self.pos_session.close_session_from_ui()
        receivable = self.pos_session.move_id.line_ids.filtered(lambda line: line.partner_id == self.guest)
        self.assertEqual(receivable.account_id, self.guest.property_account_receivable_id)
        self.assertEqual(receivable.debit, 30.0)

    def test_sales_details_in_hotel_design(self):
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        self._sync_order([(self.room_pm, 40.0)])
        report, _fmt = self.env['ir.actions.report']._render_qweb_html(
            'point_of_sale.report_saledetails', self.pos_session.ids, data={'session_ids': self.pos_session.ids})
        self.assertIn(b'o_hms_head', report)
        self.assertIn(self.env.company.name, report.decode())
        self.assertNotIn(b'Your logo', report)

    def test_room_charge_blocked(self):
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        with self.assertRaises(ValidationError, msg="Customer must be the booking guest"):
            self._sync_order([(self.room_pm, 40.0)], customer=self.customer)
        self.guest.hotel_is_blacklisted = True
        with self.assertRaises(ValidationError, msg="Blacklisted guest"):
            self._sync_order([(self.room_pm, 40.0)])
        self.guest.hotel_is_blacklisted = False
        self.booking.state = 'checked_out'
        with self.assertRaises(ValidationError, msg="Guest no longer in house"):
            self._sync_order([(self.room_pm, 40.0)])
        with self.assertRaises(ValidationError, msg="Room charge without booking"):
            self._sync_order([(self.room_pm, 40.0)], booking=self.env['hotel.booking'])
        # A room-service order paid in cash may still carry the room.
        order = self._sync_order([(self.cash_pm1, 40.0)])
        self.assertEqual((order.state, order.hotel_room_charge), ('paid', 0.0))
        self.assertFalse(self.booking.pos_charge_amount)

    def test_in_house_rooms_for_pos(self):
        rows = self.env['hotel.booking'].get_pos_in_house_rooms()
        row = next(row for row in rows if row['booking_id'] == self.booking.id)
        self.assertEqual((row['room'], row['guest'], row['vip']), ('204', 'Hotel Guest', True))
        self.booking.state = 'checked_out'
        self.assertNotIn(self.booking.id, [row['booking_id'] for row in self.env['hotel.booking'].get_pos_in_house_rooms()])


@tagged('post_install', '-at_install')
class TestHotelRoomService(TestPoSCommon, HotelPosCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.basic_config
        cls._setup_hotel()
        cls.sandwich = cls.create_product('Club Sandwich', cls.categ_basic, 20.0)
        cls.Order = cls.env['pos.order']

    def _order(self, items=None, **kwargs):
        return self.Order._hotel_room_service_create(self.room, self.config, items or [{'product_id': self.sandwich.id, 'qty': 2}], **kwargs)

    def test_qr_token(self):
        Room = self.env['hotel.room']
        token = self.room._hotel_qr_token()
        self.assertEqual(Room._hotel_from_qr_token(token), self.room)
        self.assertIn(f'/room-service/{token}', self.room.hotel_room_service_url)
        other = Room.create({'name': '205', 'room_type_id': self.room.room_type_id.id})
        for forged in ('', 'nonsense', f'{other.id}-{token.partition("-")[2]}', token[:-1] + ('0' if token[-1] != '0' else '1')):
            self.assertFalse(Room._hotel_from_qr_token(forged), forged)
        html, _fmt = self.env['ir.actions.report']._render_qweb_html('hotel_pos.report_room_qr', self.room.ids)
        self.assertIn(b'data:image/svg+xml;base64,', html, "The printed card carries the QR code.")
        self.room.action_renew_qr()
        self.assertFalse(Room._hotel_from_qr_token(token), "A renewed room refuses its old cards.")
        self.assertEqual(Room._hotel_from_qr_token(self.room._hotel_qr_token()), self.room)

    def test_room_service_order(self):
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        order = self._order(note=' No onions ', order_uuid='9f6c1f8e-7d1a-4c11-9a77-1b2c3d4e5f60')
        self.assertRecordValues(order, [{
            'state': 'draft', 'source': 'mobile', 'session_id': self.pos_session.id, 'partner_id': self.guest.id,
            'hotel_booking_id': self.booking.id, 'hotel_room_id': self.room.id, 'floating_order_name': 'Room 204',
            'general_customer_note': 'No onions', 'amount_total': 40.0,
        }])
        self.assertEqual(order.lines.price_unit, 20.0, "The price comes from the outlet, not from the phone.")
        self.assertEqual(len(order.ticket_code or ''), 5, "The receipt prints a code to ask for an invoice.")
        self.assertEqual(self._order(order_uuid=order.uuid), order, "A repeated send does not order twice.")
        self.assertEqual(order._hotel_room_service_status()[0]['status'], 'received')
        order.last_order_preparation_change = json.dumps({'lines': {'x': {'quantity': 2}}})
        self.assertEqual(order._hotel_room_service_status()[0]['status'], 'preparing')

        # Open orders keep the guest from leaving unpaid.
        with self.assertRaisesRegex(UserError, 'open orders'):
            self.booking.action_check_out()
        order.action_pos_order_cancel()
        self.assertEqual(order._hotel_room_service_status()[0]['status'], 'cancelled')

    def test_menu_total_equals_order_total(self):
        """The cart a guest sees adds up to the order the till computes, to the cent."""
        tax = self.env['account.tax'].create({'name': 'Food 15%', 'amount': 15, 'amount_type': 'percent'})
        burger = self.create_product('Bacon Burger', self.categ_basic, 15.5, tax_ids=tax.ids)
        burger.self_order_available = True
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        menu = self.env['pos.order']._hotel_menu(self.config)
        dish = next(dish for category in menu for dish in category['products'] if dish['id'] == burger.id)
        self.assertEqual(dish['price_label'], '$17.83', "One money format: no space after the symbol")
        order = self._order([{'product_id': burger.id, 'qty': 2}])
        self.assertEqual(dish['totals'][1], order.amount_total)

    def test_menus_for_the_website(self):
        """The restaurant comes before the bar, whatever the tills are called and in whichever order they were made."""
        self.assertFalse(self.env['hotel.frontdesk']._outlet_menus(self.env.company))
        self.sandwich.self_order_available = True
        self.config.name = 'Pool Bar'
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        with patch.object(self.env.registry['pos.order'], '_hotel_room_service_outlets',
                          lambda orders, company: self.config | self.config.copy({'name': 'Barbecue'})):
            menus = self.env['hotel.frontdesk']._outlet_menus(self.env.company)
        self.assertEqual([menu['name'] for menu in menus], ['Barbecue', 'Pool Bar'])
        self.assertIn(self.sandwich.display_name, [dish['name'] for category in menus[0]['categories'] for dish in category['products']])

    def test_room_service_refused(self):
        with self.assertRaisesRegex(UserError, 'does not serve the rooms'):
            self._order()
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        with self.assertRaisesRegex(UserError, 'empty'):
            self.Order._hotel_room_service_create(self.room, self.config, [])
        for qty in (0, -1, 21, 1.5, '2', True):
            with self.assertRaises(UserError, msg=qty):
                self._order([{'product_id': self.sandwich.id, 'qty': qty}])
        not_on_menu = self.create_product('Hidden', self.categ_basic, 5.0)
        not_on_menu.self_order_available = False
        with self.assertRaises(UserError):
            self._order([{'product_id': not_on_menu.id, 'qty': 1}])
        self.guest.hotel_is_blacklisted = True
        with self.assertRaisesRegex(UserError, 'front desk'):
            self._order()
        self.guest.hotel_is_blacklisted = False
        self.booking.state = 'checked_out'
        with self.assertRaisesRegex(UserError, 'opens when a guest checks in'):
            self._order()
        self.booking.state = 'checked_in'
        self.pos_session.state = 'closing_control'
        with self.assertRaisesRegex(UserError, 'closed'):
            self._order()
        self.assertFalse(self.Order.search([('hotel_booking_id', '=', self.booking.id)]))


@tagged('post_install', '-at_install')
class TestHotelPosTour(TestPointOfSaleHttpCommon, HotelPosCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_hotel()
        cls.main_pos_config.payment_method_ids |= cls.room_pm

    def test_charge_to_room_tour(self):
        self.main_pos_config.with_user(self.pos_user).open_ui()
        self.start_pos_tour('hotel_pos_charge_to_room')
        order = self.env['pos.order'].search([('hotel_booking_id', '=', self.booking.id)])
        self.assertEqual(order.hotel_room_id, self.room)
        self.assertEqual(order.partner_id, self.guest)
        self.assertEqual(self.booking.pos_charge_amount, order.amount_total)

    def test_room_service_from_qr_to_bill(self):
        config = self.main_pos_config
        config.with_user(self.pos_user).open_ui()
        config.current_session_id.set_opening_control(0, None)
        token = self.room._hotel_qr_token()

        page = self.url_open(f'/room-service/{token}')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Room 204', page.text)
        self.assertIn('Desk Organizer', page.text)
        self.assertIn('o_hgr_tile', page.text)
        towels = self.env['hotel.request.type'].create({'name': 'POS towels', 'team': 'housekeeping'})
        answer = self.make_jsonrpc_request(f'/room-service/{token}/requests/submit', {'type_id': towels.id})
        self.assertEqual([(each['name'], each['state']) for each in answer['requests']], [('POS towels', 'new')])
        answer = self.make_jsonrpc_request(f'/room-service/{token}/requests/cancel', {'request_id': answer['requests'][0]['id']})
        self.assertEqual(answer['requests'][0]['state'], 'cancelled')
        refused = self.url_open(f'/room-service/{self.room.id}-forged')
        self.assertEqual(refused.status_code, 403)
        self.assertIn('no longer valid', refused.text)

        result = self.make_jsonrpc_request(f'/room-service/{token}/order', {
            'outlet_id': config.id,
            'items': [{'product_id': self.desk_organizer.product_variant_id.id, 'qty': 2}],
        })
        self.assertEqual([order['status'] for order in result['orders']], ['received'])
        order = self.env['pos.order'].search([('hotel_booking_id', '=', self.booking.id)])
        self.assertEqual(order.amount_total, 10.2)

        # The waiter serves it and charges it to the room without picking the room again.
        self.start_pos_tour('hotel_pos_room_service_qr')
        self.assertEqual(order.state, 'paid')
        self.assertEqual(self.booking.pos_charge_amount, 10.2)
        result = self.make_jsonrpc_request(f'/room-service/{token}/orders')
        self.assertEqual(result['orders'][0]['status'], 'served')


@tagged('post_install', '-at_install')
class TestHotelPosPoints(TestPoSCommon, HotelPosCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.basic_config
        cls._setup_hotel()
        cls.sandwich = cls.create_product('Club Sandwich', cls.categ_basic, 20.0)

    def test_a_restaurant_bill_charged_to_the_room_gives_points_once(self):
        """The till gives them; check-out gives none for the same bill."""
        Program = self.env['loyalty.program']
        Program._hotel_setup_points()
        program = Program._hotel_program('points', self.config.company_id)
        self.assertIn(program, self.config._get_program_ids())
        self.assertIn('hotel_kind', program._load_pos_data_fields(self.config), "The till knows which points are the hotel's")
        self.assertNotIn(Program._hotel_program('gift', self.config.company_id), self.config._get_program_ids())
        self.booking.folio_id = self.env['sale.order'].create({
            'partner_id': self.guest.id, 'order_line': [Command.create(
                {'product_id': self.booking.line_ids.room_type_id.product_id.id, 'price_unit': 100.0, 'tax_ids': False})]})
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        order = self._create_orders([{
            'pos_order_lines_ui_args': [(self.sandwich, 2)], 'payments': [(self.room_pm, 40.0)], 'customer': self.guest,
            'pos_order_ui_args': {'hotel_booking_id': self.booking.id, 'hotel_room_id': self.room.id},
        }]).popitem()[1]
        order.confirm_coupon_programs({-1: {'points': 40, 'program_id': program.id, 'partner_id': self.guest.id}})
        self.assertEqual(self.guest._hotel_points()['points'], 40)
        self.booking._hotel_give_stay_points()
        self.assertEqual(self.guest._hotel_points()['points'], 140, "The room only: the restaurant bill counted at the till")


@tagged('post_install', '-at_install')
class TestHotelPosGroup(TestPoSCommon, HotelPosCommon):
    """A group whose organiser pays everything: a till order charged to a room is the organiser's debt, once."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.basic_config
        cls._setup_hotel()
        cls.sandwich = cls.create_product('Club Sandwich', cls.categ_basic, 20.0)
        cls.company.write({'hotel_cancel_policy_id': False, 'hotel_early_checkin_product_id': False,
                           'hotel_late_checkout_product_id': False})
        cls.organiser = cls.env['res.partner'].create({'name': 'Meera Rao', 'hotel_id_number': 'MR-1'})
        cls.guest.hotel_id_number = 'G-1'

    def _group_stay(self, billing):
        room_type = self.room.room_type_id
        room_type.product_id.write({'list_price': 100.0, 'taxes_id': False})
        room = self.env['hotel.room'].create({'name': '205', 'room_type_id': room_type.id})
        today = fields.Date.context_today(self.booking)
        group = self.env['hotel.group'].create({
            'name': 'Rao Wedding', 'partner_id': self.organiser.id, 'arrival': today,
            'departure': today + timedelta(days=1), 'billing': billing,
            'room_plan': [{'type': room_type.id, 'rooms': 1, 'price': 0}]})
        group.action_block()
        group.action_confirm()
        booking = group._active_bookings()
        booking._hotel_name_room('Hotel Guest')
        booking.partner_id.hotel_id_number = 'G-1'
        booking.line_ids.room_id = room
        booking.action_check_in()
        return group, booking

    def _charge(self, booking, **extra):
        return self._create_orders([{
            'pos_order_lines_ui_args': [(self.sandwich, 2)], 'payments': [(self.room_pm, 40.0)],
            'customer': booking.partner_id, 'pos_order_ui_args': {
                'hotel_booking_id': booking.id, 'hotel_room_id': booking.line_ids.room_id.id}, **extra,
        }]).popitem()[1]

    def _owes(self, partner):
        lines = self.env['account.move.line'].search([
            ('partner_id', '=', partner.id), ('parent_state', '=', 'posted'),
            ('account_id.account_type', '=', 'asset_receivable')])
        return sum(lines.mapped('balance'))

    def test_a_till_order_is_the_organisers_debt_once(self):
        group, booking = self._group_stay('organiser')
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        self._charge(booking)
        self.pos_session.action_pos_session_closing_control()
        self.assertEqual(self.pos_session.state, 'closed')
        self.assertEqual((self._owes(booking.partner_id), self._owes(self.organiser)), (0, 40))
        with self.assertRaisesRegex(UserError, "can no longer be changed"):
            group.billing = 'rooms'
        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_out')
        group.action_invoice_organiser()
        self.assertEqual((self._owes(booking.partner_id), self._owes(self.organiser)), (0, 140))
        self.assertEqual(group.amount_due, 140)
        bank = self.company_data['default_journal_bank']
        booking._hotel_register_payment(140, bank, group=group)
        self.assertEqual((group.amount_due, self._owes(self.organiser), self._owes(booking.partner_id)), (0, 0, 0))
        self.assertFalse(self.env['account.move.line'].search([
            ('partner_id', '=', self.organiser.id), ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'), ('reconciled', '=', False)]), "nothing stays open")

    def test_no_till_invoice_for_the_guest_when_the_organiser_pays(self):
        _group, booking = self._group_stay('organiser')
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        with self.assertRaisesRegex(ValidationError, "without an invoice"):
            self._charge(booking, is_invoiced=True)

    def test_a_waiter_may_invoice_a_guest_of_a_group(self):
        _group, booking = self._group_stay('own')
        waiter = new_test_user(self.env, 'group_waiter', groups='point_of_sale.group_pos_user', company_id=self.company.id)
        self._start_pos_session(self.cash_pm1 | self.room_pm, 0)
        order = self._charge(booking)
        order.to_invoice = True
        order.with_user(waiter).action_pos_order_paid()
