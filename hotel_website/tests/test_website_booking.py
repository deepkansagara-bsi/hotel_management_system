import base64
import io
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from lxml import html
from PIL import Image, ImageDraw

from odoo import Command, fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import file_path, mute_logger

from odoo.addons.base.tests.test_ir_cron import CronMixinCase
from odoo.addons.hotel_website.controllers.stay import Selection, Stay
from odoo.addons.mail.tests.common import MailCase


@tagged('post_install', '-at_install')
class TestWebsiteBooking(HttpCase, MailCase, CronMixinCase):
    """The example stay of the design brief: 3 weekday nights, 2 adults."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.env['account.tax'].create({'name': 'Room tax 15%', 'amount': 15, 'amount_type': 'percent'})
        policy = cls.env['hotel.cancel.policy']
        cls.flexible_policy = policy.create(
            {'name': 'Flexible', 'free_cancel_days': 2, 'penalty_type': 'nights', 'penalty_value': 1})
        strict = policy.create(
            {'name': 'Non-refundable', 'free_cancel_days': 0, 'penalty_type': 'percent', 'penalty_value': 100})
        product = cls.env['product.product']
        cls.breakfast, cls.pickup = product.create([
            {'name': 'Test breakfast', 'type': 'service', 'hotel_product_type': 'service', 'hotel_website_addon': True,
             'hotel_charge_per': 'guest_night', 'list_price': 15, 'taxes_id': cls.tax.ids},
            {'name': 'Test pickup', 'type': 'service', 'hotel_product_type': 'service', 'hotel_website_addon': True,
             'hotel_charge_per': 'once', 'list_price': 40, 'taxes_id': cls.tax.ids}])
        cls.env['product.pricelist'].search([]).hotel_website_rate = False
        cls.flexible, cls.saver, cls.promo = cls.env['product.pricelist'].create([
            {'name': 'Rack', 'hotel_is_rate_plan': True, 'hotel_website_rate': True, 'hotel_website_name': 'Flexible',
             'hotel_cancel_policy_id': cls.flexible_policy.id},
            {'name': 'BAR', 'hotel_is_rate_plan': True, 'hotel_website_rate': True, 'hotel_website_name': 'Saver',
             'hotel_cancel_policy_id': strict.id, 'hotel_included_product_ids': cls.breakfast.ids,
             'item_ids': [fields.Command.create({'compute_price': 'percentage', 'percent_price': 10})]},
            {'name': 'Promo', 'hotel_is_rate_plan': True, 'hotel_promo_code': 'SPRING20',
             'hotel_cancel_policy_id': cls.flexible_policy.id,
             'item_ids': [fields.Command.create({'compute_price': 'percentage', 'percent_price': 20})]}])
        cls.room_type = cls.env['hotel.room.type'].create({
            'name': 'Web Deluxe', 'max_adults': 3, 'max_children': 1, 'room_ids': [fields.Command.create({'name': 'W1'})]})
        cls.room_type.product_id.write({'list_price': 180, 'taxes_id': cls.tax.ids})
        cls.arrival = fields.Date.today() + timedelta(days=30)
        cls.stay = {'check_in': cls.arrival.isoformat(), 'check_out': (cls.arrival + timedelta(days=3)).isoformat(),
                    'adults': 2, 'children': 0}
        cls.guest = {'name': 'Emma Wilson', 'email': 'emma.wilson@example.com', 'phone': '+1 555 010 2030',
                     'country_id': str(cls.env.company.country_id.id or cls.env.ref('base.us').id), 'accept_terms': '1'}
        cls.method = cls.env.ref('payment.payment_method_unknown')
        cls.provider = cls.env['payment.provider'].create({
            'name': 'Test provider', 'code': 'none', 'state': 'test', 'is_published': True,
            'payment_method_ids': [fields.Command.set(cls.method.ids)]})
        cls.method.active = True
        journal = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.env.company.id)], limit=1)
        journal.inbound_payment_method_line_ids[:1].payment_provider_id = cls.provider

    def setUp(self):
        super().setUp()
        self._leave()

    def _params(self, rate=None, **extras):
        return {**self.stay, 'room': self.room_type.id, 'rate': (rate or self.flexible).id, **extras}

    def _sign_in(self, email):
        login = email.lower()
        user = self.env['res.users'].search([('login', '=', login)]) or new_test_user(
            self.env, login, 'base.group_portal', name=self.guest['name'], email=email)
        if self.session.uid != user.id:
            self.authenticate(login, login)
        return user

    def _leave(self):
        """The next page is opened by somebody else, not signed in."""
        self.authenticate(None, None)

    def _book(self, rate=None, guest=None, **extras):
        """Submit the details form with an account for the guest's email; returns (response, booking)."""
        self._sign_in((guest or self.guest)['email'])
        url = f'/book/details?{urlencode(self._params(rate, **extras))}'
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text).group(1)
        before = self.env['hotel.booking'].search([]).ids
        response = self.url_open(url, data={'csrf_token': token, **(self.guest if guest is None else guest)})
        return response, self.env['hotel.booking'].search([('id', 'not in', before)])

    def _pay(self, booking, option='full', state='done', process=True, **kwargs):
        """Pay online. ``process=False`` leaves the last step to the confirmation page, as when a guest comes back from paying."""
        self.make_jsonrpc_request(f'/book/{booking.id}/transaction/{option}', {
            'access_token': booking.access_token, 'provider_id': self.provider.id, 'token_id': None, 'flow': 'direct',
            'payment_method_id': self.method.id, 'tokenization_requested': False,
            'landing_route': '/', **kwargs})
        tx = booking.payment_transaction_ids.sorted('id')[-1:]
        {'done': tx._set_done, 'pending': tx._set_pending, 'error': lambda: tx._set_error("Refused")}[state]()
        if process:
            tx._post_process()
        return tx

    def test_results(self):
        page = self.url_open(f'/book?{urlencode(self.stay)}').text
        self.assertIn('Web Deluxe', page)
        self.assertIn('$540', page)
        self.assertIn('$486', page)
        self.assertNotIn('Web Deluxe', self.url_open(f"/book?{urlencode({**self.stay, 'adults': 4})}").text)
        past = {**self.stay, 'check_in': '2020-01-01', 'check_out': '2020-01-02'}
        self.assertIn('already passed', self.url_open(f'/book?{urlencode(past)}').text)
        self.assertEqual(self.url_open('/book?check_in=x&check_out=%27&adults=-3&room=abc').status_code, 200)

    def test_quote(self):
        quote = self.make_jsonrpc_request('/book/quote', {
            'params': self._params(**{f'extra_{self.breakfast.id}': 1, f'extra_{self.pickup.id}': 1})})
        self.assertEqual(quote['total'], '$770.50')
        for text in ('$540.00', '$90.00', '$40.00', '$670.00', '$100.50'):
            self.assertIn(text, quote['html'])
        saver = self.make_jsonrpc_request('/book/quote', {
            'params': self._params(self.saver, **{f'extra_{self.breakfast.id}': 1})})
        self.assertEqual(saver['total'], '$558.90', "Included breakfast is not sold again")

    def test_the_price_shown_is_the_price_booked(self):
        """Whatever country the guest lives in; a fiscal position set on the contact counts from the first page on."""
        position = self.env['account.fiscal.position'].create({'name': 'Abroad', 'auto_apply': True, 'sequence': -1})
        self.env['account.tax'].create({
            'name': 'Abroad 0%', 'amount': 0, 'fiscal_position_ids': position.ids, 'original_tax_ids': self.tax.ids})
        partner = self._sign_in(self.guest['email']).partner_id
        partner.country_id = self.env.ref('base.in')
        for exempt, total in ((False, 621), (position, 540)):
            partner.property_account_position_id = exempt
            self.assertEqual(self.make_jsonrpc_request('/book/quote', {'params': self._params()})['total'], f'${total}.00')
            _response, booking = self._book()
            self.assertEqual((booking.amount_to_pay, booking.folio_id.amount_total or booking._hotel_unposted_total()), (total, total))
            booking.action_confirm()
            self.assertEqual((booking.folio_id.fiscal_position_id, booking.amount_to_pay), (position if exempt else position.browse(), total))
            booking.action_cancel()

    def test_form_errors_keep_details(self):
        response, booking = self._book(guest={**self.guest, 'phone': '12', 'requests': 'A quiet room'})
        self.assertFalse(booking)
        self.assertIn('Enter a phone number', response.text)
        self.assertIn('A quiet room', response.text)

    def test_booking_needs_an_account(self):
        url = f'/book/details?{urlencode(self._params())}'
        extras = self.url_open(f'/book/extras?{urlencode(self._params())}')
        self.assertIn('/book/extras', extras.url, "Looking and choosing stay open to everybody")
        self.assertIn('Next you log in', extras.text)
        page = self.url_open(url)
        self.assertIn('/web/login', page.url)
        self.assertIn('Log in to book', page.text)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.assertIn('/web/login', self.url_open(url, data={'csrf_token': token, **self.guest}).url)
        self.assertFalse(self.env['hotel.booking'].search([('source', '=', 'website'), ('line_ids.room_type_id', '=', self.room_type.id)]))
        # a new account leads straight on to the room that was chosen
        way = html.fromstring(page.text).xpath("//a[starts-with(@href, '/web/signup')]/@href")[0]
        form = html.fromstring(self.url_open(way).text).xpath("//form[hasclass('oe_signup_form')]")[0]
        page = self.url_open('/web/signup', data={
            **dict(form.form_values()), 'name': 'Nina New', 'login': 'nina@example.com', 'password': 'a-Long-1-word', 'confirm_password': 'a-Long-1-word'})
        self.assertIn(url, page.url)
        self.assertIn('Web Deluxe', page.text)
        self.assertRegex(page.text, r'<input[^>]*readonly[^>]*value="nina@example.com"')

    def _confirm_page(self, **data):
        """What the page that asks for the code from the email answers, after sending it ``data``."""
        page = self.url_open(f"/my/confirm-email?{urlencode({'redirect': self.details_url})}")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.url_open('/my/confirm-email', data={'csrf_token': token, 'redirect': self.details_url, **data}) if data else page

    def test_new_guest_confirms_the_email_once(self):
        self.details_url = f'/book/details?{urlencode(self._params())}'
        user = self._sign_in(self.guest['email'])
        self.assertIn('/book/details', self.url_open(self.details_url).url, "No mail server yet: no code could arrive")
        self.env['ir.mail_server'].create({'name': 'Hotel mail', 'smtp_host': 'smtp.example.com'})
        with self.mock_mail_gateway():
            page = self.url_open(self.details_url)
            self.url_open(self.details_url)
        self.assertIn('/my/confirm-email', page.url)
        self.assertIn('Your room and dates are kept', page.text)
        self.assertEqual(len(self._mails), 1, "Opening the page again sends nothing")
        self.assertEqual(self._mails[0]['email_to'], [self.guest['email']])
        code = re.match(r'\d{6}', self._mails[0]['subject']).group()
        self.assertIn(code, self._mails[0]['body'])
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.assertIn('/my/confirm-email', self.url_open(self.details_url, data={'csrf_token': token, **self.guest}).url)
        self.assertFalse(self.env['hotel.booking'].search([('partner_id', '=', user.partner_id.id)]))
        self.assertIn('That is not the code', self._confirm_page(code='12345').text)
        self.assertIn('/book/details', self._confirm_page(code=f'{code[:3]} {code[3:]}').url)
        self.assertIn('/book/details', self.url_open(self.details_url).url, "Asked only once")
        user.partner_id.email = 'emma.new@example.com'
        self.assertTrue(user._hotel_must_confirm_email(), "A new address is confirmed again")

    def test_email_code_limits_and_failures(self):
        self.details_url = f'/book/details?{urlencode(self._params())}'
        user = self._sign_in(self.guest['email'])
        self.env['ir.mail_server'].create({'name': 'Hotel mail', 'smtp_host': 'smtp.example.com'})
        with patch.object(self.env.registry['ir.mail_server'], '_connect__', side_effect=ConnectionRefusedError), \
                mute_logger('odoo.addons.mail.models.mail_mail'):
            self.assertIn('could not send the email', self._confirm_page().text)
        with self.mock_mail_gateway():
            self.assertIn('A new email is on its way', self._confirm_page(again=1).text)
            for _time in range(5):
                self._confirm_page(code='000000')
            self.assertIn('reached the limit', self._confirm_page(code='000000').text)
        self.assertTrue(user._hotel_must_confirm_email())

    def test_invitation_link_confirms_the_email(self):
        self.env['ir.mail_server'].create({'name': 'Hotel mail', 'smtp_host': 'smtp.example.com'})
        partner = self.env['res.partner'].create({'name': 'Ivy Invited', 'email': 'Ivy@example.com'})
        partner.signup_prepare()
        self.env['res.users'].signup({'login': 'ivy@example.com', 'password': 'a-Long-1-word'}, partner._generate_signup_token())
        self.assertEqual(partner.user_ids.hotel_confirmed_email, 'ivy@example.com')
        self.assertFalse(partner.user_ids._hotel_must_confirm_email())

    def test_booking_is_made_in_the_name_of_the_account(self):
        user = self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        data = {**self.guest, 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text).group(1),
                'name': 'Somebody Else', 'email': 'else@example.com'}
        user.partner_id.write({'hotel_is_blacklisted': True})
        self.assertIn('take this booking online', self.url_open(url, data=data).text.replace('&#39;', "'"))
        user.partner_id.write({'hotel_is_blacklisted': False})
        self.url_open(url, data=data)
        booking = self.env['hotel.booking'].search([('partner_id', '=', user.partner_id.id)])
        self.assertEqual((len(booking), user.partner_id.name, user.partner_id.email), (1, 'Emma Wilson', self.guest['email']))
        self.assertEqual(user.partner_id.phone, self.guest['phone'], "What the account did not know yet is kept")
        self.assertIn(booking, self.env['hotel.booking'].with_user(user).search([]))

    def test_book_and_pay_in_full(self):
        _response, booking = self._book(**{f'extra_{self.breakfast.id}': 1, f'extra_{self.pickup.id}': 1})
        self.assertEqual((booking.state, booking.source), ('draft', 'website'))
        self.assertTrue(booking.hold_expiry)
        self.assertEqual(booking._hotel_amount_to_pay(), 770.5)
        page = self.url_open(f'/book?{urlencode(self.stay)}').text
        self.assertNotIn(f'id="room-{self.room_type.id}"', page, "The last room is held")
        self.assertIn('Tell me when a room is free', page)
        tx = self._pay(booking, amount=1.0)
        self.assertEqual(tx.amount, 770.5, "The server decides the amount")
        self.assertEqual(booking.state, 'confirmed')
        self.assertEqual((booking.amount_paid, booking._hotel_amount_to_pay()), (770.5, 0))
        self.assertIn(booking.name, self.url_open(f'/book/{booking.id}/confirmed?access_token={booking.access_token}').text)
        booking.line_ids.write({'check_in': fields.Datetime.now() - timedelta(hours=1), 'room_id': self.room_type.room_ids.id})
        booking.partner_id.hotel_id_number = 'P1234567'
        booking.action_check_in()
        self.assertFalse(booking.website_addons)
        self.assertIn(self.breakfast, booking.folio_id.order_line.product_id)

    def test_deposit(self):
        _response, booking = self._book()
        self.assertEqual(self._pay(booking, 'deposit').amount, 207, "The first night, tax included like the total")
        self.assertEqual(booking.state, 'confirmed')
        self.assertEqual(booking._hotel_amount_to_pay(), 414)

    def test_no_deposit_on_saver(self):
        _response, booking = self._book(self.saver)
        with self.assertRaises(Exception), mute_logger('odoo.http'):
            self._pay(booking, 'deposit')
        self.assertFalse(booking.payment_transaction_ids)

    def test_payment_failed(self):
        _response, booking = self._book()
        self._pay(booking, 'deposit', state='error')
        self.assertEqual(booking.state, 'draft')
        page = self.url_open(f'/book/{booking.id}/confirmed?option=deposit&access_token={booking.access_token}')
        self.assertIn('/pay', page.url)
        self.assertIn('/transaction/deposit', page.text, "Trying again keeps the guest's choice")
        self.assertIn('did not go through', page.text)

    def test_signed_in_guest_gets_the_confirmation(self):
        _response, booking = self._book()
        user = self._sign_in(self.guest['email'])
        booking.with_user(user).sudo()._hotel_send_guest_message('confirmation')
        self.assertIn(user.partner_id, booking.message_ids.notification_ids.res_partner_id)

    def test_unpaid_hold_has_no_confirmation(self):
        _response, booking = self._book()
        page = self.url_open(f'/book/{booking.id}/confirmed?access_token={booking.access_token}')
        self.assertIn('/pay', page.url)

    def test_paid_after_the_hold_ran_out(self):
        _response, booking = self._book()
        booking.action_cancel()
        self._pay_late(booking)
        self.assertEqual(booking.state, 'confirmed')

    def test_paid_after_the_room_was_sold(self):
        _response, booking = self._book()
        booking.action_cancel()
        _response, other = self._book()
        self._pay(other)
        self._pay_late(booking)
        self.assertEqual(other.state, 'confirmed')
        self.assertNotEqual(booking.state, 'confirmed')
        self.assertTrue(booking.activity_ids, "The front desk is told")

    def _pay_late(self, booking):
        tx = self.env['payment.transaction'].create({
            'provider_id': self.provider.id, 'payment_method_id': self.method.id, 'amount': 621,
            'currency_id': booking.currency_id.id, 'partner_id': booking.partner_id.id, 'reference': f'late-{booking.id}',
            'operation': 'online_direct', 'hotel_booking_id': booking.id})
        tx._set_done()
        tx._post_process()

    def test_pay_twice(self):
        _response, booking = self._book()
        self._pay(booking)
        with self.assertRaises(Exception), mute_logger('odoo.http'):
            self._pay(booking)
        self.assertEqual(len(booking.payment_transaction_ids), 1)

    def test_promo_code(self):
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params())}'
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text).group(1)
        page = self.url_open(url, data={'csrf_token': token, 'code': 'spring20', 'apply_code': '1', **self.guest}).text
        self.assertIn('$432.00', page)
        self.assertIn('value="Emma Wilson"', page)
        page = self.url_open(url, data={'csrf_token': token, 'code': '%', 'apply_code': '1'}).text
        self.assertIn('recognise this code', page)

    def test_access_and_cancel(self):
        _response, booking = self._book()
        self._pay(booking)
        self.assertEqual(self.url_open(f'/my/bookings/{booking.id}').status_code, 200, "Their own, without the link")
        self._leave()
        self.assertEqual(self.url_open(f'/my/bookings/{booking.id}').status_code, 404)
        self.assertEqual(self.url_open(f'/my/bookings/{booking.id}?access_token=wrong').status_code, 404)
        page = self.url_open(f'/my/bookings/{booking.id}?access_token={booking.access_token}').text
        pdf = self.url_open(f'/my/bookings/{booking.id}/confirmation.pdf?access_token={booking.access_token}')
        self.assertEqual(pdf.status_code, 200)
        data = {'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page).group(1),
                'access_token': booking.access_token}
        self.url_open(f'/my/bookings/{booking.id}/cancel', data={**data, 'charge': '999.00'})
        self.assertEqual(booking.state, 'confirmed', "Not cancelled at a charge the guest did not see")
        self.url_open(f'/my/bookings/{booking.id}/cancel', data={**data, 'charge': '0.00'})
        self.assertEqual(booking.state, 'cancelled')
        self.assertEqual(booking.amount_guest_due, -621)

    def test_saver_cancel_shows_the_charge_posted(self):
        _response, booking = self._book(self.saver)
        self._pay(booking)
        preview = booking._website_cancel_preview()
        booking.action_cancel()
        self.assertAlmostEqual(booking.amount_total, preview['charge'])
        self.assertAlmostEqual(max(-booking.amount_guest_due, 0), preview['refund'])

    def test_cancellation_charge_keeps_the_stay_tax(self):
        """A non-refundable booking is charged the full stay with its tax: no tax is given back."""
        _response, booking = self._book(self.saver)
        self._pay(booking)
        paid = booking.amount_paid
        preview = booking._website_cancel_preview()
        self.assertAlmostEqual(preview['charge'], paid)
        self.assertEqual(preview['refund'], 0)
        booking.action_cancel()
        invoice = booking.folio_id.invoice_ids
        self.assertGreater(invoice.amount_tax, 0)
        self.assertAlmostEqual(invoice.amount_total, preview['charge'])
        self.assertEqual(booking.amount_guest_due, 0)

    def test_flexible_penalty_text_matches_posting(self):
        _response, booking = self._book()
        self._pay(booking)
        booking.line_ids.check_in = fields.Datetime.now() + timedelta(days=1)  # inside the free-cancel window
        penalty = booking._hotel_penalty()
        self.assertEqual(booking._website_cancel_preview()['charge'], booking.currency_id.round(penalty * 1.15))
        booking.action_cancel()
        self.assertAlmostEqual(booking.folio_id.amount_total, penalty * 1.15)

    def test_confirmed_booking_keeps_its_tax(self):
        """Editing the guest's country after payment (online check-in) does not change what the booking costs."""
        _response, booking = self._book()
        self._pay(booking)
        stay_total = booking.amount_stay
        position = self.env['account.fiscal.position'].create({'name': 'Export'})
        self.env['account.tax'].create({
            'name': 'Export 0%', 'amount': 0, 'fiscal_position_ids': position.ids, 'original_tax_ids': self.tax.ids})
        booking.partner_id.property_account_position_id = position
        self.assertTrue(booking._website_has_tax())
        self.assertAlmostEqual(booking._hotel_unposted_total() + booking.folio_id.amount_total, stay_total)
        self.assertAlmostEqual(booking.amount_stay, stay_total)

    def test_find_booking(self):
        _response, booking = self._book()
        self._leave()
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open('/my-booking').text).group(1)
        page = self.url_open('/my-booking', data={'csrf_token': token, 'reference': booking.name, 'email': 'other@example.com'})
        self.assertIn("can't find", page.text.replace('&#39;', "'"))
        page = self.url_open('/my-booking', data={'csrf_token': token, 'reference': booking.name, 'email': self.guest['email'].upper()})
        self.assertIn(f'/my/bookings/{booking.id}', page.url)

    def test_day_use(self):
        self.room_type.action_setup_dayuse()
        stay = {'kind': 'day_use', 'date': self.arrival.isoformat(), 'start': 10, 'hours': 6, 'adults': 2}
        self.assertIn('$108', self.url_open(f'/book?{urlencode(stay)}').text)
        self.stay = stay
        _response, booking = self._book()
        self.assertEqual(booking.line_ids.stay_type, 'day_use')
        self.assertEqual(booking.line_ids.duration_hours, 6)
        self._pay(booking, process=False)
        page = self.url_open(f'/book/{booking.id}/confirmed?access_token={booking.access_token}').text
        self.assertIn('ready from <span>10:00', page)

    def test_pages(self):
        for url in ('/', '/rooms', '/day-use', '/restaurant-bar', '/contact', '/my-booking', '/your-stay',
                    f"/rooms/{self.env['ir.http']._slug(self.room_type)}"):
            self.assertEqual(self.url_open(url).status_code, 200, url)

    def test_tour_is_a_choice(self):
        tour = html.fromstring(self.url_open('/').text).xpath("//section[hasclass('hw-tour')]")[0]
        enter = tour.xpath(".//button[hasclass('hw-tour__enter')]")[0]
        self.assertEqual(enter.text_content().strip(), 'Take the 3D tour')
        self.assertEqual(enter.get('aria-expanded'), 'false')
        self.assertTrue(tour.xpath(f".//*[@id='{enter.get('aria-controls')}']//article"))
        self.assertTrue(tour.xpath(".//button[hasclass('hw-tour__leave')]"))
        self.assertTrue(tour.xpath(".//*[@role='status']"))
        # what concierge.js reads from the page, and the answers /hotel/ask reads from the other
        self.assertEqual(len(tour.xpath(".//div[hasclass('hw-tour__dock')]//div/button")), len(tour.xpath(".//article[hasclass('hw-stop')]")) + 1)
        self.assertTrue(tour.xpath(".//section[hasclass('hw-ask')]//input[@aria-label]"))
        self.assertTrue(html.fromstring(self.url_open('/your-stay').text).xpath("//section[hasclass('hw-answers')]//details[summary]//p"))

    def test_menus_of_the_outlets(self):
        menus = [{'name': name, 'categories': [{'name': 'All', 'products': [{'name': dish, 'price_label': '$9.00'}]}]}
                 for name, dish in (('Grill', 'Prawn Curry'), ('Bar', 'Negroni'))]
        with patch.object(self.env.registry['hotel.frontdesk'], '_outlet_menus', return_value=[]):
            self.assertNotIn('data-dish', self.url_open('/').text + self.url_open('/restaurant-bar').text)
        with patch.object(self.env.registry['hotel.frontdesk'], '_outlet_menus', return_value=menus):
            tour, card = (html.fromstring(self.url_open(url).text) for url in ('/', '/restaurant-bar'))
        self.assertEqual(tour.xpath("//section[hasclass('hw-menu')]/@data-stop"), ['3', '4'])
        self.assertEqual(tour.xpath("//section[hasclass('hw-menu')]//button/@data-dish"), ['Prawn Curry', 'Negroni'])
        self.assertEqual(len(card.xpath("//section[hasclass('hw-card')]//li")), 2)

    def test_hotel_that_is_not_set_up_yet(self):
        url = '/book?' + urlencode(self.stay)
        self.assertNotIn('not open yet', self.url_open(url).text)
        (self.flexible | self.saver).hotel_website_rate = False
        self.assertIn('not open yet', self.url_open(url).text)
        self.env['hotel.room.type'].search([]).active = False
        for path in ('/hotel', '/rooms', '/day-use', '/book', '/your-stay'):
            page = self.url_open(path)
            self.assertEqual(page.status_code, 200)
            self.assertNotRegex(page.text, r'>\s*0 rooms|Side by side|>Prices<')

    def test_guest_journey_bill_adds_up(self):
        (self.env['hotel.room.type'].search([]) - self.room_type).active = False
        page = html.fromstring(self.url_open('/hotel').text)
        bill = page.xpath("//li[hasclass('hw-step')][10]//dl")[0]
        amounts = [float(re.sub(r'[^\d.]', '', text)) for text in bill.xpath('dd/text()') if re.search(r'\d\.\d\d\D*$', text)]
        self.assertEqual(amounts[:3], [360, 27, 14])  # two nights, dinner, breakfast
        self.assertAlmostEqual(sum(amounts[:-1]), amounts[-1])
        self.assertEqual(page.xpath("//section[hasclass('hw-journey')]/@data-room"), ['W1'])
        # the story opens on request and follows the scroll: one button, a name per scene, no film controls
        section = page.xpath("//section[hasclass('hw-journey')]")[0]
        self.assertEqual(section.xpath(".//button[hasclass('hw-journey__open')]/@aria-expanded"), ['false'])
        self.assertEqual(len(section.xpath(".//div[hasclass('hw-journey__rail')]/button")), len(section.xpath(".//li[hasclass('hw-step')]")))
        self.assertFalse(section.xpath(".//input | .//button[hasclass('hw-journey__play')]"))

    def test_sky_of_the_dates(self):
        """The ribbon and the words follow the search bar; the sun is the one over the hotel, not over the visitor."""
        self.env.company.partner_id.write({'tz': 'Asia/Kolkata', 'partner_latitude': 15.01, 'partner_longitude': 74.023})
        sky = self.make_jsonrpc_request('/hotel/sky', {'params': self.stay})
        story = sky['story']
        self.assertEqual((story['start'][:10], story['end'][:10]), (self.stay['check_in'], self.stay['check_out']))
        self.assertEqual([moment['key'] for moment in story['moments']], ['arrival', 'departure'])
        self.assertIn(story['days'][0]['sunset'], sky['words'])
        self.assertEqual(self.make_jsonrpc_request('/hotel/sky', {'params': {'check_in': '2020-01-01'}}), {})
        self.env.company.partner_id.write({'partner_latitude': 0, 'partner_longitude': 0})
        self.assertIn('The moon over', self.make_jsonrpc_request('/hotel/sky', {'params': self.stay})['words'])

    def test_your_stay(self):
        company = self.env.company
        company.write({'hotel_dining_hours': 'Dinner from 19:00', 'hotel_wifi_password': 'SECRETWIFI', 'hotel_directions': False})
        page = html.fromstring(self.url_open('/your-stay').text)
        questions = page.xpath("//details/summary/text()")
        self.assertIn('When are the restaurant and the bar open?', questions)
        self.assertNotIn('How do I get to the hotel?', questions, "An empty setting has no question")
        self.assertNotIn('SECRETWIFI', page.text_content())
        chapters = page.xpath("//*[hasclass('hw-ys__chapter')]/@id")
        self.assertEqual([link.lstrip('#') for link in page.xpath("//nav[hasclass('hw-ys__dock')]//a/@href")], chapters)
        self.env['hotel.request.type'].search([]).active = False
        page = html.fromstring(self.url_open('/your-stay').text)
        self.assertFalse(page.xpath("//*[@id='requests'] | //a[@href='#requests']"))

    def test_your_stay_one_bill(self):
        page = html.fromstring(self.url_open('/your-stay').text)
        self.assertTrue(page.xpath("//*[@id='one-bill']//*[@id='check-out']"), "old links to the check-out still land")
        self.assertEqual(len(page.xpath("//*[@id='one-bill']//*[hasclass('hw-scene--leave')]//button")), 2)
        self.env.company.hotel_online_checkout = False
        page = html.fromstring(self.url_open('/your-stay').text)
        self.assertFalse(page.xpath("//*[@id='check-out'] | //*[@id='one-bill']//button"))

    def test_your_stay_new_scenes(self):
        self.env['loyalty.program']._hotel_setup_points()
        self.env['hotel.activity'].search([]).active = False
        activity = self.env['hotel.activity'].create({
            'name': 'Test reef walk', 'places': 4, 'max_people': 4,
            **{f'hours_{day}': '09:00-18:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}})
        keys = ['group', 'app', 'experiences', 'points', 'voucher']

        def shown():
            page = html.fromstring(self.url_open('/your-stay').text)
            return page, [key for key in page.xpath("//*[hasclass('hw-ys__chapter')]/@id") if key in keys]
        page, found = shown()
        self.assertEqual(found, keys)
        self.assertIn('Test reef walk', page.xpath("string(//*[hasclass('hw-scene--book')]//button/@data-pick)"))
        activity.active = False
        for kind in ('points', 'gift'):
            self.env['loyalty.program']._hotel_program(kind, self.env.company).active = False
        self.assertEqual(shown()[1], ['group', 'app'])

    def test_lantern_name(self):
        name = self.make_jsonrpc_request('/your-stay/lantern', {'key': '0123456789abcdef'})
        self.assertTrue(name)
        self.assertEqual(name, self.make_jsonrpc_request('/your-stay/lantern', {'key': '0123456789abcdef'}))
        for key in ('Priya', '0123456789ABCDEF', '', None, {'a': 1}):
            self.assertEqual(self.make_jsonrpc_request('/your-stay/lantern', {'key': key}), '')

    def test_scene_files_have_an_address_per_version(self):
        scenes = html.fromstring(self.url_open('/hotel').text).xpath("//section[hasclass('hw-journey')]/@data-scenes")[0]
        self.assertRegex(scenes, r'^/hotel_website/3d/\d+/hotel3d/$')
        self.assertIn('immutable', self.url_open(f'{scenes}journey.js').headers['Cache-Control'])
        for name in ('nothing.js', '%2e%2e/%2e%2e/%2e%2e/models/website.py'):
            self.assertEqual(self.url_open(scenes + name).status_code, 404)

    def test_day_and_night(self):
        """The switch in the header keeps the sky in a cookie; the page is drawn for it, and every picture has a day twin."""
        for cookie, sky, folder in (('', 'night', 'img/hotel-door'), ('day', 'day', 'img/day/hotel-door'), ('dusk', 'night', 'img/hotel-door')):
            self.opener.cookies.set('hotel_sky', cookie)
            for url in ('/hotel', '/contactus'):  # /contactus comes from the page cache
                page = html.fromstring(self.url_open(url).text)
                self.assertEqual(page.xpath('//html/@data-sky'), [sky], url)
                self.assertEqual(set(page.xpath("//li[hasclass('hw-sky')]/button/@aria-checked")), {'true' if sky == 'day' else 'false'})
            self.assertIn(folder, self.url_open('/hotel').text)
        pictures = Path(file_path('hotel_website/static/src/img'))
        for picture in [*pictures.glob('*.webp'), *pictures.glob('tour/*.webp')]:
            self.assertTrue((pictures / 'day' / picture.relative_to(pictures)).is_file(), picture.name)

    # -- choosing a room on the floor plan -------------------------------------------------
    def _rooms(self, **extras):
        return self.make_jsonrpc_request('/book/rooms', {'params': {**self.stay, **extras}})

    def _floors(self):
        """Ground floor without rooms, floor 1 with W1-W3 and a suite W4, and a room without a floor."""
        self.env['hotel.room.type'].search([('id', '!=', self.room_type.id)]).active = False
        self.env['hotel.floor'].search([]).unlink()
        suite = self.env['hotel.room.type'].create({'name': 'Web Suite', 'max_adults': 3, 'max_children': 1})
        ground, first = self.env['hotel.floor'].create([{'name': 'Ground floor', 'sequence': 0}, {'name': 'First floor', 'sequence': 1}])
        self.rooms = self.room_type.room_ids
        self.rooms.floor_id = first
        self.rooms |= self.env['hotel.room'].create([
            {'name': 'W2', 'room_type_id': self.room_type.id, 'floor_id': first.id},
            {'name': 'W3', 'room_type_id': self.room_type.id, 'floor_id': first.id},
            {'name': 'W4', 'room_type_id': suite.id, 'floor_id': first.id},
            {'name': 'W5', 'room_type_id': suite.id}])
        return ground, first

    def test_room_picker_data(self):
        ground, first = self._floors()
        data = self._rooms()
        self.assertEqual([floor['name'] for floor in data['floors']], ['Ground floor', 'First floor', 'All rooms'])
        self.assertEqual(data['floors'][0]['rooms'], [], "A floor without rooms is still part of the building")
        numbers = {room['number']: room for floor in data['floors'] for room in floor['rooms']}
        self.assertEqual(sorted(numbers), ['W1', 'W2', 'W3', 'W4', 'W5'])
        self.assertTrue(all(room['free'] for room in numbers.values()))
        deluxe = next(room_type for room_type in data['types'] if room_type['id'] == self.room_type.id)
        self.assertEqual((deluxe['left'], deluxe['price_label'], deluxe['rooms'], deluxe['bookable']), (3, '$486', 3, True))
        self.assertEqual({rate['name'] for rate in deluxe['rates']}, {'Flexible', 'Saver'})
        self.assertEqual(self._rooms(adults=4)['floors'][1]['rooms'][0]['free'], False, "Too many guests for the room")

    def test_room_picker_hides_guests_and_reasons(self):
        self._floors()
        _response, booking = self._book(unit=self.rooms[1].id)
        self.env['hotel.room.block'].create({
            'room_id': self.rooms[2].id, 'date_from': self.arrival, 'date_to': self.arrival + timedelta(days=5), 'reason': 'maintenance', 'note': 'Leaking SECRETPIPE'})
        data = self._rooms()
        numbers = {room['number']: room for floor in data['floors'] for room in floor['rooms']}
        self.assertEqual([number for number, room in numbers.items() if not room['free']], ['W2', 'W3'])
        self.assertEqual(set(next(iter(numbers.values()))), {'id', 'number', 'type', 'free'})
        text = str(data)
        for secret in ('Emma', 'Wilson', 'example.com', booking.name, 'SECRETPIPE', 'draft', 'maintenance'):
            self.assertNotIn(secret, text)

    def test_room_picker_hotel_without_rooms(self):
        self.env['hotel.floor'].search([]).unlink()
        self.env['hotel.room.type'].search([('id', '!=', self.room_type.id)]).active = False
        self.assertEqual(self._rooms()['floors'], [{'id': 0, 'name': 'All rooms', 'block': '', 'rooms': [
            {'id': self.room_type.room_ids.id, 'number': 'W1', 'type': self.room_type.id, 'free': True}]}])
        self.env['hotel.room'].search([]).active = False
        self.assertEqual(self._rooms()['floors'], [])
        self.env['hotel.room.type'].search([]).active = False
        data = self._rooms()
        self.assertEqual((data['types'], data['floors']), ([], []))
        for path in ('/choose-room', '/hotel'):
            page = self.url_open(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertNotIn('Pick your floor', page.text)
        self.assertEqual(self._rooms(check_in='2020-01-01')['error'].startswith('That date'), True)

    def test_book_the_chosen_room(self):
        self._floors()
        self._sign_in(self.guest['email'])
        page = self.url_open(f'/book/details?{urlencode(self._params(unit=self.rooms[1].id))}').text
        self.assertIn('Room W2', page)
        self.assertIn('First floor', page)
        _response, booking = self._book(unit=self.rooms[1].id)
        self.assertEqual(booking.line_ids.room_id, self.rooms[1])
        self.assertEqual(self._rooms()['floors'][1]['rooms'][1]['free'], False)
        self._pay(booking)
        for url in (f'/book/{booking.id}/confirmed', f'/my/bookings/{booking.id}'):
            self.assertIn('W2', self.url_open(f'{url}?access_token={booking.access_token}').text, url)
        _response, other = self._book()
        self.assertFalse(other.line_ids.room_id, "Choosing no room keeps working")

    def _hold_room(self, room):
        """Another guest holds this room."""
        params = {**self.stay, **self._params(unit=room.id)}
        selection = Selection(Stay(self.env, params), params)
        return selection.create_booking(self.env['res.partner'].create({'name': 'Someone else'}), {})

    def test_chosen_room_taken_meanwhile(self):
        self._floors()
        taken = self._hold_room(self.rooms[1])
        self.assertEqual(taken.line_ids.room_id, self.rooms[1])
        self._sign_in(self.guest['email'])
        url = f'/book/details?{urlencode(self._params(unit=self.rooms[1].id))}'
        page = self.url_open(url).text
        self.assertIn('Room W2 has just been taken', page)
        self.assertRegex(page, r'room W[13] is free')
        self.assertNotIn('unit=%s' % self.rooms[1].id, page)
        self.assertEqual(self.url_open(f'/book/extras?{urlencode(self._params(unit=self.rooms[1].id))}').status_code, 200)
        response, second = self._book(unit=self.rooms[1].id)
        self.assertFalse(second, "Nothing is booked behind the guest's back")
        self.assertIn('has just been taken', response.text)
        suggested = self.rooms.filtered(lambda room: room.name == re.search(r'room (W\d) is free', response.text).group(1))
        _response, third = self._book(unit=suggested.id)
        self.assertEqual(third.line_ids.room_id, suggested)
        self._hold_room(self.room_type.room_ids - taken.line_ids.room_id - suggested)
        self._leave()
        self._sign_in('other@example.com')  # one's own hold never blocks oneself
        self.assertIn('sold=1', self.url_open(url).url, "Every room of the type is gone")

    def test_tampered_room(self):
        self._floors()
        other_company = self.env['res.company'].create({'name': 'Other hotel'})
        foreign = self.env['hotel.room'].create({
            'name': 'W1', 'room_type_id': self.env['hotel.room.type'].create({'name': 'Foreign', 'company_id': other_company.id}).id})
        archived = self.env['hotel.room'].create({'name': 'W9', 'room_type_id': self.room_type.id, 'active': False})
        for unit in (self.rooms[3].id, self.rooms[4].id, foreign.id, archived.id, 999999, -1, 'abc', '1; drop table', ''):
            response, booking = self._book(unit=unit)
            self.assertEqual(response.status_code, 200, unit)
            self.assertEqual(len(booking), 1, unit)
            self.assertFalse(booking.line_ids.room_id, f"{unit} is not a free room of the chosen type")
            self.assertNotIn('has just been taken', self.url_open(f'/book/details?{urlencode(self._params(unit=unit))}').text)
            booking.action_cancel()

    def test_tax_wording_follows_fiscal_position(self):
        response, booking = self._book()
        self.assertTrue(booking._website_has_tax())
        position = self.env['account.fiscal.position'].create({'name': 'Export'})
        self.env['account.tax'].create({
            'name': 'Export 0%', 'amount': 0, 'fiscal_position_ids': position.ids, 'original_tax_ids': self.tax.ids})
        booking.partner_id.property_account_position_id = position
        self.assertFalse(booking._website_has_tax(), "No tax, so no 'Tax is included'")

    # -- the sky, the plan and the lantern --------------------------------
    def test_choices_land_on_the_sky(self):
        story = self.make_jsonrpc_request('/book/quote', {
            'params': self._params(**{f'extra_{self.breakfast.id}': 1, f'extra_{self.pickup.id}': 1}), 'arrival_time': '17:00 - 18:00'})['story']
        keys = [moment['key'] for moment in story['moments']]
        self.assertEqual(keys.count(f'service-{self.breakfast.id}'), 1, "One pin that says every morning")
        self.assertEqual(keys.count(f'service-{self.pickup.id}'), 1)
        self.assertIn(f'{self.arrival.isoformat()}T17:00', [moment['at'] for moment in story['moments'] if moment['key'] == 'eta'])
        self.assertEqual(len(self.make_jsonrpc_request('/book/sky', {'params': self.stay})['days']), 4)
        self.assertTrue(self.make_jsonrpc_request('/book/sky', {'params': {'check_in': 'x', 'check_out': "'"}})['days'])

    def test_own_hold_does_not_block_the_guest(self):
        self._book()
        url = f'/book/details?{urlencode(self._params())}'
        self.assertNotIn('sold=1', self.url_open(url).url, "Back from the payment page: the room is still theirs")
        self._leave()
        self._sign_in('other@example.com')
        self.assertIn('sold=1', self.url_open(url).url, "Nobody else gets it")

    def test_confirmation_lights_the_lantern(self):
        _response, booking = self._book()
        self._pay(booking, process=False)
        url = f'/book/{booking.id}/confirmed?access_token={booking.access_token}'
        page = self.url_open(url).text
        for text in ('hw-lighting', booking._hotel_lantern()['name'], booking.name, 'stay.ics'):
            self.assertIn(text, page)
        event = self.url_open(f'/book/{booking.id}/stay.ics?access_token={booking.access_token}')
        self.assertIn('text/calendar', event.headers['Content-Type'])
        self.assertIn(f'DTSTART:{booking.check_in:%Y%m%dT%H%M%SZ}', event.text)
        self._leave()
        self.assertEqual(self.url_open(f'/book/{booking.id}/stay.ics?access_token=wrong').status_code, 404)

    # -- waiting list -----------------------------------------------------
    def _wait(self, **values):
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(f'/book?{urlencode(self.stay)}').text).group(1)
        before = self.env['hotel.waitlist'].search([]).ids
        response = self.url_open('/waiting-list', data={
            'csrf_token': token, **self.stay, 'room_type': self.room_type.id, 'name': 'Wanda', 'email': 'wanda@example.com', **values})
        return response, self.env['hotel.waitlist'].search([('id', 'not in', before)])

    def test_waiting_list(self):
        held = self._hold_room(self.room_type.room_ids)
        response, first = self._wait()
        self.assertIn('You are on the list', response.text)
        self.assertEqual((first.state, first.room_type_id, first.arrival), ('waiting', self.room_type, self.arrival))
        self.assertFalse(self._wait()[1], "Asking twice is waiting once")
        self.assertFalse(self._wait(email='bot@example.com', website='spam')[1])
        self.assertIn('Enter a valid email', self._wait(email='nobody')[0].text)
        second = self._wait(name='Zoe', email='zoe@example.com')[1]
        Waitlist = self.env['hotel.waitlist']
        Waitlist._cron_waitlist()
        self.assertEqual(first.state, 'waiting', "The room is still taken")
        self.env.ref('hotel_website.ir_cron_hotel_waitlist').active = True
        with self.capture_triggers('hotel_website.ir_cron_hotel_waitlist') as triggers:
            held.action_cancel()
        self.assertTrue(triggers.records, "A freed room is looked at now")
        with self.mock_mail_gateway():
            Waitlist._cron_waitlist()
            Waitlist._cron_waitlist()
        self.assertEqual((first + second).mapped('state'), ['told', 'waiting'], "One room, one guest at a time")
        self.assertEqual(self._new_mails.mapped('email_to'), ['wanda@example.com'])
        self.assertIn(f'waitlist-{first.id}', [item['key'] for item in Waitlist._hotel_attention()])
        self.assertIn(f'id="room-{self.room_type.id}"', self.url_open(f'/waiting-list/{first.access_token}/book').text)
        first.told_until = fields.Datetime.now() - timedelta(minutes=1)
        Waitlist._cron_waitlist()
        self.assertEqual((first + second).mapped('state'), ['expired', 'told'])
        self._pay(self._book(guest={**self.guest, 'email': 'Zoe@example.com'})[1])
        self.assertEqual(second.state, 'booked')

    def test_waiting_list_is_private(self):
        self._hold_room(self.room_type.room_ids)
        entry = self._wait()[1]
        self.assertEqual(self.url_open('/waiting-list/abc').status_code, 404)
        page = self.url_open(f'/waiting-list/{entry.access_token}')
        self.assertEqual(entry.state, 'waiting', "Opening the page changes nothing")
        self.url_open(f'/waiting-list/{entry.access_token}', data={
            'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)})
        self.assertEqual(entry.state, 'expired')
        for group in ('base.group_public', 'base.group_portal'):
            user = self.env['res.users'].create({'name': group, 'login': group, 'group_ids': [Command.set(self.env.ref(group).ids)]})
            self.assertFalse(self.env['hotel.waitlist'].with_user(user).has_access('read'))
            self.assertEqual(self.env['hotel.waitlist'].with_user(user)._hotel_attention(), [])
        desk = self.env['res.users'].create({
            'name': 'Desk', 'login': 'desk.wait', 'group_ids': [Command.set(self.env.ref('hotel_base.group_hotel_receptionist').ids)]})
        self.assertTrue(entry.with_user(desk).has_access('write'))
        self.assertFalse(entry.with_user(desk).has_access('unlink'))

    # -- unfinished bookings ----------------------------------------------
    def _unfinished(self, **guest):
        booking = self._book(guest={**self.guest, **guest})[1]
        booking.hold_expiry = fields.Datetime.now() - timedelta(hours=2)
        self.env.flush_all()
        self.env.cr.execute("UPDATE hotel_booking SET create_date = create_date - interval '3 hours' WHERE id = %s", [booking.id])
        booking.invalidate_recordset(['create_date'])
        self._leave()
        return booking

    def test_unfinished_booking_is_remembered_once(self):
        booking = self._unfinished()
        self.env.company.hotel_msg_unfinished = False
        self.env['hotel.booking']._cron_unfinished()
        self.assertFalse(booking.reminder_state, "Switched off")
        self.env.company.hotel_msg_unfinished = True
        with self.mock_mail_gateway():
            self.env['hotel.booking']._cron_unfinished()
            self.env['hotel.booking']._cron_unfinished()
        self.assertEqual(booking.reminder_state, 'sent')
        self.assertEqual(len(self._new_mails.filtered(lambda mail: 'waiting where you left it' in (mail.subject or ''))), 1)
        self._sign_in(self.guest['email'])
        page = self.url_open(f'/book/{booking.id}/pay?access_token={booking.access_token}')
        self.assertIn('/book/details', page.url)
        self.assertIn('value="Emma Wilson"', page.text)
        self._pay(self._book()[1])
        self.assertEqual(booking.reminder_state, 'back')

    def test_who_is_not_reminded(self):
        self.room_type.room_ids = [Command.create({'name': f'W{number}'}) for number in range(2, 6)]
        off = self._unfinished(email='off@example.com')
        url = f'/book/{off.id}/no-reminder?access_token={off.access_token}'
        page = self.url_open(url)
        self.assertFalse(off.reminder_state)
        self.url_open(url, data={'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)})
        self.assertEqual(off.reminder_state, 'off')
        again = self._unfinished(email='off@example.com')
        gave_up = self._unfinished(email='gaveup@example.com')
        gave_up.write({'state': 'cancelled', 'closed_on': gave_up.hold_expiry - timedelta(minutes=5)})
        booked = self._unfinished(email='booked@example.com')
        self._pay(self._book(guest={**self.guest, 'email': 'booked@example.com'})[1])
        paying = self._unfinished(email='paying@example.com')
        expiry, paying.hold_expiry = paying.hold_expiry, fields.Datetime.now() + timedelta(minutes=5)
        self._pay(paying, state='pending')
        paying.hold_expiry = expiry
        self.env['hotel.booking']._cron_unfinished()
        self.assertEqual((again + gave_up + booked + paying).mapped('reminder_state'), [False] * 4)



@tagged('post_install', '-at_install')
class TestOnlineCheckin(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.hotel_online_checkin_days = 3
        room_type = cls.env['hotel.room.type'].create({
            'name': 'Checkin Room', 'room_ids': [Command.create({'name': 'C1'})]})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Ana Silva', 'email': 'ana@example.com', 'country_id': cls.env.ref('base.us').id})
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id, 'adults': 2,
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'adults': 2,
                'check_in': fields.Datetime.now() + timedelta(days=2),
                'check_out': fields.Datetime.now() + timedelta(days=4)})]})
        cls.booking.action_confirm()
        cls.token = cls.booking._portal_ensure_token()
        cls.company_country = cls.env.company.country_id or cls.env.ref('base.us')
        cls.env.company.country_id = cls.company_country
        cls.form = {
            'name': 'Ana Silva', 'phone': '+1 555 0100', 'street': '1 Beach Rd', 'city': 'Goa',
            'country_id': str(cls.company_country.id), 'nationality_id': str(cls.company_country.id),
            'id_type': 'passport', 'id_number': 'X1234567', 'guest_1': 'Ben Silva',
            'nationality_1': str(cls.company_country.id), 'accept_rules': '1'}
        cls.png = cls._picture('PNG', (200, 120), 'white')
        cls.signature = cls._picture('PNG', (300, 100), (0, 0, 0, 0), stroke=True)

    @staticmethod
    def _picture(image_format, size, background, stroke=False):
        image = Image.new('RGBA', size, background)
        if stroke:
            ImageDraw.Draw(image).line([(10, 80), (80, 20), (150, 70), (260, 30)], fill=(0, 0, 0, 255), width=4)
        data = io.BytesIO()
        image.convert('RGB' if image_format == 'JPEG' else 'RGBA').save(data, image_format)
        return data.getvalue()

    def test_save_validates(self):
        errors = self.booking._website_checkin_save({**self.form, 'accept_rules': '', 'guest_1': ''}, self.png)
        self.assertEqual(set(errors), {'guests', 'accept_rules'})
        self.assertFalse(self.guest.hotel_id_number, "Nothing saved with errors")
        self.assertIn('id_document', self.booking._website_checkin_save(self.form))
        self.assertIn('id_document', self.booking._website_checkin_save(self.form, b'not a picture'))
        self.assertIn('id_document', self.booking._website_checkin_save(self.form, self.png[:12]), "Cut-off picture")
        self.assertIn('id_document', self.booking._website_checkin_save(
            self.form, b'\x89PNG\r\n\x1a\n' + b'0' * 4), "Only the picture header")
        self.assertIn('id_document', self.booking._website_checkin_save(self.form, b'<svg xmlns="http://www.w3.org/2000/svg"/>'))
        self.assertIn('id_document', self.booking._website_checkin_save(self.form, b'%PDF-1.4 nothing'), "Truncated PDF")
        self.assertFalse(self.booking._website_checkin_save(self.form, self._picture('JPEG', (50, 50), 'white')))
        self.assertFalse(self.booking._website_checkin_save(self.form, b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n'))
        with patch('odoo.addons.hotel_website.models.hotel_booking.ID_DOCUMENT_MAX_MB', 0):
            self.assertIn('id_document', self.booking._website_checkin_save(self.form, self.png), "Too large")

    def test_travellers_from_abroad(self):
        abroad = self.env.ref('base.fr') if self.company_country != self.env.ref('base.fr') else self.env.ref('base.de')
        form = {**self.form, 'nationality_id': str(abroad.id), 'nationality_1': str(abroad.id)}
        self.assertFalse(self.booking._website_checkin_save(form, self.png))
        other = self.booking.guest_ids
        self.assertEqual(self.booking._website_travellers(), self.guest | other)
        self.assertEqual(self.guest.hotel_passport_number, 'X1234567', "The ID given as a passport")
        self.assertEqual(self.booking._website_traveller_missing(), 2)
        self.assertTrue(self.booking._website_checkin_sign('Ana', base64.b64encode(self.signature).decode()))
        self.assertIn('passport_number', self.booking._website_traveller_save(2, {'at_desk': '1'}))
        self.assertIn('sex', self.booking._website_traveller_save(2, {'passport_number': 'F77'}))
        self.assertFalse(other.hotel_passport_number, "Nothing saved with errors")
        self.assertIn('passport_expiry', self.booking._website_traveller_save(
            2, {'passport_number': 'F77', 'passport_expiry': '2001-01-01', 'at_desk': '1'}))
        self.assertFalse(self.booking._website_traveller_save(2, {'passport_number': 'F77', 'at_desk': '1'}))
        self.assertEqual(other.hotel_passport_number, 'F77')
        page = self.url_open(f'/my/bookings/{self.booking.id}/checkin/traveller/2?access_token={self.token}').text
        self.assertNotIn('F77', page)
        self.assertNotIn('value="X1234567"', page)
        self.assertEqual(self.url_open(f'/my/bookings/{self.booking.id}/checkin/traveller/1?access_token=bad').status_code, 404)
        self.assertEqual(self.booking._website_checkin_sign('Ana', base64.b64encode(self.signature).decode()), '')

    def test_companions_are_kept(self):
        self.assertFalse(self.booking._website_checkin_save(self.form, self.png))
        ben = self.booking.guest_ids
        self.env.invalidate_all()  # a later visit
        self.assertFalse(self.booking._website_checkin_save(self.form))
        self.assertEqual(self.booking.guest_ids, ben, "The same name keeps its contact")

    def test_full_flow_and_access(self):
        self.assertFalse(self.booking._website_checkin_save(self.form, self.png))
        self.assertEqual(self.guest.hotel_id_number, 'X1234567')
        self.assertTrue(self.guest.hotel_id_document)
        self.assertEqual(self.booking.guest_ids.mapped('name'), ['Ben Silva'])
        self.assertIn('4567', self.booking._website_on_file()['hotel_id_number'])
        self.assertNotIn('X1234567', self.url_open(f'/my/bookings/{self.booking.id}/checkin?access_token={self.token}').text)
        self.assertEqual(self.booking._website_checkin_sign('Ana', 'not base64!'), "Please sign in the box.")
        for fake in (self.png[:12], self._picture('PNG', (1, 1), 'black'), self.png, b'x' * 600_000,
                     self._picture('PNG', (300, 100), (0, 0, 0, 0))):  # cut off, 1 pixel, empty box, too big, no stroke
            self.assertEqual(self.booking._website_checkin_sign('Ana', base64.b64encode(fake).decode()), "Please sign in the box.")
        signed = self.make_jsonrpc_request(  # as the signature box of the page sends it
            f'/my/bookings/{self.booking.id}/checkin/sign?access_token={self.token}',
            {'name': 'Ana', 'signature': base64.b64encode(self.signature).decode()})
        self.assertIn(f'/my/bookings/{self.booking.id}', signed['redirect_url'])
        self.assertTrue(self.booking.online_checkin_date)
        self.assertTrue(self.booking.guest_signature)
        self.assertTrue(self.booking._website_checkin_sign('Ana', 'x'), "Cannot sign twice")
        self.assertEqual(self.url_open(f'/my/bookings/{self.booking.id}/checkin').status_code, 404)
        self.assertEqual(self.url_open(f'/my/bookings/{self.booking.id}/checkin?access_token=bad').status_code, 404)

    def test_closed_before_window(self):
        self.env.company.hotel_online_checkin_days = 0
        self.assertFalse(self.booking._hotel_online_checkin_open())
        self.assertTrue(self.booking._website_checkin_sign('Ana', base64.b64encode(self.signature).decode()))
        self.assertFalse(self.booking.online_checkin_date)

    def test_review_form(self):
        page = self.url_open(f'/my/bookings/{self.booking.id}/review?access_token={self.token}')
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        self.booking.sudo().write({'state': 'checked_out'})
        page = self.url_open(f'/my/bookings/{self.booking.id}/review?access_token={self.token}')
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        data = {'csrf_token': token, 'access_token': self.token}
        self.url_open(f'/my/bookings/{self.booking.id}/review', data={**data, 'rating': '9'})
        self.assertFalse(self.booking.sudo().review_date, "Invalid stars refused")
        self.url_open(f'/my/bookings/{self.booking.id}/review', data={**data, 'rating': '5', 'review': 'Lovely'})
        self.assertEqual(self.booking.sudo().review_rating, '5')
        self.url_open(f'/my/bookings/{self.booking.id}/review', data={**data, 'rating': '1'})
        self.assertEqual(self.booking.sudo().review_rating, '5', "Reviewed once")


@tagged('post_install', '-at_install')
class TestGuestAccounts(HttpCase):

    def test_reset_password_does_not_reveal_accounts(self):
        def reset(login):
            page = self.url_open('/web/reset_password')
            token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            return self.url_open('/web/reset_password', data={'csrf_token': token, 'login': login}).text
        self.env['res.users'].create({'name': 'Guest', 'login': 'known@example.com', 'email': 'known@example.com'})
        with mute_logger('odoo.addons.hotel_website.models.res_users'):
            known, unknown = reset('known@example.com'), reset('nobody@example.com')
        for page in (known, unknown):
            self.assertIn('If an account exists for this login', page)
            self.assertNotIn('No account found', page)

    def test_guests_can_sign_up(self):
        self.assertEqual(self.env.ref('website.default_website').auth_signup_uninvited, 'b2c')
        self.assertEqual(self.url_open('/web/signup').status_code, 200)
