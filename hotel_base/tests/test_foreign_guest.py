from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestForeignGuest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'country_id': cls.env.ref('base.in').id, 'hotel_register_enabled': True,
                           'hotel_register_hours': 24})
        room_type = cls.env['hotel.room.type'].create({'name': 'Register Room', 'room_ids': [Command.create({'name': 'R1'})]})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Ana Silva', 'hotel_id_number': 'P1', 'hotel_nationality_id': cls.env.ref('base.br').id,
            'phone': '+55 11 5555', 'city': 'Recife', 'country_id': cls.env.ref('base.br').id})
        cls.local = cls.env['res.partner'].create({'name': 'Local Friend', 'hotel_nationality_id': cls.env.ref('base.in').id})
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id, 'guest_ids': [Command.set(cls.local.ids)],
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'room_id': room_type.room_ids.id, 'adults': 2,
                'check_in': fields.Datetime.now(), 'check_out': fields.Datetime.now() + timedelta(days=2)})]})
        cls.complete = {
            'sex': 'female', 'birthdate': '1990-01-01', 'passport_number': 'BR123', 'passport_place': 'Recife',
            'passport_issued': '2022-01-01', 'passport_expiry': '2032-01-01', 'visa_type': 'free', 'arrived_from': 'Dubai',
            'arrival_date': fields.Date.today(), 'purpose': 'tourism', 'next_destination': 'Hampi'}

    def test_record_at_check_in_and_states(self):
        self.assertFalse(self.booking.foreign_guest_ids)
        self.booking.action_check_in()
        record = self.booking.foreign_guest_ids
        self.assertEqual(record.partner_id, self.guest, "Only the guest from abroad")
        self.assertEqual(record.due, record.arrived_on + timedelta(hours=24))
        self.assertEqual((record.state, record.local_contact), ('incomplete', '+55 11 5555'))
        self.assertIn('Recife', record.home_address)
        with self.assertRaises(UserError):
            record.action_submit()
        record.write(self.complete)
        self.assertEqual((record.state, record.missing), ('ready', ''), "No visa needed: visa papers are not asked")
        record.visa_type = 'tourist'
        self.assertEqual(record.state, 'incomplete')
        record.visa_type = 'free'
        with self.assertRaises(UserError):
            record.action_submit()  # no reference yet
        record.submitted_ref = 'C-1'
        record.action_submit()
        self.assertEqual((record.state, record.urgency, record.submitted_by), ('submitted', '4_done', self.env.user))

    def test_companions_and_nationality_changes(self):
        self.booking.action_check_in()
        self.local.hotel_nationality_id = self.env.ref('base.fr')
        self.assertEqual(self.booking.foreign_guest_ids.partner_id, self.guest | self.local)
        self.booking.guest_ids = [Command.clear()]
        self.assertEqual(self.booking.foreign_guest_ids.partner_id, self.guest)

    def test_switched_off(self):
        self.company.hotel_register_enabled = False
        self.booking.action_check_in()
        self.assertFalse(self.booking.foreign_guest_ids)

    def test_reminders_and_attention(self):
        self.booking.action_check_in()
        record = self.booking.foreign_guest_ids
        Register = self.env['hotel.foreign.guest']
        Register._hotel_remind()
        self.assertFalse(record.reminded_on)
        record.arrived_on = fields.Datetime.now() - timedelta(hours=20)
        Register._hotel_remind()
        Register._hotel_remind()
        self.assertTrue(record.reminded_on)
        self.assertEqual(len(record.activity_ids), 1, "Once before it is due")
        record.arrived_on = fields.Datetime.now() - timedelta(hours=30)
        Register._hotel_remind()
        self.assertEqual((record.urgency, len(record.activity_ids)), ('1_overdue', 2))
        self.assertEqual([item['tone'] for item in Register._hotel_attention() if item['res_id'] == record.id], ['danger'])

    def test_front_desk_only(self):
        self.booking.action_check_in()
        outsider = new_test_user(self.env, login='register_outsider', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.booking.foreign_guest_ids.with_user(outsider).read(['passport_number'])
        self.assertEqual(self.env['hotel.foreign.guest'].with_user(outsider)._hotel_attention(), [])

    def test_csv_shows_formulas_as_text(self):
        self.booking.action_check_in()
        self.booking.foreign_guest_ids.arrived_from = '=HYPERLINK("x")'
        action = self.booking.foreign_guest_ids.action_export_csv()
        export = self.env['ir.attachment'].browse(int(action['url'].split('/')[-1].split('?')[0]))
        self.assertIn(b"'=HYPERLINK", export.raw)
