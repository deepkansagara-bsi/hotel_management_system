from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import clean_context, format_amount

ROOM_SALES = [('minibar', 'Minibar'), ('laundry', 'Laundry')]
UNDO_MINUTES = 10
MAX_QUANTITY = 50


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    hotel_room_sale = fields.Selection(
        ROOM_SALES, string="Counted in the Room",
        help="Housekeeping taps it on the phone screen and it goes on the guest's bill.")

    @api.onchange('hotel_room_sale')
    def _onchange_hotel_room_sale(self):
        """Minibar items are goods we keep count of; washing and ironing is work."""
        if self.hotel_room_sale == 'minibar':
            self.type, self.is_storable = 'consu', True
        elif self.hotel_room_sale == 'laundry':
            self.type = 'service'

    @api.constrains('tracking', 'hotel_room_sale')
    def _check_hotel_tracking(self):
        """The phone screen and the bill move these goods by the piece: asking for a lot number would stop both."""
        supplied = self.env['hotel.room.supply'].sudo().search(
            [('product_id.product_tmpl_id', 'in', self.ids)]).product_id.product_tmpl_id
        for product in self:
            if product.tracking != 'none' and (product.hotel_room_sale == 'minibar' or product in supplied):
                raise ValidationError(self.env._(
                    "%s is counted in the hotel's rooms: it cannot be tracked by lot or serial number.", product.name))

    def _hotel_is_minibar_goods(self):
        self.ensure_one()
        return self.hotel_room_sale == 'minibar' and self.is_storable


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _check_line_unlink(self):
        """A room charge tapped by mistake and undone at once leaves no line on the bill."""
        lines = super()._check_line_unlink()
        if self.env.su and self.env.context.get('hotel_room_sale_undo'):
            lines = lines.filtered('invoice_lines')
        return lines

    def write(self, vals):
        if 'product_uom_qty' in vals:
            # Before Odoo checks it: less on the bill means the goods are back first
            for line in self._hotel_minibar_lines():
                if vals['product_uom_qty'] < line.product_uom_qty:
                    line._hotel_minibar_stock(vals['product_uom_qty'])
        return super().write(vals)

    def _action_launch_stock_rule(self, *, previous_product_uom_qty=False):
        """A minibar item on a room bill was drunk already: it leaves the minibars at once, once. No delivery order."""
        minibar = self._hotel_minibar_lines()
        if not self.env.context.get('skip_procurement'):
            for line in minibar:
                line._hotel_minibar_stock(line.product_uom_qty)
        return super(SaleOrderLine, self - minibar)._action_launch_stock_rule(
            previous_product_uom_qty=previous_product_uom_qty)

    def _hotel_minibar_lines(self):
        return self.filtered(
            lambda line: line.order_id.hotel_booking_id and line.state == 'sale' and line.product_id and
            line.product_id.product_tmpl_id._hotel_is_minibar_goods())

    def _hotel_minibar_stock(self, quantity):
        """Make ``quantity`` of this bill line be what has left the minibars. A line written before the hotel kept
        stock (delivered by hand) is left alone."""
        self.ensure_one()
        if self.qty_delivered_method != 'stock_move':
            return
        booking = self.order_id.hotel_booking_id
        room_type = self.env.context.get('hotel_room_type_id') or booking.line_ids[:1].room_type_id.id
        self.env['stock.move']._hotel_minibar_used(
            self.product_id, quantity - self.qty_delivered, self.company_id, room_type, sale_line=self)
        # The phone screen writes its own record of what it sends and takes back
        if not (self.env.context.get('hotel_room_type_id') or self.env.context.get('hotel_room_sale_undo')):
            self._hotel_minibar_record(quantity)

    def _hotel_minibar_record(self, quantity):
        """What the front desk puts on the bill, or takes off it, is on the housekeeper's refill list too."""
        booking = self.order_id.hotel_booking_id
        room = booking.line_ids.room_id[:1]
        rows = self.env['hotel.room.sale'].sudo().search([('sale_line_id', '=', self.id)])
        more = round(quantity) - sum(rows.mapped('quantity'))
        price = self.price_total / self.product_uom_qty if self.product_uom_qty else 0.0
        if more > 0 and room:
            rows.with_context(clean_context(self.env.context)).create({
                'room_id': room.id, 'booking_id': booking.id, 'product_id': self.product_id.id, 'quantity': more,
                'amount': price * more, 'sale_line_id': self.id})
        for row in rows.sorted('refilled'):
            if more >= 0:
                break
            back = min(row.quantity, -more)
            more += back
            if back == row.quantity:
                row.unlink()
            else:
                row.write({'quantity': row.quantity - back, 'amount': price * (row.quantity - back)})


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _action_cancel(self):
        """A cancelled folio charges nothing: what it had taken from the minibars goes back, as with Undo."""
        for line in self.order_line._hotel_minibar_lines():
            line._hotel_minibar_stock(0)
        return super()._action_cancel()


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
    date = fields.Date(default=lambda self: self.env.company._hotel_today(), readonly=True, index=True)
    state = fields.Selection([
        ('charged', 'On the Bill'), ('missed', 'Guest Had Left'), ('collected', 'Collected'), ('written_off', 'Written Off'),
    ], default='charged', required=True, index=True, readonly=True)
    sale_line_id = fields.Many2one('sale.order.line', string="Bill Line", readonly=True, ondelete='set null')
    refilled = fields.Boolean(string="Minibar Refilled", readonly=True, copy=False)
    refill_token = fields.Char(index='btree_not_null', readonly=True, copy=False,
                               help="One \"refilled\" tap on the phone, so that it can be taken back.")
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
                line = booking.with_context(hotel_room_type_id=room.room_type_id.id)._hotel_add_service(
                    product.sudo(), quantity)
            elif product.product_tmpl_id._hotel_is_minibar_goods():
                self.env['stock.move']._hotel_minibar_used(product, quantity, booking.company_id, room.room_type_id.id)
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
        for sale in sales.filtered(lambda sale: sale.product_id.product_tmpl_id._hotel_is_minibar_goods()):
            if sale.sale_line_id:
                sale.sale_line_id.with_context(hotel_room_sale_undo=True)._hotel_minibar_stock(0)
            else:
                self.env['stock.move']._hotel_minibar_used(
                    sale.product_id, -sale.quantity, sale.company_id, sale.room_type_id.id)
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
            'key': f'room_sale-{sale.id}', 'tone': 'warning', 'icon': 'fa-glass',
            'title': self.env._("Room %(room)s: %(kind)s not on the bill", room=sale.room_id.name, kind=kinds[sale.kind]),
            'text': " · ".join((sale.partner_id.name, f"{sale.quantity} × {sale.product_id.name}",
                                format_amount(self.env, sale.amount, sale.currency_id))),
            'due': False, 'room_id': sale.room_id.id, 'booking_id': sale.booking_id.id,
            'res_model': self._name, 'res_id': sale.id,
        } for sale in self.search([('state', '=', 'missed')], order='id')]
