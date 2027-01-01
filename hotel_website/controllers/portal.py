import json

from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal

from .main import hotel_values

DOCUMENTS = {
    'confirmation': 'hotel_base.action_report_hotel_booking_confirmation',
    'bill': 'hotel_base.action_report_hotel_bill',
}


class HotelPortal(CustomerPortal):

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'hotel_booking_count' in counters:
            values['hotel_booking_count'] = request.env['hotel.booking'].search_count(
                [('state', '!=', 'draft'), '|', ('group_id', '=', False), ('group_guest_name', '!=', False)])
        if 'hotel_group_count' in counters:
            values['hotel_group_count'] = request.env['hotel.group'].sudo().search_count(
                [('partner_id', '=', request.env.user.partner_id.id)])
        if 'hotel_reservation_count' in counters:
            values['hotel_reservation_count'] = len(request.env.user.partner_id._hotel_reservations().filtered(
                lambda reservation: reservation.state == 'confirmed'))
        return values

    def _hotel_booking(self, booking_id, access_token):
        try:
            return self._document_check_access('hotel.booking', booking_id, access_token)
        except (AccessError, MissingError):
            raise NotFound()

    @http.route('/my/bookings', type='http', auth='user', website=True)
    def my_bookings(self, **kwargs):
        bookings = request.env['hotel.booking'].search([
            ('partner_id', 'child_of', request.env.user.partner_id.commercial_partner_id.id)]).sudo()
        # rooms of a group without a guest of their own are on the organiser's group page
        bookings = bookings.filtered(lambda booking: (booking.group_guest_name or not booking.group_id)
                                     and (booking.folio_id or booking.state == 'draft' and not booking.group_id))
        upcoming = bookings.filtered(lambda booking: booking.state in ('draft', 'confirmed', 'checked_in')).sorted('check_in')
        return request.render('hotel_website.my_bookings', hotel_values(
            upcoming=upcoming, past=bookings - upcoming, page_name='hotel_bookings'))

    @http.route('/my/bookings/<int:booking_id>/<string:document>.pdf', type='http', auth='public', website=True, sitemap=False)
    def my_booking_document(self, booking_id, document, access_token=None, invoice_id=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        if document == 'invoice':
            invoice = booking._hotel_guest_invoices().filtered(lambda move: str(move.id) == invoice_id)
            if not invoice:
                raise NotFound()
            return self._show_report(invoice, 'pdf', 'account.account_invoices', download=True)
        if document not in DOCUMENTS:
            raise NotFound()
        return self._show_report(booking, 'pdf', DOCUMENTS[document], download=True)

    # ------------------------------------------------------------------
    # Online check-in: 1. details and ID, 2. the papers of each guest from abroad, 3. sign the registration card
    # ------------------------------------------------------------------
    def _hotel_checkin_page(self, template, booking, **values):
        story = booking._hotel_sky_story()
        return request.render(template, hotel_values(
            booking=booking, token=booking._portal_ensure_token(), lantern=booking._hotel_lantern(),
            story=story, story_json=json.dumps(story), travellers=booking._website_travellers(),
            page_name='hotel_bookings', **values))

    def _hotel_checkin_next(self, booking, number):
        """Where the guest goes after step ``number`` (0: the details)."""
        step = f'traveller/{number + 1}' if number < len(booking._website_travellers()) else 'sign'
        return request.redirect(f'/my/bookings/{booking.id}/checkin/{step}?access_token={booking._portal_ensure_token()}')

    @http.route('/my/bookings/<int:booking_id>/checkin', type='http', auth='public', website=True, sitemap=False,
                methods=['GET', 'POST'])
    def my_booking_checkin(self, booking_id, access_token=None, **post):
        booking = self._hotel_booking(booking_id, access_token)
        if booking.online_checkin_date:
            return request.redirect(f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}')
        errors = {}
        if request.httprequest.method == 'POST' and booking._hotel_online_checkin_open():
            upload = request.httprequest.files.get('id_document')
            errors = booking._website_checkin_save(post, upload and upload.read())
            if not errors:
                return self._hotel_checkin_next(booking, 0)
        form = booking._website_checkin_form()
        if post:
            form.update(post, guests=[(post.get(f'guest_{index}', ''), post.get(f'nationality_{index}', ''))
                                      for index in range(1, booking.adults)])
        # The hours from this guest's check-in on, and what they told us before in their own words
        ready = fields.Datetime.context_timestamp(booking._hotel_tz(), booking.check_in).hour
        slots = [f'{hour:02}:00 - {(hour + 1) % 24:02}:00' for hour in range(ready, 24)]
        if form['arrival_time'] and form['arrival_time'] not in slots:
            slots.insert(0, form['arrival_time'])
        return self._hotel_checkin_page(
            'hotel_website.checkin', booking, errors=errors, form=form, slots=slots,
            on_file=booking._website_on_file(), open=booking._hotel_online_checkin_open(),
            opens=booking._website_checkin_opens(), countries=request.env['res.country'].sudo().search([]),
            id_types=booking.partner_id._fields['hotel_id_type']._description_selection(request.env))

    @http.route('/my/bookings/<int:booking_id>/checkin/traveller/<int:number>', type='http', auth='public', website=True,
                sitemap=False, methods=['GET', 'POST'])
    def my_booking_checkin_traveller(self, booking_id, number, access_token=None, **post):
        booking = self._hotel_booking(booking_id, access_token)
        if booking.online_checkin_date or not booking._hotel_online_checkin_open() \
                or not booking.partner_id.hotel_id_number or not 0 < number <= len(booking._website_travellers()):
            return request.redirect(f'/my/bookings/{booking.id}/checkin?access_token={booking._portal_ensure_token()}')
        errors = {}
        if request.httprequest.method == 'POST':
            upload = request.httprequest.files.get('id_document')
            errors = booking._website_traveller_save(number, post, upload and upload.read())
            if not errors:
                return self._hotel_checkin_next(booking, number)
        return self._hotel_checkin_page(
            'hotel_website.checkin_traveller', booking, errors=errors, post=post,
            page=booking._website_traveller(number))

    @http.route('/my/bookings/<int:booking_id>/checkin/sign', type='http', auth='public', website=True, sitemap=False,
                methods=['GET'])  # the signature is posted to the same address, as JSON
    def my_booking_checkin_card(self, booking_id, access_token=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        token = booking._portal_ensure_token()
        if booking.online_checkin_date or not booking._hotel_online_checkin_open() or not booking.partner_id.hotel_id_number:
            return request.redirect(f'/my/bookings/{booking.id}/checkin?access_token={token}')
        if number := booking._website_traveller_missing():
            return request.redirect(f'/my/bookings/{booking.id}/checkin/traveller/{number}?access_token={token}')
        return self._hotel_checkin_page('hotel_website.checkin_sign', booking, on_file=booking._website_on_file())

    @http.route('/my/bookings/<int:booking_id>/checkin/sign', type='jsonrpc', auth='public', website=True)
    def my_booking_checkin_sign(self, booking_id, access_token=None, name=None, signature=None):
        access_token = access_token or request.httprequest.args.get('access_token')
        booking = self._hotel_booking(booking_id, access_token)
        if error := booking._website_checkin_sign(name, signature):
            return {'error': error}
        return {'force_refresh': True,
                'redirect_url': f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}'}

    # ------------------------------------------------------------------
    # Review after the stay: stars and a few words, for the hotel's managers
    # ------------------------------------------------------------------
    @http.route('/my/bookings/<int:booking_id>/review', type='http', auth='public', website=True, sitemap=False,
                methods=['GET', 'POST'])
    def my_booking_review(self, booking_id, access_token=None, rating=None, review=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        error = False
        if request.httprequest.method == 'POST' and booking.state == 'checked_out' and not booking.review_date:
            if rating in ('1', '2', '3', '4', '5'):
                booking.write({'review_rating': rating, 'review_text': (review or '').strip()[:5000] or False,
                               'review_date': fields.Datetime.now()})
            else:
                error = True
        return request.render('hotel_website.review', hotel_values(
            booking=booking, token=booking._portal_ensure_token(), error=error, review=review or '',
            page_name='hotel_bookings'))
