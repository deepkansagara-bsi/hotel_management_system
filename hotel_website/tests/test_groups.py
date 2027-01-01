import re
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestGroupPages(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.room_type = cls.env['hotel.room.type'].create({
            'name': 'Group Twin', 'room_ids': [Command.create({'name': name}) for name in ('G1', 'G2', 'G3', 'G4')]})
        cls.user = new_test_user(cls.env, 'organiser@example.com', 'base.group_portal', name='Org Aniser',
                                 email='organiser@example.com')
        cls.user.hotel_confirmed_email = cls.user.email
        cls.arrival = fields.Date.today() + timedelta(days=40)

    def _csrf(self, url):
        return re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(url).text).group(1)

    def _request(self, **changes):
        return {'name': 'Gupta Reunion', 'kind': 'other', 'arrival': self.arrival.isoformat(),
                'departure': (self.arrival + timedelta(days=2)).isoformat(), f'rooms_{self.room_type.id}': '3',
                'phone': '+1 555 0101', 'note': 'Ground floor please', **changes}

    def _groups(self):
        return self.env['hotel.group'].search([('partner_id', '=', self.user.partner_id.id)])

    def test_reading_is_free_asking_needs_an_account(self):
        page = self.url_open('/groups')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Log in to ask', page.text)
        self.assertNotIn('name="name"', page.text)
        self.authenticate(self.user.login, self.user.login)
        form = self.url_open('/groups').text
        for box in ('name', 'arrival', 'departure', f'rooms_{self.room_type.id}', 'phone', 'note'):
            self.assertIn(f'name="{box}"', form)
        self.authenticate(None, None)
        response = self.url_open('/my/groups')
        self.assertIn('/web/login', response.url)

    def test_request_to_guest_list(self):
        self.authenticate(self.user.login, self.user.login)
        token = self._csrf('/groups')
        bad = self.url_open('/groups', data=self._request(csrf_token=token, departure=self.arrival.isoformat()))
        self.assertIn('later departure', bad.text)
        self.assertFalse(self._groups())
        response = self.url_open('/groups', data=self._request(csrf_token=token))
        group = self._groups()
        self.assertIn(f'sent={group.id}', response.url)
        self.assertIn(group.reference, response.text)
        self.assertEqual((group.state, group.wanted_count), ('request', 3))
        mail = self.env['mail.mail'].search([('model', '=', 'hotel.group'), ('res_id', '=', group.id),
                                             ('subject', 'ilike', 'request')])
        self.assertEqual(len(mail), 1)

        group.action_block()
        group.action_confirm()
        rooms = group._active_bookings().sorted('id')
        page = self.url_open(f'/my/groups/{group.id}')
        self.assertIn('Save the guest list', page.text)
        token = self._csrf(f'/my/groups/{group.id}')
        data = {'csrf_token': token}
        for booking in rooms:
            data.update({f'name_{booking.id}': '', f'email_{booking.id}': '', f'companions_{booking.id}': ''})
        data.update({f'name_{rooms[0].id}': 'Tara Gupta', f'email_{rooms[0].id}': 'tara@example.com',
                     f'companions_{rooms[0].id}': 'Dev Gupta', f'name_{rooms[1].id}': 'Bad Mail',
                     f'email_{rooms[1].id}': 'nonsense'})
        response = self.url_open(f'/my/groups/{group.id}', data=data)
        self.assertIn('is not an email address', response.text)
        self.assertEqual((rooms[0].group_guest_name, rooms[0].partner_id.email, rooms[0].guest_ids.name),
                         ('Tara Gupta', 'tara@example.com', 'Dev Gupta'))
        self.assertFalse(rooms[1].group_guest_name)
        # the organiser's rooms without a guest are not listed as their own bookings
        mine = self.url_open('/my/bookings').text
        self.assertFalse([booking.name for booking in rooms if booking.name in mine])

    def test_a_list_that_comes_too_late_says_so(self):
        self.authenticate(self.user.login, self.user.login)
        self.url_open('/groups', data=self._request(csrf_token=self._csrf('/groups')))
        group = self._groups()
        group.action_block()
        url = f'/my/groups/{group.id}'
        token = self._csrf(url)
        first, second = group._active_bookings().sorted('id')[:2]
        first.action_cancel()  # one room goes while the page is open
        response = self.url_open(url, data={'csrf_token': token, f'name_{first.id}': 'Tara Gupta',
                                            f'name_{second.id}': 'Dev Gupta'})
        self.assertIn('Not saved, their rooms are no longer open: Tara Gupta.', response.text)
        self.assertNotIn('Your guest list is saved', response.text)
        self.assertEqual(second.group_guest_name, 'Dev Gupta')
        group.action_cancel()
        response = self.url_open(url, data={'csrf_token': token, f'name_{second.id}': 'Uma Gupta'})
        self.assertIn('Your list was not saved: these rooms are no longer held.', response.text)
        self.assertIn('Names not saved: Uma Gupta.', response.text)

    def test_only_the_organiser_opens_the_page(self):
        other = new_test_user(self.env, 'stranger@example.com', 'base.group_portal', email='stranger@example.com')
        group = self.env['hotel.group'].create({
            'name': 'Private', 'partner_id': self.user.partner_id.id, 'arrival': self.arrival,
            'departure': self.arrival + timedelta(days=1), 'room_plan': [{'type': self.room_type.id, 'rooms': 2}]})
        group.action_block()
        self.authenticate(other.login, other.login)
        self.assertEqual(self.url_open(f'/my/groups/{group.id}').status_code, 404)
        booking = group._active_bookings()[:1]
        token = re.search(r'csrf_token: "([^"]+)"', self.url_open('/my/groups').text).group(1)
        response = self.url_open(f'/my/groups/{group.id}', data={'csrf_token': token, f'name_{booking.id}': 'Intruder'})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(booking.group_guest_name)

    def test_link_for_an_organiser_without_account(self):
        partner = self.env['res.partner'].create({'name': 'No Account', 'email': 'noaccount@example.com'})
        group = self.env['hotel.group'].create({
            'name': 'Invited', 'partner_id': partner.id, 'arrival': self.arrival, 'departure': self.arrival + timedelta(days=1),
            'room_plan': [{'type': self.room_type.id, 'rooms': 2}]})
        link = group._hotel_link()
        self.assertIn('token=', link)
        self.assertIn(f'redirect=%2Fmy%2Fgroups%2F{group.id}', link)
        self.assertNotIn('token=', ''.join(group.message_ids.mapped('body')))
