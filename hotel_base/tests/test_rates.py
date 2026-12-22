from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestRates(TransactionCase):
    """Demand steps, their freeze at confirmation, stay rules and loyalty tiers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Line = cls.env['hotel.booking.line']
        cls.today = fields.Date.context_today(cls.Line)
        cls.env.company.write({'hotel_checkin_time': 14.0, 'hotel_checkout_time': 12.0, 'hotel_weekend_days': 'fri_sat'})
        product = cls.env['product.product'].create({
            'name': "Rates Night", 'type': 'service', 'hotel_product_type': 'room_night', 'list_price': 100.0,
            'taxes_id': [Command.clear()],
        })
        cls.room_type = cls.env['hotel.room.type'].create({'name': "Rates Room", 'product_id': product.id})
        cls.rooms = cls.env['hotel.room'].create([
            {'name': f"R{index}", 'room_type_id': cls.room_type.id} for index in range(10)])
        cls.plan = cls.env['product.pricelist'].create({'name': "Rates Plan", 'hotel_is_rate_plan': True})
        cls.env['hotel.rate.step'].create([
            {'pricelist_id': cls.plan.id, 'room_type_id': cls.room_type.id, 'threshold': 30, 'adjustment': 10},
            {'pricelist_id': cls.plan.id, 'room_type_id': cls.room_type.id, 'threshold': 60, 'adjustment': 20},
        ])
        cls.guest = cls.env['res.partner'].create({
            'name': "Rates Guest", 'hotel_id_type': 'passport', 'hotel_id_number': 'R1'})

    def _at(self, days, hour):
        return self.Line._hotel_datetime(self.today + timedelta(days=days), hour)

    def _book(self, start=20, nights=1, confirm=True, **vals):
        booking = self.env['hotel.booking'].create({
            'partner_id': self.guest.id, 'pricelist_id': self.plan.id,
            'line_ids': [Command.create({
                'room_type_id': self.room_type.id, 'check_in': self._at(start, 14), 'check_out': self._at(start + nights, 12)})],
            **vals,
        })
        if confirm:
            booking.action_confirm()
        return booking

    def _fill(self, start, rooms):
        for _index in range(rooms):
            self._book(start)

    def _price(self, start=20, nights=1):
        return self.room_type._hotel_quote(self._at(start, 14), self._at(start + nights, 12), self.plan)['total']

    # ------------------------------------------------------------------
    # Demand steps
    # ------------------------------------------------------------------
    def test_occupancy_steps(self):
        self.assertEqual(self._price(), 100)
        self._fill(20, 3)
        self.assertEqual(self._price(), 110, "30% booked: first step")
        self._fill(20, 3)
        self.assertEqual(self._price(), 120, "60% booked: the highest step met wins, steps do not add up")
        self.assertEqual(self._price(30), 100, "Another night is not affected")

    def test_steps_apply_to_every_night_of_a_stay(self):
        self._fill(21, 3)
        self.assertEqual(self._price(20, 2), 100 + 110)

    def test_room_type_steps_replace_general_ones(self):
        self.env['hotel.rate.step'].create({'pricelist_id': self.plan.id, 'threshold': 0, 'adjustment': 50})
        self.assertEqual(self._price(), 100, "The room type has its own occupancy steps: the hotel-wide one is ignored")
        other = self.env['hotel.room.type'].create({'name': "Other", 'product_id': self.room_type.product_id.id})
        self.assertEqual(other._hotel_quote(self._at(20, 14), self._at(21, 12), self.plan)['total'], 150)

    def test_last_minute_and_early_bird(self):
        self.env['hotel.rate.step'].create([
            {'pricelist_id': self.plan.id, 'kind': 'last_minute', 'threshold': 3, 'adjustment': -10},
            {'pricelist_id': self.plan.id, 'kind': 'early_bird', 'threshold': 30, 'adjustment': -5},
        ])
        self.assertEqual(self._price(1), 90)
        self.assertEqual(self._price(10), 100)
        self.assertEqual(self._price(40), 95)

    def test_quote_ignores_own_stay(self):
        booking = self._book(confirm=False)
        self._fill(20, 2)
        self.assertEqual(booking.line_ids._hotel_quote()['total'], 100, "2 other rooms (20%): the stay itself does not count")
        self._fill(20, 1)
        self.assertEqual(booking.line_ids._hotel_quote()['total'], 110)

    def test_price_frozen_at_confirmation(self):
        booking = self._book()
        self.assertEqual(booking.line_ids.price_total, 100)
        self._fill(20, 6)
        self.assertEqual(self._price(), 120)
        self.assertEqual(booking.line_ids.price_total, 100, "Demand does not change a confirmed stay")
        self.assertEqual(booking.line_ids._hotel_quote()['total'], 100)

    def test_extension_prices_only_new_nights(self):
        booking = self._book()
        self._fill(21, 6)
        booking.line_ids.check_out = self._at(22, 12)
        self.assertEqual(booking.line_ids.price_total, 100 + 120, "Kept night as agreed, new night at today's price")

    def test_step_validation(self):
        with self.assertRaises(ValidationError):
            self.env['hotel.rate.step'].create({'pricelist_id': self.plan.id, 'threshold': 120, 'adjustment': 5})

    # ------------------------------------------------------------------
    # Stay rules
    # ------------------------------------------------------------------
    def _rule(self, start, end, **vals):
        return self.env['hotel.stay.rule'].create({
            'room_type_id': self.room_type.id, 'date_from': self.today + timedelta(days=start),
            'date_to': self.today + timedelta(days=end), **vals})

    def test_minimum_stay_refused_and_overridden(self):
        self._rule(20, 25, min_stay=3)
        booking = self._book(20, 2, confirm=False)
        self.assertTrue(booking.stay_rule_warning)
        with self.assertRaisesRegex(UserError, "at least 3 nights"):
            booking.action_confirm()
        self._book(20, 3)
        self._book(18, 2)
        booking.stay_rules_override = True
        booking.action_confirm()
        self.assertEqual(booking.state, 'confirmed')

    def test_closed_to_arrival_and_departure(self):
        self._rule(20, 20, closed_arrival=True)
        self._rule(25, 25, closed_departure=True)
        with self.assertRaisesRegex(UserError, "closed to arrival"):
            self._book(20)
        self._book(21)
        with self.assertRaisesRegex(UserError, "closed to departure"):
            self._book(23, 2)

    def test_override_needs_manager(self):
        receptionist = new_test_user(self.env, 'rates_recep', groups='hotel_base.group_hotel_receptionist')
        manager = new_test_user(self.env, 'rates_manager', groups='hotel_base.group_hotel_manager')
        booking = self._book(confirm=False)
        with self.assertRaises(Exception):
            booking.with_user(receptionist).write({'stay_rules_override': True})
        booking.with_user(manager).write({'stay_rules_override': True})
        self.assertTrue(booking.sudo().stay_rules_override)

    def test_rate_calendar_rules(self):
        Rule = self.env['hotel.stay.rule']
        domain = [('room_type_id', '=', self.room_type.id)]
        self._rule(20, 30, min_stay=2)
        Rule.set_rate_calendar_rules(
            self.room_type.ids, self.today + timedelta(days=24), self.today + timedelta(days=26), closed_arrival=True)
        rules = Rule.search(domain, order='date_from')
        self.assertEqual(rules.mapped('min_stay'), [2, 0, 2], "The old rule is cut around the new range")
        self.assertTrue(rules[1].closed_arrival)
        Rule.set_rate_calendar_rules(self.room_type.ids, self.today + timedelta(days=24), self.today + timedelta(days=26))
        self.assertEqual(len(Rule.search(domain)), 2, "Everything off removes the rule")
        data = Rule.get_rate_calendar(self.today, 30, self.plan.id)
        row = next(row for row in data['rows'] if row['id'] == self.room_type.id)
        self.assertEqual(len(row['cells']), 30)
        self.assertEqual(row['cells'][22]['min_stay'], 2)

    # ------------------------------------------------------------------
    # Loyalty
    # ------------------------------------------------------------------
    def test_tiers_follow_completed_stays(self):
        Tier = self.env['hotel.loyalty.tier']
        Tier.search([]).write({'active': False})
        base, silver = Tier.create([{'name': "Base", 'sequence': 1}, {'name': "Silver", 'min_nights': 3, 'sequence': 2}])
        self.assertEqual(self.guest.hotel_tier_id, base)
        booking = self._book(1, 3)
        self.assertEqual(self.guest.hotel_nights, 0, "Only completed stays count")
        booking.write({'state': 'checked_out'})
        self.assertEqual((self.guest.hotel_nights, self.guest.hotel_stays), (3, 1))
        self.assertEqual(self.guest.hotel_tier_id, silver)
        Partner = self.env['res.partner']
        self.assertEqual(Partner.search([('hotel_tier_id', '=', silver.id), ('id', '=', self.guest.id)]), self.guest)
        self.assertFalse(Partner.search([('hotel_tier_id', '=', base.id), ('id', '=', self.guest.id)]))

    def test_member_rate_picked_on_booking(self):
        self.env['hotel.loyalty.tier'].search([]).write({'active': False})
        tier = self.env['hotel.loyalty.tier'].create({'name': "Member Test", 'pricelist_id': self.plan.id})
        self.assertEqual(self.guest.hotel_tier_id, tier)
        booking = self.env['hotel.booking'].new({'partner_id': self.guest.id})
        booking._onchange_partner_id_member_rate()
        self.assertEqual(booking.pricelist_id, self.plan)
