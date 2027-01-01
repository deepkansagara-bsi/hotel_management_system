"""Gift vouchers, stay points and friends' codes on the website."""
from urllib.parse import urlencode

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.http import request
from odoo.tools import format_date

from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.hotel_base.models.hotel_voucher import VOUCHER_MAX, VOUCHER_MIN

from .main import AMOUNTS, hotel_values, keep_typed, typed


def take_code(code):
    """Keep a voucher or a friend's code of this visit until the booking is made. Returns why it cannot be used, or ''."""
    Booking = request.env['hotel.booking'].sudo()
    user = request.env.user
    partner = request.env['res.partner'].sudo() if user._is_public() else user.partner_id.sudo()
    kind, record, refusal = Booking._hotel_code(code, partner, request.env.company)
    if kind:
        request.session[f'hotel_{kind}'] = record.code if kind == 'voucher' else record.hotel_referral_code
    return refusal


def code_notes():
    """What the codes of this visit will do, in words."""
    env, company = request.env, request.env.company.sudo()
    _, notes = env._, []
    card = env['loyalty.card']._hotel_find(request.session.get('hotel_voucher'), company)
    if card:
        notes.append(_("Voucher %(code)s (%(value)s): taken off when you pay.", code=card.code, value=card.hotel_value_label))
    if friend := env['res.partner']._hotel_friend(request.session.get('hotel_friend')):
        notes.append(_(
            "Invited by %(name)s: you both get %(points)s points after your first stay with us.",
            name=(friend.name or '').split(' ')[0], points=company.hotel_referral_points))
    return notes


def use_codes(booking):
    """Put the codes of this visit on a new booking. A voucher that was spent meanwhile is left out: the payment page
    shows what is really to pay."""
    partner = booking.partner_id
    kind, friend, _refusal = booking._hotel_code(request.session.get('hotel_friend'), partner, booking.company_id)
    if kind == 'friend':
        booking.referred_by_id = friend
    if card := request.env['loyalty.card']._hotel_find(request.session.get('hotel_voucher'), booking.company_id):
        try:
            with request.env.cr.savepoint():
                booking._hotel_use_card(card)
        except UserError as error:
            request.session['hotel_reward_says'] = {'booking': booking.id, 'text': error.args[0], 'bad': True}


class HotelRewards(CustomerPortal):

    # ------------------------------------------------------------------
    # Gift vouchers
    # ------------------------------------------------------------------
    @http.route('/vouchers', type='http', auth='public', website=True, sitemap=True, methods=['GET', 'POST'])
    def vouchers(self, **post):
        company, _ = request.env.company, request.env._
        error = None
        sold = request.env['loyalty.program']._hotel_program('gift', company).active
        if request.httprequest.method == 'POST':
            keep_typed('voucher', post, ('amount', 'other', 'to_name', 'email', 'message'))
            if request.env.user._is_public():
                return request.redirect_query('/web/login', {'redirect': '/vouchers'})
            if request.env.user._hotel_must_confirm_email():
                return request.redirect_query('/my/confirm-email', {'redirect': '/vouchers'})
            asked = (post.get('other') or post.get('amount') or '').strip()
            try:
                amount = company.currency_id.round(float(asked))
            except ValueError:
                amount = 0.0
            try:
                order = request.env['sale.order']._hotel_new_voucher(
                    company, request.env.user.partner_id, amount, post.get('to_name'), post.get('email'), post.get('message'))
                request.session.pop('hotel_typed_voucher', None)
                return request.redirect(order.get_portal_url())
            except UserError as refusal:
                error = refusal.args[0]
        return request.render('hotel_website.vouchers', hotel_values(
            amounts=AMOUNTS, low=int(VOUCHER_MIN), high=int(VOUCHER_MAX), error=error, post=typed('voucher', post), sold=sold,
            money=company._hotel_money))

    # ------------------------------------------------------------------
    # My points
    # ------------------------------------------------------------------
    @http.route('/my/points', type='http', auth='user', website=True)
    def my_points(self, **kwargs):
        company, partner = request.env.company.sudo(), request.env.user.partner_id
        balance = partner._hotel_points()
        mine = [('partner_id', '=', partner.id)]
        # a voucher code is money: by email only to somebody who has shown that the address is theirs
        email = partner.email_normalized
        if email and email == request.env.user.sudo().hotel_confirmed_email:
            mine = ['|', *mine, ('hotel_to_email', '=', email)]
        cards = request.env['loyalty.card'].sudo().search(
            [('hotel_kind', 'in', ('gift', 'offer')), ('company_id', '=', company.id), *mine])
        return request.render('hotel_website.my_points', hotel_values(
            member=partner.sudo(), balance=balance, history=balance['card'].history_ids[:30], vouchers=cards,
            company=company,
            money=company._hotel_money,
            day=lambda value: format_date(request.env, value, date_format='d MMM y'),
            share=f"{partner.get_base_url()}/book?{urlencode({'friend': partner.hotel_referral_code})}",
            page_name='hotel_points'))

    @http.route('/my/offers', type='http', auth='user', website=True, methods=['POST'])
    def my_offers(self, yes=None, **post):
        partner = request.env.user.partner_id.sudo()
        if yes:
            partner.hotel_wants_offers = True
        else:
            partner._hotel_offers_stop()
        return request.redirect('/my/points#p_offers')

    # ------------------------------------------------------------------
    # Points and vouchers on a booking: from the payment page and the stay page
    # ------------------------------------------------------------------
    @http.route('/book/<int:booking_id>/rewards', type='http', auth='public', website=True, methods=['POST'])
    def rewards(self, booking_id, access_token=None, back='stay', code='', points=None, **kwargs):
        try:
            booking = self._document_check_access('hotel.booking', booking_id, access_token)
        except (AccessError, MissingError):
            raise NotFound() from None
        _ = request.env._
        try:
            with request.env.cr.savepoint():
                if points:
                    # Points belong to the guest: a link to the booking is not enough to spend them
                    if request.env.user.partner_id != booking.partner_id:
                        raise UserError(_("Log in with your own account to use your points."))
                    card = booking.partner_id.with_company(booking.company_id).sudo()._hotel_points()['card']
                    if not card:
                        raise UserError(_("There are no points to use."))
                else:
                    kind, card, refusal = booking._hotel_code(code, booking.partner_id, booking.company_id)
                    if kind != 'voucher':
                        raise UserError(refusal or _("A friend's code is typed while booking, on the details page."))
                amount = booking._hotel_use_card(card)
            says, bad = _("%s taken off your bill.", booking._hotel_money(amount)), False
        except UserError as error:
            says, bad = error.args[0], True
        token = booking._portal_ensure_token()
        key = 'hotel_reward_says' if back == 'pay' else 'hotel_says'
        request.session[key] = {'booking': booking.id, 'text': says, 'bad': bad}
        if back == 'pay':
            return request.redirect(f'/book/{booking.id}/pay?access_token={token}')
        return request.redirect(f'/my/bookings/{booking.id}?access_token={token}#points')


class HotelSignup(AuthSignupHome):

    def do_signup(self, qcontext, *args, **kwargs):
        super().do_signup(qcontext, *args, **kwargs)
        if request.params.get('hotel_offers'):
            request.env['res.users'].sudo().search([('login', '=', qcontext.get('login'))]).partner_id.hotel_wants_offers = True
