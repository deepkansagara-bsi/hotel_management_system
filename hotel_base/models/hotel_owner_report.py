import logging
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, format_date, format_datetime

from .hotel_frontdesk import SOLD_STATES

_logger = logging.getLogger(__name__)

HORIZONS = (30, 60, 90)
PICKUP_DAYS = 7
HISTORY_DAYS = 90  # past nights the estimate learns from
LOOKBACK_DAYS = 364  # same weekday, one year ago
MONTH_DAYS = 28  # same weekday, four weeks ago
MIN_SAMPLE = 14  # nights needed before an estimate is shown
# (first lead, last lead, lead used to look back): days between the booking date and the night
LEAD_BUCKETS = ((0, 6, 3), (7, 13, 10), (14, 29, 21), (30, 59, 45), (60, 89, 75))


def _nights_on_books(books, as_of, first, last=None):
    """(room nights, revenue) of the nights ``first``..``last`` that were booked and not yet cancelled on ``as_of``."""
    nights = revenue = 0
    for offset in range(((last or first) - first).days + 1):
        for booked_on, closed_on, sold, amount in books.get(first + timedelta(days=offset), ()):
            if booked_on <= as_of and not (closed_on and closed_on <= as_of):
                nights += sold
                revenue += amount
    return nights, revenue


class HotelOwnerReport(models.AbstractModel):
    """The owner's figures (daily email, PDF, forecast screen): built from the front-desk figures and the
    booking analysis, never recomputed."""
    _name = 'hotel.owner.report'
    _description = 'Hotel Owner Report'

    # ------------------------------------------------------------------
    # Access and context
    # ------------------------------------------------------------------
    def _check_manager(self):
        if not (self.env.su or self.env.user.has_group('hotel_base.group_hotel_manager')):
            raise AccessError(self.env._("Only hotel managers can see the owner reports."))

    def _for(self, company):
        """The hotel's own company and time zone, whoever asks (the morning job, or a manager of another zone)."""
        return self.with_company(company).with_context(
            allowed_company_ids=company.ids, tz=company._hotel_tz_name())

    @api.model
    def _hotels(self):
        """The companies that run a hotel: they have rooms."""
        rooms = self.env['hotel.room'].sudo()._read_group([], ['company_id'])
        return self.env['res.company'].search([('id', 'in', [company.id for company, in rooms])])

    @api.model
    def _each_hotel(self, label, job):
        """Run ``job(env)`` for every hotel, in its company and time zone (scheduled jobs). The system user sees all
        companies, so the job filters on ``env.company``. A hotel that fails does not stop the others: it is logged
        and its managers are told. ``label``: what the job does, for them."""
        for company in self._hotels():
            env = self._for(company).env
            try:
                with env.cr.savepoint():
                    job(env)
            except Exception:
                _logger.exception("%s failed for hotel %s (company %s)", label, company.name, company.id)
                env['hotel.frontdesk']._hotel_live(
                    'job_failed', env._("%(job)s failed at %(hotel)s", job=label, hotel=company.name),
                    env._("It is tried again at the next run. Your administrator finds the reason in the server log."),
                    tone='danger', group='hotel_base.group_hotel_manager')

    @api.model
    def _pos_revenue(self, day, month_first):
        """Restaurant, bar and room-service sales (``hotel_pos``): [{'name', 'day', 'month'}], before taxes."""
        return []

    # ------------------------------------------------------------------
    # Forecast
    # ------------------------------------------------------------------
    @api.model
    def get_forecast_data(self):
        """Next 30, 60 and 90 days: what is on the books, how it compares, and an estimate of the final result."""
        self._check_manager()
        return self._for(self.env.company)._forecast()

    def _books(self, first, last):
        """{night: [(booked on, cancelled on, room nights, revenue)]} of every non-tentative booking."""
        books = {}
        for night, booked_on, closed_on, sold, revenue in self.env['hotel.booking.report']._read_group(
                [('state', 'in', SOLD_STATES + ('cancelled', 'no_show')), ('date', '>=', first), ('date', '<=', last)],
                ['date:day', 'booked_on:day', 'closed_on:day'], ['room_nights:sum', 'revenue:sum']):
            books.setdefault(night, []).append((booked_on, closed_on or None, sold, revenue))
        return books

    def _forecast(self):
        _ = self.env._
        frontdesk = self.env['hotel.frontdesk']
        today = self.env.company._hotel_today()
        horizon_last = today + timedelta(days=max(HORIZONS) - 1)
        available = {day: stats[2] for day, stats in frontdesk._night_stats(today, horizon_last).items()}
        books = self._books(today - timedelta(days=LOOKBACK_DAYS), horizon_last)
        first_booking = min((row[0] for rows in books.values() for row in rows), default=None)

        def history_exists(day):
            return first_booking is not None and first_booking <= day

        ratios = {}

        def growth(lead):
            """Rooms finally sold per room booked ``lead`` days before, over the last nights; None without history."""
            if lead not in ratios:
                final = booked = used = 0
                for back in range(1, HISTORY_DAYS + 1):
                    night = today - timedelta(days=back)
                    if history_exists(night - timedelta(days=lead)):
                        final += _nights_on_books(books, today, night)[0]
                        booked += _nights_on_books(books, night - timedelta(days=lead), night)[0]
                        used += 1
                ratios[lead] = final / booked if used >= MIN_SAMPLE and booked else None
            return ratios[lead]

        expected = {}
        for offset in range(max(HORIZONS)):
            day = today + timedelta(days=offset)
            ratio = next(growth(lead) for first, last, lead in LEAD_BUCKETS if first <= offset <= last)
            sold = _nights_on_books(books, today, day)[0]
            expected[day] = None if ratio is None else min(sold * ratio, available[day])

        def percent(nights, rooms):
            return round(100.0 * nights / rooms, 1) if rooms else 0.0

        def pace(first, last, nights, days_back):
            """Nights on the books now against the same nights' bookings made the same time before."""
            as_of = today - timedelta(days=days_back)
            if not history_exists(as_of):
                return False
            then = _nights_on_books(books, as_of, first - timedelta(days=days_back), last - timedelta(days=days_back))[0]
            return {'nights': then, 'change': frontdesk._change(nights, then)}

        horizons = []
        for days in HORIZONS:
            first, last = today, today + timedelta(days=days - 1)
            nights, revenue = _nights_on_books(books, today, first, last)
            rooms = sum(available[first + timedelta(days=offset)] for offset in range(days))
            week_nights, week_revenue = _nights_on_books(books, today - timedelta(days=PICKUP_DAYS), first, last)
            final = [expected[first + timedelta(days=offset)] for offset in range(days)]
            horizons.append({
                'days': days,
                'date_to': fields.Date.to_string(last),
                'nights': nights,
                'available': rooms,
                'occupancy': percent(nights, rooms),
                'revenue': revenue,
                'year': pace(first, last, nights, LOOKBACK_DAYS),
                'month': pace(first, last, nights, MONTH_DAYS),
                'pickup': {'nights': nights - week_nights, 'revenue': revenue - week_revenue},
                'expected': None not in final and {'occupancy': percent(sum(final), rooms), 'nights': round(sum(final))},
            })
        days = [today + timedelta(days=offset) for offset in range(max(HORIZONS))]
        return {
            'house': frontdesk._house_figures(),
            'date_from': fields.Date.to_string(today),
            'horizons': horizons,
            'curve': {
                'days': [fields.Date.to_string(day) for day in days],
                'booked': [percent(_nights_on_books(books, today, day)[0], available[day]) for day in days],
                'expected': [None if expected[day] is None else percent(expected[day], available[day]) for day in days],
            },
            'method': _("Estimate: each night's rooms on the books are multiplied by what nights with the same lead time "
                        "grew to over the last %(days)s nights (rooms finally sold divided by rooms booked that far ahead), "
                        "never above the rooms available.", days=HISTORY_DAYS),
            'pickup_days': PICKUP_DAYS,
            'month_days': MONTH_DAYS,
        }

    # ------------------------------------------------------------------
    # Daily report
    # ------------------------------------------------------------------
    def _money(self, amount):
        currency = self.env.company.currency_id
        lang = self.env['res.lang']._lang_get(self.env.lang) or self.env['res.lang']._lang_get('en_US')
        text = lang.format('%.0f', amount, grouping=True)
        return f"{currency.symbol} {text}" if currency.position == 'before' else f"{text} {currency.symbol}"

    def _trend_lines(self, key, comparisons):
        """['+3.1% vs last week', ...] with a tone, for the comparisons that have data."""
        _ = self.env._
        lines = []
        for label, change in comparisons:
            value = change.get(key)
            if value is None or value is False:
                continue
            unit = _(" pts") if key == 'occupancy' else "%"
            lines.append({
                'text': f"{value:+.1f}{unit} {label}",
                'tone': 'up' if value > 0 else 'down' if value < 0 else 'flat',
            })
        return lines

    def _cards(self, figures, comparisons):
        _ = self.env._
        return [{
            'label': label, 'value': value, 'hint': hint,
            'trends': self._trend_lines(key, comparisons),
        } for key, label, value, hint in (
            ('occupancy', _("Occupancy"), f"{figures['occupancy']:.1f}%", _("%s room nights sold", figures['nights'])),
            ('adr', _("Average rate (ADR)"), self._money(figures['adr']), _("per room sold")),
            ('revpar', _("RevPAR"), self._money(figures['revpar']), _("per room available")),
            ('revenue', _("Room revenue"), self._money(figures['revenue']), _("before taxes")),
        )]

    def _forecast_rows(self, forecast):
        """The forecast as metric rows with a (text, small text) pair per horizon, for the email and the PDF."""
        _ = self.env._

        def pace(horizon, key):
            figure = horizon[key]
            if not figure:
                return _("no history yet"), ''
            if figure['change'] is False:
                return '', _("was %s", figure['nights'])
            return f"{figure['change']:+.1f}%", _("was %s", figure['nights'])

        def row(label, function, strong=False):
            return {'label': label, 'cells': [function(horizon) for horizon in forecast['horizons']], 'strong': strong}
        return [
            row(_("Room nights on the books"), lambda h: (h['nights'], '')),
            row(_("Occupancy on the books"), lambda h: (f"{h['occupancy']:.1f}%", '')),
            row(_("Room revenue on the books"), lambda h: (self._money(h['revenue']), '')),
            row(_("Room nights vs same time last year"), lambda h: pace(h, 'year')),
            row(_("Room nights vs 4 weeks ago"), lambda h: pace(h, 'month')),
            row(_("Picked up in the last %s days", PICKUP_DAYS),
                lambda h: (_("%+d nights", h['pickup']['nights']), self._money(h['pickup']['revenue']))),
            row(_("Expected final occupancy (estimate)"), lambda h: (
                f"{h['expected']['occupancy']:.1f}%", _("about %s nights", h['expected']['nights'])) if h['expected']
                else (_("not enough history"), ''), strong=True),
        ]

    def _report_values(self):
        """Everything of the report for the day before today, in the hotel's company and time zone."""
        self._check_manager()
        _ = self.env._
        frontdesk = self.env['hotel.frontdesk']
        company = self.env.company
        today = self.env.company._hotel_today()
        day = today - timedelta(days=1)
        month_first = day.replace(day=1)
        stats = frontdesk._night_stats(month_first - timedelta(days=LOOKBACK_DAYS), day)

        def figures(first, last):
            return frontdesk._period_figures([stats[first + timedelta(days=i)] for i in range((last - first).days + 1)])

        def changes(current, reference):
            if not reference['nights']:
                return {}
            return {
                'occupancy': round(current['occupancy'] - reference['occupancy'], 1),
                **{key: frontdesk._change(current[key], reference[key]) for key in ('adr', 'revpar', 'revenue')},
            }
        def fact(label, value, hint=''):
            return {'label': label, 'value': value, 'hint': hint, 'trends': []}
        week, year = timedelta(days=7), timedelta(days=LOOKBACK_DAYS)
        yesterday, month = figures(day, day), figures(month_first, day)
        last_year = (_("vs last year"), changes(month, figures(month_first - year, day - year)))
        kpis = {kpi['key']: kpi for kpi in frontdesk.get_dashboard_data()['kpis']}
        midnight = self.env['hotel.booking.line']._hotel_datetime
        no_shows = self.env['hotel.booking'].search([
            ('company_id', '=', company.id), ('state', '=', 'no_show'), ('check_in', '>=', midnight(day, 0)), ('check_in', '<', midnight(today, 0))])
        (cancelled, lost_nights, lost_revenue), = self.env['hotel.booking.report']._read_group(
            [('state', '=', 'cancelled'), ('closed_on', '=', day)], [],
            ['booking_id:count_distinct', 'room_nights:sum', 'revenue:sum'])
        pos = self._pos_revenue(day, month_first)
        forecast = self._forecast()
        return {
            'company': company,
            'place': ', '.join(filter(None, [company.city or company.state_id.name, company.country_id.name])),
            'day': day,
            'day_label': format_date(self.env, day, date_format='EEEE d MMMM yyyy'),
            'month_label': _("%(first)s to %(last)s", first=format_date(self.env, month_first, date_format='d MMM'),
                             last=format_date(self.env, day, date_format='d MMM')),
            'sent_label': format_datetime(self.env, fields.Datetime.now(), dt_format='d MMM yyyy, HH:mm'),
            'yesterday_cards': self._cards(yesterday, [
                (_("vs last week"), changes(yesterday, figures(day - week, day - week))),
                (_("vs last year"), changes(yesterday, figures(day - year, day - year)))]),
            'month_cards': self._cards(month, [last_year]),
            'pos': {
                'lines': [{'name': line['name'], 'day': self._money(line['day']), 'month': self._money(line['month'])}
                          for line in pos],
                'day': self._money(sum(line['day'] for line in pos)),
                'month': self._money(sum(line['month'] for line in pos)),
            } if pos else False,
            'today_cards': [
                fact(_("Arrivals today"), kpis['arrivals']['value'], _("%s guests in house now", kpis['in_house']['value'])),
                fact(_("Departures today"), kpis['departures']['value']),
                fact(_("Balance to collect"), self._money(kpis['balance']['value']), kpis['balance']['hint']),
                fact(_("Rooms out of order"), kpis['out_of_order']['value'],
                     ', '.join(self.env['hotel.room'].browse(kpis['out_of_order']['ids']).mapped('name'))),
            ],
            'lost_cards': [
                fact(_("Cancellations"), cancelled,
                     _("%(nights)s room nights, %(revenue)s", nights=lost_nights or 0, revenue=self._money(lost_revenue or 0))
                     if cancelled else ''),
                fact(_("No-shows"), len(no_shows), _("%s rooms expected", sum(no_shows.mapped('room_count'))) if no_shows else ''),
            ],
            'forecast_rows': self._forecast_rows(forecast),
            'forecast_heads': [_("Next %s days", horizon['days']) for horizon in forecast['horizons']],
            'method': forecast['method'],
        }

    # ------------------------------------------------------------------
    # Preview and sending
    # ------------------------------------------------------------------
    @api.model
    def render_email(self):
        """The email as it will be sent (HTML), for the preview."""
        return self.env['ir.qweb']._render(
            'hotel_base.owner_report_email', {'o': self._for(self.env.company)._report_values()})

    @api.model
    def action_preview(self):
        return {'type': 'ir.actions.act_url', 'url': '/hotel/owner_report/preview', 'target': 'new'}

    @api.model
    def action_send_now(self):
        """Send today's report now (managers). Counts as today's one report: the morning job will not send it again."""
        self._check_manager()
        company = self.env.company
        if not company._hotel_owner_report_recipients():
            raise UserError(self.env._("Choose who receives the report first."))
        recipients = self._send_report(company, queue=True)
        if not recipients:
            raise UserError(self.env._("Today's owner report was already sent. The next one goes out tomorrow."))
        if not self.env['ir.mail_server'].sudo().search_count([]):
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'type': 'warning', 'sticky': True, 'title': self.env._("Owner report queued"),
                'message': self.env._(
                    "No outgoing mail server is set up, so the report waits in the mail queue. Ask your administrator "
                    "to add one (Settings > Technical > Outgoing Mail Servers); it is then sent to %s.", ', '.join(recipients)),
            }}
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success', 'sticky': False, 'title': self.env._("Owner report queued"),
            'message': self.env._("It goes to %s with the next mail run, within a few minutes.", ', '.join(recipients)),
        }}

    @api.model
    def _cron_send_report(self):
        """Every few minutes: send the report of each hotel whose time has come, once a day."""
        for company in self.env['res.company'].search([('hotel_owner_report_enabled', '=', True)]):
            now = fields.Datetime.context_timestamp(self._for(company), fields.Datetime.now())
            if now.hour + now.minute / 60 >= company.hotel_owner_report_time:
                self._send_report(company)

    def _send_report(self, company, queue=False):
        """Send the report for yesterday unless today's was sent already. Returns the addresses, or [] when nothing
        was sent. The day is claimed in the database first, so two jobs or clicks at once cannot both send.
        With ``queue`` the mail is left in the mail queue for the next run (a failed delivery shows there)."""
        recipients = company._hotel_owner_report_recipients()
        if not recipients:
            return []
        env_self = self._for(company)
        today = company._hotel_today()
        previous = company.hotel_owner_report_last_date or None
        self.env.cr.execute(SQL(
            "UPDATE res_company SET hotel_owner_report_last_date = %s WHERE id = %s "
            "AND (hotel_owner_report_last_date IS NULL OR hotel_owner_report_last_date < %s) RETURNING id",
            today, company.id, today))
        if not self.env.cr.fetchone():
            return []
        company.invalidate_recordset(['hotel_owner_report_last_date'])
        pdf, _fmt = env_self.env['ir.actions.report']._render_qweb_pdf('hotel_base.action_report_owner', company.ids)
        values = env_self._report_values()
        mail = self.env['mail.mail'].sudo().create({
            'subject': self.env._("%(hotel)s: owner report for %(day)s", hotel=company.name, day=values['day_label']),
            'body_html': self.env['ir.qweb']._render('hotel_base.owner_report_email', {'o': values}),
            'email_from': company.email_formatted or self.env.user.email_formatted,
            'email_to': ', '.join(recipients),
            'attachment_ids': [Command.create({
                'name': f"{company.name} {values['day']}.pdf", 'raw': pdf, 'mimetype': 'application/pdf'})],
        })
        if queue:
            return recipients
        mail.send()
        if mail.state != 'sent':  # try again at the next run
            self.env.cr.execute(SQL(
                "UPDATE res_company SET hotel_owner_report_last_date = %s WHERE id = %s", previous, company.id))
            company.invalidate_recordset(['hotel_owner_report_last_date'])
            return []
        return recipients


class ReportHotelOwner(models.AbstractModel):
    _name = 'report.hotel_base.report_owner'
    _description = 'Owner Report (PDF)'

    @api.model
    def _get_report_values(self, docids, data=None):
        company = self.env['res.company'].browse(docids[:1])
        return {'o': self.env['hotel.owner.report']._for(company)._report_values()}
