import re
from datetime import timedelta
from pathlib import Path

from odoo import http
from odoo.addons.hotel_base.tools import lantern, sky
from odoo.http import request
from odoo.tools import file_path, format_date
from odoo.tools.i18n import format_list

from .stay import DAYUSE_STARTS, Stay

# Guest services a hotel can switch off: the anchor on /your-stay, and the company's switches
SWITCHES = {
    'change-dates': ('hotel_online_dates',), 'check-out': ('hotel_online_checkout',),
    'offers': ('hotel_offer_upgrade', 'hotel_offer_early', 'hotel_offer_late', 'hotel_offer_addons'),
}


def scenes_url():
    """Folder of the 3D scenes. The address changes with the files: browsers keep static files for a week, and would mix
    an old scene with a new page."""
    files = [*Path(file_path('hotel_website/static/lib')).rglob('*.*'), Path(file_path('hotel_base/static/src/stay/sky_ribbon.js'))]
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
        'switched_off': {key for key, names in SWITCHES.items() if not any(stay.env.company[name] for name in names)},
        'dayuse_starts': DAYUSE_STARTS,
        'dayuse_hours': sorted({int(hours) for hours in slabs.mapped('hotel_duration_hours')}),
        **values,
    }


def sky_values(stay, moments=None):
    """The real sky over a stay that is not booked yet, for hotel_website.sky_scene and .sky_words. ``evening``: the first
    day of the stay whose sunset the guest is there for, ``dawn``: the morning after it."""
    _ = stay.env._
    is_night = stay.kind == 'night'
    if moments is None:
        moments = [
            {'at': stay.check_in, 'key': 'arrival', 'icon': 'fa-key', 'label': _("Check-in") if is_night else _("Your room is ready"), 'detail': ''},
            {'at': stay.check_out, 'key': 'departure', 'icon': 'fa-sign-out', 'label': _("Check-out") if is_night else _("Your room until"), 'detail': ''}]
    story = sky.story(stay.env, stay.env.company, stay.check_in, stay.check_out, moments)
    evenings = [index for index, day in enumerate(story['days'])
                if day['sunset'] and story['start'] < f"{day['date']}T{day['sunset']}" < story['end']]
    first = evenings[0] if evenings else 0
    return {
        'story': story, 'is_night': is_night, 'sees_sunset': bool(evenings), 'evening': story['days'][first],
        'dawn': story['days'][first + 1] if len(story['days']) > first + 1 else None,
        'evening_label': stay._date(stay.arrival + timedelta(days=first)), 'is_today': stay.arrival + timedelta(days=first) == stay.today,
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
        values.update(self._services(room_types), sky=sky_values(values['stay']), menus=self._menus())
        return request.render('hotel_website.home', values)

    def _menus(self):
        return request.env['hotel.frontdesk']._outlet_menus(request.env.company)

    def _services(self, room_types):
        """What the scenes of the guest services are made of: real rooms, prices and requests around an example guest."""
        company, products = request.env.company, request.env['product.product'].sudo()
        here = [('company_id', 'in', (False, company.id))]
        # one thing from the minibar and one from the laundry (hotel_housekeeping)
        sold = products.union(*(products.search([*here, ('hotel_room_sale', '=', kind)], limit=1) for kind in ('minibar', 'laundry'))) \
            if 'hotel_room_sale' in products._fields else products
        return {
            'example': room_types._website_example_stay(),
            'request_types': request.env['hotel.request.type'].sudo().search(here, limit=6),
            'room_sales': [(product.name, product._hotel_taxed(product.lst_price)) for product in sold],
            'tiers': request.env['hotel.loyalty.tier'].sudo()._hotel_ranked()[::-1],
        }

    @http.route('/hotel/sky', type='jsonrpc', auth='public', website=True, readonly=True)
    def sky(self, params):
        """The sky for the dates in the search bar: the ribbon's story and the words beside it."""
        stay = Stay(request.env, params)
        if stay.error:
            return {}
        values = sky_values(stay)
        return {'story': values['story'], 'words': request.env['ir.qweb']._render('hotel_website.sky_words', {'sky': values, 'stay': stay})}

    @http.route('/your-stay', type='http', auth='public', website=True, sitemap=True)
    def your_stay(self, **kwargs):
        """The guest services as one example stay: two nights from tomorrow, under their real sky."""
        room_types, stay = self._room_types(), Stay(request.env, {})
        values = hotel_values(stay=stay, room_types=room_types, **self._services(room_types))
        _ = request.env._

        def at(day, hour):
            return stay.env['hotel.booking.line']._hotel_datetime(stay.arrival + timedelta(days=day), hour)
        story = sky.story(stay.env, stay.env.company, at(-1, 8), at(3, 1), [
            {'at': at(day, hour), 'key': key, 'icon': icon, 'label': label, 'detail': ''} for key, day, hour, icon, label in (
                ('waiting-list', -1, 10, 'fa-bell-o', _("Waiting list")),
                ('change-dates', -1, 15, 'fa-calendar', _("Change your dates")),
                ('offers', -1, 20, 'fa-gift', _("Offers for your stay")),
                ('check-in', 0, 9, 'fa-id-card-o', _("Check in online")),
                ('requests', 0, 21, 'fa-hand-o-up', _("Ask for anything")),
                ('one-bill', 1, 19, 'fa-list-ul', _("One bill")),
                ('check-out', 2, 9, 'fa-sign-out', _("Check out")),
                ('lost-and-found', 2, 14, 'fa-search', _("Lost and found")),
                ('lantern', 2, 21, 'fa-lightbulb-o', _("Your lantern")),
            ) if key not in values['switched_off'] and (key != 'requests' or values['request_types'])])
        return request.render('hotel_website.your_stay', {
            **values, 'story': story, 'moments': {moment['key']: moment for moment in story['moments']},
            'nights': [format_date(stay.env, stay.arrival + timedelta(days=day), date_format='EEE d MMM') for day in range(6)]})

    @http.route('/your-stay/lantern', type='jsonrpc', auth='public', website=True, readonly=True)
    def lantern_name(self, key):
        """Name of the lantern of a key the visitor's browser made; what was typed never comes here."""
        return lantern.name(key) if re.fullmatch(r'[0-9a-f]{16}', str(key)) else ''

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
            stay=stay, room_type=room_type, main_object=room_type, sky=sky_values(stay), offer=stay.offers(room_type)[0],
            dayuse_rows=self._dayuse_table(room_type, stay), others=self._room_types() - room_type,
            searched=bool(request.params.get('check_in') or request.params.get('date'))))

    @http.route('/day-use', type='http', auth='public', website=True, sitemap=True)
    def day_use(self, **kwargs):
        stay = Stay(request.env, {'kind': 'day_use', **request.params})
        values = hotel_values(stay=stay, dayuse_rows=self._dayuse_table(self._room_types(), stay), sky=sky_values(stay))
        return request.render('hotel_website.day_use', {
            **values, 'dayuse_choice': format_list(request.env, [str(hours) for hours in values['dayuse_hours']], 'or')})

    @http.route('/restaurant-bar', type='http', auth='public', website=True, sitemap=True)
    def restaurant_bar(self, **kwargs):
        today = Stay(request.env, {}).today.isoformat()
        tonight = Stay(request.env, {'kind': 'day_use', 'date': today, 'start': 16, 'hours': 8})
        return request.render('hotel_website.restaurant_bar', hotel_values(sky=sky_values(tonight, moments=()), menus=self._menus()))

    @http.route('/contact', type='http', auth='public', website=True, sitemap=True)
    def contact(self, **kwargs):
        return request.render('hotel_website.contact', hotel_values())

    @http.route('/style-guide', type='http', auth='user', website=True, sitemap=False)
    def style_guide(self, **kwargs):
        if not request.env.user.has_group('website.group_website_restricted_editor'):
            raise request.not_found()
        return request.render('hotel_website.style_guide', hotel_values())
