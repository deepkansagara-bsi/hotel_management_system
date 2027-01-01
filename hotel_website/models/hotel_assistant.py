import re
from datetime import timedelta
from urllib.parse import urlencode

from odoo import api, fields, models
from odoo.addons.hotel_base.models.hotel_frontdesk import WEEKEND_DAYS
from odoo.addons.hotel_base.models.hotel_voucher import VALID_DAYS, VOUCHER_MAX, VOUCHER_MIN
from odoo.addons.hotel_base.tools.words import FILLERS, PERIOD_WORDS, closest, hits, meaning, period, understood, words
from odoo.tools import format_date, format_datetime

# A word of the guest that stands for words of the hotel's own answers
MEANT = {
    'open': 'restaurant bar', 'hour': 'restaurant bar', 'breakfast': 'restaurant', 'arrive': 'check in', 'late': 'check',
    'early': 'check', 'refund': 'cancel', 'airport': 'get hotel direction', 'reach': 'get hotel direction', 'address': 'get hotel direction',
    'smoke': 'rule', 'pet': 'rule', 'dog': 'rule', 'lost': 'left', 'forgot': 'left', 'key': 'check', 'loyalty': 'point',
    'reward': 'point', 'android': 'app', 'install': 'app', 'download': 'app', 'unsubscribe': 'stop offer',
    'wedding': 'group', 'conference': 'group', 'expire': 'valid', 'coupon': 'voucher'}
# What a guest asks about their own stay. Every phrase needs all its words; the second value: only with "my", or a
# question about "I" ("what time do I ..."), else it is a question about the hotel.
OWN = {
    'wifi': (['wi fi', 'password', 'internet'], False),
    'room': (['room number', 'which room', 'what my room', 'where my room'], True),
    'bill': (['my bill', 'my balance', 'i owe', 'my invoice', 'much i pay', 'my total'], True),
    'requests': (['my request', 'my order'], True),
    'check_out': (['check out', 'departure'], True),
    'check_in': (['check in', 'arrival'], True),
    'booking': (['my booking', 'my reservation', 'my stay'], True),
    'points': (['my point', 'point i have'], False),
}
# The same without "my", when nothing else is asked: "How much do I still owe?", "What have we booked?"
OWN_WORD = {'owe': 'bill', 'booked': 'booking'}
PRICE = {'price', 'cost', 'much', 'rate', 'expensive', 'cheap', 'cheapest'}
BOOKING = {'book', 'reserve', 'reservation', 'availability', 'room', 'night'}
# What is booked for a time of a day, by the kind of activity: the words that mean it
BOOKABLE = {
    'table': ['table'], 'spa': ['spa', 'massage', 'treatment', 'facial'],
    'activity': ['trip', 'excursion', 'activity', 'tour', 'boat'],
    'transport': ['taxi', 'cab', 'transfer', 'transport', 'pickup', 'car', 'driver']}
THINGS = {word for names in BOOKABLE.values() for word in names}
BOOK = {'book', 'reserve', 'reservation', 'booking'}
MEALS = {'dinner', 'lunch', 'restaurant', 'bar'}  # a table is meant only when somebody wants to book
# Words in the name of an activity that do not say by themselves that it is meant
NOT_A_NAME = {'airport', 'hotel', 'room', 'lantern', 'restaurant', 'evening', 'morning', 'sunset', 'town', 'city', 'beach'}
# What the hotel's answers know about and the rooms' prices do not
ANSWERED = {'point', 'voucher', 'gift', 'app', 'offer', 'wedding', 'group'}
NUMBERS = ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve')
NUMBER = rf'\d\d?|{"|".join(NUMBERS)}'
PEOPLE = (rf'\b({NUMBER})\s+(?:people|person|adult|guest|of us)',
          rf'\bfor\s+({NUMBER})\b(?!\s*(?:night|day|week|hour|minute|a\.?m|p\.?m|[:.]\d|o.?clock|january|february|march|'
          r'april|may|june|july|august|september|october|november|december))')
# "8pm", "eight o'clock", "at 8", "at 8:30", "20:00"
TIME = (rf'\b({NUMBER})(?:[:.]([0-5]\d))?\s*(a\.?m\b|p\.?m\b|o.?clock)', rf'\bat\s+({NUMBER})(?:[:.]([0-5]\d))?\b()',
        r'\b(\d\d?):([0-5]\d)\b()')


def _number(word):
    return NUMBERS.index(word) + 1 if word in NUMBERS else int(word)


class HotelAssistant(models.AbstractModel):
    _inherit = 'hotel.assistant'

    @api.model
    def _topics(self):
        return [*super()._topics(), {
            'key': 'waitlist', 'answer': self._answer_waitlist, 'manager': False,
            'phrases': ['waiting list', 'waitlist', 'wait list'],
            'ready': self.env._("Who is on the waiting list?"),
        }]

    def _answer_waitlist(self, query):
        _ = self.env._
        entries = self.env['hotel.waitlist'].search([('state', 'in', ('waiting', 'told'))])
        if not entries:
            return self._card(_("Waiting list"), _("Nobody is waiting for a room."))
        told = entries.filtered(lambda entry: entry.state == 'told')
        return self._card(_("Waiting list"), _("On the waiting list: %(count)s. Already told of a free room: %(told)s.",
                                                count=len(entries), told=len(told)),
                          [(entry.name, self._day(entry.arrival)) for entry in entries[:6]], self._records(entries, _("Waiting list")))

    @api.model
    def _guest_terms(self):
        """What the answers on /your-stay say about the things that can be switched off, from their settings."""
        company = self.env.company
        program = self.env['loyalty.program']._hotel_program
        return {
            'activities': self.env['hotel.activity']._hotel_offered(company),
            'points': program('points', company).active and company.sudo().hotel_points_per_amount > 0,
            'gift': program('gift', company).active,
            # sudo: only whether the hotel sends offers
            'offers': bool(self.env['hotel.offer'].sudo().search_count([('company_id', '=', company.id), ('is_on', '=', True)])),
            'valid_days': VALID_DAYS, 'voucher_low': VOUCHER_MIN, 'voucher_high': VOUCHER_MAX,
        }

    # ------------------------------------------------------------------
    # The guest's side (route /hotel/ask): the hotel's answers, its rooms and menu, and the guest's own stay
    # ------------------------------------------------------------------
    @api.model
    def _guest_ask(self, text, answers):
        """{'known', 'text', 'more'}. ``answers``: [(question, answer, link)] of /your-stay. Nothing is written."""
        _ = self.env._
        company = self.env.company
        vocabulary = {word for phrases, _own in OWN.values() for phrase in phrases for word in words(phrase)} | PRICE | set(PERIOD_WORDS) \
            | THINGS | MEALS | BOOK | ANSWERED | {'cancellation', 'change'}
        heard = understood(text, vocabulary)  # in the order said, for the days
        said, asked = set(heard), meaning(text)
        if {'where', 'hotel'} <= said:
            asked.append('address')

        def reply(message, url=False, label=False):
            return {'known': True, 'text': message, 'more': bool(url) and {'url': url, 'label': label}}

        about_me, rest = said & {'i', 'we'}, said - FILLERS - {'still', 'now', 'already', 'anything', 'yet', 'so', 'far'}
        topic = about_me and len(rest) == 1 and OWN_WORD.get(*rest)
        mine = bool(topic) or 'my' in said  # it cannot be a question about the hotel
        if not topic:
            topic = next((key for key, (phrases, _own) in OWN.items()
                          if any(set(understood(phrase, set())) <= said for phrase in phrases)), None)
            if topic and OWN[topic][1] and not (mine or about_me and words(text)[:1] in (['when'], ['what'], ['which'])):
                topic = None
        if topic == 'booking' and said & {'cancellation', 'change', 'date'}:
            topic = None
        wanted = self._guest_wanted(text, heard, asked)
        if wanted and topic != 'bill':  # "my massage booking" is not about the room
            topic = None
        user = self.env.user
        if topic and not user._is_public():
            if own := self._guest_own(topic, user.partner_id, mine):
                return reply(*own)

        # sudo: only answers a manager gave to guests
        if written := self.env['hotel.question'].sudo()._hotel_known(text, 'guests', company):
            return reply(written.answer)
        if wanted and not topic:
            return reply(*self._guest_place(text, heard, wanted, answers))
        # days or people said: the booking page opens with them filled in, the guest looks and presses the button
        other = said & (THINGS | ANSWERED | {'cancellation', 'change'})  # not a wish for a room
        if not topic and BOOKING & set(asked) and not other and 'service' not in said:
            if stay := self._guest_dates(text, heard):
                return reply(_("Here are the rooms and prices for what you said. Nothing is booked until you do it."),
                             f'/book?{urlencode(stay)}', _("See rooms and prices"))
        login = topic and mine and user._is_public() and (
            _("Log in, and I can tell you about your own stay."), '/web/login?redirect=/my/bookings', _("Log in"))
        if login and topic in ('room', 'bill', 'requests', 'booking', 'points'):
            return reply(*login)
        price = bool(said & PRICE)
        if not price or said & ANSWERED:
            score, item = closest(asked, [(question, answer, (answer, more)) for question, answer, more in answers], MEANT)
            if score >= 0.5:
                return reply(item[0], *((item[1]['url'], item[1]['label']) if item[1] else ()))
        if found := self._guest_menu(asked):
            return reply(found, '/restaurant-bar', _("Restaurant and bar"))
        if found := self._guest_rooms(asked, price):
            return reply(found, '/rooms', _("See the rooms"))
        if set(asked) & {'menu', 'food', 'eat', 'drink'}:
            return reply(_("See what the restaurant and the bar serve."), '/restaurant-bar', _("Restaurant and bar"))
        if set(asked) & {'book', 'reserve', 'reservation', 'availability'} and not other:
            return reply(_("Choose your dates. You see the full price before you pay."), '/book', _("Choose your dates"))
        if login:
            return reply(*login)
        phone = company.phone
        return {
            'known': False, 'text': _("That I do not know. The front desk does."),
            'more': bool(phone) and {'url': f'tel:{phone}', 'label': _("Call %s", phone)},
        }

    def _guest_dates(self, text, said):
        """{'check_in', 'check_out', 'adults'} of /book, as far as the guest said them."""
        company = self.env.company
        today = company._hotel_today()
        stay = {}
        days = period(text, said, today, WEEKEND_DAYS[company.hotel_weekend_days])
        if days and days[1] >= today and (days[1] - days[0]).days < 14:
            stay = {'check_in': max(days[0], today), 'check_out': days[1] + timedelta(days=1)}
        if people := next(filter(None, (re.search(pattern, text.lower()) for pattern in PEOPLE)), None):
            stay['adults'] = _number(people[1])
        return stay

    # ------------------------------------------------------------------
    # Tables, spa, trips and cars
    # ------------------------------------------------------------------
    def _guest_wanted(self, text, heard, asked):
        """The bookable activities this question is about; empty when it is about something else."""
        activities = self.env['hotel.activity']._hotel_offered(self.env.company)
        said = set(heard)
        if not activities or said & {'park', 'parking', 'left', 'lost', 'forgot', 'room', 'suite', 'night'}:
            return activities.browse()
        kinds = {kind for kind, names in BOOKABLE.items() if said & set(names)}
        if said & BOOK and said & MEALS:
            kinds.add('table')
        # "car" alone is often about something else
        if 'transport' in kinds and said & set(BOOKABLE['transport']) == {'car'} and not (
                said & (BOOK | {'need', 'want', 'get', 'airport'}) or len(asked) <= 2 or self._guest_dates(text, heard)):
            kinds.discard('transport')
        named = activities.filtered(lambda activity: hits(asked, [
            word for word in meaning(activity.name) if len(word) > 3 and word not in NOT_A_NAME | THINGS]))
        found = named or activities.filtered(lambda activity: activity.kind in kinds)
        # "a table at the bar": of several of a kind, those whose name fits the words best
        fit = {activity: hits(asked, [word for word in meaning(activity.name) if word not in THINGS]) for activity in found}
        return found.filtered(lambda activity: fit[activity] == max(fit.values()))

    def _guest_place(self, text, heard, wanted, answers):
        """(text, url, label): how to change it, the guest's own list, the price, or the page filled in."""
        _ = self.env._
        said = set(heard)
        user = self.env.user
        mine = '/my/experiences'
        if said & {'cancellation', 'change', 'move'}:
            for _question, answer, more in answers:
                if more and more['url'] == mine:
                    return answer, mine, more['label']
        # "my massage", "my next booking"; not "can my dog come on the boat"
        after_my = {word for index, word in enumerate(heard) if 'my' in heard[max(index - 2, 0):index]}
        if ('my' in said and 'booked' in said or after_my & (THINGS | {'reservation', 'booking'})) and not said & {'book', 'reserve', 'want', 'need'}:
            if user._is_public():
                return _("Log in, and I can tell you what you have booked."), f'/web/login?redirect={mine}', _("Log in")
            coming = user.partner_id._hotel_reservations().filtered(
                lambda one: one.state == 'confirmed' and one.stop >= fields.Datetime.now()).sorted('start')
            listed = "; ".join(f"{one.activity_id.name}, {one._hotel_when()}" for one in coming[:4])
            return (_("You have booked: %s.", listed) if coming else _("You have nothing booked that is still coming."),
                    mine, _("My reservations"))
        page = len(wanted) == 1 and wanted.website_url or '/experiences'
        if said & PRICE:
            prices = ", ".join(
                _("%(what)s: %(price)s", what=one.name, price=_("%s a person", self._guest_money(one)) if one.price_per == 'person'
                  else _("%s a booking", self._guest_money(one))) if one.product_id else _("%s: no charge to book", one.name)
                for one in wanted[:4])
            return _("%s. Taxes included.", prices), page, _("See the free times")
        return self._guest_times(text, heard, wanted)

    def _guest_money(self, activity):
        product = activity.sudo().product_id
        price = product.with_company(activity.company_id)._hotel_taxed(product.lst_price, 1, self.env['res.partner'])
        return self._money(price)

    def _guest_times(self, text, heard, wanted):
        """The page of the activity with the day, people and time that were said; the guest looks and presses the button."""
        _ = self.env._
        stay = self._guest_dates(text, heard)
        day, people = stay.get('check_in'), stay.get('adults')
        hours, minutes = self._guest_hours(text, set(heard), wanted)
        labels = [f'{hour:02}:{minutes:02}' for hour in hours]
        activity, label = wanted[0], False
        for one in wanted if labels else []:
            today = one._hotel_today()
            party = people or min(2, one._hotel_largest())
            for when in [day] if day else [today + timedelta(days=ahead) for ahead in range(7)]:
                free = {time['label'] for time in one._hotel_times(when, party)}
                if label := next((each for each in labels if each in free), False):
                    activity, day = one, when
                    break
            if label:
                break
        query = {key: value for key, value in (('day', day), ('people', people), ('time', label)) if value}
        url = activity.website_url + (f"?{urlencode(query, safe=':')}" if query else '')
        if label:
            answer = _("%(what)s, %(day)s at %(time)s. Look, then press the button: nothing is booked until you do.",
                       what=activity.name, day=format_date(self.env, day, date_format='EEEE d MMMM'), time=label)
        elif labels:
            answer = _("%(what)s has no free time at %(time)s then. The page shows what is free.",
                       what=activity.name, time=labels[0])
        else:
            answer = _("%s: choose the day, how many you are and a time. Looking is free; booking needs your account.",
                       activity.name)
        if others := wanted - activity:
            answer += " " + _("You can also choose: %s.", ", ".join(others.mapped('name')))
        return answer, url, _("Open %s", activity.name)

    def _guest_hours(self, text, said, wanted):
        """(hours of the day that may be meant, the likelier first; minutes) for the time in ``text``."""
        text = text.lower()
        if 'noon' in text.split():
            return [12], 0
        found = next(filter(None, (re.search(pattern, text) for pattern in TIME)), None)
        if not found:
            return [], 0
        hour, minutes, half = _number(found[1]), int(found[2] or 0), found[3][:1]
        if hour > 23:
            return [], 0
        if half in ('a', 'p'):
            return [hour % 12 + (12 if half == 'p' else 0)], minutes
        if hour >= 12:
            return [hour], minutes
        # "at eight": dinner and the evening before breakfast time
        evening = hour < 8 or said & {'tonight', 'evening', 'dinner'} or (
            'table' in wanted.mapped('kind') and not said & {'morning', 'breakfast'})
        return ([hour + 12, hour] if evening else [hour, hour + 12]), minutes

    def _guest_rooms(self, asked, price):
        """Prices of the rooms for tomorrow night, of the named ones or, for a question about prices, of all."""
        from ..controllers.stay import Stay  # the controllers need the models first
        _ = self.env._
        stay = Stay(self.env, {})
        room_types = stay.env['hotel.room.type'].search([('company_id', '=', self.env.company.id)])
        named = room_types.filtered(lambda room_type: hits(asked, [
            word for word in meaning(room_type.name) if word not in ('room', 'suite')]))
        if not named and not (price and hits(asked, ['room', 'night', 'stay', 'suite'])):
            return False
        lines = []
        for offer in stay.offers(named or room_types):
            if offer['rates']:
                lines.append(_("%(room)s from %(price)s", room=offer['room_type'].name,
                               price=stay.money(min(rate['taxed'] for rate in offer['rates']))))
        return lines and _("%s a night for tomorrow, taxes included.", ", ".join(lines))

    def _guest_menu(self, asked):
        dishes = {product['name']: product['price_label']
                  for menu in self.env['hotel.frontdesk']._outlet_menus(self.env.company)
                  for category in menu['categories'] for product in category['products']}
        scored = {name: hits(asked, meaning(name)) for name in dishes}
        best = max(scored.values(), default=0)
        if not best:
            return False
        return ", ".join(f"{name}: {dishes[name]}" for name in [name for name in dishes if scored[name] == best][:4])

    def _guest_own(self, topic, partner, mine):
        """(text, url, label) about the stay of this guest only, or False. ``mine``: it cannot be a question about the hotel."""
        _ = self.env._
        company = self.env.company
        if topic == 'points':
            if not self.env['loyalty.program']._hotel_program('points', company).active:
                return False
            balance = partner._hotel_points()
            return (_("You have %(points)s points, worth %(worth)s.", points=balance['points'],
                      worth=self._money(balance['worth'])), '/my/points', _("My points"))
        # sudo: strictly the stays booked in this guest's own name, in this hotel
        bookings = self.env['hotel.booking'].sudo().search(
            [('partner_id', '=', partner.id), ('company_id', '=', company.id), ('state', 'in', ('checked_in', 'confirmed'))],
            order='check_in, id')
        booking = (bookings.filtered(lambda stay: stay.state == 'checked_in') or bookings)[:1]
        if not booking:  # "when can I check in?" from somebody without a stay is a question about the hotel
            return mine and (_("I find no booking of yours that is coming or under way."), '/my/bookings', _("My bookings"))
        link = (f'/my/bookings/{booking.id}', _("Open my stay"))
        in_house = booking.state == 'checked_in'

        def moment(value):
            return format_datetime(self.env, value, tz=company._hotel_tz_name(), dt_format='EEEE d MMMM, HH:mm')
        rooms = ", ".join(booking.line_ids.room_id.mapped('name'))
        if topic == 'room':
            text = _("Your room number is %s.", rooms) if rooms and in_house else \
                _("The front desk gives you your room number when you check in.")
        elif topic == 'bill':
            due = self._money(booking._hotel_amount_to_pay())
            if booking.bill_to_partner_id:
                text = _("Your room is billed to your company; you have %s to pay yourself.", due)
            else:
                text = _("Your stay comes to %(total)s; %(due)s is still to pay.", total=self._money(booking.amount_stay), due=due)
        elif topic == 'check_out' or (topic == 'check_in' and in_house):
            text = _("Your check-out is on %s.", moment(booking.check_out))
        elif topic == 'check_in':
            text = _("You can check in from %s.", moment(booking.check_in))
        elif topic == 'wifi':
            if not company.hotel_wifi_name:
                return False
            if not in_house:
                text = _("You get the Wi-Fi on your booking page once you have checked in.")
            elif company.hotel_wifi_password:
                text = _("Wi-Fi %(network)s, password %(password)s.", network=company.hotel_wifi_name,
                         password=company.hotel_wifi_password)
            else:
                text = _("Wi-Fi %s, no password.", company.hotel_wifi_name)
        elif topic == 'requests':
            requests = self.env['hotel.request'].sudo().search([('booking_id', '=', booking.id), ('state', 'in', ('new', 'accepted'))])
            states = dict(self.env['hotel.frontdesk']._selection('hotel.request', 'state'))
            text = ", ".join(f"{request._hotel_label()}: {states[request.state]}" for request in requests) \
                or _("You have no open request.")
        else:
            text = _("Booking %(name)s: from %(first)s to %(last)s.", name=booking.name,
                     first=moment(booking.check_in), last=moment(booking.check_out))
        return (text, *link)
