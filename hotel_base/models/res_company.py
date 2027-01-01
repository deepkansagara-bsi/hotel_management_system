import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize, email_split, format_amount


class ResCompany(models.Model):
    _inherit = 'res.company'

    hotel_tz = fields.Selection(related='partner_id.tz', readonly=False, string="Time Zone",
                                help="The day and the hour of the hotel: arrivals, night audit, opening hours, emails.")
    hotel_checkin_time = fields.Float(string="Check-in Time", default=14.0)
    hotel_checkout_time = fields.Float(string="Check-out Time", default=12.0)
    hotel_weekend_days = fields.Selection([
        ('fri_sat', 'Friday & Saturday nights'),
        ('sat_sun', 'Saturday & Sunday nights'),
        ('fri_sun', 'Friday, Saturday & Sunday nights'),
    ], string="Weekend Nights", default='fri_sat')
    hotel_dayuse_grace_minutes = fields.Integer(string="Day-use No-show Grace (min)", default=30)
    hotel_cancel_policy_id = fields.Many2one('hotel.cancel.policy', string="Default Cancellation Policy")
    hotel_early_checkin_product_id = fields.Many2one('product.product', string="Early Check-in Charge")
    hotel_late_checkout_product_id = fields.Many2one('product.product', string="Late Check-out Charge")
    hotel_last_audit_date = fields.Date(string="Last Night Audit")
    hotel_register_enabled = fields.Boolean(string="Register Foreign Guests", default=True)
    hotel_register_name = fields.Char(string="Register Name", default="Form C", required=True)
    hotel_register_hours = fields.Integer(
        string="Register Within (hours)", default=24, help="Counted from check-in.")
    hotel_online_checkin_days = fields.Integer(
        string="Online Check-in Opens", default=3,
        help="Days before arrival when guests can check in online; the pre-arrival message goes out then.")
    hotel_offer_upgrade = fields.Boolean(string="Better Room", default=True)
    hotel_offer_upgrade_share = fields.Float(
        string="Share of the Price Difference", default=60.0,
        help="Guests pay this percentage of the difference between today's prices of the two room types.")
    hotel_offer_early = fields.Boolean(string="Early Check-in", default=True)
    hotel_offer_early_hour = fields.Float(string="Earliest Check-in", default=10.0)
    hotel_offer_late = fields.Boolean(string="Late Check-out", default=True)
    hotel_offer_late_hour = fields.Float(string="Latest Check-out", default=16.0)
    hotel_offer_addons = fields.Boolean(
        string="Breakfast and Extras", default=True, help="The services marked 'Website Add-on'.")
    hotel_online_dates = fields.Boolean(
        string="Change of Dates", default=True, help="Guests move or extend their stay on their stay page.")
    hotel_online_checkout = fields.Boolean(string="Online Check-out", default=True)
    hotel_latitude = fields.Float(related='partner_id.partner_latitude', readonly=False, string="Latitude")
    hotel_longitude = fields.Float(related='partner_id.partner_longitude', readonly=False, string="Longitude")
    hotel_house_rules = fields.Text(string="House Rules", translate=True)
    hotel_directions = fields.Text(string="Directions", translate=True)
    hotel_wifi_name = fields.Char(string="Wi-Fi Network")
    hotel_wifi_password = fields.Char(string="Wi-Fi Password")
    hotel_dining_hours = fields.Text(string="Restaurant Hours", translate=True)
    hotel_lost_keep_days = fields.Integer(
        string="Keep Lost Items (days)", default=90, help="After this time the desk is reminded to return or dispose.")
    hotel_msg_confirmation = fields.Boolean(string="Booking Confirmation", default=True)
    hotel_msg_prearrival = fields.Boolean(string="Pre-arrival Message", default=True)
    hotel_msg_welcome = fields.Boolean(string="Welcome Message", default=True)
    hotel_msg_thankyou = fields.Boolean(string="Thank-you Message", default=True)
    hotel_msg_cancellation = fields.Boolean(string="Cancellation Note", default=True)
    hotel_msg_unfinished = fields.Boolean(
        string="Reminder of an Unfinished Booking", default=True,
        help="Guests who gave their details on the website but did not pay get one email with a link back to their stay.")
    hotel_unfinished_hours = fields.Integer(string="Send It After (hours)", default=2)
    hotel_waitlist_hours = fields.Integer(
        string="Waiting List Lead (hours)", default=4,
        help="A guest on the waiting list who is told of a free room has this long before the next one is told.")

    hotel_owner_report_enabled = fields.Boolean(string="Daily Owner Report")
    hotel_owner_report_time = fields.Float(string="Owner Report Time", default=7.0)
    hotel_owner_report_user_ids = fields.Many2many(
        'res.users', 'hotel_owner_report_user_rel', 'company_id', 'user_id', string="Owner Report Users",
        domain=[('share', '=', False)])
    hotel_owner_report_emails = fields.Char(
        string="Owner Report Emails", help="Other addresses, separated by commas.")
    hotel_owner_report_last_date = fields.Date(string="Owner Report Last Sent", readonly=True, copy=False)

    def write(self, vals):
        # Hotel managers keep their hotel's settings without being Odoo administrators: only hotel fields.
        if vals and all(name.startswith('hotel_') for name in vals) and not self.env.is_admin() \
                and self.env.user.has_group('hotel_base.group_hotel_manager'):
            self = self.sudo()
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies._hotel_fill_tz()
        return companies

    def _hotel_tz_name(self):
        """The time zone of the hotel, whoever asks."""
        return self.sudo().partner_id.tz or 'UTC'

    def _hotel_money(self, amount):
        """Amount as guests read it everywhere: $17.83, no space."""
        return format_amount(self.env, amount, self.sudo().currency_id).replace('\N{NO-BREAK SPACE}', '')

    def _hotel_today(self):
        return fields.Date.context_today(self.with_context(tz=self._hotel_tz_name()))

    def _hotel_clock(self, moment):
        """A naive UTC moment as the hotel's clock shows it."""
        return fields.Datetime.context_timestamp(self.with_context(tz=self._hotel_tz_name()), moment)

    def _hotel_fill_tz(self):
        """A hotel without a time zone gets the one of its country, else of who sets it up. One that has one keeps it."""
        admin = self.env.ref('base.user_admin', raise_if_not_found=False)
        for partner, company in ((company.sudo().partner_id, company) for company in self):
            if not partner.tz:
                zones = pytz.country_timezones.get(company.country_id.code or '', [])
                partner.tz = (len(zones) == 1 and zones[0]) or self.env.user.tz or (admin and admin.sudo().tz) \
                    or (zones[:1] or ['UTC'])[0]

    @api.model
    def _hotel_setup_tz(self):
        self.sudo().search([])._hotel_fill_tz()

    @api.model
    def action_hotel_settings(self):
        """Hotel Settings menu: the form of the hotel the user works in."""
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Hotel Settings"), 'res_model': self._name,
            'res_id': self.env.company.id, 'views': [(self.env.ref('hotel_base.hotel_settings_view_form').id, 'form')],
        }

    def action_hotel_owner_report_preview(self):
        return self.env['hotel.owner.report'].action_preview()

    def action_hotel_owner_report_send(self):
        return self.env['hotel.owner.report'].action_send_now()

    _hotel_upgrade_share_range = models.Constraint(
        'CHECK(hotel_offer_upgrade_share BETWEEN 1 AND 100)', "The share of the price difference goes from 1 to 100%.")

    _hotel_times_of_day = models.Constraint(
        'CHECK(hotel_checkin_time >= 0 AND hotel_checkin_time < 24 AND hotel_checkout_time >= 0 AND hotel_checkout_time < 24'
        ' AND hotel_offer_early_hour >= 0 AND hotel_offer_early_hour < 24 AND hotel_offer_late_hour >= 0'
        ' AND hotel_offer_late_hour < 24 AND hotel_owner_report_time >= 0 AND hotel_owner_report_time < 24)',
        "A time of day goes from 00:00 to 23:59.")
    _hotel_waiting_times = models.Constraint(
        'CHECK(hotel_dayuse_grace_minutes >= 0 AND hotel_register_hours >= 0 AND hotel_online_checkin_days >= 0'
        ' AND hotel_unfinished_hours >= 0 AND hotel_waitlist_hours >= 0 AND hotel_lost_keep_days >= 0)',
        "Minutes, hours and days cannot be negative.")

    @api.constrains('hotel_owner_report_emails')
    def _check_hotel_owner_report_emails(self):
        for company in self.filtered('hotel_owner_report_emails'):
            text = company.hotel_owner_report_emails
            if len(email_split(text)) != len([part for part in text.replace(';', ',').split(',') if part.strip()]):
                raise ValidationError(self.env._("Owner report emails must be valid addresses separated by commas."))

    def _hotel_owner_report_recipients(self):
        """Distinct, formatted addresses of the chosen users and the extra emails."""
        self.ensure_one()
        found = {}
        for address in self.hotel_owner_report_user_ids.mapped('email_formatted') + email_split(
                (self.hotel_owner_report_emails or '').replace(';', ',')):
            if address and (key := email_normalize(address)):
                found.setdefault(key, address)
        return list(found.values())
