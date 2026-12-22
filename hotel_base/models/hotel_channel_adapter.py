"""Connections to booking sites, and the iCal format they share.

A live two-way connection with a booking site (Booking.com, Agoda, Expedia...) needs a partner contract and API
credentials from that site. To add one, subclass ``ChannelAdapter``, set ``code`` and ``name``, implement
``push_ari`` and ``pull_reservations`` and decorate the class with ``@register``: it then appears in the
channel's Connection field and runs in the channel's sync. Only the Manual / iCal connection ships, because it
is the only one that works without an outside account.
"""
import re
import time
from datetime import date, datetime, timedelta

import requests

from odoo import fields
from odoo.exceptions import UserError

ADAPTERS = {}
ICAL_TIMEOUT = 5  # seconds a site gets to answer for one calendar
ICAL_BUDGET = 20  # seconds for all the calendars of a site in one run


def register(adapter_class):
    ADAPTERS[adapter_class.code] = adapter_class
    return adapter_class


class ChannelAdapter:
    code = name = None

    def __init__(self, channel):
        self.channel = channel

    def push_ari(self, ari):
        """Send availability, rates and stay rules (``hotel.channel._hotel_ari()``) to the site.
        Return a short summary to log, or None when this connection sends nothing."""
        raise NotImplementedError

    def pull_reservations(self):
        """Return the site's reservations as payloads for ``hotel.channel._hotel_import()``."""
        raise NotImplementedError


@register
class ManualIcalAdapter(ChannelAdapter):
    """The site reads our feeds (iCal per room or room type, ARI in JSON); reservations come from the site's
    iCal export, the reservation API or manual entry."""
    code = 'manual'
    name = 'Manual / iCal'

    def push_ari(self, ari):
        return None  # sites read the feeds; nothing is sent

    def pull_reservations(self):
        """Reservations of the site's iCal exports. One that left the calendar before its departure was cancelled."""
        lines = self.channel.room_line_ids.filtered('ical_url')
        payloads = []
        deadline = time.monotonic() + ICAL_BUDGET
        today = fields.Date.context_today(self.channel)
        _ = self.channel.env._
        for line in lines:
            if (left := deadline - time.monotonic()) <= 0:
                raise UserError(_("Stopped: reading the calendars of %(site)s took more than %(seconds)s seconds. "
                                  "The site is too slow; the next run starts again.", site=self.channel.name, seconds=ICAL_BUDGET))
            try:
                response = requests.get(line.ical_url, timeout=min(ICAL_TIMEOUT, left))
                response.raise_for_status()
            except requests.Timeout:
                raise UserError(_("%(site)s did not answer within %(seconds)s seconds for %(room)s. Check the calendar address.",
                                  site=self.channel.name, seconds=ICAL_TIMEOUT, room=line.room_type_id.name)) from None
            except requests.RequestException as error:
                raise UserError(_("Could not read the calendar of %(room)s: %(error)s",
                                  room=line.room_type_id.name, error=error)) from error
            payloads += [payload for payload in ical_to_payloads(response.text, line) if payload['check_out'] >= today.isoformat()]  # past stays are history
        seen = {payload['ref'] for payload in payloads}
        return payloads + [{'ref': reservation.external_ref, 'status': 'cancelled'} for reservation in self.channel.reservation_ids
                           if reservation.ical_line_id in lines and reservation.site_status == 'booked'
                           and reservation.external_ref not in seen and (reservation.check_out or today) >= today]


# ----------------------------------------------------------------------
# iCal (RFC 5545), the subset booking sites use: all-day events of a calendar
# ----------------------------------------------------------------------
NOT_A_RESERVATION = re.compile(r'not available|blocked|closed', re.IGNORECASE)


def parse_ical(text):
    """Events of an iCal text as dicts {property name: value}; folded lines are unfolded."""
    events, event = [], None
    for line in re.sub(r'\r?\n[ \t]', '', text).splitlines():
        name, _sep, value = line.partition(':')
        name = name.split(';')[0].upper()
        if line.upper() == 'BEGIN:VEVENT':
            event = {}
        elif line.upper() == 'END:VEVENT' and event is not None:
            events.append(event)
            event = None
        elif event is not None and name:
            event[name] = value.replace('\\n', '\n').replace('\\,', ',').replace('\\;', ';').strip()
    return events


def _ical_date(value):
    return datetime.strptime(value[:8], '%Y%m%d').date()


def ical_to_payloads(text, channel_room):
    """Reservations of a site's iCal export for one room type of the channel. Host blocks ("Not available")
    are skipped; a reservation missing from the export counts as cancelled (see ``hotel.channel._hotel_import``)."""
    payloads = []
    for event in parse_ical(text):
        summary = event.get('SUMMARY', '')
        if not event.get('UID') or not event.get('DTSTART') or NOT_A_RESERVATION.search(summary):
            continue
        check_in = _ical_date(event['DTSTART'])
        check_out = _ical_date(event['DTEND']) if event.get('DTEND') else check_in + timedelta(days=1)
        payloads.append({
            'ref': event['UID'],
            'status': 'cancelled' if event.get('STATUS', '').upper() == 'CANCELLED' else 'booked',
            'room_type': channel_room.room_type_id.id,
            'check_in': check_in.isoformat(),
            'check_out': check_out.isoformat(),
            'guest': {'name': summary if summary.lower() not in ('reserved', 'booked', '') else ''},
            'note': event.get('DESCRIPTION', ''),
            'ical_room_line': channel_room.id,
        })
    return payloads


def _escape(text):
    return text.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n')


def render_ical(name, uid_prefix, closed_nights, stamp):
    """A calendar with one all-day "Not available" event per run of closed nights (sorted dates)."""
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Hotel//Channel Manager//EN', 'CALSCALE:GREGORIAN',
             'METHOD:PUBLISH', f'X-WR-CALNAME:{_escape(name)}']
    runs = []
    for night in closed_nights:
        if runs and runs[-1][1] == night:
            runs[-1][1] = night + timedelta(days=1)
        else:
            runs.append([night, night + timedelta(days=1)])
    for start, end in runs:
        lines += ['BEGIN:VEVENT', f'UID:{uid_prefix}-{start:%Y%m%d}', f'DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}',
                  f'DTSTART;VALUE=DATE:{start:%Y%m%d}', f'DTEND;VALUE=DATE:{end:%Y%m%d}',
                  'SUMMARY:Not available', 'TRANSP:OPAQUE', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return '\r\n'.join(lines) + '\r\n'


def to_date(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
