import json
from datetime import timedelta
from unittest.mock import patch

import requests

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.hotel_base.models.hotel_channel_adapter import ical_to_payloads, parse_ical


class ChannelCommon:

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({'hotel_checkin_time': 14.0, 'hotel_checkout_time': 12.0, 'hotel_cancel_policy_id': False})
        cls.today = fields.Date.context_today(cls.env['hotel.booking'])
        product = cls.env['product.product'].create({
            'name': 'Channel Test Night', 'type': 'service', 'hotel_product_type': 'room_night',
            'list_price': 100, 'taxes_id': [Command.clear()],
        })
        cls.room_type = cls.env['hotel.room.type'].create({
            'name': 'Channel Test Deluxe', 'code': 'CTD', 'product_id': product.id, 'max_adults': 2})
        cls.room_1, cls.room_2 = cls.env['hotel.room'].create([
            {'name': 'C101', 'room_type_id': cls.room_type.id}, {'name': 'C102', 'room_type_id': cls.room_type.id}])
        cls.channel = cls.env['hotel.channel'].create({
            'name': 'Test Site', 'site': 'booking_com', 'commission_percent': 15,
            'room_line_ids': [Command.create({'room_type_id': cls.room_type.id, 'site_room_code': 'SITE-DLX'})],
        })
        cls.channel.action_go_live()
        cls.guest = cls.env['res.partner'].create({'name': 'Walk-in Guest', 'hotel_id_number': 'X1'})

    def _day(self, offset):
        return (self.today + timedelta(days=offset)).isoformat()

    def _payload(self, ref='R1', start=10, nights=2, **values):
        return {'ref': ref, 'room_type': 'SITE-DLX', 'check_in': self._day(start), 'check_out': self._day(start + nights),
                'adults': 2, 'guest': {'name': 'Asha Rao', 'email': 'asha.channel@example.com'}, **values}

    def _last_log(self):
        return self.env['hotel.channel.log'].search([('channel_id', '=', self.channel.id)], limit=1)

    def _book_directly(self, room, start=10, nights=2):
        Line = self.env['hotel.booking.line']
        booking = self.env['hotel.booking'].create({'partner_id': self.guest.id, 'line_ids': [Command.create({
            'room_type_id': self.room_type.id, 'room_id': room.id,
            'check_in': Line._hotel_datetime(self.today + timedelta(days=start), 14.0),
            'check_out': Line._hotel_datetime(self.today + timedelta(days=start + nights), 12.0),
        })]})
        booking.action_confirm()
        return booking


class TestChannel(ChannelCommon, TransactionCase):

    def test_import_is_idempotent_and_applies_changes(self):
        result, = self.channel._hotel_import([self._payload(amount=250)], 'api')
        self.assertEqual(result['result'], 'applied')
        reservation = self.channel.reservation_ids
        booking = reservation.booking_id
        self.assertEqual((booking.state, booking.source, booking.channel_id, booking.channel_ref),
                         ('confirmed', 'ota', self.channel, 'R1'))
        self.assertTrue(booking.line_ids.room_id, "A free room is assigned")
        self.assertEqual(booking.line_ids.price_total, 250, "The site's price is kept")
        self.assertEqual(booking.partner_id.email, 'asha.channel@example.com')

        again, = self.channel._hotel_import([self._payload(amount=250)], 'api')
        self.assertEqual(again['result'], 'unchanged')
        self.assertEqual(len(self.channel.reservation_ids), 1)
        self.assertEqual(self.env['hotel.booking'].search_count([('channel_id', '=', self.channel.id)]), 1)

        moved, = self.channel._hotel_import([self._payload(start=12, nights=3, amount=375)], 'api')
        self.assertEqual((moved['result'], moved['booking']), ('modified', booking.name))
        self.assertEqual((booking.nights, booking.line_ids.price_total), (3, 375))
        self.assertEqual(fields.Datetime.context_timestamp(booking, booking.check_in).date().isoformat(), self._day(12))
        self.assertEqual(self.channel.booking_count, 1)
        self.assertEqual((self.channel.revenue, self.channel.commission_amount, self.channel.revenue_net), (375, 56.25, 318.75))
        self.assertEqual(self._last_log().summary, "1 changed")

    def test_cancellation(self):
        self.channel._hotel_import([self._payload()], 'api')
        booking = self.channel.reservation_ids.booking_id
        result, = self.channel._hotel_import([{'ref': 'R1', 'status': 'cancelled'}], 'api')
        self.assertEqual(result['result'], 'cancelled')
        self.assertEqual(booking.state, 'cancelled')
        self.assertFalse(booking.folio_id.order_line, "The site charges its own cancellation terms")
        again, = self.channel._hotel_import([{'ref': 'R1', 'status': 'cancelled'}], 'api')
        self.assertEqual(again['result'], 'unchanged')

    def test_overbooking_is_flagged_never_dropped(self):
        direct = self._book_directly(self.room_1) | self._book_directly(self.room_2)
        result, = self.channel._hotel_import([self._payload()], 'api')
        self.assertEqual(result['result'], 'overbooked')
        reservation = self.channel.reservation_ids
        self.assertFalse(reservation.booking_id)
        self.assertIn('Only 0 of the 1 Channel Test Deluxe rooms', reservation.message)
        self.assertEqual(reservation.activity_ids.user_id, self.channel.user_id, "The responsible gets a to-do")
        self.assertEqual((self.channel.overbooked_count, self._last_log().state), (1, 'warning'))
        kpis = {kpi['key']: kpi for kpi in self.env['hotel.frontdesk'].get_dashboard_data()['kpis']}
        self.assertIn(reservation.id, kpis['overbooked']['ids'], "The front desk sees it on its dashboard")

        direct[0].action_cancel()
        reservation.action_apply()
        self.assertEqual(reservation.state, 'applied')
        self.assertEqual(reservation.booking_id.line_ids.room_id, self.room_1)
        self.assertFalse(reservation.activity_ids, "The to-do is done once placed")

    def test_change_that_does_not_fit_keeps_the_booking(self):
        self.channel._hotel_import([self._payload()], 'api')
        booking = self.channel.reservation_ids.booking_id
        self._book_directly(self.room_1, start=20) | self._book_directly(self.room_2, start=20)
        result, = self.channel._hotel_import([self._payload(start=20)], 'api')
        self.assertEqual(result['result'], 'overbooked')
        self.assertEqual(fields.Datetime.context_timestamp(booking, booking.check_in).date().isoformat(), self._day(10))
        self.assertTrue(booking.channel_overbooked)

    def test_bad_data_is_reported(self):
        results = self.channel._hotel_import([
            {'room_type': 'SITE-DLX'}, self._payload(ref='R2', room_type='NOPE'), self._payload(ref='R3', nights=0), 'text',
        ], 'api')
        self.assertEqual([result['result'] for result in results], ['error'] * 4)
        self.assertFalse(self.channel.reservation_ids)
        self.assertEqual(self._last_log().state, 'error')

    def test_hold_back_allotment_and_pause(self):
        nights = self.channel._hotel_nights(self.today + timedelta(days=10), 3)
        key = (self.room_type.id, nights[0])
        self._book_directly(self.room_1, start=10, nights=1)
        self.assertEqual(self.channel._hotel_availability(nights)[key], 1)
        line = self.channel.room_line_ids
        line.write({'rule': 'hold_back', 'rule_rooms': 1})
        self.assertEqual(self.channel._hotel_availability(nights)[key], 0)
        self.assertEqual(self.channel._hotel_availability(nights)[self.room_type.id, nights[1]], 1)
        line.write({'rule': 'allotment', 'rule_rooms': 1})
        self.channel._hotel_import([self._payload(start=11, nights=1)], 'api')
        self.assertEqual(self.channel._hotel_availability(nights)[self.room_type.id, nights[1]], 0, "Allotment used up")
        self.assertEqual(self.channel._hotel_availability(nights)[self.room_type.id, nights[2]], 1)
        self.channel.action_pause()
        self.assertFalse(any(self.channel._hotel_availability(nights).values()))
        ari = self.channel._hotel_ari(nights[0], 3)
        self.assertEqual(ari['room_types'][0]['code'], 'SITE-DLX')
        self.assertEqual(ari['room_types'][0]['days'][0]['rate'], 100)

    def test_ical_out_and_in(self):
        self._book_directly(self.room_1, start=3, nights=2)
        text = self.channel._hotel_ical(room=self.room_1)
        start, end = (self.today + timedelta(days=3)), (self.today + timedelta(days=5))
        self.assertIn(f'DTSTART;VALUE=DATE:{start:%Y%m%d}\r\nDTEND;VALUE=DATE:{end:%Y%m%d}', text)
        self.assertNotIn('Walk-in Guest', text, "No guest names leave the hotel")
        self.assertEqual(len(parse_ical(self.channel._hotel_ical(room_type=self.room_type))), 0, "One room still free")

        feed = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:abc@site\r\nDTSTART;VALUE=DATE:%s\r\nDTEND;VALUE=DATE:%s\r\n"
                "SUMMARY:Reserved\r\nDESCRIPTION:Reservation URL: https://example.com/r/\r\n abc\r\nEND:VEVENT\r\n"
                "BEGIN:VEVENT\r\nUID:blk@site\r\nDTSTART;VALUE=DATE:%s\r\nDTEND;VALUE=DATE:%s\r\nSUMMARY:Airbnb (Not available)\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n") % (
            self._day(30).replace('-', ''), self._day(32).replace('-', ''), self._day(40).replace('-', ''), self._day(41).replace('-', ''))
        line = self.channel.room_line_ids
        line.ical_url = 'https://example.com/calendar.ics'
        payloads = ical_to_payloads(feed, line)
        self.assertEqual([(p['ref'], p['check_in']) for p in payloads], [('abc@site', self._day(30))])
        self.assertTrue(payloads[0]['note'].endswith('/r/abc'), "Folded lines are joined")

        class Response:
            def __init__(self, text):
                self.text = text

            def raise_for_status(self):
                pass
        with patch('odoo.addons.hotel_base.models.hotel_channel_adapter.requests.get', return_value=Response(feed)):
            self.channel._hotel_sync()
        reservation = self.channel.reservation_ids
        self.assertEqual((reservation.state, reservation.method, reservation.booking_id.nights), ('applied', 'ical', 2))
        empty = "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
        with patch('odoo.addons.hotel_base.models.hotel_channel_adapter.requests.get', return_value=Response(empty)):
            self.channel._hotel_sync()
        self.assertEqual((reservation.state, reservation.booking_id.state), ('cancelled', 'cancelled'),
                         "A reservation gone from the site's calendar is cancelled")
        with patch('odoo.addons.hotel_base.models.hotel_channel_adapter.requests.get', side_effect=OSError("timed out")):
            self.channel._hotel_sync()
        self.assertEqual(self.channel.last_error, "Sync failed: timed out")

    def test_sync_button_queues_and_slow_site_is_an_error(self):
        self.channel.room_line_ids.ical_url = 'http://slow.example.com/x.ics'
        with patch('odoo.addons.hotel_base.models.hotel_channel_adapter.requests.get') as get:
            action = self.channel.action_sync()
        self.assertFalse(get.called, "The click never waits for the site: the cron does the network calls")
        self.assertEqual(action['params']['type'], 'info')
        with patch('odoo.addons.hotel_base.models.hotel_channel_adapter.requests.get',
                   side_effect=requests.Timeout()) as get:
            self.channel._hotel_sync()
        self.assertEqual(get.call_args.kwargs['timeout'], 5, "A short timeout per feed")
        self.assertIn("did not answer within 5 seconds", self.channel.last_error)

    def test_past_reservation_is_refused(self):
        result, = self.channel._hotel_import([self._payload('OLD', start=-400, nights=2)], 'api')
        self.assertEqual(result['result'], 'error')
        self.assertIn("in the past", result['message'])
        self.assertFalse(self.channel.reservation_ids.booking_id)

    def test_access(self):
        receptionist = new_test_user(self.env, 'channel_desk', groups='hotel_base.group_hotel_receptionist')
        channel = self.channel.with_user(receptionist)
        self.assertEqual(channel.name, 'Test Site')
        with self.assertRaises(AccessError):
            channel.commission_percent = 1
        with self.assertRaises(AccessError):
            channel.read(['api_token'])
        reservation = self.env['hotel.channel.reservation'].with_user(receptionist).create({
            'channel_id': self.channel.id, 'external_ref': 'PHONE-1', 'room_type_id': self.room_type.id,
            'check_in': self.today + timedelta(days=5), 'check_out': self.today + timedelta(days=6), 'guest_name': 'By Phone',
        })
        reservation.action_apply()
        self.assertEqual((reservation.state, reservation.booking_id.state), ('applied', 'confirmed'))
        self.assertEqual(self._last_log().method, 'manual')


@tagged('post_install', '-at_install')
class TestChannelHttp(ChannelCommon, HttpCase):

    def _post(self, key, body):
        return self.url_open('/hotel/channel/reservations', data=body if isinstance(body, str) else json.dumps(body),
                             headers={'Content-Type': 'application/json', **({'Authorization': f'Bearer {key}'} if key else {})})

    def test_feed_tokens(self):
        token = self.channel.feed_token
        response = self.url_open(f'/hotel/channel/{token}/ari.json?days=5')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['room_types'][0]['days']), 5)
        self.assertEqual(self.url_open(f'/hotel/channel/{"x" * 43}/ari.json').status_code, 404)
        calendar = self.url_open(f'/hotel/channel/{token}/room/{self.room_1.id}.ics')
        self.assertEqual((calendar.status_code, calendar.headers['Content-Type']), (200, 'text/calendar; charset=utf-8'))
        self.assertEqual(self.url_open(f'/hotel/channel/{token}/room/{self.room_1.id + 10 ** 6}.ics').status_code, 404)
        self.channel.action_renew_feed_token()
        self.assertEqual(self.url_open(f'/hotel/channel/{token}/ari.json').status_code, 404, "A renewed address replaces the old")

    def test_ari_days_are_validated(self):
        token = self.channel.feed_token
        for days in ('-5', '0', 'abc'):
            self.assertEqual(self.url_open(f'/hotel/channel/{token}/ari.json?days={days}').status_code, 400, days)
        self.assertEqual(self.url_open(f'/hotel/channel/{token}/ari.json?days=3').status_code, 200)

    def test_reservation_api_key(self):
        body = {'reservations': [self._payload(ref='API-1')]}
        self.assertEqual(self._post(None, body).status_code, 401)
        self.assertEqual(self._post(self.channel.feed_token, body).status_code, 401, "The feed key cannot write")
        self.assertEqual(self._post(self.channel.api_token, '{oops').status_code, 400)
        response = self._post(self.channel.api_token, body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['results'][0]['result'], 'applied')
        self.assertEqual(self._post(self.channel.api_token, body).json()['results'][0]['result'], 'unchanged')
        self.assertEqual(self.channel.reservation_ids.booking_id.state, 'confirmed')
