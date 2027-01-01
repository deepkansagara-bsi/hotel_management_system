from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAssistantPos(TransactionCase):

    def test_restaurant_is_a_topic(self):
        card = self.env['hotel.assistant'].ask('restaurant sales today')
        self.assertEqual(card['title'], 'Restaurant and bar')
        self.assertIn('today', card['text'])
