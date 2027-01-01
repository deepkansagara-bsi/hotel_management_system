import re
from datetime import timedelta
from functools import partial

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import format_amount, format_date

from ..tools.words import FILLERS, PERIOD_WORDS, period, understood
from .hotel_frontdesk import SOLD_STATES, WEEKEND_DAYS
from .hotel_request import OPEN_STATES

MANAGER = 'hotel_base.group_hotel_manager'
MOST_NAMED = 6  # guests or rooms named on a card; the rest is behind "Open the records"


class HotelAssistant(models.AbstractModel):
    """"Ask the hotel" for the staff: finds what a question is about by its words and answers it from the same figures the
    screens show, with the rights of whoever asks. It changes nothing; only a question it cannot answer is noted."""
    _name = 'hotel.assistant'
    _description = 'Ask the Hotel'

    @api.model
    def _topics(self):
        """What can be asked, the more special first. Extension point: [{'key', 'phrases': words that all have to be said,
        'answer': method(query) returning a card, 'ready': the question offered as a button, or False,
        'manager': only for managers, 'thing': names a thing, so it wins over a topic of as many words that names what
        happens to it ("cancelled spa bookings" is about the spa)}]."""
        _ = self.env._

        def topic(key, answer, phrases, ready=False, manager=False, thing=False):
            return {'key': key, 'answer': answer, 'phrases': phrases, 'ready': ready, 'manager': manager, 'thing': thing}

        def booked(kind, phrases, ready):
            return topic(kind, partial(self._answer_bookings, kind), phrases, ready, thing=True)

        topics = [
            topic('today', self._answer_today, [
                'how hotel', 'hotel today', 'how are we', 'how business', 'overview', 'summary', 'status today', 'how today'],
                _("How is the hotel today?")),
            topic('revenue', self._answer_revenue, ['revenue', 'sale', 'money made', 'how much make', 'how much made'],
                  _("Revenue this week against last week"), manager=True),
            topic('price', self._answer_price, ['average price', 'average rate', 'average room', 'adr', 'revpar'],
                  _("Average price this month"), manager=True),
            topic('forecast', self._answer_forecast, ['forecast', 'outlook', 'on the books', 'next 30 day', 'next 90 day', 'expect'],
                  _("What is the forecast?"), manager=True),
            topic('best', self._answer_best, [
                'best selling', 'best room type', 'popular', 'sell most', 'sell best', 'booking source', 'booking come from',
                'top source', 'best source'], _("What sells best?"), manager=True),
            topic('owe', self._answer_owe, ['owe', 'balance', 'collect', 'money due', 'not paid', 'who pay'], _("Who owes money?")),
            topic('occupancy', self._answer_occupancy, ['occupancy', 'how occupancy', 'room sold', 'how busy'],
                  _("Occupancy next weekend")),
            topic('arrivals', self._answer_arrivals, ['arrival', 'check in'], _("Who arrives today?")),
            topic('departures', self._answer_departures, ['departure', 'check out'], _("Who leaves tomorrow?")),
            topic('house', self._answer_house, ['in house', 'inhouse', 'staying', 'guest now', 'who is here', 'how many guest'], _("Who is in house?")),
            topic('dirty', self._answer_dirty, ['dirty', 'not clean', 'to clean', 'clean', 'need cleaning'],
                  _("Which rooms are not clean?")),
            topic('free', self._answer_free, ['free', 'free room', 'room tonight', 'availability'], _("Which rooms are free tonight?")),
            topic('out_of_order', self._answer_out_of_order, [
                'out of order', 'broken', 'maintenance', 'blocked room', 'room blocked'], _("Which rooms are out of order?")),
            topic('requests', self._answer_requests, ['request', 'guest asking', 'guest waiting'], _("Open requests")),
            topic('lost', self._answer_lost, ['lost', 'found', 'left behind'], _("Lost and found")),
            topic('cancelled', self._answer_cancelled, ['cancellation', 'no show', 'noshow'], _("Cancellations this week")),
            topic('foreign', self._answer_foreign, ['form c', 'foreign', 'register open', 'police register'],
                  _("Which foreign guests are not registered?")),
            topic('shift', self._answer_shift, ['shift', 'cash', 'drawer', 'cashier'], _("How much cash is in the drawer?")),
            booked('table', ['table', 'dinner booking', 'lunch booking', 'restaurant booking', 'dinner reservation',
                             'restaurant reservation'], _("Tables booked today")),
            booked('spa', ['spa', 'massage', 'treatment'], _("Spa bookings today")),
            booked('activity', ['trip', 'activity', 'excursion', 'tour', 'boat'], _("Trips today")),
            booked('transport', ['transport', 'transfer', 'taxi', 'car', 'driver', 'pick up', 'pickup', 'airport'],
                   _("Cars and transfers today")),
            topic('groups', self._answer_groups, [
                'group', 'wedding', 'conference', 'rooming list', 'group not paid', 'group owe'],
                _("Which groups are coming?"), thing=True),
            topic('points', self._answer_points, ['point', 'loyalty', 'reward'], _("Points given and used"), thing=True),
            topic('vouchers', self._answer_vouchers, ['voucher', 'gift card', 'gift voucher', 'voucher sale', 'voucher sold'],
                  _("Gift vouchers this month"), thing=True),
            topic('offers', self._answer_offers, ['offer', 'campaign', 'offer sent', 'offer used', 'offer revenue'],
                  _("How do the offers do?"), thing=True),
        ]
        Report = self.env['hotel.owner.report']
        # sudo: only to count the user's hotels, also those not active in the company switcher
        if len(set(Report.sudo()._hotels().ids) & set(self.env.user._get_company_ids())) > 1:
            topics.append(topic('hotels', self._answer_hotels, [
                'all hotel', 'every hotel', 'each hotel', 'which hotel', 'other hotel', 'both hotel', 'across hotel',
                'compare'], _("Compare all hotels"), manager=True, thing=True))
        return topics

    @api.model
    def _topics_of_user(self):
        manager = self.env.user.has_group(MANAGER)
        return [topic for topic in self._topics() if manager or not topic['manager']]

    @api.model
    def ready_questions(self):
        return [topic['ready'] for topic in self._topics_of_user() if topic['ready']]

    def _check_staff(self):
        if not self.env.user.has_group('hotel_base.group_hotel_receptionist'):
            raise AccessError(self.env._("Ask the hotel is for the front desk and the managers."))

    @api.model
    def ask(self, text):
        """{'title', 'text', 'figures': [{'label', 'value'}], 'action': window action or False, 'suggestions': [question]}"""
        self._check_staff()
        company = self.env.company
        self = self.with_context(allowed_company_ids=company.ids)
        text = " ".join(str(text or '').split())[:200]
        Question = self.env['hotel.question']
        if written := Question._hotel_known(text, 'staff', company, least=0.8):
            return self._card(written.name, written.answer)
        topics = self._topics()
        phrases = {topic['key']: [understood(phrase, set()) for phrase in topic['phrases']] for topic in topics}
        vocabulary = {word for wanted in phrases.values() for phrase in wanted for word in phrase} | set(PERIOD_WORDS) - FILLERS
        said = understood(text, vocabulary)
        today = self.env.company._hotel_today()
        days = period(text, said, today, WEEKEND_DAYS[company.hotel_weekend_days])
        query = {'text': text, 'said': said, 'today': today, 'period': days}
        # words that are neither about a topic nor about days: a name, maybe
        rest = [word for word in re.findall(r'[^\W\d_]{3,}', text)
                if not set(understood(word, vocabulary)) <= vocabulary | FILLERS | {
                    'room', 'guest', 'find', 'stay', 'book', 'booked', 'booking', 'has'}]

        def fits(topic):
            # "how many" asks for a number and names nothing
            matched = [len(set(phrase) - {'how', 'many'}) or 1 for phrase in phrases[topic['key']] if set(phrase) <= set(said)]
            if not matched:
                return (0, False, 0)
            if topic['key'] == 'today':  # "how ... today" is meant only when nothing else is named
                return (1, False, 0)
            return (max(matched), topic.get('thing', False), len(matched))

        card = None
        rooms = self.env['hotel.room'].search([('name', 'in', re.findall(r'\w+', text)), ('company_id', '=', company.id)])
        if rooms and not days:
            card = self._answer_room(rooms[:1])
        elif rest and {'where', 'find', 'who', 'room'} & set(said):
            card = self._answer_guest(rest)
        if not card:
            best = max(topics, key=fits)
            if fits(best)[0]:
                if best['manager'] and not self.env.user.has_group(MANAGER):
                    card = self._card(self.env._("For managers"), self.env._("These figures are for hotel managers."))
                else:
                    card = best['answer'](query)
        if not card and (written := Question._hotel_known(text, 'staff', company)):
            card = self._card(written.name, written.answer)
        if not card and rest:
            card = self._answer_guest(rest)
        if not card:
            Question._hotel_collect(text, 'staff', company)
            return self._card(self.env._("I do not know that"), self.env._(
                "I could not find an answer. The question is noted: a manager can write the answer once, and I will know it."))
        if said[:1] == ['why']:
            card['text'] = self.env._("These are the figures; I cannot tell why. %s", card['text'])
        return card

    # ------------------------------------------------------------------
    # What a card is made of
    # ------------------------------------------------------------------
    def _card(self, title, text, figures=(), action=False):
        return {
            'title': title, 'text': text, 'action': action, # the box shows the first six ready questions already (ask.js): suggest the next ones
            'suggestions': self.ready_questions()[6:9],
            'figures': [{'label': label, 'value': str(value)} for label, value in figures],
        }

    def _records(self, records, name):
        """The window behind "Open the records", or False when there are none."""
        if not records:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': name, 'res_model': records._name,
            'views': [[False, 'list'], [False, 'form']], 'domain': [('id', 'in', records.ids)],
        }

    def _money(self, amount):
        return format_amount(self.env, amount, self.env.company.currency_id)

    def _day(self, day):
        return format_date(self.env, day, date_format='EEE d MMM')

    def _days(self, query, first=None, last=None):
        """(first, last, words for them) of the days asked about, or of ``first``..``last`` when none were said."""
        today = query['today']
        first, last = query['period'] or (first or today, last or first or today)
        if first == last:
            near = {today: self.env._("today"), today + timedelta(days=1): self.env._("tomorrow"),
                    today - timedelta(days=1): self.env._("yesterday")}
            label = near.get(first) or self.env._("on %s", self._day(first))
        else:
            label = self.env._("from %(first)s to %(last)s", first=self._day(first), last=self._day(last))
        return first, last, label

    def _bounds(self, first, last):
        midnight = self.env['hotel.booking.line']._hotel_datetime
        return midnight(first, 0), midnight(last + timedelta(days=1), 0)

    def _stay_figures(self, bookings, value=None):
        def rooms(booking):
            return ", ".join(booking.line_ids.room_id.mapped('name')) or self.env._("no room yet")
        return [(booking.partner_id.name, value(booking) if value else rooms(booking)) for booking in bookings[:MOST_NAMED]]

    # ------------------------------------------------------------------
    # The topics
    # ------------------------------------------------------------------
    def _answer_bookings(self, kind, query):
        """Tables, spa, trips or cars of the days asked about (hotel.reservation)."""
        _ = self.env._
        first, last, label = self._days(query)
        start, end = self._bounds(first, last)
        found = self.env['hotel.reservation'].search(
            [('kind', '=', kind), ('start', '>=', start), ('start', '<', end), ('state', 'in', ('confirmed', 'done'))])
        title = {'table': _("Tables"), 'spa': _("Spa"), 'activity': _("Trips and activities"), 'transport': _("Transport")}[kind]
        if not found:
            return self._card(title, _("Nothing is booked %s.", label))
        return self._card(title, _("Bookings %(days)s: %(count)s, people: %(people)s.", days=label, count=len(found),
                                   people=sum(found.mapped('people'))),
                          [(one.guest_name, " · ".join((one._hotel_when(), one.activity_id.name, str(one.people))))
                           for one in found[:MOST_NAMED]], self._records(found, _("%(what)s %(days)s", what=title, days=label)))

    def _answer_groups(self, query):
        _ = self.env._
        domain = [('state', 'in', ('request', 'held', 'confirmed')), ('departure', '>=', query['today'])]
        if query['period']:
            domain += [('arrival', '<=', query['period'][1]), ('departure', '>=', query['period'][0])]
        groups = self.env['hotel.group'].search(domain, order='arrival, id')
        if not groups:
            return self._card(_("Groups"), _("No group is coming or has asked for rooms."))
        requests = groups.filtered(lambda group: group.state == 'request')
        coming = groups - requests
        text = _("Groups coming: %(count)s. Requests to answer: %(requests)s. Rooms without a guest name: %(names)s. "
                 "Organisers still to pay: %(due)s.", count=len(coming), requests=len(requests),
                 names=sum(coming.mapped('unnamed_count')),
                 due=self._money(sum(max(group.amount_due, 0) for group in coming)))

        def facts(group):
            if group.state == 'request':
                return _("%(day)s · asks for %(rooms)s rooms", day=self._day(group.arrival), rooms=group.wanted_count)
            return _("%(day)s · rooms: %(rooms)s, to name: %(names)s · to pay: %(due)s", day=self._day(group.arrival),
                     rooms=group.room_count, names=group.unnamed_count, due=self._money(max(group.amount_due, 0)))
        return self._card(_("Groups"), text, [(group.name, facts(group)) for group in groups[:MOST_NAMED]],
                          self._records(groups, _("Groups")))

    def _answer_points(self, query):
        _ = self.env._
        company = self.env.company
        program = self.env['loyalty.program']._hotel_program('points', company)
        if not program.active:
            return self._card(_("Points"), _("This hotel gives no points."))
        first, last, label = self._days(query, query['today'].replace(day=1), query['today'])
        start, end = self._bounds(first, last)
        # sudo: totals only, of the hotel's own program; the front desk has no rights on loyalty cards
        held = sum(self.env['loyalty.card'].sudo().search([('program_id', '=', program.id)]).mapped('points'))
        history = self.env['loyalty.history'].sudo().search(
            [('card_id.program_id', '=', program.id), ('create_date', '>=', start), ('create_date', '<', end)])
        # points that come back after a credit note were given before
        given = int(sum(history.filtered(lambda line: line.order_model != 'account.move').mapped('issued')))
        used = int(sum(history.mapped('used')))
        return self._card(_("Points"), _(
            "Guests hold %(held)s points, worth %(worth)s. Given %(days)s: %(given)s, used: %(used)s.",
            held=int(held), worth=self._money(company._hotel_points_worth(held)), days=label, given=given, used=used),
            [(_("Held by guests"), int(held)), (_("Given"), given), (_("Used"), used)])

    def _answer_vouchers(self, query):
        _ = self.env._
        first, last, label = self._days(query, query['today'].replace(day=1), query['today'])
        start, end = self._bounds(first, last)
        # sudo: totals only, of this hotel's vouchers; the front desk has no rights on loyalty cards
        cards = self.env['loyalty.card'].sudo().search(
            [('hotel_kind', 'in', ('gift', 'offer')), ('company_id', '=', self.env.company.id)])
        new = cards.filtered(lambda card: start <= card.create_date < end)
        sold = new.filtered(lambda card: card.hotel_kind == 'gift')
        amount = sum(self.env['sale.order'].sudo().search([('hotel_voucher_id', 'in', sold.ids)]).mapped('amount_total'))
        used = self.env['loyalty.history'].sudo().search(
            [('card_id', 'in', cards.ids), ('used', '>', 0), ('order_model', '!=', 'account.move'),  # not: money given back
             ('create_date', '>=', start), ('create_date', '<', end)])
        unused = sum(card.points for card in cards if card.hotel_kind == 'gift'
                     and (not card.expiration_date or card.expiration_date >= query['today']))
        return self._card(_("Vouchers"), _(
            "Gift vouchers sold %(days)s: %(sold)s, for %(amount)s. Vouchers the hotel gave: %(given)s. Vouchers used: "
            "%(used)s. Gift money not used yet: %(unused)s.", days=label, sold=len(sold), amount=self._money(amount),
            given=len(new - sold), used=len(used.card_id), unused=self._money(unused)), [
            (_("Sold"), self._money(amount)), (_("Given by the hotel"), len(new - sold)), (_("Used"), len(used.card_id)),
            (_("Gift money not used"), self._money(unused))])

    def _answer_offers(self, query):
        _ = self.env._
        offers = self.env['hotel.offer'].search([('company_id', '=', self.env.company.id)])
        if not offers:
            return self._card(_("Offers"), _("No offer is set up."))
        text = _("Offers switched on: %(on)s of %(all)s. Vouchers sent so far: %(sent)s, used on a stay: %(used)s.",
                 on=len(offers.filtered('is_on')), all=len(offers), sent=sum(offers.mapped('sent_count')),
                 used=sum(offers.mapped('used_count')))
        if self.env.user.has_group(MANAGER):
            text += " " + _("Room bills of the finished stays that used one: %s before taxes.",
                            self._money(sum(offers.mapped('earned'))))
        return self._card(_("Offers"), text, [
            (offer.name, _("sent %(sent)s, used %(used)s", sent=offer.sent_count, used=offer.used_count))
            for offer in offers[:MOST_NAMED]], self._records(offers, _("Offers")))

    def _answer_hotels(self, query):
        _ = self.env._
        data = self.env['hotel.owner.report'].get_hotels_data()
        total = data['total']
        currency = self.env['res.currency'].browse
        return self._card(_("All hotels"), _(
            "Tonight %(sold)s of %(available)s rooms are sold in your hotels (%(percent)s%%). Room revenue this month: "
            "%(month)s before taxes.", sold=total['sold'], available=total['available'],
            percent=f"{total['occupancy']:g}", month=self._money(total['month'])), [
            (hotel['name'], _("%(percent)s%% tonight · arrivals: %(arrivals)s · month: %(month)s",
                              percent=f"{hotel['tonight']['occupancy']:g}", arrivals=hotel['arrivals'],
                              month=format_amount(self.env, hotel['month']['revenue'], currency(hotel['currency_id']))))
            for hotel in data['hotels']], self.env['ir.actions.actions']._for_xml_id('hotel_base.action_hotel_all_hotels'))

    def _answer_today(self, query):
        _ = self.env._
        data = self.env['hotel.frontdesk'].get_dashboard_data()
        house, kpis = data['house'], {kpi['key']: kpi for kpi in data['kpis']}
        figures = [(_("Occupancy tonight"), f"{house['occupancy']:g}%")]
        figures += [(kpis[key]['label'], self._money(kpis[key]['value']) if kpis[key].get('format') == 'monetary' else kpis[key]['value'])
                    for key in ('arrivals', 'departures', 'in_house', 'ready', 'dirty', 'out_of_order', 'balance')]
        if 'revenue' in house:
            figures.append((_("Room revenue tonight"), self._money(house['revenue'])))
        waiting = len(data['attention'])
        return self._card(_("The hotel today"), " ".join(filter(None, (
            _("Rooms sold tonight: %(sold)s of %(available)s.", sold=house['sold'], available=house['available']),
            data['handover'], waiting and _("Waiting for the staff: %s.", waiting)))), figures,
            self.env['ir.actions.actions']._for_xml_id('hotel_base.action_hotel_frontdesk_dashboard'))

    def _answer_occupancy(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        Desk = self.env['hotel.frontdesk']
        # sudo: as on the dashboard, how full the house is every receptionist sees; the analysis behind it is the manager's
        stats = Desk.sudo()._night_stats(first, last)
        figures = Desk._period_figures(list(stats.values()))
        available = sum(night[2] for night in stats.values())
        text = _("Occupancy %(days)s is %(percent)s%%. Room nights sold: %(sold)s of %(available)s.",
                 days=label, percent=f"{figures['occupancy']:g}", sold=figures['nights'], available=available)
        if last > query['today']:
            text += " " + _("Nights still ahead count what is booked now.")
        shown = [(self._day(day), f"{Desk._period_figures([night])['occupancy']:g}%") for day, night in stats.items()]
        start, end = self._bounds(first, last)
        bookings = self.env['hotel.booking'].search(
            [('state', 'in', SOLD_STATES), ('check_in', '<', end), ('check_out', '>', start)])
        return self._card(_("Occupancy"), text, shown if 1 < len(shown) <= 14 else [(_("Occupancy"), f"{figures['occupancy']:g}%")],
                          self._records(bookings, _("Stays %s", label)))

    def _sold_so_far(self, query):
        """(first, last, label) of the nights a revenue question is about: this month when nothing was said; a period that
        has begun ends today."""
        first, last, label = self._days(query, query['today'].replace(day=1), query['today'])
        if first <= query['today'] < last:
            first, last, label = self._days({**query, 'period': (first, query['today'])})
        return first, last, label

    def _answer_revenue(self, query):
        _ = self.env._
        first, last, label = self._sold_so_far(query)
        Desk = self.env['hotel.frontdesk']
        # a week against the same weekdays before it, anything else against the same number of days before
        back = timedelta(days=7 if 'week' in query['said'] else (last - first).days + 1)
        stats, before = Desk._night_stats(first, last), Desk._night_stats(first - back, last - back)
        figures, then = Desk._period_figures(list(stats.values())), Desk._period_figures(list(before.values()))
        change = Desk._change(figures['revenue'], then['revenue'])
        text = _("Room revenue %(days)s is %(revenue)s before taxes", days=label, revenue=self._money(figures['revenue']))
        if change is False:
            text += _("; there is nothing to compare it with.")
        else:
            earlier = self._days({**query, 'period': (first - back, last - back)})[2]
            text += _(", %(change)s%% against %(revenue)s %(days)s.", change=f"{change:+g}",
                      revenue=self._money(then['revenue']), days=earlier)
        action = Desk.open_sold_bookings(fields.Date.to_string(first), fields.Date.to_string(last))
        return self._card(_("Revenue"), text, [
            (_("Room revenue"), self._money(figures['revenue'])), (_("Before"), self._money(then['revenue'])),
            (_("Room nights"), figures['nights']), (_("Occupancy"), f"{figures['occupancy']:g}%")], action)

    def _answer_price(self, query):
        _ = self.env._
        first, last, label = self._sold_so_far(query)
        Desk = self.env['hotel.frontdesk']
        figures = Desk._period_figures(list(Desk._night_stats(first, last).values()))
        return self._card(_("Average price"), _(
            "The average price of a sold room %(days)s is %(adr)s before taxes; per room of the house it is %(revpar)s.",
            days=label, adr=self._money(figures['adr']), revpar=self._money(figures['revpar'])), [
            (_("Average price (ADR)"), self._money(figures['adr'])), (_("RevPAR"), self._money(figures['revpar'])),
            (_("Room nights"), figures['nights'])],
            Desk.open_sold_bookings(fields.Date.to_string(first), fields.Date.to_string(last)))

    def _answer_forecast(self, query):
        _ = self.env._
        data = self.env['hotel.owner.report'].get_forecast_data()
        horizons = data['horizons']
        soon = horizons[0]
        expected = soon['expected']
        text = _("For the next %(days)s days %(percent)s%% of the rooms are booked, worth %(revenue)s before taxes.",
                 days=soon['days'], percent=f"{soon['occupancy']:g}", revenue=self._money(soon['revenue']))
        if expected:
            text += " " + _("The estimate for the end result is %s%%.", f"{expected['occupancy']:g}")
        return self._card(_("Forecast"), text, [
            (_("Next %s days", horizon['days']), f"{horizon['occupancy']:g}% · {self._money(horizon['revenue'])}")
            for horizon in horizons], self.env['ir.actions.actions']._for_xml_id('hotel_base.action_hotel_forecast'))

    def _answer_best(self, query):
        _ = self.env._
        today = query['today']
        month = query['period'] and query['period'][0] == today.replace(day=1)
        data = self.env['hotel.frontdesk'].get_manager_dashboard_data('month' if month else '30')
        by_source = bool({'source', 'from'} & set(query['said']))
        rows = data['by_source' if by_source else 'by_type']
        label = _("this month") if month else _("in the last 30 days")
        if not rows:
            return self._card(_("Best selling"), _("Nothing was sold %s.", label))
        top = rows[0]
        text = _("Most room revenue %(days)s came from %(name)s: %(revenue)s from %(nights)s room nights.",
                 days=label, name=top['name'], revenue=self._money(top['revenue']), nights=top['nights'])
        return self._card(
            _("Booking sources") if by_source else _("Room types"), text,
            [(row['name'], f"{self._money(row['revenue'])} · {row['nights']}") for row in rows[:MOST_NAMED]],
            self.env['hotel.frontdesk'].open_sold_bookings(data['date_from'], data['date_to']))

    def _answer_owe(self, query):
        _ = self.env._
        stays = self.env['hotel.booking'].search([
            '|', ('state', '=', 'checked_in'), '&', ('state', '=', 'checked_out'),
            ('check_out', '>=', fields.Datetime.now() - timedelta(days=90))], order='check_out, id')
        owing = stays.filtered(lambda stay: stay.currency_id.compare_amounts(stay.amount_guest_due, 0) > 0)
        if not owing:
            return self._card(_("Money to collect"), _("Nobody in house or recently gone owes anything."))
        gone = owing.filtered(lambda stay: stay.state == 'checked_out')
        text = _("Stays with money still open: %(count)s, together %(total)s.", count=len(owing), total=self._money(sum(owing.mapped('amount_guest_due'))))
        if gone:
            text += " " + _("Of these, already gone: %s.", len(gone))
        return self._card(_("Money to collect"), text, self._stay_figures(owing, lambda stay: self._money(stay.amount_guest_due)),
                          self._records(owing, _("Stays to collect")))

    def _answer_arrivals(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        start, end = self._bounds(first, last)
        stays = self.env['hotel.booking'].search(
            [('state', 'in', SOLD_STATES), ('check_in', '>=', start), ('check_in', '<', end)], order='check_in, id')
        waiting = stays.filtered(lambda stay: stay.state == 'confirmed')
        text = _("Bookings arriving %(days)s: %(count)s.", count=len(stays), days=label)
        if first <= query['today'] <= last:
            text += " " + _("Still to come: %s.", len(waiting))
            # as on the dashboard, who was due before and has not come is still to be seen to
            if late := self.env['hotel.booking'].search(
                    [('state', '=', 'confirmed'), ('check_in', '<', self._bounds(query['today'], query['today'])[0])]) - stays:
                text += " " + _("Overdue from earlier days: %s.", len(late))
                stays, waiting = late + stays, late + waiting
        return self._card(_("Arrivals"), text, self._stay_figures(waiting or stays), self._records(stays, _("Arrivals %s", label)))

    def _answer_departures(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        start, end = self._bounds(first, last)
        stays = self.env['hotel.booking'].search(
            [('state', 'in', SOLD_STATES), ('check_out', '>=', start), ('check_out', '<', end)], order='check_out, id')
        there = stays.filtered(lambda stay: stay.state == 'checked_in')
        text = _("Bookings leaving %(days)s: %(count)s.", count=len(stays), days=label)
        if first <= query['today'] <= last:
            text += " " + _("Still in the house: %s.", len(there))
            if late := self.env['hotel.booking'].search(
                    [('state', '=', 'checked_in'), ('check_out', '<', self._bounds(query['today'], query['today'])[0])]) - stays:
                text += " " + _("Overdue from earlier days: %s.", len(late))
                stays, there = late + stays, late + there
        return self._card(_("Departures"), text, self._stay_figures(there or stays), self._records(stays, _("Departures %s", label)))

    def _answer_house(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        if first == query['today'] == last:
            stays = self.env['hotel.booking'].search([('state', '=', 'checked_in')], order='check_out, id')
        else:
            start, end = self._bounds(first, last)
            stays = self.env['hotel.booking'].search(
                [('state', 'in', SOLD_STATES), ('check_in', '<', end), ('check_out', '>', start)], order='check_out, id')
        text = _("In the house %(days)s. Bookings: %(count)s, guests: %(guests)s.", count=len(stays), days=label,
                 guests=sum(stay.adults + stay.children for stay in stays))
        return self._card(_("In house"), text, self._stay_figures(stays), self._records(stays, _("In house %s", label)))

    def _room_card(self, title, rooms, text, empty):
        if not rooms:
            return self._card(title, empty)
        return self._card(title, text, [(self.env._("Room %s", room.name), room.room_type_id.name) for room in rooms[:MOST_NAMED]],
                          self._records(rooms, title))

    def _answer_dirty(self, query):
        _ = self.env._
        rooms = self.env['hotel.room'].search([('housekeeping_state', 'in', ('dirty', 'cleaning'))])
        cleaning = rooms.filtered(lambda room: room.housekeeping_state == 'cleaning')
        needed = rooms.filtered(lambda room: room.occupancy_state == 'arriving')
        return self._room_card(_("Rooms not clean"), needed + (rooms - needed), _(
            "Rooms not clean: %(count)s. Being cleaned: %(cleaning)s, needed for arrivals today: %(needed)s.",
            count=len(rooms), cleaning=len(cleaning), needed=len(needed)), _("Every room is clean."))

    def _answer_free(self, query):
        _ = self.env._
        first, last, label = self._days(query)
        if first == query['today'] == last:
            types = self.env['hotel.frontdesk']._types_tonight(self.env['hotel.room'].search([]))
            free, ready = sum(item['free'] for item in types), sum(item['ready'] for item in types)
            return self._card(_("Free tonight"), _("Rooms free tonight: %(free)s. Clean and ready: %(ready)s.", free=free, ready=ready),
                              [(item['name'], _("%(free)s from %(price)s", free=item['free'], price=self._money(item['price']))) for item in types],
                              self._records(self.env['hotel.room'].search([]).filtered(lambda room: room.occupancy_state == 'vacant'),
                                            _("Vacant rooms")))
        # the fewest free on one night of the period is what can be sold for all of it
        line = self.env['hotel.booking.line']
        company = self.env.company
        types = self.env['hotel.room.type'].search([])
        start = max(line._hotel_datetime(first, company.hotel_checkin_time), fields.Datetime.now())
        end = line._hotel_datetime(last + timedelta(days=1), company.hotel_checkout_time)
        free = types._get_availability(start, max(end, start + timedelta(hours=1)))
        return self._card(_("Free rooms"), _("Rooms free %(days)s: %(count)s.", count=sum(max(n, 0) for n in free.values()), days=label),
                          [(room_type.name, max(free[room_type.id], 0)) for room_type in types],
                          self.env['ir.actions.actions']._for_xml_id('hotel_base.action_hotel_tape_chart'))

    def _answer_out_of_order(self, query):
        _ = self.env._
        rooms = self.env['hotel.room'].search([]).filtered(lambda room: room.occupancy_state == 'out_of_order')
        return self._room_card(_("Out of order"), rooms, _("Rooms out of order: %s.", len(rooms)), _("No room is out of order."))

    def _answer_room(self, room):
        _ = self.env._
        occupancy = dict(self.env['hotel.frontdesk']._selection('hotel.room', 'occupancy_state'))
        cleaning = dict(self.env['hotel.frontdesk']._selection('hotel.room', 'housekeeping_state'))
        stays = self.env['hotel.booking'].search(
            [('line_ids.room_id', '=', room.id), ('state', '=', 'checked_in')]) or self.env['hotel.booking'].search([
                ('line_ids.room_id', '=', room.id), ('state', 'in', ('draft', 'confirmed')),
                ('check_out', '>', fields.Datetime.now())], order='check_in', limit=1)
        if not stays:
            text = _("Nobody is in room %s and no arrival is planned for it.", room.name)
        elif stays[0].state == 'checked_in':
            text = _("%(guest)s is in room %(room)s until %(day)s.", guest=stays[0].partner_id.name, room=room.name,
                     day=self._day(stays[0].check_out))
        else:
            text = _("Room %(room)s is free now; %(guest)s arrives %(day)s.", room=room.name, guest=stays[0].partner_id.name,
                     day=self._day(stays[0].check_in))
        return self._card(_("Room %s", room.name), text, [
            (_("Occupancy"), occupancy[room.occupancy_state]), (_("Cleaning"), cleaning[room.housekeeping_state]),
            (_("Room type"), room.room_type_id.name)], self._records(stays or room, _("Room %s", room.name)))

    def _answer_guest(self, names):
        """Where the guest of these words is, or None when nobody is found."""
        _ = self.env._
        found = self.env['hotel.frontdesk'].find_stays(" ".join(names))['bookings']
        if not found:
            return None
        stay = self.env['hotel.booking'].browse(found[0]['id'])
        rooms = ", ".join(stay.line_ids.room_id.mapped('name'))
        values = {'guest': stay.partner_id.name, 'room': rooms or _("not given yet"),
                  'first': self._day(stay.check_in), 'last': self._day(stay.check_out)}
        text = {
            'checked_in': _("%(guest)s is in the house, room %(room)s, until %(last)s."),
            'checked_out': _("%(guest)s has left: the stay was from %(first)s to %(last)s, room %(room)s."),
        }.get(stay.state, _("%(guest)s arrives %(first)s and stays until %(last)s, room %(room)s.")) % values
        others = self.env['hotel.booking'].browse([row['id'] for row in found])
        if len(others.partner_id) > 1:
            text += " " + _("Other guests fit these words too.")
        return self._card(stay.partner_id.name, text, [
            (_("Booking"), stay.name), (_("Room"), values['room']), (_("To pay"), self._money(found[0]['amount_to_pay']))],
            self._records(others, _("Stays of %s", stay.partner_id.name)))

    def _answer_requests(self, query):
        _ = self.env._
        requests = self.env['hotel.request'].search([('state', 'in', OPEN_STATES)])
        if not requests:
            return self._card(_("Guest requests"), _("No guest request is open."))
        late = requests.filtered(lambda request: request.deadline and request.deadline < fields.Datetime.now())
        return self._card(_("Guest requests"), _("Open guest requests: %(count)s. Late: %(late)s.",
                                                  count=len(requests), late=len(late)),
                          [(request.display_name, dict(self.env['hotel.frontdesk']._selection('hotel.request', 'state'))[request.state])
                           for request in requests[:MOST_NAMED]], self._records(requests, _("Open requests")))

    def _answer_lost(self, query):
        _ = self.env._
        items = self.env['hotel.lost.item'].search([('state', 'in', ('reported', 'found', 'told'))])
        labels = dict(self.env['hotel.frontdesk']._selection('hotel.lost.item', 'state'))
        counts = {state: len(items.filtered(lambda item: item.state == state)) for state in ('reported', 'found', 'told')}
        if not items:
            return self._card(_("Lost and found"), _("Nothing is open in lost and found."))
        return self._card(_("Lost and found"), _(
            "Reports from guests: %(reported)s. Finds kept: %(found)s. Guests told: %(told)s.", **counts),
            [(item.name, labels[item.state]) for item in items[:MOST_NAMED]], self._records(items, _("Lost and found")))

    def _answer_cancelled(self, query):
        _ = self.env._
        first, last, label = self._days(query, query['today'].replace(day=1), query['today'])
        start, end = self._bounds(first, last)
        stays = self.env['hotel.booking'].search([
            ('state', 'in', ('cancelled', 'no_show')), ('closed_on', '>=', start), ('closed_on', '<', end)], order='closed_on desc')
        no_show = stays.filtered(lambda stay: stay.state == 'no_show')
        return self._card(_("Cancellations and no-shows"), _(
            "Cancelled %(days)s: %(cancelled)s. Guests who did not come: %(no_show)s.",
            cancelled=len(stays - no_show), no_show=len(no_show), days=label),
            self._stay_figures(stays, lambda stay: self._day(stay.check_in)), self._records(stays, _("Cancelled %s", label)))

    def _answer_foreign(self, query):
        _ = self.env._
        name = self.env.company.hotel_register_name
        records = self.env['hotel.foreign.guest'].search([('state', '!=', 'submitted')])
        if not records:
            return self._card(name, _("Every foreign guest is registered."))
        late = records.filtered(lambda record: record.urgency == '1_overdue')
        return self._card(name, _("Foreign guests still open: %(count)s. Overdue: %(late)s.", count=len(records), late=len(late)),
                          [(record.partner_id.name, _("details missing: %s", len(record._hotel_missing())) if record._hotel_missing()
                            else _("ready to send")) for record in records[:MOST_NAMED]],
                          self._records(records, name))

    def _answer_shift(self, query):
        _ = self.env._
        Shift = self.env['hotel.shift']
        shift = Shift._hotel_current()
        if not shift:
            last = Shift._hotel_last()
            return self._card(_("Cashier shift"), _("No shift is open.") + (
                " " + _("%(amount)s was counted at the last close.", amount=self._money(last.counted_cash)) if last else ""))
        return self._card(_("Cashier shift"), _("%(cashier)s has the shift; %(amount)s should be in the drawer.",
                                                 cashier=shift.user_id.name, amount=self._money(shift.expected_cash)), [
            (_("Opened with"), self._money(shift.opening_cash)), (_("Cash from guests"), self._money(shift.cash_taken)),
            (_("Card and bank"), self._money(shift.other_taken)), (_("Should be in the drawer"), self._money(shift.expected_cash))],
            self._records(self.env['hotel.shift'].browse(shift.id), _("Cashier shift")))
