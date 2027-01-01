import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from .test_frontdesk import FrontdeskCommon


@tagged('post_install', '-at_install')
class TestGroup(FrontdeskCommon):
    """A wedding of three Deluxe rooms (100 a night) and one Suite for two nights."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({'hotel_checkin_time': 14.0, 'hotel_checkout_time': 12.0, 'hotel_cancel_policy_id': False,
                           'hotel_early_checkin_product_id': False, 'hotel_late_checkout_product_id': False})
        cls.organiser = cls.env['res.partner'].create({
            'name': 'Meera Rao', 'email': 'meera.rao@example.com', 'hotel_id_type': 'national_id', 'hotel_id_number': 'MR-1'})
        cls.bank = cls.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        cls.receptionist = new_test_user(
            cls.env, 'group_desk', groups='hotel_base.group_hotel_receptionist', company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)])
        cls.laundry = cls.env['product.product'].create({
            'name': 'Group Laundry', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 30.0, 'taxes_id': False})

    def _group(self, billing='rooms', start=0, rooms=3, suites=1, price=80.0, **vals):
        plan = [{'type': self.deluxe.id, 'rooms': rooms, 'price': price}, {'type': self.suite.id, 'rooms': suites, 'price': 0}]
        return self.env['hotel.group'].with_user(self.user).create({
            'name': 'Rao Wedding', 'partner_id': self.organiser.id, 'arrival': self.today + timedelta(days=start),
            'departure': self.today + timedelta(days=start + 2), 'billing': billing, 'company_id': self.company.id,
            'room_plan': [entry for entry in plan if entry['rooms']], **vals})

    def _name_all(self, group):
        for index, booking in enumerate(group._active_bookings().sorted('id'), 1):
            booking._hotel_name_room(f'Guest {index}', f'guest{index}@example.com')
            booking.partner_id.write({'hotel_id_type': 'national_id', 'hotel_id_number': f'G-{index}'})

    def test_block_holds_one_room_each_and_follows_the_numbers(self):
        group = self._group()
        group.action_block()
        bookings = group._active_bookings()
        self.assertEqual((group.state, group.room_count, group.unnamed_count), ('held', 4, 4))
        self.assertEqual(set(bookings.mapped('state')), {'draft'})
        self.assertEqual(bookings.partner_id, self.organiser)
        self.assertEqual(set(bookings.mapped('hold_expiry')), {group.deadline})
        self.assertEqual(sum(bookings.line_ids.mapped('price_total')), 3 * 2 * 80 + 1 * 2 * 100)
        self.assertEqual((group.amount_total, group.amount_due), (680, 680))
        # held rooms are off sale: only one Deluxe is left
        free = self.deluxe._get_availability(*group._stay_times(group.arrival, group.departure))
        self.assertEqual(free[self.deluxe.id], 1)
        with self.assertRaises(ValidationError):
            group.room_plan = [{'type': self.deluxe.id, 'rooms': 5, 'price': 80}]
            group.action_block()
        named = bookings.filtered(lambda b: b.line_ids.room_type_id == self.deluxe)[:1]
        named._hotel_name_room('Anil Rao')
        group.room_plan = [{'type': self.deluxe.id, 'rooms': 1, 'price': 80}]
        group.action_block()
        self.assertEqual(group._active_bookings(), named, "The named room stays, the others go")
        self.assertEqual(len(group.booking_ids.filtered(lambda b: b.state == 'cancelled')), 3)
        group.room_plan = [{'type': self.deluxe.id, 'rooms': 2, 'price': 80}]
        group.action_block()
        self.assertEqual(group.room_count, 2)

    def test_rooms_are_not_held_past_the_arrival(self):
        group = self._group(start=2)
        group.action_block()
        due = group._stay_times(group.arrival, group.departure)[0]
        self.assertEqual(group.deadline, due)
        self.assertEqual(set(group._active_bookings().mapped('hold_expiry')), {due})

    def test_new_dates_and_price_move_held_rooms(self):
        group = self._group()
        group.action_block()
        group.departure += timedelta(days=1)
        self.assertEqual(set(group._active_bookings().line_ids.mapped('nights')), {3})
        group.room_plan = [{'type': self.deluxe.id, 'rooms': 3, 'price': 90}, {'type': self.suite.id, 'rooms': 1, 'price': 0}]
        self.assertEqual(group.amount_total, 3 * 3 * 90 + 3 * 100)
        group.deadline += timedelta(days=1)
        self.assertEqual(set(group._active_bookings().mapped('hold_expiry')), {group.deadline})

    def test_the_deadline_releases_the_rooms(self):
        group = self._group()
        group.action_block()
        group.deadline = fields.Datetime.now() - timedelta(minutes=1)
        self.env['hotel.booking']._cron_hourly()
        self.assertEqual((group.state, group.room_count), ('released', 0))
        self.assertIn("4 unconfirmed room(s) were released", "".join(group.message_ids.mapped('body')))
        with self.assertRaises(UserError):
            group.action_block()  # a new deadline first
        group.deadline = fields.Datetime.now() + timedelta(days=2)
        group.action_block()
        self.assertEqual((group.state, group.room_count), ('held', 4))

    def test_confirm_keeps_the_price_and_tells_only_the_organiser(self):
        group = self._group()
        group.action_block()
        mails = self.env['mail.mail'].search([])
        group.action_confirm()
        bookings = group._active_bookings()
        self.assertEqual((group.state, set(bookings.mapped('state'))), ('confirmed', {'confirmed'}))
        sent = self.env['mail.mail'].search([]) - mails
        self.assertEqual(len(sent.mapped('mail_message_id').filtered(lambda m: m.model == 'hotel.booking')), 0,
                         "No mail per room to the organiser")
        with self.assertRaises(UserError):
            group.room_plan = [{'type': self.deluxe.id, 'rooms': 3, 'price': 10}]
        line = bookings.line_ids.filtered(lambda line: line.room_type_id == self.deluxe)[:1]
        self.assertEqual(line.price_total, 160)
        line.check_out += timedelta(days=1)
        self.assertEqual(line.price_total, 240, "A longer stay is charged at the group's price")
        # more rooms after the confirmation are confirmed at once
        group.room_plan = [{'type': self.deluxe.id, 'rooms': 4, 'price': 80}, {'type': self.suite.id, 'rooms': 1, 'price': 0}]
        group.action_block()
        self.assertEqual(set(group._active_bookings().mapped('state')), {'confirmed'})
        self.assertEqual(group.room_count, 5)

    def _stay_through(self, billing):
        """The group confirmed and checked in, one Deluxe guest with laundry; returns (group, that booking)."""
        group = self._group(billing)
        group.action_block()
        group.action_confirm()
        self._name_all(group)
        group.action_assign_rooms()
        group.action_check_in_all()
        self.assertEqual(group.in_house_count, 4)
        booking = group._active_bookings().filtered(lambda b: b.line_ids.room_type_id == self.deluxe).sorted('id')[0]
        booking._hotel_add_service(self.laundry, 1, 30)
        return group, booking

    def _invoiced(self, group):
        """{partner: untaxed amount} of the group's posted invoices; no folio line may be billed twice."""
        folio_lines = group.booking_ids.folio_id.order_line
        self.assertFalse(folio_lines.filtered(lambda line: line.qty_invoiced > line.product_uom_qty))
        invoices = group.booking_ids.folio_id.invoice_ids.filtered(lambda move: move.state == 'posted')
        self.assertEqual(sum(invoices.mapped('amount_untaxed')),
                         sum(folio_lines.filtered('qty_invoiced').mapped('price_subtotal')))
        return {partner: sum(moves.mapped('amount_untaxed')) for partner, moves in invoices.grouped('partner_id').items()}

    def test_organiser_pays_rooms_guests_their_extras(self):
        group, booking = self._stay_through('rooms')
        guest = booking.partner_id
        self.assertEqual((group.amount_total, booking.amount_guest_due, booking._hotel_amount_to_pay()), (680, 30, 30))
        booking._hotel_register_payment(200, self.bank, group=group)
        self.assertEqual((group.amount_paid, group.amount_due), (200, 480))
        self.assertEqual((booking.amount_paid, booking.amount_guest_due), (0, 30), "The deposit is not the guest's money")
        booking._hotel_register_payment(30, self.bank)
        others = group._active_bookings() - booking
        for each in booking | others[:2]:
            each.action_check_out()
        self.assertEqual(self._invoiced(group), {guest: 30}, "Check-out invoices the extras only")
        group.action_invoice_organiser()  # three rooms have their nights on the bill, the fourth is still in house
        others[2].action_check_out()
        group.action_invoice_organiser()
        self.assertEqual(self._invoiced(group), {guest: 30, self.organiser: 680})
        with self.assertRaises(UserError):
            group.action_invoice_organiser()
        self.assertEqual((group.amount_total, group.amount_due), (680, 480))
        joint = group.booking_ids.folio_id.invoice_ids.filtered(lambda move: move.partner_id == self.organiser)
        self.assertEqual(sum(joint.mapped('amount_residual')), 480, "The deposit is applied to the joint invoices")
        with self.assertRaises(UserError):
            booking._hotel_register_payment(481, self.bank, group=group)
        booking._hotel_register_payment(480, self.bank, group=group)
        self.assertEqual((group.amount_due, sum(joint.mapped('amount_residual'))), (0, 0))
        self.assertEqual(set(joint.mapped('payment_state')) - {'paid', 'in_payment'}, set())

    def test_organiser_pays_everything(self):
        group, booking = self._stay_through('organiser')
        self.assertEqual((group.amount_total, booking.amount_guest_due, booking._hotel_amount_to_pay()), (710, 0, 0))
        for each in group._active_bookings():
            each.action_check_out()
        self.assertEqual(set(group._active_bookings().mapped('state')), {'checked_out'})
        self.assertEqual(self._invoiced(group), {})
        group.action_invoice_organiser()
        self.assertEqual(self._invoiced(group), {self.organiser: 710})
        self.assertEqual(len(group.booking_ids.folio_id.invoice_ids), 1, "One joint invoice over the folios")

    def test_the_bill_stays_when_a_guest_from_abroad_is_named(self):
        country = self._tax_at_home(self.deluxe.product_id)
        self.organiser.country_id = country
        held = self._group('organiser', start=10)
        held.action_block()
        before = held.amount_total
        held._active_bookings()[:1]._hotel_name_room('Guest From Nowhere')
        self.assertEqual(held.amount_total, before)
        group, _booking = self._stay_through('organiser')
        group._active_bookings().partner_id.country_id = country
        total = (3 * 2 * 80 + 2 * 100) * 1.1 + 30
        self.assertAlmostEqual(group.amount_total, total)
        for each in group._active_bookings():
            each.action_check_out()
        group.action_invoice_organiser()
        joint = group.booking_ids.folio_id.invoice_ids
        self.assertAlmostEqual(joint.amount_total, total)
        self.assertFalse(joint.fiscal_position_id)

    def test_points_only_for_what_a_guest_pays(self):
        self.env['loyalty.program']._hotel_setup_points()
        for billing, earned in (('organiser', 0), ('rooms', 30)):
            with self.subTest(billing), self.env.cr.savepoint() as savepoint:
                group, booking = self._stay_through(billing)
                if booking.amount_to_pay:
                    booking._hotel_register_payment(booking.amount_to_pay, self.bank)
                booking.action_check_out()
                self.assertEqual(booking.partner_id.with_company(self.company)._hotel_points()['points'], earned)
                savepoint.close(rollback=True)

    def test_bill_message_never_once_per_room_to_the_organiser(self):
        self.env['mail.push.device'].get_web_push_vapid_public_key()
        group, booking = self._stay_through('rooms')
        rooms = group._active_bookings()
        self.env['mail.push.device'].create([
            {'partner_id': partner.id, 'endpoint': f'https://fcm.googleapis.com/push/{partner.id}', 'keys': '{}'}
            for partner in rooms.partner_id | self.organiser])
        unnamed = (rooms - booking)[:2]
        unnamed.write({'group_guest_name': False, 'partner_id': self.organiser.id})
        booking._hotel_register_payment(booking.amount_to_pay, self.bank)
        self.env['mail.push'].search([]).unlink()
        for each in booking | unnamed:
            each.action_check_out()
        told = self.env['mail.push'].search([]).mail_push_device_id.partner_id
        self.assertEqual(told, booking.partner_id)

    def test_no_bill_message_when_the_organiser_pays_everything(self):
        self.env['mail.push.device'].get_web_push_vapid_public_key()
        _group, booking = self._stay_through('organiser')
        self.env['mail.push.device'].create({
            'partner_id': booking.partner_id.id, 'endpoint': 'https://fcm.googleapis.com/push/all', 'keys': '{}'})
        self.env['mail.push'].search([]).unlink()
        booking.action_check_out()
        self.assertFalse(self.env['mail.push'].search([]), "The organiser pays everything: no bill to read")

    def test_everybody_pays_their_own(self):
        group, booking = self._stay_through('own')
        self.assertEqual((booking.amount_guest_due, booking._hotel_amount_to_pay(), group.amount_total), (30, 190, 0))
        booking._hotel_register_payment(190, self.bank)
        booking.action_check_out()
        self.assertEqual(self._invoiced(group), {booking.partner_id: 190})
        self.assertEqual(booking.folio_id.partner_id, booking.partner_id)

    def test_check_in_all_says_what_is_not_ready(self):
        group = self._group(rooms=3, suites=1)
        group.action_block()
        group.action_confirm()
        bookings = group._active_bookings().sorted('id')
        bookings[0]._hotel_name_room('Ready Guest')
        bookings[0].partner_id.hotel_id_number = 'R-1'
        bookings[1]._hotel_name_room('No Papers')
        bookings[2]._hotel_name_room('Dirty Room')
        bookings[2].partner_id.hotel_id_number = 'R-3'
        group.action_assign_rooms()
        bookings[2].line_ids.room_id.housekeeping_state = 'dirty'
        action = group.action_check_in_all()
        self.assertEqual(bookings.mapped('state'), ['checked_in', 'confirmed', 'confirmed', 'confirmed'])
        message = action['params']['message']
        for reason in ("ID number", "is not clean", "no guest name"):
            self.assertIn(reason, message)

    def test_names_make_no_double_contacts(self):
        group = self._group()
        group.action_block()
        first, second, third = group._active_bookings().sorted('id')[:3]
        known = self.env['res.partner'].create({'name': 'Ravi Kumar', 'email': 'ravi@example.com'})
        first._hotel_name_room('Ravi K.', 'RAVI@example.com')
        self.assertEqual((first.partner_id, first.group_guest_name), (known, 'Ravi K.'))
        second.write({'group_name': 'Sita Devi', 'group_email': 'sita@example.com', 'group_companions': 'Ram, Lakshman'})
        self.assertEqual(second.partner_id.email, 'sita@example.com')
        self.assertEqual(sorted(second.guest_ids.mapped('name')), ['Lakshman', 'Ram'])
        sita, companions = second.partner_id, second.guest_ids
        second.group_companions = 'Ram'
        self.assertEqual((second.partner_id, second.guest_ids), (sita, companions.filtered(lambda c: c.name == 'Ram')))
        # typed by the organiser: somebody else's address does not hand over that contact
        stranger = self.env['res.partner'].create({'name': 'Private Person', 'email': 'private@example.com'})
        third._hotel_name_room('Guess', 'private@example.com', trusted=False)
        self.assertNotEqual(third.partner_id, stranger)
        third._hotel_name_room('')
        self.assertEqual((third.partner_id, third.group_guest_name), (self.organiser, False))
        with self.assertRaises(UserError):
            first._hotel_name_room('X', 'not-an-address')

    def _upload(self, group, text):
        group.write({'guest_file': base64.b64encode(text.encode()), 'guest_file_name': 'guests.csv'})
        return group.action_import_guests()['params']['message']

    def test_import_takes_good_lines_and_names_bad_ones(self):
        group = self._group()
        group.action_block()
        message = self._upload(group, (
            "Name,Email,Phone,Room Type,Other Guests\n"
            "Anil Rao,anil@example.com,123,Deluxe,Sunita Rao\n"
            "Bala,not-an-email,,,\n"
            ",lost@example.com,,,\n"
            "Chitra,,,Penthouse,\n"
            "Deepa,anil@example.com,,,\n"
            "Esha,,,Suite,\n"
            "Farah,,,Suite,\n"))
        lines = message.split("\n")
        self.assertEqual([line.split(':')[0] for line in lines], ['Line 3', 'Line 4', 'Line 5', 'Line 6', 'Line 8'])
        self.assertEqual(sorted(group._active_bookings().filtered('group_guest_name').mapped('group_guest_name')),
                         ['Anil Rao', 'Esha'])
        self.assertFalse(group.guest_file)
        self._upload(group, "Name,Email\nAnil R. Rao,anil@example.com\n")
        self.assertEqual(sorted(group._active_bookings().filtered('group_guest_name').mapped('group_guest_name')),
                         ['Anil R. Rao', 'Esha'], "The same email updates the same room")
        self.assertEqual(self.env['res.partner'].search_count([('email', '=', 'anil@example.com')]), 1)
        with self.assertRaises(UserError):
            self._upload(group, "Guest Nr\n1\n")

    def test_website_request_has_limits(self):
        Group = self.env['hotel.group']
        partner = self.env['res.partner'].create({'name': 'Asker', 'email': 'asker@example.com'})

        def ask(name='Sharma Tour', start=20, rooms=None):
            return Group._hotel_request(
                partner, self.company, name, 'tour', self.today + timedelta(days=start),
                self.today + timedelta(days=start + 2), rooms or {self.deluxe.id: 3}, "Vegetarian dinner", '+1 555 0100')
        group = ask()
        self.assertEqual((group.state, group.wanted_count, group.partner_id, partner.phone),
                         ('request', 3, partner, '+1 555 0100'))
        self.assertEqual(ask(), group, "Sent twice, one request")
        for bad in ({'rooms': {self.deluxe.id: 1}}, {'rooms': {self.deluxe.id: 500}}, {'start': -1}, {'name': ''}):
            with self.assertRaises(UserError):
                ask(**bad)
        ask('Two'), ask('Three')
        with self.assertRaises(UserError):
            ask('Four')
        # one click at the desk
        group.with_user(self.receptionist).action_block()
        self.assertEqual((group.state, group.room_count), ('held', 3))

    def test_desk_is_reminded(self):
        group = self._group(start=3, deadline=fields.Datetime.now() + timedelta(days=1))
        group.action_block()
        keys = {item['key'] for item in self.env['hotel.group'].with_user(self.user)._hotel_attention()}
        self.assertEqual(keys, {f'groupdeadline-{group.id}', f'groupnames-{group.id}'})

    def test_who_pays_stays_once_a_bill_is_made(self):
        group, booking = self._stay_through('rooms')
        group.billing = 'own'
        group.billing = 'rooms'
        booking._hotel_register_payment(50, self.bank, group=group)
        group.billing = 'own'
        key = f'groupback-{group.id}'
        self.assertIn(key, [item['key'] for item in self.env['hotel.group'].with_user(self.user)._hotel_attention()])
        booking._hotel_register_payment(-50, self.bank, group=group)
        self.assertNotIn(key, [item['key'] for item in self.env['hotel.group'].with_user(self.user)._hotel_attention()])
        group.billing = 'rooms'
        booking._hotel_register_payment(booking.amount_to_pay, self.bank)
        booking.action_check_out()
        with self.assertRaisesRegex(UserError, "can no longer be changed"):
            group.billing = 'own'
        group.note = "Anything else can still change"

    def test_desk_hears_of_money_after_the_group_left(self):
        group, booking = self._stay_through('organiser')
        for each in group._active_bookings():
            each.action_check_out()
        group.write({'arrival': self.today - timedelta(days=3), 'departure': self.today - timedelta(days=1)})
        desk = self.env['hotel.group'].with_user(self.receptionist)

        def reminders():
            return [item for item in desk._hotel_attention() if item['key'] == f'groupmoney-{group.id}']
        self.assertIn("still to pay", reminders()[0]['text'])
        group.action_invoice_organiser()
        booking._hotel_register_payment(group.amount_due, self.bank, group=group)
        self.assertFalse(reminders())

    def test_rooming_list(self):
        group = self._group()
        group.action_block()
        group._active_bookings()[:1]._hotel_name_room('Anil Rao')
        self.company.hotel_tz = 'Asia/Kolkata'
        page = self.env['ir.actions.report'].with_context(tz='America/New_York')._render_qweb_html(
            'hotel_base.report_hotel_rooming_list', group.ids)[0].decode()
        for text in ('Anil Rao', 'Name to come', f"{self.company._hotel_clock(group.booking_ids[:1].check_in):%H:%M}"):
            self.assertIn(text, page)  # the clock of the hotel, whoever prints

    def test_rights(self):
        group = self._group()
        desk = group.with_user(self.receptionist)
        desk.action_block()
        with self.assertRaises(AccessError):
            desk.unlink()
        for login, xmlid in (('group_portal', 'base.group_portal'), ('group_public', 'base.group_public'),
                             ('group_staff', 'base.group_user')):
            user = new_test_user(self.env, login, groups=xmlid)
            with self.assertRaises(AccessError):
                self.env['hotel.group'].with_user(user).search([])
            with self.assertRaises(AccessError):
                self.env['hotel.group'].with_user(user).get_room_board(group.id, False, False)
        other = self.env['res.company'].create({'name': 'Other Hotel'})
        outsider = new_test_user(self.env, 'group_outsider', groups='hotel_base.group_hotel_manager', company_id=other.id,
                                 company_ids=[Command.set(other.ids)])
        self.assertFalse(self.env['hotel.group'].with_user(outsider).search([('id', '=', group.id)]))

    def test_money_of_a_cancelled_group_stays_and_comes_back(self):
        group = self._group()
        group.action_block()
        group._active_bookings()[:1]._hotel_register_payment(100, self.bank, group=group)
        group.action_cancel()
        self.assertEqual((group.state, group.amount_total, group.amount_due), ('cancelled', 0, -100))
        with self.assertRaises(UserError):
            group.sudo().unlink()
        action = group.action_register_payment()
        wizard = self.env['hotel.payment.wizard'].with_context(action['context']).new({})
        self.assertEqual((wizard.amount_to_pay, wizard.amount), (-100, -100))

    def test_form_opens(self):
        with Form(self.env['hotel.group'].with_user(self.receptionist)) as form:
            form.name = 'Sales Meet'
            form.partner_id = self.organiser
            form.arrival = self.today + timedelta(days=5)
            form.departure = self.today + timedelta(days=6)
        self.assertTrue(form.record.reference.startswith('GRP/'))
        board = form.record.get_room_board(form.record.id, str(form.record.arrival), str(form.record.departure))
        self.assertEqual([(row['name'], row['free']) for row in board if row['name'] in ('Deluxe', 'Suite')],
                         [('Deluxe', 4), ('Suite', 1)])
