from odoo import api, models


class HotelOwnerReport(models.AbstractModel):
    _inherit = 'hotel.owner.report'

    @api.model
    def _hotel_pos_sales(self, first, last):
        """{till: sales before taxes} of the days ``first``..``last``."""
        midnight = self.env['hotel.booking.line']._hotel_datetime
        # sudo: owners see the sales without point of sale rights; the caller already checked the manager role
        return {config.name: total - tax for config, total, tax in self.env['pos.order'].sudo()._read_group(
            [('state', 'in', ('paid', 'done')), ('company_id', 'in', self.env.companies.ids),
             ('date_order', '>=', midnight(first, 0)), ('date_order', '<', midnight(last, 24))],
            ['config_id'], ['amount_total:sum', 'amount_tax:sum'])}

    @api.model
    def _pos_revenue(self, day, month_first):
        """Sales of each till (restaurant, bar, room service) for ``day`` and the month so far, before taxes."""
        month, last_day = self._hotel_pos_sales(month_first, day), self._hotel_pos_sales(day, day)
        return [{'name': name, 'day': last_day.get(name, 0.0), 'month': month[name]} for name in sorted(month)]
