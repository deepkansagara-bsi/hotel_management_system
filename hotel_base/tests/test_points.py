from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .test_frontdesk import FrontdeskCommon


@tagged('post_install', '-at_install')
class TestPoints(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['account.journal']._hotel_setup_front_desk_cash()
        cls.env['loyalty.program']._hotel_setup_points()
        cls.program = {kind: cls.env['loyalty.program']._hotel_program(kind, cls.company)
                       for kind in ('points', 'gift', 'offer')}
        journals = cls.env['account.journal']
        cls.cash = journals.search([('code', '=', 'HCSH'), ('company_id', '=', cls.company.id)])
        cls.bank = journals.search([('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        cls.guest.email = 'asha@example.com'
        cls.friend = cls.env['res.partner'].create({
            'name': 'Ravi Kumar', 'email': 'ravi@example.com', 'hotel_id_type': 'national_id', 'hotel_id_number': 'RK-7'})

    def _balance(self, partner=None):
        return (partner or self.guest).with_company(self.company)._hotel_points()['points']

    def _give(self, points, partner=None):
        folio = self.env['sale.order'].create({'partner_id': (partner or self.guest).id, 'company_id': self.company.id})
        (partner or self.guest)._hotel_give_points(self.company, points, "Test", folio)
        return (partner or self.guest).with_company(self.company)._hotel_points()['card']

    def _leave(self, booking, journal=None):
        """Pay what is asked and check out."""
        action = booking.action_check_out()
        if action:
            wizard = self.env['hotel.payment.wizard'].with_context(action['context']).create(
                {'journal_id': (journal or self.bank).id})
            wizard.action_register()
        self.assertEqual(booking.state, 'checked_out')

    def test_programs_once_per_hotel_and_values_from_settings(self):
        self.env['loyalty.program']._hotel_setup_points()
        self.assertEqual(self.env['loyalty.program'].search_count(
            [('company_id', '=', self.company.id), ('hotel_kind', '!=', False)]), 3)
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.program['points'].copy({'hotel_kind': 'points'}).flush_recordset()
            self.env.cr.execute("UPDATE loyalty_program SET hotel_kind = 'points' WHERE id != %s AND company_id = %s",
                                (self.program['points'].id, self.company.id))
        for name in ('hotel_points_block', 'hotel_points_block_value'):
            with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
                self.company.write({name: 0})
        self.company.with_user(self.user).write({'hotel_points_per_amount': 2, 'hotel_points_block_value': 10})
        points = self.program['points']
        self.assertEqual((points.rule_ids.reward_point_amount, points.reward_ids.discount), (2, 0.1))
        account = self.env.ref('hotel_base.product_hotel_gift_voucher').with_company(self.company).property_account_income_id
        self.assertEqual(account.account_type, 'liability_current')
        self.assertFalse(any(program.sale_ok or program.portal_visible for program in self.program.values()))

    def test_points_once_at_check_out_for_what_was_paid(self):
        booking = self._book(self.r101, 0, 2, 'checked_in')
        self.assertFalse(booking.folio_id.coupon_point_ids, "No program applies itself to a folio")
        self.assertFalse(booking.folio_id.applied_coupon_ids)
        booking._hotel_add_service(self.env['product.product'].create(
            {'name': 'Laundry', 'type': 'service', 'taxes_id': False}), 1, 30.5)
        self._leave(booking)
        nights = sum(booking.folio_id.order_line.mapped('price_subtotal'))
        self.assertEqual(self._balance(), int(nights))
        booking._hotel_give_stay_points()
        self.assertEqual(self._balance(), int(nights), "Once")
        card = self.guest.with_company(self.company)._hotel_points()['card']
        self.assertEqual(card.history_ids.mapped('issued'), [int(nights)])

    def test_points_come_back_with_a_credit_note(self):
        booking = self._book(self.r101, 0, 1, 'checked_in')
        self._leave(booking)
        earned = self._balance()
        invoice = booking.folio_id.invoice_ids
        reversal = self.env['account.move.reversal'].with_context(active_model='account.move', active_ids=invoice.ids).create(
            {'journal_id': invoice.journal_id.id})
        refund = self.env['account.move'].browse(reversal.refund_moves()['res_id'])
        self.assertEqual(self._balance(), earned, "A draft credit note changes nothing")
        refund.action_post()
        self.assertEqual(self._balance(), 0)

    def test_use_points_on_the_bill_once_and_never_more_than_is_left(self):
        self._give(6000)  # worth 300
        booking = self._book(self.r101, 0, 2)  # 200 still to be posted
        card = self.guest.with_company(self.company)._hotel_points()['card']
        self.assertEqual(booking.amount_to_pay, 200)
        dialog = self.env['hotel.reward.wizard'].with_user(self.user).with_context(default_booking_id=booking.id).create({})
        self.assertEqual((dialog.points, dialog.points_worth, dialog.to_pay), (6000, 300, 200))
        dialog.action_use_points()
        self.assertEqual((booking.amount_to_pay, self._balance(), booking.hotel_rewards_amount), (0, 2000, 200))
        line = booking.folio_id.order_line
        self.assertEqual((line.price_total, line.points_cost, line.coupon_id), (-200, 4000, card))
        with self.assertRaises(UserError, msg="Nothing left to pay"):
            booking._hotel_use_card(card)
        booking.action_check_in()
        self.env['hotel.booking']._hotel_night_audit(self.today)
        self.assertEqual((booking.amount_to_pay, booking.hotel_rewards_amount, line.price_total), (0, 200, -200),
                         "The night audit adds nights and keeps the discount")
        booking.folio_id._recompute_prices()
        self.assertEqual(line.price_total, -200)
        booking.action_check_out()
        self.assertEqual((booking.state, self._balance()), ('checked_out', 2000), "Paid with points: no new points")
        self.assertEqual(booking.folio_id.invoice_ids.amount_total, 0)

    def test_cancelled_booking_gives_points_back(self):
        card = self._give(1000)
        booking = self._book(self.r101, 5, 2)
        booking._hotel_use_card(card)
        self.assertEqual((self._balance(), booking.amount_to_pay), (0, 150))
        booking.action_cancel()
        self.assertEqual((self._balance(), booking.amount_to_pay), (1000, 0))
        self.assertEqual(len(card.history_ids), 1, "Only the line that gave them")

    def test_a_cancellation_charge_keeps_only_what_pays_it(self):
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Sorry", amount=150)
        booking = self._book(self.r101, 5, 2)
        booking._hotel_use_card(card)
        self.assertEqual(card.points, 0)
        booking.action_cancel(penalty=100)
        self.assertEqual((card.points, booking.amount_to_pay), (50, 0))
        self.assertEqual(booking.folio_id.invoice_ids.amount_total, 0)

    def test_held_before_the_folio_and_given_back(self):
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Sorry", amount=60)
        first, second = self._book(self.r101, 5, 1, 'draft'), self._book(self.r102, 5, 1, 'draft')
        first._hotel_use_card(card)
        self.assertEqual((card.points, first.amount_to_pay, first.amount_stay), (0, 40, 40))
        with self.assertRaises(UserError, msg="Not twice"):
            second._hotel_use_card(card)
        first.action_cancel()
        self.assertEqual((card.points, first.hotel_rewards_held), (60, False))
        second._hotel_use_card(card)
        second.action_confirm()
        self.assertEqual((card.points, second.amount_to_pay, second.hotel_rewards_amount), (0, 40, 60))
        self.assertFalse(second.hotel_rewards_held)
        second.action_cancel()
        self.assertEqual(card.points, 60)

    def test_percent_voucher_is_used_once(self):
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Birthday", percent=15)
        self.assertTrue(card.code.startswith('HV-'))
        booking = self._book(self.r101, 5, 2)
        self.assertEqual(booking._hotel_use_card(card), 30)
        self.assertEqual((card.points, booking.amount_to_pay), (0, 170))
        with self.assertRaises(UserError):
            self._book(self.r102, 5, 1)._hotel_use_card(card)

    def test_percent_voucher_follows_the_rooms(self):
        voucher = self.env['loyalty.program'].with_company(self.company)._hotel_voucher
        for state, number in (('confirmed', self.r101), ('draft', self.r102)):  # on the folio, and still held
            card = voucher(self.guest, "Birthday", percent=15)
            booking = self._book(number, 5, 2, state)
            booking._hotel_use_card(card)
            line = booking.line_ids
            check_out = line.check_out
            line.check_out = check_out - timedelta(days=1)
            self.assertEqual((booking.hotel_rewards_amount, booking.amount_to_pay), (15, 85), state)
            line.check_out = check_out
            self.assertEqual((booking.hotel_rewards_amount, booking.amount_to_pay, card.points), (30, 170, 0), state)

    def test_points_give_way_to_a_percent_voucher_on_a_shorter_stay(self):
        points = self._give(3000)  # worth 150
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Birthday", percent=15)
        booking = self._book(self.r101, 0, 2, 'checked_in')
        booking._hotel_use_card(points)
        booking._hotel_use_card(card)
        booking.line_ids.check_out -= timedelta(days=1)
        booking.action_check_out()
        self.assertEqual((booking.state, booking.hotel_rewards_amount, card.points), ('checked_out', 100, 0))
        self.assertEqual(self._balance(), 3000 - 1700, "15 off by the voucher, 85 in points")

    def test_only_the_hotels_steps_change_balances(self):
        desk = new_test_user(
            self.env, 'points_desk', groups='hotel_base.group_hotel_receptionist', company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        card = self._give(1000)
        mine = card.with_user(desk)
        for values in ({'points': 5000}, {'partner_id': self.friend.id}, {'expiration_date': False}):
            with self.assertRaises(AccessError):
                mine.write(values)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['loyalty.card.update.balance'].with_user(desk).create(
                {'card_id': card.id, 'new_balance': 5000, 'description': 'More'}).action_update_card_point()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['loyalty.card'].with_user(desk).create(
                {'program_id': card.program_id.id, 'partner_id': self.friend.id, 'points': 5000})
        held = {'hotel_rewards_held': [{'card': card.id, 'points': 5000, 'amount': 0}]}
        with self.assertRaises(AccessError):
            self._book(self.r102, 5, 1, 'draft').with_user(desk).write(held)
        mine.with_user(self.user).write({'points': 1000})
        # normal work of the desk goes on: use, give back, use, cancel the folio
        booking = self._book(self.r101, 0, 1)
        dialog = self.env['hotel.reward.wizard'].with_user(desk).with_context(default_booking_id=booking.id).create({})
        dialog.action_use_points()
        dialog.action_give_back()
        self.assertEqual(self._balance(), 1000)
        dialog.action_use_points()
        line = booking.folio_id.order_line.filtered('coupon_id')
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            line.with_user(desk).write({'points_cost': -5000})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            line.with_user(desk).copy({'order_id': booking.folio_id.id, 'coupon_id': card.id, 'reward_id': line.reward_id.id,
                                       'points_cost': -5000})
        booking.folio_id.with_user(desk)._action_cancel()
        self.assertEqual(self._balance(), 1000)
        stay = self._book(self.r102, 0, 1, 'checked_in')
        stay.with_user(desk)._hotel_use_card(card)
        self._leave(stay.with_user(desk))

    def test_a_bill_reversed_completely_gives_everything_back(self):
        voucher = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.friend, "Sorry", amount=40)
        for spent_by_inviter in (False, True):
            with self.subTest(spent_by_inviter=spent_by_inviter), self.env.cr.savepoint() as savepoint:
                booking = self._book(self.r101, 0, 1, 'draft')
                booking.write({'partner_id': self.friend.id, 'referred_by_id': self.guest.id})
                booking.action_check_in()
                booking._hotel_use_card(voucher)
                self._leave(booking)
                if spent_by_inviter:
                    self.guest.with_company(self.company)._hotel_points()['card'].points -= 500
                invoice = booking.folio_id.invoice_ids
                invoice._reverse_moves([{'ref': 'Complaint'}]).action_post()
                self.assertEqual((voucher.points, self._balance(self.friend), self._balance()), (40, 0, 0))
                taken = self.guest.with_company(self.company)._hotel_points()['card'].history_ids.filtered(
                    lambda history: history.issued < 0)
                self.assertEqual(bool(taken), not spent_by_inviter)
                savepoint.close(rollback=True)

    def test_a_corrected_bill_gives_nothing_back(self):
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Sorry", amount=40)
        booking = self._book(self.r101, 0, 1, 'checked_in')
        booking._hotel_use_card(card)
        self._leave(booking)
        points = self._balance()
        invoice = booking.folio_id.invoice_ids
        self.env['account.move.reversal'].with_context(active_model='account.move', active_ids=invoice.ids).create(
            {'journal_id': invoice.journal_id.id}).modify_moves()
        self.assertEqual((card.points, self._balance()), (0, points))

    def test_a_voucher_whose_money_goes_back_is_worth_less(self):
        sell = self.env['hotel.reward.wizard'].with_user(self.user).create(
            {'partner_id': self.friend.id, 'amount': 150, 'to_name': 'Asha', 'journal_id': self.bank.id})
        card = self.env['loyalty.card'].browse(sell.action_sell()['res_id'])
        self._book(self.r101, 0, 1, 'checked_in')._hotel_use_card(card)  # 100 spent
        card.order_id.invoice_ids._reverse_moves([{'ref': 'Money back'}]).action_post()
        self.assertEqual(card.points, 0)
        self.assertIn('spent already', card.order_id.message_ids[0].body)

    def test_a_voucher_paid_by_bank_transfer_is_issued(self):
        order = self.env['sale.order']._hotel_new_voucher(self.company, self.friend, 150, 'Asha')
        with self.assertRaises(UserError, msg="No money yet"):
            order.action_hotel_issue_voucher()
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()

        def pay(**values):
            self.env['account.payment.register'].with_context(active_model='account.move', active_ids=invoice.ids).create(
                {'journal_id': self.bank.id, **values}).action_create_payments()

        pay(amount=1)
        with self.assertRaises(UserError, msg="Paid only in part"):
            order.action_hotel_issue_voucher()
        self.assertIn(order.id, [item['res_id'] for item in self.env['sale.order']._hotel_attention()])
        pay()
        item = next(item for item in self.env['sale.order'].with_user(self.user)._hotel_attention() if item['res_id'] == order.id)
        order.with_user(self.user).action_hotel_issue_voucher()
        self.assertEqual((item['action']['method'], order.hotel_voucher_id.points), ('action_hotel_issue_voucher', 150))
        self.assertFalse(self.env['sale.order'].with_user(self.user)._hotel_attention())

    def test_a_hotel_that_gets_its_chart_has_its_programs(self):
        company = self.env['res.company'].create({'name': 'Second Hotel'})
        self.env['account.chart.template'].try_loading('generic_coa', company=company, install_demo=False)
        self.assertEqual(self.env['loyalty.program'].search_count(
            [('company_id', '=', company.id), ('hotel_kind', '!=', False)]), 3)
        self.assertEqual(self.env['hotel.offer'].search_count([('company_id', '=', company.id)]), 3)

    def test_the_buttons_say_what_they_do(self):
        booking = self.env['hotel.booking'].get_view(view_type='form')['arch']
        self.assertIn('string="Points and Vouchers"', booking)
        dialog = self.env.ref('hotel_base.hotel_reward_wizard_view_use').arch
        self.assertIn('string="Give Back to Guest"', dialog)

    def test_given_voucher_is_for_that_guest_and_runs_out(self):
        card = self.env['loyalty.program'].with_company(self.company)._hotel_voucher(self.guest, "Sorry", amount=20)
        other = self._book(self.r101, 5, 1)
        other.partner_id = self.friend
        with self.assertRaises(UserError):
            other._hotel_use_card(card)
        card.expiration_date = fields.Date.subtract(self.today, days=1)
        self.assertTrue(card._hotel_refusal(self.guest))

    def test_gift_voucher_sold_at_the_desk_is_a_debt_until_used(self):
        account = self.env.ref('hotel_base.product_hotel_gift_voucher').with_company(self.company).property_account_income_id

        def balance(domain):
            return -sum(self.env['account.move.line'].search(
                [('company_id', '=', self.company.id), ('parent_state', '=', 'posted'), *domain]).mapped('balance'))

        def income():
            return balance([('account_id.account_type', 'in', ('income', 'income_other'))])
        receptionist = new_test_user(
            self.env, 'points_rita', groups='hotel_base.group_hotel_receptionist', company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        sell = self.env['hotel.reward.wizard'].with_user(receptionist).create({
            'partner_id': self.friend.id, 'amount': 150, 'to_name': 'Asha', 'journal_id': self.cash.id})
        with self.assertRaises(UserError, msg="Cash needs an open shift"), self.env.cr.savepoint():
            sell.action_sell()
        self.env['hotel.shift'].with_user(receptionist)._hotel_open(0, self.company)
        action = sell.action_sell()
        card = self.env['loyalty.card'].browse(action['res_id'])
        self.assertEqual((card.points, card.hotel_kind, card.partner_id), (150, 'gift', self.friend))
        order = card.order_id
        self.assertEqual((order.state, order.invoice_ids.payment_state), ('sale', 'paid'))
        self.assertEqual(self.env['hotel.shift']._hotel_current(self.company).expected_cash, 150)
        self.assertEqual((balance([('account_id', '=', account.id)]), income()), (150, 0))
        # the day close and the shift report list the money of the voucher, once
        audit = self.env['report.hotel_base.report_night_audit'].with_user(self.user)._get_report_values(
            [], {'audit_date': fields.Date.to_string(self.today)})
        [payment] = audit['payments'].filtered('hotel_voucher_order_id')
        self.assertEqual((payment.amount, payment._hotel_for()), (150, f'Gift voucher {order.name}'))
        shift = self.env['hotel.shift']._hotel_current(self.company)
        for report, ids in (('hotel_base.report_night_audit', []), ('hotel_base.report_hotel_shift', shift.ids)):
            html = self.env['ir.actions.report'].with_user(self.user)._render_qweb_html(report, ids)[0]
            self.assertIn(f'Gift voucher {order.name}', html.decode())
        # used in parts: the income appears then, once
        booking = self._book(self.r101, 0, 1, 'checked_in')
        booking._hotel_use_card(card)
        self.assertEqual((card.points, booking.amount_to_pay), (50, 0))
        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_out')
        self.assertEqual((balance([('account_id', '=', account.id)]), income()), (50, 100))

    def test_friend_code_rewards_both_after_the_first_stay(self):
        code = self.guest.hotel_referral_code
        Booking = self.env['hotel.booking']
        self.assertEqual(Booking._hotel_code(code.lower(), self.friend, self.company)[:2], ('friend', self.guest))
        self.assertFalse(Booking._hotel_code(code, self.guest, self.company)[0], "Not for oneself")
        self.assertFalse(Booking._hotel_code(code[:-1] + ('0' if code[-1] != '0' else '1'), self.friend, self.company)[0])
        booking = self._book(self.r101, 0, 1, 'draft')
        booking.write({'partner_id': self.friend.id, 'referred_by_id': self.guest.id})
        booking.action_check_in()
        self._leave(booking)
        self.assertEqual(self._balance(), 500)
        self.assertEqual(self._balance(self.friend), 500 + 100)
        self.assertFalse(Booking._hotel_code(code, self.friend, self.company)[0], "They have stayed before")
        again = self._book(self.r102, 0, 1, 'draft')
        again.write({'partner_id': self.friend.id, 'referred_by_id': self.guest.id})
        again.action_check_in()
        self._leave(again)
        self.assertEqual(self._balance(), 500, "Once per friend")

    def test_rights(self):
        card = self._give(100)
        for groups in ('base.group_portal', 'base.group_public'):
            outsider = new_test_user(self.env, f'out_{groups[-6:]}', groups=groups)
            with self.assertRaises(AccessError):
                card.with_user(outsider).read(['code'])
            with self.assertRaises(AccessError):
                self.guest.with_user(outsider)._hotel_points()
            with self.assertRaises(AccessError):
                self.env['hotel.reward.wizard'].with_user(outsider).create({})
        cleaner = new_test_user(self.env, 'points_maria', groups='base.group_user')
        with self.assertRaises(AccessError):
            card.with_user(cleaner).read(['code'])
        other = self.env['res.company'].create({'name': 'Other Hotel'})
        foreign = new_test_user(self.env, 'points_far', groups='hotel_base.group_hotel_receptionist',
                                company_id=other.id, company_ids=[Command.set(other.ids)])
        self.assertFalse(self.env['loyalty.card'].with_user(foreign).search([('id', '=', card.id)]))
        with self.assertRaises(AccessError):
            self._book(self.r101, 5, 1).with_user(foreign).check_access('write')
