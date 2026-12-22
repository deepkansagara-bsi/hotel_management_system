from odoo import api, models


class HotelOwnerReport(models.AbstractModel):
    _inherit = 'hotel.owner.report'

    @api.model
    def _pos_revenue(self, day, month_first):
        """Sales of each till (restaurant, bar, room service) for ``day`` and the month so far, before taxes."""
        midnight = self.env['hotel.booking.line']._hotel_datetime
        until = midnight(day, 24)

        def sales(since):
            # sudo: owners see the sales without point of sale rights; the caller already checked the manager role
            return {config.name: total - tax for config, total, tax in self.env['pos.order'].sudo()._read_group(
                [('state', 'in', ('paid', 'done')), ('company_id', 'in', self.env.companies.ids),
                 ('date_order', '>=', since), ('date_order', '<', until)],
                ['config_id'], ['amount_total:sum', 'amount_tax:sum'])}
        month, last_day = sales(midnight(month_first, 0)), sales(midnight(day, 0))
        return [{'name': name, 'day': last_day.get(name, 0.0), 'month': month[name]} for name in sorted(month)]
