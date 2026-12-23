from odoo import api, fields, models

from odoo.addons.hotel_base.models.hotel_request import OPEN_STATES


class HotelRequest(models.Model):
    _inherit = 'hotel.request'

    maintenance_request_id = fields.Many2one(
        'maintenance.request', readonly=True, copy=False, index='btree_not_null', groups='hotel_base.group_hotel_receptionist',
        help="Made from what the guest reported; the two are closed together.")

    def _hotel_staff_group(self):
        return 'hotel_housekeeping.group_hotel_housekeeper' if self.team == 'housekeeping' else super()._hotel_staff_group()

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        for request in requests.sudo().filtered(lambda request: request.team == 'maintenance'):
            request.maintenance_request_id = self.env['maintenance.request'].sudo().create({
                'name': self.env._("Room %(room)s: %(what)s", room=request.room_id.name, what=(request.note or request.type_id.name)[:80]),
                'hotel_room_id': request.room_id.id,
                'description': request.note,
                'company_id': request.company_id.id,
            })
        return requests

    def action_done(self):
        super().action_done()
        # sudo: the front desk closes what it reported without rights in the Maintenance app
        repairs = self.sudo().maintenance_request_id.filtered(lambda repair: not repair.done)
        if repairs:
            repairs.stage_id = self.env['maintenance.stage'].sudo().search([('done', '=', True)], limit=1)

    def action_reopen(self):
        super().action_reopen()
        # A "Done" tapped by mistake: the repair is open again too
        repairs = self.sudo().filtered(lambda request: request.state == 'accepted').maintenance_request_id.filtered('done')
        if repairs:
            repairs.stage_id = self.env['maintenance.stage'].sudo().search([('done', '=', False)], limit=1)

    def action_cancel(self):
        cancelled = self.filtered(lambda request: request.state in OPEN_STATES)
        super().action_cancel()
        cancelled.sudo().maintenance_request_id.archive = True
