"""The guest's companion: one page that lives with the stay, and what the guest does on it."""
import base64
import json
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import fields, http
from odoo.exceptions import UserError
from odoo.http import request

from odoo.addons.hotel_base.tools import lantern, sky

from .main import hotel_values
from .portal import HotelPortal
from .stay import _day

LEAVING_MINUTES = 30  # paying the bill at the last minute does not make a guest late


class HotelCompanion(HotelPortal):

    def _companion(self, booking, says='', bad=False, anchor='', **params):
        """Back to the page, which says ``says`` once."""
        if says:
            request.session['hotel_says'] = {'booking': booking.id, 'text': says, 'bad': bad}
        query = ''.join(f'&{name}={value}' for name, value in params.items())
        return request.redirect(f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}{query}#{anchor}')

    def _leaving_at(self, booking):
        """When this guest started to check out, for a while; else now."""
        now = fields.Datetime.now()
        started = fields.Datetime.to_datetime((request.session.get('hotel_leaving') or {}).get(str(booking.id)))
        return started if started and now - timedelta(minutes=LEAVING_MINUTES) < started else now

    def _wifi_code(self, company):
        """QR code that joins the Wi-Fi, for the other phones in the room."""
        def safe(text):
            return re.sub(r'([\\;,:"])', r'\\\1', text)
        network, password = company.hotel_wifi_name, company.hotel_wifi_password
        text = f"WIFI:T:{'WPA' if password else 'nopass'};S:{safe(network)};P:{safe(password or '')};;"
        return 'data:image/png;base64,' + base64.b64encode(
            request.env['ir.actions.report'].sudo().barcode('QR', text, width=360, height=360)).decode()

    def _companion_values(self, booking, params):
        """Everything the page shows. Wi-Fi and the room's own links only while the guest is in house."""
        token = booking._portal_ensure_token()
        # The page follows the hotel's clock and language of the visitor
        values = hotel_values()
        company, stage = values['hotel_company'], booking._website_stage()
        booking = booking._hotel_tz()
        now = fields.Datetime.now()
        local_now = fields.Datetime.context_timestamp(booking, now)
        story, today = booking._hotel_sky_story(), local_now.date()
        days = {day['date']: day for day in [
            *(sky.day_sky(request.env, booking.company_id, today + timedelta(days=offset)) for offset in (0, 1)), *story['days']]}
        sun = days[today.isoformat()]
        links, in_house = booking._hotel_guest_links(), stage in ('house', 'leaving')
        mode, why = booking._website_change_rules()
        change = booking._website_change(_day(params.get('first')), _day(params.get('last'))) if params.get('last') and mode else {}
        # In house what was taken is on the bill
        kept = [{**taken, 'can_undo': booking._website_can_undo(taken)} for taken in booking.offers_taken or [] if stage == 'ahead']
        says = request.session.get('hotel_says') or {}
        if says.get('booking') == booking.id:
            del request.session['hotel_says']
        return {
            **values, 'booking': booking, 'token': token, 'query': f'?access_token={token}', 'page_name': 'hotel_bookings',
            'stage': stage, 'days_to_go': booking._website_days_to(booking.check_in), 'today': today,
            'arrives': fields.Datetime.context_timestamp(booking, booking.check_in),
            'leaves': fields.Datetime.context_timestamp(booking, booking.check_out), 'hour': local_now.hour, 'first_name': (booking.partner_id.name or '').split(' ')[0],
            'story': json.dumps(story), 'days': json.dumps([days[day] for day in sorted(days)]), 'sun': sun, 'local_now': f'{local_now:%H:%M}',
            'light': 'day' if (sun['sunrise'] or '06:00') <= f'{local_now:%H:%M}' < (sun['sunset'] or '18:00') else 'night',
            'lantern': booking._hotel_lantern(), 'lantern_svg': Markup(lantern.svg(booking._hotel_lantern_key())),
            'checkin_open': booking._hotel_online_checkin_open(), 'checkin_opens': booking._website_checkin_opens(),
            'room_ready': booking.state == 'confirmed' and booking.check_in <= now and booking.line_ids.room_id
            and all(state in ('clean', 'inspected') for state in booking.line_ids.room_id.mapped('housekeeping_state')),
            'overdue': stage == 'leaving' and booking._website_days_to(booking.check_out) < 0,
            'late': stage == 'leaving' and now > booking.check_out, 'late_price': booking._website_late_price() if in_house else 0,
            'offers': booking._website_offers(), 'kept': kept,
            'bill': booking._website_bill(self._leaving_at(booking)), 'outlets': booking._hotel_open_outlets() if in_house else [],
            'unbilled': booking._hotel_unbilled(),
            'mode': mode, 'why': why, 'change': change,
            'preview': booking._website_cancel_preview()
            if booking.state == 'confirmed' and not booking._hotel_group_pays() else {},
            'links': links, 'wifi_code': self._wifi_code(company) if in_house and company.hotel_wifi_name else '',
            'companions': booking.guest_ids.mapped('name'),
            'invoices': booking._hotel_guest_invoices(),
            'requests': booking._hotel_request_page() if in_house else {},
            'requests_url': f'/my/bookings/{booking.id}/requests/{token}',
            'can_report': stage in ('leaving', 'after'),
            # What was reported here, and what the hotel wrote to the guest about
            'lost': request.env['hotel.lost.item'].sudo().search([
                ('booking_id', '=', booking.id), ('state', 'in', ('reported', 'told', 'returned', 'sent'))]),
            'says': says if says.get('booking') == booking.id else {},
        }

    @http.route('/my/bookings/<int:booking_id>', type='http', auth='public', website=True, sitemap=False)
    def my_booking(self, booking_id, access_token=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        return request.render('hotel_website.stay_page', self._companion_values(booking, kwargs))

    @http.route('/my/bookings/<int:booking_id>/cancel', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_cancel(self, booking_id, access_token=None, charge=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        # Cancel only at the charge the guest agreed to: it can change at midnight.
        if booking._hotel_group_pays():
            return self._companion(booking, request.env._("Your room is part of a group. Please talk to the organiser or the front desk."),
                                   bad=True, anchor='dates')
        if booking.state != 'confirmed' or charge != f"{booking._website_cancel_preview()['charge']:.2f}":
            return self._companion(booking, request.env._("The cancellation charge has just changed. Please look at it once more."),
                                   bad=True, anchor='dates')
        booking.action_cancel()
        booking._website_tell('cancel', request.env._("Booking cancelled online"), request.env._("cancelled the booking"), tone='warning')
        return self._companion(booking)

    # ------------------------------------------------------------------
    # Offers, other dates, the hour of arrival
    # ------------------------------------------------------------------
    @http.route('/my/bookings/<int:booking_id>/offer', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_offer(self, booking_id, access_token=None, key='', amount='', undo=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        error = booking._website_undo_offer(key) if undo else booking._website_take_offer(key, amount)
        done = request.env._("Given back. Your bill is as it was.") if undo else request.env._("It's yours. We have added it to your stay.")
        return self._companion(booking, error or done, bad=bool(error), anchor='offers')

    @http.route('/my/bookings/<int:booking_id>/nights', type='jsonrpc', auth='public', website=True)
    def my_booking_nights(self, booking_id, access_token, month):
        """The nights of a month with their moon, and which of them are free for this booking."""
        booking = self._hotel_booking(booking_id, access_token)
        today, first = fields.Date.context_today(booking._hotel_tz()), _day(month)
        if not first or not booking._website_change_rules()[0]:
            return []
        first = min(max(first, today), today + timedelta(days=540)).replace(day=1)
        last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        free = booking._website_free_nights(max(first, today), last) if last >= today else []
        return [{**sky.day_sky(request.env, booking.company_id, day), 'free': day in free}
                for day in (first + timedelta(days=offset) for offset in range((last - first).days + 1))]

    @http.route('/my/bookings/<int:booking_id>/dates/quote', type='jsonrpc', auth='public', website=True)
    def my_booking_dates_quote(self, booking_id, access_token, first, last):
        """What other dates cost: ready to show, with the sky over them."""
        booking = self._hotel_booking(booking_id, access_token)._hotel_tz()
        change = booking._website_change(_day(first), _day(last))
        result = {'html': request.env['ir.qweb']._render('hotel_website.stay_change', {
            'booking': booking, 'change': change, 'token': booking.access_token, 'csrf_token': request.csrf_token()})}
        if moves := change.get('moves'):
            start, end = min(move[1] for move in moves.values()), max(move[2] for move in moves.values())
            result['story'] = sky.story(request.env, booking.company_id, start, end, [
                {**moment, 'at': {'arrival': start, 'departure': end}[moment['key']]}
                for moment in booking._hotel_moments() if moment['key'] in ('arrival', 'departure')])
        return result

    @http.route('/my/bookings/<int:booking_id>/dates', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_dates(self, booking_id, access_token=None, first=None, last=None, difference=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        if difference is None:  # without JavaScript: first look at the price
            return self._companion(booking, anchor='dates', first=_day(first) or '', last=_day(last) or '')
        error = booking._website_change_dates(_day(first), _day(last), difference)
        done = request.env._("Your new dates are booked.")
        return self._companion(booking, error or done, bad=bool(error), anchor='dates')

    @http.route('/my/bookings/<int:booking_id>/arrival', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_arrival(self, booking_id, access_token=None, arrival_time='', **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        arrival_time = arrival_time.strip()[:40]
        if booking.state == 'confirmed' and arrival_time:
            booking.arrival_time = arrival_time
            booking._website_tell('arrival', request.env._("Arrival time"), request.env._("arrives %s", arrival_time), tone='info')
        return self._companion(booking, request.env._("Thank you, the front desk knows."), anchor='arrival')

    # ------------------------------------------------------------------
    # Requests to the staff (template hotel_base.guest_requests and its JavaScript)
    # ------------------------------------------------------------------
    @http.route('/my/bookings/<int:booking_id>/requests/<string:access_token>', type='jsonrpc', auth='public', website=True)
    def my_booking_requests(self, booking_id, access_token):
        return self._hotel_booking(booking_id, access_token)._hotel_request_page()

    @http.route('/my/bookings/<int:booking_id>/requests/<string:access_token>/submit', type='jsonrpc', auth='public', website=True)
    def my_booking_request(self, booking_id, access_token, type_id, quantity=1, note='', wanted_at=None, room_id=None):
        booking = self._hotel_booking(booking_id, access_token)
        booking._hotel_request_submit(type_id, quantity, note, wanted_at, room_id)
        return booking._hotel_request_page()

    @http.route('/my/bookings/<int:booking_id>/requests/<string:access_token>/cancel', type='jsonrpc', auth='public', website=True)
    def my_booking_request_cancel(self, booking_id, access_token, request_id):
        booking = self._hotel_booking(booking_id, access_token)
        booking._hotel_request_cancel(request_id)
        return booking._hotel_request_page()

    # ------------------------------------------------------------------
    # Leaving
    # ------------------------------------------------------------------
    @http.route('/my/bookings/<int:booking_id>/checkout', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_checkout(self, booking_id, access_token=None, due='', **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        leaving_at = self._leaving_at(booking)
        try:
            with request.env.cr.savepoint():
                step, message = booking._website_checkout(due, leaving_at)
        except UserError as error:
            step, message = 'look', error.args[0]
        if step == 'pay':
            request.session['hotel_leaving'] = {str(booking.id): fields.Datetime.to_string(leaving_at)}
            return request.redirect(f'/book/{booking.id}/pay?access_token={booking._portal_ensure_token()}')
        return self._companion(booking, message, bad=True, anchor='leave' if message else '')

    @http.route('/my/bookings/<int:booking_id>/lost', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_lost(self, booking_id, access_token=None, name='', description='', **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        try:
            request.env['hotel.lost.item'].sudo()._hotel_report_lost(booking, name, description)
        except UserError as error:
            return self._companion(booking, error.args[0], bad=True, anchor='lost')
        return self._companion(booking, request.env._("We are looking for it, and will write to you."), anchor='lost')
