import math
from datetime import date, datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date

from .hotel_rate_rules import GUEST_DATE
from .hotel_request import OPEN_STATES

STAY_TYPES = [('night', 'Night Stay'), ('day_use', 'Day Use')]
BLOCKING_STATES = ('draft', 'confirmed', 'checked_in')


def _slab_hours(product):
    """Length in hours of a day-use slab variant (sum of its 'Duration' attribute values)."""
    return sum(product.product_template_attribute_value_ids.product_attribute_value_id.mapped('hotel_duration_hours'))


def _is_extra_hour(product):
    return any(product.product_template_attribute_value_ids.product_attribute_value_id.mapped('hotel_is_extra_hour'))


class HotelBookingLine(models.Model):
    _name = 'hotel.booking.line'
    _description = 'Booked Room'
    _order = 'booking_id, sequence, id'

    booking_id = fields.Many2one('hotel.booking', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(related='booking_id.state', store=True, index=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True)
    currency_id = fields.Many2one(related='booking_id.currency_id')
    partner_id = fields.Many2one('res.partner', string="Guest", help="Guest staying in this room.")
    room_type_id = fields.Many2one('hotel.room.type', required=True, index=True)
    room_id = fields.Many2one(
        'hotel.room', index=True, ondelete='restrict',  # a room with bookings is archived, never deleted
        domain="[('room_type_id', '=', room_type_id)]")
    stay_type = fields.Selection(STAY_TYPES, default='night', required=True)
    check_in = fields.Datetime(required=True, index=True, default=lambda self: self._hotel_default_check_in())
    check_out = fields.Datetime(
        compute='_compute_check_out', store=True, readonly=False, precompute=True, required=True, index=True)
    nights = fields.Integer(compute='_compute_duration', store=True)
    duration_hours = fields.Float(compute='_compute_duration', store=True)
    dayuse_product_id = fields.Many2one(
        'product.product', string="Day-use Slab",
        compute='_compute_dayuse_product_id', store=True, readonly=False, precompute=True,
        domain="[('product_tmpl_id', '=', room_type_dayuse_tmpl_id), "
               "('product_template_attribute_value_ids.product_attribute_value_id.hotel_is_extra_hour', '=', False)]")
    room_type_dayuse_tmpl_id = fields.Many2one(related='room_type_id.dayuse_product_tmpl_id')
    adults = fields.Integer(default=1)
    children = fields.Integer(default=0)
    extra_beds = fields.Integer(default=0)
    price_total = fields.Monetary(
        string="Room Price", compute='_compute_price_total', store=True, readonly=False,
        help="Total room price for the stay, before taxes. Recomputed from the rate plan when the stay changes.")
    night_prices = fields.Json(
        copy=False, help="Night prices agreed at confirmation, {'room_type': id, 'rate': id, 'nights': {date: price}}. "
                         "They stay as agreed when demand changes; only new nights of a changed stay are priced again.")

    # ------------------------------------------------------------------
    # Dates
    # ------------------------------------------------------------------
    def _hotel_datetime(self, day, hour):
        """Naive UTC datetime of ``day`` at ``hour`` (float hours) in the time zone of the line's hotel, else of the current one."""
        local = datetime.combine(day, time()) + timedelta(hours=hour)
        return pytz.timezone((self[:1].company_id or self.env.company)._hotel_tz_name()).localize(local).astimezone(pytz.utc).replace(tzinfo=None)

    def _hotel_local_date(self, value):
        return (self[:1].company_id or self.env.company)._hotel_clock(value).date()

    @api.model
    def _hotel_room_stay(self, room, cleaning_since=False):
        """The stay that what is found or used in ``room`` belongs to (superuser record): the guest in house or, when
        they only arrived after ``cleaning_since`` (the room was due for cleaning), the last one who left."""
        lines = self.sudo()
        current = lines.search([('room_id', '=', room.id), ('state', '=', 'checked_in')], limit=1)
        if current and not (cleaning_since and current.check_in > cleaning_since):
            return current
        return lines.search([('room_id', '=', room.id), ('state', '=', 'checked_out'),
                             ('check_in', '<=', fields.Datetime.now())], order='check_out desc', limit=1)

    @api.model
    def _hotel_default_check_in(self):
        return self._hotel_datetime(self.env.company._hotel_today(), self.env.company.hotel_checkin_time)

    @api.depends('check_in', 'stay_type', 'dayuse_product_id')
    def _compute_check_out(self):
        for line in self.filtered('check_in'):
            if line.stay_type == 'day_use':
                line.check_out = line.check_in + timedelta(hours=_slab_hours(line.dayuse_product_id) or 1)
            elif not line.check_out or line._hotel_local_date(line.check_out) <= line._hotel_local_date(line.check_in):
                line.check_out = line._hotel_datetime(
                    line._hotel_local_date(line.check_in) + timedelta(days=1),
                    (line.company_id or self.env.company).hotel_checkout_time)

    @api.depends('stay_type', 'room_type_id')
    def _compute_dayuse_product_id(self):
        for line in self:
            if line.stay_type != 'day_use':
                line.dayuse_product_id = False
            elif line.dayuse_product_id.product_tmpl_id != line.room_type_id.dayuse_product_tmpl_id:
                line.dayuse_product_id = line.room_type_id.dayuse_product_tmpl_id.product_variant_ids.filtered(
                    lambda product: _slab_hours(product) and not _is_extra_hour(product))[:1]

    @api.depends('check_in', 'check_out')
    def _compute_duration(self):
        for line in self:
            if line.check_in and line.check_out:
                line.nights = max((line.check_out.date() - line.check_in.date()).days, 0)
                line.duration_hours = (line.check_out - line.check_in).total_seconds() / 3600
            else:
                line.nights = line.duration_hours = 0

    # ------------------------------------------------------------------
    # Pricing
    # ------------------------------------------------------------------
    def _hotel_quote(self, check_out=None, room_type=None, check_in=None):
        """Quote of this stay (or of it on other dates): the booking's own rooms do not count in the occupancy,
        and the nights agreed at confirmation keep their price. With ``room_type``, a fresh quote for it."""
        self.ensure_one()
        fresh = bool(room_type)
        room_type = room_type or self.room_type_id
        quote = room_type._hotel_quote(
            check_in or self.check_in, check_out or self.check_out, self.booking_id.pricelist_id, self.stay_type,
            self.dayuse_product_id if room_type == self.room_type_id else None, self.booking_id.line_ids._origin.ids)
        frozen = self.night_prices or {}
        if not fresh and frozen.get('room_type') == room_type.id and frozen.get('rate') == self.booking_id.pricelist_id.id:
            nights = [(day, frozen['nights'].get(day.isoformat(), price)) for day, price in quote['nights']]
            quote = {'total': sum(price for _day, price in nights), 'nights': nights}
        return quote

    @api.depends('room_type_id', 'stay_type', 'check_in', 'check_out', 'dayuse_product_id', 'booking_id.pricelist_id')
    def _compute_price_total(self):
        for line in self:
            valid = line.room_type_id and line.check_in and line.check_out and line.check_out > line.check_in
            line.price_total = line._hotel_quote()['total'] if valid else 0.0

    def _hotel_night_prices(self):
        """{date: price} per night: the rate plan's nightly prices, or an even split if the price was overridden."""
        self.ensure_one()
        nights = self._hotel_quote()['nights']
        if nights and self.currency_id.compare_amounts(sum(price for _day, price in nights), self.price_total):
            share = self.currency_id.round(self.price_total / len(nights))
            prices = dict.fromkeys((day for day, _price in nights), share)
            # the last night takes the cents that do not divide, so the bill says the agreed price
            prices[nights[-1][0]] = self.currency_id.round(self.price_total - share * (len(nights) - 1))
            return prices
        return dict(nights)

    def _hotel_freeze_prices(self):
        """Keep the night prices of confirmed night stays as they are now, whatever demand does later."""
        for line in self.filtered(lambda line: line.stay_type == 'night' and line.state in ('confirmed', 'checked_in')):
            line.night_prices = {
                'room_type': line.room_type_id.id, 'rate': line.booking_id.pricelist_id.id,
                'nights': {day.isoformat(): price for day, price in line._hotel_night_prices().items()},
            }

    def write(self, vals):
        before = {line: line.room_id for line in self} if 'room_id' in vals else {}
        res = super().write(vals)
        for line, room in before.items():
            if room and room != line.room_id:  # what the guest asked for follows them; a repair stays with the old room
                line.booking_id.request_ids.filtered(lambda request: (
                    request.room_id == room and request.state in OPEN_STATES and request.team != 'maintenance'
                )).room_id = line.room_id
        if vals.keys() & {'room_type_id', 'stay_type', 'check_in', 'check_out', 'price_total'}:
            self._hotel_freeze_prices()
        return res

    def _hotel_stay_rule_errors(self):
        """Stay rules (minimum stay, closed to arrival / departure) the night stays of these lines break."""
        Rule = self.env['hotel.stay.rule']
        return [error for line in self.filtered(lambda line: line.stay_type == 'night') for error in Rule._hotel_errors(
            line.room_type_id, line._hotel_local_date(line.check_in), line._hotel_local_date(line.check_out))]

    def _hotel_price_taxed(self, quote=None, room_type=None):
        """Room price of the whole stay, taxes included. With ``quote`` (see _hotel_quote), what the stay would cost
        after a change of its dates or ``room_type``."""
        self.ensure_one()
        product = self.dayuse_product_id or (room_type or self.room_type_id).product_id
        total, quantity = (quote['total'], len(quote['nights'])) if quote else (self.price_total, self.nights or 1)
        return self.booking_id._hotel_taxed(product, total / quantity, quantity)

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('check_in', 'check_out')
    def _check_dates(self):
        if any(line.check_out <= line.check_in for line in self):
            raise ValidationError(self.env._("Check-out must be after check-in."))

    @api.constrains('adults', 'children', 'extra_beds', 'room_type_id')
    def _check_capacity(self):
        for line in self:
            room_type = line.room_type_id
            if line.adults < 1 or line.adults > room_type.max_adults + line.extra_beds \
                    or line.children > room_type.max_children:
                raise ValidationError(self.env._(
                    "%(type)s takes 1 to %(adults)s adults (plus extra beds) and up to %(children)s children.",
                    type=room_type.name, adults=room_type.max_adults, children=room_type.max_children))

    @api.constrains('room_type_id', 'room_id', 'check_in', 'check_out')
    def _check_room_and_availability(self):
        if mismatch := self.filtered(lambda line: line.room_id and line.room_id.room_type_id != line.room_type_id):
            raise ValidationError(self.env._(
                "Room %(room)s is not a %(type)s room.",
                room=mismatch[0].room_id.name, type=mismatch[0].room_type_id.name))
        self.filtered(lambda line: line.state in BLOCKING_STATES)._check_availability()
        self.filtered(lambda line: line.state == 'checked_in')._check_room_vacated()

    def _check_room_vacated(self):
        """A guest goes into a room only when the last one has left it, however late that is."""
        for line in self.filtered('room_id'):
            if stay := self.search([
                    ('room_id', '=', line.room_id.id), ('state', '=', 'checked_in'),
                    ('booking_id', '!=', line.booking_id.id)], limit=1):
                raise ValidationError(self.env._(
                    "Room %(room)s is still taken by %(guest)s. Check them out first, or give another room.",
                    room=line.room_id.name, guest=(stay.partner_id or stay.booking_id.partner_id).name))

    @api.model
    def _search_overlapping(self, start, end, exclude_line_ids=None):
        """Lines holding inventory in [start, end), including each room type's cleaning buffer."""
        max_buffer = timedelta(minutes=max(self.env['hotel.room.type'].search([]).mapped('cleaning_buffer_minutes'), default=0))
        lines = self.search([
            ('state', 'in', BLOCKING_STATES), ('id', 'not in', exclude_line_ids or []),
            ('check_in', '<', end + max_buffer), ('check_out', '>', start - max_buffer),
        ])
        return lines.filtered(lambda line: line._overlaps(start, end))

    def _overlaps(self, start, end):
        self.ensure_one()
        buffer = timedelta(minutes=self.room_type_id.cleaning_buffer_minutes)
        return self.check_in < end + buffer and self.check_out + buffer > start

    def _check_availability(self):
        for line in self:
            others = (self - line).ids
            if line.room_id:
                busy = self.env['hotel.room']._get_busy_room_ids(line.check_in, line.check_out, [line.id] + others)
                if line.room_id.id in busy or (self - line).filtered(
                        lambda other: other.room_id == line.room_id and other._overlaps(line.check_in, line.check_out)):
                    raise ValidationError(self.env._(
                        "Room %(room)s is not available for these dates.", room=line.room_id.name))
            free = line.room_type_id._get_availability(line.check_in, line.check_out, [line.id] + others)
            if free[line.room_type_id.id] < 1 + len((self - line).filtered(
                    lambda other: other.room_type_id == line.room_type_id and other._overlaps(line.check_in, line.check_out))):
                raise ValidationError(self.env._(
                    "No %(type)s room is available for these dates.", type=line.room_type_id.name))

    # ------------------------------------------------------------------
    # Folio posting
    # ------------------------------------------------------------------
    def _hotel_folio_line_vals(self, product, day, price=None, qty=1.0, label=None):
        self.ensure_one()
        vals = {
            'order_id': self.booking_id.folio_id.id,
            'product_id': product.id,
            'product_uom_qty': qty,
            'hotel_booking_line_id': self.id,
            'hotel_service_date': day,
            'name': " - ".join(filter(None, [
                label or product.display_name, self.room_id.name or self.room_type_id.name, format_date(self.env, day, date_format=GUEST_DATE)])),
        }
        if price is not None:
            vals['price_unit'] = price
        return vals

    def _hotel_company_charge_vals(self, product_field):
        """The company's early check-in / late check-out charge (``product_field``), once per line."""
        today = self.env.company._hotel_today()
        return [
            line._hotel_folio_line_vals(product, today, line.booking_id._hotel_service_price(product))
            for line in self
            if (product := line.company_id[product_field]) and not line.booking_id.folio_id.order_line.filtered(
                lambda sol: sol.hotel_booking_line_id == line and sol.product_id == product)
        ]

    def _hotel_checkout_vals(self, now):
        """Everything check-out at ``now`` still puts on the folio: open nights, day use and the late charge."""
        return self._hotel_nights_vals(date.max) + self._hotel_day_use_vals(now) + self.filtered(
            lambda line: line.stay_type == 'night' and now > line.check_out,
        )._hotel_company_charge_vals('hotel_late_checkout_product_id')

    def _hotel_post_nights(self, until):
        self.env['sale.order.line'].create(self._hotel_nights_vals(until))

    def _hotel_nights_vals(self, until):
        """Every night dated before ``until`` that is not on the folio yet, with the rate plan's included
        services (meal plan) at zero price: posting them repeatedly (night audit, check-out) is safe."""
        vals_list = []
        for line in self.filtered(lambda line: line.stay_type == 'night'):
            posted = set(line.booking_id.folio_id.order_line.filtered(
                lambda sol: sol.hotel_booking_line_id == line and sol.product_id.hotel_product_type == 'room_night',
            ).mapped('hotel_service_date'))
            included = line.booking_id.pricelist_id.hotel_included_product_ids
            for day, price in line._hotel_night_prices().items():
                if day >= until or day in posted:
                    continue
                vals_list.append(line._hotel_folio_line_vals(line.room_type_id.product_id, day, price))
                vals_list += [
                    line._hotel_folio_line_vals(
                        product, day, 0.0,
                        qty=line.adults + line.children if product.hotel_charge_per == 'guest_night' else 1.0,
                        label=self.env._("%(service)s (included)", service=product.display_name))
                    for product in included
                ]
        return vals_list

    def _hotel_day_use_vals(self, now):
        """The day-use slab, plus extra hours from the slab end until ``now`` (or the booked end if later)."""
        vals_list = []
        for line in self.filtered(lambda line: line.stay_type == 'day_use'):
            if line.booking_id.folio_id.order_line.filtered(lambda sol: sol.hotel_booking_line_id == line):
                continue
            day = line.check_in.date()
            vals_list.append(line._hotel_folio_line_vals(line.dayuse_product_id, day, line.price_total))
            slab_end = line.check_in + timedelta(hours=_slab_hours(line.dayuse_product_id))
            hours = math.ceil((max(now, line.check_out) - slab_end).total_seconds() / 3600)
            extra = line.dayuse_product_id.product_tmpl_id.product_variant_ids.filtered(_is_extra_hour)[:1]
            if hours > 0 and extra:
                vals_list.append(line._hotel_folio_line_vals(extra, day, line.booking_id._hotel_service_price(extra), hours))
        return vals_list
