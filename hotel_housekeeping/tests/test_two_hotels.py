from odoo import fields
from odoo.addons.hotel_base.tests.test_all_hotels import TwoHotelsCommon
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestHousekeepingTwoHotels(TwoHotelsCommon):

    def test_daily_tasks_for_every_hotel_once(self):
        Task = self.env['hotel.housekeeping.task']
        rooms = self.r101 | self.other_room
        Task.search([('room_id', 'in', rooms.ids)]).unlink()
        system = Task.with_user(self.env.ref('base.user_root'))
        system._cron_daily_tasks()
        tasks = Task.search([('room_id', 'in', rooms.ids), ('task_type', '=', 'stayover')])
        self.assertEqual(tasks.room_id, rooms)
        self.assertEqual(tasks.company_id, self.company | self.second)
        for task in tasks:
            hotel = self.env['hotel.owner.report']._for(task.company_id)
            self.assertEqual(task.scheduled_date, fields.Date.context_today(hotel), "The hotel's own day")
        tasks.write({'state': 'done'})
        system._cron_daily_tasks()
        self.assertEqual(Task.search_count([('room_id', 'in', rooms.ids), ('task_type', '=', 'stayover')]), 2)

    def test_phone_screen_and_board_show_one_hotel(self):
        both = self.env['hotel.housekeeping.task'].with_user(self.user).with_context(
            allowed_company_ids=[self.company.id, self.second.id])
        self.env['hotel.housekeeping.task'].create({'room_id': self.other_free.id, 'task_type': 'deep'})
        self.env.flush_all()
        self.assertNotIn('902', str([card['room'] for card in both.get_my_rooms_data()['open']]))
