import json
import re
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, JsonRpcException, new_test_user, tagged
from odoo.tools import mute_logger

PHONE = 'https://fcm.googleapis.com/fcm/send/app-test'
KEYS = {'p256dh': 'key', 'auth': 'secret'}


@tagged('post_install', '-at_install')
class TestGuestApp(HttpCase):
    """The website as an app on the guest's phone."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.write({'tz': 'UTC', 'city': 'Lantern Bay'})
        cls.company.write({'phone': '+1 555 0100', 'hotel_wifi_name': 'LanternNet', 'hotel_wifi_password': 'glow-1234'})
        cls.room_type = cls.env['hotel.room.type'].create({'name': 'App type'})
        cls.room = cls.env['hotel.room'].create({'name': 'APP7', 'room_type_id': cls.room_type.id})
        cls.user = new_test_user(cls.env, 'app_guest', groups='base.group_portal', name='Nora Guest')
        cls.other = new_test_user(cls.env, 'app_other', groups='base.group_portal', name='Omar Other')
        cls.user.partner_id.hotel_id_number = 'A1'

    def _stay(self, in_house=True):
        now = fields.Datetime.now()
        start = now - timedelta(hours=3) if in_house else now + timedelta(days=5)
        booking = self.env['hotel.booking'].create({
            'partner_id': self.user.partner_id.id, 'line_ids': [Command.create({
                'room_type_id': self.room_type.id, 'room_id': self.room.id,
                'check_in': start, 'check_out': start + timedelta(days=2)})]})
        booking.action_confirm()
        if in_house:
            booking.action_check_in()
        return booking

    def test_manifest_worker_and_offline_page(self):
        manifest = self.url_open('/app/manifest.webmanifest').json()
        self.assertEqual((manifest['start_url'], manifest['scope'], manifest['display']), ('/app', '/', 'standalone'))
        self.assertEqual({icon['sizes'] for icon in manifest['icons']}, {'192x192', '512x512'})
        worker = self.url_open('/app-sw.js')
        self.assertIn('javascript', worker.headers['Content-Type'])
        self.assertTrue(worker.text.startswith('const CACHE = "hotel-app-'))
        self.assertIn('BACK_OFFICE', worker.text)
        self._stay()
        self.authenticate('app_guest', 'app_guest')
        offline = self.url_open('/app/offline').text
        self.assertIn('No internet', offline)
        for private in ('APP7', 'glow-1234', 'Nora'):
            self.assertNotIn(private, offline, "The page the phone keeps holds nothing private")
        self.assertEqual(self.url_open('/web/manifest.webmanifest').json()['scope'], '/odoo')

    def test_front_page(self):
        welcome = self.url_open('/app').text
        self.assertIn('/web/login?redirect=/app', welcome)
        self.assertIn("data-hotel-save=\"null\"", welcome)
        self.assertIn('name="description"', welcome)
        self.assertIn('/app', [page['loc'] for page in self.env['website'].get_current_website()._enumerate_pages(query_string='/app')])
        booking = self._stay()
        self.authenticate('app_guest', 'app_guest')
        response = self.url_open('/app')
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertRegex(response.text, r'Night [12] of 2')  # by the hour of the test, the stay began yesterday
        for text in ('APP7', 'data-tile="stay"', 'data-tile="wifi"', 'data-tile="bill"', 'data-tile="call"'):
            self.assertIn(text, response.text)
        self.assertNotIn('data-tile="checkin"', response.text)
        saved = json.loads(booking._hotel_app_saved(self.user.partner_id))
        self.assertIn(['Wi-Fi password', 'glow-1234'], saved['facts'])
        self.assertIn(['Room', 'APP7'], saved['facts'])
        page = self.url_open(booking.get_portal_url()).text
        self.assertIn('hw-app-card', page)
        self.assertIn('data-hotel-save', page)
        self.authenticate('app_other', 'app_other')
        other = self.url_open('/app').text
        self.assertNotIn('APP7', other)
        self.assertNotIn('glow-1234', other)

    def test_tiles_for_what_the_hotel_and_the_guest_have(self):
        booking = self._stay(in_house=False)

        def tiles():
            self.authenticate('app_guest', 'app_guest')
            return re.findall(r'data-tile="(\w+)"', self.url_open('/app').text)
        self.env['hotel.activity'].search([]).active = False
        self.env['loyalty.program']._hotel_program('points', self.company).active = False
        self.assertFalse({'experiences', 'reservations', 'group', 'points'} & set(tiles()))
        spa = self.env['hotel.activity'].create({'name': 'App spa', 'kind': 'spa'})
        self.env['hotel.reservation'].create({
            'activity_id': spa.id, 'partner_id': self.user.partner_id.id, 'people': 1,
            'start': fields.Datetime.now() + timedelta(days=1)})
        self.env['loyalty.program']._hotel_program('points', self.company).active = True
        today = fields.Date.today()
        self.env['hotel.group'].create({
            'name': 'App party', 'partner_id': self.user.partner_id.id,
            'arrival': today + timedelta(days=30), 'departure': today + timedelta(days=31)})
        shown = tiles()
        self.assertTrue({'experiences', 'reservations', 'group'} <= set(shown), shown)
        self.assertLessEqual(len(shown), 8)
        self.assertEqual(shown[-1], 'call', booking.name)
        no_stay = self.env['hotel.booking'].with_user(self.user)
        self.assertIn('points', [tile['key'] for tile in no_stay._hotel_app_tiles(no_stay.sudo().browse())])

    def test_message_opens_the_stay(self):
        booking = self._stay()
        self.env['mail.push.device'].create({'partner_id': self.user.partner_id.id, 'endpoint': PHONE, 'keys': '{}'})
        booking._hotel_push_guest(lambda _: 'Hello', lambda _: 'There', '#ask')
        url = json.loads(self.env['mail.push'].search([], order='id desc', limit=1).payload)['options']['data']['url']
        self.assertTrue(url.startswith(f'/my/bookings/{booking.id}?access_token='))
        self.assertTrue(url.endswith('#ask'))

    def test_stay_ahead_has_no_wifi(self):
        booking = self._stay(in_house=False)
        tiles = [tile['key'] for tile in self.env['hotel.booking']._hotel_app_tiles(booking)]
        self.assertIn('directions', tiles)
        self.assertNotIn('wifi', tiles)
        self.assertNotIn('requests', tiles)
        self.assertNotIn('glow-1234', booking._hotel_app_saved(self.user.partner_id))
        self.assertEqual(self.env['hotel.booking']._website_current(self.other.partner_id).ids, [])
        self.assertEqual(booking._hotel_app_next()['days'], 'In 5 days')

    def test_phones(self):
        Device = self.env['mail.push.device']
        with self.assertRaises(JsonRpcException), mute_logger('odoo.http'):
            self.make_jsonrpc_request('/app/push/subscribe', {'endpoint': PHONE, 'keys': KEYS, 'vapid_public_key': 'x'})
        self.authenticate('app_guest', 'app_guest')
        key = self.make_jsonrpc_request('/app/push/key', {})
        for address in ('http://fcm.googleapis.com/a', 'https://127.0.0.1/a', 'https://fcm.googleapis.com.evil.example/a',
                        'https://127.0.0.1:8443\\@fcm.googleapis.com/a'):
            with self.assertRaises(JsonRpcException), mute_logger('odoo.http'):
                self.make_jsonrpc_request('/app/push/subscribe', {'endpoint': address, 'keys': KEYS, 'vapid_public_key': key})
        for number in (1, 2):
            self.make_jsonrpc_request('/app/push/subscribe', {
                'endpoint': f'{PHONE}-{number}', 'keys': KEYS, 'vapid_public_key': key})
        mine = [('partner_id', '=', self.user.partner_id.id)]
        self.assertEqual(Device.search_count(mine), 2)
        self.authenticate('app_other', 'app_other')
        self.make_jsonrpc_request('/app/push/unsubscribe', {'endpoint': f'{PHONE}-1'})
        self.assertEqual(Device.search_count(mine), 2, "Nobody removes another guest's phone")
        self.authenticate('app_guest', 'app_guest')
        self.make_jsonrpc_request('/app/push/unsubscribe', {'endpoint': f'{PHONE}-1'})
        self.assertEqual(Device.search_count(mine), 1)
