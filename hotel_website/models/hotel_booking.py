import base64
import binascii
import io
import re
from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlencode as url_encode

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date
from odoo.tools.translate import LazyTranslate
from PIL import Image, UnidentifiedImageError

_lt = LazyTranslate(__name__)
HOLD_MINUTES = 30  # time a website guest has to pay before the room is released
PENDING_DAYS = 2  # hold while a slow payment method (bank transfer) is pending
MAX_NIGHTS = 30  # longest stay a guest books or changes online
UNDO_MINUTES = 60  # a tap by mistake can always be taken back
ADDONS = [('hotel_website_addon', '=', True), ('hotel_product_type', '=', 'service'), ('sale_ok', '=', True)]
ID_DOCUMENT_MAX_MB = 10
SIGNATURE_MAX_KB = 500
SIGNATURE_MIN_SIZE = (40, 20)  # pixels; a signature box is far bigger
SIGNATURE_MIN_INK = 12  # strokes: pixels that are neither transparent nor white, on a picture shrunk to 300 px
# Identity data the front desk keeps: the online check-in form never shows it back, it only says it is on file.
ON_FILE = ('hotel_id_number', 'hotel_passport_number', 'hotel_visa_number', 'hotel_visa_expiry', 'hotel_birthdate',
           'hotel_anniversary', 'hotel_id_document')
# Online check-in of a guest from abroad, one person at a time: (heading, fields of hotel.foreign.guest).
TRAVELLER_PARTS = (
    ("Passport", ('passport_number', 'passport_place', 'passport_issued', 'passport_expiry', 'id_document')),
    ("The traveller", ('sex', 'birthdate', 'home_address', 'local_contact')),
    ("Visa", ('visa_type', 'visa_number', 'visa_place', 'visa_issued', 'visa_expiry')),
    ("The journey", ('arrived_from', 'arrival_date', 'purpose', 'next_destination')),
)
TRAVELLER_PAPERS = ('passport_number', 'id_document', 'visa_number', 'visa_expiry')  # all that is asked without a register
TRAVELLING_TOGETHER = ('home_address', 'local_contact', 'arrived_from', 'arrival_date', 'purpose', 'next_destination')
TRAVELLER_LABELS = {
    'passport_number': _lt("Passport number"), 'passport_place': _lt("Passport issued at"),
    'passport_issued': _lt("Passport issued on"), 'passport_expiry': _lt("Passport valid until"),
    'id_document': _lt("Photo of the passport page with the picture"), 'sex': _lt("Sex, as in the passport"),
    'birthdate': _lt("Date of birth"), 'home_address': _lt("Home address abroad"),
    'local_contact': _lt("Phone or address during this visit"), 'visa_type': _lt("Type of visa"),
    'visa_number': _lt("Visa number"), 'visa_place': _lt("Visa issued at"), 'visa_issued': _lt("Visa issued on"),
    'visa_expiry': _lt("Visa valid until"), 'arrived_from': _lt("Coming from (city and country)"),
    'arrival_date': _lt("Date of arrival in the country"), 'purpose': _lt("Purpose of the visit"),
    'next_destination': _lt("Where to after your stay"),
}


def _picture(data, formats):
    """The decoded picture when ``data`` is really an image of one of ``formats``, else None."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in formats or image.width * image.height > 40_000_000:
                return None
            image.load()
            return image.convert('RGBA')
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None


def arrival_moment(env, check_in, words):
    """[pin] of the time the guest said they arrive ('17:00 - 18:00', '17:30, flight AI 663') for the sky ribbon, or []."""
    time = re.search(r'\b([01]?\d|2[0-3])[:.]([0-5]\d)\b', words or '')
    if not time:
        return []
    Line = env['hotel.booking.line']
    day = Line._hotel_local_date(check_in)
    return [{'at': Line._hotel_datetime(day, int(time[1]) + int(time[2]) / 60), 'key': 'eta', 'icon': 'fa-suitcase', 'label': env._("Arriving"),
             'detail': '', 'when': f"{format_date(env, day, date_format='EEE d MMM')}, {words}"}]


def _is_pdf(data):
    return data.startswith(b'%PDF-') and b'%%EOF' in data[-1024:]


def _signature_ink(image):
    """Number of stroke pixels of a signature picture (transparent or white background)."""
    image.thumbnail((300, 300))
    return sum(1 for red, green, blue, alpha in image.getdata() if alpha > 40 and min(red, green, blue) < 200)


class HotelBooking(models.Model):
    _name = 'hotel.booking'
    _inherit = ['hotel.booking', 'portal.mixin']

    website_addons = fields.Json(
        string="Website Extras Data", copy=False,
        help="Extras bought online, as [[product_id, quantity, unit price], ...]. Posted on the folio at check-in, "
             "so a cancelled booking is not charged for them.")
    website_addon_summary = fields.Char(string="Extras Booked Online", compute='_compute_website_addon_summary')
    offers_taken = fields.Json(
        copy=False, help="Offers the guest took on the stay page: [{'key', 'name', 'amount' (tax included), 'net', 'at', ...}].")
    offers_summary = fields.Char(string="Offers Taken", compute='_compute_offers_summary')
    payment_transaction_ids = fields.One2many('payment.transaction', 'hotel_booking_id', string="Online Payments")
    reminder_state = fields.Selection([
        ('sent', 'Reminded'), ('back', 'Came back and booked'), ('off', 'Wants no reminder'),
    ], string="Unfinished Booking", copy=False, readonly=True, index='btree_not_null')
    unfinished_total = fields.Monetary(string="Stay Total", compute='_compute_unfinished_total', help="What the stay would have cost, taxes included.")

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') in ('cancelled', 'no_show', 'checked_out'):
            self.env['hotel.waitlist']._hotel_room_freed()
        return res

    def action_confirm(self):
        """A guest who books is no longer waiting, and an unfinished booking they were reminded of has come back."""
        res = super().action_confirm()
        for booking in self.sudo():
            same = [('email_normalized', '=', booking.partner_id.email_normalized), ('company_id', '=', booking.company_id.id)]
            if not booking.partner_id.email_normalized:
                continue
            day = fields.Datetime.context_timestamp(booking._hotel_tz(), booking.check_in).date()
            self.env['hotel.waitlist'].sudo().search([
                *same, ('state', 'in', ('waiting', 'told')), ('arrival', '<=', booking.check_out), ('departure', '>=', day),
            ]).write({'state': 'booked', 'booking_id': booking.id})
            booking._website_same_guest().filtered(lambda other: other.reminder_state == 'sent').reminder_state = 'back'
        return res

    def _compute_access_url(self):
        super()._compute_access_url()
        for booking in self:
            booking.access_url = f'/my/bookings/{booking.id}'

    def _get_report_base_filename(self):
        self.ensure_one()
        return f'{self._description} {self.name}'

    @api.depends('website_addons')
    def _compute_website_addon_summary(self):
        for booking in self:
            booking.website_addon_summary = ", ".join(
                f"{product.name} × {quantity:g}" for product, quantity, _price in booking._website_addon_lines())

    @api.depends('offers_taken')
    def _compute_offers_summary(self):
        for booking in self:
            booking.offers_summary = ", ".join(taken['name'] for taken in booking.offers_taken or [])

    @api.depends('line_ids.price_total', 'website_addons')
    def _compute_unfinished_total(self):
        for booking in self:
            booking.unfinished_total = booking._hotel_unposted_total()

    def _website_addon_lines(self):
        """[(product, quantity, unit price)] of the extras not posted on the folio yet."""
        self.ensure_one()
        return [(self.env['product.product'].browse(product_id), quantity, price)
                for product_id, quantity, price in self.website_addons or []]

    def _hotel_unposted_total(self):
        return super()._hotel_unposted_total() + sum(
            self._hotel_taxed(product, price, quantity) for product, quantity, price in self._website_addon_lines())

    def action_check_in(self):
        res = super().action_check_in()
        for booking in self.filtered('website_addons'):
            for product, quantity, price in booking._website_addon_lines():
                booking._hotel_add_service(product, quantity, price)
            booking.website_addons = False
        return res

    def _website_stay_services(self):
        """Products booked for the whole stay: in the rate plan, chosen while booking, or added since in the full quantity."""
        self.ensure_one()
        nights, guests = self.line_ids[:1].nights, self.adults + self.children
        services = self.pricelist_id.hotel_included_product_ids if nights else self.env['product.product']
        services |= services.browse(product_id for product_id, _quantity, _price in self.website_addons or [])
        return services | self.folio_id.order_line.filtered(
            lambda sol: sol.product_id.hotel_website_addon
            and sol.product_uom_qty >= sol.product_id._hotel_service_qty(nights, guests)).product_id

    def _hotel_hours_products(self):
        """Early check-in and late check-out: the pins of arrival and departure already stand at those hours."""
        return self.company_id.hotel_early_checkin_product_id | self.company_id.hotel_late_checkout_product_id

    def _hotel_service_lines(self):
        elsewhere = self._website_stay_services() | self._hotel_hours_products()
        return super()._hotel_service_lines().filtered(lambda line: line.product_id not in elsewhere)

    def _hotel_moments(self):
        """With the services booked for the whole stay and the hour the guest said they arrive."""
        booking = self._hotel_tz()
        return super()._hotel_moments() + arrival_moment(booking.env, booking.check_in, booking.arrival_time) + [
            moment for product in booking._website_stay_services() - booking._hotel_hours_products()
            for moment in product._hotel_moments(booking.check_in, booking.check_out)]

    # ------------------------------------------------------------------
    # Online payment
    # ------------------------------------------------------------------
    def _website_deposit(self):
        """Deposit for a refundable booking: the first night (or the day-use price), taxes included like the total."""
        self.ensure_one()
        return sum(self._hotel_taxed(line.dayuse_product_id or line.room_type_id.product_id,
                                     next(iter(line._hotel_night_prices().values()), 0.0)) for line in self.line_ids)

    def _website_same_guest(self):
        """Every booking made with this guest's email address, this one included."""
        self.ensure_one()
        return self.sudo().search([
            ('company_id', '=', self.company_id.id), ('partner_id.email_normalized', '=', self.partner_id.email_normalized)])

    @api.model
    def _cron_unfinished(self):
        """One friendly email to guests who gave their details on the website and did not pay. Never to somebody who booked, tried
        again or cancelled since, whose payment is on its way, or who asked for no reminders."""
        now, week = fields.Datetime.now(), timedelta(days=7)
        for company in self.env['res.company'].search([('hotel_msg_unfinished', '=', True)]):
            due = now - timedelta(hours=max(company.hotel_unfinished_hours, 1))
            for booking in self.with_company(company).search([
                ('company_id', '=', company.id), ('source', '=', 'website'), ('state', 'in', ('draft', 'cancelled')), ('folio_id', '=', False),
                ('reminder_state', '=', False), ('create_date', '<=', due), ('create_date', '>', due - timedelta(days=1)),
                ('check_in', '>', now), ('partner_id.email_normalized', '!=', False),
            ]):
                others = booking._website_same_guest() - booking
                if booking.closed_on and booking.hold_expiry and booking.closed_on < booking.hold_expiry \
                        or booking.payment_transaction_ids.filtered(lambda tx: tx.state in ('pending', 'authorized', 'done')) \
                        or self.env['res.partner'].search_count([('email_normalized', '=', booking.partner_id.email_normalized),
                                                                 ('hotel_is_blacklisted', '=', True)], limit=1) \
                        or others.filtered(lambda other: other.id > booking.id or other.reminder_state == 'off'
                                           or (other.reminder_state and other.create_date > now - week)
                                           or (other.state in ('confirmed', 'checked_in') and other.check_in < booking.check_out
                                               and other.check_out > booking.check_in)):
                    continue
                booking._hotel_send_guest_message('unfinished')
                booking.reminder_state = 'sent'

    def _website_payment_received(self, amount):
        """Confirm a held booking once its online payment is done, and tell the desk (``amount``: what was paid, as text).
        If the hold ran out meanwhile, take the room again when it is still free; otherwise leave the paid booking for the
        front desk to sort out."""
        self.ensure_one()
        title, tone = self.env._("Paid online: %s", amount), 'success'
        if self.state == 'cancelled' and not self.folio_id:
            self.state = 'draft'
        if self.state == 'draft':
            try:
                with self.env.cr.savepoint():
                    self.action_confirm()
                title = self.env._("New online booking: %s paid", amount)
            except UserError as error:
                title, tone = self.env._("Paid online, but not confirmed"), 'danger'
                self.hold_expiry = fields.Datetime.now() + timedelta(days=PENDING_DAYS)
                self.activity_schedule('mail.mail_activity_data_todo', user_id=self.user_id.id, summary=title, note=error.args[0])
        self.env['hotel.frontdesk']._hotel_live(
            'payment', title, f"{self.partner_id.name}: {self.room_type_names}", record=self, booking=self, tone=tone)

    def _website_payment_pending(self):
        self.filtered(lambda booking: booking.state == 'draft').hold_expiry = (
            fields.Datetime.now() + timedelta(days=PENDING_DAYS))

    # ------------------------------------------------------------------
    # Guest self-service
    # ------------------------------------------------------------------
    def _website_cancel_preview(self):
        """What cancelling now costs and gives back, taxes included, exactly as it will be posted."""
        self.ensure_one()
        penalty = self._hotel_penalty()
        charge = self._hotel_penalty_taxed(penalty) if penalty else 0.0
        return {
            'charge': charge,
            'refund': max(self.amount_paid - charge, 0.0),
            'due': max(charge - self.amount_paid - self.hotel_rewards_amount, 0.0),  # they stay on it as far as needed
        }

    def _website_stay_params(self):
        """The stay, rate and extras as the booking pages take them in the address."""
        self.ensure_one()
        line = self.line_ids[:1]
        start = fields.Datetime.context_timestamp(self._hotel_tz(), line.check_in)
        end = fields.Datetime.context_timestamp(self._hotel_tz(), line.check_out)
        params = {'adults': line.adults, 'children': line.children, 'room': line.room_type_id.id, 'rate': self.pricelist_id.id}
        if line.stay_type == 'night':
            params.update(check_in=start.date(), check_out=end.date())
        else:
            params.update(kind='day_use', date=start.date(), start=start.hour, hours=int(line.duration_hours))
        if line.room_id:
            params['unit'] = line.room_id.id
        guests = line.adults + line.children
        for product, quantity, _price in self._website_addon_lines():
            params[f'extra_{product.id}'] = int(quantity / product._hotel_service_qty(line.nights, guests))
        if self.pricelist_id.hotel_promo_code and not self.pricelist_id.hotel_website_rate:
            params['code'] = self.pricelist_id.hotel_promo_code
        return params

    def _website_guest_values(self):
        """The guest's details as the booking form takes them."""
        guest = self.partner_id
        return {'name': guest.name or '', 'email': guest.email or '', 'phone': guest.phone or '', 'country_id': str(guest.country_id.id or ''),
                'arrival_time': self.arrival_time or '', 'requests': self.special_requests or ''}

    def _website_calendar_event(self):
        """The stay as an iCalendar file (RFC 5545), times in UTC."""
        self.ensure_one()
        hotel, _ = self.company_id, self.env._

        def text(value):
            return re.sub(r'([\\;,])', r'\\\1', value).replace('\n', '\\n')
        lines = [
            'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//hotel_website//EN', 'BEGIN:VEVENT', f'UID:{self._hotel_lantern_key()}@hotel',
            f'DTSTAMP:{fields.Datetime.now():%Y%m%dT%H%M%SZ}', f'DTSTART:{self.check_in:%Y%m%dT%H%M%SZ}', f'DTEND:{self.check_out:%Y%m%dT%H%M%SZ}',
            f'SUMMARY:{text(_("Stay at %s", hotel.name))}',
            f"LOCATION:{text(', '.join(filter(None, (hotel.name, hotel.street, hotel.zip, hotel.city))))}",
            f"DESCRIPTION:{text(_('Booking %(name)s. Your booking: %(url)s', name=self.name, url=self._hotel_guest_links()['booking']))}",
            'END:VEVENT', 'END:VCALENDAR', '']
        # Long lines go on after a line break and a space
        return '\r\n'.join('\r\n '.join(line[at:at + 60] for at in range(0, max(len(line), 1), 60)) for line in lines)

    def _website_has_tax(self):
        """Whether the guest pays tax on the stay: a fiscal position can take it away, e.g. for guests from abroad."""
        product = self.line_ids[:1].room_type_id.product_id
        return bool(product) and not self.currency_id.is_zero(self._hotel_taxed(product, 100.0) - 100.0)

    def _website_stay_rows(self):
        """Charges shown to the guest: what is on the folio, then what is agreed but not posted yet."""
        self.ensure_one()
        _ = self.env._
        rows = [(line.name, line.price_total) for line in self.folio_id.order_line if line.price_total]
        return rows + self._website_open_rows() + self._website_held_rows() \
            if self.state in ('draft', 'confirmed', 'checked_in') else rows

    def _website_held_rows(self):
        """[(label, amount)] of points and vouchers reserved for a booking that is not confirmed yet."""
        return [(self.env['loyalty.card'].sudo().browse(held['card']).program_id.reward_ids[:1].discount_line_product_id.name,
                 -held['amount']) for held in self.hotel_rewards_held or []]

    def _website_open_rows(self):
        """[(label, amount)] of what is agreed but not on the folio yet: the rooms, then the extras."""
        self.ensure_one()
        _ = self.env._
        extras = [(product.name, self._hotel_taxed(product, price, qty)) for product, qty, price in self._website_addon_lines()]
        room = self._hotel_unposted_total() + self._hotel_held_amount() - sum(amount for _name, amount in extras)
        if self.currency_id.is_zero(room):
            return extras
        names = ", ".join(self.line_ids.room_type_id.mapped('name'))
        nights = max(self.line_ids.mapped('nights'), default=0)  # two rooms for two nights are two nights
        length = (_("1 night") if nights == 1 else _("%s nights", nights)) if nights else _("day use")
        return [(_("Remaining nights") if self.folio_id.order_line else f"{names}, {length}", room), *extras]

    # ------------------------------------------------------------------
    # Online check-in and review
    # ------------------------------------------------------------------
    def _hotel_guest_links(self):
        self.ensure_one()
        url = f'{self.get_base_url()}/my/bookings/{self.id}'
        query = f'?{url_encode({"access_token": self._portal_ensure_token()})}'
        resume = f'{self.get_base_url()}/book/{self.id}'
        return {**super()._hotel_guest_links(), 'pay': f'{resume}/pay{query}', 'no_reminder': f'{resume}/no-reminder{query}',
                'booking': url + query, 'checkin': f'{url}/checkin{query}', 'review': f'{url}/review{query}'}

    def _website_checkin_opens(self):
        """First day of online check-in, in the hotel's time."""
        return fields.Datetime.context_timestamp(self._hotel_tz(), self.check_in).date() - timedelta(
            days=self.company_id.hotel_online_checkin_days)

    def _website_companions(self):
        """The other adults the online check-in asks about, as far as they are known."""
        return self.guest_ids.sorted('id')[:max(self.adults - 1, 0)]

    def _website_checkin_form(self):
        """Values the online check-in form starts with. Identity numbers on file are only hinted at."""
        self.ensure_one()
        guest = self.partner_id
        nationality = str(guest.hotel_nationality_id.id or guest.country_id.id or '')
        companions = [(other.name, str(other.hotel_nationality_id.id or '')) for other in self._website_companions()]
        return {
            'name': guest.name or '', 'phone': guest.phone or '', 'street': guest.street or '', 'city': guest.city or '',
            'zip': guest.zip or '', 'country_id': str(guest.country_id.id or ''), 'nationality_id': nationality,
            'id_type': guest.hotel_id_type or '', 'arrival_time': self.arrival_time or '',
            'requests': self.special_requests or '',
            'guests': companions + [('', '')] * (self.adults - 1 - len(companions)),
        }

    def _website_on_file(self):
        """{field: hint} of the identity data the hotel already holds, e.g. {'hotel_id_number': '•••• 4821'}."""
        guest = self.partner_id.with_context(bin_size=True)
        return {name: f"•••• {guest[name][-4:]}" if name.endswith('_number') else True for name in ON_FILE if guest[name]}

    def _website_document_error(self, document):
        if len(document) > ID_DOCUMENT_MAX_MB * 1024 * 1024:
            return self.env._("The file is larger than %s MB.", ID_DOCUMENT_MAX_MB)
        if not (_is_pdf(document) or _picture(document, ('JPEG', 'PNG', 'WEBP'))):
            return self.env._("Upload a photo (JPG or PNG) or a PDF.")

    def _website_date(self, value, check, message):
        """(date or None, error or None) of a date typed by the guest."""
        try:
            day = fields.Date.to_date(value)
        except ValueError:
            return None, self.env._("Enter a valid date.")
        return (day, None) if check(day) else (None, message)

    def _website_checkin_save(self, post, document=None):
        """Check and store the details of the online check-in form (``post``) and the ID picture or scan
        (``document``, bytes). Returns {field: error}; nothing is saved when there is an error."""
        self.ensure_one()
        _ = self.env._
        guest, on_file = self.partner_id, self._website_on_file()
        value = {key: (post.get(key) or '').strip() for key in (
            'name', 'phone', 'street', 'city', 'zip', 'country_id', 'nationality_id', 'birthdate', 'anniversary',
            'id_type', 'id_number', 'arrival_time', 'requests')}
        errors = {key: _("Please fill this in.") for key in (
            'name', 'phone', 'street', 'city', 'country_id', 'nationality_id', 'id_type') if not value[key]}
        Country = self.env['res.country']

        def country_of(text):
            return Country.browse(int(text)).exists() if text.isdigit() else Country
        country, nationality = country_of(value['country_id']), country_of(value['nationality_id'])
        if value['country_id'] and not country:
            errors['country_id'] = _("Choose a country from the list.")
        if value['nationality_id'] and not nationality:
            errors['nationality_id'] = _("Choose a country from the list.")
        if value['id_type'] and value['id_type'] not in dict(guest._fields['hotel_id_type'].selection):
            errors['id_type'] = _("Choose an ID type from the list.")
        if not value['id_number'] and 'hotel_id_number' not in on_file:
            errors['id_number'] = _("Please fill this in.")
        if document:
            if error := self._website_document_error(document):
                errors['id_document'] = error
        elif 'hotel_id_document' not in on_file:
            errors['id_document'] = _("Add a photo or scan of your ID.")
        birthdate = None
        if value['birthdate']:
            today = self.company_id._hotel_today()
            birthdate, error = self._website_date(value['birthdate'], lambda day: day < today, _("Enter a date in the past."))
            if error:
                errors['birthdate'] = error
        anniversary = None
        if value['anniversary']:
            today = self.company_id._hotel_today()
            anniversary, error = self._website_date(value['anniversary'], lambda day: day <= today, _("Enter a date in the past."))
            if error:
                errors['anniversary'] = error
        others = [((post.get(f'guest_{index}') or '').strip()[:120], country_of(post.get(f'nationality_{index}') or ''))
                  for index in range(1, self.adults)]
        if not all(name and their for name, their in others):
            errors['guests'] = _("Add the name and nationality of every adult staying.")
        if not post.get('accept_rules'):
            errors['accept_rules'] = _("Please confirm to continue.")
        if errors:
            return errors
        guest.write({
            'name': value['name'], 'phone': value['phone'], 'street': value['street'], 'city': value['city'],
            'zip': value['zip'], 'country_id': country.id, 'hotel_nationality_id': nationality.id,
            'hotel_id_type': value['id_type'],
            **({'hotel_id_number': value['id_number']} if value['id_number'] else {}),
            **({'hotel_passport_number': value['id_number']} if value['id_number'] and value['id_type'] == 'passport' else {}),
            **({'hotel_birthdate': birthdate} if birthdate else {}),
            **({'hotel_anniversary': anniversary} if anniversary else {}),
            **({'hotel_wants_offers': True} if post.get('wants_offers') else {}),
            **({'hotel_id_document': base64.b64encode(document)} if document else {}),
        })
        # A companion keeps the contact this booking already has for that name; nothing is looked up in other stays.
        companions = self._website_companions()
        known = {other.name.casefold(): other for other in companions}
        chosen = self.env['res.partner']
        for name, their in others:
            other = known.pop(name.casefold(), None) or self.env['res.partner'].create(
                {'name': name, 'company_id': self.company_id.id})
            other.hotel_nationality_id = their
            chosen |= other
        self.write({
            'guest_ids': [Command.set((chosen | (self.guest_ids - companions)).ids)],
            'arrival_time': value['arrival_time'][:40] or False,
            'special_requests': value['requests'] or False,
        })
        self._hotel_foreign_sync()
        return {}

    # ------------------------------------------------------------------
    # Online check-in: the papers of each guest from abroad
    # ------------------------------------------------------------------
    def _website_travellers(self):
        """The guests whose travel papers the online check-in asks for, one page each."""
        return self._hotel_foreign_partners()

    def _website_traveller_missing(self):
        """Number (from 1) of the first traveller without a passport number, or 0: signing waits for it."""
        return next((number for number, partner in enumerate(self._website_travellers(), 1)
                     if not partner.hotel_passport_number), 0)

    def _website_traveller(self, number):
        """What page ``number`` asks: the record, the parts with their fields, and the traveller before."""
        self.ensure_one()
        travellers = self._website_travellers()
        record = self._hotel_foreign_record(travellers[number - 1]).with_context(bin_size=True)
        register = self.company_id.hotel_register_enabled
        parts = []
        for heading, names in TRAVELLER_PARTS:
            items = []
            for name in names:
                if not register and name not in TRAVELLER_PAPERS:
                    continue
                field = record._fields[name]
                items.append({
                    'name': name, 'label': str(TRAVELLER_LABELS[name]), 'known': bool(record[name]),
                    'type': 'file' if name == 'id_document' else field.type,
                    'options': field._description_selection(self.env) if field.type == 'selection' else [],
                    'optional': name in ('visa_number', 'visa_expiry') and not register,
                })
            if items:
                parts.append((heading, items))
        previous = self._hotel_foreign_record(travellers[number - 2]) if number > 1 and register else None
        # What can be taken over from the traveller before: only what that one gave and this one still lacks.
        together = [name for name in TRAVELLING_TOGETHER if previous and previous[name] and not record[name]]
        return {'number': number, 'total': len(travellers), 'record': record, 'parts': parts, 'register': register,
                'previous': previous if together else None, 'together': together}

    def _website_traveller_save(self, number, post, document=None):
        """Store what one traveller gave. Only the passport number must be there: with ``at_desk`` the guest leaves the
        rest to the front desk. Returns {field: error}; nothing is saved when there is an error."""
        self.ensure_one()
        _ = self.env._
        page = self._website_traveller(number)
        record, previous = page['record'], page['previous'] if post.get('together') else None
        items = {item['name']: item for _heading, part in page['parts'] for item in part}
        today = self.company_id._hotel_today()
        arrival = fields.Datetime.context_timestamp(self._hotel_tz(), self.check_in).date()
        checks = {
            'birthdate': (lambda day: day <= today, _("Enter a date in the past.")),
            'passport_issued': (lambda day: day <= today, _("Enter a date in the past.")),
            'passport_expiry': (lambda day: day >= today, _("This passport has expired.")),
            'visa_issued': (lambda day: day <= today, _("Enter a date in the past.")),
            'visa_expiry': (lambda day: day >= today, _("This visa has expired.")),
            'arrival_date': (lambda day: day <= arrival, _("That is after your stay begins.")),
        }
        visa_free = (post.get('visa_type') or record.visa_type) == 'free'
        values, errors = {}, {}
        for name, item in items.items():
            if name == 'id_document':
                if document and (error := self._website_document_error(document)):
                    errors[name] = error
                elif document:
                    values[name] = base64.b64encode(document)
                continue
            text = (post.get(name) or '').strip()[:200]
            if not text and previous and name in page['together']:
                values[name] = previous[name]
                continue
            if not text:
                continue
            if item['type'] == 'date':
                values[name], error = self._website_date(text, *checks[name])
                if error:
                    errors[name] = error
            elif item['type'] == 'selection' and text not in dict(item['options']):
                errors[name] = _("Choose from the list.")
            else:
                values[name] = text
        for name, item in items.items():
            required = name == 'passport_number' or not (post.get('at_desk') or item['optional'])
            if visa_free and name.startswith('visa_') and name != 'visa_type':
                continue
            if required and not item['known'] and not values.get(name) and name not in errors:
                errors[name] = _("Add a photo of the passport.") if name == 'id_document' else _("Please fill this in.")
        if not errors and values:
            record.write(values)
        return errors

    def _website_checkin_sign(self, name, signature):
        """The guest signs the registration card: the booking is checked in online. Returns an error or ''."""
        self.ensure_one()
        _ = self.env._
        if not self._hotel_online_checkin_open() or self.online_checkin_date:
            return _("Online check-in is not open for this booking.")
        if not self.partner_id.hotel_id_number or self._website_traveller_missing():
            return _("Fill in your details first.")
        try:
            image = base64.b64decode(signature or '', validate=True)
        except binascii.Error:
            image = b''
        picture = len(image) <= SIGNATURE_MAX_KB * 1024 and _picture(image, ('PNG', 'JPEG'))
        if not picture or picture.width < SIGNATURE_MIN_SIZE[0] or picture.height < SIGNATURE_MIN_SIZE[1] \
                or _signature_ink(picture) < SIGNATURE_MIN_INK:
            return _("Please sign in the box.")
        self.write({'guest_signature': signature, 'guest_signed_by': (name or self.partner_id.name)[:120],
                    'online_checkin_date': fields.Datetime.now()})
        self.message_post(body=_("Checked in online: details and ID given, registration card signed by %s.",
                                 self.guest_signed_by))
        self.env['hotel.frontdesk']._hotel_live(
            'online_checkin', self.partner_id.name, _("Checked in online"), record=self, booking=self, tone='success')
        return ''

    # ------------------------------------------------------------------
    # The guest's companion: one page that lives with the stay
    # ------------------------------------------------------------------
    def _website_stage(self):
        """Where the stay is now: held, ahead, house, leaving, after or off (cancelled, no-show)."""
        self.ensure_one()
        if self.state == 'checked_in':
            return 'leaving' if self._website_days_to(self.check_out) <= 0 else 'house'
        return {'draft': 'held', 'confirmed': 'ahead', 'checked_out': 'after'}.get(self.state, 'off')

    def _website_days_to(self, moment):
        """Days from today to the day of ``moment``, in the hotel's time."""
        booking = self._hotel_tz()
        return (fields.Datetime.context_timestamp(booking, moment).date() - fields.Date.context_today(booking)).days

    def _website_lock(self):
        """Changes of a guest and new bookings wait for each other: the second transaction is retried and sees the first."""
        self.env.cr.execute('UPDATE hotel_booking SET write_date = write_date WHERE id = %s', [self.id])
        self.env.cr.execute('UPDATE hotel_room_type SET write_date = write_date WHERE company_id = %s', [self.company_id.id])

    def _website_tell(self, kind, title, text, tone='success'):
        """What the guest just did, in the chatter and on the screens of the front desk."""
        self.message_post(body=self.env._("Guest, on the stay page: %s", text))
        self.env['hotel.frontdesk']._hotel_live(
            kind, title, f"{self.partner_id.name}: {text}", record=self, booking=self, room=self.line_ids.room_id[:1], tone=tone)

    def _website_rooms(self, moves):
        """Rooms for ``moves`` {line: (room type, start, end)}: {line: room}. A line keeps its own room when that is free,
        else gets another one of the type; a line without a room number stays so. None when the hotel is too full."""
        Room = self.env['hotel.room']
        moving, result, promised = [line.id for line in moves], {}, defaultdict(int)
        for line, (room_type, start, end) in moves.items():
            free = Room._get_available_rooms(room_type, start, end, moving) - Room.union(*result.values())
            if not free or room_type._get_availability(start, end, moving)[room_type.id] <= promised[room_type]:
                return None
            promised[room_type] += 1
            result[line] = line.room_id if line.room_id in free else free.sorted(
                lambda room: (room.floor_id != line.room_id.floor_id, room.sequence, room.name))[:1] if line.room_id else Room
        return result

    # -- the bill -------------------------------------------------------
    def _website_bill(self, now=None):
        """The guest's bill as it stands; in house, exactly what check-out at ``now`` would make of it.
        Rows are {'day', 'label', 'amount', 'open': not on the folio yet, 'company': paid by the bill-to company}."""
        self.ensure_one()
        booking, rows, penalty = self._hotel_tz(), [], self.env.ref('hotel_base.product_hotel_penalty')

        def add(day, label, amount, is_open=False, room_charge=False):
            if not booking.currency_id.is_zero(amount):
                rows.append({'day': day, 'label': label, 'amount': amount, 'open': is_open,
                             'company': bool(booking.bill_to_partner_id
                                             and (room_charge or booking.group_billing == 'organiser'))})

        def label(product, line):
            if product == penalty:
                return self.env._("No-show charge") if booking.state == 'no_show' else self.env._("Cancellation charge")
            return f"{line.room_type_id.name} {line.room_id.name or ''}".strip() \
                if product.hotel_product_type in ('room_night', 'day_use') else product.name
        def fit(first, exact):
            """With taxes rounded on the total, the lines can add up to a cent more or less than what is charged: the last
            one takes it, so the bill adds up."""
            if rows[first:]:
                rows[-1]['amount'] = booking.currency_id.round(rows[-1]['amount'] + exact - sum(row['amount'] for row in rows[first:]))
        for charge in booking.folio_id.order_line:
            add(charge.hotel_service_date or charge.create_date.date(), label(charge.product_id, charge.hotel_booking_line_id),
                charge.price_total, room_charge=charge.hotel_booking_line_id)
        fit(0, booking.folio_id.amount_total)
        for day, name, amount in booking._hotel_extra_charges():
            add(day, name, amount)
        if booking.state == 'checked_in':
            first, together = len(rows), defaultdict(float)
            for vals in booking.line_ids._hotel_checkout_vals(now or fields.Datetime.now()):
                together[vals['product_id'], vals['price_unit']] += vals['product_uom_qty']
                product = self.env['product.product'].browse(vals['product_id'])
                line = self.env['hotel.booking.line'].browse(vals['hotel_booking_line_id'])
                add(vals['hotel_service_date'], label(product, line),
                    booking._hotel_taxed(product, vals['price_unit'], vals['product_uom_qty']), is_open=True, room_charge=line)
            if booking.company_id.tax_calculation_rounding_method == 'round_globally':
                fit(first, sum(booking._hotel_taxed(self.env['product.product'].browse(product), price, quantity)
                               for (product, price), quantity in together.items()))
            due = booking.amount_guest_due + sum(row['amount'] for row in rows if row['open'] and not row['company'])
        else:
            open_rows = booking._website_open_rows() if booking.state in ('draft', 'confirmed') else []
            rooms = len(open_rows) - len(booking._website_addon_lines())  # the rooms come first, then the extras
            for index, (name, amount) in enumerate(open_rows):
                add(None, name, amount, is_open=True, room_charge=index < rooms)
            due = booking._hotel_amount_to_pay()
            for name, amount in booking._website_held_rows():
                add(None, name, amount, is_open=True)
        days = defaultdict(list)
        for row in sorted(rows, key=lambda row: (row['day'] or booking.check_in.date(), row['open'])):
            days[row['day']].append(row)
        return {
            'days': list(days.items()), 'total': sum(row['amount'] for row in rows),
            'company': sum(row['amount'] for row in rows if row['company']),
            'paid': booking.amount_paid, 'due': booking.currency_id.round(due),
            'payments': booking.deposit_payment_ids.filtered(lambda payment: payment.state in ('in_process', 'paid')).sorted('date'),
            'waiting': booking.payment_transaction_ids.sorted('id')[-1:].state in ('pending', 'authorized'),
        }

    def _website_late_price(self):
        """What leaving after check-out time costs, taxes included; 0 when the guest already has the late hours."""
        product = self.company_id.hotel_late_checkout_product_id
        if not product or self.has_day_use or product in self.folio_id.order_line.product_id:
            return 0.0
        return self._hotel_taxed(product, self._hotel_service_price(product), len(self.line_ids))

    def _website_checkout(self, due, leaving_at):
        """Check out online at the bill the guest agreed to. Returns (what to do next: 'done', 'pay' or 'look', message)."""
        self.ensure_one()
        _ = self.env._
        self._website_lock()
        if self._website_stage() != 'leaving' or not self.company_id.hotel_online_checkout:
            return 'look', _("Online check-out is not open for this stay.")
        if self._website_days_to(self.check_out) < 0:
            return 'look', _("Your stay ended earlier. Add the nights since then or talk to the front desk.")
        if self._hotel_open_outlets():
            return 'look', _("An order is still open. Your bill is complete as soon as it is closed.")
        if self._hotel_unbilled():
            return 'look', _("Something you booked is not on your bill yet. Please call the front desk before you check out.")
        bill = self._website_bill(leaving_at)
        if bill['waiting']:
            return 'look', _("Your payment is still on its way. You can check out as soon as it arrives.")
        if due != f"{bill['due']:.2f}":
            return 'look', _("Your bill has just changed. Please look at it once more.")
        if bill['due'] > 0:
            self.env['sale.order.line'].create(self.line_ids._hotel_checkout_vals(leaving_at))
            return 'pay', ''
        self.with_context(hotel_leaving_at=leaving_at).action_check_out()
        if self.state != 'checked_out':  # the charges are on the folio now and leave something to pay
            return 'look', _("There is still something to pay. Please look at your bill once more.")
        refund = -self.amount_guest_due
        self._website_tell(
            'checkout', _("Checked out online"),
            _("checked out online, refund %s", self._hotel_money(refund)) if refund > 0 else _("checked out online, bill settled"),
            tone='warning' if refund > 0 else 'success')
        return 'done', ''

    # -- offers ---------------------------------------------------------
    def _website_offers(self):
        """What the guest can still add, best first: {'key', 'kind', 'name', 'text', 'amount' (whole stay, tax included), 'net'
        and what taking it needs}. Only what is really free now, at the hotel's settings."""
        self.ensure_one()
        booking, company = self._hotel_tz(), self.company_id
        if booking.state not in ('confirmed', 'checked_in') or booking.has_day_use or not booking.line_ids \
                or booking.group_billing == 'organiser':  # the guest may not put anything on the organiser's bill
            return []
        offers = []
        if company.hotel_offer_upgrade and booking.state == 'confirmed' \
                and not (booking.bill_to_partner_id or booking.channel_id):  # there, somebody else pays or keeps the room
            # Rooms that are alike are offered one at a time
            for lines in booking.line_ids.grouped(lambda line: (
                    line.room_type_id, line.adults, line.children, line.check_in, line.check_out)).values():
                offers += booking._website_upgrades(lines[0])
        for key in ('late', 'early'):
            if company[f'hotel_offer_{key}'] and (offer := booking._website_hours(key)):
                offers.append(offer)
        return offers + (booking._website_addon_offers() if company.hotel_offer_addons else [])

    def _website_upgrades(self, line):
        """Better room types that are free for the stay. Each night costs its agreed price plus the hotel's share of today's
        difference between the two types."""
        share = self.company_id.hotel_offer_upgrade_share / 100
        types = self.env['hotel.room.type'].search([
            ('company_id', '=', self.company_id.id), ('id', '!=', line.room_type_id.id)]).filtered(
            lambda room_type: room_type._website_fits(line.adults, line.children))
        today, agreed = dict(line._hotel_quote(room_type=line.room_type_id)['nights']), line._hotel_night_prices()
        arrival, departure = line._hotel_local_date(line.check_in), line._hotel_local_date(line.check_out)
        offers = []
        for room_type in types:
            if self.env['hotel.stay.rule']._hotel_errors(room_type, arrival, departure):
                continue
            nights = [(day, agreed[day] + self.currency_id.round(share * max(price - today[day], 0.0)))
                      for day, price in line._hotel_quote(room_type=room_type)['nights']]
            quote = {'total': sum(price for _day, price in nights), 'nights': nights}
            amount = self.currency_id.round(line._hotel_price_taxed(quote, room_type) - line._hotel_price_taxed())
            if self.currency_id.compare_amounts(amount, 0) <= 0 or self._website_rooms(
                    {line: (room_type, line.check_in, line.check_out)}) is None:
                continue
            offers.append({
                'key': f'upgrade-{line.id}-{room_type.id}', 'kind': 'upgrade', 'name': room_type.name, 'amount': amount,
                'net': self.currency_id.round(quote['total'] - line.price_total), 'line': line, 'room_type': room_type, 'nights': nights,
                'text': self.env._("Instead of your %s", line.room_type_id.name) if len(self.line_ids) > 1 else room_type.website_tagline or '',
            })
        return sorted(offers, key=lambda offer: offer['amount'])

    def _website_hours(self, key):
        """Early check-in or late check-out ('early', 'late') at the best hour the rooms are free, or None."""
        _, company, lines = self.env._, self.company_id, self.line_ids
        early = key == 'early'
        product = company.hotel_early_checkin_product_id if early else company.hotel_late_checkout_product_id
        name = 'check_in' if early else 'check_out'
        if not product or product in self._website_sold() or (early and self.state != 'confirmed') or len(set(lines.mapped(name))) > 1:
            return None
        moment, limit = lines[:1][name], company[f'hotel_offer_{key}_hour']
        local = self.company_id._hotel_clock(moment)
        hour = local.hour + local.minute / 60
        while limit < hour if early else limit > hour:
            new = lines._hotel_datetime(local.date(), limit)
            # A stay is priced by its dates in UTC: hours that would add a night are not on offer
            if new.date() == moment.date() and new > fields.Datetime.now():
                rooms = self._website_rooms({line: (
                    line.room_type_id, new if early else line.check_in, line.check_out if early else new) for line in lines})
                if rooms is not None and (early or all(rooms[line] == line.room_id for line in lines)):
                    old_time, new_time = f"{local:%H:%M}", f"{self.company_id._hotel_clock(new):%H:%M}"
                    price = self._hotel_service_price(product)
                    return {
                        'key': key, 'kind': 'hours', 'product': product, 'quantity': len(lines), 'price': price, 'hour': hour,
                        'moment': new, 'rooms': rooms, 'from': old_time, 'to': new_time,
                        'amount': self._hotel_taxed(product, price, len(lines)), 'net': price * len(lines),
                        'name': _("Check in from %s", new_time) if early else _("Stay until %s", new_time),
                        'text': _("Your room is free that early. Instead of %s.", old_time) if early
                        else _("Nobody needs your room before then. Instead of %s.", old_time),
                    }
            limit += 1 if early else -1
        return None

    def _website_sold(self):
        """Services this stay already has: in the rate, booked online or on the folio."""
        return self.pricelist_id.hotel_included_product_ids | self.folio_id.order_line.product_id | self.env['product.product'].union(
            *(product for product, _quantity, _price in self._website_addon_lines()))

    def _website_addon_offers(self):
        """Website extras this stay does not have yet. In house only what still comes every day."""
        _, guests = self.env._, self.adults + self.children
        in_house = self.state == 'checked_in'
        nights = self._website_days_to(self.check_out) if in_house else self.nights
        offers = []
        for product in self.env['product.product'].search(ADDONS) - self._website_sold():
            per = product.hotel_charge_per
            if (in_house and (per != 'guest_night' or nights < 1)) \
                    or (per == 'night' and guests <= sum(self.line_ids.room_type_id.mapped('base_adults'))):  # an extra bed nobody needs
                continue
            price, quantity = self._hotel_service_price(product), product._hotel_service_qty(nights, guests)
            offers.append({
                'key': f'addon-{product.id}', 'kind': 'addon', 'product': product, 'quantity': quantity, 'price': price,
                'name': product.name, 'amount': self._hotel_taxed(product, price, quantity), 'net': price * quantity,
                'icon': product.hotel_icon or 'fa-gift',
                'text': {
                    'guest_night': _("%(guests)s, %(mornings)s",
                                     guests=_("1 guest") if guests == 1 else _("%s guests", guests),
                                     mornings=_("1 day") if nights == 1 else _("%s days", nights)),
                    'night': _("Every night of your stay"),
                }.get(per, product.description_sale or _("Once, for your whole party")),
            })
        return offers

    def _website_take_offer(self, key, amount):
        """Add an offer at the ``amount`` the guest saw. Returns an error message, or ''."""
        self.ensure_one()
        _ = self.env._
        self._website_lock()
        booking = self._hotel_tz()
        offer = next((offer for offer in booking._website_offers() if offer['key'] == key), None)
        if not offer or amount != f"{offer['amount']:.2f}":
            return _("This offer has just changed. Here is what is free now.")
        taken = {'key': key, 'name': offer['name'], 'amount': offer['amount'], 'net': offer['net'],
                 'at': fields.Datetime.to_string(fields.Datetime.now())}
        others = list(booking.offers_taken or [])
        try:
            with self.env.cr.savepoint():
                if offer['kind'] == 'upgrade':
                    line, room_type = offer['line'], offer['room_type']
                    # A second upgrade of the room goes on top of the first: giving it back leads to the room first booked
                    if first := next((taken for taken in others if taken['key'].startswith(f'upgrade-{line.id}-')), None):
                        others.remove(first)
                        taken.update(amount=first['amount'] + offer['amount'], net=first['net'] + offer['net'])
                    taken['undo'] = first['undo'] if first else {'room_type': line.room_type_id.id, 'room': line.room_id.id, 'night_prices': line.night_prices}
                    line.write({
                        'room_type_id': room_type.id,
                        'room_id': booking._website_rooms({line: (room_type, line.check_in, line.check_out)})[line].id,
                        'night_prices': {'room_type': room_type.id, 'rate': booking.pricelist_id.id,
                                         'nights': {day.isoformat(): price for day, price in offer['nights']}},
                    })
                else:
                    taken['product'] = offer['product'].id
                    if offer['kind'] == 'hours':
                        taken['undo'] = {'hour': offer['hour']}
                        for line, room in offer['rooms'].items():
                            line.write({'check_in' if key == 'early' else 'check_out': offer['moment'], 'room_id': room.id})
                    elif offer['product'].hotel_charge_per == 'night':
                        booking.line_ids[:1].extra_beds += 1
                    if booking.state == 'checked_in':
                        booking._hotel_add_service(offer['product'], offer['quantity'], offer['price'])
                    else:
                        booking.website_addons = (booking.website_addons or []) + [[offer['product'].id, offer['quantity'], offer['price']]]
        except ValidationError:
            return _("Somebody was faster: this is no longer free.")
        booking._website_set_taken([*others, taken])
        booking._website_tell('offer', _("Offer taken online"), f"{offer['name']}, {booking._hotel_money(offer['amount'])}")
        return ''

    def _website_set_taken(self, taken):
        self.write({'offers_taken': taken or False, 'hotel_upsell_amount': sum(offer['net'] for offer in taken)})

    def _website_can_undo(self, taken):
        """Until arrival, as long as the booking can be cancelled free; a tap by mistake always for a while."""
        return self.state == 'confirmed' and (not self._hotel_penalty() or fields.Datetime.to_datetime(
            taken['at']) > fields.Datetime.now() - timedelta(minutes=UNDO_MINUTES))

    def _website_undo_offer(self, key):
        """Give back an offer. Returns an error message, or ''."""
        self.ensure_one()
        _ = self.env._
        self._website_lock()
        booking = self._hotel_tz()
        taken = next((taken for taken in booking.offers_taken or [] if taken['key'] == key), None)
        if not taken or not booking._website_can_undo(taken):
            return _("This can no longer be changed online. Please call the hotel.")
        kind, undo = key.partition('-')[0], taken.get('undo') or {}
        try:
            with self.env.cr.savepoint():
                if kind == 'upgrade':
                    line = booking.line_ids.filtered(lambda line: line.id == int(key.split('-')[1]))
                    old_type = self.env['hotel.room.type'].browse(undo['room_type'])
                    rooms = booking._website_rooms({line: (old_type, line.check_in, line.check_out)})
                    if rooms is None:
                        return _("Your first room has been booked by somebody else, so this room stays yours.")
                    old_room = self.env['hotel.room'].browse(undo['room']).exists()
                    free = self.env['hotel.room']._get_available_rooms(old_type, line.check_in, line.check_out, line.ids)
                    line.write({'room_type_id': old_type.id, 'room_id': old_room.id if old_room in free else rooms[line].id if undo['room'] else False,
                                'night_prices': undo['night_prices']})
                elif kind in ('early', 'late'):
                    for line in booking.line_ids:
                        name = 'check_in' if kind == 'early' else 'check_out'
                        line[name] = line._hotel_datetime(line._hotel_local_date(line[name]), undo['hour'])
                elif self.env['product.product'].browse(taken['product']).hotel_charge_per == 'night':
                    booking.line_ids[:1].extra_beds -= 1
        except ValidationError as error:
            return error.args[0]
        if kind != 'upgrade':
            booking.website_addons = [addon for addon in booking.website_addons or [] if addon[0] != taken['product']] or False
        booking._website_set_taken([other for other in booking.offers_taken if other['key'] != key])
        booking._website_tell('offer', _("Offer given back online"), _("%s taken back", taken['name']), tone='info')
        return ''

    def _hotel_mail_offers(self):
        return [(offer['name'], offer['text'], self._hotel_money(offer['amount'])) for offer in self._website_offers()[:2]]

    # -- other dates ----------------------------------------------------
    def _website_change_rules(self):
        """How the guest may change the dates: (mode, why). Modes: 'free', 'longer' (every night booked stays booked),
        'extend' (in house: only a later departure) or '' (not online, ``why`` says so)."""
        self.ensure_one()
        _, booking = self.env._, self._hotel_tz()
        lines = booking.line_ids
        if not booking.company_id.hotel_online_dates or booking.state not in ('confirmed', 'checked_in') or booking.has_day_use:
            return '', _("Please call the front desk to change your dates.")
        if booking.channel_id:
            return '', _("You booked through %s: change your dates there.", booking.channel_id.name)
        if booking.bill_to_partner_id:
            return '', _("%s pays for your room: the front desk changes your dates with them.", booking.bill_to_partner_id.name)
        if len({(line._hotel_local_date(line.check_in), line._hotel_local_date(line.check_out)) for line in lines}) > 1:
            return '', _("Your rooms have different dates. Please call the front desk to change them.")
        if booking.state == 'checked_in':
            return 'extend', _("Stay as long as your room is free.")
        if booking._hotel_penalty():
            return 'longer', _("This booking can no longer be cancelled free, so the nights you have stay. You can add nights before or after them.")
        return 'free', _("Move your stay, make it longer or shorter: every night you keep costs what we agreed.")

    def _website_change(self, arrival, departure):
        """What the stay costs from ``arrival`` to ``departure`` (dates): {'error'} or {'arrival', 'departure', 'nights', 'moves', 'rooms',
        'addons', 'moved' (another room), 'total', 'difference', 'balance' (what is then to pay; negative: credit)}."""
        self.ensure_one()
        _, booking, lines = self.env._, self._hotel_tz(), self._hotel_tz().line_ids
        mode, why = booking._website_change_rules()
        if not mode:
            return {'error': why}
        old = [lines[0]._hotel_local_date(lines[0][name]) for name in ('check_in', 'check_out')]
        if not arrival or not departure or departure <= arrival:
            return {'error': _("Choose the day you arrive and a later day to leave.")}
        if [arrival, departure] == old:
            return {'error': _("These are the dates you have.")}
        nights = (departure - arrival).days
        if nights > MAX_NIGHTS:
            return {'error': _("You can book up to %s nights online. For a longer stay, please contact us.", MAX_NIGHTS)}
        if mode == 'extend' and (arrival != old[0] or departure < old[1]):
            return {'error': _("You are with us now: you can stay longer. To leave earlier, please ask the front desk.")}
        if mode == 'longer' and (arrival > old[0] or departure < old[1]):
            return {'error': _("The nights you have booked stay. You can add nights before or after them.")}
        if mode != 'extend' and arrival < fields.Date.context_today(booking):
            return {'error': _("That day has already passed.")}
        Rule = self.env['hotel.stay.rule']
        for room_type in lines.room_type_id:  # a rule the hotel already waived for this stay does not count again
            if errors := [error for error in Rule._hotel_errors(room_type, arrival, departure)
                          if error not in Rule._hotel_errors(room_type, *old)]:
                return {'error': " ".join(errors)}

        def moved(line, name, day):  # the hours stay: an early check-in or late check-out goes along
            local = fields.Datetime.context_timestamp(booking, line[name])
            return line[name] if day == local.date() else line._hotel_datetime(day, local.hour + local.minute / 60)
        moves = {line: (line.room_type_id, moved(line, 'check_in', arrival), moved(line, 'check_out', departure)) for line in lines}
        rooms = booking._website_rooms(moves)
        if rooms is None:
            return {'error': _("We are full on some of these nights. Try other dates.")}
        changed = lines.filtered(lambda line: line.room_id and rooms[line] != line.room_id)
        if changed and mode == 'extend':
            return {'error': _("Your room is booked by somebody else after your stay. The front desk can find you another one.")}
        guests, old_nights = booking.adults + booking.children, booking.nights
        addons = [[product.id, quantity / product._hotel_service_qty(old_nights, guests) * product._hotel_service_qty(nights, guests), price]
                  for product, quantity, price in booking._website_addon_lines()]

        def extras(addons):
            return sum(booking._hotel_taxed(self.env['product.product'].browse(product), price, quantity) for product, quantity, price in addons)
        difference = extras(addons) - extras(booking.website_addons or []) + sum(
            line._hotel_price_taxed(line._hotel_quote(check_in=start, check_out=end)) - line._hotel_price_taxed()
            for line, (_type, start, end) in moves.items())
        return {
            'arrival': arrival, 'departure': departure, 'nights': nights, 'moves': moves, 'rooms': rooms, 'addons': addons,
            'moved': [(line.room_id.name, rooms[line].name) for line in changed],
            'total': booking.amount_total + booking._hotel_unposted_total() + difference, 'difference': booking.currency_id.round(difference),
            'balance': booking.currency_id.round(booking.amount_guest_due + booking._hotel_unposted_total() + difference),
        }

    def _website_change_dates(self, arrival, departure, difference):
        """Change the dates at the price ``difference`` the guest saw. Returns an error message, or ''."""
        self.ensure_one()
        _ = self.env._
        self._website_lock()
        booking = self._hotel_tz()
        change = booking._website_change(arrival, departure)
        if error := change.get('error'):
            return error
        if difference != f"{change['difference']:.2f}":
            return _("The price has just changed. Please look at it once more.")
        try:
            with self.env.cr.savepoint():
                for line, (_type, start, end) in change['moves'].items():
                    line.write({'check_in': start, 'check_out': end, 'room_id': change['rooms'][line].id})
        except ValidationError:
            return _("Somebody was faster: these nights are no longer free.")
        booking.website_addons = change['addons'] or False
        units = {product: (quantity * price, booking._hotel_taxed(self.env['product.product'].browse(product), price, quantity))
                 for product, quantity, price in change['addons']}
        booking._website_set_taken([
            {**taken, 'net': units[taken['product']][0], 'amount': units[taken['product']][1]} if taken.get('product') in units else taken
            for taken in booking.offers_taken or []])
        booking._website_tell('dates', _("Dates changed online"), _(
            "%(arrival)s to %(departure)s, %(difference)s", arrival=format_date(self.env, arrival, date_format='EEE d MMM'),
            departure=format_date(self.env, departure, date_format='EEE d MMM'),
            difference=booking._hotel_money(change['difference'])))
        if booking.state == 'confirmed':  # the guest gets a new confirmation, and the pre-arrival message again in time
            again = self.env.ref('hotel_base.mail_template_hotel_booking_confirmation', raise_if_not_found=False)
            if not booking._hotel_online_checkin_open():
                again |= self.env.ref('hotel_base.mail_template_hotel_prearrival', raise_if_not_found=False)
            booking.sent_template_ids -= again
            booking._hotel_send_guest_message('confirmation')
        return ''

    def _website_free_nights(self, first, last):
        """Dates from ``first`` to ``last`` whose night is free for all rooms of this booking."""
        booking, company = self._hotel_tz(), self.company_id
        Line, lines, free = self.env['hotel.booking.line'].with_context(tz=booking.env.context['tz']), booking.line_ids, []
        window = Line._hotel_datetime(first, 0), Line._hotel_datetime(last + timedelta(days=2), 0)
        others = Line._search_overlapping(*window, lines.ids)
        blocks = self.env['hotel.room']._search_overlapping_blocks(*window)
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            start = Line._hotel_datetime(day, company.hotel_checkin_time)
            end = Line._hotel_datetime(day + timedelta(days=1), company.hotel_checkout_time)
            night = others.filtered(lambda line: line._overlaps(start, end))
            busy = night.room_id | blocks.filtered(lambda block: block.date_from < end and block.date_to > start).room_id
            if all(len(room_type.room_ids - busy) - len(night.filtered(lambda line: not line.room_id and line.room_type_id == room_type))
                   >= len(lines.filtered(lambda line: line.room_type_id == room_type)) for room_type in lines.room_type_id):
                free.append(day)
        return free


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    def _hotel_company_charge_vals(self, product_field):
        """Early or late hours the guest took as an offer are paid for: no charge on top."""
        def agreed(line):
            return line.company_id[product_field].id in [taken.get('product') for taken in line.booking_id.offers_taken or []]
        return super(HotelBookingLine, self.filtered(lambda line: not agreed(line)))._hotel_company_charge_vals(product_field)
