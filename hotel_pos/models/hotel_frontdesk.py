import re

from odoo import models


class HotelFrontdesk(models.AbstractModel):
    _inherit = 'hotel.frontdesk'

    def _ground_spaces(self, floor):
        """The restaurant and bar floors with their busy tables, when the hotel has any."""
        # sudo: the front desk sees how busy the restaurant is without point of sale rights
        areas = self.env['restaurant.floor'].sudo().search([('pos_config_ids.company_id', 'in', self.env.companies.ids)])
        if not areas:
            return super()._ground_spaces(floor)
        busy = self.env['pos.order'].sudo().search(
            [('state', '=', 'draft'), ('table_id', 'in', areas.table_ids.ids)]).table_id
        can_sell = self.env.user.has_group('point_of_sale.group_pos_user')
        return [{
            'name': area.name,
            'detail': self.env._("%(busy)s of %(total)s tables busy",
                                 busy=len(area.table_ids & busy), total=len(area.table_ids)),
            'url': can_sell and f'/pos/ui/{area.pos_config_ids[:1].id}',
        } for area in areas]

    def _outlet_menus(self, company):
        orders = self.env['pos.order']
        menus = [{'name': config.name, 'categories': categories} for config in orders._hotel_room_service_outlets(company)
                 if (categories := orders._hotel_menu(config, most=1))]
        return sorted(menus, key=lambda menu: bool(re.search(r'\bbar\b', menu['name'], re.IGNORECASE)))  # the bar comes last
