from werkzeug.exceptions import NotFound

from odoo import fields, http
from odoo.exceptions import UserError
from odoo.http import request

from odoo.addons.hotel_base.models.hotel_group import GROUP_KINDS

from .main import hotel_values

# the boxes of one room on the organiser's page
GUEST_BOXES = ('name', 'email', 'companions')


def _date(value):
    try:
        return fields.Date.to_date(value or None)
    except ValueError:
        return None


class HotelGroups(http.Controller):

    def _types(self):
        return request.env['hotel.room.type'].sudo().search([('company_id', '=', request.env.company.id)])

    @http.route('/groups', type='http', auth='public', website=True, sitemap=True, methods=['GET', 'POST'])
    def groups(self, sent=None, **post):
        """Reading is free; a request needs an account with a confirmed email, like every booking."""
        user, error = request.env.user, None
        if request.httprequest.method == 'POST':
            if user._is_public():
                return request.redirect_query('/web/login', {'redirect': '/groups#request'})
            if user._hotel_must_confirm_email():
                return request.redirect_query('/my/confirm-email', {'redirect': '/groups#request'})
            rooms = {}
            for room_type in self._types():
                number = post.get(f'rooms_{room_type.id}', '').strip()
                rooms[room_type.id] = int(number) if number.isdigit() else 0
            try:
                with request.env.cr.savepoint():
                    group = request.env['hotel.group']._hotel_request(
                        user.partner_id.sudo(), request.env.company, post.get('name'), post.get('kind'),
                        _date(post.get('arrival')), _date(post.get('departure')), rooms,
                        post.get('note'), (post.get('phone') or '').strip())
                return request.redirect(f'/groups?sent={group.id}#request')
            except UserError as refusal:
                error = str(refusal)
        group = request.env['hotel.group'].sudo()
        if sent and sent.isdigit() and not user._is_public():
            group = group.search([('id', '=', int(sent)), ('partner_id', '=', user.partner_id.id)])
        return request.render('hotel_website.groups', hotel_values(
            types=self._types(), kinds=GROUP_KINDS, group=group, error=error, post=post,
            public=user._is_public(), account=user.partner_id.sudo(),
            today=request.env.company._hotel_today().isoformat()))

    def _own_group(self, group_id):
        """The organiser's group; anybody else's id gives "not found"."""
        group = request.env['hotel.group'].sudo().search(
            [('id', '=', group_id), ('partner_id', '=', request.env.user.partner_id.id)])
        if not group:
            raise NotFound()
        return group

    @http.route('/my/groups', type='http', auth='user', website=True, sitemap=False)
    def my_groups(self, **kwargs):
        groups = request.env['hotel.group'].sudo().search(
            [('partner_id', '=', request.env.user.partner_id.id)], order='arrival desc')
        return request.render('hotel_website.my_groups', hotel_values(groups=groups, page_name='hotel_groups'))

    @http.route('/my/groups/<int:group_id>', type='http', auth='user', website=True, sitemap=False, methods=['GET', 'POST'])
    def my_group(self, group_id, saved=None, **post):
        group = self._own_group(group_id)
        errors, lost = {}, []
        open_rooms = group._active_bookings().filtered(
            lambda booking: booking.state in ('draft', 'confirmed')).sorted('id')
        if request.httprequest.method == 'POST':
            if group.state not in ('held', 'confirmed'):
                open_rooms = open_rooms.browse()
            # typed for a room that was released or checked in while the page was open: say so, with the names
            lost = [name for booking in group.booking_ids - open_rooms
                    if (name := (post.get(f'name_{booking.id}') or '').strip()) and name != (booking.group_name or '')]
            changed = 0
            for booking in open_rooms:
                if f'name_{booking.id}' not in post:
                    continue
                typed = {box: (post.get(f'{box}_{booking.id}') or '').strip() for box in GUEST_BOXES}
                now = {'name': booking.group_name or '', 'email': booking.group_email or '',
                       'companions': booking.group_companions or ''}
                if typed == now:
                    continue
                try:
                    with request.env.cr.savepoint():
                        booking._hotel_name_room(typed['name'], typed['email'], companions=typed['companions'], trusted=False)
                    changed += 1
                except UserError as refusal:
                    errors[booking.id] = str(refusal)
            if changed:
                group.message_post(body=request.env._("The organiser changed %s room(s) of the guest list.", changed),
                                   author_id=group.partner_id.id)
                request.env['hotel.frontdesk'].sudo()._hotel_live(
                    'group', request.env._("Guest list updated"), group.display_name, record=group)
            if not errors and not lost and group.state in ('held', 'confirmed'):
                return request.redirect(f'/my/groups/{group.id}?saved=1')
        return request.render('hotel_website.my_group', hotel_values(
            group=group, bookings=group._active_bookings().sorted('id'), errors=errors, lost=lost, post=post, saved=saved,
            refused=request.httprequest.method == 'POST' and group.state not in ('held', 'confirmed'),
            facts=group.with_context(tz=group.company_id._hotel_tz_name())._hotel_mail_facts(), page_name='hotel_groups'))
