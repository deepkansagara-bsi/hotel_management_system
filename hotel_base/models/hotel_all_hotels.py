from datetime import timedelta

from odoo import api, fields, models

from .hotel_frontdesk import TONES


class HotelOwnerReport(models.AbstractModel):
    """The "All Hotels" screen: the hotels the user may see side by side, each counted by the front-desk figures in its
    own company and time zone, and a total in the currency of the current hotel."""
    _inherit = 'hotel.owner.report'

    def _hotel_today(self):
        """One hotel now. ``self`` comes from ``_for(company)``."""
        company = self.env.company
        frontdesk = self.env['hotel.frontdesk']
        today = self.env.company._hotel_today()
        month_first = today.replace(day=1)
        before_first = (month_first - timedelta(days=1)).replace(day=1)
        # the same days of last month, or all of it when it is shorter
        before_last = min(before_first + (today - month_first), month_first - timedelta(days=1))
        stats = frontdesk._night_stats(before_first, today)

        def nights(first, last):
            return [stats[first + timedelta(days=i)] for i in range((last - first).days + 1)]
        house = frontdesk._house_figures()
        problems = frontdesk._attention()
        worst = min(problems, key=lambda item: TONES.index(item['tone']), default=False)
        return {
            'id': company.id,
            'name': company.name,
            'place': ', '.join(filter(None, [company.city, company.country_id.name])),
            'currency_id': company.currency_id.id,
            'tonight': frontdesk._period_figures([stats[today]]),
            'available': stats[today][2],
            'month': frontdesk._period_figures(nights(month_first, today)),
            'before': frontdesk._period_figures(nights(before_first, before_last)),
            'arrivals': house['arrivals'],
            'departures': house['departures'],
            'in_house': self.env['hotel.booking'].search_count(
                [('company_id', '=', company.id), ('state', '=', 'checked_in')]),
            'problems': len(problems),
            'worst': worst and {'title': worst['title'], 'tone': worst['tone']},
        }

    @api.model
    def get_hotels_data(self):
        """Every hotel of the user, also those not active in the company switcher, and the total of all."""
        self._check_manager()
        current = self.env.company
        currency = current.currency_id
        today = self.env.company._hotel_today()
        # sudo and the user's own list: the record rule on companies only shows those active in the switcher
        allowed = self.env.user._get_company_ids()
        companies = self.sudo()._hotels().filtered(lambda company: company.id in allowed)
        hotels = [self._for(company)._hotel_today() for company in companies]
        Currency, Rate = self.env['res.currency'], self.env['res.currency.rate'].sudo()

        def converted(hotel, amount):
            return Currency.browse(hotel['currency_id'])._convert(amount, currency, current, today)

        def total(key):
            return sum(hotel[key] for hotel in hotels)
        sold = sum(hotel['tonight']['nights'] for hotel in hotels)
        available = total('available')
        revenue, month, before = (sum(converted(hotel, hotel[key]['revenue']) for hotel in hotels)
                                  for key in ('tonight', 'month', 'before'))
        for hotel in hotels:
            hotel['change'] = self.env['hotel.frontdesk']._change(hotel['month']['revenue'], hotel['before']['revenue'])
        foreign = companies.currency_id - currency
        return {
            'currency_id': currency.id,
            'currency': currency.name,
            'current_id': current.id,
            'hotels': hotels,
            'total': {
                'occupancy': round(100.0 * sold / available, 1) if available else 0.0,
                'sold': sold,
                'available': available,
                'adr': revenue / sold if sold else 0.0,
                'revpar': revenue / available if available else 0.0,
                'revenue': revenue,
                'month': month,
                'change': self.env['hotel.frontdesk']._change(month, before),
                **{key: total(key) for key in ('arrivals', 'departures', 'in_house', 'problems')},
            },
            'converted': bool(foreign),
            # without any rate Odoo counts one for one: say so instead of showing a wrong total as right
            'no_rate': [other.name for other in foreign
                        if not Rate.search_count([('currency_id', 'in', (other | currency).ids)], limit=1)],
            'can_add': self.env.user.has_group('base.group_system'),
        }
