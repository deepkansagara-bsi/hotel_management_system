from datetime import date, datetime

from psycopg2 import IntegrityError

from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestSetupRates(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.hotel_weekend_days = 'fri_sat'
        cls.room_type = cls.env['hotel.room.type'].create({'name': "Test Room", 'list_price': 100.0})
        cls.rooms = cls.env['hotel.room'].create([
            {'name': "T1", 'room_type_id': cls.room_type.id},
            {'name': "T2", 'room_type_id': cls.room_type.id},
        ])

    def test_room_night_product_created(self):
        product = self.room_type.product_id
        self.assertTrue(product)
        self.assertEqual(product.hotel_product_type, 'room_night')
        self.assertEqual(product.type, 'service')
        self.assertEqual(product.lst_price, 100.0)

    def test_dayuse_slabs(self):
        self.room_type.action_setup_dayuse()
        template = self.room_type.dayuse_product_tmpl_id
        self.assertEqual(template.hotel_product_type, 'day_use')
        slabs, extra_hour = self.room_type._hotel_dayuse_slabs()
        self.assertEqual(slabs.mapped('lst_price'), [40.0, 60.0, 80.0])
        self.assertEqual(extra_hour.lst_price, 10.0)
        self.room_type.action_setup_dayuse()
        self.assertEqual(self.room_type.dayuse_product_tmpl_id, template, "Setting up twice must not duplicate slabs")

        start = datetime(2030, 1, 3, 10, 0)
        # 5 h is covered by the 6 h slab.
        self.assertEqual(self.room_type._hotel_quote(start, datetime(2030, 1, 3, 15, 0), stay_type='day_use')['total'], 60.0)
        # 6 h slab chosen, 7.5 h used: 2 started extra hours.
        quote = self.room_type._hotel_quote(
            start, datetime(2030, 1, 3, 17, 30), stay_type='day_use', dayuse_product=slabs[1])
        self.assertEqual(quote['total'], 80.0)

    def test_weekday_weekend_seasonal_prices(self):
        product = self.room_type.product_id
        rule = {'applied_on': '0_product_variant', 'product_id': product.id, 'compute_price': 'percentage'}
        pricelist = self.env['product.pricelist'].create({
            'name': "Test Rate Plan",
            'hotel_is_rate_plan': True,
            'item_ids': [
                Command.create(dict(rule, percent_price=10, hotel_day_filter='weekday')),
                Command.create(dict(rule, percent_price=-20, hotel_day_filter='weekend')),
                Command.create(dict(rule, compute_price='fixed', fixed_price=150,
                                            date_start='2030-01-05 00:00:00', date_end='2030-01-06 23:59:59')),
            ],
        })
        # Thu weekday, Fri weekend, Sat and Sun in the season.
        quote = self.room_type._hotel_quote(datetime(2030, 1, 3, 14), datetime(2030, 1, 7, 12), pricelist)
        self.assertEqual(quote['nights'], [
            (date(2030, 1, 3), 90.0), (date(2030, 1, 4), 120.0), (date(2030, 1, 5), 150.0), (date(2030, 1, 6), 150.0)])
        self.assertEqual(quote['total'], 510.0)

        self.env.company.hotel_weekend_days = 'sat_sun'
        self.assertEqual(pricelist._get_product_price(product, 1.0, date=date(2030, 1, 4)), 90.0)
        self.assertEqual(pricelist._get_product_price(product, 1.0, date=date(2030, 1, 12)), 120.0)

    def test_derived_rates_follow_the_rack_rate(self):
        """A rate derived from the Rack rate keeps its weekend and season uplifts (Saver = Rack minus 10%)."""
        product = self.room_type.product_id
        rule = {'applied_on': '0_product_variant', 'product_id': product.id, 'compute_price': 'percentage'}
        Pricelist = self.env['product.pricelist']
        rack = Pricelist.create({'name': "Test Rack", 'hotel_is_rate_plan': True, 'item_ids': [
            Command.create(dict(rule, percent_price=-20, hotel_day_filter='weekend')),
            Command.create(dict(rule, percent_price=-35, date_start='2030-01-05 00:00:00', date_end='2030-01-06 23:59:59'))]})
        saver = Pricelist.create({'name': "Test Saver", 'hotel_is_rate_plan': True, 'item_ids': [Command.create({
            'applied_on': '0_product_variant', 'product_id': product.id, 'compute_price': 'formula',
            'base': 'pricelist', 'base_pricelist_id': rack.id, 'price_discount': 10})]})
        # Thu weekday, Fri weekend, Sat and Sun in the season: peak 135, Saver 10% under it every night.
        start, end = datetime(2030, 1, 3, 14), datetime(2030, 1, 7, 12)
        rack_nights = self.room_type._hotel_quote(start, end, rack)['nights']
        self.assertEqual([price for _day, price in rack_nights], [100.0, 120.0, 135.0, 135.0])
        self.assertEqual(
            [price for _day, price in self.room_type._hotel_quote(start, end, saver)['nights']], [90.0, 108.0, 121.5, 121.5])

    def test_availability_with_block(self):
        start, end = datetime(2030, 2, 1, 14), datetime(2030, 2, 3, 12)
        self.assertEqual(self.room_type._get_availability(start, end)[self.room_type.id], 2)
        self.env['hotel.room.block'].create({
            'room_id': self.rooms[0].id, 'date_from': datetime(2030, 2, 2, 8), 'date_to': datetime(2030, 2, 5, 8)})
        self.assertEqual(self.room_type._get_availability(start, end)[self.room_type.id], 1)
        self.assertEqual(self.env['hotel.room']._get_available_rooms(self.room_type, start, end), self.rooms[1])
        later = self.room_type._get_availability(datetime(2030, 2, 5, 14), datetime(2030, 2, 6, 12))
        self.assertEqual(later[self.room_type.id], 2)

    def test_amenity_cards_read_the_icon(self):
        # The cards draw record.icon: a kanban only knows the fields its arch names.
        self.assertIn('name="icon"', self.env['hotel.amenity'].get_view(view_type='kanban')['arch'])

    def test_wrong_settings_are_refused(self):
        for values in ({'hotel_checkin_time': 30}, {'hotel_checkout_time': -1}, {'hotel_lost_keep_days': -1}):
            with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                self.env.company.write(values)
                self.env.flush_all()
        for values in ({'penalty_value': -1}, {'penalty_type': 'percent', 'penalty_value': 300}, {'free_cancel_days': -2}):
            with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                self.env['hotel.cancel.policy'].create({'name': 'Wrong', **values})
                self.env.flush_all()

    def test_room_with_bookings_is_not_deleted(self):
        room = self.rooms[0]
        self.env['hotel.booking'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Stays'}).id,
            'line_ids': [Command.create({'room_type_id': self.room_type.id, 'room_id': room.id,
                                         'check_in': datetime(2030, 6, 3, 14), 'check_out': datetime(2030, 6, 4, 12)})]})
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            room.unlink()

    def test_floors_belong_to_their_hotel(self):
        other = self.env['res.company'].create({'name': 'Second Hotel'})
        floor = self.env['hotel.floor'].create({'name': 'Theirs', 'company_id': other.id})
        manager = self.env['res.users'].create({
            'name': 'M', 'login': 'floor_manager',
            'group_ids': [Command.link(self.env.ref('hotel_base.group_hotel_manager').id)]})
        self.assertNotIn(floor, self.env['hotel.floor'].with_user(manager).search([]))
