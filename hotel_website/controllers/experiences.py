from urllib.parse import urlencode

from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import UserError
from odoo.http import request

from .main import booking_choice, hotel_values, keep_typed, typed

MAX_UPCOMING = 12  # bookings one guest can hold online


class HotelExperiences(http.Controller):
    """Tables, spa, trips and cars: looking is free, booking needs an account."""

    def _activity(self, ref):
        activity_id = request.env['ir.http']._unslug(ref)[1]
        activity = request.env['hotel.activity']._hotel_offered(request.env.company).filtered(lambda each: each.id == activity_id)
        if not activity:
            raise NotFound()
        return activity

    def _sitemap_experiences(env, rule, qs):
        for activity in env['hotel.activity']._hotel_offered(env['website'].get_current_website().company_id):
            if not qs or qs.lower() in activity.website_url:
                yield {'loc': activity.website_url}

    @http.route('/experiences', type='http', auth='public', website=True, sitemap=True)
    def experiences(self, **kwargs):
        activities = request.env['hotel.activity']._hotel_offered(request.env.company)
        return request.render('hotel_website.experiences', hotel_values(activities=activities))

    @http.route('/experiences/<string:ref>', type='http', auth='public', website=True, sitemap=_sitemap_experiences,
                methods=['GET', 'POST'])
    def experience(self, ref, day=None, people=None, time=None, **post):
        """Day, people, free times, then the booking. The address carries the choice, so it can be linked to and survives sign-in."""
        activity, _ = self._activity(ref), request.env._
        choice = booking_choice(activity, day, people)
        chosen, people, times = choice['day'], choice['people'], choice['times']
        picked = next((each for each in times if each['label'] == time), None)
        error = None
        here = {'day': chosen.isoformat(), 'people': people, **({'time': time} if time else {})}
        address = f"/experiences/{request.env['ir.http']._slug(activity)}"
        form = f'activity{activity.id}'
        if request.httprequest.method == 'POST':
            # Not ``auth='user'``: the choice must survive the sign-in page
            keep_typed(form, post, ('pickup', 'note'))
            if request.env.user._is_public():
                return request.redirect_query('/web/login', {'redirect': f'{address}?{urlencode(here)}'})
            if request.env.user._hotel_must_confirm_email():
                return request.redirect_query('/my/confirm-email', {'redirect': f'{address}?{urlencode(here)}'})
            partner = request.env.user.partner_id
            upcoming = request.env['hotel.reservation'].sudo().search_count(
                [('partner_id', '=', partner.id), ('state', '=', 'confirmed'), ('start', '>', fields.Datetime.now())])
            if upcoming >= MAX_UPCOMING:
                error = _("You have many bookings with us already. Please call the front desk for more.")
            elif not picked:
                error = _("This time is not free any more. Please choose another one.")
            else:
                try:
                    reservation = activity._hotel_reserve(
                        partner, picked['start'], people, note=post.get('note'),
                        pickup=post.get('pickup') if activity.kind == 'transport' else '')
                    request.session.pop(f'hotel_typed_{form}', None)
                    return request.redirect(f'/my/experiences?booked={reservation.id}#r{reservation.id}')
                except UserError as refusal:
                    error = refusal.args[0]
        # The booking as it would be written: the signed-in guest's own taxes and stay, so the figure shown is the one charged
        draft = request.env['hotel.reservation']
        if picked:
            draft = draft.sudo().new({
                'activity_id': activity.id, 'partner_id': not request.env.user._is_public() and request.env.user.partner_id.id,
                'start': picked['start'], 'people': people})
        return request.render('hotel_website.experience', hotel_values(
            **choice, picked=picked, error=error, typed=typed(form, post), price=draft.amount, address=address, on_room=bool(draft.booking_id)))

    # ------------------------------------------------------------------
    # The guest's own bookings
    # ------------------------------------------------------------------
    def _own(self, reservation_id):
        reservation = request.env.user.partner_id._hotel_reservations().filtered(lambda each: each.id == reservation_id)
        if not reservation:
            raise NotFound()
        return reservation

    @http.route('/my/experiences', type='http', auth='user', website=True)
    def my_experiences(self, booked=None, **kwargs):
        mine = request.env.user.partner_id._hotel_reservations()
        now = fields.Datetime.now()
        upcoming = mine.filtered(lambda each: each.state == 'confirmed' and each.stop >= now)
        return request.render('hotel_website.my_experiences', hotel_values(
            upcoming=upcoming, past=(mine - upcoming).sorted('start', reverse=True)[:20],
            booked=upcoming.filtered(lambda each: str(each.id) == booked), page_name='hotel_experiences'))

    @http.route('/my/experiences/<int:reservation_id>/cancel', type='http', auth='user', website=True, methods=['POST'])
    def cancel(self, reservation_id, back='', **post):
        reservation = self._own(reservation_id)
        try:
            reservation._hotel_cancel()
        except UserError:
            pass  # the page shows that it is still booked, and that the desk has to be called
        return request.redirect(back if back.startswith('/my/') else '/my/experiences')

    @http.route('/my/experiences/<int:reservation_id>/booking.ics', type='http', auth='user', website=True, sitemap=False)
    def calendar_file(self, reservation_id, **kwargs):
        return request.make_response(self._own(reservation_id)._hotel_calendar(), [
            ('Content-Type', 'text/calendar; charset=utf-8'), ('Content-Disposition', 'attachment; filename="booking.ics"')])
