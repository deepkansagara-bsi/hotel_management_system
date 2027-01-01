"""Offers that go out by themselves: a rule (birthday, anniversary, not seen for a while) makes a voucher for each guest
who said yes and emails it, once. The voucher (loyalty.card) is also the record that it was sent."""
import logging
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import consteq, format_date, hmac

from .res_partner import FRONT_DESK

_logger = logging.getLogger(__name__)
OCCASIONS = [('birthday', "Birthday"), ('anniversary', "Wedding anniversary"), ('away', "Not seen for a while")]
DATE_FIELDS = {'birthday': 'hotel_birthdate', 'anniversary': 'hotel_anniversary'}
GUEST_STATES = ('confirmed', 'checked_in', 'checked_out')


def _in_year(day, year):
    """The same day and month in ``year``; 29 February is kept on the 28th in other years."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


class HotelOffer(models.Model):
    _name = 'hotel.offer'
    _description = 'Hotel Offer'
    _order = 'company_id, id'

    name = fields.Char(required=True, translate=True)
    company_id = fields.Many2one('res.company', string="Hotel", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    is_on = fields.Boolean(string="Switched On", copy=False, help="Only a switched-on offer is sent. It goes out once a day.")
    occasion = fields.Selection(OCCASIONS, required=True, default='birthday')
    days_before = fields.Integer(string="Days Before", default=14)
    months = fields.Integer(string="Months Without a Stay", default=12)
    discount_type = fields.Selection(
        [('percent', "Percent of the rooms"), ('amount', "Amount of money")], string="Gives", required=True, default='percent')
    percent = fields.Float(default=15.0)
    amount = fields.Monetary()
    valid_days = fields.Integer(string="Valid (days)", default=60)
    subject = fields.Char(string="Email Subject", required=True, translate=True)
    message = fields.Text(string="Email Text", required=True, translate=True)
    sent_count = fields.Integer(string="Sent", compute='_compute_counters', compute_sudo=True)
    used_count = fields.Integer(string="Used", compute='_compute_counters', compute_sudo=True,
                                help="Vouchers of this offer that are on a stay.")
    earned = fields.Monetary(string="Earned", compute='_compute_counters', compute_sudo=True,
                             help="Room bills, before tax and after the discount, of the finished stays that used a voucher.")
    due_partner_ids = fields.Many2many('res.partner', string="Would Get It Today", compute='_compute_due')
    preview_html = fields.Html(string="Preview", compute='_compute_preview_html', sanitize=False)

    _values = models.Constraint(
        "CHECK(days_before BETWEEN 0 AND 90 AND months BETWEEN 1 AND 120 AND valid_days BETWEEN 1 AND 730)",
        "Days before is 0 to 90, months 1 to 120 and a voucher is valid 1 to 730 days.")

    @api.constrains('discount_type', 'percent', 'amount')
    def _check_discount(self):
        for offer in self:
            if offer.discount_type == 'percent' and not 0 < offer.percent <= 100 \
                    or offer.discount_type == 'amount' and offer.amount <= 0:
                raise ValidationError(self.env._("Give a percentage up to 100, or an amount above zero."))

    def _compute_counters(self):
        cards = self.env['loyalty.card'].search([('hotel_offer_id', 'in', self.ids)])
        lines = self.env['sale.order.line'].search([('coupon_id', 'in', cards.ids), ('product_uom_qty', '!=', 0)])
        for offer in self:
            mine = cards.filtered(lambda card: card.hotel_offer_id == offer)
            used = lines.filtered(lambda line: line.coupon_id in mine
                                  and line.order_id.hotel_booking_id.state not in (False, 'cancelled', 'no_show'))
            folios = used.order_id.filtered(lambda folio: folio.hotel_booking_id.state == 'checked_out')
            offer.sent_count = len(mine)
            offer.used_count = len(used.coupon_id)
            offer.earned = sum(folio.currency_id._convert(
                folio.amount_untaxed, offer.currency_id, offer.company_id, folio.date_order) for folio in folios)

    # ------------------------------------------------------------------
    # Who gets it
    # ------------------------------------------------------------------
    def _hotel_today(self):
        return self.company_id._hotel_today()

    def _hotel_due(self):
        """[(guest, year of the occasion)] who get this offer today: they said yes, have stayed or booked here, can be
        written to and have not had one for this occasion and year."""
        self.ensure_one()
        today = self._hotel_today()
        Booking = self.env['hotel.booking'].sudo()
        guests = Booking.search([
            ('company_id', '=', self.company_id.id), ('state', 'in', GUEST_STATES),
            ('partner_id.hotel_wants_offers', '=', True), ('partner_id.hotel_is_blacklisted', '=', False),
            ('partner_id.email_normalized', '!=', False), ('partner_id.is_company', '=', False),
        ]).partner_id.sorted('id')
        refused = set(self.env['mail.blacklist'].sudo().search(
            [('email', 'in', guests.mapped('email_normalized'))]).mapped('email'))
        had = self.env['loyalty.card'].sudo().with_context(active_test=False).search(
            [('company_id', '=', self.company_id.id), ('hotel_occasion', '=', self.occasion)])
        seen = {(card.partner_id.email_normalized, card.hotel_occasion_year) for card in had}
        if self.occasion == 'away':  # also not twice around New Year
            seen |= {(card.partner_id.email_normalized, today.year)
                     for card in had if card.create_date.date() > today - timedelta(days=365)}
        stays = {}  # by email: the bookings of everybody, also under another contact, in one search
        if self.occasion == 'away':
            stays = Booking.search([('partner_id.email_normalized', 'in', guests.mapped('email_normalized'))]).grouped(
                lambda stay: stay.partner_id.email_normalized)
        due = []
        for guest in guests:
            email = guest.email_normalized
            year = self._hotel_due_year(guest, today, stays.get(email, Booking))
            if year and email not in refused and (email, year) not in seen:
                seen.add((email, year))  # the same person under two contacts
                due.append((guest, year))
        return due

    def _hotel_due_year(self, guest, today, stays):
        """The year of the occasion when ``guest`` (with these ``stays``) is due today, else False."""
        if self.occasion != 'away':
            day = guest.sudo()[DATE_FIELDS[self.occasion]]
            for year in (today.year, today.year + 1) if day else ():
                if 0 <= (_in_year(day, year) - today).days <= self.days_before:
                    return year
            return False
        now = fields.Datetime.now()
        if stays.filtered(lambda stay: stay.state == 'checked_in'
                          or stay.state in ('draft', 'confirmed') and stay.check_out >= now):
            return False  # in house or coming
        done = stays.filtered(lambda stay: stay.state == 'checked_out' and stay.company_id == self.company_id)
        return today.year if done and max(done.mapped('check_out')) < now - relativedelta(months=self.months) else False

    @api.depends('is_on', 'occasion', 'days_before', 'months', 'company_id')
    def _compute_due(self):
        for offer in self:
            offer.due_partner_ids = self.env['res.partner'].browse([guest.id for guest, _year in offer._hotel_due()])

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _hotel_email(self, name, value, code, expiry, stop_url):
        """The whole email in the hotel's look."""
        self.ensure_one()
        company = self.company_id
        base_url = company.get_base_url()
        body = self.env['ir.qweb']._render('hotel_base.hotel_offer_email', {
            'offer': self, 'company': company, 'name': name, 'value': value, 'code': code, 'expiry': expiry,
            'book_url': f'{base_url}/book', 'stop_url': stop_url,
        })
        return self.env['mail.render.mixin']._render_encapsulate(
            'hotel_base.mail_layout_hotel', body, add_context={'company': company, 'website_url': base_url})

    @api.depends('name', 'subject', 'message', 'discount_type', 'percent', 'amount', 'valid_days', 'company_id')
    def _compute_preview_html(self):
        for offer in self:
            if offer.discount_type == 'percent':
                value = self.env._("%s%% off the rooms", f"{offer.percent:g}")
            else:
                value = offer.company_id._hotel_money(offer.amount)
            expiry = format_date(self.env, offer._hotel_today() + timedelta(days=offer.valid_days), date_format='d MMMM y')
            offer.preview_html = offer._hotel_email(self.env._("Guest Name"), value, 'HV-ABCD-EFGH', expiry, '#')

    def _hotel_send_to(self, guest, year):
        """Make the guest's voucher and put its email in the outbox."""
        self.ensure_one()
        offer = self.with_company(self.company_id).with_context(lang=guest.lang, tz=self.company_id._hotel_tz_name())
        card = offer.env['loyalty.program']._hotel_voucher(
            guest, offer.name, days=offer.valid_days,
            **({'percent': offer.percent} if offer.discount_type == 'percent' else {'amount': offer.amount}))
        card.write({'hotel_offer_id': offer.id, 'hotel_occasion': offer.occasion, 'hotel_occasion_year': year})
        if offer.env.context.get('hotel_no_mail'):
            return card
        offer.env['mail.mail'].sudo().create({
            'subject': offer.subject,
            'email_from': offer.company_id.email_formatted or offer.env.user.email_formatted,
            'email_to': guest.email_formatted,
            'body_html': offer._hotel_email(
                guest.name, card.hotel_value_label, card.code,
                format_date(offer.env, card.expiration_date, date_format='d MMMM y'), guest._hotel_offers_stop_url()),
            'auto_delete': True,
        })
        if guest.hotel_wants_offers:
            guest._hotel_push(offer.subject, offer.env._(
                "%(value)s. Your code: %(code)s", value=card.hotel_value_label, code=card.code), '/my/points#p_offers')
        return card

    @api.model
    def _cron_send(self):
        for offer in self.sudo().search([('is_on', '=', True)]):
            if not self.env['loyalty.program']._hotel_program('offer', offer.company_id).active:
                _logger.warning("Offer %s not sent: the hotel has no active voucher program.", offer.id)
                continue
            for guest, year in offer._hotel_due():
                try:
                    with self.env.cr.savepoint():
                        offer._hotel_send_to(guest, year)
                except Exception:  # noqa: BLE001 - one guest's email must not stop the others
                    _logger.exception("Offer %s not sent to guest %s", offer.id, guest.id)

    @api.model
    def _hotel_setup_offers(self):
        """Three example rules for every hotel that has none, all switched off."""
        _ = self.env._
        examples = [
            {'name': _("Birthday"), 'occasion': 'birthday', 'percent': 15, 'valid_days': 60,
             'subject': _("A present for your birthday"),
             'message': _("Happy birthday from all of us. Come and celebrate with us: here is a small present.")},
            {'name': _("Wedding anniversary"), 'occasion': 'anniversary', 'percent': 15, 'valid_days': 60,
             'subject': _("For your anniversary"),
             'message': _("Congratulations to you both. If you would like to mark the day away from home, this is for you.")},
            {'name': _("Come back"), 'occasion': 'away', 'percent': 10, 'valid_days': 90,
             'subject': _("We would love to see you again"),
             'message': _("It has been a while since your last stay. Your room is waiting, and so is this.")},
        ]
        for company in self.env['res.company'].sudo().search([('chart_template', '!=', False)]):
            if not self.sudo().search_count([('company_id', '=', company.id)], limit=1):
                self.sudo().create([{**values, 'company_id': company.id} for values in examples])


class LoyaltyCard(models.Model):
    _inherit = 'loyalty.card'

    hotel_offer_id = fields.Many2one('hotel.offer', string="Offer", readonly=True, copy=False, index='btree_not_null',
                                     ondelete='set null')
    hotel_occasion = fields.Selection(OCCASIONS, readonly=True, copy=False)
    hotel_occasion_year = fields.Integer(readonly=True, copy=False)

    _hotel_occasion_once = models.UniqueIndex(
        '(partner_id, company_id, hotel_occasion, hotel_occasion_year) WHERE hotel_occasion IS NOT NULL',
        "A guest gets the offer for an occasion once a year.")


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hotel_wants_offers = fields.Boolean(string="Wants Offers", copy=False, help="The guest said yes to offers by email.")
    hotel_offers_date = fields.Datetime(string="Said Yes On", readonly=True, copy=False)
    hotel_anniversary = fields.Date(string="Wedding Anniversary", groups=FRONT_DESK)

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._hotel_dated(vals) for vals in vals_list])

    def write(self, vals):
        if vals.get('hotel_wants_offers') and (already := self.filtered('hotel_wants_offers')):
            # a yes given before keeps its date
            return super(ResPartner, already).write(vals) and (self - already).write(vals)
        return super().write(self._hotel_dated(vals))

    def _hotel_dated(self, vals):
        if 'hotel_wants_offers' not in vals:
            return vals
        return {**vals, 'hotel_offers_date': vals['hotel_wants_offers'] and fields.Datetime.now()}

    # ------------------------------------------------------------------
    # "No more offers"
    # ------------------------------------------------------------------
    def _hotel_offers_token(self):
        self.ensure_one()
        return hmac(self.env(su=True), 'hotel-offers-stop', self.id)[:24]

    def _hotel_offers_stop_url(self):
        return f'{self.get_base_url()}/offers/stop/{self.id}/{self._hotel_offers_token()}'

    @api.model
    def _hotel_offers_guest(self, partner_id, token):
        """The guest of a "no more offers" link, or no record when the link is not right."""
        guest = self.sudo().browse(partner_id).exists()
        return guest if guest and consteq(guest._hotel_offers_token(), token) else self.browse()

    def _hotel_offers_stop(self):
        """No more offers, also not to other contacts with this email address."""
        self.ensure_one()
        email = self.sudo().email_normalized
        same = self.sudo().search([('email_normalized', '=', email)]) if email else self.sudo().browse()
        (same | self.sudo()).hotel_wants_offers = False
