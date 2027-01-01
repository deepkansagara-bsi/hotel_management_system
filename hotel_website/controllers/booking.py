from urllib.parse import urlencode

from markupsafe import Markup
from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import AccessDenied, AccessError, MissingError, ValidationError
from odoo.http import request
from odoo.tools import consteq, email_normalize, format_date

from odoo.addons.hotel_base.tools import lantern
from odoo.addons.payment.controllers.portal import PaymentPortal

from .main import hotel_values
from .rewards import code_notes, take_code, use_codes
from .stay import Selection, Stay

WAITLIST_MAX = 5  # stays one guest can wait for
GUEST_FIELDS = ('name', 'email', 'phone', 'country_id', 'arrival_time', 'requests')


class HotelBooking(PaymentPortal):

    # ------------------------------------------------------------------
    # 1. Results  2. Extras  3. Guest details
    # ------------------------------------------------------------------
    @http.route('/book', type='http', auth='public', website=True, sitemap=False)
    def results(self, **kwargs):
        if friend := request.params.get('friend'):  # a friend's link: /book?friend=CODE
            take_code(friend)
        stay = Stay(request.env, request.params)
        offers = stay.offers(partner=self._tax_partner(self._default_guest()))
        sellable = [offer for offer in offers if offer['sellable'] and offer['rates']]
        full = [offer['room_type'] for offer in sellable if offer['fits'] and not offer['free'] and not offer['rule']]
        return request.render('hotel_website.results', hotel_values(
            stay=stay, full=full, wait=request.params.get('wait'), guest=self._default_guest(), errors={}, offers=[offer for offer in offers if stay.bookable(offer) or (offer['rule'] and offer['fits'] and offer['free'])],
            closed=not sellable, too_many=not any(offer['fits'] for offer in sellable),
            sold=request.params.get('sold'), expired=request.params.get('expired'), story=stay.story(), code_notes=code_notes()))

    @http.route('/book/sky', type='jsonrpc', auth='public', website=True, readonly=True)
    def stay_sky(self, params):
        """The sky of the dates in the search bar, for a ribbon on the same page (static/src/js/booking.js)."""
        return Stay(request.env, params).story()

    def _own_hold(self):
        """The unpaid booking this guest holds from an earlier attempt in this session."""
        booking = request.env['hotel.booking'].sudo().browse(request.session.get('hotel_booking_id') or 0).exists()
        return booking.filtered(lambda hold: hold.state == 'draft' and not hold.payment_transaction_ids.filtered(
            lambda tx: tx.state in ('pending', 'authorized', 'done')))

    def _selection(self, params=None):
        params = params or request.params
        stay = Stay(request.env, params, own_hold=self._own_hold())
        return stay, Selection(stay, params)

    @http.route('/book/extras', type='http', auth='public', website=True, sitemap=False)
    def extras(self, **kwargs):
        stay, selection = self._selection()
        if not selection.valid or not selection.available():
            return request.redirect(stay.url('/book', sold=int(selection.valid)))
        if not selection.addons:
            return request.redirect(selection.url('/book/details'))
        return request.render('hotel_website.extras', hotel_values(
            stay=stay, selection=selection, quote=selection.quote(self._tax_partner(self._default_guest())), step=2, story=stay.story(selection.moments())))

    @http.route('/book/details', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def details(self, **post):
        """The step that makes the booking, for signed-in guests with a confirmed email only. Not ``auth='user'``: that would empty the session, and with
        it the room held and the details given so far."""
        if request.env.user._is_public():
            return request.redirect_query('/web/login', {'redirect': request.httprequest.full_path})
        if request.env.user._hotel_must_confirm_email():
            return request.redirect_query('/my/confirm-email', {'redirect': request.httprequest.full_path})
        # One field takes a rate code, a voucher or a friend's code. The last two are kept aside: the address keeps the rate code.
        typed = (post.get('code') or '').strip()[:40] if request.httprequest.method == 'POST' else ''
        Rate = request.env['product.pricelist'].sudo()
        other = bool(typed) and not Rate._hotel_promo_rate(typed)
        params = {**request.params, 'code': request.httprequest.args.get('code', '')} if other else request.params
        stay, selection = self._selection(params)
        if not selection.valid or not selection.available():
            return request.redirect(stay.url('/book', sold=int(selection.valid)))
        # typed again after going back: the voucher is already held for this guest, so it is not checked a second time
        promo_error = take_code(typed) if other and typed.upper() != request.session.get('hotel_voucher') else None
        if 'apply_code' in post and not other:
            if promo := Rate._hotel_promo_rate(typed):
                selection = Selection(stay, {**params, 'rate': promo.id})
        guest, errors = self._default_guest(), {}
        if request.httprequest.method == 'POST':
            guest = {key: (post.get(key) or '').strip()[:2000 if key == 'requests' else 120] for key in GUEST_FIELDS} | self._account()
            request.session['hotel_guest'] = guest  # kept if the guest comes back or the payment fails
            errors = {} if 'apply_code' in post else self._check_guest(guest, post)
            if promo_error and 'apply_code' not in post:
                errors['code'] = promo_error  # not booked with a code that does nothing
            if not errors and 'apply_code' not in post and not selection.taken:  # a room taken meanwhile: show the guest first
                try:
                    with request.env.cr.savepoint():
                        booking = self._hold(selection, guest)
                        if post.get('wants_offers'):
                            booking.partner_id.sudo().hotel_wants_offers = True
                    request.session['hotel_booking_id'] = booking.id
                    return request.redirect(f'/book/{booking.id}/pay?access_token={booking._portal_ensure_token()}')
                except ValidationError:
                    chosen = Selection(stay, params)
                    return request.redirect(chosen.url('/book/details') if chosen.taken and chosen.available() else stay.url('/book', sold=1))
        return request.render('hotel_website.details', hotel_values(
            stay=stay, selection=selection, quote=selection.quote(self._tax_partner(guest)), step=3, guest=guest, account=self._account(),
            story=stay.story(selection.moments(guest['arrival_time'])), expired=request.params.get('expired'), errors=errors, promo_error=promo_error, countries=request.env['res.country'].sudo().search([]), code_notes=code_notes()))

    @http.route('/book/quote', type='jsonrpc', auth='public', website=True, readonly=True)
    def quote(self, params, country_id=None, arrival_time=None):
        """Live booking summary and sky of the stay for the extras and details pages."""
        stay, selection = self._selection(params)
        if not selection.valid:
            return {'html': False}
        quote = selection.quote(self._tax_partner({'country_id': country_id} if country_id else self._default_guest()))
        return {
            'html': request.env['ir.qweb']._render('hotel_website.summary_body', {
                'stay': stay, 'selection': selection, 'quote': quote}),
            'total': stay.money(quote['total'], True),
            'story': stay.story(selection.moments(arrival_time)),
        }

    @http.route('/book/rooms', type='jsonrpc', auth='public', website=True, readonly=True)
    def rooms(self, params):
        """Floors, rooms and room types for the room picker, for the dates and guests in ``params``."""
        stay = Stay(request.env, params)
        env = stay.env
        offers = stay.offers(env['hotel.room.type'].search([('company_id', '=', env.company.id)]))
        bed_names = dict(env['hotel.room.type']._fields['bed_type']._description_selection(env))

        def beds(room_type):
            name = bed_names[room_type.bed_type]
            return env._("%s beds", name) if room_type.bed_type == 'twin' else env._("%s bed", name)
        unit = env._("a night") if stay.kind == 'night' else env._("for %s", stay.length_label)
        types = []
        for offer in offers:
            room_type, rates = offer['room_type'], offer['rates']
            best = min((rate['total'] for rate in rates), default=0)
            types.append({
                'id': room_type.id, 'name': room_type.name, 'tagline': room_type.website_tagline or '',
                'bookable': stay.bookable(offer), 'fits': offer['fits'], 'left': offer['free'], 'rooms': room_type.room_count,
                'rule': offer['rule'],
                'price': best, 'price_label': stay.money(best) if rates else '',
                'rate': stay.money(best / (stay.nights or 1)) if rates else '', 'unit': unit,
                'size': f'{room_type.size_sqm:g}', 'bed': beds(room_type) if room_type.bed_type else '', 'bed_type': room_type.bed_type or '',
                'adults': room_type.max_adults, 'children': room_type.max_children,
                'image': f'/web/image/hotel.room.type/{room_type.id}/image_512' if room_type.image_128 else '',
                'url': stay.url('/rooms/%s' % env['ir.http']._slug(room_type)),
                'rates': [{k: rate[k] for k in ('id', 'name', 'breakfast', 'refundable')} | {'total': stay.money(rate['total'])}
                          for rate in rates],
            })
        return {
            'error': stay.error, 'params': stay.params, 'dates': stay.dates_label, 'length': stay.length_label,
            'guests': stay.guests_label, 'types': types, 'floors': stay.floor_plan(offers) if types else [],
        }

    @http.route('/book/availability', type='jsonrpc', auth='public', website=True, readonly=True)
    def availability(self, params):
        """Price and availability per room type for the dates in the search bar (home page)."""
        stay = Stay(request.env, params)
        _ = request.env._
        rooms = {}
        for offer in stay.offers():
            best = min((rate['total'] for rate in offer['rates']), default=0)
            if stay.bookable(offer):
                label = _("Free for your dates: from %(price)s for %(length)s", price=stay.money(best), length=stay.length_label)
            elif not offer['sellable']:
                label = _("Not offered for day use")
            elif offer['rule']:
                label = offer['rule']
            elif not offer['fits']:
                label = _("Too small for %s", stay.guests_label)
            else:
                label = _("Fully booked for your dates")
            rooms[offer['room_type'].id] = {'ok': stay.bookable(offer), 'label': label}
        return {'error': stay.error, 'rooms': rooms}

    @http.route('/my/confirm-email', type='http', auth='user', website=True, sitemap=False, methods=['GET', 'POST'])
    def confirm_email(self, redirect='/my/bookings', code='', **post):
        """The guest types the code we emailed them, once. The first visit sends it; the page then sends a new one when asked."""
        _, user, error = request.env._, request.env.user, None
        again, typed = 'again' in post, request.httprequest.method == 'POST' and 'again' not in post
        try:
            if not user._hotel_must_confirm_email() or typed and user._hotel_confirm_email(code):
                return request.redirect(redirect)
            if typed:
                error = _("That is not the code. Take it from the newest email, or ask for a new one.")
            elif again or request.session.get('hotel_code_sent') != user.email:
                if user._hotel_send_email_code():
                    request.session['hotel_code_sent'] = user.email
                else:
                    error = _("We could not send the email just now. Try again in a few minutes, or call us and we book for you.")
        except AccessDenied as refusal:  # too many codes asked for or tried
            error = str(refusal)
        return request.render('hotel_website.confirm_email', hotel_values(redirect=redirect, error=error, again=again))

    def _account(self):
        """Name and email of the guest's account: their booking is always made in this name."""
        partner = request.env.user.partner_id.sudo()
        return {} if request.env.user._is_public() else {key: partner[key] for key in ('name', 'email') if partner[key]}

    def _default_guest(self):
        guest = dict.fromkeys(GUEST_FIELDS, '')
        guest['country_id'] = str(request.env.company.country_id.id or '')  # the hotel's own country
        user = request.env.user
        if not user._is_public():
            partner = user.partner_id
            guest.update(phone=partner.phone or '', country_id=str(partner.country_id.id or guest['country_id']))
        return {**guest, **(request.session.get('hotel_guest') or {}), **self._account()}

    def _tax_partner(self, guest):
        """Unsaved contact: only its country matters, to show the taxes the folio will charge. Every step counts with the country
        the details form starts with, so the total never jumps on the way."""
        country_id = str(guest.get('country_id') or '')
        return request.env['res.partner'].sudo().new({'country_id': int(country_id)}) if country_id.isdigit() \
            else request.env['res.partner'].sudo()

    def _check_guest(self, guest, post):
        _, errors = request.env._, {}
        if len(guest['name']) < 2:
            errors['name'] = _("Enter your full name.")
        if not email_normalize(guest['email']):
            errors['email'] = _("Enter a valid email address, like name@example.com.")
        if len([char for char in guest['phone'] if char.isdigit()]) < 6:
            errors['phone'] = _("Enter a phone number we can reach you on.")
        if not guest['country_id'].isdigit() or not request.env['res.country'].sudo().browse(int(guest['country_id'])).exists():
            errors['country_id'] = _("Choose your country.")
        if not post.get('accept_terms'):
            errors['accept_terms'] = _("Please accept the cancellation terms to continue.")
        if not errors and request.env['res.partner'].sudo().search_count([
                ('hotel_is_blacklisted', '=', True), '|', ('id', '=', request.env.user.partner_id.id),
                ('email_normalized', '=', email_normalize(guest['email']))], limit=1):
            errors['email'] = _("We can't take this booking online. Please contact the hotel.")
        return errors

    def _resume_url(self, booking, **extra):
        """Back to the same stay with the guest's details filled in: the details page while the room is still free, else the
        rooms of these dates."""
        request.session['hotel_guest'] = booking._website_guest_values()
        stay, selection = self._selection({key: str(value) for key, value in booking._website_stay_params().items()})
        if selection.valid and selection.available():
            return selection.url('/book/details', **extra)
        return stay.url('/book', sold=1, wait=selection.room_type.id)

    def _hold(self, selection, guest):
        """Hold the room for the guest, replacing a hold from an earlier attempt in this session."""
        self._own_hold().action_cancel()
        partner = request.env.user.partner_id.sudo()
        vals = {'email': guest['email'], 'phone': guest['phone'], 'country_id': int(guest['country_id'])}
        partner.write({key: value for key, value in vals.items() if not partner[key]})
        booking = selection.create_booking(partner, guest)
        use_codes(booking)
        return booking

    # ------------------------------------------------------------------
    # 4. Payment  5. Confirmation
    # ------------------------------------------------------------------
    def _booking(self, booking_id, access_token):
        try:
            return self._document_check_access('hotel.booking', booking_id, access_token)
        except (AccessError, MissingError):
            raise NotFound()

    def _payment_options(self, booking):
        """[(key, amount)] the guest can pay now. The deposit only exists before the booking is confirmed."""
        total = booking._hotel_amount_to_pay()
        options = [('full', total)]
        deposit = booking.currency_id.round(booking._website_deposit())
        if booking.state == 'draft' and booking.pricelist_id._hotel_is_refundable() and 0 < deposit < total:
            options.append(('deposit', deposit))
        return options

    @http.route('/book/<int:booking_id>/pay', type='http', auth='public', website=True, sitemap=False)
    def pay(self, booking_id, access_token=None, option='full', **kwargs):
        booking = self._booking(booking_id, access_token)
        portal_url = f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}'
        if booking.state == 'draft' and booking.hold_expiry and booking.hold_expiry < fields.Datetime.now():
            booking.action_cancel()
        if booking.state == 'cancelled' and not booking.folio_id:
            return request.redirect(self._resume_url(booking, expired=1))
        options = dict(self._payment_options(booking))
        if booking.state == 'draft' and not options['full'] and booking.hotel_rewards_held:  # points and vouchers pay it all
            booking.action_confirm()
            return request.redirect(f'/book/{booking.id}/confirmed?access_token={booking._portal_ensure_token()}')
        if booking.state not in ('draft', 'confirmed', 'checked_in') or not options['full']:
            return request.redirect(portal_url)
        option = option if option in options else 'full'
        amount, currency, partner = options[option], booking.currency_id, booking.partner_id
        Provider = request.env['payment.provider'].sudo()
        providers = Provider._get_compatible_providers(booking.company_id.id, partner.id, amount, currency_id=currency.id)
        methods = request.env['payment.method'].sudo()._get_compatible_payment_methods(
            providers.ids, partner.id, currency_id=currency.id)
        last_tx = booking.payment_transaction_ids.sorted('id')[-1:]
        minutes_left = max(int((booking.hold_expiry - fields.Datetime.now()).total_seconds() // 60), 1) \
            if booking.state == 'draft' and booking.hold_expiry else 0
        says = request.session.get('hotel_reward_says') or {}
        if says.get('booking') == booking.id:
            del request.session['hotel_reward_says']
        return request.render('hotel_website.pay', hotel_values(
            reward_says=says if says.get('booking') == booking.id else {}, booking=booking, options=options, option=option, step=3, minutes_left=minutes_left, story=booking._hotel_sky_story(),
            failed=last_tx.state in ('cancel', 'error'),
            back_url=f"/book/details?{urlencode(booking._website_stay_params())}" if booking.state == 'draft' else portal_url,
            # values of the standard payment form
            reference_prefix=booking.name, amount=amount, currency=currency, partner_id=partner.id,
            providers_sudo=providers, payment_methods_sudo=methods,
            tokens_sudo=request.env['payment.token'].sudo(), availability_report={},
            show_tokenize_input_mapping=dict.fromkeys(providers.ids, False),
            transaction_route=f'/book/{booking.id}/transaction/{option}',
            landing_route=f'/book/{booking.id}/confirmed?access_token={booking.access_token}&option={option}',
            access_token=booking.access_token,
        ))

    @http.route('/book/<int:booking_id>/transaction/<string:option>', type='jsonrpc', auth='public', website=True)
    def transaction(self, booking_id, option, access_token, **kwargs):
        booking = self._booking(booking_id, access_token)
        self._validate_transaction_kwargs(kwargs)
        amount = dict(self._payment_options(booking)).get(option)
        if not amount or booking.state not in ('draft', 'confirmed', 'checked_in'):
            raise ValidationError(request.env._("This booking can no longer be paid online. Please contact the hotel."))
        if booking.state == 'draft' and booking.hold_expiry and booking.hold_expiry < fields.Datetime.now():  # e.g. a phone that slept
            raise ValidationError(request.env._("We could not hold the room any longer. Reload this page to take it again if it is still free."))
        kwargs.pop('amount', None)  # the server decides the amount
        kwargs.update(partner_id=booking.partner_id.id, currency_id=booking.currency_id.id, amount=amount,
                      reference_prefix=booking.name)
        tx = self._create_transaction(custom_create_values={'hotel_booking_id': booking.id}, **kwargs)
        return tx._get_processing_values()

    @http.route('/book/<int:booking_id>/confirmed', type='http', auth='public', website=True, sitemap=False)
    def confirmed(self, booking_id, access_token=None, option='full', **kwargs):
        booking = self._booking(booking_id, access_token)
        tx = booking.payment_transaction_ids.sorted('id')[-1:]
        if tx.state in ('draft', 'cancel', 'error') or not (tx or booking.folio_id):  # nothing paid yet: this is not a confirmation
            return request.redirect(f'/book/{booking.id}/pay?{urlencode({"access_token": booking.access_token, "option": option})}')
        if tx.state == 'done' and not tx.is_post_processed:
            tx._post_process()
        for key in ('hotel_booking_id', 'hotel_voucher', 'hotel_friend'):
            request.session.pop(key, None)
        if tx and booking.folio_id and booking.folio_id.create_date < tx.create_date:  # paid later: back to the stay, not to the confirmation
            return request.redirect(f'/my/bookings/{booking.id}?access_token={booking.access_token}#{"leave" if booking._website_stage() == "leaving" else "bill"}')
        story, opens = booking._hotel_sky_story(), booking._website_checkin_opens()
        dates = {key: value for key, value in booking._website_stay_params().items()
                 if key in ('kind', 'check_in', 'check_out', 'date', 'start', 'hours')}
        return request.render('hotel_website.confirmed', hotel_values(
            booking=booking, tx=tx, story=story, sky_note=booking._hotel_first_evening(), another=urlencode(dates),
            night=format_date(request.env, story['days'][0]['date'], date_format='d MMMM y'),
            checkin_opens=opens > fields.Date.context_today(booking._hotel_tz()) and opens,
            lantern=Markup(lantern.svg(booking._hotel_lantern_key())), lantern_name=booking._hotel_lantern()['name']))

    @http.route('/book/<int:booking_id>/stay.ics', type='http', auth='public', website=True, sitemap=False)
    def calendar_file(self, booking_id, access_token=None, **kwargs):
        """The stay as a calendar event for the guest's own calendar."""
        booking = self._booking(booking_id, access_token)
        return request.make_response(booking._website_calendar_event(), [
            ('Content-Type', 'text/calendar; charset=utf-8'),
            ('Content-Disposition', f'attachment; filename="{booking.name.replace("/", "-")}.ics"')])

    @http.route('/book/<int:booking_id>/no-reminder', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def no_reminder(self, booking_id, access_token=None, **kwargs):
        """The guest of an unfinished booking wants no more reminders, now or later. A button: mail programs open links by themselves."""
        booking = self._booking(booking_id, access_token)
        if request.httprequest.method == 'POST':
            booking.reminder_state = 'off'
        return request.render('hotel_website.no_reminder', hotel_values(booking=booking, done=booking.reminder_state == 'off'))

    # ------------------------------------------------------------------
    # Waiting list
    # ------------------------------------------------------------------
    @http.route('/waiting-list', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def waitlist(self, **post):
        """Put the guest on the list for the stay in ``post``; nobody is asked to wait for a room that is free."""
        stay = Stay(request.env, post)
        if request.httprequest.method == 'GET' or stay.error or post.get('website'):  # a field people do not see
            return request.redirect(stay.url('/book'))
        guest = {**self._default_guest(), **{key: (post.get(key) or '').strip()[:120] for key in ('name', 'email', 'phone')}}
        email, wanted = email_normalize(guest['email']), post.get('room_type') or ''
        offers = [offer for offer in stay.offers() if offer['sellable'] and offer['fits'] and (not wanted.isdigit() or offer['room_type'].id == int(wanted))]
        if not offers or any(stay.bookable(offer) for offer in offers):
            return request.redirect(stay.url('/book'))
        errors = {key: value for key, value in self._check_guest(guest, {'accept_terms': True}).items() if key in ('name', 'email')}
        Waitlist = request.env['hotel.waitlist'].sudo()
        mine = Waitlist.search([('email_normalized', '=', email), ('state', 'in', ('waiting', 'told'))]) if email else Waitlist
        vals = {'stay_type': stay.kind, 'arrival': stay.arrival, 'departure': stay.departure, 'start_hour': stay.start_hour, 'hours': stay.hours,
                'adults': stay.adults, 'children': stay.children, 'room_type_id': offers[0]['room_type'].id if wanted.isdigit() else False}
        entry = mine.filtered_domain([(key, '=', value) for key, value in vals.items()])[:1]
        if not entry and len(mine) >= WAITLIST_MAX:
            errors['email'] = request.env._("You are already waiting for several stays. Please call us for more.")
        if errors:
            return request.render('hotel_website.results', hotel_values(
                stay=stay, full=[offer['room_type'] for offer in offers], wait=wanted or 'any', guest=guest, errors=errors, offers=[], closed=False,
                too_many=False, story=stay.story(), code_notes=code_notes()))
        if not entry:
            entry = Waitlist.create({**vals, 'name': guest['name'], 'email': guest['email'], 'phone': guest['phone'],
                                     'company_id': request.env.company.id, 'lang': request.env.lang})
            request.env['hotel.frontdesk'].sudo()._hotel_live(
                'waitlist', request.env._("New on the waiting list: %s", entry.name), stay.dates_label, record=entry)
        return request.render('hotel_website.waitlist_joined', hotel_values(entry=entry))

    def _waitlist_entry(self, token):
        entry = request.env['hotel.waitlist'].sudo().search([('access_token', '=', token)], limit=1)
        if not entry:
            raise NotFound()
        return entry

    @http.route('/waiting-list/<string:token>', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def waitlist_entry(self, token, **post):
        """The guest's own place on the list, where they can leave it."""
        entry = self._waitlist_entry(token)
        if request.httprequest.method == 'POST' and entry.state in ('waiting', 'told'):
            entry.state = 'expired'
            entry.message_post(body=request.env._("The guest left the waiting list."))
        return request.render('hotel_website.waitlist_entry', hotel_values(entry=entry))

    @http.route('/waiting-list/<string:token>/book', type='http', auth='public', website=True, sitemap=False)
    def waitlist_book(self, token, **kwargs):
        """The rooms for the dates the guest waited for, with their details filled in."""
        entry = self._waitlist_entry(token)
        request.session['hotel_guest'] = {**self._default_guest(), 'name': entry.name, 'email': entry.email, 'phone': entry.phone or ''}
        room_type = entry.offered_type_id or entry.room_type_id
        return request.redirect(entry._stay().url('/book', wait=room_type.id) + (f'#room-{room_type.id}' if room_type else ''))

    # ------------------------------------------------------------------
    # Find a booking without an account
    # ------------------------------------------------------------------
    @http.route('/my-booking', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def find_booking(self, reference='', email='', **kwargs):
        if request.httprequest.method == 'GET' and not request.env.user._is_public() and not kwargs.get('other'):
            return request.redirect('/my/bookings')
        error = False
        if request.httprequest.method == 'POST':
            booking = request.env['hotel.booking'].sudo().search([('name', '=ilike', reference.strip().replace('%', ''))], limit=1)
            known = email_normalize(booking.partner_id.email or '') or ''
            given = email_normalize(email) or ''
            if booking and known and consteq(known, given):
                return request.redirect(f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}')
            error = True
        return request.render('hotel_website.find_booking', hotel_values(reference=reference, email=email, error=error))
