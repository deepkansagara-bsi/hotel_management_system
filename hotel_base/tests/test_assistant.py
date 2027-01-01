from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from ..tools.words import closest, meaning, period, understood
from .test_frontdesk import FrontdeskCommon


@tagged('post_install', '-at_install')
class TestAssistant(FrontdeskCommon):
    """"Ask the hotel" of the staff: the words, the figures, who may see them and the questions it has to learn."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.arrival = cls._book(cls.r101, 0, 2)
        cls.departure = cls._book(cls.r102, -2, 2, 'checked_in')
        cls.stay = cls._book(cls.r201, -1, 3, 'checked_in')
        cls.desk_user = cls.env['res.users'].create({
            'name': 'Desk Clerk', 'login': 'fd_clerk', 'tz': 'UTC',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.link(cls.env.ref('hotel_base.group_hotel_receptionist').id)],
        })

    def _ask(self, text, user=None):
        return self.env['hotel.assistant'].with_user(user or self.user).with_company(self.company).ask(text)

    def test_words_and_days(self):
        vocabulary = {'revenue', 'arrival', 'week', 'tomorrow'}
        self.assertEqual(understood('Revnue of the arrivals tomorow', vocabulary), ['revenue', 'of', 'the', 'arrival', 'tomorrow'])
        today = date(2026, 12, 30)

        def days(text):
            return period(text, understood(text, set()), today, [5, 6])
        self.assertEqual(days('revenue this week against last week'), (date(2026, 12, 28), date(2027, 1, 3)))
        self.assertEqual(days('last week'), (date(2026, 12, 21), date(2026, 12, 27)))
        self.assertEqual(days('occupancy next weekend'), (date(2027, 1, 8), date(2027, 1, 9)))
        self.assertEqual(days('who arrives on 5 january'), (date(2027, 1, 5),) * 2)
        self.assertEqual(days('revenue in november'), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(days('last month'), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(days('arrivals on friday'), (date(2027, 1, 1),) * 2)
        self.assertEqual(days('2027-02-03'), (date(2027, 2, 3),) * 2)
        self.assertIsNone(days('who owes money'))
        self.assertIsNone(days('may I see the arrivals'))
        score, found = closest(meaning('are dogs allowed'), [('Do you allow pets?', '', 'pets')], {'dog': 'pet'})
        self.assertEqual(found, 'pets')
        self.assertGreaterEqual(score, 0.5)

    def test_figures_of_the_house(self):
        card = self._ask('How is the hotel today?')
        self.assertEqual(card['title'], 'The hotel today')
        self.assertEqual(card['action']['tag'], 'hotel_frontdesk_dashboard')
        card = self._ask('who arives today')
        self.assertIn('Bookings arriving today: 1', card['text'])
        self.assertEqual(card['action']['domain'], [('id', 'in', self.arrival.ids)])
        self.assertEqual(card['figures'], [{'label': 'Asha Verma', 'value': '101'}])
        self.assertEqual(self._ask('who is in house')['action']['domain'][0][2], (self.departure | self.stay).ids)
        self.assertEqual(self._ask('Who leaves today?')['action']['domain'][0][2], self.departure.ids)
        overdue = self._book(self.r103, -3, 2, 'checked_in')
        card = self._ask('Who leaves today?')
        self.assertIn('Overdue from earlier days: 1', card['text'])
        self.assertEqual(card['action']['domain'][0][2], (overdue | self.departure).ids)
        overdue.action_check_out()
        card = self._ask('Who owes money?')
        owed = sum((self.departure | self.stay).mapped('amount_guest_due'))
        self.assertEqual(bool(owed), 'owe' in card['text'] and card['title'] == 'Money to collect' and bool(card['action']))
        self.r103.housekeeping_state = 'dirty'
        self.assertIn(self.r103.id, self._ask('which rooms are not clean')['action']['domain'][0][2])
        self.assertIn('Rooms free tonight', self._ask('free rooms tonight')['text'])
        self.assertIn('Occupancy', self._ask('how full are we next week?')['title'])
        for text, title in (('how many guests are arriving today', 'Who arrives today?'), ('how many guests', 'Who is in house?')):
            self.assertEqual(self._ask(text)['title'], self._ask(title)['title'], text)
        self.assertIn('Asha Verma is in room 201', self._ask('who is in room 201')['text'])
        self.assertEqual(self._ask('where is Asha')['title'], 'Asha Verma')
        self.assertIn('I cannot tell why', self._ask('why is occupancy low today')['text'])

    def test_every_topic_answers(self):
        for question in self.env['hotel.assistant'].with_user(self.user).ready_questions():
            card = self._ask(question)
            self.assertNotEqual(card['title'], 'I do not know that', question)
            self.assertTrue(card['text'], question)

    def test_bookings_groups_and_vouchers(self):
        self.env['hotel.activity'].search([('company_id', '=', self.company.id)]).active = False
        spa = self.env['hotel.activity'].create({'name': 'Quiet massage', 'kind': 'spa', 'places': 4, 'company_id': self.company.id})
        today = fields.Date.today()
        booked = self.env['hotel.reservation'].create(
            {'activity_id': spa.id, 'guest_name': 'Mira Sol', 'start': f'{today} 10:00:00', 'people': 2})
        card = self._ask('any masage booked today?', self.desk_user)
        self.assertEqual((card['title'], card['action']['domain']), ('Spa', [('id', 'in', booked.ids)]))
        self.assertIn('people: 2', card['text'])
        self.assertEqual(self._ask('cancelled spa bookings')['title'], 'Spa', "The thing named wins")
        self.assertIn('Nothing is booked tomorrow', self._ask('airport pickups tomorrow')['text'])
        self.env['hotel.group'].create({
            'name': 'Rao wedding', 'partner_id': self.desk_user.partner_id.id, 'company_id': self.company.id,
            'arrival': today + timedelta(days=20), 'departure': today + timedelta(days=22), 'state': 'draft'}).state = 'confirmed'
        self.assertIn('Rao wedding', str(self._ask('which groups are arriving', self.desk_user)['figures']))
        for text, title in (('gift vouchers sold this month', 'Vouchers'), ('loyalty points used', 'Points'),
                            ('how did the offers do', 'Offers'), ('how much revenue today', 'Revenue')):
            self.assertIn(self._ask(text)['title'], (title,), text)
        self.assertEqual(self._ask('offers revenue', self.desk_user)['title'], 'Offers')

    def test_rights(self):
        for question in ('revenue this week', 'average price', 'what is the forecast', 'what sells best'):
            card = self._ask(question, self.desk_user)
            self.assertEqual(card['title'], 'For managers', question)
            self.assertFalse(card['figures'] or card['action'])
        self.assertNotIn('Revenue', str(self._ask('how is the hotel today', self.desk_user)['figures']))
        self.assertIn('Room revenue', self._ask('revenue this week against last week')['text'])
        ready = self.env['hotel.assistant'].with_user(self.desk_user).ready_questions()
        self.assertNotIn('What sells best?', ready)
        portal = self.env['res.users'].create({
            'name': 'Guest', 'login': 'fd_portal', 'group_ids': [Command.set(self.env.ref('base.group_portal').ids)]})
        with self.assertRaises(AccessError):
            self.env['hotel.assistant'].with_user(portal).ask('who is in house')
        with self.assertRaises(AccessError):
            self.env['hotel.question'].with_user(portal).search([])
        with self.assertRaises(AccessError):
            self.env['hotel.question'].with_user(self.desk_user).create({'name': 'Mine'})

    def test_learns_what_it_did_not_know(self):
        Question = self.env['hotel.question'].with_company(self.company)
        card = self._ask('Is there a helipad? my name is Asha Verma, +91 98000 00001, asha@example.com')
        self.assertEqual(card['title'], 'I do not know that')
        question = Question.search([('company_id', '=', self.company.id)])
        self.assertIn('helipad', question.name)
        for secret in ('Asha', 'Verma', '98000', '@'):
            self.assertNotIn(secret, question.name)
        self.assertFalse(question.for_guests, "Asked by the staff: not told to guests before a manager says so")
        Question.search([]).unlink()
        self._ask('Is there a helipad?')
        self._ask('a helipad, is there?')
        question = Question.search([('company_id', '=', self.company.id)])
        self.assertEqual((question.count, question.asked_by), (2, 'staff'))
        question.with_user(self.user).answer = 'No, the nearest one is at the airport.'
        self.assertEqual(self._ask('is there any helipad')['text'], 'No, the nearest one is at the airport.')
        question.for_staff = False
        self.assertEqual(self._ask('is there any helipad')['title'], 'I do not know that')
        other = self.env['res.company'].create({'name': 'Second Test Hotel'})
        self.assertFalse(Question._hotel_known('is there a helipad', 'guests', other))

    def test_reads_only(self):
        self.env.flush_all()
        before = self.env['hotel.booking'].search_read([], ['write_date']), self.env['hotel.room'].search_read([], ['write_date'])
        for question in ('how is the hotel today', 'who owes money', 'open requests', 'lost and found', 'shift cash'):
            self._ask(question)
        self.assertEqual(before, (
            self.env['hotel.booking'].search_read([], ['write_date']), self.env['hotel.room'].search_read([], ['write_date'])))
        self.assertFalse(self.env['hotel.question'].search([('company_id', '=', self.company.id)]))
