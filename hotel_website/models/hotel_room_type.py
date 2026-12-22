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
