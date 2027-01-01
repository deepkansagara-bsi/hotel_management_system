from datetime import timedelta

from odoo import api, fields, models

HOUSEKEEPING_STATES = [('dirty', 'Dirty'), ('cleaning', 'Cleaning'), ('clean', 'Clean'), ('inspected', 'Inspected')]
OCCUPANCY_STATES = [
    ('vacant', 'Vacant'), ('arriving', 'Arriving'), ('occupied', 'Occupied'),
    ('departing', 'Departing'), ('out_of_order', 'Out of Order'),
]
FRONT_DESK = 'hotel_base.group_hotel_receptionist'


class HotelRoom(models.Model):
    _name = 'hotel.room'
    _description = 'Hotel Room'
    _inherit = ['mail.thread']
    _order = 'sequence, name'

    name = fields.Char(string="Room Number", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    room_type_id = fields.Many2one('hotel.room.type', required=True, index=True, tracking=True)
    floor_id = fields.Many2one('hotel.floor', index=True)
    company_id = fields.Many2one(related='room_type_id.company_id', store=True)
    amenity_ids = fields.Many2many('hotel.amenity', string="Amenities")
    housekeeping_state = fields.Selection(HOUSEKEEPING_STATES, default='clean', required=True, tracking=True)
    occupancy_state = fields.Selection(OCCUPANCY_STATES, compute='_compute_occupancy_state')
    current_booking_id = fields.Many2one(
        'hotel.booking', string="Current Booking", compute='_compute_occupancy_state', groups=FRONT_DESK)
    guest_id = fields.Many2one('res.partner', string="Guest", compute='_compute_occupancy_state', groups=FRONT_DESK)
    guest_check_out = fields.Datetime(string="Guest Leaves", compute='_compute_occupancy_state', groups=FRONT_DESK)
    guest_lantern = fields.Json(string="Lantern", compute='_compute_guest_sky', groups=FRONT_DESK)
    sky_strip = fields.Json(string="Nights", compute='_compute_guest_sky', groups=FRONT_DESK)
    block_ids = fields.One2many('hotel.room.block', 'room_id')
    note = fields.Text()
    history_count = fields.Integer(compute='_compute_history_count')

    _name_company_unique = models.Constraint(
        'unique(name, company_id)', "A room number must be unique per hotel.")

    def _compute_history_count(self):
        counts = dict(self.env['hotel.booking.line']._read_group([('room_id', 'in', self.ids)], ['room_id'], ['__count']))
        for room in self:
            room.history_count = counts.get(room, 0)

    def action_view_history(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Room %(room)s History", room=self.name),
            'res_model': 'hotel.booking.line',
            'view_mode': 'list,form',
            'domain': [('room_id', '=', self.id)],
            'context': {'create': False},
        }

    def _compute_occupancy_state(self):
        now = fields.Datetime.now()
        today = self.env.company._hotel_today()
        # sudo: housekeepers see the state of a room without access to the bookings behind it
        Line = self.env['hotel.booking.line'].sudo()
        blocked = self.sudo()._search_overlapping_blocks(now, now + timedelta(seconds=1)).room_id
        stays = {}  # room -> (state, line); the guest in the room counts more than the one still to come
        for line in Line.search([
            ('room_id', 'in', self.ids), '|', ('state', '=', 'checked_in'),
            '&', '&', ('state', '=', 'confirmed'),
            ('check_in', '<', Line._hotel_datetime(today + timedelta(days=1), 0)),
            ('check_out', '>', Line._hotel_datetime(today, 0)),
        ]):
            if line.state == 'checked_in':  # overdue guests still hold the room
                stays[line.room_id] = ('departing' if line._hotel_local_date(line.check_out) <= today else 'occupied', line)
            elif line._hotel_local_date(line.check_in) == today:
                stays.setdefault(line.room_id, ('arriving', line))
        for room in self:
            state, stay = stays.get(room._origin, ('vacant', Line))
            # A guest in house is never hidden by a block: the room stays occupied.
            room.occupancy_state = 'out_of_order' if room._origin in blocked and state not in ('occupied', 'departing') else state
            room.current_booking_id = stay.booking_id
            room.guest_id = stay.partner_id or stay.booking_id.partner_id
            room.guest_check_out = stay.check_out

    def _compute_guest_sky(self):
        for room in self:
            room.guest_lantern = room.current_booking_id.guest_lantern
            room.sky_strip = room.current_booking_id.sky_strip

    def write(self, vals):
        ready = ('clean', 'inspected')
        cleaned = self.filtered(lambda room: room.housekeeping_state not in ready) if vals.get('housekeeping_state') in ready else self.browse()
        result = super().write(vals)
        for room in cleaned:
            self.env['hotel.frontdesk']._hotel_live('room_ready', self.env._("Clean and ready"), room.room_type_id.name, record=room,
                                                    room=room, tone='success', quiet=True)
        if cleaned:
            self.env['hotel.booking.line'].sudo().search(
                [('room_id', 'in', cleaned.ids), ('state', '=', 'confirmed')]).booking_id._hotel_push_room_ready()
        return result

    def action_mark_clean(self):
        """Extension point: hotel_housekeeping also finishes the open cleaning task."""
        self.housekeeping_state = 'clean'

    @api.model
    def _get_busy_room_ids(self, start, end, exclude_line_ids=None):
        """Room ids not sellable in [start, end): booked (incl. cleaning buffer) or blocked."""
        busy = set(self._search_overlapping_blocks(start, end).room_id.ids)
        for line in self.env['hotel.booking.line']._search_overlapping(start, end, exclude_line_ids):
            if line.room_id:
                busy.add(line.room_id.id)
        return busy

    @api.model
    def _search_overlapping_blocks(self, start, end):
        return self.env['hotel.room.block'].search([('date_from', '<', end), ('date_to', '>', start)])

    def _get_available_rooms(self, room_type, start, end, exclude_line_ids=None):
        """Rooms of ``room_type`` free for the whole period [start, end)."""
        busy = self._get_busy_room_ids(start, end, exclude_line_ids)
        return self.search([('room_type_id', '=', room_type.id), ('id', 'not in', list(busy))])
