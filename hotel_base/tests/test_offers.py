from datetime import date, timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from ..models.hotel_offer import _in_year
from .test_frontdesk import FrontdeskCommon


@tagged('post_install', '-at_install')
class TestOffers(FrontdeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['loyalty.program']._hotel_setup_points()
        cls.env['hotel.offer'].search([]).unlink()
        cls.offer = cls.env['hotel.offer'].create({
            'name': 'Birthday', 'company_id': cls.company.id, 'occasion': 'birthday', 'days_before': 14, 'percent': 15, 'valid_days': 60,
            'subject': 'A present for your birthday', 'message': 'Come and celebrate.', 'is_on': True,
        })
        cls.guest.write({
            'email': 'asha@example.com', 'hotel_wants_offers': True,
            'hotel_birthdate': _in_year(cls.today + timedelta(days=5), 1990)})
        cls._stayed(cls.guest)

    @classmethod
    def _stayed(cls, partner, days_ago=400, state='checked_out'):
        booking = cls._book(cls.r101, -days_ago, 1, 'draft')
        booking.partner_id = partner
        booking.write({'state': state})
        return booking

    def _cards(self, offer=None):
        return self.env['loyalty.card'].search([('hotel_offer_id', '=', (offer or self.offer).id)])

    def _due(self, offer=None):
        return [guest for guest, _year in (offer or self.offer)._hotel_due()]

    def _mails(self):
        return self.env['mail.mail'].search([('subject', '=', self.offer.subject)])

    def test_sent_once_with_voucher_and_stop_link(self):
        self.env['mail.push.device'].get_web_push_vapid_public_key()
        self.env['mail.push.device'].create({
            'partner_id': self.guest.id, 'endpoint': 'https://fcm.googleapis.com/push/offer', 'keys': '{}'})
        self.env['hotel.offer']._cron_send()
        self.env['hotel.offer']._cron_send()
        card = self._cards()
        self.assertEqual(len(card), 1)
        self.assertEqual((card.partner_id, card.hotel_percent, card.hotel_occasion), (self.guest, 15, 'birthday'))
        self.assertEqual(card.expiration_date, self.offer._hotel_today() + timedelta(days=60))
        mail = self._mails()
        self.assertEqual(len(mail), 1)
        self.assertIn(card.code, mail.body_html)
        [message] = self.env['mail.push'].search([]).filtered(lambda push: card.code in push.payload)
        self.assertIn(self.offer.subject, message.payload)
        self.assertIn(f'/offers/stop/{self.guest.id}/{self.guest._hotel_offers_token()}', mail.body_html)
        self.assertEqual(self.offer.sent_count, 1)
        self.assertIn('HV-ABCD-EFGH', self.offer.preview_html)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            card.copy({'code': 'HV-ONCE-TEST'}).write({
                'hotel_occasion': 'birthday', 'hotel_occasion_year': card.hotel_occasion_year,
                'partner_id': self.guest.id})
            self.env.flush_all()

    def test_only_guests_who_may_be_written_to(self):
        self.assertEqual(self._due(), [self.guest])
        self.assertEqual(self.offer.due_partner_ids, self.guest)
        for vals in ({'hotel_wants_offers': False}, {'email': False}, {'hotel_is_blacklisted': True},
                     {'hotel_birthdate': _in_year(self.today + timedelta(days=40), 1990)}):
            with self.env.cr.savepoint() as point:
                self.guest.write(vals)
                self.assertEqual(self._due(), [], vals)
                point.close(rollback=True)
        self.env['mail.blacklist']._add('asha@example.com')
        self.assertEqual(self._due(), [])

    def test_29_february(self):
        self.assertEqual(_in_year(date(1992, 2, 29), 2027), date(2027, 2, 28))
        self.assertEqual(_in_year(date(1992, 2, 29), 2028), date(2028, 2, 29))
        self.guest.hotel_birthdate = date(1992, 2, 29)
        with patch.object(type(self.offer), '_hotel_today', lambda offer: date(2027, 2, 20)):
            self.assertEqual(self.offer._hotel_due(), [(self.guest, 2027)])

    def test_come_back(self):
        offer = self.offer.copy({'occasion': 'away', 'months': 12, 'discount_type': 'amount', 'amount': 20})
        with patch.object(self.registry['hotel.booking'], '_hotel_stays_of', side_effect=AssertionError("A search per guest")):
            self.assertEqual(self._due(offer), [self.guest])
        coming = self._stayed(self.guest, days_ago=-30, state='confirmed')
        self.assertEqual(self._due(offer), [], "a guest with a coming stay")
        coming.state = 'checked_in'
        self.assertEqual(self._due(offer), [], "a guest in house")
        coming.state = 'cancelled'
        self._stayed(self.guest, days_ago=60)
        self.assertEqual(self._due(offer), [], "stayed two months ago")

    def test_one_failure_does_not_stop_the_others(self):
        other = self.env['res.partner'].create({
            'name': 'Ravi', 'email': 'ravi@example.com', 'hotel_wants_offers': True,
            'hotel_birthdate': self.guest.hotel_birthdate})
        self._stayed(other)
        send = type(self.offer)._hotel_email

        def fail_for_asha(offer, name, *args):
            if name == self.guest.name:
                raise ValueError("no such template")
            return send(offer, name, *args)
        with patch.object(type(self.offer), '_hotel_email', fail_for_asha), \
                mute_logger('odoo.addons.hotel_base.models.hotel_offer'):
            self.env['hotel.offer']._cron_send()
        self.assertEqual(self._cards().partner_id, other, "the failed one keeps no voucher and is tried again")

    def test_earned_from_the_stays_that_used_it(self):
        self.env['hotel.offer']._cron_send()
        booking = self._book(self.r102, 10, 1)
        booking._hotel_use_card(self._cards())
        self.offer.invalidate_recordset()
        self.assertEqual((self.offer.used_count, self.offer.earned), (1, 0))
        booking.state = 'checked_out'
        self.offer.invalidate_recordset()
        self.assertAlmostEqual(self.offer.earned, booking.folio_id.amount_untaxed)

    def test_switched_off_and_wrong_values(self):
        self.offer.is_on = False
        self.env['hotel.offer']._cron_send()
        self.assertFalse(self._cards())
        self.env['hotel.offer'].search([]).unlink()
        self.env['hotel.offer']._hotel_setup_offers()
        rules = self.env['hotel.offer'].search([('company_id', '=', self.company.id)])
        self.assertEqual(len(rules), 3)
        self.assertFalse(any(rules.mapped('is_on')))
        with self.assertRaises(ValidationError):
            rules[0].percent = 150

    def test_yes_is_dated_and_stopped(self):
        since = self.guest.hotel_offers_date
        self.assertTrue(since)
        self.guest.hotel_wants_offers = True
        self.assertEqual(self.guest.hotel_offers_date, since)
        twin = self.env['res.partner'].create({'name': 'Asha', 'email': 'ASHA@example.com', 'hotel_wants_offers': True})
        token = self.guest._hotel_offers_token()
        self.assertFalse(self.env['res.partner']._hotel_offers_guest(self.guest.id, 'x' * 24))
        self.env['res.partner']._hotel_offers_guest(self.guest.id, token)._hotel_offers_stop()
        self.assertFalse(self.guest.hotel_wants_offers or twin.hotel_wants_offers or self.guest.hotel_offers_date)

    def test_rights(self):
        here = {'company_id': self.company.id, 'company_ids': self.company.ids}
        reception = new_test_user(self.env, 'offer_desk', 'hotel_base.group_hotel_receptionist', **here)
        elsewhere = new_test_user(self.env, 'offer_other', 'hotel_base.group_hotel_manager')
        staff = new_test_user(self.env, 'offer_staff', 'base.group_user', **here)  # housekeeper, waiter
        portal = new_test_user(self.env, 'offer_portal', 'base.group_portal', **here)
        self.assertTrue(self.offer.with_user(reception).name)
        with self.assertRaises(AccessError):
            self.offer.with_user(reception).is_on = False
        for user in (staff, portal, elsewhere):  # the last one: another hotel's manager
            with self.assertRaises(AccessError):
                self.offer.with_user(user).read(['name'])
