from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


class TestBooking(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Line = cls.env['hotel.booking.line']
        cls.today = fields.Date.context_today(cls.Line)
        cls.company = cls.env.company
        cls.company.write({
            'hotel_checkin_time': 14.0, 'hotel_checkout_time': 12.0, 'hotel_dayuse_grace_minutes': 30,
            'hotel_cancel_policy_id': False, 'hotel_early_checkin_product_id': False, 'hotel_late_checkout_product_id': False,
        })

        def night_product(name, price):
            return cls.env['product.product'].create({
                'name': name, 'type': 'service', 'hotel_product_type': 'room_night',
                'list_price': price, 'taxes_id': [Command.clear()],
            })

        duration = cls.env['product.attribute'].create({
            'name': 'Test Duration', 'create_variant': 'always',
            'value_ids': [
                Command.create({'name': '3 Hours', 'hotel_duration_hours': 3, 'default_extra_price': 60}),
                Command.create({'name': 'Extra Hour', 'hotel_is_extra_hour': True, 'default_extra_price': 15}),
            ],
        })
        cls.dayuse_tmpl = cls.env['product.template'].create({
            'name': 'Test Day Use', 'type': 'service', 'hotel_product_type': 'day_use', 'list_price': 0,
            'taxes_id': [Command.clear()],
            'attribute_line_ids': [Command.create({'attribute_id': duration.id, 'value_ids': [Command.set(duration.value_ids.ids)]})],
        })
        cls.deluxe = cls.env['hotel.room.type'].create({
            'name': 'Test Deluxe', 'product_id': night_product('Test Deluxe Night', 100).id,
            'dayuse_product_tmpl_id': cls.dayuse_tmpl.id, 'max_adults': 2, 'max_children': 1,
            'cleaning_buffer_minutes': 30,
        })
        cls.suite = cls.env['hotel.room.type'].create({
            'name': 'Test Suite', 'product_id': night_product('Test Suite Night', 250).id, 'max_adults': 3,
        })
        cls.room_1, cls.room_2 = cls.env['hotel.room'].create([
            {'name': 'T101', 'room_type_id': cls.deluxe.id},
            {'name': 'T102', 'room_type_id': cls.deluxe.id},
        ])
        cls.suite_room = cls.env['hotel.room'].create({'name': 'T201', 'room_type_id': cls.suite.id})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Test Guest', 'email': 'guest@example.com', 'hotel_id_type': 'passport', 'hotel_id_number': 'P1234',
        })
        cls.corporate = cls.env['res.partner'].create({'name': 'Test Corp', 'is_company': True})
        cls.service = cls.env['product.product'].create({
            'name': 'Test Laundry', 'type': 'service', 'hotel_product_type': 'service', 'list_price': 20,
            'taxes_id': [Command.clear()],
        })
        cls.journal = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        cls.policy = cls.env['hotel.cancel.policy'].create({
            'name': 'Test 7 days', 'free_cancel_days': 7, 'penalty_type': 'nights', 'penalty_value': 1,
            'noshow_penalty_type': 'percent', 'noshow_penalty_value': 50,
        })

    def _at(self, days, hour):
        return self.Line._hotel_datetime(self.today + timedelta(days=days), hour)

    def _book(self, check_in, check_out=None, room=None, room_type=None, confirm=True, booking_vals=None, **line_vals):
        booking = self.env['hotel.booking'].create({
            'partner_id': self.guest.id,
            'line_ids': [Command.create({
                'room_type_id': (room_type or (room and room.room_type_id) or self.deluxe).id,
                'room_id': room and room.id,
                'check_in': check_in,
                **({'check_out': check_out} if check_out else {}),
                **line_vals,
            })],
            **(booking_vals or {}),
        })
        if confirm:
            booking.action_confirm()
        return booking

    def _in_house(self, nights=1, **kwargs):
        booking = self._book(self._at(0, 14), self._at(nights, 12), room=self.room_1, **kwargs)
        booking.action_check_in()
        return booking

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------
    def test_double_booking_and_cleaning_buffer(self):
        booking = self._book(self._at(10, 14), room=self.room_1)
        self.assertEqual(booking.line_ids.check_out, self._at(11, 12), "Night stays default to the company check-out time")
        self.assertEqual(booking.line_ids.price_total, 100)
        with self.assertRaises(ValidationError):
            self._book(self._at(10, 18), self._at(12, 12), room=self.room_1)
        with self.assertRaises(ValidationError, msg="12:00 check-out + 30 min buffer blocks a 12:15 arrival"):
            self._book(self._at(11, 12.25), room=self.room_1, stay_type='day_use')
        # back-to-back after the buffer is fine
        self._book(self._at(11, 14), room=self.room_1)

    def test_room_type_inventory(self):
        self._book(self._at(10, 14), room_type=self.suite)
        with self.assertRaises(ValidationError):
            self._book(self._at(10, 14), room_type=self.suite)
        with self.assertRaises(ValidationError):
            self._book(self._at(10, 14), room=self.suite_room)

    def test_day_use_then_night_same_room(self):
        day_use = self._book(self._at(10, 8), room=self.room_1, stay_type='day_use')
        line = day_use.line_ids
        self.assertEqual(line.dayuse_product_id.product_tmpl_id, self.dayuse_tmpl)
        self.assertEqual(line.check_out, self._at(10, 11), "Day-use check-out follows the 3-hour slab")
        self.assertEqual(line.price_total, 60)
        night = self._book(self._at(10, 14), room=self.room_1)
        self.assertEqual(night.state, 'confirmed')

    def test_capacity(self):
        with self.assertRaises(ValidationError):
            self._book(self._at(10, 14), adults=3, confirm=False)
        self._book(self._at(10, 14), adults=3, extra_beds=1, confirm=False)

    # ------------------------------------------------------------------
    # Folio, night audit, check-out
    # ------------------------------------------------------------------
    def test_confirm_creates_folio(self):
        booking = self._book(self._at(10, 14))
        folio = booking.folio_id
        self.assertEqual(folio.state, 'sale')
        self.assertEqual(folio.partner_id, self.guest)
        self.assertEqual(folio.hotel_booking_id, booking)
        self.assertFalse(booking.hold_expiry)
        self.assertTrue(booking.message_ids.filtered(lambda m: 'Booking confirmed' in (m.subject or '')))

    def test_night_audit_posts_once(self):
        booking = self._in_house(nights=2)
        no_show = self._book(self._at(0, 14), room=self.room_2)
        expired = self._book(self._at(20, 14), confirm=False, booking_vals={
            'hold_expiry': fields.Datetime.now() - timedelta(hours=1)})

        Booking = self.env['hotel.booking']
        Booking._hotel_night_audit(self.today)
        Booking._hotel_night_audit(self.today)
        nights = booking.folio_id.order_line.filtered('hotel_booking_line_id')
        self.assertEqual(len(nights), 1, "The audit never posts the same night twice")
        self.assertEqual(nights.price_unit, 100)
        self.assertEqual(no_show.state, 'no_show')
        self.assertEqual(expired.state, 'cancelled')
        self.assertEqual(self.company.hotel_last_audit_date, self.today)

        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_in', "Unpaid balance blocks the check-out")
        self.assertEqual(len(booking.folio_id.order_line.filtered('hotel_booking_line_id')), 2)
        self.assertEqual(booking.amount_due, 200)
        booking._hotel_register_payment(200, self.journal)
        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_out')
        self.assertEqual(len(booking.folio_id.order_line.filtered('hotel_booking_line_id')), 2)
        self.assertEqual(self.room_1.housekeeping_state, 'dirty')
        invoice = booking.folio_id.invoice_ids
        self.assertEqual(invoice.amount_total, 200)
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual), "Payment reconciled with the invoice")

    def test_receptionist_full_stay(self):
        receptionist = new_test_user(self.env, login='hotel_recep', groups='hotel_base.group_hotel_receptionist')
        booking = self._book(self._at(0, 14), room=self.room_1, confirm=False).with_user(receptionist)
        booking.action_confirm()
        booking.action_check_in()
        booking._hotel_register_payment(100, self.journal)
        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_out')
        self.assertEqual(booking.folio_id.invoice_ids.payment_state, 'paid')

    def test_check_in_requires_id(self):
        self.guest.hotel_id_number = False
        booking = self._book(self._at(0, 14), room=self.room_1)
        with self.assertRaises(UserError):
            booking.action_check_in()

    def test_deposit_reconciled_with_final_invoice(self):
        booking = self._book(self._at(0, 14), self._at(2, 12), room=self.room_1)
        deposit = booking._hotel_register_payment(150, self.journal, memo="Deposit")
        self.assertEqual(deposit.hotel_booking_id, booking)
        self.assertEqual(booking.amount_paid, 150)
        booking.action_check_in()
        self.env['hotel.add.service.wizard'].create({
            'booking_id': booking.id, 'product_id': self.service.id,
        }).action_add()
        action = booking.action_check_out()
        self.assertEqual(action['res_model'], 'hotel.payment.wizard')
        wizard = self.env['hotel.payment.wizard'].with_context(action['context']).create({'journal_id': self.journal.id})
        self.assertEqual(wizard.amount, 70)
        wizard.action_register()
        self.assertEqual(booking.state, 'checked_out')
        invoice = booking.folio_id.invoice_ids
        self.assertEqual(invoice.amount_total, 220)
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual))
        self.assertTrue(deposit.is_reconciled)

    def test_corporate_split_invoices(self):
        booking = self._in_house(booking_vals={'bill_to_partner_id': self.corporate.id})
        self.env['hotel.add.service.wizard'].create({
            'booking_id': booking.id, 'product_id': self.service.id, 'quantity': 2,
        }).action_add()
        self.assertEqual(self._pay_and_check_out(booking), 40, "The guest settles the extras, not the company's room")
        self.assertEqual(booking.state, 'checked_out')
        invoices = booking.folio_id.invoice_ids
        self.assertEqual(len(invoices), 2)
        self.assertEqual(invoices.filtered(lambda m: m.partner_id == self.corporate).amount_total, 100)
        self.assertEqual(invoices.filtered(lambda m: m.partner_id == self.guest).amount_total, 40)
        self.assertEqual(set(invoices.mapped('state')), {'posted'})

    def _pay_and_check_out(self, booking):
        """Check out through the payment dialog; returns the amount it suggested."""
        wizard = Form(self.env['hotel.payment.wizard'].with_context(booking.action_check_out()['context'])).save()
        wizard.action_register()
        return wizard.amount

    def test_add_service_dialog(self):
        booking = self._in_house()
        dialog = Form(self.env['hotel.add.service.wizard'].with_context(default_booking_id=booking.id))
        dialog.product_id = self.service
        self.assertEqual(dialog.price_unit, 20)
        dialog.save().action_add()
        self.assertEqual(booking.amount_total, 20)
        for wrong in ({'quantity': 0}, {'price_unit': -5}):
            with self.assertRaises(UserError):
                self.env['hotel.add.service.wizard'].create(
                    {'booking_id': booking.id, 'product_id': self.service.id, **wrong}).action_add()

    def test_suggested_payment_includes_taxes(self):
        tax = self.env['account.tax'].create({'name': 'Test 10%', 'amount': 10, 'company_id': self.company.id})
        self.deluxe.product_id.taxes_id = tax
        booking = self._book(self._at(0, 14), self._at(2, 12), room=self.room_1)
        dialog = Form(self.env['hotel.payment.wizard'].with_context(default_booking_id=booking.id))
        self.assertEqual(dialog.amount, 220)
        dialog.save().action_register()
        booking.action_check_in()
        booking.action_check_out()
        self.assertEqual(booking.state, 'checked_out', "Nothing is left to pay")

    def test_past_arrival_needs_manager(self):
        booking = self._book(self._at(-2, 14), self._at(1, 12), room=self.room_1, confirm=False)
        receptionist = new_test_user(self.env, login='hotel_recep', groups='hotel_base.group_hotel_receptionist')
        with self.assertRaises(UserError):
            booking.with_user(receptionist).action_confirm()
        manager = new_test_user(self.env, login='hotel_boss', groups='hotel_base.group_hotel_manager')
        booking.with_user(manager).action_confirm()
        self.assertEqual(booking.state, 'confirmed')

    def test_day_use_extra_hours_at_checkout(self):
        booking = self._book(fields.Datetime.now() - timedelta(hours=5, minutes=-5), room=self.room_1, stay_type='day_use')
        booking.action_check_in()
        booking.bill_to_partner_id = self.corporate
        booking.action_check_out()
        lines = booking.folio_id.order_line
        self.assertEqual(sum(lines.mapped('price_subtotal')), 60 + 2 * 15, "3-hour slab plus 2 extra hours")

    def test_day_use_no_show_after_grace(self):
        late = self._book(fields.Datetime.now() - timedelta(minutes=45), stay_type='day_use')
        on_time = self._book(fields.Datetime.now() - timedelta(minutes=10), stay_type='day_use')
        self.env['hotel.booking']._cron_hourly()
        self.assertEqual(late.state, 'no_show')
        self.assertEqual(on_time.state, 'confirmed')

    # ------------------------------------------------------------------
    # Cancellation and no-show
    # ------------------------------------------------------------------
    def test_cancellation_penalty(self):
        booking = self._book(self._at(3, 14), self._at(5, 12), booking_vals={'cancel_policy_id': self.policy.id})
        wizard = self.env['hotel.booking.cancel.wizard'].create({'booking_id': booking.id})
        self.assertEqual(wizard.penalty, 100, "Inside the free period: one night is charged")
        wizard.action_cancel()
        self.assertEqual(booking.state, 'cancelled')
        self.assertEqual(booking.folio_id.invoice_ids.amount_total, 100)

        free = self._book(self._at(10, 14), booking_vals={'cancel_policy_id': self.policy.id})
        free.action_cancel()
        self.assertEqual(free.folio_id.state, 'cancel', "Free cancellation cancels the empty folio")

    def test_non_refundable_and_refund(self):
        policy = self.policy.copy({'free_cancel_days': 0, 'penalty_type': 'percent', 'penalty_value': 50})
        booking = self._book(self._at(30, 14), self._at(32, 12), booking_vals={'cancel_policy_id': policy.id})
        booking._hotel_register_payment(200, self.journal)
        booking.action_cancel()
        self.assertEqual(booking.folio_id.invoice_ids.amount_total, 100, "Never free, however early")
        self.assertEqual(booking.amount_due, -100)
        refund = Form(self.env['hotel.payment.wizard'].with_context(default_booking_id=booking.id)).save()
        self.assertEqual(refund.amount, -100, "The part above the charge is given back")
        self.assertEqual(refund.journal_id, self.journal, "the way it came, not out of the drawer")
        refund.action_register()
        self.assertEqual(booking.amount_due, 0)

    def test_overpayment_is_refused(self):
        booking = self._book(self._at(30, 14), self._at(32, 12))  # a 200 stay
        with self.assertRaises(UserError):
            booking._hotel_register_payment(250, self.journal)
        booking._hotel_register_payment(200, self.journal)
        self.assertEqual(booking.amount_paid, 200)
        self.assertEqual(booking.amount_to_pay, 0)

    def test_no_cent_left_over_with_taxes(self):
        self.deluxe.product_id.list_price = 137.7
        tax = self.env['account.tax'].create({'name': 'Test 15%', 'amount': 15, 'company_id': self.company.id})
        (self.deluxe.product_id | self.service).taxes_id = tax
        self.service.list_price = 40
        for bill_to, guest_pays in ((self.env['res.partner'], 362.71), (self.corporate, 46.0)):
            booking = self._in_house(nights=2, booking_vals={'bill_to_partner_id': bill_to.id})
            self.env['hotel.add.service.wizard'].create({'booking_id': booking.id, 'product_id': self.service.id}).action_add()
            self.assertEqual(booking.amount_stay, 362.71)
            self.assertAlmostEqual(self._pay_and_check_out(booking), guest_pays)
            own = booking.folio_id.invoice_ids.filtered(lambda move: move.partner_id == self.guest)
            self.assertTrue(own.currency_id.is_zero(own.amount_residual))
            self.assertTrue(own.currency_id.is_zero(booking.amount_to_pay))
            booking.line_ids.room_id.housekeeping_state = 'clean'

    def test_refund_only_what_was_paid_too_much(self):
        booking = self._book(self._at(30, 14), self._at(32, 12))  # a 200 stay
        booking._hotel_register_payment(50, self.journal)
        with self.assertRaises(UserError):
            booking._hotel_register_payment(-5, self.journal)
        booking.action_cancel()
        with self.assertRaises(UserError):
            booking._hotel_register_payment(-60, self.journal)
        booking._hotel_register_payment(-50, self.journal)
        self.assertEqual(booking.amount_paid, 0)

    def test_agreed_price_that_does_not_divide(self):
        booking = self._book(self._at(0, 14), self._at(3, 12), confirm=False)
        booking.line_ids.price_total = 100
        booking.action_confirm()
        booking.line_ids._hotel_post_nights(self.today + timedelta(days=3))
        self.assertEqual(booking.folio_id.amount_untaxed, 100)

    def test_day_close_lists_who_is_still_there(self):
        booking = self._in_house(nights=2)

        def in_house():
            return self.env['report.hotel_base.report_night_audit']._get_report_values(
                [], {'audit_date': fields.Date.to_string(self.today)})['in_house']
        self.assertIn(booking, in_house())
        self._pay_and_check_out(booking)
        self.assertNotIn(booking, in_house(), "Left early: not in the house tonight")

    def test_blacklisted_guest_needs_a_managers_override(self):
        self.guest.write({'hotel_is_blacklisted': True, 'hotel_blacklist_reason': 'Damage'})
        booking = self._book(self._at(0, 14), room=self.room_1, confirm=False)
        with self.assertRaises(UserError):
            booking.action_confirm()
        booking.blacklist_override = True
        booking.action_confirm()
        booking.blacklist_override = False
        with self.assertRaises(UserError, msg="Check-in asks again"):
            booking.action_check_in()

    def test_front_desk_cash_journal_is_the_default(self):
        self.env['account.journal']._hotel_setup_front_desk_cash()
        wizard = self.env['hotel.payment.wizard'].create({'booking_id': self._book(self._at(30, 14)).id})
        self.assertEqual(wizard.journal_id.code, 'HCSH')

    def test_receptionist_runs_the_front_desk_without_accounting_rights(self):
        receptionist = new_test_user(self.env, 'desk_rita', groups='hotel_base.group_hotel_receptionist')
        booking = self._in_house().with_user(receptionist)
        wizard_action = booking.action_check_out()
        wizard = self.env['hotel.payment.wizard'].with_user(receptionist).with_context(
            default_booking_id=booking.id, default_checkout=True).create({})
        self.assertEqual(wizard_action['res_model'], 'hotel.payment.wizard')
        wizard.action_register()
        self.assertEqual(booking.state, 'checked_out')
        invoice = booking.folio_id.invoice_ids
        self.assertEqual((invoice.state, invoice.payment_state), ('posted', 'paid'))
        self.assertTrue(invoice.with_user(receptionist).read(['name']), "Invoices can be read")
        with self.assertRaises(AccessError):
            invoice.with_user(receptionist).write({'ref': 'edited'})
        with self.assertRaises(AccessError):
            invoice.with_user(receptionist).button_draft()
        with self.assertRaises(AccessError):
            booking.deposit_payment_ids.with_user(receptionist).write({'memo': 'edited'})

    def test_night_audit_is_for_managers(self):
        receptionist = new_test_user(self.env, 'desk_audit', groups='hotel_base.group_hotel_receptionist')
        with self.assertRaises(AccessError):
            self.env['hotel.booking'].with_user(receptionist).action_run_night_audit()

    def test_manager_edits_hotel_settings_only(self):
        manager = new_test_user(self.env, 'mgr_settings', groups='hotel_base.group_hotel_manager')
        receptionist = new_test_user(self.env, 'desk_settings', groups='hotel_base.group_hotel_receptionist')
        company = self.company.with_user(manager)
        action = company.action_hotel_settings()
        self.assertEqual(action['res_id'], self.company.id)
        company.write({'hotel_checkin_time': 15.0, 'hotel_owner_report_emails': 'owner@hotel.test'})
        self.assertEqual(self.company.hotel_checkin_time, 15.0)
        with self.assertRaises(AccessError):
            company.write({'name': 'Renamed by a manager'})
        with self.assertRaises(AccessError):
            self.company.with_user(receptionist).write({'hotel_checkin_time': 9.0})

    def test_no_show_charge(self):
        booking = self._book(self._at(0, 14), self._at(2, 12), booking_vals={'cancel_policy_id': self.policy.id})
        booking.action_mark_no_show()
        self.assertEqual(booking.state, 'no_show')
        self.assertEqual(booking.folio_id.invoice_ids.amount_total, 100, "50% of a 200 stay")
        with self.assertRaises(UserError, msg="Not before the arrival date"):
            self._book(self._at(3, 14), self._at(4, 12)).action_mark_no_show()

    def test_no_show_not_before_the_arrival_day(self):
        booking = self._book(self._at(1, 14), room=self.room_1)
        with self.assertRaises(UserError):
            booking.action_mark_no_show()

    def test_check_in_waits_until_the_room_is_left(self):
        overdue = self._in_house()
        arrival = self._book(self._at(3, 14), room=self.room_2)
        line = arrival.line_ids
        line.write({'check_in': self._at(0, 14), 'check_out': self._at(1, 12)})
        line.room_id = False
        overdue.line_ids.write({'check_in': self._at(-2, 14), 'check_out': self._at(-1, 12)})
        line.room_id = self.room_1
        self.guest.hotel_id_number = 'ID-1'
        self.assertIn("has not left", arrival.next_step)
        with self.assertRaises(ValidationError):
            arrival.action_check_in()

    def test_one_room_once_in_a_booking(self):
        stay = {'room_type_id': self.deluxe.id, 'room_id': self.room_1.id,
                'check_in': self._at(5, 14), 'check_out': self._at(6, 12)}
        with self.assertRaises(ValidationError):
            self.env['hotel.booking'].create({
                'partner_id': self.guest.id, 'line_ids': [Command.create(dict(stay)), Command.create(dict(stay))]})

    # ------------------------------------------------------------------
    # Room move and stay change
    # ------------------------------------------------------------------
    def test_room_move(self):
        booking = self._book(self._at(10, 14), self._at(12, 12), room=self.room_1)
        self._book(self._at(11, 14), room=self.room_2)
        line = booking.line_ids
        wizard = self.env['hotel.room.move.wizard'].create({'line_id': line.id, 'room_id': self.suite_room.id})
        self.assertNotIn(self.room_2, wizard.available_room_ids, "Partially overlapping room is not offered")
        with self.assertRaises(ValidationError):
            line.room_id = self.room_2

        wizard.write({'room_type_id': self.suite.id, 'room_id': self.suite_room.id})
        wizard.action_move()
        self.assertEqual(line.room_id, self.suite_room)
        self.assertEqual(line.price_total, 200, "Without re-pricing the agreed price is kept")

        line.room_id = False
        self.env['hotel.room.move.wizard'].create({
            'line_id': line.id, 'room_type_id': self.suite.id, 'room_id': self.suite_room.id, 'reprice': True,
        }).action_move()
        self.assertEqual(line.price_total, 500)

    def test_extend_stay(self):
        booking = self._book(self._at(10, 14), room=self.room_1)
        blocker = self._book(self._at(12, 14), room=self.room_1)
        wizard = self.env['hotel.stay.change.wizard'].create({'line_id': booking.line_ids.id})
        wizard.check_out = self._at(12, 12)
        self.assertEqual(wizard.price_total, 200)
        wizard.action_apply()
        self.assertEqual(booking.line_ids.price_total, 200)
        wizard = self.env['hotel.stay.change.wizard'].create({
            'line_id': booking.line_ids.id, 'check_out': self._at(13, 12)})
        with self.assertRaises(ValidationError):
            wizard.action_apply()
        self.assertTrue(blocker.line_ids.room_id)

    def test_auto_assign_rooms(self):
        booking = self._book(self._at(10, 14), confirm=False)
        booking.line_ids.copy({'booking_id': booking.id})
        booking.action_auto_assign_rooms()
        self.assertEqual(booking.line_ids.room_id, self.room_1 | self.room_2)

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------
    def test_reports_render(self):
        booking = self._in_house()
        country = self.env.ref('base.fr')
        self.guest.hotel_nationality_id = country if country != self.company.country_id else self.env.ref('base.de')
        Report = self.env['ir.actions.report']
        for report in ('report_hotel_booking_confirmation', 'report_hotel_registration_card',
                       'report_hotel_bill'):
            html = Report._render_qweb_html(f'hotel_base.{report}', booking.ids)[0]
            self.assertIn(booking.name.encode(), html)
        self.assertIn(b'hotel_bill_extra_charges', Report._render_qweb_html('hotel_base.report_hotel_bill', booking.ids)[0])
        record = booking.foreign_guest_ids
        for report in ('report_hotel_form_c', 'report_hotel_foreign_guests'):
            self.assertIn(booking.name.encode(), Report._render_qweb_html(f'hotel_base.{report}', record.ids)[0])
        html = Report._render_qweb_html('hotel_base.report_night_audit', [], data={'audit_date': str(self.today)})[0]
        self.assertIn(b'Day Close', html)

    def test_screen_facts(self):
        """What the booking header, the cards and the room card show."""
        booking = self._book(self._at(0, 14), self._at(2, 12), room=self.room_1)
        self.assertEqual(booking.display_name, f"Test Guest · {booking.name}")
        self.assertEqual((booking.nights, booking.unassigned_count, booking.room_ids), (2, 0, self.room_1))
        booking._hotel_register_payment(50, self.journal)
        self.assertEqual((booking.amount_stay, booking.amount_to_pay), (200, 150), "Nights to come count as well")
        self.assertEqual(self.room_1.guest_id, self.guest)
        self.assertFalse(self.room_2.current_booking_id)

        Booking = self.env['hotel.booking']
        self.assertEqual(Booking._group_expand_state([], []), ['draft', 'confirmed', 'checked_in', 'checked_out'])
        self.assertEqual(Booking._group_expand_state(['no_show'], [('state', '=', 'no_show')]), ['no_show'])

    # ------------------------------------------------------------------
    # Guest messages
    # ------------------------------------------------------------------
    def _sent(self, booking):
        return booking.sent_template_ids.mapped('name')

    def test_guest_messages_once_and_switchable(self):
        booking = self._book(self._at(0, 14), room=self.room_1)
        self.assertEqual(len(booking.sent_template_ids), 1, "Confirmation goes out on confirm")
        count = len(booking.message_ids)
        booking._hotel_send_guest_message('confirmation')
        self.assertEqual(len(booking.message_ids), count, "Never twice")
        self.company.hotel_msg_welcome = False
        booking.action_check_in()
        self.assertEqual(len(booking.sent_template_ids), 1, "Welcome is switched off")
        self.company.hotel_msg_welcome = True
        booking._hotel_send_guest_message('welcome')
        self.assertEqual(len(booking.sent_template_ids), 2)

    def test_cancellation_and_thankyou_messages(self):
        booking = self._book(self._at(5, 14), room=self.room_1)
        booking.action_cancel()
        self.assertIn(self.env.ref('hotel_base.mail_template_hotel_cancellation'), booking.sent_template_ids)
        stay = self._in_house()
        stay._hotel_register_payment(100, self.journal)
        stay.action_check_out()
        self.assertIn(self.env.ref('hotel_base.mail_template_hotel_thankyou'), stay.sent_template_ids)

    def test_prearrival_cron(self):
        template = self.env.ref('hotel_base.mail_template_hotel_prearrival')
        soon = self._book(self._at(2, 14), room=self.room_1)
        far = self._book(self._at(20, 14), room=self.room_2)
        self.env['hotel.booking']._cron_hourly()
        self.assertIn(template, soon.sent_template_ids)
        self.assertNotIn(template, far.sent_template_ids)
        count = len(soon.message_ids)
        self.env['hotel.booking']._cron_hourly()
        self.assertEqual(len(soon.message_ids), count, "Pre-arrival is sent once")

    def test_online_checkin_window_and_card(self):
        booking = self._book(self._at(10, 14), room=self.room_1)
        self.assertFalse(booking._hotel_online_checkin_open())
        self.company.hotel_online_checkin_days = 10
        self.assertTrue(booking._hotel_online_checkin_open())

    def test_checkin_after_online_gives_card(self):
        booking = self._book(self._at(0, 14), room=self.room_1)
        self.assertFalse(booking.action_check_in(), "No card to print when not checked in online")
        other = self._book(self._at(0, 14), room=self.room_2)
        other.online_checkin_date = fields.Datetime.now()
        self.assertEqual(other.with_context(discard_logo_check=True).action_check_in()['type'], 'ir.actions.report')

    def test_whatsapp_link(self):
        booking = self._book(self._at(5, 14), room=self.room_1)
        with self.assertRaises(UserError):
            booking.action_whatsapp()
        self.guest.phone = '+91 98765-43210'
        url = booking.action_whatsapp()['url']
        self.assertTrue(url.startswith('https://wa.me/919876543210?text='))


@tagged('post_install', '-at_install')
class TestStaffMenus(TransactionCase):
    """After every hotel module is installed: each one hides the apps hotel staff do not need."""

    def test_staff_see_only_what_they_need(self):
        receptionist = new_test_user(self.env, 'desk_menus', groups='hotel_base.group_hotel_receptionist')
        manager = new_test_user(self.env, 'mgr_menus', groups='hotel_base.group_hotel_manager')
        Menu = self.env['ir.ui.menu']
        names = lambda user: {menu.name for menu in Menu.with_user(user).browse(Menu.with_user(user)._visible_menu_ids()) if not menu.parent_id}
        self.assertTrue({'Hotel'} <= names(receptionist))
        self.assertFalse(names(receptionist) & {'Apps', 'Invoicing', 'Sales', 'Website', 'Dashboards', 'Maintenance'})
        self.assertFalse(names(manager) & {'Apps', 'Sales'})
        self.assertTrue({'Hotel', 'Invoicing'} <= names(manager))
