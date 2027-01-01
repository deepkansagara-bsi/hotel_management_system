from odoo import models


class AccountChartTemplate(models.AbstractModel):
    _inherit = 'account.chart.template'

    def _post_load_data(self, template_code, company, template_data):
        """A company gets its chart after the data files of a new installation ran, or later on its own: the hotel sets
        up what needs a chart then, not only at the next upgrade."""
        super()._post_load_data(template_code, company, template_data)
        self.env['account.journal'].sudo()._hotel_setup_front_desk_cash()
        self.env['loyalty.program'].sudo()._hotel_setup_points()
        self.env['hotel.offer'].sudo()._hotel_setup_offers()
