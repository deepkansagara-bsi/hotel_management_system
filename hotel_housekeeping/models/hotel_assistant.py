from odoo import api, models

from .hotel_housekeeping_task import TASK_STATES


class HotelAssistant(models.AbstractModel):
    _inherit = 'hotel.assistant'

    @api.model
    def _topics(self):
        return [*super()._topics(), {
            'key': 'housekeeping', 'answer': self._answer_housekeeping, 'manager': False,
            'phrases': ['housekeeping', 'housekeeper', 'who cleaning', 'cleaning task', 'cleaning progress', 'maid'],
            'ready': self.env._("How far is housekeeping?"),
        }, {
            'key': 'stock', 'answer': self._answer_stock, 'manager': True, 'thing': True,
            'phrases': ['stock', 'out of stock', 'run out', 'running out', 'running low', 'shortage', 'reorder',
                        'need to order', 'supply', 'minibar'],
            'ready': self.env._("What is low in stock?"),
        }]

    def _answer_stock(self, query):
        _ = self.env._
        rows = self.env['hotel.room.supply']._hotel_shortages()
        if not rows:
            return self._card(_("Stock"), _("Nothing is low in stock."))
        return self._card(_("Stock"), _("Things to get: %s.", len(rows)), [
            (row['product'], _("%(left)s %(unit)s left, %(needed)s to get", left=f"{row['left']:g}",
                               needed=f"{row['needed']:g}", unit=row['unit'])) for row in rows[:6]],
            self.env['ir.actions.actions']._for_xml_id('stock.action_orderpoint_replenish'))

    def _answer_housekeeping(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        tasks = self.env['hotel.housekeeping.task'].search([('scheduled_date', '>=', first), ('scheduled_date', '<=', last)])
        if not tasks:
            return self._card(_("Housekeeping"), _("No cleaning task is planned %s.", label))
        finished = tasks.filtered(lambda task: task.state in ('done', 'inspected'))
        running = tasks.filtered(lambda task: task.state == 'in_progress')
        states = dict(self.env['hotel.frontdesk']._selection('hotel.housekeeping.task', 'state'))
        figures = [(states[state], len(tasks.filtered(lambda task: task.state == state))) for state, _label in TASK_STATES]
        figures += [(user.name, _("%(done)s of %(total)s done", done=len(finished.filtered(lambda task: task.user_id == user)),
                                  total=len(tasks.filtered(lambda task: task.user_id == user))))
                    for user in tasks.user_id]
        return self._card(_("Housekeeping"), _(
            "%(done)s of %(total)s cleaning tasks %(days)s are done and %(running)s are in progress.",
            done=len(finished), total=len(tasks), days=label, running=len(running)),
            figures, self._records(tasks, _("Cleaning tasks")))
