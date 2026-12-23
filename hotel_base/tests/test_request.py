from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user

from odoo.addons.hotel_base.models.hotel_booking import REQUESTS_PER_HOUR


class TestGuestRequest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Type = cls.env['hotel.request.type']
        cls.towels = cls.Type.create({'name': 'Test towels', 'team': 'housekeeping', 'target_minutes': 15, 'ask_quantity': True})
        cls.call = cls.Type.create({'name': 'Test call', 'ask_time': True, 'rings': True, 'target_minutes': 5})
        cls.taxi = cls.Type.create({'name': 'Test taxi', 'ask_time': True, 'ask_note': True, 'target_minutes': 30})
        cls.car = cls.env['product.product'].create({
            'name': 'Test car', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 40, 'taxes_id': [Command.clear()]})
        cls.pickup = cls.Type.create({'name': 'Test pickup', 'product_id': cls.car.id})
        room_type = cls.env['hotel.room.type'].create({
            'name': 'Request type', 'product_id': cls.env['product.product'].create({
                'name': 'Request night', 'type': 'service', 'hotel_product_type': 'room_night', 'list_price': 100}).id})
        cls.room, cls.other_room = cls.env['hotel.room'].create([
            {'name': 'RQ1', 'room_type_id': room_type.id}, {'name': 'RQ2', 'room_type_id': room_type.id}])
        cls.guest = cls.env['res.partner'].create({'name': 'Request Guest', 'hotel_id_type': 'passport', 'hotel_id_number': 'R1'})
        now = fields.Datetime.now()
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id,
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'room_id': cls.room.id, 'check_in': now - timedelta(hours=3), 'check_out': now + timedelta(days=2)})],
        })
        cls.booking.action_confirm()
        cls.booking.state = 'checked_in'
        cls.desk = new_test_user(cls.env, 'rq_desk', groups='hotel_base.group_hotel_receptionist')
        cls.desk_2 = new_test_user(cls.env, 'rq_desk_2', groups='hotel_base.group_hotel_receptionist')
        cls.stay = cls.booking.with_user(cls.env.ref('base.public_user'))

    def _hotel_time(self, **ahead):
        local = fields.Datetime.context_timestamp(self.booking._hotel_tz(), fields.Datetime.now() + timedelta(**ahead))
        return local.strftime('%Y-%m-%dT%H:%M')

    def test_ask_follow_and_cancel(self):
        request = self.stay._hotel_request_submit(self.towels.id, 3, '  for the pool ', None, None)
        self.assertEqual((request.room_id, request.quantity, request.note, request.source), (self.room, 3, 'for the pool', 'stay'))
        self.assertEqual(request.deadline - request.clock_start, timedelta(minutes=15))
        self.assertEqual(self.stay._hotel_request_submit(self.towels.id, 3, 'for the pool'), request, "a double tap is one request")
        page = self.stay._hotel_request_page()
        self.assertEqual([(each['id'], each['state']) for each in page['requests']], [(request.id, 'new')])
        self.assertIn(self.towels.id, [tile['id'] for tile in page['types']])
        self.assertIn('Test towels ×3', [moment['label'] for moment in page['story']['moments']])
        self.assertFalse(self.stay._hotel_request_page(self.other_room)['requests'], "a room's card shows that room only")

        request.with_user(self.desk).action_accept()
        self.assertIn('on the way', self.stay._hotel_request_page()['requests'][0]['status'])
        with self.assertRaises(UserError):
            request.with_user(self.desk_2).action_accept()
        with self.assertRaises(UserError):
            self.stay._hotel_request_cancel(request.id)
        request.with_user(self.desk).action_release()
        self.stay._hotel_request_cancel(request.id)
        self.assertEqual(request.state, 'cancelled')

    def test_refused(self):
        with self.assertRaisesRegex(UserError, 'not offered'):
            self.stay._hotel_request_submit(-1)
        with self.assertRaises(UserError):
            self.stay._hotel_request_submit(self.taxi.id, wanted_at=self._hotel_time(hours=1))  # where to?
        for wanted_at in (None, 'soon', '2020-01-01T10:00', self._hotel_time(days=9)):
            with self.assertRaises(UserError):
                self.stay._hotel_request_submit(self.call.id, wanted_at=wanted_at)
        for number in range(REQUESTS_PER_HOUR):
            self.stay._hotel_request_submit(self.towels.id, note=str(number))
        with self.assertRaisesRegex(UserError, 'one hour'):
            self.stay._hotel_request_submit(self.towels.id, note='one more')
        self.assertTrue(self.booking._hotel_request_submit(self.towels.id, note='by phone', source='desk'))
        self.guest.hotel_is_blacklisted = True
        self.assertFalse(self.stay._hotel_request_page()['types'])
        with self.assertRaisesRegex(UserError, 'call the front desk'):
            self.stay._hotel_request_submit(self.towels.id)
        self.guest.hotel_is_blacklisted = False
        self.booking.state = 'checked_out'
        with self.assertRaisesRegex(UserError, 'check-in to check-out'):
            self.stay._hotel_request_submit(self.towels.id)

    def test_clock_of_chosen_time(self):
        call = self.stay._hotel_request_submit(self.call.id, wanted_at=self._hotel_time(hours=5))
        self.assertEqual((call.clock_start, call.deadline), (call.wanted_at, call.wanted_at + timedelta(minutes=5)), "calls ring at the time")
        taxi = self.stay._hotel_request_submit(self.taxi.id, note='Airport', wanted_at=self._hotel_time(hours=5))
        self.assertEqual((taxi.clock_start, taxi.deadline), (taxi.wanted_at - timedelta(minutes=30), taxi.wanted_at), "a taxi is there at the time")
        self.assertEqual([each['id'] for each in self.env['hotel.request'].with_user(self.desk).get_calls()['calls'] if each['id'] == call.id], [call.id])
        call.action_snooze()
        self.assertLess(call.wanted_at, fields.Datetime.now() + timedelta(minutes=6))

    def test_charge_once_at_the_price_shown(self):
        tile = next(tile for tile in self.stay._hotel_request_page()['types'] if tile['id'] == self.pickup.id)
        self.assertIn('40', tile['prices'][0])
        request = self.stay._hotel_request_submit(self.pickup.id)
        self.car.list_price = 90
        request.with_user(self.desk).action_done()
        request.with_user(self.desk).action_done()
        charge = self.booking.folio_id.order_line.filtered(lambda line: line.product_id == self.car)
        self.assertEqual((len(charge), charge.price_unit), (1, 40))
        with self.assertRaises(UserError):
            request.action_reopen()
        free = self.stay._hotel_request_submit(self.towels.id)
        free.action_done()
        free.action_reopen()
        self.assertEqual((free.state, free.done_on), ('accepted', False))

    def test_late_is_told_once(self):
        self.env['hotel.request'].search([]).escalated = True  # the demo hotel has late requests of its own
        request = self.stay._hotel_request_submit(self.towels.id)
        Request, Frontdesk = self.env['hotel.request'], type(self.env['hotel.frontdesk'])
        with patch.object(Frontdesk, '_hotel_live') as live:
            Request._cron_overdue()
            live.assert_not_called()
            request.deadline = fields.Datetime.now() - timedelta(minutes=1)
            Request._cron_overdue()
            Request._cron_overdue()
            live.assert_called_once()
        attention = [each for each in Request.with_user(self.desk)._hotel_attention() if each['res_id'] == request.id]
        self.assertEqual(attention[0]['tone'], 'danger')
        self.assertIn('reminded', self.stay._hotel_request_page()['requests'][0]['status'])

    def test_room_move_and_check_out(self):
        towels = self.stay._hotel_request_submit(self.towels.id)
        call = self.stay._hotel_request_submit(self.call.id, wanted_at=self._hotel_time(hours=5))
        taxi = self.stay._hotel_request_submit(self.taxi.id, note='Airport', wanted_at=self._hotel_time(hours=5))
        self.booking.line_ids.room_id = self.other_room
        self.assertEqual((towels | call | taxi).room_id, self.other_room)
        self.booking._hotel_after_checkout()
        self.assertEqual([towels.state, call.state, taxi.state], ['cancelled', 'cancelled', 'new'])

    def test_access(self):
        request = self.stay._hotel_request_submit(self.towels.id)
        with self.assertRaises(AccessError):
            request.with_user(self.env.ref('base.public_user')).read(['note'])
        portal = new_test_user(self.env, 'rq_portal', groups='base.group_portal')
        with self.assertRaises(AccessError):
            request.with_user(portal).read(['note'])
        with self.assertRaises(AccessError):
            self.towels.with_user(self.desk).name = 'Changed'
        staff = new_test_user(self.env, 'rq_staff', groups='base.group_user')
        self.assertEqual(self.env['hotel.request'].with_user(staff)._hotel_attention(), [])
