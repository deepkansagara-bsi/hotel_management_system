from urllib.parse import urlencode

from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import AccessError, MissingError, ValidationError
from odoo.http import request
from odoo.tools import consteq, email_normalize

from odoo.addons.payment.controllers.portal import PaymentPortal

from .main import hotel_values
from .stay import Selection, Stay

GUEST_FIELDS = ('name', 'email', 'phone', 'country_id', 'arrival_time', 'requests')


class HotelBooking(PaymentPortal):

    # ------------------------------------------------------------------
    # 1. Results  2. Extras  3. Guest details
    # ------------------------------------------------------------------
    @http.route('/book', type='http', auth='public', website=True, sitemap=False)
    def results(self, **kwargs):
        stay = Stay(request.env, request.params)
        offers = stay.offers()
        sellable = [offer for offer in offers if offer['sellable'] and offer['rates']]
        return request.render('hotel_website.results', hotel_values(
            stay=stay, offers=[offer for offer in offers if stay.bookable(offer) or (offer['rule'] and offer['fits'] and offer['free'])],
            closed=not sellable, too_many=not any(offer['fits'] for offer in sellable),
            sold=request.params.get('sold'), expired=request.params.get('expired')))

    def _selection(self):
        stay = Stay(request.env, request.params)
        return stay, Selection(stay, request.params)

    @http.route('/book/extras', type='http', auth='public', website=True, sitemap=False)
    def extras(self, **kwargs):
        stay, selection = self._selection()
        if not selection.valid or not selection.available():
            return request.redirect(stay.url('/book', sold=int(selection.valid)))
        if not selection.addons:
            return request.redirect(selection.url('/book/details'))
        return request.render('hotel_website.extras', hotel_values(
            stay=stay, selection=selection, quote=selection.quote(), step=2))

    @http.route('/book/details', type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'])
    def details(self, **post):
        stay, selection = self._selection()
        if not selection.valid or not selection.available():
            return request.redirect(stay.url('/book', sold=int(selection.valid)))
        promo_error = None
        if 'apply_code' in post:
            promo = stay.env['product.pricelist']._hotel_promo_rate(stay.code)
            if promo:
                selection = Selection(stay, {**request.params, 'rate': promo.id})
            else:
                promo_error, stay.code = request.env._("We don't recognise this code. Check it and try again."), ''
        guest, errors = self._default_guest(), {}
        if request.httprequest.method == 'POST':
            guest = {key: (post.get(key) or '').strip()[:2000 if key == 'requests' else 120] for key in GUEST_FIELDS}
            request.session['hotel_guest'] = guest  # kept if the guest comes back or the payment fails
            errors = {} if 'apply_code' in post else self._check_guest(guest, post)
            if not errors and 'apply_code' not in post and not selection.taken:  # a room taken meanwhile: show the guest first
                try:
                    with request.env.cr.savepoint():
                        booking = self._hold(selection, guest)
                    request.session['hotel_booking_id'] = booking.id
                    return request.redirect(f'/book/{booking.id}/pay?access_token={booking._portal_ensure_token()}')
                except ValidationError:
                    chosen = Selection(stay, request.params)
                    return request.redirect(chosen.url('/book/details') if chosen.taken and chosen.available() else stay.url('/book', sold=1))
        return request.render('hotel_website.details', hotel_values(
            stay=stay, selection=selection, quote=selection.quote(self._tax_partner(guest)), step=3, guest=guest,
            errors=errors, promo_error=promo_error, countries=request.env['res.country'].sudo().search([])))

    @http.route('/book/quote', type='jsonrpc', auth='public', website=True, readonly=True)
    def quote(self, params, country_id=None):
        """Live booking summary for the extras and details pages."""
        stay = Stay(request.env, params)
        selection = Selection(stay, params)
        if not selection.valid:
            return {'html': False}
        quote = selection.quote(self._tax_partner({'country_id': country_id}))
        return {
            'html': request.env['ir.qweb']._render('hotel_website.summary_body', {
                'stay': stay, 'selection': selection, 'quote': quote}),
            'total': stay.money(quote['total'], True),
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

    def _default_guest(self):
        guest = dict.fromkeys(GUEST_FIELDS, '')
        guest['country_id'] = str(request.env.company.country_id.id or '')  # the hotel's own country
        user = request.env.user
        if not user._is_public():
            partner = user.partner_id
            guest.update(name=partner.name or '', email=partner.email or '', phone=partner.phone or '',
                         country_id=str(partner.country_id.id or guest['country_id']))
        return {**guest, **(request.session.get('hotel_guest') or {})}

    def _tax_partner(self, guest):
        """Unsaved contact: only its country matters, to show the taxes the folio will charge."""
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
                ('email_normalized', '=', email_normalize(guest['email'])), ('hotel_is_blacklisted', '=', True)], limit=1):
            errors['email'] = _("We can't take this booking online. Please contact the hotel.")
        return errors

    def _hold(self, selection, guest):
        """Hold the room for the guest, replacing a hold from an earlier attempt in this session."""
        previous = request.env['hotel.booking'].sudo().browse(request.session.get('hotel_booking_id') or 0).exists()
        if previous.state == 'draft' and not previous.payment_transaction_ids.filtered(
                lambda tx: tx.state in ('pending', 'authorized', 'done')):
            previous.action_cancel()
        user = request.env.user
        vals = {'phone': guest['phone'], 'country_id': int(guest['country_id'])}
        if user._is_public():
            # Always a new contact: an email address alone must not give access to an existing guest's record.
            partner = request.env['res.partner'].sudo().create({**vals, 'name': guest['name'], 'email': guest['email']})
        else:
            partner = user.partner_id.sudo()
            partner.write({key: value for key, value in vals.items() if not partner[key]})
        return selection.create_booking(partner, guest)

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
            return request.redirect('/book?expired=1')
        options = dict(self._payment_options(booking))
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
        return request.render('hotel_website.pay', hotel_values(
            booking=booking, options=options, option=option, step=3, minutes_left=minutes_left,
            failed=last_tx.state in ('cancel', 'error'), back_url=booking._website_details_url(),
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
        kwargs.pop('amount', None)  # the server decides the amount
        kwargs.update(partner_id=booking.partner_id.id, currency_id=booking.currency_id.id, amount=amount,
                      reference_prefix=booking.name)
        tx = self._create_transaction(custom_create_values={'hotel_booking_id': booking.id}, **kwargs)
        return tx._get_processing_values()

    @http.route('/book/<int:booking_id>/confirmed', type='http', auth='public', website=True, sitemap=False)
    def confirmed(self, booking_id, access_token=None, option='full', **kwargs):
        booking = self._booking(booking_id, access_token)
        tx = booking.payment_transaction_ids.sorted('id')[-1:]
        if tx.state in ('draft', 'cancel', 'error'):
            return request.redirect(f'/book/{booking.id}/pay?{urlencode({"access_token": booking.access_token, "option": option})}')
        if tx.state == 'done' and not tx.is_post_processed:
            tx._post_process()
        request.session.pop('hotel_booking_id', None)
        return request.render('hotel_website.confirmed', hotel_values(booking=booking, tx=tx, step=4))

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
