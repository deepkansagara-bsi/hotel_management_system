from datetime import datetime, time, timedelta
from unittest import skipUnless

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase, common, tagged


class FrontdeskCommon(TransactionCase):
    """Fixtures in their own company, used through a hotel manager limited to it (demo data stays out)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Front Desk Test Hotel'})
        cls.company.hotel_tz = 'UTC'  # as the tests' clerk: times are written as UTC
        cls.env['account.chart.template'].try_loading('generic_coa', company=cls.company, install_demo=False)
        cls.user = cls.env['res.users'].create({
            'name': 'Front Desk Manager', 'login': 'fd_manager', 'password': 'fd_manager', 'tz': 'UTC',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.link(cls.env.ref('hotel_base.group_hotel_manager').id)],
        })
        cls.today = fields.Date.context_today(cls.env['hotel.frontdesk'].with_user(cls.user))
        night = cls.env['product.product'].create({
            'name': 'Room Night', 'list_price': 100.0, 'hotel_product_type': 'room_night', 'taxes_id': False})
        duration = cls.env['product.attribute'].create({'name': 'Duration', 'value_ids': [
            Command.create({'name': '3 hours', 'hotel_duration_hours': 3}),
            Command.create({'name': '6 hours', 'hotel_duration_hours': 6}),
            Command.create({'name': 'Extra hour', 'hotel_duration_hours': 1, 'hotel_is_extra_hour': True}),
        ]})
        dayuse = cls.env['product.template'].create({
            'name': 'Day Use', 'hotel_product_type': 'day_use', 'list_price': 40.0, 'taxes_id': False,
            'attribute_line_ids': [Command.create({
                'attribute_id': duration.id, 'value_ids': [Command.set(duration.value_ids.ids)]})],
        })
        cls.floor = cls.env['hotel.floor'].create({'name': 'First', 'company_id': cls.company.id})
        RoomType = cls.env['hotel.room.type']
        cls.deluxe = RoomType.create({
            'name': 'Deluxe', 'code': 'DLX', 'company_id': cls.company.id, 'product_id': night.id,
            'dayuse_product_tmpl_id': dayuse.id, 'max_adults': 2, 'cleaning_buffer_minutes': 0})
        cls.suite = RoomType.create({
            'name': 'Suite', 'company_id': cls.company.id, 'product_id': night.id, 'cleaning_buffer_minutes': 0})
        Room = cls.env['hotel.room']
        cls.r101, cls.r102, cls.r103, cls.r104 = (
            Room.create({'name': name, 'room_type_id': cls.deluxe.id, 'floor_id': cls.floor.id})
            for name in ('101', '102', '103', '104'))
        cls.r201 = Room.create({'name': '201', 'room_type_id': cls.suite.id})
        cls.guest = cls.env['res.partner'].create({
            'name': 'Asha Verma', 'phone': '+91 98000 00001', 'hotel_id_type': 'national_id', 'hotel_id_number': 'AV-1001',
        })
        cls.frontdesk = cls.env['hotel.frontdesk'].with_user(cls.user)

    @classmethod
    def _at(cls, days, hour):
        return datetime.combine(cls.today + timedelta(days=days), time(hour))

    @classmethod
    def _tax_at_home(cls, product):
        """A 10% tax that Odoo drops for every contact with a country: the hotel's own tax and a 'foreign trade' position."""
        Position = cls.env['account.fiscal.position']
        home = Position.create({'name': 'Home', 'company_id': cls.company.id})
        Position.create({'name': 'Abroad', 'auto_apply': True, 'sequence': -1, 'company_id': cls.company.id})
        product.taxes_id = cls.env['account.tax'].create({
            'name': 'Stay 10%', 'amount': 10, 'company_id': cls.company.id, 'fiscal_position_ids': home.ids})
        return cls.env.ref('base.in')

    @classmethod
    def _book(cls, room, start, nights, state='confirmed'):
        booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id, 'company_id': cls.company.id,
            'line_ids': [Command.create({
                'room_type_id': room.room_type_id.id, 'room_id': room.id, 'price_total': 100.0 * nights,
                'check_in': cls._at(start, 14), 'check_out': cls._at(start + nights, 12),
            })],
        })
        if state in ('confirmed', 'checked_in'):
            booking.action_confirm()
        if state == 'checked_in':
            booking.action_check_in()
        return booking


@tagged('post_install', '-at_install')
class TestFrontdeskApi(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.arrival = cls._book(cls.r101, 0, 2)
        cls.departure = cls._book(cls.r102, -2, 2, 'checked_in')
        cls.stay = cls._book(cls.r201, -1, 3, 'checked_in')
        cls.r103.housekeeping_state = 'dirty'
        cls.block = cls.env['hotel.room.block'].create({
            'room_id': cls.r103.id, 'date_from': cls._at(0, 0), 'date_to': cls._at(2, 0)})

    def test_dashboard_figures(self):
        data = self.frontdesk.get_dashboard_data()
        kpis = {kpi['key']: kpi for kpi in data['kpis']}
        self.assertEqual(
            {key: kpis[key]['value'] for key in ('arrivals', 'departures', 'in_house', 'ready', 'dirty', 'out_of_order')},
            {'arrivals': 1, 'departures': 1, 'in_house': 2, 'ready': 2, 'dirty': 1, 'out_of_order': 1})
        self.assertEqual((kpis['arrivals']['model'], kpis['arrivals']['ids'], kpis['arrivals']['room_ids']),
                         ('hotel.booking', self.arrival.ids, self.r101.ids))
        self.assertEqual(kpis['arrivals']['trend']['value'], 0, "One arrival today, one yesterday")
        self.assertEqual(data['lists'], {
            'arrivals': self.arrival.ids, 'departures': self.departure.ids,
            'in_house': (self.departure | self.stay).ids})
        self.assertEqual(data['bookings'][self.arrival.id]['amount_to_pay'], 200.0)
        self.assertEqual((data['bookings'][self.arrival.id]['amount_paid'], data['bookings'][self.arrival.id]['bill_to']), (0.0, ''))
        house = data['house']
        self.assertEqual((house['hotel'], house['sold'], house['available']), ('Front Desk Test Hotel', 2, 4))
        self.assertEqual(house['occupancy'], 50.0)  # tonight: 101 arriving and 201 of the 4 rooms that are not blocked
        hours = {hour['hour']: hour for hour in data['hours']}
        self.assertEqual((hours[14]['arrivals'], hours[12]['departures']), (self.arrival.ids, self.departure.ids))
        free = {room_type['name']: (room_type['free'], room_type['ready'], room_type['price']) for room_type in data['room_types']}
        self.assertEqual(free['Suite'], (0, 0, 100.0))

    def test_dashboard_company_pays_the_room(self):
        company = self.env['res.partner'].create({'name': 'Bluepeak Test', 'is_company': True})
        self.departure.bill_to_partner_id = company
        row = self.frontdesk.get_dashboard_data()['bookings'][self.departure.id]
        self.assertEqual(row['bill_to'], 'Bluepeak Test')
        self.assertEqual(row['amount_due'], self.departure.amount_guest_due, "The desk sees what the guest owes, not the company")

    def test_dashboard_building(self):
        ground = self.env['hotel.floor'].create({
            'name': 'Ground', 'sequence': 1, 'block': 'Restaurant, Bar', 'company_id': self.company.id})
        self._book(self.r102, 0, 1)  # the next guest of the room that is left today
        floors = self.frontdesk.get_dashboard_data()['floors']
        self.assertEqual([floor['id'] for floor in floors], [ground.id, self.floor.id, False], "Rooms without floor come last")
        self.assertTrue(floors[0]['spaces'])
        rooms = {room['name']: room for floor in floors for room in floor['rooms']}
        self.assertEqual({name: room['occupancy'] for name, room in rooms.items()}, {
            '101': 'arriving', '102': 'departing', '103': 'out_of_order', '104': 'vacant', '201': 'occupied'})
        self.assertEqual(rooms['102']['stays'][0], self.departure.id, "The guest in the room comes before the next one")
        self.assertEqual(len(rooms['102']['stays']), 2)
        self.assertEqual(rooms['103']['facts'][0]['icon'], 'fa-wrench')

    def test_dashboard_without_rooms(self):
        company = self.env['res.company'].create({'name': 'Empty Hotel'})
        self.user.write({'company_ids': [Command.link(company.id)], 'company_id': company.id})
        frontdesk = self.frontdesk.with_context(allowed_company_ids=company.ids)
        data = frontdesk.get_dashboard_data()
        self.assertEqual((data['floors'], data['room_types'], data['house']['occupancy']), ([], [], 0.0))
        self.assertFalse(any(frontdesk.get_manager_dashboard_data()['trend']['sold']))

    def test_dashboard_queries_do_not_grow_with_rooms(self):
        def count():
            self.env.invalidate_all()
            start = self.env.cr.sql_log_count
            self.frontdesk.get_dashboard_data()
            return self.env.cr.sql_log_count - start
        count()
        before = count()
        self.env['hotel.room'].create([
            {'name': f'3{number:02}', 'room_type_id': self.deluxe.id, 'floor_id': self.floor.id} for number in range(40)])
        self.assertLessEqual(count(), before + 2)

    def test_receptionist_sees_no_revenue(self):
        self.user.group_ids = self.env.ref('hotel_base.group_hotel_receptionist')
        house = self.frontdesk.get_dashboard_data()['house']
        self.assertEqual(house['occupancy'], 50.0)
        self.assertFalse({'revenue', 'revenue_trend'} & set(house))
        with self.assertRaises(AccessError):
            self.frontdesk.get_manager_dashboard_data()
        with self.assertRaises(AccessError):
            self.frontdesk.open_sold_bookings(self.today, self.today)

    def test_mark_clean(self):
        self.user.group_ids = self.env.ref('hotel_base.group_hotel_receptionist')
        self.r103.with_user(self.user).action_mark_clean()
        self.assertEqual(self.r103.housekeeping_state, 'clean')

    def test_tape_chart_payload(self):
        data = self.frontdesk.get_tape_chart_data(fields.Date.to_string(self.today), 7)
        self.assertEqual([group['name'] for group in data['groups']], ['Deluxe', 'Suite'])
        self.assertEqual([room['name'] for room in data['groups'][0]['rooms']], ['101', '102', '103', '104'])
        lines = {line['id']: line for line in data['lines']}
        self.assertEqual(set(lines), set((self.arrival | self.departure | self.stay).line_ids.ids))
        line = lines[self.arrival.line_ids.id]
        self.assertEqual((line['room_id'], line['state'], line['nights'], line['guest']),
                         (self.r101.id, 'confirmed', 2, 'Asha Verma'))
        self.assertEqual(line['check_in'], fields.Datetime.to_string(self._at(0, 14)))
        self.assertEqual([block['room_id'] for block in data['blocks']], self.r103.ids)
        self.assertEqual(data['weekend_days'], [5, 6])

        filtered = self.frontdesk.get_tape_chart_data(
            fields.Date.to_string(self.today), 7, room_type_ids=self.suite.ids)
        self.assertEqual([group['id'] for group in filtered['groups']], self.suite.ids)
        self.assertEqual([line['id'] for line in filtered['lines']], self.stay.line_ids.ids)
        hourly = self.frontdesk.get_dayuse_timeline(fields.Date.to_string(self.today), floor_ids=self.floor.ids)
        self.assertEqual(len(hourly['groups']), 1)

    def test_move_line(self):
        line = self.arrival.line_ids
        to_string = fields.Datetime.to_string
        self._book(self.r102, 1, 2)
        result = self.frontdesk.move_line(line.id, self.r102.id, to_string(line.check_in), to_string(line.check_out))
        self.assertIn('102', result['error'])
        self.assertEqual(line.room_id, self.r101, "A refused move leaves the line untouched")

        result = self.frontdesk.move_line(self.stay.line_ids.id, self.r201.id, to_string(self._at(0, 14)),
                                          to_string(self.stay.line_ids.check_out))
        self.assertIn('checked in', result['error'])

        result = self.frontdesk.move_line(line.id, self.r104.id, to_string(self._at(5, 14)), to_string(self._at(8, 12)))
        self.assertFalse(result.get('error'))
        self.assertEqual((line.room_id, line.check_in, line.nights), (self.r104, self._at(5, 14), 3))

    def test_walkin_options(self):
        start, end = self._at(0, 15), self._at(1, 12)
        to_string = fields.Datetime.to_string
        options = self.frontdesk.get_walkin_options(to_string(start), to_string(end), adults=2)
        deluxe = next(option for option in options['room_types'] if option['id'] == self.deluxe.id)
        self.assertEqual([room['name'] for room in deluxe['rooms']], ['104'], "101 is booked, 102 not left yet, 103 blocked")
        self.assertTrue(deluxe['fits'])
        self.assertEqual(options['slab_hours'], [3.0, 6.0])
        self.assertEqual((deluxe['quote'], deluxe['quote_taxed']), (100.0, 100.0))

        tax = self.env['account.tax'].create({'name': 'Test 10%', 'amount': 10, 'company_id': self.company.id})
        self.deluxe.product_id.taxes_id = tax
        exempt = self.env['account.fiscal.position'].create({'name': 'Exempt', 'company_id': self.company.id})
        self.guest.with_company(self.company).property_account_position_id = exempt
        tax.fiscal_position_ids = self.env['account.fiscal.position'].create({
            'name': 'Domestic', 'company_id': self.company.id})
        for partner, total in ((self.env['res.partner'], 110.0), (self.guest, 100.0)):
            options = self.frontdesk.get_walkin_options(to_string(start), to_string(end), partner_id=partner.id)
            quotes = {option['id']: option['quote_taxed'] for option in options['room_types']}
            self.assertEqual(quotes[self.deluxe.id], total)

        dayuse = self.frontdesk.get_walkin_options(to_string(start), to_string(self._at(0, 18)), 'day_use', hours=3)
        self.assertEqual([option['id'] for option in dayuse['room_types']], self.deluxe.ids,
                         "Only room types selling the slab are offered")
        variant = self.env['product.product'].browse(dayuse['room_types'][0]['dayuse_product_id'])
        self.assertEqual(variant.product_template_attribute_value_ids.name, '3 hours')

    def test_the_guests_country_does_not_change_the_tax(self):
        self.guest.country_id = self._tax_at_home(self.deluxe.product_id)
        self.assertTrue(self.env['account.fiscal.position'].with_company(self.company)._get_fiscal_position(self.guest))
        to_string = fields.Datetime.to_string
        options = self.frontdesk.get_walkin_options(
            to_string(self._at(5, 14)), to_string(self._at(6, 12)), partner_id=self.guest.id)
        quotes = {option['id']: option['quote_taxed'] for option in options['room_types']}
        self.assertEqual(quotes[self.deluxe.id], 110.0)
        booking = self._book(self.r104, 0, 1, 'checked_in')
        self.assertFalse(booking.folio_id.fiscal_position_id)
        booking._hotel_register_payment(booking._hotel_amount_to_pay(), self.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1))
        booking.action_check_out()
        invoice = booking.folio_id.invoice_ids
        self.assertEqual((invoice.amount_untaxed, invoice.amount_total), (100.0, 110.0))
        self.assertFalse(invoice.fiscal_position_id)
        # exempt by hand in this hotel, priced by somebody who is working in another one
        self.assertNotEqual(self.env.company, self.company)
        exempt = self.env['account.fiscal.position'].create({'name': 'Exempt', 'company_id': self.company.id})
        self.env['account.tax'].create({'name': 'Exempt 0%', 'amount': 0, 'company_id': self.company.id,
                                        'fiscal_position_ids': exempt.ids, 'original_tax_ids': self.deluxe.product_id.taxes_id.ids})
        self.guest.with_company(self.company).property_account_position_id = exempt
        draft = self._book(self.r104, 5, 1, 'draft')
        self.assertEqual(draft._hotel_taxed(self.deluxe.product_id, 100), 100.0)

    def test_create_walkin(self):
        service = self.env['product.product'].create({
            'name': 'Breakfast', 'list_price': 10.0, 'hotel_product_type': 'service', 'hotel_charge_per': 'guest_night',
            'taxes_id': False})
        journal = self.env['account.journal'].search(  # not cash: the desk's cash needs an open shift
            [('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1)
        payload = {
            'guest': {'name': 'Rahul Mehta', 'phone': '+91 98000 00002', 'hotel_id_type': 'passport',
                      'hotel_id_number': 'P1234567'},
            'room_id': self.r104.id, 'stay_type': 'night', 'adults': 2,
            'check_in': fields.Datetime.to_string(self._at(0, 15)), 'check_out': fields.Datetime.to_string(self._at(2, 12)),
            'services': [{'product_id': service.id, 'qty': 1}],
            'payment': {'amount': 50.0, 'journal_id': journal.id},
        }
        Booking = self.env['hotel.booking']
        result = self.frontdesk.create_walkin(payload)
        booking = Booking.browse(result['booking_id'])
        self.assertEqual((booking.state, booking.source, booking.line_ids.room_id), ('checked_in', 'walk_in', self.r104))
        self.assertEqual((booking.partner_id.name, booking.partner_id.hotel_id_number), ('Rahul Mehta', 'P1234567'))
        self.assertEqual(booking.line_ids.price_total, 200.0)
        self.assertEqual(booking.folio_id.order_line.product_uom_qty, 4, "2 guests x 2 nights")
        self.assertEqual(booking.amount_paid, 50.0)

        count = Booking.search_count([])
        result = self.frontdesk.create_walkin(dict(payload, guest={'name': 'Late Guest'}))
        self.assertIn('104', result['error'])
        self.assertEqual(Booking.search_count([]), count)
        self.assertFalse(self.env['res.partner'].search([('name', '=', 'Late Guest')]), "Nothing is kept on error")

    def test_manager_dashboard(self):
        data = self.frontdesk.get_manager_dashboard_data('7')
        self.assertEqual(data['house']['revenue'], 200.0)  # tonight: 101 and 201
        figures = {key: figure['value'] for key, figure in data['figures'].items()}
        # 102 for two nights and 201 for last night and tonight, 101 tonight; room 103 is blocked tonight
        self.assertEqual((figures['nights'], figures['revenue'], figures['adr']), (5, 500.0, 100.0))
        self.assertEqual(figures['occupancy'], round(100 * 5 / (5 * 7 - 1), 1))
        self.assertFalse(data['figures']['revenue']['change'], "Nothing was sold in the week before")
        trend = data['trend']
        self.assertEqual(trend['days'][0], fields.Date.to_string(self.today - timedelta(days=6)))
        self.assertEqual(len(trend['days']), 7 + 14, "The booked nights ahead follow the period")
        self.assertEqual(trend['sold'][5:9], [2, 2, 2, 0])
        self.assertEqual({item['name']: item['nights'] for item in data['by_type']}, {'Deluxe': 3, 'Suite': 2})
        self.assertEqual(self.frontdesk.get_manager_dashboard_data('month')['date_from'],
                         fields.Date.to_string(self.today.replace(day=1)))

    def test_open_sold_bookings(self):
        def opened(*args, **filters):
            return self.env['hotel.booking'].search(self.frontdesk.open_sold_bookings(*args, **filters)['domain'])
        yesterday = self.today - timedelta(days=1)
        self.assertEqual(opened(self.today, self.today), self.arrival | self.stay)
        self.assertEqual(opened(yesterday, self.today, room_type_id=self.suite.id), self.stay)
        self.assertFalse(opened(self.today, self.today, source='ota'))


@tagged('post_install', '-at_install')
class TestLivingDesk(FrontdeskCommon):
    """What waits, what happened, the command bar and the stay in the booking form."""

    def _clerk(self, company=None):
        company = company or self.company
        return self.env['res.users'].create({
            'name': 'Clerk', 'login': f'fd_clerk_{company.id}', 'tz': 'UTC', 'company_id': company.id,
            'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.link(self.env.ref('hotel_base.group_hotel_receptionist').id)]})

    def _desk(self, user):
        return self.env['hotel.frontdesk'].with_user(user).with_company(user.company_id)

    def test_attention_of_bookings(self):
        late = self._book(self.r101, -3, 2, 'checked_in')
        homeless = self._book(self.r102, 0, 1)
        homeless.line_ids.room_id = False
        dirty = self._book(self.r103, 0, 1)
        self.r103.housekeeping_state = 'dirty'
        self._book(self.r104, 5, 1)  # nothing to do for it yet
        items = {item['booking_id']: item for item in self._desk(self._clerk())._attention()}
        self.assertEqual(set(items), set((late | homeless | dirty).ids))
        self.assertEqual(items[late.id]['action']['method'], 'action_check_out')
        self.assertEqual(items[homeless.id]['action']['method'], 'action_auto_assign_rooms')
        self.assertEqual(items[late.id]['due'], fields.Datetime.to_string(late.check_out))
        self.assertEqual(items[late.id]['lantern']['name'], late.guest_lantern['name'])

    def test_guests_come_before_paperwork(self):
        self.company.write({'country_id': self.env.ref('base.in').id, 'hotel_register_enabled': True, 'hotel_register_hours': 24})
        self.guest.hotel_nationality_id = self.env.ref('base.br')
        late = self._book(self.r101, -9, 2, 'checked_in')
        late.foreign_guest_ids.arrived_on = self._at(-9, 14)  # its form is long overdue
        asking = self._book(self.r102, 0, 3, 'checked_in')
        towels = self.env['hotel.request.type'].create({'name': 'Desk towels', 'team': 'housekeeping', 'target_minutes': 15})
        request = self.env['hotel.request'].create({'booking_id': asking.id, 'type_id': towels.id})
        desk = self._desk(self._clerk())

        def waiting():
            return [(item['key'].split('-')[0], item['booking_id'], item['tone']) for item in desk._attention()[:3]]
        self.assertEqual(waiting(), [
            ('request', asking.id, 'warning'), ('late', late.id, 'warning'), ('foreign_guest', late.id, 'danger')])
        self.assertEqual(desk._attention()[0]['action']['method'], 'action_accept')
        self._book(self.r101, 0, 1)
        self.assertEqual(waiting()[0], ('late', late.id, 'danger'), "the next guest needs this room")
        request.with_user(desk.env.user).action_accept()
        request.deadline = fields.Datetime.now() - timedelta(minutes=1)
        action = next(item['action'] for item in desk._attention() if item['key'] == f'request-{request.id}')
        self.assertEqual(action['method'], 'action_done')

    def test_events_stay_in_their_company(self):
        other = self.env['res.company'].create({'name': 'Hotel Next Door'})
        booking = self._book(self.r101, 0, 1)
        booking.with_user(self.user).action_check_in()
        self.env.cr.precommit.run()  # the bus writes its messages at commit
        event = self._desk(self._clerk())._events_today()[0]
        self.assertEqual((event['kind'], event['booking_id'], event['quiet']), ('check_in', booking.id, True))
        self.assertFalse([e for e in self._desk(self._clerk(other))._events_today() if e['company_id'] == self.company.id])

    def test_find_stays(self):
        stay = self._book(self.r101, -1, 3, 'checked_in')
        self.guest.phone = '+91 98000 10100'
        elsewhere = self._book(self.r102, 3, 1)  # same guest: the phone holds "101", the room is another one
        desk = self._desk(self._clerk())

        def found(text):
            return [booking['id'] for booking in desk.find_stays(text)['bookings']]
        self.assertEqual(found('101'), stay.ids, "a room number is that room only")
        self.assertEqual(desk.find_stays('101')['rooms'][0]['id'], self.r101.id)
        self.assertEqual(found('asha'), [stay.id, elsewhere.id], "in the house first")
        self.assertEqual(found(elsewhere.name), elsewhere.ids)
        self.assertEqual(found('  '), [])
        self.assertFalse(found('nobody'))
        waiter = self.env['res.users'].create({
            'name': 'No Hotel', 'login': 'fd_nohotel', 'group_ids': [Command.set(self.env.ref('base.group_user').ids)]})
        with self.assertRaises(AccessError):
            self._desk(waiter).find_stays('asha')

    def test_next_step(self):
        booking = self._book(self.r101, 0, 2, 'draft').with_user(self.user)
        self.assertIn('Confirm', booking.next_step)
        booking.action_confirm()
        self.assertIn('Everything is ready', booking.next_step)
        self.r101.housekeeping_state = 'dirty'
        booking.invalidate_recordset(['next_step'])
        self.assertIn('not clean', booking.next_step)
        self.guest.hotel_id_number = False
        booking.invalidate_recordset(['next_step'])
        self.assertIn('ID', booking.next_step)
        self.guest.hotel_id_number = 'AV-1001'
        booking.action_check_in()
        booking.invalidate_recordset(['next_step'])
        self.assertIn('Night 1 of 2', booking.next_step)

    def test_lanterns_of_past_stays(self):
        stays = self._book(self.r101, -5, 1, 'checked_in') | self._book(self.r102, 2, 1)
        lanterns = self.guest.with_user(self.user).hotel_lanterns
        self.assertEqual({lantern['id'] for lantern in lanterns}, set(stays.ids))
        self.assertEqual([lantern['lit'] for lantern in lanterns if lantern['id'] == stays[1].id], [False])


@tagged('post_install', '-at_install')
class TestFrontdeskTour(HttpCase, FrontdeskCommon):

    @skipUnless(common.websocket, "The websocket-client package is needed to run tours")
    def test_frontdesk_screens(self):
        self._book(self.r101, 0, 2)
        self.start_tour('/odoo/front-desk', 'hotel_frontdesk_tour', login='fd_manager')
