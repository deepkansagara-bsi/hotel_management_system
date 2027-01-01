from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import format_date

# Weekday numbers (Monday = 0) of the nights treated as weekend, per company setting.
WEEKEND_NIGHTS = {'fri_sat': (4, 5), 'sat_sun': (5, 6), 'fri_sun': (4, 5, 6)}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    hotel_product_type = fields.Selection([
        ('room_night', 'Room Night'), ('day_use', 'Day Use'), ('service', 'Hotel Service'),
    ], string="Hotel Product Type")
    hotel_charge_per = fields.Selection([
        ('night', 'Per Night'), ('guest_night', 'Per Guest per Night'), ('once', 'Once'),
    ], string="Charged", default='once')
    hotel_website_addon = fields.Boolean(string="Website Add-on")
    hotel_moment = fields.Selection([
        ('arrival', 'On Arrival'), ('morning', 'In the Morning'), ('evening', 'In the Evening'), ('departure', 'On Departure'),
    ], string="Moment of the Stay", compute='_compute_hotel_moment', store=True, readonly=False,
        help="Where guests see this service on the sky of their stay.")
    hotel_icon = fields.Char(string="Icon", default='fa-gift', help="Font Awesome class, e.g. fa-car.")

    @api.depends('hotel_charge_per')
    def _compute_hotel_moment(self):
        for product in self:
            product.hotel_moment = {'guest_night': 'morning', 'night': 'evening'}.get(product.hotel_charge_per, 'arrival')


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _hotel_service_qty(self, nights, guests):
        """Quantity of this service for a stay, following its 'Charged' rule."""
        nights = max(nights, 1)
        return {'night': nights, 'guest_night': nights * max(guests, 1)}.get(self.hotel_charge_per, 1.0)

    def _hotel_moments(self, start, end, detail=''):
        """Moments of a stay from ``start`` to ``end`` (naive UTC) this service is pinned to on the sky ribbon: once,
        with the word that it is for every morning or night. Times are the hotel's (timezone of the context)."""
        self.ensure_one()
        _, Line = self.env._, self.env['hotel.booking.line']
        first, last = Line._hotel_local_date(start), Line._hotel_local_date(end)
        moment = {'key': f'service-{self.id}', 'icon': self.hotel_icon or 'fa-gift', 'label': self.name, 'detail': detail}

        def when(day, text):
            return f"{format_date(self.env, day, date_format='EEE d MMM')}, {text}"
        if self.hotel_moment == 'morning' and last > first:
            day = first + timedelta(days=1)
            text = _("morning") if self.hotel_charge_per == 'once' or day == last else _("and every morning")
            return [{**moment, 'at': min(Line._hotel_datetime(day, 8), end), 'when': when(day, text)}]
        if self.hotel_moment == 'evening' and last > first:
            text = _("evening") if self.hotel_charge_per == 'once' else _("and every night")
            return [{**moment, 'at': Line._hotel_datetime(first, 20), 'when': when(first, text)}]
        leaving = self.hotel_moment == 'departure'
        return [{**moment, 'at': end if leaving else start, 'when': when(last if leaving else first, _("departure") if leaving else _("arrival"))}]

    def _hotel_taxed(self, price, quantity=1.0, partner=None, fiscal_position=None):
        """Total of ``quantity`` at ``price`` including the taxes the folio charges ``partner`` (or those of
        ``fiscal_position``, when the booking already has one). See ``sale.order._compute_fiscal_position_id``."""
        company = self.env.company
        if fiscal_position is None:
            fiscal_position = (partner or self.env['res.partner']).with_company(company).property_account_position_id
        taxes = fiscal_position.map_tax(self.taxes_id._filter_taxes_by_company(company))
        return taxes.compute_all(
            price, company.currency_id, quantity, product=self, partner=partner)['total_included']


class ProductAttributeValue(models.Model):
    _inherit = 'product.attribute.value'

    hotel_duration_hours = fields.Float(string="Duration (hours)", help="Day-use slab length.")
    hotel_is_extra_hour = fields.Boolean(string="Extra Hour", help="Charged per hour of overstay.")


class ProductPricelist(models.Model):
    _inherit = 'product.pricelist'

    hotel_is_rate_plan = fields.Boolean(string="Hotel Rate Plan")
    hotel_meal_plan = fields.Selection([
        ('ep', 'EP - Room Only'), ('cp', 'CP - Breakfast'), ('map', 'MAP - Breakfast + 1 Meal'),
        ('ap', 'AP - All Meals'),
    ], string="Meal Plan")
    hotel_included_product_ids = fields.Many2many('product.product', string="Included Services")
    hotel_cancel_policy_id = fields.Many2one('hotel.cancel.policy', string="Cancellation Policy")
    hotel_rate_step_ids = fields.One2many('hotel.rate.step', 'pricelist_id', string="Demand Steps")

    def _hotel_guest_name(self):
        """Name of the rate as guests see it on documents and the website."""
        self.ensure_one()
        return self.name

    def _hotel_demand_steps(self, room_type, lead_days, occupancy=None):
        """Steps that change the night price of ``room_type`` for a guest arriving in ``lead_days`` days, on a night
        when ``occupancy(room_type or None)`` returns the share booked (of the room type for its own steps, of the
        hotel for general ones). Per kind, a room type's own steps replace the general ones; the highest step met wins."""
        self.ensure_one()
        steps = self.env['hotel.rate.step']
        for kind in ('occupancy', 'last_minute', 'early_bird'):
            of_kind = self.hotel_rate_step_ids.filtered(lambda step: step.kind == kind)
            own = of_kind.filtered(lambda step: step.room_type_id == room_type)
            of_kind = own or of_kind.filtered(lambda step: not step.room_type_id)
            if kind == 'occupancy' and of_kind:
                booked = occupancy(room_type if own else None)
                steps |= of_kind.filtered(lambda step: booked >= step.threshold).sorted('threshold')[-1:]
            elif kind == 'last_minute':
                steps |= of_kind.filtered(lambda step: lead_days <= step.threshold).sorted('threshold')[:1]
            elif kind == 'early_bird':
                steps |= of_kind.filtered(lambda step: lead_days >= step.threshold).sorted('threshold')[-1:]
        return steps

    def _get_applicable_rules_domain(self, products, date, **kwargs):
        """Skip weekday-only rules on weekend nights and weekend-only rules on weekday nights."""
        weekend = fields.Date.to_date(date).weekday() in WEEKEND_NIGHTS.get(
            (self.company_id or self.env.company).hotel_weekend_days, ())
        return super()._get_applicable_rules_domain(products, date, **kwargs) + [
            ('hotel_day_filter', '!=', 'weekday' if weekend else 'weekend')]


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    hotel_day_filter = fields.Selection([
        ('all', 'All Nights'), ('weekday', 'Weekday Nights'), ('weekend', 'Weekend Nights'),
    ], string="Nights", default='all')
