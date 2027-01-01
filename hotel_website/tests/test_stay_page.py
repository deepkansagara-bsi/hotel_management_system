from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestStayPage(HttpCase):
    """What a guest does on the stay page: offers, other dates, checking out."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.tz = 'UTC'
        cls.company.write({'hotel_checkin_time': 14, 'hotel_checkout_time': 12, 'hotel_offer_upgrade_share': 50})
        tax = cls.env['account.tax'].create({'name': 'Room tax 15%', 'amount': 15, 'amount_type': 'percent'})
        Policy = cls.env['hotel.cancel.policy']
        flexible = Policy.create({'name': 'Flexible', 'free_cancel_days': 2, 'penalty_type': 'nights', 'penalty_value': 1})
        strict = Policy.create({'name': 'Strict', 'free_cancel_days': 0, 'penalty_type': 'percent', 'penalty_value': 100})
        cls.rate, cls.saver = cls.env['product.pricelist'].create([
            {'name': 'Stay rate', 'hotel_is_rate_plan': True, 'hotel_cancel_policy_id': flexible.id},
            {'name': 'Stay saver', 'hotel_is_rate_plan': True, 'hotel_cancel_policy_id': strict.id}])
        cls.env['product.product'].search([]).hotel_website_addon = False
        cls.pickup = cls.env['product.product'].create({
            'name': 'Stay pickup', 'type': 'service', 'hotel_product_type': 'service', 'hotel_website_addon': True,
            'hotel_charge_per': 'once', 'list_price': 40, 'taxes_id': tax.ids})
        cls.early, cls.late = cls.env['product.product'].create([
            {'name': name, 'type': 'service', 'hotel_product_type': 'service', 'list_price': 30, 'taxes_id': tax.ids}
            for name in ('Stay early', 'Stay late')])
        cls.company.write({'hotel_early_checkin_product_id': cls.early.id, 'hotel_late_checkout_product_id': cls.late.id})
        cls.env['hotel.room.type'].search([]).active = False
        cls.small, cls.big = cls.env['hotel.room.type'].create([
            {'name': 'Small', 'max_adults': 2, 'room_ids': [Command.create({'name': 'S1'}), Command.create({'name': 'S2'})]},
            {'name': 'Big', 'max_adults': 2, 'room_ids': [Command.create({'name': 'B1'})]}])
        cls.small.product_id.write({'list_price': 100, 'taxes_id': tax.ids})
        cls.big.product_id.write({'list_price': 160, 'taxes_id': tax.ids})
        cls.arrival = fields.Date.today() + timedelta(days=30)
        cls.guest = cls.env['res.partner'].create({'name': 'Mira Costa', 'email': 'mira@example.com', 'hotel_id_number': 'P1'})

    def _booking(self, first=0, nights=3, room='S1', rate=None):
        day = self.arrival + timedelta(days=first)
        booking = self.env['hotel.booking'].create({
            'partner_id': self.guest.id, 'pricelist_id': (rate or self.rate).id, 'line_ids': [Command.create({
                'room_type_id': (self.small if room.startswith('S') else self.big).id, 'adults': 2,
                'room_id': self.env['hotel.room'].search([('name', '=', room), ('room_type_id', 'in', (self.small + self.big).ids)]).id,
                'check_in': fields.Datetime.to_datetime(day) + timedelta(hours=14),
                'check_out': fields.Datetime.to_datetime(day) + timedelta(days=nights, hours=12)})]})
        booking.action_confirm()
        return booking

    def _in_house(self, hours_left=1):
        """A guest who leaves today."""
        booking = self._booking(room='S2')
        booking.line_ids.write({'check_in': fields.Datetime.now() - timedelta(days=2),
                                'check_out': fields.Datetime.now() + timedelta(hours=hours_left)})
        booking.action_check_in()
        return booking

    def _offers(self, booking):
        return {offer['key'].split('-')[0]: offer for offer in booking._website_offers()}

    def test_bill_adds_up_to_what_is_charged(self):
        self.company.tax_calculation_rounding_method = 'round_globally'
        self.small.product_id.list_price = 131.22  # a night is 150.903 with tax: two are 301.81, not 2 x 150.90
        booking = self._in_house()
        bill = booking._website_bill()
        self.assertAlmostEqual(bill['due'], booking._hotel_amount_to_pay())
        self.assertAlmostEqual(sum(row['amount'] for _day, rows in bill['days'] for row in rows), bill['due'])
        self.env['sale.order.line'].create(booking.line_ids._hotel_checkout_vals(fields.Datetime.now()))
        self.assertAlmostEqual(booking._hotel_amount_to_pay(), bill['due'], msg="Nothing is asked twice once the nights are posted")

    def test_no_offers_on_the_organisers_bill(self):
        booking = self._in_house()
        self.assertTrue(booking._website_offers())
        booking.group_id = self.env['hotel.group'].create({
            'name': 'Stay group', 'partner_id': self.env['res.partner'].create({'name': 'Organiser'}).id,
            'arrival': self.arrival, 'departure': self.arrival + timedelta(days=1), 'billing': 'organiser'})
        self.assertFalse(booking._website_offers())

    def test_upgrade_price_and_undo(self):
        booking = self._booking()
        self.assertEqual(booking._hotel_amount_to_pay(), 345)
        offer = self._offers(booking)['upgrade']
        self.assertAlmostEqual(offer['amount'], 3 * 30 * 1.15, msg="Half of the difference of each night, tax included")
        self.assertTrue(booking._website_take_offer(offer['key'], '1.00'), "Not at a price the guest did not see")
        self.assertEqual(booking.line_ids.room_type_id, self.small)
        self.assertFalse(booking._website_take_offer(offer['key'], f"{offer['amount']:.2f}"))
        self.assertEqual((booking.line_ids.room_type_id, booking.line_ids.room_id.name), (self.big, 'B1'))
        self.assertAlmostEqual(booking._hotel_amount_to_pay(), 448.5)
        self.assertEqual(booking.hotel_upsell_amount, 90)
        self.assertFalse(booking._website_undo_offer(offer['key']))
        self.assertEqual((booking.line_ids.room_type_id, booking.line_ids.room_id.name), (self.small, 'S1'))
        self.assertAlmostEqual(booking._hotel_amount_to_pay(), 345)
        self.assertFalse(booking.hotel_upsell_amount)

    def test_no_upgrade_to_a_taken_room(self):
        booking = self._booking()
        offer = self._offers(booking)['upgrade']
        self._booking(room='B1')
        self.assertNotIn('upgrade', self._offers(booking))
        self.assertTrue(booking._website_take_offer(offer['key'], f"{offer['amount']:.2f}"))
        self.assertEqual(booking.line_ids.room_type_id, self.small)

    def test_hours_follow_the_neighbours(self):
        booking = self._booking()
        self.assertEqual(self._offers(booking)['late']['to'], '16:00')
        self._booking(first=3, room='S1')
        self._booking(first=3, room='S2')
        self.assertEqual(self._offers(booking)['late']['to'], '13:00', "The next guest comes at 14:00 and the room is cleaned first")
        self.small.cleaning_buffer_minutes = 120
        self.assertNotIn('late', self._offers(booking))

    def test_early_is_charged_once(self):
        booking = self._booking()
        offer = self._offers(booking)['early']
        self.assertFalse(booking._website_take_offer('early', f"{offer['amount']:.2f}"))
        booking.line_ids.write({'check_in': fields.Datetime.now() - timedelta(hours=1)})
        booking.action_check_in()
        self.assertEqual(len(booking.folio_id.order_line.filtered(lambda line: line.product_id == self.early)), 1)

    def test_dates_keep_the_agreed_price(self):
        booking = self._booking()
        self.small.product_id.list_price = 200
        change = booking._website_change(self.arrival, self.arrival + timedelta(days=4))
        self.assertAlmostEqual(change['difference'], 230, msg="Three nights as agreed, one at today's price")
        self.assertTrue(booking._website_change_dates(change['arrival'], change['departure'], '0.00'))
        self.assertEqual(booking.nights, 3)
        self.assertFalse(booking._website_change_dates(change['arrival'], change['departure'], f"{change['difference']:.2f}"))
        self.assertEqual(booking.nights, 4)
        self.assertAlmostEqual(booking._hotel_amount_to_pay(), 575)

    def test_dates_other_room_and_full(self):
        booking = self._booking()
        self._booking(first=3, room='S1')
        change = booking._website_change(self.arrival, self.arrival + timedelta(days=4))
        self.assertEqual(change['moved'], [('S1', 'S2')])
        self._booking(first=3, room='S2')
        self.assertIn('error', booking._website_change(self.arrival, self.arrival + timedelta(days=4)))
        free = booking._website_free_nights(self.arrival, self.arrival + timedelta(days=6))
        self.assertNotIn(self.arrival + timedelta(days=4), free)
        self.assertIn(self.arrival + timedelta(days=6), free)

    def test_non_refundable_only_gets_longer(self):
        booking = self._booking(rate=self.saver)
        self.assertEqual(booking._website_change_rules()[0], 'longer')
        self.assertIn('error', booking._website_change(self.arrival + timedelta(days=1), self.arrival + timedelta(days=4)))
        self.assertNotIn('error', booking._website_change(self.arrival, self.arrival + timedelta(days=4)))

    def test_company_guests_ask_the_desk(self):
        booking = self._booking()
        booking.bill_to_partner_id = self.env['res.partner'].create({'name': 'Payer', 'is_company': True})
        self.assertFalse(booking._website_change_rules()[0])
        self.assertNotIn('upgrade', self._offers(booking))

    def test_company_room_is_shown_as_paid_by_them(self):
        booking = self._booking()
        booking.bill_to_partner_id = self.env['res.partner'].create({'name': 'Payer', 'is_company': True})
        bill = booking._website_bill()
        self.assertEqual((bill['company'], bill['due']), (bill['total'], 0))

    def test_two_rooms_for_two_nights_are_two_nights(self):
        booking = self._booking(nights=2)
        line = booking.line_ids
        booking.line_ids = [Command.create({'room_type_id': self.big.id, 'adults': 2, 'room_id': self.big.room_ids.id,
                                            'check_in': line.check_in, 'check_out': line.check_out})]
        self.assertEqual(booking._website_open_rows()[0][0], "Small, Big, 2 nights")

    def test_checkout_only_when_paid(self):
        booking = self._in_house()
        now = fields.Datetime.now()
        bill = booking._website_bill(now)
        self.assertGreater(bill['due'], 0)
        self.assertEqual(booking._website_checkout('0.00', now)[0], 'look')
        self.assertEqual(booking._website_checkout(f"{bill['due']:.2f}", now)[0], 'pay')
        self.assertEqual(booking.state, 'checked_in', "Never out with money open")
        self.assertAlmostEqual(booking._hotel_amount_to_pay(), bill['due'], msg="The bill the guest saw is the one posted")
        booking._hotel_register_payment(
            booking.amount_guest_due, self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1))
        self.assertEqual(booking._website_checkout('0.00', now)[0], 'done')
        self.assertEqual((booking.state, booking.line_ids.room_id.housekeeping_state), ('checked_out', 'dirty'))

    def test_checkout_waits_for_what_goes_on_the_room(self):
        booking = self._in_house()
        massage = self.env['product.product'].create(
            {'name': 'Stay massage', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 60})
        spa = self.env['hotel.activity'].create({'name': 'Stay spa', 'kind': 'spa', 'product_id': massage.id})
        self.env['hotel.reservation'].create(
            {'activity_id': spa.id, 'partner_id': self.guest.id, 'start': fields.Datetime.now() - timedelta(hours=1)})
        now = fields.Datetime.now()
        next_step, message = booking._website_checkout(f"{booking._website_bill(now)['due']:.2f}", now)
        self.assertEqual(next_step, 'look')
        self.assertIn('not on your bill yet', message)
        page = self.url_open(f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}').text
        self.assertIn('Not on your bill yet: Stay spa', page)

    def test_checkout_not_before_the_last_day(self):
        booking = self._in_house(hours_left=72)
        self.assertEqual(booking._website_stage(), 'house')
        self.assertEqual(booking._website_checkout('0.00', fields.Datetime.now())[0], 'look')

    def test_page_needs_the_token(self):
        booking, other = self._booking(), self._booking(room='S2')
        url, token = f'/my/bookings/{booking.id}', booking._portal_ensure_token()
        self.assertEqual(self.url_open(url).status_code, 404)
        self.assertEqual(self.url_open(f'{url}?access_token={other._portal_ensure_token()}').status_code, 404)
        page = self.url_open(f'{url}?access_token={token}').text
        self.assertIn('days to go, Mira', page)
        self.company.hotel_wifi_name = 'Secret network'
        self.assertNotIn('Secret network', self.url_open(f'{url}?access_token={token}').text, "Wi-Fi only in house")
        nights = self.make_jsonrpc_request(f'{url}/nights', {'access_token': token, 'month': self.arrival.isoformat()})
        self.assertTrue(all(set(night) == {'date', 'moon', 'waxing', 'moon_name', 'sunrise', 'sunset', 'free'} for night in nights))
