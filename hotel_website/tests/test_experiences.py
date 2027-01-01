import re
from datetime import timedelta

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestExperiences(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = 'UTC'
        cls.boat = cls.env['hotel.activity'].create({
            'name': 'Test boat trip', 'places': 4, 'max_people': 4,
            **{f'hours_{day}': '09:00-11:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}})
        cls.guest, cls.stranger = (new_test_user(cls.env, login, 'base.group_portal', name=login, email=f'{login}@example.com')
                                   for login in ('boat_guest', 'boat_stranger'))
        cls.day = cls.boat._hotel_today() + timedelta(days=5)
        cls.address = f"/experiences/{cls.env['ir.http']._slug(cls.boat)}"
        cls.choice = f'{cls.address}?day={cls.day}&people=2&time=10:00'

    def _post(self, url, address, **data):
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text)[1]
        return self.url_open(address, data={'csrf_token': token, **data})

    def _book(self):
        return self._post(self.choice, self.address, day=str(self.day), people='2', time='10:00', note='Window')

    def _booked(self):
        return self.env['hotel.reservation'].search([('activity_id', '=', self.boat.id)])

    def test_looking_is_free_booking_needs_an_account(self):
        self.assertEqual(self.boat.website_url, self.address)
        listing = self.url_open('/experiences').text
        self.assertIn('Test boat trip', listing)
        page = self.url_open(self.choice).text
        self.assertIn('10:00', page)
        self.assertIn('Log in to book', page)
        response = self._book()
        self.assertIn('/web/login', response.url)
        self.assertIn('time%3D10%253A00', response.url, "the choice survives signing in")
        self.assertFalse(self._booked())
        self.assertEqual(self.url_open(f'{self.address}?day=x&people=abc&time=%27').status_code, 200)
        self.assertEqual(self.url_open('/experiences/nothing-999999').status_code, 404)

    def test_book_list_and_cancel_own_only(self):
        self.authenticate('boat_guest', 'boat_guest')
        response = self._book()
        booked = self._booked()
        self.assertEqual((booked.partner_id, booked.people, booked.note, booked.source), (self.guest.partner_id, 2, 'Window', 'website'))
        self.assertIn('/my/experiences', response.url)
        self.assertIn('Booked: Test boat trip', response.text)
        self.assertIn('BEGIN:VEVENT', self.url_open(f'/my/experiences/{booked.id}/booking.ics').text)
        self.assertIn(booked, self.env['hotel.reservation'].with_user(self.guest).search([]))
        self.assertFalse(self.env['hotel.reservation'].with_user(self.stranger).search([('id', '=', booked.id)]))
        with self.assertRaises(AccessError):
            booked.with_user(self.guest).write({'people': 4})

        self.authenticate('boat_stranger', 'boat_stranger')
        self.assertNotIn('Test boat trip', self.url_open('/my/experiences').text)
        self.assertEqual(self.url_open(f'/my/experiences/{booked.id}/booking.ics').status_code, 404)
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(self.choice).text)[1]
        self.assertEqual(self.url_open(f'/my/experiences/{booked.id}/cancel', data={'csrf_token': token}).status_code, 404)

        self.authenticate('boat_guest', 'boat_guest')
        self._post('/my/experiences', f'/my/experiences/{booked.id}/cancel', back='https://example.com/')
        self.assertEqual(booked.state, 'cancelled')

    def test_staff_without_rights_on_bookings(self):
        new_test_user(self.env, 'boat_staff', 'base.group_user')
        self.authenticate('boat_staff', 'boat_staff')
        self.assertEqual(self.url_open('/my/experiences').status_code, 200)
        self.assertIn('/my/experiences', self._book().url)

    def test_the_price_shown_is_the_price_booked(self):
        tax = self.env['account.tax'].create({'name': 'Trip tax', 'amount': 10, 'type_tax_use': 'sale', 'price_include_override': 'tax_excluded'})
        self.boat.product_id = self.env['product.product'].create({
            'name': 'Boat ride', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 20, 'taxes_id': [(6, 0, tax.ids)]})
        self.authenticate('boat_guest', 'boat_guest')
        self.assertIn('44.00', self.url_open(self.choice).text)
        self._book()
        self.assertEqual(self._booked().amount, 44)

    def test_buttons_for_a_table(self):
        self.env['hotel.activity'].search([('kind', '=', 'table')]).active = False
        self.assertNotIn('Book a table', self.url_open('/restaurant-bar').text)
        table = self.env['hotel.activity'].create(
            {'name': 'Test table', 'kind': 'table', 'places': 10, 'sequence': 1, 'showcase': 'restaurant'})
        self.assertIn('action="/restaurant-bar#table"', self.url_open('/restaurant-bar').text, "reserved on the page")
        table.showcase = False
        self.assertIn('action="/restaurant-bar#table"', self.url_open('/restaurant-bar').text, "the only one, not chosen by hand")
        table.showcase = 'restaurant'
        home = self.url_open('/hotel').text
        self.assertIn(f'href="{table.website_url}"', home)
        self.assertNotIn('Book a seat', home, "no bar, no button for it")
        bar = self.env['hotel.activity'].create({'name': 'Test bar', 'kind': 'table', 'places': 10, 'sequence': 0, 'showcase': 'bar'})
        home = self.url_open('/hotel').text
        for activity, label in ((table, 'Book a table'), (bar, 'Book a seat')):
            self.assertRegex(home, f'href="{activity.website_url}">{label}<')

    def test_what_was_typed_survives_the_sign_in(self):
        self.boat.kind = 'transport'
        self._post(self.choice, self.address, day=str(self.day), people='2', time='10:00', note='Flight AI 101', pickup='Terminal 9')
        self.assertIn('Flight AI 101', self.url_open(self.choice).text)
        login = self.url_open('/web/login').text
        token = re.search(r'name="csrf_token" value="([^"]+)"', login)[1]
        page = self.url_open('/web/login', data={
            'csrf_token': token, 'login': 'boat_guest', 'password': 'boat_guest', 'redirect': self.choice}).text
        self.assertIn('value="Terminal 9"', page)
        self.assertIn('Flight AI 101</textarea>', page)

    def test_a_table_is_reserved_on_the_restaurant_page(self):
        self.env['hotel.activity'].search([('kind', '=', 'table')]).active = False
        self.assertNotIn('id="table"', self.url_open('/restaurant-bar').text)
        table = self.env['hotel.activity'].create({
            'name': 'Test room', 'kind': 'table', 'places': 10, 'showcase': 'restaurant',
            **{f'hours_{day}': '18:00-22:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}})
        page = self.url_open(f'/restaurant-bar?day={self.day}&people=4').text
        self.assertIn(f'href="{table.website_url}?day={self.day}&amp;people=4&amp;time=19:00#confirm"', page)
        self.assertIn('/restaurant-bar#table', self.url_open('/hotel').text)

    def test_the_home_page_offers_the_next_free_time(self):
        self.env['hotel.activity'].search([('id', '!=', self.boat.id)]).active = False
        day, free = self.boat._hotel_next_day(2)
        self.assertEqual(free, self.boat._hotel_times(day, 2)[0])
        self.assertEqual(self.boat._hotel_next_day(99), (False, False))
        self.assertIn(f'href="{self.boat.website_url}?day={day}&amp;people=2&amp;time={free["label"]}#confirm"',
                      self.url_open('/hotel').text)
        self.boat.active = False
        self.assertNotIn('More than a room', self.url_open('/hotel').text)

    def test_day_use_shows_what_fits_the_visit(self):
        self.env['hotel.activity'].search([]).active = False
        spa = self.env['hotel.activity'].create({
            'name': 'Test massage', 'kind': 'spa', 'places': 2,
            **{f'hours_{day}': '00:00-24:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}})
        page = self.url_open(f'/day-use?date={self.day}&start=12&hours=3').text
        self.assertIn(f'{spa.website_url}?day={self.day}&amp;people=2&amp;time=12:00#confirm', page)
        self.assertNotIn('time=15:00#confirm', page, "it ends after the visit")
