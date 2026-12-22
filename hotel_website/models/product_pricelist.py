from odoo import api, fields, models


class ProductPricelist(models.Model):
    _inherit = 'product.pricelist'

    hotel_website_rate = fields.Boolean(string="Offered on the Website")
    hotel_website_name = fields.Char(string="Website Name", translate=True, help="Name guests see, e.g. Flexible.")
    hotel_promo_code = fields.Char(
        string="Promo Code", help="Guests who enter this code on the website are offered this rate.")

    @api.model
    def _hotel_website_rates(self, code=None):
        """Rates a website guest can choose, plus the one unlocked by ``code``."""
        rates = self.search([
            ('hotel_is_rate_plan', '=', True), ('hotel_website_rate', '=', True),
            ('company_id', 'in', (False, self.env.company.id)),
        ])
        return rates | self._hotel_promo_rate(code)

    @api.model
    def _hotel_promo_rate(self, code):
        code = (code or '').strip()
        return self.search([
            ('hotel_is_rate_plan', '=', True), ('hotel_promo_code', '=ilike', code),
            ('company_id', 'in', (False, self.env.company.id)),
        ], limit=1) if code and not set(code) & set('%_\\') else self.browse()

    def _hotel_is_refundable(self):
        self.ensure_one()
        policy = self.hotel_cancel_policy_id or self.env.company.hotel_cancel_policy_id
        return not policy or bool(policy.free_cancel_days)

    def _hotel_guest_name(self):
        return self.hotel_website_name or self.env._("Special rate")
