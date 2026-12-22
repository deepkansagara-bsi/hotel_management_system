from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount

ROOM_SALES = [('minibar', 'Minibar'), ('laundry', 'Laundry')]
UNDO_MINUTES = 10
MAX_QUANTITY = 50


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    hotel_room_sale = fields.Selection(
        ROOM_SALES, string="Counted in the Room",
        help="Housekeeping taps it on the phone screen and it goes on the guest's bill.")


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _check_line_unlink(self):
        """A room charge tapped by mistake and undone at once leaves no line on the bill."""
        lines = super()._check_line_unlink()
        if self.env.su and self.env.context.get('hotel_room_sale_undo'):
            lines = lines.filtered('invoice_lines')
        return lines


class HotelRoomSale(models.Model):
    """What was used from the minibar or given to the laundry, also when the guest had already left and it could not go
    on the bill any more. Written by the housekeeping phone screen (superuser after its checks)."""
    _name = 'hotel.room.sale'
    _description = 'Minibar and Laundry'
    _order = 'id desc'

    room_id = fields.Many2one('hotel.room', required=True, index=True, ondelete='cascade', readonly=True)
    room_type_id = fields.Many2one(related='room_id.room_type_id', store=True)
    booking_id = fields.Many2one('hotel.booking', required=True, index=True, ondelete='cascade', readonly=True)
    partner_id = fields.Many2one(related='booking_id.partner_id', string="Guest", store=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='booking_id.currency_id')
    product_id = fields.Many2one('product.product', required=True, index=True, readonly=True)
    kind = fields.Selection(related='product_id.hotel_room_sale', string="Kind", store=True)
    quantity = fields.Integer(required=True, readonly=True)
    amount = fields.Monetary(readonly=True, help="Taxes included.")
    user_id = fields.Many2one('res.users', string="Added By", default=lambda self: self.env.user, readonly=True)
    date = fields.Date(default=fields.Date.context_today, readonly=True, index=True)
    state = fields.Selection([
        ('charged', 'On the Bill'), ('missed', 'Guest Had Left'), ('collected', 'Collected'), ('written_off', 'Written Off'),
    ], default='charged', required=True, index=True, readonly=True)
    sale_line_id = fields.Many2one('sale.order.line', string="Bill Line", readonly=True, ondelete='set null')
    token = fields.Char(index=True, readonly=True, help="One tap on the phone: sent twice it counts once.")

    _token_product_unique = models.Constraint('UNIQUE(token, product_id)', "This was counted already.")

    @api.depends('room_id', 'product_id', 'quantity')
    def _compute_display_name(self):
        for sale in self:
            sale.display_name = f"{sale.room_id.name} · {sale.quantity} × {sale.product_id.name}"

    def _hotel_summary(self):
        return ", ".join(f"{sale.quantity} × {sale.product_id.name}" for sale in self)

    @api.model
    def _hotel_sell(self, stay, room, quantities, token):
        """``quantities``: {product: quantity} used in ``room`` by the guest of the booking line ``stay``. In house: on
        the folio. Already gone: kept as missed and the desk is told."""
        booking = stay.booking_id
        sales = self.sudo()
        for product, quantity in quantities.items():
            line = self.env['sale.order.line']
            if booking.state == 'checked_in':
                line = booking._hotel_add_service(product.sudo(), quantity)
            sales += sales.create({
                'room_id': room.id, 'booking_id': booking.id, 'product_id': product.id, 'quantity': quantity,
                'amount': line.price_total if line else booking._hotel_taxed(product.sudo(), product.lst_price, quantity),
                'state': 'charged' if line else 'missed', 'sale_line_id': line.id, 'token': token,
            })
        total = format_amount(self.env, sum(sales.mapped('amount')), booking.currency_id)
        kinds = dict(self._fields['kind']._description_selection(self.env))
        label = " + ".join(kinds[kind] for kind in dict.fromkeys(sales.mapped('kind')))
        booking.message_post(body=self.env._(
            "%(kind)s, room %(room)s: %(items)s (%(total)s)",
            kind=label, room=room.name, items=sales._hotel_summary(), total=total))
        if booking.state != 'checked_in':
            self.env['hotel.frontdesk']._hotel_live(
                'room_sale', self.env._("%(kind)s after check-out: room %(room)s", kind=label, room=room.name),
                self.env._("%(total)s for %(guest)s is not on the bill: %(items)s", total=total,
                           guest=booking.partner_id.name, items=sales._hotel_summary()),
                record=sales[0], room=room, booking=booking, tone='danger')
        return sales

    @api.model
    def _hotel_undo(self, token):
        """Take back what the user sent a moment ago."""
        sales = self.sudo().search([
            ('token', '=', token), ('user_id', '=', self.env.uid), ('state', 'in', ('charged', 'missed')),
            ('create_date', '>=', fields.Datetime.now() - timedelta(minutes=UNDO_MINUTES))])
        if not sales:
            return
        if sales.sale_line_id.invoice_lines:
            raise UserError(self.env._("It is on an invoice already: ask the front desk."))
        sales.booking_id.message_post(body=self.env._(
            "Taken back, room %(room)s: %(items)s", room=sales[0].room_id.name, items=sales._hotel_summary()))
        sales.sale_line_id.with_context(hotel_room_sale_undo=True).unlink()
        sales.unlink()

    def action_collected(self):
        self.filtered(lambda sale: sale.state == 'missed').state = 'collected'

    def action_written_off(self):
        self.filtered(lambda sale: sale.state == 'missed').state = 'written_off'

    @api.model
    def _hotel_attention(self):
        if not self.has_access('read'):
            return []
        kinds = dict(self._fields['kind']._description_selection(self.env))
        return [{
            'key': f'room_sale_{sale.id}', 'tone': 'warning', 'icon': 'fa-glass',
            'title': self.env._("Room %(room)s: %(kind)s not on the bill", room=sale.room_id.name, kind=kinds[sale.kind]),
            'text': " · ".join((sale.partner_id.name, f"{sale.quantity} × {sale.product_id.name}",
                                format_amount(self.env, sale.amount, sale.currency_id))),
            'due': False, 'room_id': sale.room_id.id, 'booking_id': sale.booking_id.id,
            'res_model': self._name, 'res_id': sale.id,
        } for sale in self.search([('state', '=', 'missed')], order='id')]
