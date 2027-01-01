import re
from urllib.parse import urlencode

from odoo import fields
from odoo.tests import tagged

from . import test_website_booking


@tagged('post_install', '-at_install')
class TestWebsiteRewards(test_website_booking.TestWebsiteBooking):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env['loyalty.program']._hotel_setup_points()
        cls.friend = cls.env['res.partner'].create({'name': 'Noor Ali', 'email': 'noor@example.com'})

    def _voucher(self, amount=100):
        return self.env['loyalty.program']._hotel_voucher(self.env['res.partner'], "Test", amount=amount)

    def _token(self, url):
        return re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text).group(1)

    def _points(self, partner):
        return partner._hotel_points()['points']

    def test_one_field_takes_a_voucher(self):
        card = self._voucher(1000)
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        token = self._token(url)
        page = self.url_open(url, data={'csrf_token': token, 'code': card.code.lower(), 'apply_code': '1', **self.guest}).text
        self.assertIn(card.code, page)
        self.assertIn('taken off when you pay', page)
        response = self.url_open(url, data={'csrf_token': token, 'code': card.code, **self.guest})
        booking = self.env['hotel.booking'].search([], order='id desc', limit=1)
        # It pays everything: confirmed without a payment, the rest stays on the card
        self.assertIn(f'/book/{booking.id}/confirmed', response.url)
        self.assertEqual((booking.state, booking.hotel_rewards_amount, card.points), ('confirmed', 621, 379))
        self.assertEqual(booking.amount_to_pay, 0)

    def test_the_same_voucher_typed_again_moves_to_the_new_hold(self):
        card = self._voucher(100)
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        data = {'csrf_token': self._token(url), 'code': card.code, **self.guest}
        first = self.url_open(url, data=data).url
        second = self.url_open(url, data=data).url
        self.assertIn('/pay', second)
        self.assertNotEqual(first, second)
        holds = self.env['hotel.booking'].search([], order='id desc', limit=2)
        self.assertEqual(holds.mapped('state'), ['draft', 'cancelled'])
        self.assertEqual((holds[0].hotel_rewards_amount, holds[1].hotel_rewards_amount, card.points), (100, 0, 0))

    def test_code_field_says_what_it_does_not_know(self):
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        token = self._token(url)
        before = self.env['hotel.booking'].search_count([])
        page = self.url_open(url, data={'csrf_token': token, 'code': 'GV-NOPE-NOPE', **self.guest}).text
        self.assertIn('recognise this code', page)
        self.assertEqual(self.env['hotel.booking'].search_count([]), before)

    def test_friend_link(self):
        self.url_open(f'/book?{urlencode({**self.stay, "friend": self.friend.hotel_referral_code})}')
        self.assertIn('Invited by Noor', self.url_open(f'/book?{urlencode(self.stay)}').text)
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        token = self._token(url)
        self.url_open(url, data={'csrf_token': token, 'code': self.friend.hotel_referral_code, **self.guest})
        booking = self.env['hotel.booking'].search([], order='id desc', limit=1)
        self.assertEqual(booking.referred_by_id, self.friend)

    def test_points_are_used_by_their_owner_only(self):
        _response, booking = self._book()
        guest = booking.partner_id
        folio = self.env['sale.order'].create({'partner_id': guest.id})
        guest._hotel_give_points(self.company, 2000, "Test", folio)  # worth 100
        pay = f'/book/{booking.id}/pay?access_token={booking.access_token}'
        page = self.url_open(pay).text
        self.assertIn('Use my points', page)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        data = {'csrf_token': token, 'access_token': booking.access_token, 'back': 'pay', 'points': '1'}
        self._leave()
        page = self.url_open(pay).text
        self.assertNotIn('Use my points', page)
        data['csrf_token'] = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        self.assertIn('Log in with your own account', self.url_open(f'/book/{booking.id}/rewards', data=data).text)
        self.assertEqual((self._points(guest), booking.amount_to_pay), (2000, 621))
        self.assertEqual(self.url_open(f'/book/{booking.id}/rewards', data={**data, 'access_token': 'x'}).status_code, 404)
        self._sign_in(self.guest['email'])
        data['csrf_token'] = self._token(pay)
        page = self.url_open(f'/book/{booking.id}/rewards', data=data).text
        self.assertIn('taken off your bill', page)
        self.assertEqual((self._points(guest), booking.amount_to_pay), (0, 521))
        self._pay(booking)
        self.assertEqual((booking.state, booking.amount_paid, booking.amount_to_pay), ('confirmed', 521, 0))
        page = self.url_open(f'/my/bookings/{booking.id}').text
        self.assertIn('Points and vouchers', page)

    def test_voucher_bought_online(self):
        self.assertIn('Log in to buy', self.url_open('/vouchers').text)
        self._sign_in(self.guest['email'])
        token = self._token('/vouchers')
        with self.mock_mail_gateway():
            response = self.url_open('/vouchers', data={
                'csrf_token': token, 'amount': '100', 'to_name': 'Noor', 'email': 'noor@example.com'})
            order = self.env['sale.order'].search([('hotel_voucher_to', '=', 'Noor')])
            self.assertIn(f'/my/orders/{order.id}', response.url)
            self.assertFalse(order.hotel_voucher_id, "No money, no card")
            self.make_jsonrpc_request(f'/my/orders/{order.id}/transaction', {
                'access_token': order._portal_ensure_token(), 'provider_id': self.provider.id, 'token_id': None,
                'flow': 'direct', 'payment_method_id': self.method.id, 'amount': 100, 'tokenization_requested': False,
                'landing_route': '/'})
            tx = order.transaction_ids
            tx._set_done()
            tx._post_process()
            tx._post_process()
        card = order.hotel_voucher_id
        self.assertEqual((card.points, card.hotel_to_email), (100, 'noor@example.com'))
        self.assertEqual((order.state, order.invoice_ids.mapped('payment_state')), ('sale', ['paid']))
        self.assertEqual(len(self.env['loyalty.card'].search([('order_id', '=', order.id)])), 1)
        mail = self._new_mails.filtered(lambda mail: card.code in (mail.body_html or ''))
        self.assertEqual(len(mail), 1)
        self.assertIn('A gift voucher is between', self.url_open(
            '/vouchers', data={'csrf_token': token, 'other': '1', 'to_name': 'Noor'}).text)

    def test_a_voucher_paid_in_part_is_not_sent(self):
        self._sign_in(self.guest['email'])
        self.url_open('/vouchers', data={'csrf_token': self._token('/vouchers'), 'amount': '100', 'to_name': 'Noor'})
        order = self.env['sale.order'].search([('hotel_voucher_to', '=', 'Noor')])

        def pay(amount):
            self.make_jsonrpc_request(f'/my/orders/{order.id}/transaction', {
                'access_token': order._portal_ensure_token(), 'provider_id': self.provider.id, 'token_id': None,
                'flow': 'direct', 'payment_method_id': self.method.id, 'amount': amount, 'tokenization_requested': False,
                'landing_route': '/'})
            tx = order.transaction_ids.filtered(lambda tx: tx.state == 'draft')
            tx._set_done()
            tx._post_process()

        pay(1)
        self.assertFalse(order.hotel_voucher_id, "1 does not buy a voucher of 100")
        waiting = self.env['sale.order']._hotel_attention()
        self.assertIn(order.id, [item['res_id'] for item in waiting])
        pay(99)
        self.assertEqual((order.hotel_voucher_id.points, order.invoice_ids.payment_state), (100, 'paid'))

    def test_codes_by_email_only_for_a_confirmed_address(self):
        card = self._voucher(50)
        card.hotel_to_email = self.guest['email'].lower()
        other = self._voucher(60)
        other.hotel_to_email = 'somebody@example.com'
        user = self._sign_in(self.guest['email'])
        user.hotel_confirmed_email = False
        self.assertNotIn(card.code, self.url_open('/my/points').text)
        user.hotel_confirmed_email = card.hotel_to_email
        page = self.url_open('/my/points').text
        self.assertIn(card.code, page)
        self.assertNotIn(other.code, page)
        user.partner_id.email = '%@example.com'
        user.hotel_confirmed_email = '%@example.com'
        self.assertNotIn(other.code, self.url_open('/my/points').text, "% is a letter of an address, not a wildcard")

    def test_points_rule_in_the_plural(self):
        self.company.hotel_points_per_amount = 10
        self._sign_in(self.guest['email'])
        self.assertRegex(self.url_open('/my/points').text, r'You get\s+10\s+points\s+for every')

    def test_the_voucher_form_is_kept_for_the_sign_in(self):
        self.url_open('/vouchers', data={'csrf_token': self._token('/vouchers'), 'other': '75', 'to_name': 'Noor', 'message': 'Enjoy!'})
        page = self.url_open('/vouchers').text
        self.assertIn('value="Noor"', page)
        self.assertIn('value="75"', page)
        self.assertIn('Enjoy!</textarea>', page)

    def test_my_points_page(self):
        self.assertIn('/web/login', self.url_open('/my/points').url)
        user = self._sign_in(self.guest['email'])
        page = self.url_open('/my/points').text
        self.assertIn(user.partner_id.hotel_referral_code, page)
        self.assertIn('friend=', page)
        self.assertIn('Nothing yet', page)
        self.assertIn('/my/points', self.url_open('/my').text)

    def test_pages_say_how_points_count_only_while_they_run(self):
        self.assertIn('points take', self.url_open('/rooms').text)
        self.assertIn('href="/my/points"', self.url_open('/contact').text)
        self.env['loyalty.program']._hotel_program('points', self.company).active = False
        self.assertNotIn('points take', self.url_open('/rooms').text)
        self.assertNotIn('href="/my/points"', self.url_open('/contact').text)

    def test_offers_yes_and_stop(self):
        guest = self.friend
        url = f'/offers/stop/{guest.id}/{guest._hotel_offers_token()}'
        guest.hotel_wants_offers = True
        self.assertIn('Stop our offers?', self.url_open(url).text)
        self.assertTrue(guest.hotel_wants_offers, "opening the link changes nothing")
        page = self.url_open(url)
        token = page.text.split('name="csrf_token" value="')[1].split('"')[0]
        self.assertIn('We will not send you offers again', self.url_open(url, data={'csrf_token': token}).text)
        self.assertFalse(guest.hotel_wants_offers)
        self.assertEqual(self.url_open(f'/offers/stop/{guest.id}/wrong').status_code, 404)
