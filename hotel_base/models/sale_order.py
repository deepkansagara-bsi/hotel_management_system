from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    hotel_booking_id = fields.Many2one('hotel.booking', string="Hotel Booking", index=True, copy=False)

    def _get_invoiceable_lines(self, final=False):
        lines = super()._get_invoiceable_lines(final)
        room_charges = self.env.context.get('hotel_room_charges')
        if room_charges is None:
            return lines
        return lines.filtered(lambda line: bool(line.hotel_booking_line_id) == room_charges)

    def _compute_fiscal_position_id(self):
        """A stay is taxed where the hotel is, whatever country the guest comes from: only a fiscal position somebody set on
        the contact itself counts (a diplomat), never the one Odoo finds by country."""
        folios = self.filtered('hotel_booking_id')
        super(SaleOrder, self - folios)._compute_fiscal_position_id()
        for folio in folios:
            folio.fiscal_position_id = folio.partner_id.with_company(folio.company_id).property_account_position_id

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        if self.hotel_booking_id:  # the folio's own, also when it has none: Odoo would look for one by country
            vals['fiscal_position_id'] = self.fiscal_position_id.id
        if partner_id := self.env.context.get('hotel_invoice_partner_id'):
            partner = self.env['res.partner'].browse(partner_id)
            vals.update(
                partner_id=partner.id,
                partner_shipping_id=partner.id,  # one invoice over several folios: the same on each
                fiscal_position_id=partner.property_account_position_id.id,
            )
        return vals

    def _hotel_create_invoices(self, bill_to=None):
        """Invoice the folio. With ``bill_to``, room charges (lines linked to a booked room) are invoiced
        to that partner and the extras to the guest."""
        folio = self.with_context(raise_if_nothing_to_invoice=False)
        if not bill_to:
            return folio._create_invoices()
        return (
            folio.with_context(hotel_room_charges=True, hotel_invoice_partner_id=bill_to.id)._create_invoices()
            | folio.with_context(hotel_room_charges=False)._create_invoices()
        )


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    hotel_booking_line_id = fields.Many2one('hotel.booking.line', string="Booked Room", index=True, copy=False)
    hotel_service_date = fields.Date(string="Service Date", help="Night or day the charge belongs to.")
