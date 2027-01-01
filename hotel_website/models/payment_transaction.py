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
        for order in self.filtered(lambda tx: tx.state == 'done').sudo().sale_order_ids.filtered(
                lambda order: order.hotel_voucher_to and not order.hotel_voucher_id):
            done = order.transaction_ids.filtered(lambda tx: tx.state == 'done' and tx.payment_id)
            if not done:
                continue
            done.payment_id.hotel_voucher_order_id = order
            # the browser says how much it pays: the card is made only when the whole order is paid
            if order.currency_id.compare_amounts(sum(done.mapped('amount')), order.amount_total) >= 0:
                order._hotel_issue_voucher(done.payment_id)
            else:
                order.env['hotel.frontdesk']._hotel_live(
                    'voucher', order.env._("Gift voucher paid only in part"),
                    order.env._("%(order)s: %(paid)s of %(total)s paid. No voucher is sent yet.", order=order.name,
                                paid=format_amount(order.env, sum(done.mapped('amount')), order.currency_id),
                                total=format_amount(order.env, order.amount_total, order.currency_id)),
                    record=order, tone='warning')
