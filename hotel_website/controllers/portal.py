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
            values['hotel_booking_count'] = request.env['hotel.booking'].search_count([('state', '!=', 'draft')])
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
        bookings = bookings.filtered(lambda booking: booking.folio_id or booking.state == 'draft')
        upcoming = bookings.filtered(lambda booking: booking.state in ('draft', 'confirmed', 'checked_in')).sorted('check_in')
        return request.render('hotel_website.my_bookings', hotel_values(
            upcoming=upcoming, past=bookings - upcoming, page_name='hotel_bookings'))

    @http.route('/my/bookings/<int:booking_id>', type='http', auth='public', website=True, sitemap=False)
    def my_booking(self, booking_id, access_token=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        return request.render('hotel_website.my_booking', hotel_values(
            checkin_open=booking._hotel_online_checkin_open(),
            booking=booking, token=booking._portal_ensure_token(), to_pay=booking._hotel_amount_to_pay(),
            can_cancel=booking.state == 'confirmed', cancelled=request.params.get('cancelled'),
            preview=booking._website_cancel_preview() if booking.state == 'confirmed' else {},
            invoices=booking.folio_id.invoice_ids.filtered(lambda move: move.state == 'posted'),
            page_name='hotel_bookings'))

    @http.route('/my/bookings/<int:booking_id>/cancel', type='http', auth='public', website=True, methods=['POST'])
    def my_booking_cancel(self, booking_id, access_token=None, charge=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        url = f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}'
        # Cancel only at the charge the guest agreed to: it can change at midnight.
        if booking.state != 'confirmed' or charge != f"{booking._website_cancel_preview()['charge']:.2f}":
            return request.redirect(url)
        booking.action_cancel()
        booking.message_post(body=request.env._("Cancelled by the guest on the website."))
        return request.redirect(url + '&cancelled=1')

    @http.route('/my/bookings/<int:booking_id>/<string:document>.pdf', type='http', auth='public', website=True, sitemap=False)
    def my_booking_document(self, booking_id, document, access_token=None, invoice_id=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        if document == 'invoice':
            invoice = booking.folio_id.invoice_ids.filtered(
                lambda move: str(move.id) == invoice_id and move.state == 'posted' and move.partner_id == booking.partner_id)
            if not invoice:
                raise NotFound()
            return self._show_report(invoice, 'pdf', 'account.account_invoices', download=True)
        if document not in DOCUMENTS:
            raise NotFound()
        return self._show_report(booking, 'pdf', DOCUMENTS[document], download=True)

    # ------------------------------------------------------------------
    # Online check-in: 1. details and ID, 2. sign the registration card
    # ------------------------------------------------------------------
    @http.route('/my/bookings/<int:booking_id>/checkin', type='http', auth='public', website=True, sitemap=False,
                methods=['GET', 'POST'])
    def my_booking_checkin(self, booking_id, access_token=None, **post):
        booking = self._hotel_booking(booking_id, access_token)
        token = booking._portal_ensure_token()
        if booking.online_checkin_date:
            return request.redirect(f'/my/bookings/{booking.id}?access_token={token}')
        errors = {}
        if request.httprequest.method == 'POST' and booking._hotel_online_checkin_open():
            upload = request.httprequest.files.get('id_document')
            errors = booking._website_checkin_save(post, upload and upload.read())
            if not errors:
                return request.redirect(f'/my/bookings/{booking.id}/checkin/sign?access_token={token}')
        form = booking._website_checkin_form()
        if post:
            form.update(post, guests=[post.get(f'guest_{index}', '') for index in range(1, booking.adults)])
        return request.render('hotel_website.checkin', hotel_values(
            booking=booking, token=token, errors=errors, form=form,
            on_file=booking._website_on_file(), open=booking._hotel_online_checkin_open(),
            opens=booking._website_checkin_opens(), countries=request.env['res.country'].sudo().search([]),
            id_types=booking.partner_id._fields['hotel_id_type']._description_selection(request.env),
            page_name='hotel_bookings'))

    @http.route('/my/bookings/<int:booking_id>/checkin/sign', type='http', auth='public', website=True, sitemap=False)
    def my_booking_checkin_card(self, booking_id, access_token=None, **kwargs):
        booking = self._hotel_booking(booking_id, access_token)
        token = booking._portal_ensure_token()
        if booking.online_checkin_date or not booking._hotel_online_checkin_open() or not booking.partner_id.hotel_id_number:
            return request.redirect(f'/my/bookings/{booking.id}/checkin?access_token={token}')
        return request.render('hotel_website.checkin_sign', hotel_values(
            booking=booking, token=token, on_file=booking._website_on_file(), page_name='hotel_bookings'))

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
