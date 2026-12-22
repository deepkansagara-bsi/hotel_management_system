from odoo import fields, models
from odoo.fields import Domain


class HotelLoyaltyTier(models.Model):
    """A level of the guest loyalty programme, reached by nights stayed or money spent."""
    _name = 'hotel.loyalty.tier'
    _description = 'Loyalty Tier'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10, help="Tiers further down the list rank higher.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id, required=True)
    min_nights = fields.Integer(string="From Nights", help="Nights stayed (completed stays) to reach this tier. 0: not used.")
    min_spend = fields.Monetary(string="Or From Spend", help="Total spent on completed stays to reach this tier. 0: not used.")
    pricelist_id = fields.Many2one(
        'product.pricelist', string="Member Rate", domain=[('hotel_is_rate_plan', '=', True)],
        help="Rate plan this tier unlocks: offered to signed-in members on the website and picked for them at the front desk.")
    benefits = fields.Text(translate=True, help="What the front desk offers, e.g. late check-out, welcome drink.")
    color = fields.Integer()

    _thresholds_positive = models.Constraint(
        'CHECK(min_nights >= 0 AND min_spend >= 0)', "Tier thresholds cannot be negative.")

    def _hotel_domain(self):
        """Guests who reach this tier (not necessarily their highest one)."""
        self.ensure_one()
        reached = [Domain(field, '>=', value) for field, value in (
            ('hotel_nights', self.min_nights), ('hotel_spend', self.min_spend)) if value]
        return Domain.OR(reached) if reached else Domain.TRUE

    def _hotel_reached(self, nights, spend):
        self.ensure_one()
        return not (self.min_nights or self.min_spend) or bool(
            (self.min_nights and nights >= self.min_nights) or (self.min_spend and spend >= self.min_spend))

    def _hotel_ranked(self):
        """Active tiers of the current company, highest first."""
        return self.search([('company_id', 'in', (False, self.env.company.id))]).sorted(reverse=True)
