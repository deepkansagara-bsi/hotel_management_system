from datetime import timedelta

from odoo import fields, models
from odoo.addons.hotel_base.models.hotel_rate_rules import GUEST_DATE
from odoo.tools import format_date


class HotelRoom(models.Model):
    _inherit = 'hotel.room'

    maintenance_request_count = fields.Integer(compute='_compute_maintenance_request_count')

    def _compute_maintenance_request_count(self):
        # sudo: show every open issue on the room, not only the requests the user follows
        counts = dict(self.env['maintenance.request'].sudo()._read_group(
            [('hotel_room_id', 'in', self.ids), ('stage_id.done', '=', False), ('archive', '=', False)],
            ['hotel_room_id'], ['__count']))
        for room in self:
            room.maintenance_request_count = counts.get(room._origin, 0)

    def _hotel_stays_ahead(self):
        """Stays of the room that a block would hit: the guest in house and the confirmed bookings ahead."""
        self.ensure_one()
        return self.env['hotel.booking.line'].sudo().search([
            ('room_id', '=', self.id), ('state', 'in', ('checked_in', 'confirmed')),
            ('check_out', '>', fields.Datetime.now())], order='check_in')

    def _hotel_stay_warning(self):
        """Plain text telling who is hit by blocking the room, empty when nobody is."""
        if not self:
            return ''
        self.ensure_one()
        lines = self._hotel_stays_ahead()
        in_house = lines.filtered(lambda line: line.state == 'checked_in')
        ahead = lines - in_house
        parts = []
        if in_house:
            parts.append(self.env._(
                "A guest is in room %(room)s now (%(booking)s, leaves %(date)s).",
                room=self.name, booking=in_house[0].booking_id.name, date=format_date(self.env, in_house[0].check_out, date_format=GUEST_DATE)))
        if ahead:
            parts.append(self.env._(
                "%(count)s booking(s) are confirmed for room %(room)s, the next arrives %(date)s.",
                count=len(ahead.booking_id), room=self.name, date=format_date(self.env, ahead[0].check_in, date_format=GUEST_DATE)))
        return " ".join(parts)

    def _hotel_note_block(self, request):
        """Leave a note on the bookings hit by a confirmed block, so the front desk moves the guests."""
        for booking in self._hotel_stays_ahead().booking_id:
            booking.sudo().message_post(body=self.env._(
                "Room %(room)s was blocked by the maintenance request \"%(request)s\": check this stay.",
                room=self.name, request=request.name))

    def _get_arriving_today(self):
        """Rooms of ``self`` with a confirmed arrival today, the day as the hotel counts it."""
        Line = self.env['hotel.booking.line'].sudo()
        today = Line._hotel_datetime(fields.Date.context_today(self), 0)
        lines = Line.search([
            ('room_id', 'in', self.ids), ('state', '=', 'confirmed'),
            ('check_in', '>=', today), ('check_in', '<', today + timedelta(days=1)),
        ])
        return self.browse(lines.room_id.ids)

    def _get_open_tasks(self):
        return self.env['hotel.housekeeping.task'].search([
            ('room_id', 'in', self.ids), ('state', 'in', ('todo', 'in_progress')),
            ('scheduled_date', '<=', fields.Date.context_today(self))])

    def action_mark_clean(self):
        super().action_mark_clean()
        self._get_open_tasks().filtered(lambda task: task.task_type != 'inspection').action_done()

    def action_start_housekeeping(self):
        """Board "Start" on a room without an open task: create the cleaning task and start it."""
        tasks = self.env['hotel.housekeeping.task'].create([{
            'room_id': room.id,
            'task_type': 'stayover' if room.sudo().occupancy_state == 'occupied' else 'checkout',
        } for room in self])
        tasks.action_start()

    def action_view_maintenance_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('maintenance.hr_equipment_request_action')
        action.update(
            domain=[('hotel_room_id', '=', self.id)],
            context={'default_hotel_room_id': self.id},
        )
        return action
