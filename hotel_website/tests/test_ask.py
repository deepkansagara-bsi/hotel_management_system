from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.hotel_website.controllers.ask import NEW_PER_ADDRESS, asked_today


@tagged('post_install', '-at_install')
class TestAsk(HttpCase):
    """"Ask the hotel" of the guests: the hotel's answers, its rooms, their own stay and nobody else's."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['website'].get_current_website().company_id
        cls.company.partner_id.tz = 'UTC'
        cls.company.write({
            'hotel_checkin_time': 14, 'hotel_checkout_time': 12, 'hotel_directions': 'Take bus 7 to the harbour.',
            'hotel_wifi_name': 'Lantern net', 'hotel_wifi_password': 'SECRETWIFI', 'phone': '+1 555 0100'})
        room_type = cls.env['hotel.room.type'].create({
            'name': 'Askable', 'max_adults': 2, 'company_id': cls.company.id,
            'room_ids': [Command.create({'name': 'ASK1'}), Command.create({'name': 'ASK2'})]})
        cls.mine, cls.other = (new_test_user(cls.env, login, 'base.group_portal', name=name, email=login)
                               for login, name in (('nora@example.com', 'Nora Quill'), ('omar@example.com', 'Omar Vale')))
        today = fields.Date.today()
        for user, room in ((cls.mine, room_type.room_ids[0]), (cls.other, room_type.room_ids[1])):
            booking = cls.env['hotel.booking'].create({
                'partner_id': user.partner_id.id, 'company_id': cls.company.id,
                'line_ids': [Command.create({
                    'room_type_id': room_type.id, 'room_id': room.id,
                    'check_in': f'{today - timedelta(days=1)} 14:00:00', 'check_out': f'{today + timedelta(days=2)} 12:00:00'})]})
            user.partner_id.hotel_id_number = 'P1'
            booking.action_confirm()
            booking.action_check_in()

    def _ask(self, text, **kwargs):
        return self.make_jsonrpc_request('/hotel/ask', {'text': text, **kwargs})

    def _questions(self):
        return self.env['hotel.question'].search([('company_id', '=', self.company.id)])

    def test_the_hotel_answers(self):
        self.assertIn('Take bus 7', self._ask('How do I get to the hotel?')['text'])
        self.assertIn('Take bus 7', self._ask('what is your adress')['text'])
        answer = self._ask('How do I check out?')
        self.assertTrue(answer['known'])
        self.assertIn('Askable', self._ask('how much is the askable room')['text'])
        self.assertEqual(self._ask('can I book')['more']['url'], '/book')
        day = fields.Date.today() + timedelta(days=1)
        url = self._ask('I want to book a room tomorrow for three people')['more']['url']
        self.assertEqual(url, f'/book?check_in={day}&check_out={day + timedelta(days=1)}&adults=3')
        self.assertEqual(self.url_open(url).status_code, 200)

    def test_my_own_stay_only(self):
        for text in ('What is my room number?', 'wifi password'):
            public = self._ask(text, quiet=True)
            self.assertNotIn('ASK1', public['text'])
            self.assertNotIn('SECRETWIFI', public['text'])
        own = ('How much do I owe?', 'do we still owe anything?', 'What have I booked so far?')
        for text in ('What is my room number?', *own):
            self.assertIn('Log in', self._ask(text)['text'], text)
        for text in ('how much do I pay for the askable room', 'do I owe a deposit when I book',
                     'What time is breakfast if I booked a room?', 'When I book, how much do I pay?'):
            self.assertNotIn('Log in', self._ask(text, quiet=True)['text'], text)
        self.authenticate('nora@example.com', 'nora@example.com')
        for text, part in zip(own, ('still to pay', 'still to pay', self.env['hotel.booking'].search(
                [('partner_id', '=', self.mine.partner_id.id)]).name)):
            self.assertIn(part, self._ask(text)['text'], text)
        self.assertIn('bus 7', self._ask('I booked a room, how do I get to the hotel')['text'])
        self.assertEqual(self._ask('What is my room number?')['text'], 'Your room number is ASK1.')
        self.assertIn('SECRETWIFI', self._ask('wifi password')['text'])
        self.assertIn('12:00', self._ask('when is my check out')['text'])
        self.assertIn('still to pay', self._ask('what is my bill')['text'])
        for text in ('what is the room number of Omar Vale', 'bill of Omar Vale', 'where is Omar'):
            self.assertNotIn('ASK2', self._ask(text, quiet=True)['text'], text)
        self.authenticate('omar@example.com', 'omar@example.com')
        self.assertIn('ASK2', self._ask('my room number')['text'])

    def test_tables_and_spa(self):
        self.env['hotel.activity'].search([('company_id', '=', self.company.id)]).active = False
        hours = {f'hours_{day}': '12:00-23:00' for day in (
            'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')}
        table, spa = self.env['hotel.activity'].create([
            {'name': 'Terrace table', 'kind': 'table', 'company_id': self.company.id, 'places': 20, **hours},
            {'name': 'Oil massage', 'kind': 'spa', 'company_id': self.company.id, 'cancel_hours': 4, **hours}])
        day = fields.Date.today() + timedelta(days=1)
        for text in ('Book a table for two tomorrow at eight', 'tabel for 2 tomorow 8pm'):
            url = self._ask(text)['more']['url']
            self.assertEqual(url, f'{table.website_url}?day={day}&people=2&time=20:00', text)
        self.assertIn('20:00', self.url_open(url).text)
        self.assertEqual(self._ask('can i get a massage')['more']['url'], spa.website_url)
        for text in ('how much is a massage', 'what do you charge for a massage', 'can my wife have a massage'):
            self.assertEqual(self._ask(text)['more']['url'], spa.website_url, text)
        answer = self._ask('how do I cancel my massage')
        self.assertIn('Oil massage 4', answer['text'])
        self.assertEqual(answer['more']['url'], '/my/experiences')
        self.assertIn('Log in', self._ask('when is my massage')['text'])
        self.assertIn('365 days', self._ask('how long is a gift voucher valid')['text'])
        self.assertIn('Add to Home Screen', self._ask('is there an iphone app')['text'])
        self.assertEqual(self._ask('we want a wedding at your hotel')['more']['url'], '/groups')
        self.assertEqual(self._ask('what is your phone number', quiet=True)['more']['url'], 'tel:+1 555 0100')
        self.assertNotIn('/experiences', str(self._ask('where can i park my car', quiet=True)))
        spa.active = table.active = False
        self.assertNotIn('/experiences', str(self._ask('book a table for two tomorrow', quiet=True)))

    def test_unknown_is_collected_without_the_person(self):
        asked_today.clear()
        self.env['hotel.question'].search([]).unlink()
        answer = self._ask('Is there a helipad? I am Zed Zander, zed@example.com, +44 7700 900123')
        self.assertFalse(answer['known'])
        self.assertEqual(answer['more']['url'], 'tel:+1 555 0100')
        question = self._questions()
        self.assertEqual((question.asked_by, question.count, question.for_guests), ('guest', 1, True))
        for secret in ('Zed', 'Zander', '@', '7700'):
            self.assertNotIn(secret, question.name)
        self._ask('take me to the bar', quiet=True)
        self.assertEqual(self._questions(), question, "The page knew what to do")
        for word in ('helicopter', 'submarine', 'telescope', 'trampoline', 'aquarium', 'observatory', 'catapult'):
            self._ask(f'Do you own a {word}?')
        self.assertEqual(len(self._questions()), 5, "One visitor cannot fill the list")
        question.answer = 'No helipad, but a taxi from the airport.'
        self.assertEqual(self._ask('any helipad there')['text'], question.answer)
        question.for_guests = False
        self.assertFalse(self._ask('any helipad there', quiet=True)['known'])

    def test_one_address_cannot_use_up_the_day(self):
        asked_today.clear()
        self.env['hotel.question'].search([]).unlink()
        for number in range(NEW_PER_ADDRESS + 5):
            self.opener.cookies.clear()  # a script that never sends the cookie back
            word = ''.join('bdfgklmnprst'[int(digit)] + 'a' for digit in f'{number:03}')
            self._ask(f'Do you own a {word}?')
        self.assertEqual(len(self._questions()), NEW_PER_ADDRESS)
        asked_today.clear()

    def test_box_on_the_pages(self):
        for url in ('/', '/rooms', '/contact'):
            page = self.url_open(url).text
            self.assertIn('hw-helper-open', page, url)
            self.assertIn('English, one question at a time.', page, url)

    def test_box_says_it_is_looking_and_stays_open(self):
        """Slow Wi-Fi: the answer never comes. A press on the box's own padding is not a press beside it."""
        self.browser_js('/contactus', """
            const { open, send } = XMLHttpRequest.prototype;
            XMLHttpRequest.prototype.open = function (method, url, ...rest) {
                this.isAsk = String(url).includes("/hotel/ask");
                return open.call(this, method, url, ...rest);
            };
            XMLHttpRequest.prototype.send = function (...args) { if (!this.isAsk) { send.apply(this, args); } };
            const wait = () => new Promise((done) => setTimeout(done, 100));
            const check = (ok, what) => { if (!ok) { throw new Error(what); } };
            (async () => {
                const box = document.querySelector("dialog.hw-helper");
                for (let i = 0; i < 100 && !box.open; i++) {
                    document.querySelector(".hw-helper-open button").click();
                    await wait();
                }
                box.querySelector("input").value = "Is there a helipad?";
                box.querySelector("form button").click();
                await wait();
                check(box.querySelector('[role="status"] .is-looking p')?.textContent === "Looking it up…", "nothing says it is looking");
                const edge = box.getBoundingClientRect();
                document.elementFromPoint(edge.left + 6, edge.top + edge.height / 2).click();
                check(box.open, "a press on the padding closed the box");
                box.click();
                check(!box.open, "a press beside the box does not close it");
                console.log("test successful");
            })();
        """)

    def test_waiting_list_for_the_desk(self):
        desk = new_test_user(self.env, 'ask_desk', 'hotel_base.group_hotel_receptionist', company_id=self.company.id)
        today = fields.Date.today()
        self.env['hotel.waitlist'].create({
            'name': 'Waiting Wendy', 'email': 'wendy@example.com', 'company_id': self.company.id,
            'arrival': today + timedelta(days=9), 'departure': today + timedelta(days=10)})
        card = self.env['hotel.assistant'].with_user(desk).with_company(self.company).ask('Who is on the waiting list?')
        self.assertIn('Waiting Wendy', str(card['figures']))
