import json
from datetime import datetime, time, timedelta
from functools import wraps

from odoo import Command, api, fields, models
from odoo.addons.bus.models.bus import channel_with_db, json_dump
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import format_date, format_datetime

from ..tools import sky

ACTIVE_STATES = ('draft', 'confirmed', 'checked_in')
SOLD_STATES = ('confirmed', 'checked_in', 'checked_out')
FORECAST_DAYS = 14
WEEKEND_DAYS = {'fri_sat': [5, 6], 'sat_sun': [6, 7], 'fri_sun': [5, 6, 7]}  # ISO weekdays of weekend nights
TONES = ('danger', 'warning', 'info')  # of what waits for the staff, most urgent first
# Kinds of waiting items (the start of their key) where a guest stands or sits and waits: before all paperwork, however late that is
GUEST_WAITS = ('request', 'room', 'clean', 'late')


def one_hotel(method):
    """A work screen shows one hotel, the current one, also when the company switcher has several active."""
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        return method(self.with_context(allowed_company_ids=self.env.company.ids), *args, **kwargs)
    return wrapper


class HotelFrontdesk(models.AbstractModel):
    """JSON API behind the front-desk client actions (dashboard, tape chart, walk-in, manager dashboard)."""
    _name = 'hotel.frontdesk'
    _description = 'Hotel Front Desk API'

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _today_bounds(self):
        """Today, and its first and last instant in the user's timezone."""
        today = self.env.company._hotel_today()
        midnight = self.env['hotel.booking.line']._hotel_datetime
        return today, midnight(today, 0), midnight(today + timedelta(days=1), 0)

    def _ui_call(self, func):
        """Run ``func`` in a savepoint; return its result, or ``{'error': message}`` on a user error."""
        try:
            with self.env.cr.savepoint():
                return func() or {}
        except UserError as error:
            return {'error': error.args[0]}

    def _selection(self, model, field):
        return self.env[model]._fields[field]._description_selection(self.env)

    def _rate_plans(self):
        Pricelist, company = self.env['product.pricelist'], self.env.company
        # a plan shared by all companies in another currency belongs to a hotel elsewhere
        ours = ['|', ('company_id', '=', company.id), ('currency_id', '=', company.currency_id.id)]
        return Pricelist.search(ours + [('hotel_is_rate_plan', '=', True)]) or Pricelist.search(ours)

    @api.model
    def _hotel_live(self, kind, title, text='', record=None, room=None, booking=None, tone='info', group='hotel_base.group_hotel_receptionist',
                    quiet=False):
        """Tell the screens of the staff in ``group`` what just happened (static/src/live/hotel_live.js shows it at once).
        ``tone``: info, success, warning or danger. ``quiet``: a colleague did it, so the screens move but show no message."""
        source = booking or record or room
        company = source and source.company_id or self.env.company
        self.env.ref(group).sudo()._bus_send('hotel.live', {
            'kind': kind, 'title': title, 'text': text, 'tone': tone, 'quiet': quiet, 'company_id': company.id,
            'res_model': record._name if record else False, 'res_id': record.id if record else False,
            'room_id': room.id if room else False, 'room': room.name if room else '',
            'booking_id': booking.id if booking else False, 'lantern': booking._hotel_lantern()['url'] if booking else False,
        })

    # ------------------------------------------------------------------
    # D1 Front-desk dashboard
    # ------------------------------------------------------------------
    @api.model
    @one_hotel
    def get_dashboard_data(self):
        """The house right now: every room with its guests, today's work lists and the headline figures."""
        today, start, end = self._today_bounds()
        Booking = self.env['hotel.booking']
        hotel = [('company_id', 'in', self.env.companies.ids)]
        arrivals = Booking.search(
            hotel + [('state', '=', 'confirmed'), ('check_in', '<', end), ('check_out', '>', start)], order='check_in, id')
        in_house = Booking.search(hotel + [('state', '=', 'checked_in')], order='check_out, id')
        departures = in_house.filtered(lambda booking: booking.check_out < end)
        rooms = self.env['hotel.room'].search(hotel)
        movements = self._movements(today)
        shift = self.env['hotel.shift']._hotel_current()
        return {
            'house': self._house_figures(),
            'kpis': self._dashboard_kpis(arrivals, departures, in_house, rooms, movements),
            'bookings': {booking.id: self._booking_row(booking) for booking in arrivals | in_house},
            'lists': {'arrivals': arrivals.ids, 'departures': departures.ids, 'in_house': in_house.ids},
            'floors': self._floor_plan(rooms, in_house | arrivals),
            'room_types': self._types_tonight(rooms),
            'hours': movements[today],
            'attention': self._attention(),
            'events': self._events_today(),
            'handover': " ".join(filter(None, [self._handover(arrivals, departures, rooms), self.env['hotel.shift']._hotel_note()])),
            'shift': {'id': shift.id, 'cashier': shift.user_id.name, 'cash': shift.expected_cash} if shift else False,
            'labels': {
                'occupancy': self._selection('hotel.room', 'occupancy_state'),
                'housekeeping': self._selection('hotel.room', 'housekeeping_state'),
            },
        }

    def _booking_row(self, booking):
        to_string = fields.Datetime.to_string
        return {
            'id': booking.id,
            'name': booking.name,
            'lantern': booking.guest_lantern,
            'state': booking.state,
            'partner_id': booking.partner_id.id,
            'guest': booking.partner_id.display_name,
            'phone': booking.partner_id.phone or '',
            'vip': booking.partner_id.hotel_is_vip,
            'tier': booking.partner_id.hotel_tier_id.name or '',
            'benefits': booking.partner_id.hotel_tier_benefits or '',
            'id_missing': not booking.partner_id.hotel_id_number,
            'online_checkin': bool(booking.online_checkin_date),
            'arrival_time': booking.arrival_time or '',
            'source': dict(self._selection('hotel.booking', 'source'))[booking.source],
            'requests': booking.special_requests or '',
            'check_in': to_string(booking.check_in),
            'check_out': to_string(booking.check_out),
            'adults': booking.adults,
            'children': booking.children,
            'amount_paid': booking.amount_paid,
            'amount_due': booking.amount_guest_due,  # the guest's own share: a company pays its part by invoice
            'bill_to': booking.bill_to_partner_id.display_name or '',
            'amount_to_pay': booking._hotel_amount_to_pay(),
            'lines': [{
                'id': line.id, 'room_id': line.room_id.id, 'room': line.room_id.name or '',
                'room_type': line.room_type_id.name, 'guest': line.partner_id.display_name or '',
            } for line in booking.line_ids],
        }

    def _attention(self):
        """What waits for the staff, most urgent first. Every model with ``_hotel_attention()`` that the user may read adds
        its own: [{'key', 'tone', 'icon', 'title', 'text', 'due', 'room_id', 'booking_id', 'res_model', 'res_id'}], and the
        one step that settles it, if there is one: 'action': {'method', 'label', 'done': what is said after it}.
        Each gets the 'group' it is listed under."""
        _ = self.env._
        groups = {
            'request': _("Guests are asking"), 'room': _("Rooms for arrivals"), 'clean': _("Rooms for arrivals"),
            'late': _("Should have left"), 'voucher': _("Gift vouchers"), 'foreign_guest': self.env.company.hotel_register_name,
        }
        items = []
        for name, model in self.env.registry.items():
            if hasattr(model, '_hotel_attention') and self.env[name].has_access('read'):
                for item in self.env[name]._hotel_attention():
                    kind = item['key'].split('-')[0]
                    items.append({
                        **item, 'group': groups.get(kind) or self.env['ir.model']._get(name).name,
                        'rank': GUEST_WAITS.index(kind) if kind in GUEST_WAITS else len(GUEST_WAITS),
                        'due': item['due'] and fields.Datetime.to_string(fields.Datetime.to_datetime(item['due'])),
                        'lantern': item['booking_id'] and self.env['hotel.booking'].browse(item['booking_id']).guest_lantern,
                    })
        return sorted(items, key=lambda item: (
            item['rank'] == len(GUEST_WAITS), TONES.index(item['tone']), item['rank'], item['due'] or '9'))

    def _events_today(self):
        """Today's live events for the groups of this user, newest first; the bus keeps them for a day."""
        _today, start, _end = self._today_bounds()
        groups = self.env.user.all_group_ids
        # sudo: only the hotel's own events, sent to a group this user belongs to
        messages = self.env['bus.bus'].sudo().search([
            ('channel', 'in', [json_dump(channel_with_db(self.env.cr.dbname, group)) for group in groups]),
            ('message', '=like', '{"type":"hotel.live"%'), ('create_date', '>=', start)], order='id desc', limit=40)
        events = [{**json.loads(message.message)['payload'], 'id': message.id, 'at': fields.Datetime.to_string(message.create_date)}
                  for message in messages]
        # A room free to clean is for the housekeepers: here its check-out is listed already
        return [event for event in events if event['company_id'] in self.env.companies.ids and event['kind'] != 'housekeeping']

    def _handover(self, arrivals, departures, rooms):
        """The day in a sentence for whoever takes over the desk: today until the evening, then the night and tomorrow."""
        _ = self.env._
        _today, _start, end = self._today_bounds()

        def count(number, one, many):
            return one if number == 1 else many

        def movements(arriving, leaving):
            return _("%(arrivals)s and %(departures)s",
                     arrivals=count(arriving, _("1 arrival"), _("%s arrivals", arriving)),
                     departures=count(leaving, _("1 departure"), _("%s departures", leaving)))
        dirty = rooms.filtered(lambda room: room.housekeeping_state == 'dirty')
        needed = len(dirty.filtered(lambda room: room.occupancy_state == 'arriving'))
        if self.env.company._hotel_clock(fields.Datetime.now()).hour < 17:
            return " ".join(filter(None, [
                _("Still to come today: %s.", movements(len(arrivals), len(departures))),
                dirty and count(len(dirty), _("1 room to clean."), _("%s rooms to clean.", len(dirty))),
                needed and count(needed, _("1 of them is needed today."), _("%s of them are needed today.", needed))]))
        Booking = self.env['hotel.booking']
        tomorrow = [('>=', end), ('<', end + timedelta(days=1))]
        coming = Booking.search_count([('state', '=', 'confirmed'), *(('check_in', *limit) for limit in tomorrow)])
        leaving = Booking.search_count([('state', 'in', ('confirmed', 'checked_in')), *(('check_out', *limit) for limit in tomorrow)])
        return " ".join([
            _("Tonight still: %s.", movements(len(arrivals), len(departures))) if arrivals or departures
            else _("Everybody expected today is in."),
            _("Tomorrow: %s.", movements(coming, leaving))])

    @api.model
    @one_hotel
    def find_stays(self, text):
        """Stays and rooms for the command bar (Ctrl+K), by room number, guest, phone or booking reference: guests in the
        house first, then the next to arrive, then the last who left."""
        words = text.split()
        if not words:
            return {'bookings': [], 'rooms': []}
        rooms = self.env['hotel.room'].search([('name', 'in', words)], limit=3)
        numbers = set(rooms.mapped('name'))

        def meaning(word):
            """The number of a room is that room, never digits of a phone or reference: a step must not reach another guest."""
            if word in numbers:
                return Domain('line_ids.room_id.name', '=', word)
            found = Domain('partner_id.name', 'ilike', word) | Domain('name', 'ilike', word)
            return found | Domain('partner_id.phone', 'ilike', word) if len(word) > 4 else found

        bookings = self.env['hotel.booking'].search(Domain.AND([
            [('state', 'not in', ('cancelled', 'no_show'))],
            *map(meaning, words)]), order='check_in desc', limit=60)
        now = fields.Datetime.now()
        rank = {'checked_in': 0, 'confirmed': 1, 'draft': 2, 'checked_out': 3}
        bookings = bookings.sorted(lambda booking: (rank[booking.state], abs((booking.check_in or now) - now)))[:5]
        return {
            'bookings': [self._booking_row(booking) for booking in bookings],
            'rooms': [{'id': room.id, 'name': room.name, 'type': room.room_type_id.name, 'occupancy': room.occupancy_state,
                       'housekeeping': room.housekeeping_state}
                      for room in rooms],
        }

    def _floor_plan(self, rooms, bookings):
        """Floors from the bottom up, each with its rooms; rooms without a floor come last."""
        _ = self.env._
        stays = {}  # room id -> booking ids, in-house guests before today's arrivals
        for booking in bookings:
            for room in booking.line_ids.room_id:
                stays.setdefault(room.id, []).append(booking.id)
        facts = self._room_facts(rooms)
        floors = self.env['hotel.floor'].search([('company_id', 'in', self.env.companies.ids)])
        plan = [{'id': floor.id, 'name': floor.name, 'block': floor.block or '',
                 'rooms': rooms.filtered(lambda room: room.floor_id == floor)} for floor in floors]
        if homeless := rooms.filtered(lambda room: room.floor_id not in floors):
            plan.append({'id': False, 'name': _("No floor"), 'block': '', 'rooms': homeless})
        if plan and not plan[0]['rooms']:
            plan[0]['spaces'] = self._ground_spaces(floors[0])
        for floor in plan:
            floor['rooms'] = [{
                'id': room.id, 'name': room.name, 'type_id': room.room_type_id.id,
                'occupancy': room.occupancy_state, 'housekeeping': room.housekeeping_state,
                'stays': stays.get(room.id, []), 'facts': facts.get(room.id, []),
            } for room in floor['rooms']]
        return plan

    def _ground_spaces(self, floor):
        """What a ground floor without rooms holds (hotel_pos adds the live restaurant and bar)."""
        return [{'name': name.strip(), 'detail': '', 'url': False}
                for name in (floor.block or '').split(',') if name.strip()]

    def _outlet_menus(self, company):
        """[{'name', 'categories'}]: what the restaurant and the bar serve, for the website. Extension point: hotel_pos reads it from the tills."""
        return []

    def _room_facts(self, rooms):
        """{room id: [{'icon', 'text'}]}: what the desk should know about a room besides its guest.
        Extension point: hotel_housekeeping adds the cleaning task."""
        _ = self.env._
        _today, _start, end = self._today_bounds()
        now = fields.Datetime.now()
        facts = {}

        def add(room, icon, text):
            facts.setdefault(room.id, []).append({'icon': icon, 'text': text})
        reasons = dict(self._selection('hotel.room.block', 'reason'))
        for block in self.env['hotel.room']._search_overlapping_blocks(now, now + timedelta(seconds=1)):
            add(block.room_id, 'fa-wrench', _(
                "%(reason)s until %(date)s", reason=block.note or reasons[block.reason],
                date=format_date(self.env, block.date_to.date())))
        for room, check_in in self.env['hotel.booking.line']._read_group(
                [('room_id', 'in', rooms.ids), ('state', 'in', ('draft', 'confirmed')), ('check_in', '>=', end)],
                ['room_id'], ['check_in:min']):
            add(room, 'fa-calendar', _("Next arrival %(date)s", date=format_datetime(self.env, check_in, dt_format='EEE d MMM')))
        for room in rooms.filtered('note'):
            add(room, 'fa-sticky-note-o', room.note)
        return facts

    def _types_tonight(self, rooms):
        """Per room type: what can still be sold tonight, how much of it is ready, and at which price."""
        line = self.env['hotel.booking.line']
        now = fields.Datetime.now()
        tomorrow = line._hotel_datetime(
            self.env.company._hotel_today() + timedelta(days=1), self.env.company.hotel_checkout_time)
        room_types = self.env['hotel.room.type'].search([])
        free = room_types._get_availability(now, tomorrow)
        rate_plan = self._rate_plans()[:1]
        result = []
        for room_type in room_types:
            ready = rooms.filtered(lambda room: room.room_type_id == room_type and room.occupancy_state == 'vacant'
                                   and room.housekeeping_state in ('clean', 'inspected'))
            count = max(free[room_type.id], 0)
            result.append({
                'id': room_type.id, 'name': room_type.name, 'code': room_type.code or room_type.name[:3].upper(),
                'free': count, 'ready': min(len(ready), count),
                'price': room_type.product_id._hotel_taxed(
                    room_type._hotel_quote(now, tomorrow, rate_plan)['total'], 1, self.env['res.partner']),
            })
        return result

    def _movements(self, today):
        """{day: [{'hour', 'arrivals', 'departures'}]} (booking ids) for yesterday and today."""
        yesterday = today - timedelta(days=1)
        midnight = self.env['hotel.booking.line']._hotel_datetime
        start, end = midnight(yesterday, 0), midnight(today + timedelta(days=1), 0)
        result = {day: [{'hour': hour, 'arrivals': [], 'departures': []} for hour in range(24)]
                  for day in (yesterday, today)}
        for key, field, states in (('arrivals', 'check_in', SOLD_STATES),
                                   ('departures', 'check_out', ('checked_in', 'checked_out'))):
            for booking in self.env['hotel.booking'].search([
                    ('company_id', 'in', self.env.companies.ids), ('state', 'in', states),
                    (field, '>=', start), (field, '<', end)]):
                moment = self.env.company._hotel_clock(booking[field])
                result[moment.date()][moment.hour][key].append(booking.id)
        return result

    def _dashboard_kpis(self, arrivals, departures, in_house, rooms, movements):
        """Figures that filter the building (``room_ids``) or open their records (``model``, ``ids``)."""
        _ = self.env._
        today_hours, yesterday_hours = movements[max(movements)], movements[min(movements)]

        def planned(hours, key):
            return sum(len(hour[key]) for hour in hours)

        def trend(key):
            return {'value': planned(today_hours, key) - planned(yesterday_hours, key), 'label': _("vs yesterday")}

        def kpi(key, label, icon, tone, records, hint='', value=None, **extra):
            return {
                'key': key, 'label': label, 'icon': icon, 'tone': tone, 'hint': hint,
                'value': len(records) if value is None else value,
                'room_ids': (records if records._name == 'hotel.room' else records.line_ids.room_id).ids,
                'model': records._name, 'ids': records.ids, **extra,
            }

        def progress(key, waiting, field, text):
            if overdue := len(waiting.filtered(lambda booking: booking[field] < fields.Datetime.now())):
                return _("%s overdue", overdue)
            total = planned(today_hours, key)
            return text % {'done': max(total - len(waiting), 0), 'total': total}
        ready = rooms.filtered(lambda room: room.occupancy_state in ('vacant', 'arriving')
                               and room.housekeeping_state in ('clean', 'inspected'))
        dirty = rooms.filtered(lambda room: room.housekeeping_state == 'dirty')
        needed = dirty.filtered(lambda room: room.occupancy_state == 'arriving')
        out_of_order = rooms.filtered(lambda room: room.occupancy_state == 'out_of_order')
        # guests only: what a company pays is collected by its invoice, not at the desk
        owing = in_house.filtered(lambda booking: booking.currency_id.compare_amounts(booking.amount_guest_due, 0) > 0)
        overbooked = self.env['hotel.channel.reservation'].search([('state', '=', 'overbooked')])
        return [
            kpi('arrivals', _("To arrive"), 'fa-sign-in', 'arriving', arrivals, trend=trend('arrivals'),
                hint=progress('arrivals', arrivals, 'check_in', _("%(done)s of %(total)s in"))),
            kpi('departures', _("To leave"), 'fa-sign-out', 'departing', departures, trend=trend('departures'),
                hint=progress('departures', departures, 'check_out', _("%(done)s of %(total)s out"))),
            kpi('in_house', _("In house"), 'fa-bed', 'occupied', in_house,
                hint=_("%s guests", sum(booking.adults + booking.children for booking in in_house))),
            kpi('ready', _("Ready rooms"), 'fa-check-circle', 'vacant', ready, hint=_("clean and free")),
            kpi('dirty', _("To clean"), 'fa-paint-brush', 'dirty', dirty,
                hint=_("%s needed today", len(needed)) if needed else ''),
            kpi('out_of_order', _("Out of order"), 'fa-wrench', 'out_of_order', out_of_order),
            kpi('balance', _("To collect"), 'fa-money', 'tentative', owing,
                value=sum(owing.mapped('amount_guest_due')), format='monetary', hint=_("%s guests", len(owing))),
        ] + ([kpi('overbooked', _("Overbooked"), 'fa-exclamation-triangle', 'no_show', overbooked,
                  hint=_("site reservations without a room"))] if overbooked else [])

    # ------------------------------------------------------------------
    # Figures shared by the front-desk and the manager dashboard
    # ------------------------------------------------------------------
    def _house_figures(self):
        """The hotel and its night in one line, for the hero of both dashboards. Revenue is for managers only."""
        _ = self.env._
        company = self.env.company
        today, start, end = self._today_bounds()
        Booking = self.env['hotel.booking']
        last_week = today - timedelta(days=7)
        # sudo: the booking analysis belongs to managers, the occupancy of the house does not
        nights = self.sudo()._night_stats(last_week, today)
        tonight, last_night = self._period_figures([nights[today]]), self._period_figures([nights[today - timedelta(days=1)]])
        figures = {
            'hotel': company.name,
            'currency_id': company.currency_id.id,
            'sky': sky.day_sky(self.env, company, today),
            'occupancy': tonight['occupancy'],
            'occupancy_trend': {
                'value': round(tonight['occupancy'] - last_night['occupancy'], 1), 'label': _("vs last night")},
            'sold': tonight['nights'],
            'available': nights[today][2],
            'arrivals': Booking.search_count([
                ('company_id', '=', company.id), ('state', '=', 'confirmed'), ('check_in', '<', end), ('check_out', '>', start)]),
            'departures': Booking.search_count(
                [('company_id', '=', company.id), ('state', '=', 'checked_in'), ('check_out', '<', end)]),
        }
        if self.env.user.has_group('hotel_base.group_hotel_manager'):
            figures.update(
                revenue=tonight['revenue'],
                revenue_trend={'value': self._change(tonight['revenue'], nights[last_week][0]), 'label': _("vs last week")})
        return figures

    def _night_stats(self, first, last):
        """{night: (room revenue, rooms sold, rooms available)} for every night from ``first`` to ``last``."""
        sold = {day: (revenue, nights) for day, revenue, nights in self.env['hotel.booking.report']._read_group(
            [('state', 'in', SOLD_STATES), ('date', '>=', first), ('date', '<=', last)],
            ['date:day'], ['revenue:sum', 'room_nights:sum'])}
        room_count = self.env['hotel.room'].search_count([('company_id', 'in', self.env.companies.ids)])
        blocks = self.env['hotel.room.block'].search([
            ('company_id', 'in', self.env.companies.ids),
            ('date_from', '<=', datetime.combine(last, time.max)), ('date_to', '>', datetime.combine(first, time.min))])
        stats = {}
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            noon = datetime.combine(day, time(12))
            blocked = blocks.filtered(lambda block: block.date_from <= noon < block.date_to).room_id
            stats[day] = (*sold.get(day, (0.0, 0)), room_count - len(blocked))
        return stats

    def _period_figures(self, nights):
        revenue, sold, available = (sum(values) for values in zip(*nights))
        return {
            'revenue': revenue,
            'nights': sold,
            'occupancy': round(100.0 * sold / available, 1) if available else 0.0,
            'adr': revenue / sold if sold else 0.0,
            'revpar': revenue / available if available else 0.0,
        }

    def _change(self, value, reference):
        """Change in percent, or False when there is nothing to compare with."""
        return round(100.0 * (value - reference) / reference, 1) if reference else False

    # ------------------------------------------------------------------
    # C5 Tape chart
    # ------------------------------------------------------------------
    @api.model
    @one_hotel
    def get_tape_chart_data(self, start_date, days, room_type_ids=None, floor_ids=None):
        """Rooms grouped by type, with the booking lines and blocks around [start_date, start_date + days).

        The window is padded by a day on each side so the client can clip bars in the user's timezone.
        """
        start = datetime.combine(fields.Date.to_date(start_date), time.min) - timedelta(days=1)
        end = start + timedelta(days=days + 2)
        domain = [('room_type_id', 'in', room_type_ids)] if room_type_ids else []
        if floor_ids:
            domain.append(('floor_id', 'in', floor_ids))
        rooms = self.env['hotel.room'].search(domain)
        lines = self.env['hotel.booking.line'].search([
            ('state', 'in', ACTIVE_STATES + ('checked_out',)), ('check_in', '<', end), ('check_out', '>', start),
            '|', ('room_id', 'in', rooms.ids),
            '&', ('room_id', '=', False), ('room_type_id', 'in', rooms.room_type_id.ids),
        ])
        blocks = self.env['hotel.room']._search_overlapping_blocks(start, end).filtered(
            lambda block: block.room_id in rooms)
        sources = dict(self._selection('hotel.booking', 'source'))
        reasons = dict(self._selection('hotel.room.block', 'reason'))
        company = self.env.company
        to_string = fields.Datetime.to_string
        return {
            'groups': [{
                'id': room_type.id, 'name': room_type.name,
                'rooms': [{'id': room.id, 'name': room.name, 'floor': room.floor_id.name or '',
                           'housekeeping': room.housekeeping_state}
                          for room in rooms if room.room_type_id == room_type],
            } for room_type in rooms.room_type_id.sorted()],
            'lines': [{
                'id': line.id, 'booking_id': line.booking_id.id, 'booking': line.booking_id.name,
                'room_id': line.room_id.id, 'room': line.room_id.name or '',
                'room_type_id': line.room_type_id.id, 'room_type': line.room_type_id.name,
                'guest': (line.partner_id or line.booking_id.partner_id).display_name,
                'phone': line.booking_id.partner_id.phone or '', 'vip': line.booking_id.partner_id.hotel_is_vip,
                'state': line.state, 'stay_type': line.stay_type,
                'check_in': to_string(line.check_in), 'check_out': to_string(line.check_out),
                'nights': line.nights, 'hours': line.duration_hours,
                'adults': line.adults, 'children': line.children, 'price': line.price_total,
                'source': sources.get(line.booking_id.source, ''), 'group': line.booking_id.group_id.name or '',
            } for line in lines],
            'blocks': [{
                'id': block.id, 'room_id': block.room_id.id, 'reason': reasons[block.reason], 'note': block.note or '',
                'date_from': to_string(block.date_from), 'date_to': to_string(block.date_to),
            } for block in blocks],
            'filters': {
                'room_types': [{'id': rt.id, 'name': rt.name} for rt in self.env['hotel.room.type'].search([])],
                'floors': [{'id': floor.id, 'name': floor.name} for floor in self.env['hotel.floor'].search([])],
            },
            'states': self._selection('hotel.booking', 'state'),
            'checkin_hour': company.hotel_checkin_time,
            'checkout_hour': company.hotel_checkout_time,
            'weekend_days': WEEKEND_DAYS.get(company.hotel_weekend_days, []),
            'currency_id': company.currency_id.id,
        }

    @api.model
    def get_dayuse_timeline(self, date, room_type_ids=None, floor_ids=None):
        """Single-day payload for the hourly (day-use) view of the tape chart."""
        return self.get_tape_chart_data(date, 1, room_type_ids, floor_ids)

    @api.model
    def move_line(self, line_id, room_id, check_in, check_out):
        """Move / extend a booking line from the tape chart. Returns ``{'error': msg}`` instead of raising."""
        _ = self.env._
        line = self.env['hotel.booking.line'].browse(line_id).exists()
        room = self.env['hotel.room'].browse(room_id).exists()
        vals = {'check_in': fields.Datetime.to_datetime(check_in), 'check_out': fields.Datetime.to_datetime(check_out)}
        if not line or (room_id and not room):
            return {'error': _("This booking or room no longer exists. Refresh the chart.")}
        if line.state not in ACTIVE_STATES:
            return {'error': _("Only tentative, confirmed or in-house bookings can be moved.")}
        if line.state == 'checked_in' and vals['check_in'] != line.check_in:
            return {'error': _("The guest is already checked in: only the room and the check-out can change.")}
        if room:
            vals.update(room_id=room.id, room_type_id=room.room_type_id.id)

        def move():
            line.write(vals)
            line._check_availability()
        return self._ui_call(move)

    # ------------------------------------------------------------------
    # D2 Walk-in
    # ------------------------------------------------------------------
    def _dayuse_variant(self, room_type, hours):
        """The room type's day-use variant for a slab of ``hours``."""
        return room_type.dayuse_product_tmpl_id.product_variant_ids.filtered(
            lambda product: any(
                value.hotel_duration_hours == hours and not value.hotel_is_extra_hour
                for value in product.product_template_attribute_value_ids.product_attribute_value_id))[:1]

    @api.model
    @one_hotel
    def get_walkin_options(self, check_in, check_out, stay_type='night', adults=1, children=0,
                           pricelist_id=False, hours=0, partner_id=False):
        """Everything the walk-in screen needs: free rooms per type with a live quote, slabs, add-ons, journals."""
        check_in, check_out = fields.Datetime.to_datetime(check_in), fields.Datetime.to_datetime(check_out)
        nights = (check_out.date() - check_in.date()).days if stay_type == 'night' else 0
        quantity = nights or 1
        partner = self.env['res.partner'].browse(partner_id)
        pricelists = self._rate_plans()
        tier = partner.hotel_tier_id
        pricelist = pricelists.browse(pricelist_id) if pricelist_id else (tier.pricelist_id & pricelists) or pricelists[:1]
        arrival, departure = (self.env.company._hotel_clock(moment).date() for moment in (check_in, check_out))
        Rule = self.env['hotel.stay.rule']
        room_types = self.env['hotel.room.type'].search([])
        free_counts = room_types._get_availability(check_in, check_out)
        busy = self.env['hotel.room']._get_busy_room_ids(check_in, check_out)
        options = []
        for room_type in room_types:
            dayuse_product = self._dayuse_variant(room_type, hours) if stay_type == 'day_use' else False
            if stay_type == 'day_use' and not dayuse_product:
                continue
            rooms = room_type.room_ids.filtered(  # a guest who should have left is still in the room
                lambda room: room.id not in busy and room.occupancy_state not in ('occupied', 'departing')
            ) if free_counts[room_type.id] > 0 else []
            quote = room_type._hotel_quote(check_in, check_out, pricelist, stay_type, dayuse_product)
            options.append({
                'id': room_type.id, 'name': room_type.name, 'has_image': bool(room_type.image_128),
                'max_adults': room_type.max_adults, 'max_children': room_type.max_children,
                'fits': adults <= room_type.max_adults and children <= room_type.max_children,
                'quote': quote['total'],
                'quote_taxed': (dayuse_product or room_type.product_id)._hotel_taxed(
                    quote['total'] / quantity, quantity, partner),
                'dayuse_product_id': dayuse_product.id if dayuse_product else False,
                'rule': " ".join(Rule._hotel_errors(room_type, arrival, departure)) if stay_type == 'night' else '',
                'rooms': [{'id': room.id, 'name': room.name, 'floor': room.floor_id.name or '',
                           'housekeeping': room.housekeeping_state} for room in rooms],
            })
        slab_values = room_types.dayuse_product_tmpl_id.attribute_line_ids.value_ids.filtered(
            lambda value: value.hotel_duration_hours and not value.hotel_is_extra_hour)
        services = self.env['product.product'].search([('hotel_product_type', '=', 'service'), ('sale_ok', '=', True)])
        charge_labels = dict(self._selection('product.template', 'hotel_charge_per'))
        service_options = []
        for product in services:
            price = pricelist._get_product_price(product, 1.0) if pricelist else product.lst_price
            multiplier = product._hotel_service_qty(nights, adults + children)
            service_options.append({
                'id': product.id, 'name': product.display_name,
                'charge_label': charge_labels.get(product.hotel_charge_per, ''),
                'multiplier': multiplier, 'price': price,
                'total_taxed': product._hotel_taxed(price, multiplier, partner),
            })
        company = self.env.company
        return {
            'room_types': options,
            'slab_hours': sorted(set(slab_values.mapped('hotel_duration_hours'))),
            'services': service_options,
            'pricelists': [{'id': pl.id, 'name': pl.name} for pl in pricelists],
            'pricelist_id': pricelist.id,
            'guest': {
                'tier': tier.name or '', 'benefits': tier.benefits or '', 'member_rate': tier.pricelist_id.name or '',
                'nights': partner.hotel_nights, 'stays': partner.hotel_stays,
            } if partner else False,
            'can_override': self.env.user.has_group('hotel_base.group_hotel_manager'),
            'journals': [{'id': journal.id, 'name': journal.name, 'type': journal.type}
                         for journal in self.env['account.journal'].search(
                             self.env['account.journal']._hotel_front_desk_domain(company))],
            'shift_open': bool(self.env['hotel.shift']._hotel_current(company)),
            'id_types': self._selection('res.partner', 'hotel_id_type'),
            'checkout_hour': company.hotel_checkout_time,
            'currency_id': company.currency_id.id,
        }

    @api.model
    @one_hotel
    def create_walkin(self, payload):
        """Create guest (if new), booking and line, confirm, add services, take payment and check in.

        Returns ``{'booking_id', 'name'}`` or ``{'error': msg}``; nothing is saved on error.
        """
        return self._ui_call(lambda: self._create_walkin(payload))

    def _create_walkin(self, payload):
        _ = self.env._
        Partner = self.env['res.partner']
        partner = Partner.browse(payload.get('partner_id')).exists()
        if not partner:
            guest = payload.get('guest') or {}
            if not guest.get('name'):
                raise UserError(_("Select an existing guest or enter the new guest's name."))
            partner = Partner.create({key: guest[key] for key in (
                'name', 'phone', 'email', 'hotel_id_type', 'hotel_id_number', 'hotel_nationality_id') if guest.get(key)})
        if partner.hotel_is_blacklisted:
            raise UserError(_("%(guest)s is blacklisted: %(reason)s",
                              guest=partner.name, reason=partner.hotel_blacklist_reason or '-'))
        room = self.env['hotel.room'].browse(payload.get('room_id')).exists()
        if not room:
            raise UserError(_("Pick a room."))
        check_in = fields.Datetime.to_datetime(payload['check_in'])
        check_out = fields.Datetime.to_datetime(payload['check_out'])
        stay_type = payload.get('stay_type', 'night')
        pricelist = self.env['product.pricelist'].browse(payload.get('pricelist_id'))
        dayuse_product = self.env['product.product'].browse(payload.get('dayuse_product_id'))
        booking = self.env['hotel.booking'].create({
            'partner_id': partner.id,
            'source': 'walk_in',
            'pricelist_id': pricelist.id,
            **({'stay_rules_override': True} if payload.get('override_rules') and self.env.user.has_group(
                'hotel_base.group_hotel_manager') else {}),
            'line_ids': [Command.create({
                'partner_id': partner.id, 'room_type_id': room.room_type_id.id, 'room_id': room.id,
                'stay_type': stay_type, 'check_in': check_in, 'check_out': check_out,
                'dayuse_product_id': dayuse_product.id, 'adults': payload.get('adults') or 1,
                'children': payload.get('children') or 0,
            })],
        })
        booking.with_context(hotel_walkin=True).action_confirm()
        self._add_walkin_services(booking, payload.get('services') or [])
        payment = payload.get('payment') or {}
        journal = self.env['account.journal'].browse(payment.get('journal_id')).exists()
        if payment.get('amount', 0) > 0 and journal:
            booking._hotel_register_payment(payment['amount'], journal)
        booking.action_check_in()
        return {'booking_id': booking.id, 'name': booking.name}

    def _add_walkin_services(self, booking, services):
        """Post add-on services (``[{'product_id', 'qty'}]``) on the booking's folio."""
        if not services:
            return
        line = booking.line_ids
        products = self.env['product.product'].browse([service['product_id'] for service in services])
        for product, service in zip(products, services):
            booking._hotel_add_service(
                product, service['qty'] * product._hotel_service_qty(line.nights, line.adults + line.children))

    # ------------------------------------------------------------------
    # K1 Manager dashboard
    # ------------------------------------------------------------------
    @api.model
    @one_hotel
    def get_manager_dashboard_data(self, period='14'):
        """Figures of ``period`` (a number of days, or 'month' to date) against the same number of days before,
        and the nights already booked ahead."""
        today = self.env.company._hotel_today()
        start = today.replace(day=1) if period == 'month' else today - timedelta(days=int(period) - 1)
        length = (today - start).days + 1
        stats = self._night_stats(start - timedelta(days=length), today + timedelta(days=FORECAST_DAYS))
        current = self._period_figures([nights for day, nights in stats.items() if start <= day <= today])
        previous = self._period_figures([nights for day, nights in stats.items() if day < start])
        trend = {day: nights for day, nights in stats.items() if day >= start}
        Report = self.env['hotel.booking.report']
        sold = [('state', 'in', SOLD_STATES), ('date', '>=', start), ('date', '<=', today)]
        sources = dict(self._selection('hotel.booking', 'source'))

        def split(field, name):
            return [{'id': name(key)[0], 'name': name(key)[1], 'revenue': revenue, 'nights': nights}
                    for key, revenue, nights in Report._read_group(
                        sold, [field], ['revenue:sum', 'room_nights:sum'], order='revenue:sum DESC')]
        return {
            'house': self._house_figures(),
            'date_from': fields.Date.to_string(start),
            'date_to': fields.Date.to_string(today),
            'figures': {key: {
                'value': value,
                'change': round(value - previous[key], 1) if key == 'occupancy' and previous['nights']
                else self._change(value, previous[key]),
            } for key, value in current.items()},
            'trend': {
                'days': [fields.Date.to_string(day) for day in trend],
                'occupancy': [self._period_figures([nights])['occupancy'] for nights in trend.values()],
                'revenue': [revenue for revenue, _sold, _available in trend.values()],
                'sold': [nights for _revenue, nights, _available in trend.values()],
            },
            'by_type': split('room_type_id', lambda room_type: (room_type.id, room_type.name)),
            'by_source': split('source', lambda source: (source, sources[source])),
        }

    @api.model
    @one_hotel
    def open_sold_bookings(self, date_from, date_to, room_type_id=False, source=False):
        """The bookings behind a bar of the manager charts."""
        domain = [('state', 'in', SOLD_STATES), ('date', '>=', date_from), ('date', '<=', date_to)]
        if room_type_id:
            domain.append(('room_type_id', '=', room_type_id))
        if source:
            domain.append(('source', '=', source))
        bookings = self.env['hotel.booking.report']._read_group(domain, [], ['booking_id:recordset'])[0][0]
        first, last = (format_date(self.env, day) for day in (date_from, date_to))
        return bookings._get_records_action(
            name=self.env._("Stays on %s", first) if first == last
            else self.env._("Stays from %(first)s to %(last)s", first=first, last=last),
            views=[(False, 'list'), (False, 'form')], res_id=False, domain=[('id', 'in', bookings.ids)])
