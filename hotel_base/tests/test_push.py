import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user

from odoo.addons.mail.tools.web_push import DeviceUnreachableError


class TestGuestMessages(TransactionCase):
    """Messages to the guest's phone. Nothing leaves the computer: they wait in Odoo's push queue."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = 'UTC'
        cls.env['mail.push.device'].get_web_push_vapid_public_key()
        cls.env['mail.push'].search([]).unlink()
        room_type = cls.env['hotel.room.type'].create({'name': 'Push type'})
        room_type.product_id.list_price = 0  # nothing to pay at check-out
        cls.rate = cls.env['product.pricelist'].create({'name': 'Push rate', 'hotel_is_rate_plan': True})
        cls.room, cls.other_room = cls.env['hotel.room'].create([
            {'name': 'PU1', 'room_type_id': room_type.id}, {'name': 'PU2', 'room_type_id': room_type.id}])
        cls.room_type = room_type
        cls.guest, cls.stranger = cls.env['res.partner'].create([
            {'name': name, 'hotel_id_number': 'P1'} for name in ('Push Guest', 'Push Stranger')])
        cls.env['mail.push.device'].create({
            'partner_id': cls.guest.id, 'endpoint': 'https://fcm.googleapis.com/push/guest', 'keys': '{}'})
        cls.towels = cls.env['hotel.request.type'].create({'name': 'Push towels', 'team': 'housekeeping'})

    def _booking(self, days=0, room=None, partner=None):
        day = fields.Date.today() + timedelta(days=days)
        booking = self.env['hotel.booking'].create({
            'partner_id': (partner or self.guest).id, 'pricelist_id': self.rate.id, 'line_ids': [Command.create({
                'room_type_id': self.room_type.id, 'room_id': (room or self.room).id,
                'check_in': fields.Datetime.to_datetime(day) + timedelta(hours=14),
                'check_out': fields.Datetime.to_datetime(day) + timedelta(days=2, hours=12)})]})
        booking.action_confirm()
        return booking

    def _messages(self):
        messages = self.env['mail.push'].search([], order='id')
        found = [json.loads(message.payload) for message in messages]
        messages.unlink()
        return found

    def test_room_ready_is_told_once_on_the_arrival_day(self):
        self.room.housekeeping_state = 'dirty'
        self._booking()
        self.room.housekeeping_state = 'clean'
        [message] = self._messages()
        self.assertEqual(message['title'], 'Your room is ready')
        self.assertIn('PU1', message['options']['body'])
        self.assertTrue(message['options']['data']['url'].startswith('/'))
        self.room.housekeeping_state = 'dirty'
        self.room.housekeeping_state = 'inspected'
        self.assertFalse(self._messages())

    def test_no_room_ready_for_another_day_or_a_taken_room(self):
        self.room.housekeeping_state = 'dirty'
        self._booking(days=3)
        self.room.housekeeping_state = 'clean'
        self.assertFalse(self._messages())
        before = self._booking(days=-2, room=self.other_room, partner=self.stranger)
        before.action_check_in()
        booking = self._booking(room=self.other_room)
        self.other_room.housekeeping_state = 'dirty'
        self.other_room.housekeeping_state = 'clean'
        self.assertFalse(self._messages(), "The guest before has not left")
        self.assertFalse(booking.app_ready_told)

    def test_clean_all_along_is_told_at_check_in_time(self):
        booking = self._booking()
        now = fields.Datetime.now()
        booking.line_ids.write({'check_in': now - timedelta(minutes=1)})
        self.env['hotel.booking']._cron_hourly()
        if fields.Datetime.context_timestamp(booking._hotel_tz(), booking.check_in).date() == fields.Date.today():
            self.assertEqual([message['title'] for message in self._messages()], ['Your room is ready'])
        self.env['hotel.booking']._cron_hourly()
        self.assertFalse(self._messages())

    def test_request_reply_and_bill(self):
        booking = self._booking(days=-1)  # begun already at any hour of the test: no early arrival to pay for
        booking.action_check_in()
        self._messages()
        desk = new_test_user(self.env, 'push_desk', groups='hotel_base.group_hotel_receptionist', name='Dana Desk')
        request = booking._hotel_request_submit(self.towels.id, source='desk')
        request.with_user(desk).action_accept()
        request.with_user(desk).action_reply('Five minutes')
        request.with_user(desk).action_done()
        accepted, reply, done = self._messages()
        self.assertEqual((accepted['title'], accepted['options']['body']), ('Push towels', 'Dana is on the way'))
        self.assertEqual(reply['options']['body'], 'Five minutes')
        self.assertIn('Done', done['options']['body'])
        booking.action_check_out()
        self.assertEqual([message['title'] for message in self._messages()], ['Your bill is ready'])

    def test_reservation_news_from_the_desk_only(self):
        guest = new_test_user(self.env, 'push_guest', groups='base.group_portal', name='Gail Guest')
        self.env['mail.push.device'].create({
            'partner_id': guest.partner_id.id, 'endpoint': 'https://fcm.googleapis.com/push/gail', 'keys': '{}'})
        spa = self.env['hotel.activity'].create({'name': 'Push spa', 'kind': 'spa', 'places': 9})
        start = fields.Datetime.now() + timedelta(days=2)
        values = {'activity_id': spa.id, 'partner_id': guest.partner_id.id, 'start': start}
        own = self.env['hotel.reservation'].create({**values, 'source': 'website'})
        own.with_user(guest).sudo()._hotel_cancel()
        self.env['hotel.reservation'].with_user(guest).sudo().create(values)
        self.assertFalse(self._messages(), "What the guest did a second ago is not news to them")
        reservation = self.env['hotel.reservation'].create(values)
        reservation.start = start + timedelta(hours=1)
        reservation.note = 'Window seat'
        reservation.action_cancel()
        messages = self._messages()
        self.assertEqual([message['title'] for message in messages], [
            'Your booking is confirmed', 'Your booking has changed', 'Your booking is cancelled'])
        self.assertIn('Push spa, ', messages[0]['options']['body'])
        self.assertEqual(messages[0]['options']['data']['url'], f'/my/experiences#r{reservation.id}')

    def test_without_a_phone_nothing_waits(self):
        self.assertFalse(self.stranger._hotel_push('Hello', 'There', '/app'))
        self.assertFalse(self._messages())

    def test_only_real_push_services_are_posted_to(self):
        Device = self.env['mail.push.device']
        Device.search([('partner_id', '=', self.guest.id)]).unlink()
        for address in ('http://fcm.googleapis.com/a', 'https://127.0.0.1:8443\\@fcm.googleapis.com/a',
                        'https://127.0.0.1\\.fcm.googleapis.com/a', 'https://user@fcm.googleapis.com/a',
                        'https://fcm.googleapis.com:8443/a', 'https://fcm.googleapis.com.evil.example/a', 'https://['):
            Device.search([('partner_id', '=', self.guest.id)]).unlink()
            Device.create({'partner_id': self.guest.id, 'endpoint': address, 'keys': '{}'})
            self.assertFalse(self.guest._hotel_push('Hello', 'There', '/app'), address)
        Device.create({'partner_id': self.guest.id, 'endpoint': 'https://web.push.apple.com:443/a', 'keys': '{}'})
        self.assertTrue(self.guest._hotel_push('Hello', 'There', '/app'))
        self.assertEqual(self.env['mail.push'].search([]).mail_push_device_id.endpoint,
                         'https://web.push.apple.com:443/a')

    def test_a_dead_phone_is_removed_and_nothing_leaves(self):
        self.assertTrue(self.guest._hotel_push('Hello', 'x' * 900, '/app'))
        self.assertEqual(len(json.loads(self.env['mail.push'].search([]).payload)['options']['body']), 300)
        with patch('odoo.addons.mail.models.mail_push.push_to_end_point', side_effect=DeviceUnreachableError('gone')) as send:
            self.env['mail.push']._push_notification_to_endpoint()
        self.assertEqual(send.call_count, 1)
        self.assertFalse(self.env['mail.push.device'].search([('partner_id', '=', self.guest.id)]))
