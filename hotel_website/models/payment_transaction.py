from odoo import fields, models
from odoo.tools import format_amount


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    hotel_booking_id = fields.Many2one('hotel.booking', string="Hotel Booking", index=True, readonly=True)

    def _create_payment(self, **extra_create_values):
        if self.hotel_booking_id:
            extra_create_values.setdefault('hotel_booking_id', self.hotel_booking_id.id)
        return super()._create_payment(**extra_create_values)

    def _post_process(self):
        super()._post_process()
        for tx in self.filtered('hotel_booking_id'):
            if tx.state == 'done':
                tx.hotel_booking_id._website_payment_received(format_amount(tx.env, tx.amount, tx.currency_id))
            elif tx.state == 'pending':
                tx.hotel_booking_id._website_payment_pending()
