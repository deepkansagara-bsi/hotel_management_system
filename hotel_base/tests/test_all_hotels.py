from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .test_frontdesk import FrontdeskCommon


class TwoHotelsCommon(FrontdeskCommon):
    """The test hotel and a second one in euros, with one room booked tonight."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.euro = cls.env.ref('base.EUR') if cls.company.currency_id != cls.env.ref('base.EUR') else cls.env.ref('base.USD')
        cls.euro.active = True
        cls.env['res.currency.rate'].search([('currency_id', 'in', (cls.euro | cls.company.currency_id).ids)]).unlink()
        cls.env['res.currency.rate'].create({
            'currency_id': cls.euro.id, 'company_id': False, 'name': '2020-01-01', 'rate': 0.5})
        cls.second = cls.env['res.company'].create({'name': 'Second Test Hotel', 'currency_id': cls.euro.id})
        cls.second.partner_id.tz = 'Europe/Lisbon'
        kind = cls.env['hotel.room.type'].with_company(cls.second).create(
            {'name': 'Second Room', 'company_id': cls.second.id})
        kind.product_id.write({'list_price': 80, 'taxes_id': [Command.clear()]})
        cls.other_room, cls.other_free = cls.env['hotel.room'].create(
            [{'name': name, 'room_type_id': kind.id} for name in ('901', '902')])
        cls.user.company_ids = [Command.link(cls.second.id)]
        cls.here = cls._book(cls.r101, -1, 3, 'checked_in')
        cls.there = cls._book_second(cls.other_room, -1, 3)

    @classmethod
    def _book_second(cls, room, day, nights, check_in=True):
        env = cls.env(context={**cls.env.context, 'allowed_company_ids': cls.second.ids, 'tz': 'Europe/Lisbon'})
        Line, today = env['hotel.booking.line'], fields.Date.context_today(env['hotel.booking'])
        booking = env['hotel.booking'].create({'partner_id': cls.guest.id, 'line_ids': [Command.create({
            'room_type_id': room.room_type_id.id, 'room_id': room.id,
            'check_in': Line._hotel_datetime(today + timedelta(days=day), 14),
            'check_out': Line._hotel_datetime(today + timedelta(days=day + nights), 12)})]})
        booking.action_confirm()
        if check_in:
            booking.action_check_in()
        return booking.with_env(cls.env)

    def _as_manager(self, model):
        return self.env[model].with_user(self.user).with_context(allowed_company_ids=self.company.ids)


@tagged('post_install', '-at_install')
class TestAllHotels(TwoHotelsCommon):

    def _hotels(self):
        self.env.flush_all()
        data = self._as_manager('hotel.owner.report').get_hotels_data()
        return data, {hotel['id']: hotel for hotel in data['hotels']}

    def test_hotels_side_by_side_and_total(self):
        data, hotels = self._hotels()
        here, there = hotels[self.company.id], hotels[self.second.id]
        # only the current company is active in the switcher: the other hotel is listed all the same
        self.assertEqual((there['tonight']['nights'], there['available'], there['in_house']), (1, 2, 1))
        self.assertEqual((here['tonight']['nights'], here['in_house']), (1, 1))
        self.assertEqual(there['tonight']['revenue'], 80)
        self.assertEqual(data['currency_id'], self.company.currency_id.id)
        total = data['total']
        self.assertAlmostEqual(total['revenue'], sum(
            hotel['tonight']['revenue'] * (2 if hotel['currency_id'] == self.euro.id else 1) for hotel in data['hotels']),
            msg="80 at a rate of 0.5 counts as 160")
        self.assertEqual(total['sold'], sum(hotel['tonight']['nights'] for hotel in data['hotels']))
        self.assertEqual(total['available'], sum(hotel['available'] for hotel in data['hotels']))
        self.assertTrue(data['converted'])
        self.assertFalse(data['no_rate'])

    def test_missing_rate_is_said(self):
        self.env['res.currency.rate'].search([('currency_id', '=', self.euro.id)]).unlink()
        self.assertEqual(self._hotels()[0]['no_rate'], [self.euro.name])

    def test_only_the_users_hotels_and_only_managers(self):
        self.user.company_ids = [Command.unlink(self.second.id)]
        self.assertNotIn(self.second.id, self._hotels()[1])
        desk = new_test_user(self.env, login='one_desk', groups='hotel_base.group_hotel_receptionist')
        with self.assertRaises(AccessError):
            self.env['hotel.owner.report'].with_user(desk).get_hotels_data()

    def test_work_screens_show_one_hotel(self):
        """Both companies active in the switcher: the desk still works in the current one."""
        self.env.flush_all()
        Desk = self.env['hotel.frontdesk'].with_user(self.user).with_context(
            allowed_company_ids=[self.company.id, self.second.id])
        data = Desk.get_dashboard_data()
        self.assertNotIn(self.there.id, data['bookings'])
        self.assertIn(self.here.id, data['bookings'])
        rooms = {room['id'] for floor in data['floors'] for room in floor['rooms']}
        self.assertFalse(rooms & {self.other_room.id, self.other_free.id})
        today = fields.Date.context_today(Desk)
        chart = Desk.get_tape_chart_data(fields.Date.to_string(today), 7)
        self.assertNotIn(self.other_room.id, [room['id'] for group in chart['groups'] for room in group['rooms']])
        options = Desk.get_walkin_options(
            fields.Datetime.to_string(self._at(10, 14)), fields.Datetime.to_string(self._at(11, 12)))
        self.assertNotIn(self.other_room.room_type_id.id, [kind['id'] for kind in options['room_types']])
        self.assertEqual(options['currency_id'], self.company.currency_id.id)
        self.assertNotIn(self.there.id, self.env['hotel.frontdesk']._movements(today)[today][14]['arrivals'])
        context = {'allowed_company_ids': [self.company.id, self.second.id]}
        calendar = self.env['hotel.stay.rule'].with_user(self.user).with_context(context).get_rate_calendar(
            fields.Date.to_string(today), 2)
        self.assertNotIn(self.other_room.room_type_id.id, [row['id'] for row in calendar['rows']])
        in_house = self.env['hotel.request'].with_user(self.user).with_context(context).get_rooms_in_house()
        self.assertEqual({row['booking_id'] for row in in_house} & {self.here.id, self.there.id}, {self.here.id})

    def test_owner_report_of_the_system_user_counts_its_hotel_only(self):
        self.env.flush_all()
        Report = self.env['hotel.owner.report'].with_user(self.env.ref('base.user_root'))
        values = Report._for(self.second)._report_values()
        in_house = values['today_cards'][0]['hint']
        self.assertEqual(in_house, '1 guests in house now')

    def test_ask_compares_the_hotels(self):
        ask = self.env['hotel.assistant'].with_user(self.user).with_company(self.company)
        card = ask.ask('compare all hotels')
        self.assertEqual(card['action']['tag'], 'hotel_all_hotels')
        self.assertIn('Second Test Hotel', str(card['figures']))


@tagged('post_install', '-at_install')
class TestHotelJobs(TwoHotelsCommon):
    """Scheduled jobs run as the system user, for every hotel."""

    def _run(self):
        self.env['hotel.booking'].with_user(self.env.ref('base.user_root'))._cron_night_audit()
        self.env.invalidate_all()

    def _yesterday(self, company):
        return fields.Date.context_today(self.env['hotel.owner.report']._for(company)) - timedelta(days=1)

    def _nights(self, booking):
        return len(booking.folio_id.order_line.filtered('hotel_booking_line_id'))

    def test_night_audit_closes_every_hotel_once(self):
        missed = self._book_second(self.other_free, -1, 2, check_in=False)
        (self.company | self.second).hotel_last_audit_date = False
        self._run()
        self.assertEqual(self.company.hotel_last_audit_date, self._yesterday(self.company))
        self.assertEqual(self.second.hotel_last_audit_date, self._yesterday(self.second))
        self.assertEqual(missed.state, 'no_show')
        posted = self._nights(self.here), self._nights(self.there)
        self.assertEqual(posted, (1, 1), "Each hotel posted last night")
        self._run()
        self.assertEqual((self._nights(self.here), self._nights(self.there)), posted)

    def test_one_failing_hotel_does_not_stop_the_others(self):
        (self.company | self.second).hotel_last_audit_date = False
        Booking = type(self.env['hotel.booking'])
        audit = Booking._hotel_night_audit
        broken = self.company

        def failing(records, audit_date=None):
            audit(records, audit_date)
            if records.env.company == broken:
                raise ValueError('broken on purpose')

        told = []
        live = type(self.env['hotel.frontdesk'])._hotel_live
        def note(records, kind, title, *args, **kwargs):
            if kind == 'job_failed':
                told.append((records.env.company, kwargs['group']))
            return live(records, kind, title, *args, **kwargs)

        with patch.object(Booking, '_hotel_night_audit', failing), \
                patch.object(type(self.env['hotel.frontdesk']), '_hotel_live', note), \
                mute_logger('odoo.addons.hotel_base.models.hotel_owner_report'):
            self._run()
        self.assertFalse(self.company.hotel_last_audit_date, "Its work is undone, the next run tries again")
        self.assertEqual(self._nights(self.here), 0)
        self.assertEqual(self.second.hotel_last_audit_date, self._yesterday(self.second))
        self.assertEqual(told, [(self.company, 'hotel_base.group_hotel_manager')])

    def test_hourly_job_marks_day_use_no_shows_in_every_hotel(self):
        """Each hotel after its own grace minutes."""
        self.company.hotel_dayuse_grace_minutes = 60
        self.second.hotel_dayuse_grace_minutes = 600
        bookings = self._book(self.r102, 1, 1, 'confirmed') | self._book_second(self.other_free, 1, 1, check_in=False)
        # two hours late, as day-use stays
        arrived = fields.Datetime.now() - timedelta(hours=2)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE hotel_booking_line SET stay_type = 'day_use' WHERE booking_id IN %s", [tuple(bookings.ids)])
        self.env.cr.execute("UPDATE hotel_booking SET check_in = %s WHERE id IN %s", [arrived, tuple(bookings.ids)])
        self.env.invalidate_all()
        system = self.env['hotel.booking'].with_user(self.env.ref('base.user_root'))
        system._cron_hourly()
        self.env.invalidate_all()
        self.assertEqual(bookings.mapped('state'), ['no_show', 'confirmed'])
        self.second.hotel_dayuse_grace_minutes = 60
        system._cron_hourly()
        self.env.invalidate_all()
        self.assertEqual(bookings.mapped('state'), ['no_show', 'no_show'])

    def test_prearrival_message_for_every_hotel_once(self):
        self.guest.email = 'guest@example.com'
        (self.company | self.second).write({'hotel_msg_prearrival': True, 'hotel_online_checkin_days': 3})
        bookings = self._book(self.r102, 1, 1) | self._book_second(self.other_free, 1, 1, check_in=False)
        template = self.env.ref('hotel_base.mail_template_hotel_prearrival')
        bookings.sent_template_ids = False
        system = self.env['hotel.booking'].with_user(self.env.ref('base.user_root'))
        before = [len(booking.message_ids) for booking in bookings]
        for _run in range(2):
            system._cron_hourly()
            self.env.invalidate_all()
        for booking, messages in zip(bookings, before):
            self.assertIn(template, booking.sent_template_ids)
            self.assertEqual(len(booking.message_ids), messages + 1, booking.company_id.name)

    def test_manual_audit_closes_the_current_hotel(self):
        self.second.hotel_last_audit_date = False
        self.env['hotel.booking'].with_user(self.user).with_context(
            allowed_company_ids=[self.company.id, self.second.id]).action_run_night_audit()
        self.assertEqual(self.company.hotel_last_audit_date, self.today)
        self.assertFalse(self.second.hotel_last_audit_date)
