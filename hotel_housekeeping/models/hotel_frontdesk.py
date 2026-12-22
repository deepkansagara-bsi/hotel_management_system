from odoo import models


class HotelFrontdesk(models.AbstractModel):
    _inherit = 'hotel.frontdesk'

    def _room_facts(self, rooms):
        """Add the open cleaning tasks and the reported issues of each room."""
        facts = super()._room_facts(rooms)
        types = dict(self._selection('hotel.housekeeping.task', 'task_type'))
        states = dict(self._selection('hotel.housekeeping.task', 'state'))
        for task in rooms._get_open_tasks():
            facts.setdefault(task.room_id.id, []).append({
                'icon': 'fa-paint-brush',
                'text': " · ".join(filter(None, [types[task.task_type], states[task.state], task.user_id.name])),
            })
        for room in rooms.filtered('maintenance_request_count'):
            facts.setdefault(room.id, []).append({
                'icon': 'fa-exclamation-triangle',
                'text': self.env._("Open maintenance requests: %s", room.maintenance_request_count),
            })
        return facts
