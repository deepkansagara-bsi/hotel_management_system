from datetime import date, datetime, timedelta
from unittest import skipUnless
from unittest.mock import patch

from psycopg2 import errors

from odoo import SUPERUSER_ID, Command, api, fields
from odoo.exceptions import AccessError, RedirectWarning, UserError, ValidationError
from odoo.sql_db import db_connect
from odoo.tests import HttpCase, TransactionCase, common, new_test_user, tagged
from odoo.tools import mute_logger

from .test_frontdesk import FrontdeskCommon

ALL_DAY = {f'hours_{day}': '00:00-24:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}


@tagged('post_install', '-at_install')
class TestPlaces(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.partner_id.tz = 'Asia/Kolkata'
        cls.massage = cls.env['product.product'].create({
            'name': 'Test massage', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 60, 'taxes_id': [Command.clear()]})
        cls.spa = cls.env['hotel.activity'].create({
            'name': 'Test spa', 'kind': 'spa', 'places': 3, 'max_people': 3, 'minutes': 60, 'interval': 30, 'notice_hours': 2,
            'cancel_hours': 4, 'product_id': cls.massage.id, 'company_id': cls.company.id, **ALL_DAY})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Spa Guest', 'email': 'spa.guest@example.com', 'hotel_id_type': 'passport', 'hotel_id_number': 'S1'})
        cls.walker = cls.env['res.partner'].create({'name': 'No Room'})
        cls.desk = new_test_user(cls.env, 'places_desk', groups='hotel_base.group_hotel_receptionist', company_id=cls.company.id,
                                 company_ids=[Command.set(cls.company.ids)])
        cls.day = cls.spa._hotel_today() + timedelta(days=3)

    def _time(self, label, day=None):
        return next(free['start'] for free in self.spa._hotel_times(day or self.day, 1) if free['label'] == label)

    def _in_house(self):
        booking = self._book(self.r104, 0, 4)
        booking.action_check_in()
        return booking

    def _past(self, partner=False, **values):
        """A booking the desk writes down for an hour ago."""
        return self.env['hotel.reservation'].create({
            'activity_id': self.spa.id, 'partner_id': partner and partner.id,
            'start': fields.Datetime.now() - timedelta(hours=2), **values})

    def test_free_times(self):
        monday = self.day + timedelta(days=(7 - self.day.weekday()) % 7)
        self.spa.write({'hours_monday': '10:00-12:00, 15:00-16:00', 'hours_tuesday': False})
        times = self.spa._hotel_times(monday, 2)
        self.assertEqual([(free['label'], free['left']) for free in times], [('10:00', 3), ('10:30', 3), ('11:00', 3), ('15:00', 3)])
        self.assertEqual(times[0]['start'].strftime('%H:%M'), '04:30', "the hotel's own time zone, stored in UTC")
        self.assertFalse(self.spa._hotel_times(monday + timedelta(days=1), 1), "closed on Tuesdays")
        self.spa.closed_days = f'{monday} to {monday + timedelta(days=1)}'
        self.assertFalse(self.spa._hotel_times(monday, 1))
        self.assertFalse(self.spa._hotel_times(self.day, 4), "more than the largest party")
        self.assertFalse(self.spa._hotel_times(self.spa._hotel_today() - timedelta(days=1), 1), "never the past")
        soon = fields.Datetime.now() + timedelta(hours=2)
        self.assertTrue(all(free['start'] >= soon for free in self.spa._hotel_times(self.spa._hotel_today(), 1)), "minimum notice")
        for wrong in ({'hours_monday': '18:00-9:00'}, {'closed_days': 'Christmas'}):
            with self.assertRaises(ValidationError):
                self.spa.write(wrong)

    def test_places_fill_up(self):
        start = self._time('10:00')
        first = self.spa._hotel_reserve(self.guest, start, 2)
        self.assertEqual(self.spa._hotel_reserve(self.guest, start, 2), first, "a double tap is one booking")
        self.assertEqual({free['label']: free['left'] for free in self.spa._hotel_times(self.day, 1)}['10:30'], 1)
        with self.assertRaises(UserError):
            self.spa._hotel_reserve(self.walker, start, 2)
        with self.assertRaises(UserError):  # the desk neither: written down directly
            self.env['hotel.reservation'].create({'activity_id': self.spa.id, 'guest_name': 'Call', 'start': start, 'people': 2})
        second = self.env['hotel.reservation'].create({'activity_id': self.spa.id, 'guest_name': 'Call', 'start': self._time('12:00')})
        with self.assertRaises(UserError):
            second.write({'start': start, 'people': 2})
        first._hotel_cancel()
        self.spa._hotel_reserve(self.walker, start, 3)

    def test_the_price_goes_on_the_room_once(self):
        booking = self._in_house()
        reservation = self.spa._hotel_reserve(self.guest, self._time('10:00', self.spa._hotel_today() + timedelta(days=1)), 2)
        self.assertEqual((reservation.booking_id, reservation.price_unit, reservation.amount, reservation.payment),
                         (booking, 60, 120, 'room'))
        with self.assertRaises(UserError):
            reservation.action_done()  # not started
        done = self._past(self.guest, people=2)
        self.massage.list_price = 80  # agreed is agreed
        done.action_done()
        done.action_done()
        self.assertEqual((done.payment, done.folio_line_id.price_unit, done.folio_line_id.product_uom_qty), ('bill', 60, 2))
        self.massage.list_price = 60
        lines = booking.folio_id.order_line.filtered(lambda line: line.product_id == self.massage)
        self.assertEqual(lines, done.folio_line_id)
        for refused in (done.action_reopen, done.action_pay_card):
            with self.assertRaises(UserError):
                refused()
        self.assertIn(f'place-{done.id}', [moment['key'] for moment in booking._hotel_moments()])
        self.assertNotIn(lines, booking._hotel_service_lines())
        self.assertEqual([each['count'] for each in booking.guest_services if each['model'] == 'hotel.reservation'], [2])

    def test_a_guest_who_should_have_left_is_still_in_house(self):
        booking = self._in_house()
        booking.sudo().check_out = fields.Datetime.now() - timedelta(days=2)
        self.assertEqual(self._past(self.guest).booking_id, booking)

    def test_without_a_room_it_is_paid_at_the_desk(self):
        Journal = self.env['account.journal']
        Journal._hotel_setup_front_desk_cash()
        reservation = self._past(guest_name='Walk-in Wanda', people=2).with_user(self.desk)
        self.assertEqual((reservation.payment, reservation.amount), ('desk', 120))
        with self.assertRaisesRegex(UserError, "No shift is open"), self.env.cr.savepoint():
            reservation.action_pay_cash()
        self.env['hotel.shift'].with_user(self.desk)._hotel_open(100)
        reservation.action_done()
        reservation.action_pay_cash()
        invoice = reservation.sudo().invoice_id
        self.assertEqual((invoice.amount_total, invoice.state, invoice.partner_id.name, reservation.payment),
                         (120, 'posted', 'Walk-in Wanda', 'paid'))
        self.assertEqual(self.env['hotel.shift'].with_user(self.desk)._hotel_current().expected_cash, 220)
        for again in (reservation.action_pay_cash, reservation.action_pay_card):
            with self.assertRaises(UserError):
                again()

    def test_the_tax_of_the_hotel_wherever_the_guest_lives(self):
        self.walker.country_id = self._tax_at_home(self.massage)
        reservation = self._past(self.walker).with_user(self.desk)
        self.assertEqual(reservation.amount, 66)
        reservation.action_pay_card()
        self.assertEqual(reservation.sudo().invoice_id.amount_total, 66)

    def test_cancel_no_show_and_the_end_of_a_stay(self):
        soon = self.env['hotel.reservation'].create({
            'activity_id': self.spa.id, 'partner_id': self.walker.id, 'start': fields.Datetime.now() + timedelta(hours=3)})
        with self.assertRaises(UserError):
            soon._hotel_cancel()  # 4 hours before at the latest
        with self.assertRaises(UserError):
            soon.action_no_show()
        missed = self._past(self.walker)
        missed.action_no_show()
        self.assertEqual(self.walker.hotel_no_show_count, 1)
        booking = self._book(self.r104, 5, 2)
        planned = self.spa._hotel_reserve(self.guest, self._time('10:00', self.spa._hotel_today() + timedelta(days=5)), 1)
        self.assertEqual(planned.booking_id, booking)
        booking.action_cancel()
        self.assertEqual((planned.state, planned.stay_changed, planned.payment), ('confirmed', True, 'desk'), "flagged, not dropped")
        self.assertIn(f'stay-{planned.id}', self._attention())

    def _attention(self):
        return [item['key'] for item in self.env['hotel.reservation'].with_user(self.desk)._hotel_attention()]

    def _later(self, hours=30, partner=False):
        return self.env['hotel.reservation'].create({
            'activity_id': self.spa.id, 'partner_id': (partner or self.guest).id, 'start': fields.Datetime.now() + timedelta(hours=hours)})

    def test_check_out_waits_for_what_goes_on_the_room(self):
        booking = self._in_house()
        open_one, later = self._past(self.guest), self._later()
        with self.assertRaises(RedirectWarning) as refused, self.env.cr.savepoint():
            booking.action_check_out()
        message, action = refused.exception.args[:2]
        self.assertIn(open_one.display_name, message)
        self.assertIn(later.display_name, message, "the later one is named")
        self.assertEqual(action['res_id'], open_one.id, "where Done and No Show are")
        open_one.action_done()
        bank = self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1)
        booking.action_check_out()  # posts the nights and asks for the money
        booking._hotel_register_payment(booking.amount_guest_due, bank)
        booking.action_check_out()
        self.assertEqual((booking.state, later.state), ('checked_out', 'confirmed'))
        self.assertIn(f'stay-{later.id}', self._attention(), "left early: still wanted?")
        self.assertIn(later.display_name, booking.message_ids[:3].mapped('body').__str__())

    def test_done_and_not_paid_stays_on_the_list(self):
        walk_in = self._past(self.walker)
        walk_in.action_done()
        self.assertIn(f'unpaid-{walk_in.id}', self._attention())

    def test_a_reservation_follows_the_stay(self):
        planned = self._later(24 * 5)
        self.assertFalse(planned.booking_id)
        booking = self._book(self.r104, 4, 3, state='draft')
        booking.action_confirm()
        self.assertEqual((planned.booking_id, planned.payment, planned.stay_changed), (booking, 'room', False), "made later")
        booking.line_ids.write({'check_in': self._at(10, 14), 'check_out': self._at(12, 12)})
        self.assertEqual((planned.booking_id.id, planned.state, planned.stay_changed), (False, 'confirmed', True), "moved away")
        booking.line_ids.write({'check_in': self._at(4, 14), 'check_out': self._at(7, 12)})
        self.assertEqual((planned.booking_id, planned.stay_changed), (booking, False), "moved back")

    def test_money_paid_at_the_desk_goes_back(self):
        self.env['account.journal']._hotel_setup_front_desk_cash()
        Shift = self.env['hotel.shift'].with_user(self.desk)
        shift = Shift._hotel_open(100)
        walk_in = self._later(partner=self.walker).with_user(self.desk)
        walk_in.action_pay_cash()
        with self.assertRaises(UserError):
            walk_in.action_give_back()  # still booked
        walk_in.action_cancel()
        walk_in.action_give_back()
        self.assertEqual((walk_in.payment, shift.expected_cash), ('refunded', 100))
        self.assertEqual(walk_in.sudo().refund_id.payment_state in ('paid', 'in_payment'), True)
        for again in (walk_in.action_give_back, walk_in.action_reopen):
            with self.assertRaises(UserError):
                again()
        # the day close: what the desk took and gave back, each once, with what it was for
        payments = self.env['report.hotel_base.report_night_audit'].with_company(self.company)._get_report_values(
            [], {'audit_date': str(fields.Date.context_today(walk_in.with_context(tz='Asia/Kolkata')))})['payments']
        mine = payments.filtered(lambda payment: payment.hotel_reservation_id == walk_in)
        self.assertEqual(mine.mapped('payment_type'), ['inbound', 'outbound'] if mine[:1].payment_type == 'inbound' else ['outbound', 'inbound'])
        self.assertEqual(mine[0]._hotel_for(), walk_in.display_name)

    def test_one_table_at_a_time_online(self):
        table = self.env['hotel.activity'].create({
            'name': 'Test table', 'kind': 'table', 'places': 20, 'minutes': 90, 'interval': 30, 'company_id': self.company.id, **ALL_DAY})
        times = {free['label']: free['start'] for free in table._hotel_times(self.day, 2)}
        table._hotel_reserve(self.guest, times['19:00'], 2)
        for label, people in (('19:00', 3), ('20:00', 2), ('18:00', 2)):
            with self.assertRaisesRegex(UserError, "You have a table"):
                table._hotel_reserve(self.guest, times[label], people)
        table._hotel_reserve(self.guest, times['21:00'], 2)
        table._hotel_reserve(self.guest, times['19:30'], 2, source='desk')

    def test_every_hotel_has_a_time_zone(self):
        hotel = self.env['res.company'].create({'name': 'New hotel', 'country_id': self.env.ref('base.in').id})
        self.assertEqual(hotel.hotel_tz, 'Asia/Kolkata')
        hotel.partner_id.tz = False
        self.env['res.company']._hotel_setup_tz()
        self.assertEqual(hotel.hotel_tz, 'Asia/Kolkata')
        self.company.with_user(self.user).write({'hotel_tz': 'Europe/Lisbon'})
        self.env['res.company']._hotel_setup_tz()
        self.assertEqual(self.spa.with_user(self.desk)._hotel_tz().zone, 'Europe/Lisbon', "set ones are kept")
        # the desk clerk's own zone is UTC: the hotel's day and hours are its own
        self.company.hotel_tz = 'Pacific/Kiritimati'
        Line = self.env['hotel.booking.line'].with_user(self.desk)
        self.assertEqual(Line._hotel_datetime(date(2027, 1, 2), 14), datetime(2027, 1, 2))
        self.assertEqual(Line._hotel_local_date(datetime(2027, 1, 2, 10)), date(2027, 1, 3))

    def test_a_moved_booking_is_confirmed_again(self):
        reservation = self._later()
        sent = len(reservation.message_ids.filtered('attachment_ids'))
        reservation.write({'start': reservation.start})
        reservation.write({'start': reservation.start + timedelta(hours=1)})
        self.assertEqual(len(reservation.message_ids.filtered('attachment_ids')), sent + 1)

    @mute_logger('odoo.addons.hotel_base.models.hotel_reservation')
    def test_one_reminder_that_fails_does_not_stop_the_others(self):
        broken, fine = self._later(10), self._later(12, self.walker)
        self.env.cr.execute("UPDATE hotel_reservation SET create_date = create_date - interval '2 hours' WHERE id IN %s",
                            ((broken.id, fine.id),))
        self.env.invalidate_all()

        def send(reservations, key):
            if broken in reservations:
                raise ValueError('template')
        with patch.object(self.registry['hotel.reservation'], '_hotel_send', send):
            self.env['hotel.reservation']._cron_remind()
        self.assertEqual((broken.reminder_sent, fine.reminder_sent), (False, True))

    def test_new_booking_starts_on_the_day_looked_at(self):
        data = self.env['hotel.reservation'].with_user(self.desk).get_day_data(str(self.day), self.spa.id)
        self.assertEqual(data['new_start'], fields.Datetime.to_string(self.spa._hotel_times(self.day, 1)[0]['start']))

    def test_one_person(self):
        one = self._later()
        self.assertEqual(one._hotel_party(), '1 person')

    def test_attention_day_screen_and_email(self):
        car = self.env['hotel.activity'].create({'name': 'Test car', 'kind': 'transport', 'places': 1, 'company_id': self.company.id, **ALL_DAY})
        ride = self.env['hotel.reservation'].create({
            'activity_id': car.id, 'partner_id': self.guest.id, 'start': fields.Datetime.now() + timedelta(hours=1), 'pickup': 'Airport'})
        missed = self._past(self.walker)
        keys = [item['key'] for item in self.env['hotel.reservation'].with_user(self.desk)._hotel_attention()]
        self.assertIn(f'driver-{ride.id}', keys)
        self.assertIn(f'visit-{missed.id}', keys)
        ride.staff_id = self.walker
        self.assertNotIn(f'driver-{ride.id}', [item['key'] for item in ride._hotel_attention()])
        data = self.env['hotel.reservation'].with_user(self.desk).get_day_data(False, car.id)
        cards = [card for slot in data['slots'] for card in slot['cards']]
        self.assertIn(data['active'], (car.id,))
        self.assertTrue(all(card['what'] == 'Test car' for card in cards))
        mail = ride.message_ids.filtered(lambda message: message.partner_ids == self.guest)
        self.assertEqual(mail.attachment_ids.mapped('name'), ['booking.ics'])
        self.assertIn('BEGIN:VEVENT', ride._hotel_calendar())

    def test_reminder_once_when_switched_on(self):
        reservation = self.env['hotel.reservation'].create({
            'activity_id': self.spa.id, 'partner_id': self.guest.id, 'start': fields.Datetime.now() + timedelta(hours=10)})
        self.env.cr.execute("UPDATE hotel_reservation SET create_date = create_date - interval '2 hours' WHERE id = %s", (reservation.id,))
        reservation.invalidate_recordset()
        self.company.hotel_msg_reservation_reminder = True
        before = len(reservation.message_ids)
        self.env['hotel.reservation']._cron_remind()
        self.env['hotel.reservation']._cron_remind()
        self.assertEqual((len(reservation.message_ids), reservation.reminder_sent), (before + 1, True))

    def test_rights(self):
        reservation = self._past(self.walker)
        other_hotel = self.env['res.company'].create({'name': 'Other hotel'})
        foreign = self.env['hotel.activity'].create({'name': 'Elsewhere', 'company_id': other_hotel.id})
        self.assertFalse(self.env['hotel.activity'].with_user(self.desk).search([('id', '=', foreign.id)]))
        reservation.with_user(self.desk).note = 'by the window'
        with self.assertRaises(AccessError):
            reservation.with_user(self.desk).unlink()
        with self.assertRaises(AccessError):
            self.spa.with_user(self.desk).places = 9
        staff = new_test_user(self.env, 'places_staff', groups='base.group_user')
        for user in (staff, self.env.ref('base.public_user')):
            with self.assertRaises(AccessError):
                reservation.with_user(user).read(['note'])
        menus = self.env.ref('hotel_base.menu_hotel_guest_services') | self.env.ref('hotel_base.menu_hotel_day_view') \
            | self.env.ref('hotel_base.menu_hotel_reservation')
        for user, seen in ((staff, self.env['ir.ui.menu']), (self.desk, menus)):
            self.assertEqual(menus.filtered(lambda menu: menu.id in menu.with_user(user)._visible_menu_ids()), seen)


@tagged('post_install', '-at_install')
class TestPlacesTour(HttpCase, FrontdeskCommon):

    @skipUnless(common.websocket, "The websocket-client package is needed to run tours")
    def test_cancel_on_the_day_screen_asks_first(self):
        spa = self.env['hotel.activity'].create({'name': 'Tour spa', 'kind': 'spa', 'company_id': self.company.id})
        reservation = self.env['hotel.reservation'].create({
            'activity_id': spa.id, 'guest_name': 'Tour Guest', 'start': fields.Datetime.now() + timedelta(minutes=1)})
        day = spa._hotel_local(reservation.start).date()
        if day != spa._hotel_today():
            self.skipTest("in the last minute of the day the booking falls on tomorrow")
        self.start_tour('/odoo/hotel-day', 'hotel_day_view_tour', login='fd_manager')
        self.assertEqual(reservation.state, 'cancelled')


@tagged('post_install', '-at_install')
class TestPlacesTwoGuests(TransactionCase):
    """Two guests press "Book" at the same second: real transactions, so the data is committed and removed again."""

    @mute_logger('odoo.sql_db')
    def test_one_place_two_guests(self):
        connection = db_connect(self.env.cr.dbname)

        def environment(cursor):
            return api.Environment(cursor, SUPERUSER_ID, {'hotel_no_mail': True, 'tracking_disable': True})
        with connection.cursor() as cursor:
            env = environment(cursor)
            activity_id = env['hotel.activity'].create({'name': 'Last place', 'places': 1, 'notice_hours': 0, **ALL_DAY}).id
            guest_ids = env['res.partner'].create([{'name': 'Race One'}, {'name': 'Race Two'}]).ids
        try:
            with connection.cursor() as first, connection.cursor() as second:
                activity, late = (environment(cursor)['hotel.activity'].browse(activity_id) for cursor in (first, second))
                day = activity._hotel_today() + timedelta(days=2)
                start = activity._hotel_times(day, 1)[10]['start']
                self.assertTrue(late._hotel_times(day, 1), "both see the free time")
                activity._hotel_reserve(activity.env['res.partner'].browse(guest_ids[0]), start, 1)
                second.execute("SET LOCAL lock_timeout = '500ms'")
                with self.assertRaises(errors.LockNotAvailable), second.savepoint():
                    late._hotel_reserve(late.env['res.partner'].browse(guest_ids[1]), start, 1)  # waits for the first
                first.commit()
                # The second transaction still sees the free place: the database stops it, and Odoo starts it again
                with self.assertRaises(errors.SerializationFailure), second.savepoint():
                    late._hotel_reserve(late.env['res.partner'].browse(guest_ids[1]), start, 1)
                second.rollback()
                late.env.invalidate_all()
                with self.assertRaises(UserError):
                    late._hotel_reserve(late.env['res.partner'].browse(guest_ids[1]), start, 1)
                second.rollback()
        finally:
            with connection.cursor() as cursor:
                env = environment(cursor)
                env['hotel.reservation'].search([('activity_id', '=', activity_id)]).unlink()
                env['hotel.activity'].browse(activity_id).unlink()
                env['res.partner'].browse(guest_ids).unlink()
