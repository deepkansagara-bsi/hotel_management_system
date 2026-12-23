import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHousekeeping(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Task = cls.env['hotel.housekeeping.task']
        floor = cls.env['hotel.floor'].create({'name': 'HK Test Floor'})
        cls.room_type = cls.env['hotel.room.type'].create({'name': 'HK Test Type'})
        cls.room1, cls.room2, cls.room3 = cls.env['hotel.room'].create([
            {'name': f'HKT{i}', 'room_type_id': cls.room_type.id, 'floor_id': floor.id} for i in range(1, 4)
        ])
        cls.guest = cls.env['res.partner'].create({'name': 'HK Guest', 'hotel_id_type': 'passport', 'hotel_id_number': 'HK123456'})
        cls.today = fields.Datetime.start_of(fields.Datetime.now(), 'day')
        cls.housekeeper = new_test_user(cls.env, 'hk_anna', groups='hotel_housekeeping.group_hotel_housekeeper')
        cls.housekeeper2 = new_test_user(cls.env, 'hk_ben', groups='hotel_housekeeping.group_hotel_housekeeper')
        cls.receptionist = new_test_user(cls.env, 'hk_rita', groups='hotel_base.group_hotel_receptionist')

    def _booking(self, rooms, check_in, check_out):
        return self.env['hotel.booking'].create({
            'partner_id': self.guest.id,
            'line_ids': [(0, 0, {
                'room_type_id': self.room_type.id, 'room_id': room.id, 'check_in': check_in, 'check_out': check_out,
            }) for room in rooms],
        })

    def _in_house_booking(self, rooms):
        """Guest checked in yesterday, leaving tomorrow."""
        booking = self._booking(rooms, self.today - timedelta(hours=10), self.today + timedelta(days=1, hours=12))
        booking.action_confirm()
        booking.action_check_in()
        return booking

    def test_checkout_creates_cleaning_tasks(self):
        booking = self._in_house_booking(self.room1 + self.room2)
        booking.action_check_out()  # posts the last charges and asks for payment
        cash = self.env['account.journal'].search([('type', '=', 'cash'), ('company_id', '=', booking.company_id.id)], limit=1)
        booking._hotel_register_payment(booking.amount_due, cash)
        booking.action_check_out()
        tasks = self.Task.search([('room_id', 'in', (self.room1 + self.room2).ids)])
        self.assertEqual(tasks.room_id, self.room1 + self.room2)
        self.assertEqual(set(tasks.mapped('task_type')), {'checkout'})
        self.assertEqual(set(tasks.mapped('state')), {'todo'})
        self.assertEqual(set((self.room1 + self.room2).mapped('housekeeping_state')), {'dirty'})
        templates = self.env['hotel.housekeeping.checklist.item'].search(
            [('task_id', '=', False), ('task_type', '=', 'checkout')])
        self.assertTrue(templates)
        self.assertEqual(tasks[0].checklist_ids.mapped('name'), templates.mapped('name'))

    def test_task_state_drives_room_status(self):
        task = self.Task.create({'room_id': self.room1.id})
        task.action_start()
        self.assertEqual(self.room1.housekeeping_state, 'cleaning')
        self.assertEqual(task.user_id, self.env.user, "Starting an unassigned task assigns it")
        task.checklist_ids[:1].is_done = True
        self.assertGreater(task.checklist_progress, 0)
        task.action_done()
        self.assertEqual(self.room1.housekeeping_state, 'clean')
        self.assertTrue(task.date_end)
        task.action_inspect()
        self.assertEqual(self.room1.housekeeping_state, 'inspected')

        inspection = self.Task.create({'room_id': self.room2.id, 'task_type': 'inspection'})
        self.room2.housekeeping_state = 'clean'
        inspection.action_start()
        inspection.action_done()
        self.assertEqual(self.room2.housekeeping_state, 'clean', "An inspection does not clean the room")
        inspection.action_inspect()
        self.assertEqual(self.room2.housekeeping_state, 'inspected')

    def test_arrival_today_raises_priority(self):
        self._booking(self.room1, self.today + timedelta(hours=14), self.today + timedelta(days=1, hours=12)).action_confirm()
        arriving, other = self.Task.create([{'room_id': self.room1.id}, {'room_id': self.room2.id}])
        self.assertEqual(arriving.priority, '2')
        self.assertEqual(other.priority, '0')

    def test_stayover_cron(self):
        self._in_house_booking(self.room1)
        self.Task._cron_daily_tasks()
        task = self.Task.search([('room_id', '=', self.room1.id)])
        self.assertEqual(task.task_type, 'stayover')
        self.assertEqual(self.room1.housekeeping_state, 'dirty')
        self.assertFalse(self.Task.search([('room_id', 'in', (self.room2 + self.room3).ids)]), "Vacant rooms get no task")
        self.Task._cron_daily_tasks()
        self.assertEqual(self.Task.search_count([('room_id', '=', self.room1.id)]), 1, "No duplicate while a task is open")

    def test_maintenance_blocks_and_releases_room(self):
        request = self.env['maintenance.request'].create({
            'name': 'Leaking pipe', 'hotel_room_id': self.room1.id, 'hotel_block_room': True,
        })
        block = request.hotel_block_id
        self.assertEqual(block.room_id, self.room1)
        self.assertEqual(self.room1.occupancy_state, 'out_of_order')
        self.assertIn(self.room1.id, self.env['hotel.room']._get_busy_room_ids(
            self.today + timedelta(days=30), self.today + timedelta(days=31)), "Open-ended until fixed")
        self.assertEqual(self.room1.maintenance_request_count, 1)

        request.stage_id = self.env['maintenance.stage'].search([('done', '=', True)], limit=1)
        self.assertFalse(request.hotel_block_id)
        self.assertFalse(block.exists() and block.date_to > fields.Datetime.now(), "Block released")
        self.room1.invalidate_recordset(['occupancy_state', 'maintenance_request_count'])
        self.assertNotEqual(self.room1.occupancy_state, 'out_of_order')
        self.assertEqual(self.room1.maintenance_request_count, 0)

    def test_report_issue_from_task(self):
        task = self.Task.create({'room_id': self.room1.id, 'note': '<p>Broken lamp</p>'})
        task.photo_ids = self.env['ir.attachment'].create({
            'name': 'stain.png', 'datas': base64.b64encode(b'fake image'), 'res_model': task._name, 'res_id': task.id})
        action = task.with_user(self.housekeeper).action_report_issue()
        request = self.env['maintenance.request'].browse(action['res_id'])
        self.assertEqual(request.hotel_room_id, self.room1)
        self.assertIn('Broken lamp', request.description)
        attachment = self.env['ir.attachment'].search([('res_model', '=', 'maintenance.request'), ('res_id', '=', request.id)])
        self.assertEqual(attachment.name, 'stain.png')

    def test_housekeeper_access(self):
        mine, theirs, pool = self.Task.create([
            {'room_id': self.room1.id, 'user_id': self.housekeeper.id},
            {'room_id': self.room2.id, 'user_id': self.housekeeper2.id},
            {'room_id': self.room3.id},
        ])
        Task = self.Task.with_user(self.housekeeper)
        self.assertEqual(Task.search([('id', 'in', (mine + theirs + pool).ids)]), mine + pool)
        with self.assertRaises(AccessError):
            theirs.with_user(self.housekeeper).action_start()

        pool.with_user(self.housekeeper).action_start()
        self.assertEqual(pool.user_id, self.housekeeper)
        self.assertEqual(self.room3.housekeeping_state, 'cleaning')
        mine.with_user(self.housekeeper).action_start()
        mine.with_user(self.housekeeper).action_done()
        self.assertEqual(self.room1.housekeeping_state, 'clean')
        with self.assertRaises(AccessError):
            mine.with_user(self.housekeeper).action_inspect()
        with self.assertRaises(AccessError):
            self.room1.with_user(self.housekeeper).name = 'Hacked'

        with self.assertRaises(AccessError, msg="Guest identity data is for the front desk only"):
            self.guest.with_user(self.housekeeper).read(['hotel_id_number'])

        board = Task.get_board_data()
        self.assertFalse(board['is_supervisor'])
        tile = next(room for room in board['rooms'] if room['id'] == self.room2.id)
        self.assertFalse(tile['task']['can_edit'], "Others' tasks are shown but not actionable")

        self.assertEqual(
            self.Task.with_user(self.receptionist).search_count([('id', 'in', (mine + theirs + pool).ids)]), 3)
        mine.with_user(self.receptionist).action_inspect()
        self.assertEqual(self.room1.housekeeping_state, 'inspected')

    def test_front_desk_sees_and_finishes_cleaning(self):
        self.room1.housekeeping_state = 'dirty'
        task = self.Task.create({'room_id': self.room1.id, 'user_id': self.housekeeper.id})
        self.env['maintenance.request'].create({'name': 'Dripping tap', 'hotel_room_id': self.room2.id})
        facts = self.env['hotel.frontdesk'].with_user(self.receptionist)._room_facts(self.room1 + self.room2)
        self.assertIn(self.housekeeper.name, facts[self.room1.id][0]['text'])
        self.assertIn('1', facts[self.room2.id][0]['text'])
        self.room1.with_user(self.receptionist).action_mark_clean()
        self.assertEqual((self.room1.housekeeping_state, task.state), ('clean', 'done'))

    def test_board_hides_finished_task_once_room_is_inspected(self):
        older, newer = self.Task.create([{'room_id': self.room1.id}] * 2)
        (older + newer).action_done()
        newer.action_inspect()
        tile = next(room for room in self.Task.get_board_data()['rooms'] if room['id'] == self.room1.id)
        self.assertFalse(tile['task'])

    def test_my_rooms_order_and_groups(self):
        """Arrivals first, then departures, then stay-overs; the screen shows only the user's rooms and the pool."""
        arriving_booking = self._booking(self.room1, self.today + timedelta(hours=14), self.today + timedelta(days=2))
        arriving_booking.action_confirm()
        self._in_house_booking(self.room3)
        stay, depart, arrive, theirs = self.Task.create([
            {'room_id': self.room3.id, 'task_type': 'stayover', 'user_id': self.housekeeper.id},
            {'room_id': self.room2.id, 'task_type': 'checkout', 'user_id': self.housekeeper.id},
            {'room_id': self.room1.id, 'task_type': 'checkout', 'user_id': self.housekeeper.id},
            {'room_id': self.room2.id, 'user_id': self.housekeeper2.id},
        ])
        data = self.Task.with_user(self.housekeeper).get_my_rooms_data()
        ids = [card['id'] for card in data['open']]
        self.assertEqual([i for i in ids if i in (stay + depart + arrive).ids], (arrive + depart + stay).ids)
        self.assertNotIn(theirs.id, ids)
        self.assertEqual(next(c for c in data['open'] if c['id'] == arrive.id)['group'], 'arriving')
        self.assertFalse(data['is_supervisor'])
        self.assertFalse(data['inspect'])

    def test_my_rooms_inspect_queue_for_supervisors(self):
        task = self.Task.create({'room_id': self.room1.id, 'user_id': self.housekeeper.id})
        task.with_user(self.housekeeper).action_start()
        task.with_user(self.housekeeper).action_done()
        mine = self.Task.with_user(self.housekeeper).get_my_rooms_data()
        self.assertEqual([c['id'] for c in mine['finished']], task.ids)
        self.assertFalse(mine['inspect'])
        desk = self.Task.with_user(self.receptionist).get_my_rooms_data()
        self.assertTrue(desk['is_supervisor'])
        self.assertIn(task.id, [c['id'] for c in desk['inspect']])

    def test_do_not_disturb_toggle(self):
        task = self.Task.create({'room_id': self.room1.id, 'task_type': 'stayover', 'user_id': self.housekeeper.id})
        with self.assertRaises(UserError, msg="Nobody is in the room"):
            task.with_user(self.housekeeper).action_toggle_dnd()
        booking = self._in_house_booking(self.room1)
        self.assertTrue(task.with_user(self.housekeeper).action_toggle_dnd())
        cards = self.Task.with_user(self.housekeeper).get_my_rooms_data()['open']
        card = next(c for c in cards if c['id'] == task.id)
        self.assertTrue(card['dnd'])
        self.assertFalse(task.with_user(self.housekeeper).action_toggle_dnd())
        self.assertFalse(booking.line_ids.do_not_disturb)

    def test_report_issue_with_photos(self):
        task = self.Task.create({'room_id': self.room1.id, 'user_id': self.housekeeper.id})
        photos = [{'name': 'tap.jpg', 'datas': base64.b64encode(b'fake image').decode()}]
        request_id = task.with_user(self.housekeeper).action_report_issue_photos('Tap leaks', photos, True)
        request = self.env['maintenance.request'].browse(request_id)
        self.assertEqual(request.hotel_room_id, self.room1)
        self.assertTrue(request.hotel_block_id, "The room is blocked until fixed")
        self.assertEqual(self.room1.maintenance_request_count, 1)
        attachments = self.env['ir.attachment'].search([('res_model', '=', 'maintenance.request'), ('res_id', '=', request.id)])
        self.assertEqual(attachments.mapped('name'), ['tap.jpg'])
        with self.assertRaises(AccessError):
            task.with_user(self.housekeeper2).action_report_issue_photos('x', [], False)

    def test_housekeeper_home_action(self):
        action = self.env.ref('hotel_housekeeping.action_my_rooms')
        self.assertEqual(self.housekeeper.action_id.id, action.id)
        self.assertFalse(self.receptionist.action_id)

    def test_housekeeper_sees_only_the_hotel_app(self):
        Menu = self.env['ir.ui.menu'].with_user(self.housekeeper)
        roots = {menu.name for menu in Menu.browse(Menu._visible_menu_ids()) if not menu.parent_id}
        self.assertTrue({'Hotel'} <= roots)
        self.assertFalse(roots & {'Apps', 'Invoicing', 'Sales', 'Website', 'Dashboards', 'Maintenance'})
        if 'odoobot_state' in self.housekeeper._fields:
            self.assertEqual(self.housekeeper.odoobot_state, 'disabled', "No OdooBot chat over the phone screen")

    def test_stayover_task_ends_with_the_stay(self):
        booking = self._in_house_booking(self.room1)
        stayover = self.Task.create({'room_id': self.room1.id, 'task_type': 'stayover'})
        booking.action_check_out()
        cash = self.env['account.journal'].search([('type', '=', 'cash'), ('company_id', '=', booking.company_id.id)], limit=1)
        booking._hotel_register_payment(booking.amount_due, cash)
        booking.action_check_out()
        self.assertFalse(stayover.exists(), "The open stay-over task is closed with the stay")
        self.assertEqual(self.Task.search([('room_id', '=', self.room1.id)]).mapped('task_type'), ['checkout'])

    def test_only_the_latest_task_of_a_room_is_inspected(self):
        old = self.Task.create({'room_id': self.room1.id, 'task_type': 'stayover', 'state': 'done'})
        new = self.Task.create({'room_id': self.room1.id, 'task_type': 'checkout'})
        with self.assertRaises(UserError):
            old.with_user(self.receptionist).action_inspect()
        queue = self.Task.with_user(self.receptionist).get_my_rooms_data()['inspect']
        self.assertNotIn(old.id, [card['id'] for card in queue])
        self.assertEqual(new.state, 'todo')

    def test_blocking_a_room_with_guests_needs_confirmation(self):
        booking = self._in_house_booking(self.room1)
        self.assertIn(booking.name, self.room1._hotel_stay_warning())
        values = {'name': 'Broken lock', 'hotel_room_id': self.room1.id, 'hotel_block_room': True}
        with self.assertRaises(UserError):
            self.env['maintenance.request'].create(values)
        request = self.env['maintenance.request'].create({**values, 'hotel_block_confirmed': True})
        self.assertTrue(request.hotel_block_id)
        self.assertEqual(self.room1.occupancy_state, 'occupied', "A guest in house is never hidden by a block")
        self.assertIn('Broken lock', booking.message_ids[0].body, "The stay is told about the block")
        task = self.Task.create({'room_id': self.room2.id})
        self.assertFalse(task.action_block_warning(), "An empty room blocks without a question")

    def test_phone_issue_with_block_asks_first(self):
        booking = self._in_house_booking(self.room2)
        task = self.Task.create({'room_id': self.room2.id, 'user_id': self.housekeeper.id})
        self.assertIn(booking.name, task.with_user(self.housekeeper).action_block_warning())
        with self.assertRaises(UserError):
            task.with_user(self.housekeeper).action_report_issue_photos('Door', [], True)
        task.with_user(self.housekeeper).action_report_issue_photos('Door', [], True, True)

    def test_staff_see_the_issues_of_every_room(self):
        repair = self.env['maintenance.request'].create({'name': 'Lamp', 'hotel_room_id': self.room1.id})
        for user in (self.housekeeper, self.receptionist):
            self.assertIn(repair, self.env['maintenance.request'].with_user(user).search([]))
        with self.assertRaises(AccessError):
            repair.with_user(self.housekeeper).write({'name': 'Mine now'})
        repair.with_user(self.receptionist).stage_id = self.env['maintenance.stage'].search([('done', '=', True)], limit=1)
        self.assertTrue(repair.done)

    def test_late_tap_leaves_finished_work(self):
        task = self.Task.create({'room_id': self.room1.id, 'user_id': self.housekeeper.id})
        task.action_done()
        task.action_inspect()
        task.with_user(self.housekeeper).action_done()
        task.with_user(self.housekeeper).action_start()
        self.assertEqual((task.state, self.room1.housekeeping_state), ('inspected', 'inspected'))

    def test_colleague_room_is_refused_in_plain_words(self):
        task = self.Task.create({'room_id': self.room1.id})
        task.with_user(self.housekeeper2).action_start()
        for step in ('action_start', 'action_done'):
            with self.assertRaisesRegex(AccessError, "Room HKT1 is with"):
                getattr(task.with_user(self.housekeeper), step)()

    def test_phone_without_signal(self):
        booking = self._in_house_booking(self.room2)
        task = self.Task.create({'room_id': self.room2.id, 'task_type': 'stayover', 'user_id': self.housekeeper.id})
        phone = task.with_user(self.housekeeper)
        self.assertTrue(phone.action_toggle_dnd(True))
        self.assertTrue(phone.action_toggle_dnd(True), "Sent twice, the sign stays on")
        request = self.env['maintenance.request'].browse(phone.action_report_issue_photos('Door', [], True, None))
        self.assertTrue(request.exists(), "The report is kept")
        self.assertFalse(request.hotel_block_id, "A room with a guest is not blocked without a yes")
        self.assertIn(booking.name, request.message_ids[0].body)

    def test_arrivals_of_the_hotels_day(self):
        """One in the morning at the hotel is still the evening before in UTC."""
        hotel = dict(self.env.context, tz='Asia/Kolkata')
        Line = self.env['hotel.booking.line'].with_context(hotel)
        day = fields.Date.context_today(Line)
        self._booking(self.room1, Line._hotel_datetime(day, 1.0), Line._hotel_datetime(day + timedelta(days=1), 11)).action_confirm()
        self.assertEqual(self.room1.with_context(hotel)._get_arriving_today(), self.room1)

    # ------------------------------------------------------------------
    # Guest requests
    # ------------------------------------------------------------------
    def test_guest_requests_of_the_team(self):
        booking = self._in_house_booking(self.room1)
        types = self.env['hotel.request.type'].create([{'name': 'HK towels', 'team': 'housekeeping'}, {'name': 'HK taxi', 'team': 'front_desk'}])
        towels, taxi = [booking._hotel_request_submit(each.id) for each in types]
        mine = self.env['hotel.request'].with_user(self.housekeeper)
        self.assertEqual(mine.search([('booking_id', '=', booking.id)]), towels)
        self.assertEqual([card['id'] for card in mine.get_board_data('housekeeping')['requests'] if card['booking_id'] == booking.id], [towels.id])
        towels.with_user(self.housekeeper).action_accept()
        towels.with_user(self.housekeeper).action_done()
        self.assertEqual((towels.state, towels.user_id), ('done', self.housekeeper))
        with self.assertRaises(AccessError):
            taxi.with_user(self.housekeeper).action_accept()

    def test_broken_makes_a_repair(self):
        booking = self._in_house_booking(self.room1)
        broken = self.env['hotel.request.type'].create({'name': 'HK broken', 'team': 'maintenance', 'ask_note': True})
        done_stage = self.env['maintenance.stage'].search([('done', '=', True)], limit=1)
        by_technician, by_desk, taken_back = [
            booking._hotel_request_submit(broken.id, note=note) for note in ('Lamp', 'Tap drips', 'Not broken after all')]
        repair = by_technician.maintenance_request_id
        self.assertEqual((repair.hotel_room_id, repair.name), (self.room1, 'Room HKT1: Lamp'))
        repair.stage_id = done_stage
        self.assertEqual(by_technician.state, 'done')
        by_desk.with_user(self.receptionist).action_done()
        self.assertTrue(by_desk.maintenance_request_id.done)
        booking._hotel_request_cancel(taken_back.id)
        self.assertTrue(taken_back.maintenance_request_id.archive)
