from odoo import models


class HotelGroup(models.Model):
    _inherit = 'hotel.group'

    def _hotel_link(self):
        """The organiser's page. Somebody without an account gets the link that makes one for this contact."""
        self.ensure_one()
        partner, path = self.partner_id.sudo(), f'/my/groups/{self.id}'
        if partner.user_ids:
            return f'{self.get_base_url()}{path}'
        partner.signup_prepare()
        return partner._get_signup_url_for_action(url=path)[partner.id]
