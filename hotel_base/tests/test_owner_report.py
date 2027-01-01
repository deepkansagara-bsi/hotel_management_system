from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged

from .test_frontdesk import FrontdeskCommon


class OwnerReportCommon(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = cls.env['hotel.owner.report'].with_user(cls.user)
        cls.arrival = cls._book(cls.r101, 0, 2)
        cls.departure = cls._book(cls.r102, -2, 2, 'checked_in')
        cls.stay = cls._book(cls.r201, -1, 3, 'checked_in')
        cls.block = cls.env['hotel.room.block'].create({
            'room_id': cls.r103.id, 'date_from': cls._at(0, 0), 'date_to': cls._at(2, 0)})
        cls.company.write({'hotel_owner_report_user_ids': [Command.set([cls.user.id])], 'hotel_owner_report_emails': False})
        cls.user.email = 'manager@hotel.test'
        cls.env['res.company'].search([('id', '!=', cls.company.id)]).hotel_owner_report_enabled = False  # a demo hotel sends too

    def setUp(self):
        super().setUp()
        self.env.flush_all()

    @classmethod
    def _backdate(cls, booking, days):
        """The booking was made ``days`` ago."""
        booking.flush_recordset()
        cls.env.cr.execute(
            "UPDATE hotel_booking SET create_date = create_date - %s * interval '1 day' WHERE id = %s", (days, booking.id))
        booking.invalidate_recordset()

    def _horizon(self, days):
        self.env.flush_all()  # the analysis reads the tables, not the records waiting in memory
        return next(h for h in self.report.get_forecast_data()['horizons'] if h['days'] == days)

    def _values(self):
        self.env.flush_all()
        return self.report._for(self.company)._report_values()

    def _cards(self, key='yesterday_cards'):
        return {card['label']: card for card in self._values()[key]}


@tagged('post_install', '-at_install')
class TestOwnerReportFigures(OwnerReportCommon):

    def test_yesterday_and_month_figures(self):
        """Yesterday: rooms 102 and 201 sold at 100 a night, out of 5 rooms."""
        cards = self._cards()
        self.assertEqual(cards['Occupancy']['value'], '40.0%')
        self.assertEqual(cards['Average rate (ADR)']['value'], '$ 100')
        self.assertEqual(cards['RevPAR']['value'], '$ 40')
        self.assertEqual(cards['Room revenue']['value'], '$ 200')
        self.assertEqual(cards['Occupancy']['trends'], [], "Nothing was sold a week or a year ago: no trend to show")
        month = self._cards('month_cards')
        self.assertEqual(month['Room revenue']['hint'], 'before taxes')
        self.assertEqual(month['Occupancy']['hint'], '2 room nights sold' if self.today.day == 2 else '3 room nights sold')

    def test_trend_against_last_week(self):
        week_ago = self._book(self.r104, -8, 1, 'checked_in')  # sold the night of the same weekday a week before yesterday
        self.assertTrue(week_ago)
        occupancy = self._cards()['Occupancy']
        self.assertEqual(occupancy['trends'], [{'text': '+20.0 pts vs last week', 'tone': 'up'}])

    def test_today_and_lost_sections(self):
        today = {card['label']: card for card in self._values()['today_cards']}
        self.assertEqual([today[label]['value'] for label in ('Arrivals today', 'Departures today', 'Rooms out of order')],
                         [1, 1, 1])
        self.assertEqual(today['Rooms out of order']['hint'], '103')
        self.assertEqual(today['Balance to collect']['value'], '$ 0')
        cancelled = self._book(self.r104, 1, 2)
        cancelled.action_cancel()
        cancelled.closed_on = fields.Datetime.now() - timedelta(days=1)
        no_show = self._book(self.r104, -1, 1)
        no_show.action_mark_no_show()
        lost = {card['label']: card for card in self._values()['lost_cards']}
        self.assertEqual((lost['Cancellations']['value'], lost['No-shows']['value']), (1, 1))
        self.assertEqual(lost['Cancellations']['hint'], '2 room nights, $ 200')

    def test_empty_hotel(self):
        company = self.env['res.company'].create({'name': 'Empty Hotel'})
        self.user.write({'company_ids': [Command.link(company.id)], 'company_id': company.id})
        report = self.report.with_context(allowed_company_ids=company.ids)
        self.env.flush_all()
        values = report._for(company)._report_values()
        self.assertEqual({card['value'] for card in values['yesterday_cards'] + values['month_cards']},
                         {'0.0%', '$ 0'})
        self.assertFalse(values['pos'])
        for horizon in report.get_forecast_data()['horizons']:
            self.assertEqual((horizon['nights'], horizon['occupancy'], horizon['available'], horizon['expected']),
                             (0, 0.0, 0, False))
        self.assertIn('Empty Hotel', str(report.render_email()))


@tagged('post_install', '-at_install')
class TestOwnerForecast(OwnerReportCommon):

    def test_on_the_books(self):
        """Rooms 101 (arrival) and 201 (stay) are sold tonight and tomorrow; 103 is blocked for two nights."""
        horizon = self._horizon(30)
        self.assertEqual((horizon['nights'], horizon['revenue'], horizon['available']), (4, 400.0, 5 * 30 - 2))
        self.assertEqual(horizon['occupancy'], round(100 * 4 / 148, 1))
        self.assertEqual(self._horizon(90)['available'], 5 * 90 - 2)

    def test_no_history_is_said_plainly(self):
        horizon = self._horizon(30)
        self.assertEqual((horizon['year'], horizon['month'], horizon['expected']), (False, False, False))
        self.assertEqual(horizon['pickup'], {'nights': 4, 'revenue': 400.0}, "Everything was made this week")

    def test_pickup_and_pace(self):
        self._backdate(self.arrival, 10)
        old = self._book(self.r104, -20, 3, 'checked_in')  # three nights, in the window of four weeks ago
        self._backdate(old, 40)
        horizon = self._horizon(30)
        self.assertEqual(horizon['pickup'], {'nights': 2, 'revenue': 200.0}, "Only the stay was made in the last 7 days")
        self.assertEqual(horizon['month'], {'nights': 3, 'change': round(100 * (4 - 3) / 3, 1)})
        self.assertEqual(horizon['year'], False, "The first booking is only 40 days old")

    def test_cancellation_is_removed_from_the_books_from_its_day(self):
        self._backdate(self.arrival, 10)
        self.arrival.action_cancel()
        self.assertEqual(self._horizon(30)['nights'], 2, "Only the stay is left")
        self.assertEqual(self._horizon(30)['pickup'], {'nights': 0, 'revenue': 0.0},
                         "A week ago the cancelled booking was still on the books: the stay only replaced it")

    def test_days_are_the_hotels_own(self):
        """20:00 UTC is already the next day in India."""
        self.company.partner_id.tz = 'Asia/Kolkata'
        self.arrival.action_cancel()
        self.arrival.closed_on = fields.Datetime.to_datetime('2026-03-10 20:00:00')
        self.env.flush_all()
        rows = self.env['hotel.booking.report'].search([('booking_id', '=', self.arrival.id)])
        self.assertEqual(set(rows.mapped('closed_on')), {fields.Date.to_date('2026-03-11')})

    def test_expected_final_occupancy(self):
        """Every past night was sold twice: one room booked 25 days ahead, one 2 days ahead. Seen from 3, 10 or 21 days
        ahead only the first was there, so each room on the books is expected to double."""
        for back in range(1, 41):
            for room, ahead in ((self.r104, 25), (self.r201, 2)):
                if room == self.r201 and back <= 1:
                    continue  # the stay fixture holds room 201 yesterday
                booking = self._book(room, -back, 1, 'draft')
                booking.state = 'checked_out'
                self._backdate(booking, back + ahead)
        horizon = self._horizon(30)
        self.assertEqual(horizon['expected'], {'occupancy': round(100 * 8 / 148, 1), 'nights': 8})
        self.assertFalse(self._horizon(90)['expected'], "No history for 45 or 75 days ahead")
        self.assertIn('estimate', self.report.get_forecast_data()['method'].lower())
        self.assertIn('Expected final occupancy', str(self.report.render_email()))

    def test_receptionist_has_no_access(self):
        receptionist = self.env['res.users'].create({
            'name': 'Desk', 'login': 'desk_owner_report', 'company_id': self.company.id,
            'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.link(self.env.ref('hotel_base.group_hotel_receptionist').id)],
        })
        report = self.env['hotel.owner.report'].with_user(receptionist)
        for call in (report.get_forecast_data, report.render_email, report.action_send_now):
            with self.assertRaises(AccessError):
                call()
        with self.assertRaises(AccessError):
            self.env['hotel.booking.report'].with_user(receptionist).search([])


@tagged('post_install', '-at_install')
class TestOwnerReportSending(OwnerReportCommon):

    def _smtp(self, **send_email):
        """Mail servers answer for the test: sending is switched off in tests otherwise."""
        self.send_email = MagicMock(**{'return_value': '<id@test>', **send_email})
        return patch.multiple(
            type(self.env['ir.mail_server']), _disable_send=classmethod(lambda cls: False),
            _connect__=lambda *args, **kwargs: MagicMock(), send_email=self.send_email)

    def _mails(self):
        return self.env['mail.mail'].search([('email_to', 'ilike', 'manager@hotel.test')])

    def test_recipients(self):
        self.company.hotel_owner_report_emails = 'Owner <owner@hotel.test>; MANAGER@hotel.test, partner@hotel.test'
        self.assertEqual(
            [address.lower() for address in self.company._hotel_owner_report_recipients()],
            ['"front desk manager" <manager@hotel.test>', 'owner@hotel.test', 'partner@hotel.test'])
        with self.assertRaises(ValidationError):
            self.company.hotel_owner_report_emails = 'not an address'

    def test_sent_once_a_day(self):
        self.company.hotel_owner_report_enabled = True
        self.company.hotel_owner_report_time = 0.0
        with self._smtp():
            for _attempt in range(3):
                self.env['hotel.owner.report']._cron_send_report()
        self.assertEqual(self.send_email.call_count, 1)
        mails = self._mails()
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails.state, 'sent')
        self.assertEqual(self.company.hotel_owner_report_last_date, self.today)
        self.assertIn('Front Desk Test Hotel', mails.subject)
        self.assertTrue(mails.attachment_ids.filtered(lambda attachment: attachment.name.endswith('.pdf')))
        self.assertIn('Yesterday', mails.body_html)
        with self._smtp(), self.assertRaises(UserError, msg="Send now cannot send a second report for the day"):
            self.report.action_send_now()
        self.assertEqual(len(self._mails()), 1)

    def test_next_day_sends_again(self):
        self.company.write({'hotel_owner_report_enabled': True, 'hotel_owner_report_time': 0.0,
                            'hotel_owner_report_last_date': self.today - timedelta(days=1)})
        with self._smtp():
            self.env['hotel.owner.report']._cron_send_report()
        self.assertEqual(len(self._mails()), 1)

    def test_not_before_the_chosen_time(self):
        self.company.write({'hotel_owner_report_enabled': True, 'hotel_owner_report_time': 9.0})
        with patch.object(fields.Datetime, 'context_timestamp', lambda _record, moment: moment.replace(hour=8)):
            self.env['hotel.owner.report']._cron_send_report()
        self.assertFalse(self._mails())
        self.assertFalse(self.company.hotel_owner_report_last_date)

    def test_disabled_or_without_recipients(self):
        self.env['hotel.owner.report']._cron_send_report()
        self.assertFalse(self._mails())
        self.company.hotel_owner_report_user_ids = False
        self.company.write({'hotel_owner_report_enabled': True, 'hotel_owner_report_time': 0.0})
        self.env['hotel.owner.report']._cron_send_report()
        self.assertFalse(self.env['mail.mail'].search([('subject', 'ilike', 'owner report')]))
        with self.assertRaises(UserError):
            self.report.action_send_now()

    def test_send_now_counts_as_the_days_report(self):
        result = self.report.action_send_now()
        self.assertEqual(result['params']['type'], 'warning', "No mail server: a friendly note, no traceback")
        self.assertEqual(self._mails().state, 'outgoing', "Send now queues the mail like any other")
        self.env['ir.mail_server'].create({'name': 'Test server', 'smtp_host': 'localhost'})
        with self._smtp():
            self.company.write({'hotel_owner_report_enabled': True, 'hotel_owner_report_time': 0.0})
            self.env['hotel.owner.report']._cron_send_report()
            with self.assertRaises(UserError):
                self.report.action_send_now()
        self.assertEqual(len(self._mails()), 1)

    def test_failed_delivery_is_tried_again(self):
        self.company.write({'hotel_owner_report_enabled': True, 'hotel_owner_report_time': 0.0})
        with self._smtp(side_effect=OSError('no server')):
            self.env['hotel.owner.report']._cron_send_report()
        self.assertFalse(self.company.hotel_owner_report_last_date, "Not sent: the day is still open")
        with self._smtp():
            self.env['hotel.owner.report']._cron_send_report()
        self.assertEqual(self.company.hotel_owner_report_last_date, self.today)
        self.assertEqual(len(self._mails().filtered(lambda mail: mail.state == 'sent')), 1)

    def test_pdf_and_email_show_the_same_figures(self):
        pdf, _kind = self.env['ir.actions.report']._render_qweb_pdf('hotel_base.action_report_owner', self.company.ids)
        self.assertIn(b'Owner report', pdf)
        email = str(self.report.render_email())
        for text in ('Front Desk Test Hotel', '40.0%', 'Month to date', 'Forecast', 'Expected final occupancy'):
            self.assertIn(text, email)
            self.assertIn(text.encode(), pdf)


@tagged('post_install', '-at_install')
class TestOwnerReportPreview(HttpCase, OwnerReportCommon):

    def test_preview_is_for_managers(self):
        self.authenticate('fd_manager', 'fd_manager')
        response = self.url_open('/hotel/owner_report/preview')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Owner report', response.text)
        self.env['res.users'].create({
            'name': 'Desk', 'login': 'desk_preview', 'password': 'desk_preview', 'company_id': self.company.id,
            'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.link(self.env.ref('hotel_base.group_hotel_receptionist').id)],
        })
        self.authenticate('desk_preview', 'desk_preview')
        self.assertNotEqual(self.url_open('/hotel/owner_report/preview').status_code, 200)
