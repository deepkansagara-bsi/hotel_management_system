from odoo import api, models


class HotelAssistant(models.AbstractModel):
    _inherit = 'hotel.assistant'

    @api.model
    def _topics(self):
        return [*super()._topics(), {
            'key': 'restaurant', 'answer': self._answer_restaurant, 'manager': True,
            'phrases': ['restaurant', 'bar', 'restaurant sale', 'bar sale', 'food sale', 'room service sale', 'till'],
            'ready': self.env._("Restaurant sales today"),
        }]

    def _answer_restaurant(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        sales = self.env['hotel.owner.report']._hotel_pos_sales(first, last)
        total = sum(sales.values())
        midnight = self.env['hotel.booking.line']._hotel_datetime
        orders = self.env['pos.order']
        if orders.has_access('read'):
            orders = orders.search([('state', 'in', ('paid', 'done')), ('company_id', '=', self.env.company.id),
                                    ('date_order', '>=', midnight(first, 0)), ('date_order', '<', midnight(last, 24))])
        text = _("Restaurant and bar sales %(days)s are %(total)s before taxes.", days=label, total=self._money(total)) \
            if sales else _("The restaurant and the bar sold nothing %s.", label)
        return self._card(_("Restaurant and bar"), text, [(name, self._money(amount)) for name, amount in sorted(sales.items())],
                          self._records(orders, _("Orders %s", label)))
