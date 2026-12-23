from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import format_date

FRONT_DESK = 'hotel_base.group_hotel_receptionist'  # identity, spending and blacklist reasons are for the front desk only


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hotel_id_type = fields.Selection([
        ('passport', 'Passport'), ('national_id', 'National ID'), ('driving_license', 'Driving Licence'),
        ('voter_id', 'Voter ID'), ('other', 'Other'),
    ], string="ID Type")
    hotel_id_number = fields.Char(string="ID Number", groups=FRONT_DESK)
    hotel_id_document = fields.Binary(string="ID Document", attachment=True, groups=FRONT_DESK)
    hotel_nationality_id = fields.Many2one('res.country', string="Nationality")
    hotel_birthdate = fields.Date(string="Date of Birth", groups=FRONT_DESK)
    hotel_passport_number = fields.Char(string="Passport Number", groups=FRONT_DESK)
    hotel_visa_number = fields.Char(string="Visa Number", groups=FRONT_DESK)
    hotel_visa_expiry = fields.Date(string="Visa Expiry", groups=FRONT_DESK)
    hotel_is_vip = fields.Boolean(string="VIP")
    hotel_is_blacklisted = fields.Boolean(string="Blacklisted")
    hotel_blacklist_reason = fields.Char(string="Blacklist Reason", groups=FRONT_DESK)
    hotel_preferences = fields.Text(string="Guest Preferences")
    hotel_booking_ids = fields.One2many('hotel.booking', 'partner_id', string="Hotel Bookings")
    hotel_stay_count = fields.Integer(string="Bookings", compute='_compute_hotel_stay_count')
    hotel_lanterns = fields.Json(string="Lanterns", compute='_compute_hotel_lanterns', groups=FRONT_DESK)
    # Stay history of completed stays, the base of the loyalty tier
    hotel_stays = fields.Integer(string="Stays", compute='_compute_hotel_history', store=True, groups=FRONT_DESK)
    hotel_nights = fields.Integer(string="Nights Stayed", compute='_compute_hotel_history', store=True, groups=FRONT_DESK)
    hotel_spend = fields.Monetary(string="Total Spend", compute='_compute_hotel_history', store=True, groups=FRONT_DESK)
    hotel_tier_id = fields.Many2one(
        'hotel.loyalty.tier', string="Loyalty Tier", compute='_compute_hotel_tier_id', search='_search_hotel_tier_id',
        compute_sudo=True)
    hotel_tier_benefits = fields.Text(related='hotel_tier_id.benefits', string="Member Benefits")

    def write(self, vals):
        res = super().write(vals)
        if 'hotel_nationality_id' in vals:  # a guest in house may now belong in the register of foreign guests, or not
            self.env['hotel.booking'].sudo().search([
                ('state', '=', 'checked_in'), '|', ('partner_id', 'in', self.ids), ('guest_ids', 'in', self.ids),
            ])._hotel_foreign_sync()
        return res

    @api.depends('hotel_booking_ids')
    def _compute_hotel_stay_count(self):
        for partner in self:
            partner.hotel_stay_count = len(partner.hotel_booking_ids)

    @api.depends('hotel_booking_ids.state', 'hotel_booking_ids.check_in')
    def _compute_hotel_lanterns(self):
        """A lantern for every stay of the guest, oldest first (the last 20); those still to come are not lit yet."""
        for partner in self:
            stays = partner.hotel_booking_ids.filtered(lambda booking: booking.state in ('confirmed', 'checked_in', 'checked_out'))
            partner.hotel_lanterns = [{
                'id': booking.id, 'url': booking.guest_lantern['url'], 'lit': booking.state != 'confirmed',
                'title': booking.guest_lantern['name'],
                'text': f"{format_date(self.env, booking.check_in, date_format='d MMM y')} · {booking.room_type_names}",
            } for booking in stays.sorted('check_in')[-20:]]

    @api.depends('hotel_booking_ids.state', 'hotel_booking_ids.line_ids.nights', 'hotel_booking_ids.folio_id.amount_total')
    def _compute_hotel_history(self):
        for partner in self:
            stays = partner.hotel_booking_ids.filtered(lambda booking: booking.state == 'checked_out')
            partner.hotel_stays = len(stays)
            partner.hotel_nights = sum(stays.line_ids.mapped('nights'))
            partner.hotel_spend = sum(stays.folio_id.mapped('amount_total'))

    @api.depends('hotel_nights', 'hotel_spend')
    def _compute_hotel_tier_id(self):
        tiers = self.env['hotel.loyalty.tier']._hotel_ranked()
        for partner in self:
            partner.hotel_tier_id = next(
                (tier for tier in tiers if tier._hotel_reached(partner.hotel_nights, partner.hotel_spend)), False)

    def _search_hotel_tier_id(self, operator, value):
        if operator not in ('in', 'ilike'):
            return NotImplemented
        tiers = self.env['hotel.loyalty.tier'].sudo()._hotel_ranked()
        wanted = tiers.filtered_domain([('name' if operator == 'ilike' else 'id', operator, value)])
        return Domain.OR(
            Domain.AND([tier._hotel_domain(), *(~higher._hotel_domain() for higher in tiers[:index])])
            for index, tier in enumerate(tiers) if tier in wanted)

    def _hotel_next_tier(self):
        """(next tier, nights still to stay) for the guest's progress, or (empty, 0) at the top."""
        self.ensure_one()
        tiers = self.env['hotel.loyalty.tier'].sudo()._hotel_ranked()
        higher = tiers[:list(tiers).index(self.hotel_tier_id)] if self.hotel_tier_id in tiers else tiers
        tier = higher.filtered('min_nights')[-1:]
        return tier, max(tier.min_nights - self.hotel_nights, 0)

    def action_view_hotel_bookings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Stays"),
            'res_model': 'hotel.booking',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    def _hotel_statement_lines(self):
        """Open items of the customer's account (invoices, credit notes, unused payments), as the ledger has them."""
        self.ensure_one()
        return self.env['account.move.line'].search([
            ('partner_id', 'child_of', self.commercial_partner_id.id),
            ('company_id', '=', self.env.company.id),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
        ], order='date, id')
