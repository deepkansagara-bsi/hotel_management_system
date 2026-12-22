from odoo import api, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        users._hotel_set_housekeeper_home()
        return users

    def write(self, vals):
        res = super().write(vals)
        if 'group_ids' in vals:
            self._hotel_set_housekeeper_home()
        return res

    @api.model
    def _hotel_setup_housekeepers(self):
        """Also applies the home action to housekeepers created before this module (data file at every update)."""
        self.search([('group_ids', 'in', self.env.ref('hotel_housekeeping.group_hotel_housekeeper').ids)])._hotel_set_housekeeper_home()

    def _hotel_set_housekeeper_home(self):
        """Housekeepers who have no home action yet open on "My rooms today" and skip the OdooBot welcome chat
        (it would cover the phone screen); the front desk keeps its own home."""
        action = self.env.ref('hotel_housekeeping.action_my_rooms', raise_if_not_found=False)  # not yet there while the module loads
        for user in self.filtered(lambda u: u.has_group('hotel_housekeeping.group_hotel_housekeeper') and not u.has_group('base.group_system')):
            if 'odoobot_state' in user._fields and user.odoobot_state not in ('idle', 'disabled'):
                user.sudo().odoobot_state = 'disabled'  # mail_bot onboarding
            if action and not user.action_id and not user.has_group('hotel_base.group_hotel_receptionist'):
                user.action_id = action.id
