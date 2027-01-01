import re
from datetime import date, datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import clean_context

KINDS = [('table', 'Table'), ('spa', 'Spa'), ('activity', 'Activity'), ('transport', 'Transport')]
ICONS = {'table': 'fa-cutlery', 'spa': 'fa-leaf', 'activity': 'fa-compass', 'transport': 'fa-car'}
WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
DAYS_AHEAD = 180  # how far ahead times are offered
HOURS_HELP = "Opening hours, e.g. 12:00-15:00, 19:00-23:00. Empty: closed."


class HotelActivity(models.Model):
    """What a guest books for a day, a time and a number of people: a table, a treatment, a trip, a car."""
    _name = 'hotel.activity'
    _description = 'Bookable Activity'
    _inherit = ['image.mixin']
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    kind = fields.Selection(KINDS, required=True, default='activity')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    showcase = fields.Selection([('restaurant', 'Restaurant'), ('bar', 'Bar')], string="Website Button",
                                help="The website's button under the restaurant or the bar books this.")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    description = fields.Text(translate=True, help="The guest reads it on the website.")
    minutes = fields.Integer(string="Takes (minutes)", required=True, default=60)
    interval = fields.Integer(string="A Time Every (minutes)", required=True, default=60)
    places = fields.Integer(
        string="Places at One Time", required=True, default=1,
        help="People who fit at the same time; with a price per booking, the bookings (cars, boats). "
             "Tables of the point of sale count by themselves.")
    max_people = fields.Integer(string="Largest Party", required=True, default=8, help="People in one booking.")
    notice_hours = fields.Float(string="Book at Least (hours) Before", default=1.0)
    cancel_hours = fields.Float(string="Cancel Until (hours) Before", default=2.0)
    product_id = fields.Many2one(
        'product.product', string="Price of", domain="[('hotel_product_type', '=', 'service')]",
        help="Its price goes on the room bill when the booking is done, or is paid at the desk. Empty: free.")
    price_per = fields.Selection([('person', 'Per Person'), ('booking', 'Per Booking')], required=True, default='person')
    staff_id = fields.Many2one('res.partner', string="Looked After By", help="Therapist, guide or driver, filled in on each booking.")
    hours_monday = fields.Char(string="Monday", help=HOURS_HELP)
    hours_tuesday = fields.Char(string="Tuesday", help=HOURS_HELP)
    hours_wednesday = fields.Char(string="Wednesday", help=HOURS_HELP)
    hours_thursday = fields.Char(string="Thursday", help=HOURS_HELP)
    hours_friday = fields.Char(string="Friday", help=HOURS_HELP)
    hours_saturday = fields.Char(string="Saturday", help=HOURS_HELP)
    hours_sunday = fields.Char(string="Sunday", help=HOURS_HELP)
    closed_days = fields.Char(help="Single days or ranges, e.g. 2027-01-01, 2027-02-10 to 2027-02-14.")
    website_url = fields.Char(string="Website Page", compute='_compute_website_url')  # filled by hotel_website

    def _compute_website_url(self):
        self.website_url = False

    _positive = models.Constraint(
        'CHECK(minutes > 0 AND interval >= 5 AND places > 0 AND max_people > 0 AND notice_hours >= 0 AND cancel_hours >= 0)',
        "Length, places and party size are above zero, a time starts every 5 minutes at most, and hours are not negative.")

    @api.constrains(*(f'hours_{day}' for day in WEEKDAYS), 'closed_days')
    def _check_hours(self):
        for activity in self:
            for day in WEEKDAYS:
                activity._hotel_ranges(activity[f'hours_{day}'])
            activity._hotel_closed_ranges()

    def _hotel_ranges(self, text):
        """[(opens, closes)] in minutes after midnight."""
        ranges = []
        for part in filter(None, (part.strip() for part in (text or '').split(','))):
            match = re.fullmatch(r'(\d{1,2}):([0-5]\d)\s*-\s*(\d{1,2}):([0-5]\d)', part)
            opens, closes = (int(match[1]) * 60 + int(match[2]), int(match[3]) * 60 + int(match[4])) if match else (0, 0)
            if not 0 <= opens < closes <= 24 * 60:
                raise ValidationError(self.env._("Write opening hours like 12:00-15:00, 19:00-23:00 (not: %s).", part))
            ranges.append((opens, closes))
        return ranges

    def _hotel_closed_ranges(self):
        ranges = []
        for part in filter(None, (part.strip() for part in (self.closed_days or '').split(','))):
            try:
                first, _sep, last = part.partition(' to ')
                ranges.append((date.fromisoformat(first.strip()), date.fromisoformat((last or first).strip())))
            except ValueError:
                raise ValidationError(self.env._("Write closed days like 2027-01-01 or 2027-02-10 to 2027-02-14 (not: %s).", part)) from None
        return ranges

    # ------------------------------------------------------------------
    # Free times
    # ------------------------------------------------------------------
    @api.model
    def _hotel_offered(self, company):
        """What guests of ``company`` can book."""
        return self.sudo().search([('company_id', '=', company.id)])

    def _hotel_tz(self):
        return pytz.timezone(self.sudo().company_id._hotel_tz_name())

    def _hotel_local(self, moment):
        """A naive UTC moment in the hotel's time."""
        return pytz.utc.localize(moment).astimezone(self._hotel_tz())

    def _hotel_utc(self, day, minutes=0):
        """``minutes`` after midnight of ``day`` in the hotel's time, as naive UTC."""
        local = datetime.combine(day, time()) + timedelta(minutes=minutes)
        return self._hotel_tz().localize(local).astimezone(pytz.utc).replace(tzinfo=None)

    def _hotel_today(self):
        return self._hotel_local(fields.Datetime.now()).date()

    def _hotel_times(self, day, people, first=False):
        """Free times of ``day`` (date) for ``people``: [{'start': naive UTC, 'label': '19:30', 'left': n}], never in the past.
        ``first``: only the first of them, which is much less work."""
        self.ensure_one()
        activity = self.sudo()
        today = activity._hotel_today()
        if (not activity.active or not 1 <= people <= activity.max_people or not today <= day <= today + timedelta(days=DAYS_AHEAD)
                or any(first <= day <= last for first, last in activity._hotel_closed_ranges())):
            return []
        earliest = fields.Datetime.now() + timedelta(hours=activity.notice_hours)
        times = []
        for opens, closes in activity._hotel_ranges(activity[f'hours_{WEEKDAYS[day.weekday()]}']):
            for minute in range(opens, closes - activity.minutes + 1, activity.interval):
                start = activity._hotel_utc(day, minute)
                if start >= earliest and (left := activity._hotel_left(start, start + timedelta(minutes=activity.minutes), people)):
                    times.append({'start': start, 'label': f'{minute // 60:02}:{minute % 60:02}', 'left': left})
                    if first:
                        return times
        return times

    def _hotel_units(self, people):
        """Places one booking takes."""
        return 1 if self.price_per == 'booking' and self.kind != 'table' else people

    def _hotel_left(self, start, stop, people, exclude=None):
        """Places still free between ``start`` and ``stop``, or 0 when ``people`` do not fit. Extension point: hotel_pos counts tables."""
        self.ensure_one()
        others = self.env['hotel.reservation'].sudo().search([
            ('activity_id', '=', self.id), ('state', 'in', ('confirmed', 'done')), ('start', '<', stop), ('stop', '>', start),
            ('id', 'not in', exclude.ids if exclude else [])])
        # The fullest moment: at the start, or when somebody else begins
        taken = max(sum(self._hotel_units(other.people) for other in others if other.start <= moment < other.stop)
                    for moment in [start, *(other.start for other in others if other.start > start)])
        free = self.places - taken
        return free if free >= self._hotel_units(people) else 0

    def _hotel_largest(self):
        """The largest party one booking takes. Extension point: hotel_pos, by the tables."""
        return min(self.max_people, self.places) if self.price_per == 'person' or self.kind == 'table' else self.max_people

    def _hotel_lock(self):
        """Two bookings at the same second: the second waits for the first here, and Odoo then repeats it with the first in view."""
        self.env.cr.execute("UPDATE hotel_activity SET id = id WHERE id IN %s", (tuple(self.ids),))

    # ------------------------------------------------------------------
    # Booking
    # ------------------------------------------------------------------
    def _hotel_reserve(self, partner, start, people, booking=None, note='', pickup='', source='website'):
        """Book one of the free times for a guest. The price and the room are decided here, never by the browser."""
        self.ensure_one()
        _ = self.env._
        activity = self.sudo()
        activity._hotel_lock()
        note, pickup = (note or '').strip()[:500], (pickup or '').strip()[:120]
        Reservation = self.env['hotel.reservation'].sudo().with_context(clean_context(self.env.context))
        # A double tap, or "Back" and "Book" again, is one booking
        same = Reservation.search([('activity_id', '=', self.id), ('partner_id', '=', partner.id), ('start', '=', start),
                                   ('people', '=', people), ('state', '=', 'confirmed')], limit=1)
        if same:
            return same
        # Online one guest holds one table at a time; the desk may write down more
        if source == 'website' and activity.kind == 'table' and Reservation.search_count([
                ('partner_id', '=', partner.id), ('kind', '=', 'table'), ('state', '=', 'confirmed'),
                ('start', '<', start + timedelta(minutes=activity.minutes)), ('stop', '>', start)]):
            raise UserError(_("You have a table at that time already. Cancel it first to change the time or the number of people."))
        if partner.sudo().hotel_is_blacklisted:
            raise UserError(_("We can't take this booking online. Please contact the hotel."))
        if start not in [free['start'] for free in activity._hotel_times(activity._hotel_local(start).date(), people)]:
            raise UserError(_("This time is not free any more. Please choose another one."))
        if booking and booking.sudo().partner_id != partner:
            raise UserError(_("This booking belongs to another guest."))
        values = {'activity_id': self.id, 'partner_id': partner.id, 'start': start, 'people': people, 'note': note,
                  'pickup': pickup, 'source': source}
        if booking:
            values['booking_id'] = booking.id
        reservation = Reservation.create(values)
        reservation._hotel_tell_desk(_("New: %s", activity.name), 'success')
        return reservation
