"""The real sky over the hotel: sunrise, sunset and moon of any day, from its place on the map. No outside service."""
import math
from datetime import date, datetime, time, timedelta

import pytz

from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)
NEW_MOON = datetime(2000, 1, 6, 18, 14)  # UTC, the reference new moon
SYNODIC_MONTH = 29.530588853
MOONS = (_lt("New moon"), _lt("Waxing crescent"), _lt("First quarter"), _lt("Waxing gibbous"),
         _lt("Full moon"), _lt("Waning gibbous"), _lt("Last quarter"), _lt("Waning crescent"))


def _sun_event(day, latitude, longitude, rising):
    """Naive UTC time the sun crosses the horizon on ``day`` (NOAA, good to a minute or two); None in polar day or night."""
    rad, deg = math.radians, math.degrees
    minutes = 360 if rising else 1080
    for _step in range(2):
        century = ((day - date(2000, 1, 1)).days - 0.5 + (minutes - longitude * 4) / 1440) / 36525
        mean_long = (280.46646 + century * 36000.76983) % 360
        anomaly = rad(357.52911 + century * 35999.05029)
        centre = math.sin(anomaly) * 1.914602 + math.sin(2 * anomaly) * 0.019993
        longitude_sun = rad(mean_long + centre - 0.00569)
        tilt = rad(23.4393 - 0.0130042 * century)
        declination = math.asin(math.sin(tilt) * math.sin(longitude_sun))
        y = math.tan(tilt / 2) ** 2
        equation = 4 * deg(y * math.sin(2 * rad(mean_long)) - 0.033417 * math.sin(anomaly)
                           + 0.066834 * y * math.sin(anomaly) * math.cos(2 * rad(mean_long)))
        cosine = (math.cos(rad(90.833)) / (math.cos(rad(latitude)) * math.cos(declination))
                  - math.tan(rad(latitude)) * math.tan(declination))
        if abs(cosine) > 1:
            return None
        angle = deg(math.acos(cosine))
        minutes = 720 - equation - 4 * (angle if rising else -angle)  # local mean solar time
    return datetime.combine(day, time()) + timedelta(minutes=minutes - 4 * longitude)


def moon(moment):
    """(share of the disc lit 0..1, still growing, name) of the moon at ``moment`` (naive UTC)."""
    age = ((moment - NEW_MOON).total_seconds() / 86400 % SYNODIC_MONTH) / SYNODIC_MONTH
    return (1 - math.cos(2 * math.pi * age)) / 2, age < 0.5, MOONS[int(age * 8 + 0.5) % 8]


def day_sky(env, company, day):
    """The sky of one date in the hotel's time. Without the hotel's place on the map there is a moon but no sun times."""
    partner = company.partner_id
    zone = pytz.timezone(partner.tz or env.user.tz or 'UTC')
    lit, growing, name = moon(zone.localize(datetime.combine(day, time(22))).astimezone(pytz.utc).replace(tzinfo=None))
    result = {'date': day.isoformat(), 'moon': round(lit, 3), 'waxing': growing, 'moon_name': str(name), 'sunrise': '', 'sunset': ''}
    if partner.partner_latitude or partner.partner_longitude:
        for key, rising in (('sunrise', True), ('sunset', False)):
            moment = _sun_event(day, partner.partner_latitude, partner.partner_longitude, rising)
            result[key] = moment and f"{pytz.utc.localize(moment).astimezone(zone):%H:%M}" or ''
    return result


def story(env, company, start, end, moments=()):
    """What the sky ribbon draws (static/src/stay/sky_ribbon.js): the days from ``start`` to ``end`` (naive UTC) with their
    sun and moon, and ``moments`` [{'at': naive UTC, 'key', 'label', 'detail', 'icon'}] of the stay pinned on them."""
    zone = pytz.timezone(company.partner_id.tz or env.user.tz or 'UTC')

    def local(value):
        return pytz.utc.localize(value).astimezone(zone).replace(tzinfo=None)
    first, last = local(start).date(), local(end).date()
    return {
        'place': company.city or company.name,
        'start': local(start).isoformat(timespec='minutes'), 'end': local(end).isoformat(timespec='minutes'),
        'now': local(datetime.now(pytz.utc).replace(tzinfo=None)).isoformat(timespec='minutes'),
        'days': [day_sky(env, company, first + timedelta(days=offset)) for offset in range((last - first).days + 1)],
        'moments': [{**moment, 'at': local(moment['at']).isoformat(timespec='minutes')}
                    for moment in sorted(moments, key=lambda moment: moment['at'])],
    }


def first_evening(env, story):
    """The sun and moon of the first evening of a ``story`` in words."""
    day, _ = story['days'][0], env._
    facts = {'sunset': day['sunset'], 'moon': day['moon_name'].lower(), 'lit': round(day['moon'] * 100)}
    if day['sunset'] and len(story['days']) == 1:
        return _("The sun sets at %(sunset)s that day. Moon that night: %(moon)s, %(lit)s%% lit.", **facts)
    if day['sunset']:
        return _("On your first evening the sun sets at %(sunset)s. Moon that night: %(moon)s, %(lit)s%% lit.", **facts)
    return _("Moon on your first night: %(moon)s, %(lit)s%% lit.", **facts)
