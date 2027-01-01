from datetime import timedelta

from odoo import fields
from odoo.addons.hotel_base.tests.test_all_hotels import TwoHotelsCommon
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestWebsiteTwoHotels(TwoHotelsCommon):

    def test_unfinished_reminder_for_every_hotel_once(self):
        hotels = self.company | self.second
        hotels.write({'hotel_msg_unfinished': True, 'hotel_unfinished_hours': 1})
        self.guest.email = 'guest@example.com'
        bookings = self._book(self.r102, 5, 1, 'draft') | self._book_second(self.other_free, 10, 1, check_in=False)
        other = self.guest.copy({'email': 'other@example.com'})
        bookings[1].partner_id = other
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE hotel_booking SET state = 'draft', source = 'website', folio_id = NULL, create_date = %s WHERE id IN %s",
            [fields.Datetime.now() - timedelta(hours=3), tuple(bookings.ids)])
        self.env.invalidate_all()
        system = self.env['hotel.booking'].with_user(self.env.ref('base.user_root'))
        system._cron_unfinished()
        system._cron_unfinished()
        self.env.invalidate_all()
        self.assertEqual(bookings.mapped('reminder_state'), ['sent', 'sent'])
