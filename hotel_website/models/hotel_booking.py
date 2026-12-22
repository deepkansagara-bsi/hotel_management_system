import base64
import binascii
import io
from datetime import timedelta
from urllib.parse import urlencode as url_encode

from odoo import api, fields, models
from odoo.exceptions import UserError
from PIL import Image, UnidentifiedImageError

HOLD_MINUTES = 30  # time a website guest has to pay before the room is released
PENDING_DAYS = 2  # hold while a slow payment method (bank transfer) is pending
ID_DOCUMENT_MAX_MB = 10
SIGNATURE_MAX_KB = 500
SIGNATURE_MIN_SIZE = (40, 20)  # pixels; a signature box is far bigger
SIGNATURE_MIN_INK = 12  # strokes: pixels that are neither transparent nor white, on a picture shrunk to 300 px
# Identity data the front desk keeps: the online check-in form never shows it back, it only says it is on file.
ON_FILE = ('hotel_id_number', 'hotel_passport_number', 'hotel_visa_number', 'hotel_visa_expiry', 'hotel_birthdate',
           'hotel_id_document')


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
    payment_transaction_ids = fields.One2many('payment.transaction', 'hotel_booking_id', string="Online Payments")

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

    # ------------------------------------------------------------------
    # Online payment
    # ------------------------------------------------------------------
    def _website_deposit(self):
        """Deposit for a refundable booking: the first night (or the day-use price), taxes included like the total."""
        self.ensure_one()
        return sum(self._hotel_taxed(line.dayuse_product_id or line.room_type_id.product_id,
                                     next(iter(line._hotel_night_prices().values()), 0.0)) for line in self.line_ids)

    def _website_payment_received(self):
        """Confirm a held booking once its online payment is done. If the hold ran out meanwhile, take the
        room again when it is still free; otherwise leave the paid booking for the front desk to sort out."""
        for booking in self:
            if booking.state == 'cancelled' and not booking.folio_id:
                booking.state = 'draft'
            if booking.state != 'draft':
                continue
            try:
                with self.env.cr.savepoint():
                    booking.action_confirm()
            except UserError as error:
                booking.hold_expiry = fields.Datetime.now() + timedelta(days=PENDING_DAYS)
                booking.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=booking.user_id.id,
                    summary=self.env._("Paid online, but not confirmed"), note=error.args[0])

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
            'due': max(charge - self.amount_paid, 0.0),
        }

    def _website_details_url(self):
        """Back to the guest-details step with the same stay, rate and extras."""
        self.ensure_one()
        line = self.line_ids[:1]
        if self.state != 'draft' or not line:
            return f'/my/bookings/{self.id}?{url_encode({"access_token": self._portal_ensure_token()})}'
        start = fields.Datetime.context_timestamp(self._hotel_tz(), line.check_in)
        end = fields.Datetime.context_timestamp(self._hotel_tz(), line.check_out)
        params = {'adults': line.adults, 'children': line.children, 'room': line.room_type_id.id, 'rate': self.pricelist_id.id}
        if line.stay_type == 'night':
            params.update(check_in=start.date(), check_out=end.date())
        else:
            params.update(kind='day_use', date=start.date(), start=start.hour, hours=int(line.duration_hours))
        guests = line.adults + line.children
        for product, quantity, _price in self._website_addon_lines():
            params[f'extra_{product.id}'] = int(quantity / product._hotel_service_qty(line.nights, guests))
        if self.pricelist_id.hotel_promo_code and not self.pricelist_id.hotel_website_rate:
            params['code'] = self.pricelist_id.hotel_promo_code
        return f'/book/details?{url_encode(params)}'

    def _website_has_tax(self):
        """Whether the guest pays tax on the stay: a fiscal position can take it away, e.g. for guests from abroad."""
        product = self.line_ids[:1].room_type_id.product_id
        return bool(product) and not self.currency_id.is_zero(self._hotel_taxed(product, 100.0) - 100.0)

    def _website_stay_rows(self):
        """Charges shown to the guest: what is on the folio, then what is agreed but not posted yet."""
        self.ensure_one()
        _ = self.env._
        rows = [(line.name, line.price_total) for line in self.folio_id.order_line if line.price_total]
        if self.state in ('draft', 'confirmed', 'checked_in'):
            unposted = self._hotel_unposted_total()
            extras = self._website_addon_lines()
            room = unposted - sum(self._hotel_taxed(product, price, qty) for product, qty, price in extras)
            if not self.currency_id.is_zero(room):
                names = ", ".join(self.line_ids.room_type_id.mapped('name'))
                nights = sum(self.line_ids.mapped('nights'))
                length = (_("1 night") if nights == 1 else _("%s nights", nights)) if nights else _("day use")
                rows.insert(0, (f"{names}, {length}" if not self.folio_id.order_line else _("Remaining nights"), room))
            rows += [(product.name, self._hotel_taxed(product, price, qty)) for product, qty, price in extras]
        return rows

    # ------------------------------------------------------------------
    # Online check-in and review
    # ------------------------------------------------------------------
    def _hotel_guest_links(self):
        self.ensure_one()
        url = f'{self.get_base_url()}/my/bookings/{self.id}'
        query = f'?{url_encode({"access_token": self._portal_ensure_token()})}'
        return {'booking': url + query, 'checkin': f'{url}/checkin{query}', 'review': f'{url}/review{query}'}

    def _website_checkin_opens(self):
        """First day of online check-in, in the hotel's time."""
        return fields.Datetime.context_timestamp(self._hotel_tz(), self.check_in).date() - timedelta(
            days=self.company_id.hotel_online_checkin_days)

    def _website_checkin_form(self):
        """Values the online check-in form starts with. Identity numbers on file are only hinted at."""
        self.ensure_one()
        guest = self.partner_id
        return {
            'name': guest.name or '', 'phone': guest.phone or '', 'street': guest.street or '', 'city': guest.city or '',
            'zip': guest.zip or '', 'country_id': str(guest.country_id.id or ''),
            'nationality_id': str(guest.hotel_nationality_id.id or guest.country_id.id or ''),
            'id_type': guest.hotel_id_type or '', 'arrival_time': self.arrival_time or '',
            'requests': self.special_requests or '', 'guests': (self.guest_names or '').splitlines(),
        }

    def _website_on_file(self):
        """{field: hint} of the identity data the hotel already holds, e.g. {'hotel_id_number': '•••• 4821'}."""
        guest = self.partner_id.with_context(bin_size=True)
        return {name: f"•••• {guest[name][-4:]}" if name.endswith('_number') else True for name in ON_FILE if guest[name]}

    def _website_checkin_save(self, post, document=None):
        """Check and store the details of the online check-in form (``post``) and the ID picture or scan
        (``document``, bytes). Returns {field: error}; nothing is saved when there is an error."""
        self.ensure_one()
        _ = self.env._
        guest, on_file = self.partner_id, self._website_on_file()
        value = {key: (post.get(key) or '').strip() for key in (
            'name', 'phone', 'street', 'city', 'zip', 'country_id', 'nationality_id', 'birthdate', 'id_type',
            'id_number', 'passport_number', 'visa_number', 'visa_expiry', 'arrival_time', 'requests')}
        errors = {key: _("Please fill this in.") for key in (
            'name', 'phone', 'street', 'city', 'country_id', 'nationality_id', 'id_type') if not value[key]}
        Country = self.env['res.country']
        country, nationality = (Country.browse(int(value[key])).exists() if value[key].isdigit() else Country
                                for key in ('country_id', 'nationality_id'))
        if value['country_id'] and not country:
            errors['country_id'] = _("Choose a country from the list.")
        if value['nationality_id'] and not nationality:
            errors['nationality_id'] = _("Choose a country from the list.")
        if value['id_type'] and value['id_type'] not in dict(guest._fields['hotel_id_type'].selection):
            errors['id_type'] = _("Choose an ID type from the list.")
        if not value['id_number'] and 'hotel_id_number' not in on_file:
            errors['id_number'] = _("Please fill this in.")
        if document:
            if len(document) > ID_DOCUMENT_MAX_MB * 1024 * 1024:
                errors['id_document'] = _("The file is larger than %s MB.", ID_DOCUMENT_MAX_MB)
            elif not (_is_pdf(document) or _picture(document, ('JPEG', 'PNG', 'WEBP'))):
                errors['id_document'] = _("Upload a photo (JPG or PNG) or a PDF.")
        elif 'hotel_id_document' not in on_file:
            errors['id_document'] = _("Add a photo or scan of your ID.")
        if value['id_type'] == 'passport' and not value['passport_number']:
            value['passport_number'] = value['id_number']
        foreign = nationality and nationality != self.company_id.country_id
        if foreign and not value['passport_number'] and 'hotel_passport_number' not in on_file:
            errors['passport_number'] = _("Guests from abroad give their passport number.")
        dates = {}
        today = fields.Date.context_today(self)
        for key, check, message in (('birthdate', lambda day: day < today, _("Enter a date in the past.")),
                                    ('visa_expiry', lambda day: day >= today, _("This visa has expired."))):
            if value[key]:
                try:
                    dates[key] = fields.Date.to_date(value[key])
                except ValueError:
                    dates[key] = None
                if not dates[key] or not check(dates[key]):
                    errors[key] = message if dates[key] else _("Enter a valid date.")
        names = [(post.get(f'guest_{index}') or '').strip() for index in range(1, self.adults)]
        if not all(names):
            errors['guests'] = _("Add the name of every adult staying.")
        if not post.get('accept_rules'):
            errors['accept_rules'] = _("Please confirm to continue.")
        if errors:
            return errors
        guest.write({
            'name': value['name'], 'phone': value['phone'], 'street': value['street'], 'city': value['city'],
            'zip': value['zip'], 'country_id': country.id, 'hotel_nationality_id': nationality.id,
            'hotel_id_type': value['id_type'],
            **{field: value[key] for key, field in (
                ('id_number', 'hotel_id_number'), ('passport_number', 'hotel_passport_number'),
                ('visa_number', 'hotel_visa_number')) if value[key]},
            **{f'hotel_{key}': day for key, day in dates.items()},
            **({'hotel_id_document': base64.b64encode(document)} if document else {}),
        })
        self.write({
            'guest_names': "\n".join(names) or False,
            'arrival_time': value['arrival_time'][:40] or False,
            'special_requests': value['requests'] or False,
        })
        return {}

    def _website_checkin_sign(self, name, signature):
        """The guest signs the registration card: the booking is checked in online. Returns an error or ''."""
        self.ensure_one()
        _ = self.env._
        if not self._hotel_online_checkin_open() or self.online_checkin_date:
            return _("Online check-in is not open for this booking.")
        if not self.partner_id.hotel_id_number:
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
        return ''
