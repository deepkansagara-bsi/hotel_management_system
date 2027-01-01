from datetime import timedelta

from lxml import html

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDocuments(TransactionCase):
    """Every printed document is in the hotel's design: its name, no logo placeholder, no other brand."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.name = 'Test Lantern Hotel'
        cls.guest = cls.env['res.partner'].create({'name': 'Test Guest', 'email': 'guest@example.com'})
        cls.product = cls.env['product.product'].create({'name': 'Test Night', 'type': 'service', 'list_price': 100})
        room_type = cls.env['hotel.room.type'].create({'name': 'Test Room', 'product_id': cls.product.id})
        cls.room = cls.env['hotel.room'].create({'name': 'T901', 'room_type_id': room_type.id})
        now = fields.Datetime.now()
        cls.booking = cls.env['hotel.booking'].create({
            'partner_id': cls.guest.id,
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'room_id': cls.room.id,
                'check_in': now + timedelta(days=30), 'check_out': now + timedelta(days=32),
            })],
        })
        cls.booking.action_confirm()

    def _text(self, report, record):
        content = self.env['ir.actions.report']._render_qweb_html(report, record.ids)[0]
        body = html.fromstring(content).find('body')
        for node in body.xpath('.//script|.//style'):
            node.drop_tree()
        return ' '.join(body.text_content().split())

    def _assert_hotel_document(self, report, record):
        text = self._text(report, record)
        with self.subTest(report=report):
            self.assertIn(self.company.name, text)
            self.assertNotIn('Your logo', text)
            self.assertNotIn('Odoo', text)
        return text

    def test_booking_documents(self):
        for report in ('report_hotel_booking_confirmation', 'report_hotel_registration_card', 'report_hotel_bill',
                       'report_night_audit'):
            self._assert_hotel_document('hotel_base.%s' % report, self.booking)
        self._assert_hotel_document('hotel_base.report_owner', self.company)
        self.guest.hotel_nationality_id = self.env.ref('base.jp')
        record = self.booking._hotel_foreign_record(self.guest)
        for report in ('report_hotel_form_c', 'report_hotel_foreign_guests'):
            self._assert_hotel_document('hotel_base.%s' % report, record)

    def test_sale_and_accounting_documents(self):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.guest.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({'product_id': self.product.id, 'quantity': 2, 'price_unit': 100})],
        })
        invoice.action_post()
        text = self._assert_hotel_document('account.report_invoice_with_payments', invoice)
        self.assertIn('Thank you for choosing', text)
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.guest.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({'name': 'Linen', 'price_unit': 10})],
        })
        bill.action_post()
        self.assertNotIn('Thank you for choosing', self._assert_hotel_document('account.report_invoice', bill))
        order = self.folio = self.booking.folio_id
        self.assertIn(self.room.name, self._assert_hotel_document('sale.report_saleorder', order))
        self._assert_hotel_document('sale.report_saleorder_pro_forma', order)
        payment = self.env['account.payment'].create({
            'partner_id': self.guest.id, 'amount': 50, 'payment_type': 'inbound', 'partner_type': 'customer',
            'journal_id': self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.env.company.id)], limit=1).id})
        payment.action_post()
        self._assert_hotel_document('account.report_payment_receipt', payment)

    def test_customer_statement(self):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.guest.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({'name': 'Stay', 'price_unit': 100, 'tax_ids': []})],
        })
        invoice.action_post()
        self.assertEqual(sum(self.guest._hotel_statement_lines().mapped('amount_residual')), invoice.amount_total_signed)
        self.assertIn(invoice.name, self._assert_hotel_document('hotel_base.report_customer_statement', self.guest))

    def test_document_emails_carry_the_hotel(self):
        for layout in ('mail.mail_notification_layout', 'mail.mail_notification_light'):
            body = str(self.env['ir.qweb']._render(layout, {
                'company': self.company, 'message': self.env['mail.message'].new({'body': '<p>Hello</p>'}),
                'show_footer': True, 'show_header': True, 'button_access': {'url': '#', 'title': 'View'},
                'has_button_access': True, 'show_unfollow': False, 'subtitles': [], 'tracking_values': [],
                'record_name': 'INV', 'model_description': 'Invoice', 'subtype': False, 'signature': '',
                'email_add_signature': False, 'is_html_empty': lambda value: not value, 'record': self.guest,
                'lang': 'en_US', 'email_notification_force_header': True, 'email_notification_force_footer': True,
                'email_notification_allow_header': True, 'email_notification_allow_footer': True,
                'author_user': self.env.user, 'subtype_internal': False, 'is_discussion': False,
                'subtitle_first': False, 'subtitle_last': False,
            }))
            self.assertIn(self.company.name, body)
            self.assertNotIn('Powered by', body)
