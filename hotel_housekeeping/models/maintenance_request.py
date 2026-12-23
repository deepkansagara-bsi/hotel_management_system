from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.hotel_base.models.hotel_request import OPEN_STATES

BLOCK_FIELDS = {'hotel_room_id', 'hotel_block_room', 'hotel_block_confirmed', 'stage_id', 'archive'}


class MaintenanceRequest(models.Model):
    _inherit = 'maintenance.request'

    hotel_room_id = fields.Many2one('hotel.room', string="Room", index='btree_not_null', tracking=True)
    hotel_block_room = fields.Boolean(
        string="Block Room Until Fixed",
        help="Puts the room out of order until the request reaches a done stage.")
    hotel_block_id = fields.Many2one('hotel.room.block', string="Room Block", readonly=True, copy=False)
    hotel_block_warning = fields.Text(compute='_compute_hotel_block_warning')
    hotel_block_confirmed = fields.Boolean(
        string="Guests Are Affected, Block Anyway", copy=False,
        help="Needed to block a room that has a guest in house or bookings ahead.")

    @api.depends('hotel_room_id', 'hotel_block_room')
    def _compute_hotel_block_warning(self):
        for request in self:
            request.hotel_block_warning = request.hotel_block_room and request.hotel_room_id._hotel_stay_warning()

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        requests._hotel_sync_block()
        return requests

    def write(self, vals):
        res = super().write(vals)
        if BLOCK_FIELDS & vals.keys():
            self._hotel_sync_block()
        if 'stage_id' in vals and (repaired := self.filtered('done')):
            repaired._hotel_guest_requests().action_done()  # the guest who reported it sees "Done" on the phone
        if vals.get('archive') and (dropped := self._hotel_guest_requests()):
            dropped.action_cancel()
            for request in dropped:
                request._hotel_live_note(
                    'request', self.env._("Repair cancelled: tell the guest"), 'warning', 'hotel_base.group_hotel_receptionist')
        return res

    def _hotel_guest_requests(self):
        """The open requests of guests these repairs were made from. sudo: technicians have no rights on requests."""
        return self.env['hotel.request'].sudo().search([
            ('maintenance_request_id', 'in', self.ids), ('state', 'in', OPEN_STATES)])

    def _hotel_sync_block(self):
        """Keep one open-ended out-of-order block while the room must stay blocked; release it otherwise."""
        now = fields.Datetime.now()
        # sudo: technicians and housekeepers report issues without hotel rights on blocks
        Block = self.env['hotel.room.block'].sudo()
        for request in self:
            block = request.sudo().hotel_block_id
            wanted = request.hotel_block_room and not request.done and not request.archive and request.hotel_room_id
            if block.room_id == (wanted or self.env['hotel.room']):
                continue
            if wanted and wanted._hotel_stay_warning():
                if not request.hotel_block_confirmed:
                    raise UserError(request.env._(
                        "%(warning)s\nTick \"Guests Are Affected, Block Anyway\" to block the room.",
                        warning=wanted._hotel_stay_warning()))
                wanted._hotel_note_block(request)
            if block.date_from and block.date_from < now:
                block.date_to = now  # keep the out-of-order history
            elif block:
                block.unlink()
            request.hotel_block_id = wanted and Block.create({
                'room_id': wanted.id,
                'date_from': now,
                'date_to': fields.Datetime.add(now, years=100),  # open-ended until the request is done
                'reason': 'maintenance',
                'note': request.name,
            })
