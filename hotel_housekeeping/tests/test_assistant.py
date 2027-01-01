from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAssistantHousekeeping(TransactionCase):

    def test_housekeeping_is_a_topic(self):
        floor = self.env['hotel.room.type'].create({'name': 'Askable', 'room_ids': [(0, 0, {'name': 'HK-ASK'})]})
        self.env['hotel.housekeeping.task'].create({'room_id': floor.room_ids.id})
        card = self.env['hotel.assistant'].ask('how far is housekeeping today')
        self.assertEqual(card['title'], 'Housekeeping')
        self.assertIn('cleaning tasks today', card['text'])
        self.assertIn('hotel.housekeeping.task', str(card['action']))

    def test_stock_is_a_topic(self):
        card = self.env['hotel.assistant'].ask('what is running low in stock?')
        self.assertEqual(card['title'], 'Stock')
        self.assertEqual(len(card['figures']), min(len(self.env['hotel.room.supply']._hotel_shortages()), 6))
