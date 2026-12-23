"""The stay a website guest is looking for: parsed from the URL, checked, priced and turned into a booking."""
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from odoo import Command, fields
from odoo.addons.hotel_base.tools import sky
from odoo.addons.hotel_website.models.hotel_booking import ADDONS, HOLD_MINUTES, MAX_NIGHTS, arrival_moment
from odoo.tools import format_amount, format_date

MAX_DAYS_AHEAD = 540
DAYUSE_STARTS = range(6, 23)
EXTRA_BEDS_MAX = 2


def _int(value, default=0, low=0, high=99):
    try:
        return min(max(int(value), low), high)
    except (TypeError, ValueError):
        return default


def _day(value):
    try:
        return date.fromisoformat(value or '')
    except ValueError:
        return None


class Stay:
    """``error`` is the message to show when the request cannot be searched. ``own_hold``: the unpaid booking of a guest who
    comes back to change something; its rooms count as free, because the next attempt replaces it."""

    def __init__(self, env, params, own_hold=None):
        env = env(su=True)
        self.env = env = env(context={**env.context, 'tz': env.company.partner_id.tz or env.user.tz or 'UTC'})
        self.today = fields.Date.context_today(env['hotel.booking'])
        self.kind = 'day_use' if params.get('kind') == 'day_use' else 'night'
        self.adults = _int(params.get('adults'), 2, 1, 12)
        self.children = _int(params.get('children'), 0, 0, 12)
        self.code = (params.get('code') or '').strip()[:40]
        self.error = None
        self.own_lines = own_hold.line_ids.ids if own_hold else []
        # A signed-in guest sees their loyalty tier and the member rate it unlocks.
        self.member = env['res.partner'] if env.user._is_public() else env.user.partner_id.sudo()
        self.tier = self.member.hotel_tier_id
        company, Line, _ = env.company, env['hotel.booking.line'], env._
        if self.kind == 'night':
            self.arrival = _day(params.get('check_in')) or self.today + timedelta(days=1)
            self.departure = _day(params.get('check_out')) or self.arrival + timedelta(days=1)
            self.nights = (self.departure - self.arrival).days
            self.start_hour = self.hours = 0
            if self.nights < 1:
                self.error = _("Check-out must be after check-in.")
            elif self.nights > MAX_NIGHTS:
                self.error = _("You can book up to %s nights online. For a longer stay, please contact us.", MAX_NIGHTS)
            start, end = (self.arrival, company.hotel_checkin_time), (self.departure, company.hotel_checkout_time)
        else:
            self.arrival = self.departure = _day(params.get('date')) or self.today + timedelta(days=1)
            self.nights = 0
            self.start_hour = _int(params.get('start'), 10, DAYUSE_STARTS[0], DAYUSE_STARTS[-1])
            self.hours = _int(params.get('hours'), 6, 1, 24)
            start, end = (self.arrival, self.start_hour), (self.arrival, self.start_hour + self.hours)
        self.check_in, self.check_out = Line._hotel_datetime(*start), Line._hotel_datetime(*end)
        if self.arrival < self.today or (self.kind == 'day_use' and self.check_in < fields.Datetime.now()):
            self.error = _("That date or time has already passed. Please choose a later one.")
        elif (self.arrival - self.today).days > MAX_DAYS_AHEAD:
            self.error = _("We take bookings up to 18 months ahead. Please choose an earlier date.")

    # -- presentation ---------------------------------------------------
    @property
    def params(self):
        values = {'adults': self.adults, 'children': self.children}
        if self.kind == 'night':
            values.update(check_in=self.arrival.isoformat(), check_out=self.departure.isoformat())
        else:
            values.update(kind='day_use', date=self.arrival.isoformat(), start=self.start_hour, hours=self.hours)
        return {**values, 'code': self.code} if self.code else values

    def url(self, path, **extra):
        return f"{path}?{urlencode({**self.params, **{key: value for key, value in extra.items() if value}})}"

    def _date(self, day):
        return format_date(self.env, day, date_format='EEE d MMM y')

    @property
    def dates_label(self):
        if self.kind == 'night':
            return self.env._("%(arrival)s to %(departure)s", arrival=self._date(self.arrival), departure=self._date(self.departure))
        start = datetime.combine(self.arrival, datetime.min.time()) + timedelta(hours=self.start_hour)
        return self.env._("%(day)s, %(start)s to %(end)s", day=self._date(self.arrival), start=f"{start:%H:%M}",
                          end=f"{start + timedelta(hours=self.hours):%H:%M}")

    @property
    def length_label(self):
        _ = self.env._
        if self.kind == 'day_use':
            return _("%s hours", self.hours)
        return _("1 night") if self.nights == 1 else _("%s nights", self.nights)

    @property
    def guests_label(self):
        _ = self.env._
        label = _("1 adult") if self.adults == 1 else _("%s adults", self.adults)
        if self.children:
            label += ", " + (_("1 child") if self.children == 1 else _("%s children", self.children))
        return label

    def money(self, amount, exact=False):
        """Whole amounts lose their decimals ($180), unless they are part of a bill."""
        currency = self.env.company.currency_id
        text = format_amount(self.env, amount, currency).replace('\N{NO-BREAK SPACE}', '')
        if exact or currency.round(amount) % 1 or not currency.decimal_places:
            return text
        return re.sub(r'(?<=\d)\D0{%d}(?!\d)' % currency.decimal_places, '', text)

    def story(self, moments=()):
        """The real sky of the stay for the ribbon, with check-in, check-out and ``moments`` pinned on it. Dates that cannot be
        searched show the sky of tomorrow."""
        stay, _ = Stay(self.env, {}) if self.error else self, self.env._
        ends = [{'at': stay.check_in, 'key': 'arrival', 'icon': 'fa-key', 'label': _("Check-in"), 'detail': ''},
                *moments, {'at': stay.check_out, 'key': 'departure', 'icon': 'fa-sign-out', 'label': _("Check-out"), 'detail': ''}]
        return sky.story(self.env, self.env.company, stay.check_in, stay.check_out, ends)

    # -- offers ---------------------------------------------------------
    def dayuse_product(self, room_type):
        slabs, _extra = room_type._hotel_dayuse_slabs()
        return slabs.filtered(lambda slab: sum(
            slab.product_template_attribute_value_ids.product_attribute_value_id.mapped('hotel_duration_hours')) == self.hours)[:1]

    @property
    def member_rate(self):
        return self.tier.pricelist_id.filtered('hotel_is_rate_plan')

    def rates(self):
        rates = self.env['product.pricelist']._hotel_website_rates(self.code) | self.member_rate
        if self.kind == 'day_use':  # one price per duration: the promo rate, the member rate or the first refundable one
            promo = self.env['product.pricelist']._hotel_promo_rate(self.code)
            return promo or self.member_rate or rates.filtered(lambda rate: rate._hotel_is_refundable())[:1] or rates[:1]
        return rates

    def rate_info(self, rate):
        _ = self.env._
        policy = rate.hotel_cancel_policy_id or self.env.company.hotel_cancel_policy_id
        breakfast = bool(rate.hotel_included_product_ids)
        refundable = rate._hotel_is_refundable()
        if refundable:
            free_until = self.arrival - timedelta(days=policy.free_cancel_days)
            charge = {
                'nights': _("the first night is charged") if policy.penalty_value == 1
                else _("%s nights are charged", f"{policy.penalty_value:g}"),
                'percent': _("%s%% of the stay is charged", f"{policy.penalty_value:g}"),
            }.get(policy.penalty_type, _("there is no charge"))
            if self.kind == 'day_use' and policy.penalty_type == 'nights':
                charge = _("the full price is charged")
            terms = _("Free cancellation until %(day)s. After that, %(charge)s.", day=self._date(free_until), charge=charge) \
                if free_until >= self.today else _("Free cancellation has ended for these dates. If you cancel, %s.", charge)
        else:
            terms = _("Non-refundable. The full stay is charged.")
        return {
            'id': rate.id, 'name': rate._hotel_guest_name(), 'breakfast': breakfast,
            'refundable': refundable, 'terms': terms, 'member': rate == self.member_rate,
        }

    def offers(self, room_types=None, partner=None):
        """Every room type with whether it fits, how many rooms are free, the stay rule it breaks and its price per rate,
        before tax and with the taxes the folio will charge ``partner``."""
        partner = partner or self.env['res.partner']
        room_types = room_types.with_env(self.env) if room_types else self.env['hotel.room.type'].search([])
        free = room_types._get_availability(self.check_in, self.check_out, self.own_lines) if not self.error else {}
        rates, result = self.rates(), []
        Rule = self.env['hotel.stay.rule']
        for room_type in room_types:
            product = self.dayuse_product(room_type) if self.kind == 'day_use' else None
            sellable = self.kind == 'night' or bool(product)
            prices = []
            for rate in rates if sellable and not self.error else ():
                total = room_type._hotel_quote(self.check_in, self.check_out, rate, self.kind, product, self.own_lines)['total']
                nights = self.nights or 1
                prices.append({**self.rate_info(rate), 'total': total, 'per_night': total / nights,
                               'taxed': (product or room_type.product_id)._hotel_taxed(total / nights, nights, partner)})
            result.append({
                'room_type': room_type, 'sellable': sellable, 'fits': room_type._website_fits(self.adults, self.children),
                'free': max(free.get(room_type.id, 0), 0), 'rates': prices,
                'rule': " ".join(Rule._hotel_errors(room_type, self.arrival, self.departure))
                if self.kind == 'night' and not self.error else '',
            })
        return result

    def bookable(self, offer):
        return bool(offer['sellable'] and offer['fits'] and offer['free'] and offer['rates'] and not offer['rule'])

    def floor_plan(self, offers):
        """Floors, bottom first, with their rooms for the room picker. A room is free or not: never who has it or why."""
        env = self.env
        types = {offer['room_type'].id: offer for offer in offers}
        busy = set() if self.error else env['hotel.room']._get_busy_room_ids(self.check_in, self.check_out)
        rooms = env['hotel.room'].search_fetch(
            [('room_type_id', 'in', list(types)), ('company_id', '=', env.company.id)], ['name', 'floor_id', 'room_type_id'])
        by_floor = {}
        for room in rooms:
            by_floor.setdefault(room.floor_id.id, []).append({
                'id': room.id, 'number': room.name, 'type': room.room_type_id.id,
                'free': room.id not in busy and self.bookable(types[room.room_type_id.id])})
        floors = env['hotel.floor'].search_fetch([('company_id', '=', env.company.id)], ['name', 'block'])
        result = [{'id': floor.id, 'name': floor.name, 'block': floor.block or '', 'rooms': by_floor.get(floor.id, [])}
                  for floor in floors]
        if by_floor.get(False):  # rooms nobody put on a floor
            result.append({'id': 0, 'name': env._("All rooms"), 'block': '', 'rooms': by_floor[False]})
        return result


class Selection:
    """A stay in one room type at one rate, with extras."""

    def __init__(self, stay, params):
        env = stay.env
        self.stay = stay
        self.room_type = env['hotel.room.type'].browse(_int(params.get('room'), 0, 0, 10**9)).exists()
        rates = stay.rates()
        rate_id = _int(params.get('rate'), 0, 0, 10**9)
        self.rate = rates.filtered(lambda rate: rate.id == rate_id) or rates[:1]
        self.dayuse_product = stay.dayuse_product(self.room_type) if stay.kind == 'day_use' and self.room_type else None
        self.valid = bool(
            self.room_type and self.rate and not stay.error and self.room_type._website_fits(stay.adults, stay.children)
            and (stay.kind == 'night' or self.dayuse_product)
            and not (stay.kind == 'night' and env['hotel.stay.rule']._hotel_errors(self.room_type, stay.arrival, stay.departure)))
        self.unit, self.taken = self._pick(params.get('unit'))
        self.included = self.rate.hotel_included_product_ids if stay.kind == 'night' else env['product.product']
        self.addons = env['product.product'].search(ADDONS)
        if stay.kind == 'day_use':
            self.addons = self.addons.filtered(lambda product: product.hotel_charge_per == 'once')
        self.chosen = {
            product: _int(params.get(f'extra_{product.id}'), 0, 0, self.max_qty(product))
            for product in self.addons - self.included}

    def _pick(self, value):
        """(the room the guest picked, name of the room taken meanwhile). Only a free room of this room type counts;
        when it is gone, the nearest free one of the same type is suggested, and anything else is ignored."""
        Room = self.stay.env['hotel.room']
        room = Room.browse(_int(value, 0, 0, 10**9)).exists()
        if not (self.valid and room.active and room.room_type_id == self.room_type and room.company_id == self.stay.env.company):
            return Room, ''
        free = Room._get_available_rooms(self.room_type, self.stay.check_in, self.stay.check_out, self.stay.own_lines)
        if room in free:
            return room, ''
        return free.sorted(lambda other: (other.floor_id != room.floor_id, other.sequence, other.name))[:1], room.name

    @staticmethod
    def max_qty(product):
        return EXTRA_BEDS_MAX if product.hotel_charge_per == 'night' else 1

    @property
    def base_params(self):
        return {'room': self.room_type.id, 'rate': self.rate.id, **({'unit': self.unit.id} if self.unit else {})}

    @property
    def params(self):
        return {**self.base_params, **{f'extra_{product.id}': qty for product, qty in self.chosen.items() if qty}}

    def url(self, path, **extra):
        return self.stay.url(path, **{**self.params, **extra})

    def available(self):
        free = self.room_type._get_availability(self.stay.check_in, self.stay.check_out, self.stay.own_lines)
        return free[self.room_type.id] > 0

    def addon_info(self, product):
        """Price and quantity of one extra for this stay."""
        guests = self.stay.adults + self.stay.children
        nights = self.stay.nights or 1
        price = self.rate._get_product_price(product, 1.0)
        units = product._hotel_service_qty(nights, guests)
        _ = self.stay.env._
        unit_label = {'guest_night': _("per guest per night"), 'night': _("per night")}.get(product.hotel_charge_per, _("once"))
        detail = {
            'guest_night': f"{_('1 guest') if guests == 1 else _('%s guests', guests)} × {self.stay.length_label}",
            'night': self.stay.length_label,
        }.get(product.hotel_charge_per, '')
        return {'product': product, 'price': price, 'units': units, 'unit_label': unit_label, 'detail': detail,
                'included': product in self.included, 'qty': self.chosen.get(product, 0), 'max': self.max_qty(product)}

    def moments(self, arrival_time=''):
        """What is chosen so far, each at its moment of the stay (see Stay.story)."""
        stay = self.stay
        services = self.included | self.addons.filtered(self.chosen.get)
        return [moment for product in services for moment in product._hotel_moments(stay.check_in, stay.check_out)] \
            + arrival_moment(stay.env, stay.check_in, arrival_time)

    def quote(self, partner=None):
        """Lines and totals of the stay; taxes are those the folio will charge ``partner``."""
        stay, env = self.stay, self.stay.env
        partner = partner or env['res.partner']
        quote = self.room_type._hotel_quote(stay.check_in, stay.check_out, self.rate, stay.kind, self.dayuse_product, stay.own_lines)
        room_product = self.dayuse_product or self.room_type.product_id
        quantity = stay.nights or 1
        lines = [{'label': self.room_type.name, 'detail': stay.length_label, 'amount': quote['total']}]
        total = room_product._hotel_taxed(quote['total'] / quantity, quantity, partner)
        subtotal = quote['total']
        addons = []
        for product in self.included:
            lines.append({'label': product.name, 'detail': env._("Included in your rate"), 'amount': 0.0, 'included': True})
        for product, qty in self.chosen.items():
            if not qty:
                continue
            info = self.addon_info(product)
            units = info['units'] * qty
            addons.append([product.id, units, info['price']])
            amount = info['price'] * units
            detail = " × ".join(filter(None, [str(qty) if qty > 1 else '', info['detail']]))
            lines.append({'label': product.name, 'detail': detail, 'amount': amount})
            subtotal += amount
            total += product._hotel_taxed(info['price'], units, partner)
        return {
            'lines': lines, 'subtotal': subtotal, 'tax': total - subtotal, 'total': total, 'addons': addons,
        }

    def create_booking(self, partner, guest):
        """A held booking; raises ValidationError when the last room was just sold."""
        stay, env = self.stay, self.stay.env
        # Two guests booking the last room at once: the second transaction is retried and sees the first booking.
        env.cr.execute('UPDATE hotel_room_type SET write_date = write_date WHERE id = %s', [self.room_type.id])
        beds = sum(qty for product, qty in self.chosen.items() if product.hotel_charge_per == 'night')
        return env['hotel.booking'].create({
            'partner_id': partner.id,
            'user_id': False,
            'source': 'website',
            'pricelist_id': self.rate.id,
            'hold_expiry': fields.Datetime.now() + timedelta(minutes=HOLD_MINUTES),
            'special_requests': guest.get('requests'),
            'arrival_time': guest.get('arrival_time'),
            'website_addons': self.quote(partner)['addons'],
            'line_ids': [Command.create({
                'partner_id': partner.id, 'room_type_id': self.room_type.id, 'stay_type': stay.kind,
                'check_in': stay.check_in, 'check_out': stay.check_out,
                'dayuse_product_id': self.dayuse_product.id if self.dayuse_product else False, 'room_id': self.unit.id,
                'adults': stay.adults, 'children': stay.children, 'extra_beds': beds,
            })],
        })
