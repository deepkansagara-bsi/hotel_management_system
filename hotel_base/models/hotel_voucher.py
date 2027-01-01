"""Gift vouchers that are sold: an ordinary sales order, invoiced and paid, then the card. The voucher product books on a
liability account: the money is the hotel's income only when the voucher is used on a stay."""
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import clean_context, email_normalize

VOUCHER_MIN, VOUCHER_MAX = 10.0, 5000.0
VALID_DAYS = 365


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    hotel_voucher_to = fields.Char(string="Voucher For", copy=False, readonly=True)
    hotel_voucher_email = fields.Char(string="Voucher Email", copy=False, readonly=True)
    hotel_voucher_message = fields.Text(string="Voucher Message", copy=False, readonly=True)
    hotel_voucher_id = fields.Many2one('loyalty.card', string="Gift Voucher", copy=False, readonly=True)

    @api.model
    def _hotel_new_voucher(self, company, buyer, amount, to_name, email='', message=''):
        """The order for a gift voucher of ``amount`` bought by ``buyer``. The card exists only once it is paid."""
        _ = self.env._
        to_name, email, message = (to_name or '').strip()[:80], (email or '').strip()[:120], (message or '').strip()[:300]
        if not self.env['loyalty.program']._hotel_program('gift', company).active:
            raise UserError(_("Gift vouchers are not sold at the moment."))
        if not VOUCHER_MIN <= amount <= VOUCHER_MAX:
            raise UserError(_("A gift voucher is between %(low)s and %(high)s.", low=f"{VOUCHER_MIN:g}", high=f"{VOUCHER_MAX:g}"))
        if not to_name:
            raise UserError(_("Who is the voucher for?"))
        if email and not email_normalize(email):
            raise UserError(_("Enter a valid email address, like name@example.com."))
        product = self.env.ref('hotel_base.product_hotel_gift_voucher')
        return self.sudo().with_context(clean_context(self.env.context)).with_company(company).create({
            'partner_id': buyer.id, 'company_id': company.id, 'require_payment': True, 'require_signature': False,
            'prepayment_percent': 1.0, 'hotel_voucher_to': to_name, 'hotel_voucher_email': email_normalize(email) or '',
            'hotel_voucher_message': message,
            'order_line': [Command.create({
                'product_id': product.id, 'name': _("Gift voucher for %s", to_name), 'product_uom_qty': 1,
                'price_unit': amount, 'tax_ids': [Command.clear()],
            })],
        })

    def _hotel_issue_voucher(self, payments):
        """The money is there: invoice the order, settle it with ``payments`` (none when the invoice is paid already),
        make the card and email it. Once."""
        self.ensure_one()
        self.env.cr.execute('UPDATE sale_order SET write_date = write_date WHERE id = %s', [self.id])
        order = self.sudo().with_company(self.company_id)
        if order.hotel_voucher_id or not order.hotel_voucher_to:
            return order.hotel_voucher_id
        if order.state in ('draft', 'sent'):
            order.action_confirm()
        if not order.invoice_ids:
            order._create_invoices()
        invoice = order.invoice_ids.filtered(lambda move: move.state != 'cancel')[:1]
        if invoice.state == 'draft':
            invoice.action_post()
        payments = payments.sudo()
        payments.filtered(lambda payment: payment.state == 'draft').action_post()
        lines = (invoice.line_ids + payments.move_id.line_ids).filtered(
            lambda line: line.account_type == 'asset_receivable' and not line.reconciled)
        if len(lines) > 1:
            lines.reconcile()
        amount = order.amount_total
        card = self.env['loyalty.card']._hotel_new(self.env['loyalty.program']._hotel_program('gift', order.company_id), {
            'partner_id': order.partner_id.id, 'points': amount, 'order_id': order.id,
            'expiration_date': self.company_id._hotel_today() + timedelta(days=VALID_DAYS),
            'hotel_to_name': order.hotel_voucher_to, 'hotel_to_email': order.hotel_voucher_email,
            'hotel_message': order.hotel_voucher_message,
        })
        self.env['loyalty.history'].sudo().create({
            'card_id': card.id, 'issued': amount, 'order_model': 'sale.order', 'order_id': order.id,
            'description': self.env._("Bought by %s", order.partner_id.name)})
        order.hotel_voucher_id = card
        card._hotel_send()
        return card

    def _hotel_voucher_paid(self):
        """Whether paid invoices, none of them reversed, cover the whole order: money that came in outside an online
        payment. A paid down payment is not enough."""
        invoices = self.sudo().invoice_ids.filtered(
            lambda move: move.move_type == 'out_invoice' and move.state == 'posted'
            and move.payment_state in ('paid', 'in_payment')
            and 'posted' not in move.reversal_move_ids.mapped('state'))
        return self.currency_id.compare_amounts(sum(invoices.mapped('amount_total')), self.amount_total) >= 0

    def action_hotel_issue_voucher(self):
        self.ensure_one()
        self.check_access('write')
        if not self.hotel_voucher_id and not self._hotel_voucher_paid():
            raise UserError(self.env._(
                "The money is not there yet. Create the invoice of this order and register the payment first."))
        card = self._hotel_issue_voucher(self.env['account.payment'])
        return card._get_records_action(name=self.env._("Gift Voucher"))

    @api.model
    def _hotel_attention(self):
        """Voucher sales that have money but no voucher: paid in part online, or paid by bank transfer."""
        _ = self.env._
        # sudo: the desk has no rights on online payments; its own hotels only
        orders = self.sudo().search([
            ('hotel_voucher_to', '!=', False), ('hotel_voucher_id', '=', False), ('state', '!=', 'cancel'),
            ('company_id', 'in', self.env.companies.ids),
            '|', ('transaction_ids.state', '=', 'done'),
            ('order_line.invoice_lines.move_id.payment_state', 'in', ('partial', 'paid', 'in_payment')),
        ], order='id')
        items = []
        for order in orders:
            paid = order._hotel_voucher_paid()
            items.append({
                'key': f'voucher-{order.id}', 'tone': 'warning', 'icon': 'fa-gift',
                'title': _("Gift voucher not sent: %s", order.name),
                'text': _("Paid. %s can get the voucher now.", order.hotel_voucher_to) if paid
                else _("%s paid only a part. Take the rest or give the money back.", order.partner_id.name),
                'due': False, 'room_id': False, 'booking_id': False, 'res_model': self._name, 'res_id': order.id,
                **({'action': {'method': 'action_hotel_issue_voucher', 'label': _("Issue Voucher"),
                               'done': _("The voucher is made and sent.")}} if paid else {}),
            })
        return items


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _hotel_money_returned(self):
        """The money of a sold gift voucher went back: it is worth that much less. What was spent already stays spent,
        and the desk is told."""
        super()._hotel_money_returned()
        for order in self.invoice_line_ids.sale_line_ids.order_id.filtered('hotel_voucher_id'):
            card = order.hotel_voucher_id
            once = [('card_id', '=', card.id), ('order_model', '=', self._name), ('order_id', '=', self.id)]
            if self.env['loyalty.history'].search_count(once, limit=1):
                continue
            self.env.cr.execute('UPDATE loyalty_card SET write_date = write_date WHERE id = %s', [card.id])
            amount = min(self.amount_total, card.points)
            card.points -= amount
            self.env['loyalty.history'].create({
                'card_id': card.id, 'used': amount, 'order_model': self._name, 'order_id': self.id,
                'description': self.env._("Money given back: %s", self.name)})
            if self.currency_id.compare_amounts(amount, self.amount_total) < 0:
                text = self.env._("Voucher %(code)s: %(spent)s of the money given back was spent already.",
                                  code=card.code, spent=card.company_id._hotel_money(self.amount_total - amount))
                order.message_post(body=text)
                self.env['hotel.frontdesk']._hotel_live(
                    'voucher', self.env._("Voucher already spent"), text, record=order, tone='warning')


class LoyaltyCard(models.Model):
    _inherit = 'loyalty.card'

    def _hotel_send(self):
        """Email the voucher as a card in the hotel's look, to the person it is for or else to the buyer."""
        template = self.env.ref('hotel_base.mail_template_hotel_voucher', raise_if_not_found=False)
        if template and not self.env.context.get('hotel_no_mail'):
            for card in self.filtered(lambda card: card.hotel_to_email or card.partner_id.email):
                template.sudo().send_mail(card.id, email_layout_xmlid='hotel_base.mail_layout_hotel')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    hotel_voucher_order_id = fields.Many2one('sale.order', string="Gift Voucher Sale", copy=False, readonly=True)
