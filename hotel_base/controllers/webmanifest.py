from odoo.http import request

from odoo.addons.web.controllers.webmanifest import WebManifest

NIGHT = '#0e1440'


def app_icons(purpose='any'):
    """The lantern, as the icon of an installed app (also used by the guest app of hotel_website)."""
    return [{'src': f'/hotel_base/static/img/app-icon-{size}.png', 'sizes': f'{size}x{size}', 'type': 'image/png',
             'purpose': purpose} for size in (192, 512)]


class HotelWebManifest(WebManifest):
    """The installed app (phone home screen) carries the hotel's name, lantern and night navy."""

    def _get_webmanifest(self):
        manifest = super()._get_webmanifest()
        name = request.env['ir.config_parameter'].sudo().get_param('web.web_app_name') or request.env.company.sudo().name
        manifest.update(name=name, background_color=NIGHT, theme_color=NIGHT, icons=app_icons())
        return manifest

    def _icon_path(self):
        return 'hotel_base/static/img/app-icon-192.png'
