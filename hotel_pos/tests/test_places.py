from datetime import timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTableBooking(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.floor = cls.env['restaurant.floor'].create({'name': 'Test room', 'table_ids': [
            Command.create({'table_number': number, 'seats': seats}) for number, seats in ((1, 6), (2, 2), (3, 4))]})
        cls.outlet, cls.other = cls.env['hotel.activity'].create([{
            'name': name, 'kind': 'table', 'floor_ids': [Command.set(cls.floor.ids)], 'max_people': 20, 'minutes': 90, 'interval': 30,
            **{f'hours_{day}': '18:00-23:00' for day in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')},
        } for name in ('Test dinner', 'Test supper')])
        cls.guest = cls.env['res.partner'].create({'name': 'Hungry Guest'})
        cls.day = cls.outlet._hotel_today() + timedelta(days=2)
        cls.start = cls.outlet._hotel_times(cls.day, 2)[2]['start']  # 19:00

    def _reserve(self, people, outlet=None, **values):
        return self.env['hotel.reservation'].create({
            'activity_id': (outlet or self.outlet).id, 'guest_name': f'Party of {people}', 'start': self.start, 'people': people, **values})

    def test_the_smallest_table_that_fits(self):
        self.assertEqual(self.outlet._hotel_largest(), 10, "the two largest tables together")
        two = self._reserve(2)
        self.assertEqual((two.table_ids.table_number, two.price_unit, two.payment), (2, 0, 'free'))
        self.assertEqual(two.place, 'Table 2')
        walk = self.env['hotel.activity'].create({'name': 'Test walk', 'places': 2})
        self.assertFalse(self.env['hotel.reservation'].create(
            {'activity_id': walk.id, 'guest_name': 'Walker', 'start': self.start}).place, "no table, nothing shown")
        three = self._reserve(3, self.other)  # another outlet on the same floor takes no table twice
        self.assertEqual(three.table_ids.mapped('table_number'), [3])
        self.assertNotIn(self.start, [free['start'] for free in self.outlet._hotel_times(self.day, 7)])
        with self.assertRaises(UserError):
            self._reserve(7)
        self._reserve(6)
        self.assertNotIn(self.start, [free['start'] for free in self.outlet._hotel_times(self.day, 1)], "every table is taken")
        with self.assertRaises(UserError):
            self._reserve(1)
        with self.assertRaises(UserError):
            two.people = 5
        two.action_cancel()
        self.assertEqual(self._reserve(1).table_ids.table_number, 2)

    def test_two_tables_together(self):
        party = self._reserve(9)
        self.assertEqual(sorted(party.table_ids.mapped('table_number')), [1, 3])
        with self.assertRaises(UserError):
            self._reserve(3)
