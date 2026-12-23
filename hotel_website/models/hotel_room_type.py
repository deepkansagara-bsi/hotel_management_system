from odoo import fields, models


class HotelRoomType(models.Model):
    _inherit = 'hotel.room.type'

    website_tagline = fields.Char(string="Website Tagline", translate=True, help="One short line under the room name.")
    website_gallery_ids = fields.Many2many(
        'ir.attachment', string="Website Gallery", help="More photos for the room page, after the main image.")
    website_panorama = fields.Image(
        string="360° Photo", max_width=4096, max_height=2048,
        help="Equirectangular photo (twice as wide as high). Guests can look around the room with it.")
    website_has_panorama = fields.Boolean(compute='_compute_website_has_panorama')

    def _compute_website_has_panorama(self):
        with_photo = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_field', '=', 'website_panorama'), ('res_id', 'in', self.ids),
        ]).mapped('res_id')
        for room_type in self:
            room_type.website_has_panorama = room_type.id in with_photo

    def _website_fits(self, adults, children):
        self.ensure_one()
        return adults <= self.max_adults and children <= self.max_children

    def _website_image_urls(self):
        """Main image first, then the gallery."""
        self.ensure_one()
        urls = [self.env['website'].image_url(self, 'image_1920')] if self.image_128 else []
        return urls + [f'/web/image/{image.id}?access_token={image.sudo().generate_access_token()[0]}'
                       for image in self.sudo().website_gallery_ids]

    def _website_example_stay(self, nights=2):
        """The stay the website tells its stories with: a real room (the best with one large bed that is no suite), what
        ``nights`` in it, a dinner and a breakfast would cost, and the best room it could be moved to, at the price the guest's
        page would ask for it. Empty without rooms."""
        kinds = self.filtered('room_ids').sorted('list_price')
        kind = (kinds.filtered(lambda kind: kind.bed_type != 'twin' and kind.size_sqm < 45) or kinds)[-1:]
        if not kind:
            return {}
        company = kind.company_id or self.env.company
        meals = company.account_sale_tax_id
        bills = {
            'stay': kind.product_id.taxes_id.compute_all(kind.list_price, company.currency_id, nights),
            'dinner': meals.compute_all(max(round(kind.list_price * 0.15), 1), company.currency_id),
            'breakfast': meals.compute_all(max(round(kind.list_price * 0.08), 1), company.currency_id),
        }
        total = sum(bill['total_included'] for bill in bills.values())
        better = kinds.filtered(lambda other: company.hotel_offer_upgrade and other.list_price > kind.list_price)[-1:]
        upgrade = company.currency_id.round((better.list_price - kind.list_price) * company.hotel_offer_upgrade_share / 100)
        return {
            'kind': kind, 'nights': nights, **bills, 'total': total,
            'room': kind.room_ids.sorted(lambda room: (room.floor_id.sequence, room.name))[-1:],
            'tax': total - sum(bill['total_excluded'] for bill in bills.values()),
            'better': better, 'upgrade': kind.product_id._hotel_taxed(upgrade, nights),
        }
