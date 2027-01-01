from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger

from .test_frontdesk import FrontdeskCommon


@tagged('post_install', '-at_install')
class TestShift(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Journal = cls.env['account.journal']
        Journal._hotel_setup_front_desk_cash()
        cls.cash = Journal.search([('code', '=', 'HCSH'), ('company_id', '=', cls.company.id)])
        cls.bank = Journal.search([('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        cls.asha, cls.ben = (new_test_user(
            cls.env, login, groups='hotel_base.group_hotel_receptionist', name=name, company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)]) for login, name in (('shift_asha', 'Asha'), ('shift_ben', 'Ben')))
        cls.booking = cls._book(cls.r104, 0, 4).with_user(cls.asha)  # a 400 stay
        cls.Shift = cls.env['hotel.shift'].with_user(cls.asha)

    def _step(self, step, amount, note=False, user=None):
        dialog = Form(self.env['hotel.shift.wizard'].with_user(user or self.asha).with_context(default_step=step))
        dialog.amount = amount
        if note:
            dialog.note = note
        dialog.save().action_confirm()

    def _in_the_books(self):
        lines = self.env['account.move.line'].search(
            [('account_id', '=', self.cash.default_account_id.id), ('parent_state', '=', 'posted')])
        return sum(lines.mapped('balance'))

    def test_a_shift_from_count_to_count(self):
        dialog = Form(self.env['hotel.shift.wizard'].with_user(self.asha).with_context(default_step='open'))
        dialog.amount = 100
        self.assertEqual((dialog.is_first, dialog.difference), (True, 0), "Nothing to compare the first float with")
        dialog.save().action_confirm()
        shift = self.Shift._hotel_current()
        self.assertEqual((shift.user_id, shift.opening_cash, shift.opening_difference), (self.asha, 100, 0))
        self.booking._hotel_register_payment(150, self.cash)
        self.booking._hotel_register_payment(80, self.bank)
        self._step('in', 40, "Change from the bank")
        self._step('out', 15, "Taxi for a guest")
        self.assertEqual((shift.cash_taken, shift.other_taken, shift.cash_in, shift.cash_out, shift.expected_cash),
                         (150, 80, 40, -15, 275))
        self.assertEqual(self._in_the_books(), 175, "Payments and moves are in the cash account, the first float is not")
        self._step('close', 270, "Safe key is\nin the drawer")
        self.assertEqual((shift.state, shift.counted_cash, shift.difference, shift.expected_cash), ('closed', 270, -5, 275))
        self.assertEqual(self._in_the_books(), 170, "The difference is booked")
        loss = self.env['account.move.line'].search([('account_id', '=', self.cash.loss_account_id.id)])
        self.assertEqual(sum(loss.mapped('balance')), 5)
        # the next cashier starts from that count and reads the note
        desk = self.env['hotel.frontdesk'].with_user(self.ben)
        self.assertIn("Asha wrote: Safe key is in the drawer", desk.get_dashboard_data()['handover'])
        dialog = Form(self.env['hotel.shift.wizard'].with_user(self.ben).with_context(default_step='open'))
        self.assertEqual((dialog.known_cash, dialog.amount), (270, 270))
        dialog.amount = 272
        self.assertEqual(dialog.difference, 2)
        dialog.save().action_confirm()
        self.assertEqual(self.Shift._hotel_current().opening_difference, 2)
        self.assertEqual(self._in_the_books(), 172)
        self.assertEqual(desk.get_dashboard_data()['shift']['cashier'], 'Ben')

    def test_cash_needs_a_shift(self):
        with self.assertRaises(UserError):
            self.booking._hotel_register_payment(50, self.cash)
        self.assertFalse(self.booking._hotel_register_payment(50, self.bank).hotel_shift_id, "Cards go on without one")
        dialog = Form(self.env['hotel.payment.wizard'].with_user(self.asha).with_context(default_booking_id=self.booking.id))
        dialog.journal_id = self.bank
        self.assertFalse(dialog.shift_missing)
        dialog.journal_id = self.cash
        self.assertTrue(dialog.shift_missing)
        dialog.opening_cash = 30
        dialog.amount = 20
        dialog.save().action_register()
        shift = self.Shift._hotel_current()
        self.assertEqual((shift.opening_cash, shift.expected_cash), (30, 50))
        other = self.env['res.company'].create({'name': 'Other Hotel'})
        self.assertFalse(self.env['hotel.shift']._hotel_current(other), "A shift belongs to its hotel")

    def test_one_open_shift(self):
        self.Shift._hotel_open(10)
        with self.assertRaises(UserError):
            self.Shift._hotel_open(10)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['hotel.shift'].create({'company_id': self.company.id}).flush_recordset()

    def test_wrong_entries_are_refused(self):
        with self.assertRaises(UserError):
            self._step('in', 5, "No shift yet")
        with self.assertRaises(UserError):
            self._step('open', -1)
        self._step('open', 20)
        shift = self.Shift._hotel_current()
        for amount, reason in ((-30, "More than there is"), (0, "Nothing"), (-5, " ")):
            with self.assertRaises(UserError):
                shift._hotel_move_cash(amount, reason)
        with self.assertRaises(UserError):
            self._step('out', -5, "Minus is not a cash in")
        self.assertEqual(shift.expected_cash, 20)

    def test_nobody_changes_a_count(self):
        shift = self.Shift._hotel_open(100).with_user(self.asha)
        for user in (self.asha, self.user):
            with self.assertRaises(AccessError):
                shift.with_user(user).opening_cash = 50
        shift.sudo()._hotel_close(100)
        self.assertFalse(self.env['hotel.shift'].with_user(self.ben).search([]), "Receptionists see their own shifts")
        self.assertEqual(self.env['hotel.shift'].with_user(self.user).search([]), shift, "Managers see all")

    def test_a_colleague_closes_a_forgotten_shift(self):
        shift = self.Shift._hotel_open(100)
        attention = self.env['hotel.shift'].with_user(self.ben)._hotel_attention
        self.assertFalse(attention())
        shift.opened_on = fields.Datetime.now() - timedelta(hours=20)
        self.assertEqual(attention()[0]['res_id'], shift.id)
        self._step('close', 100, user=self.ben)
        self.assertEqual((shift.user_id, shift.closed_by, shift.difference), (self.asha, self.ben, 0))
        self.assertFalse(attention())
        self.assertEqual(self.env['hotel.shift'].with_user(self.ben).search([]), shift)

    def test_the_drawer_of_the_shown_hotel(self):
        """With two hotels at hand the buttons work on the shift on the screen, not on the one of the current hotel."""
        other = self.env['res.company'].create({'name': 'Second Test Hotel'})
        self.env['account.chart.template'].try_loading('generic_coa', company=other, install_demo=False)
        self.env['account.journal']._hotel_setup_front_desk_cash()
        here = self.Shift._hotel_open(100)
        there = self.env['hotel.shift']._hotel_open(500, other)
        values = {'step': 'close', 'company_id': other.id, 'amount': 480}
        with self.assertRaises(AccessError):
            self.env['hotel.shift.wizard'].with_user(self.asha).create(values).action_confirm()
        self.asha.company_ids += other
        Wizard = self.env['hotel.shift.wizard'].with_user(self.asha).with_context(allowed_company_ids=(self.company + other).ids)
        wizard = Wizard.create(values)
        self.assertEqual((wizard.known_cash, wizard.difference), (500, -20))
        wizard.action_confirm()
        self.assertEqual((here.state, there.state, there.difference), ('open', 'closed', -20))

    def test_cash_moves_while_counting(self):
        shift = self.Shift._hotel_open(100)
        dialog = Form(self.env['hotel.shift.wizard'].with_user(self.asha).with_context(default_step='close'))
        dialog.amount = 100
        wizard = dialog.save()
        self.booking._hotel_register_payment(50, self.cash)
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertEqual(shift.state, 'open')

    def test_shift_closes_behind_an_open_payment_dialog(self):
        shift = self.Shift._hotel_open(100)
        dialog = Form(self.env['hotel.payment.wizard'].with_user(self.asha).with_context(default_booking_id=self.booking.id))
        dialog.journal_id = self.cash
        wizard = dialog.save()
        shift._hotel_close(90)
        with self.assertRaises(UserError, msg="Nobody counted for a new shift"):
            wizard.action_register()
        self.assertFalse(self.Shift._hotel_current())

    def test_cash_taken_on_an_invoice(self):
        """The bookkeeper's own payment dialog takes the same notes into the same drawer."""
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_id': self.guest.id, 'amount': 300, 'journal_id': self.cash.id})
        with self.assertRaises(UserError):
            payment.action_post()
        shift = self.Shift._hotel_open(100)
        payment.action_post()
        self.assertEqual(shift.expected_cash, 400)
        refund = payment.copy({'payment_type': 'outbound', 'amount': 401})
        self.assertFalse(refund.hotel_shift_id)
        with self.assertRaises(UserError, msg="Not more than there is"):
            refund.action_post()
        twice = payment.copy({'payment_type': 'outbound', 'amount': 250}) + payment.copy({'payment_type': 'outbound', 'amount': 250})
        with self.assertRaises(UserError, msg="Together they are too much"):
            twice.action_post()
        (refund + twice).unlink()
        shift._hotel_close(400)
        payment.action_draft()
        payment.action_post()
        self.assertEqual(payment.hotel_shift_id, shift, "A correction is not new cash")
        payment.action_cancel()
        self.assertEqual((shift.cash_taken, shift.expected_cash), (300, 400), "A closed shift keeps its figures")

    def test_values_from_the_browser_do_not_reach_the_shift(self):
        self.env['hotel.shift.wizard'].with_user(self.asha).with_context(
            default_user_id=self.ben.id, default_state='closed').create({'step': 'open', 'amount': 5}).action_confirm()
        self.assertEqual(self.Shift._hotel_current().user_id, self.asha)

    def test_reports(self):
        Report = self.env['ir.actions.report'].with_user(self.asha)
        self._step('open', 100)
        self.booking._hotel_register_payment(150, self.cash)
        self._step('out', 15, "Taxi for a guest")
        shift = self.Shift._hotel_current().with_user(self.asha)
        audit = Report.with_user(self.user)._render_qweb_html(
            'hotel_base.report_night_audit', [], data={'audit_date': str(self.today)})[0].decode()
        self.assertIn("A shift is still open", audit)
        shift.sudo()._hotel_close(230, "Safe key is in the drawer")
        html = Report._render_qweb_html('hotel_base.report_hotel_shift', shift.ids)[0].decode().replace('\N{ZERO WIDTH NO-BREAK SPACE}', '')
        for text in ("Asha", "Taxi for a guest", self.booking.name, "Safe key is in the drawer", "235.00", "-5.00"):
            self.assertIn(text, html)
        for user in (self.ben, new_test_user(self.env, 'shift_guest', groups='base.group_portal')):
            with self.assertRaises(AccessError):
                Report.with_user(user)._render_qweb_html('hotel_base.report_hotel_shift', shift.ids)

    def test_walkin_in_cash(self):
        when = (fields.Datetime.to_string(self._at(0, 15)), fields.Datetime.to_string(self._at(1, 12)))
        desk = self.env['hotel.frontdesk'].with_user(self.asha)
        self.assertFalse(desk.get_walkin_options(*when)['shift_open'])
        self.Shift._hotel_open(0)
        self.assertTrue(desk.get_walkin_options(*when)['shift_open'])
