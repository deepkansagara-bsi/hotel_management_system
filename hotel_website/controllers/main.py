from pathlib import Path

from odoo import http
from odoo.http import request
from odoo.tools import file_path

from .stay import DAYUSE_STARTS, Stay


def scenes_url():
    """Folder of the 3D scenes. The address changes with the files: browsers keep static files for a week, and would mix
    an old scene with a new page."""
    files = Path(file_path('hotel_website/static/lib')).rglob('*.*')
    return f'/hotel_website/3d/{max(int(file.stat().st_mtime) for file in files)}/hotel3d/'


def hotel_values(**values):
    """Values every hotel page needs (the search bar lives in the layout)."""
    stay = values.get('stay') or Stay(request.env, request.params)
    request.update_context(tz=stay.env.context['tz'])  # dates on the page are in the hotel's time
    slabs = stay.env['hotel.room.type'].search([]).dayuse_product_tmpl_id.attribute_line_ids.value_ids.filtered(
        lambda value: value.hotel_duration_hours and not value.hotel_is_extra_hour)
    return {
        'stay': stay,
        'hotel_company': stay.env.company,
        'scenes': scenes_url(),
        'dayuse_starts': DAYUSE_STARTS,
        'dayuse_hours': sorted({int(hours) for hours in slabs.mapped('hotel_duration_hours')}),
        **values,
    }


class HotelWebsite(http.Controller):

    def _room_types(self):
        return request.env['hotel.room.type'].sudo().search([('company_id', '=', request.env.company.id)])

    def _dayuse_table(self, room_types, stay):
        """Day-use prices per room type: {'hours': [3, 6, 12], 'rows': [(room type, [prices], extra hour price)]}."""
        rate = request.env['product.pricelist'].sudo()._hotel_website_rates().filtered(
            lambda plan: plan._hotel_is_refundable())[:1]

        def price(product):
            return rate._get_product_price(product, 1.0) if rate else product.lst_price
        rows = []
        for room_type in room_types.filtered('dayuse_product_tmpl_id'):
            slabs, extra = room_type._hotel_dayuse_slabs()
            rows.append((room_type, [price(slab) for slab in slabs], price(extra) if extra else 0.0))
        return rows

    @http.route('/hotel_website/3d/<int:version>/<path:name>', type='http', auth='public', sitemap=False, save_session=False)
    def scene_file(self, version, name):
        """The files of static/lib under an address of their own per version (see scenes_url)."""
        try:
            if '..' in name:
                raise FileNotFoundError(name)
            stream = http.Stream.from_path(f'hotel_website/static/lib/{name}', filter_ext=('.js', '.bin', '.webp'), public=True)
        except (FileNotFoundError, ValueError):
            raise request.not_found() from None
        return stream.get_response(immutable=True)

    @http.route('/hotel', type='http', auth='public', website=True, sitemap=True)
    def home(self, **kwargs):
        room_types = self._room_types()
        values = hotel_values(room_types=room_types, room_count=sum(room_types.mapped('room_count')))
        values['dayuse_rows'] = self._dayuse_table(room_types, values['stay'])
        values['tiers'] = request.env['hotel.loyalty.tier'].sudo()._hotel_ranked()[::-1]
        return request.render('hotel_website.home', values)

    @http.route('/choose-room', type='http', auth='public', website=True, sitemap=True)
    def choose_room(self, **kwargs):
        return request.render('hotel_website.choose_room', hotel_values(room_types=self._room_types()))

    @http.route('/rooms', type='http', auth='public', website=True, sitemap=True)
    def rooms(self, **kwargs):
        return request.render('hotel_website.rooms', hotel_values(room_types=self._room_types()))

    @http.route('/rooms/<model("hotel.room.type"):room_type>', type='http', auth='public', website=True, sitemap=True)
    def room(self, room_type, **kwargs):
        stay = Stay(request.env, request.params)
        room_type = room_type.sudo()
        return request.render('hotel_website.room', hotel_values(
            stay=stay, room_type=room_type, main_object=room_type, offer=stay.offers(room_type)[0],
            dayuse_rows=self._dayuse_table(room_type, stay), others=self._room_types() - room_type,
            searched=bool(request.params.get('check_in') or request.params.get('date'))))

    @http.route('/day-use', type='http', auth='public', website=True, sitemap=True)
    def day_use(self, **kwargs):
        stay = Stay(request.env, {'kind': 'day_use', **request.params})
        return request.render('hotel_website.day_use', hotel_values(
            stay=stay, dayuse_rows=self._dayuse_table(self._room_types(), stay)))

    @http.route('/restaurant-bar', type='http', auth='public', website=True, sitemap=True)
    def restaurant_bar(self, **kwargs):
        return request.render('hotel_website.restaurant_bar', hotel_values())

    @http.route('/contact', type='http', auth='public', website=True, sitemap=True)
    def contact(self, **kwargs):
        return request.render('hotel_website.contact', hotel_values())

    @http.route('/style-guide', type='http', auth='user', website=True, sitemap=False)
    def style_guide(self, **kwargs):
        if not request.env.user.has_group('website.group_website_restricted_editor'):
            raise request.not_found()
        return request.render('hotel_website.style_guide', hotel_values())
