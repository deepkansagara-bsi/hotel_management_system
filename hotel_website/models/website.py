import base64

from odoo import api, models
from odoo.http import request
from odoo.tools import file_open
from odoo.tools.image import image_process


class Website(models.Model):
    _inherit = 'website'

    def hotel_sky(self):
        """'day' or 'night': the look the visitor chose with the switch in the header."""
        return 'day' if request and request.cookies.get('hotel_sky') == 'day' else 'night'

    def hotel_program_on(self, kind):
        """Whether this hotel runs its points ('points') or sells gift vouchers ('gift')."""
        return self.env['loyalty.program']._hotel_program(kind, self.env.company).active

    def hotel_picture(self, name):
        """A picture of the hotel under the chosen sky. Every one in img/ has a twin in img/day/ (sky.js swaps them)."""
        return f"/hotel_website/static/src/img/{'day/' if self.hotel_sky() == 'day' else ''}{name}.webp"

    @api.model
    def _hotel_default_favicon(self):
        """Websites still showing the stock icon get the lantern; an icon the hotel chose stays."""
        with file_open('web/static/img/favicon.ico', 'rb') as icon:
            stock = icon.read()
        stock = (stock, image_process(stock, size=(256, 256), crop='center', output_format='ICO'))
        with file_open('hotel_base/static/img/app-icon-192.png', 'rb') as icon:
            lantern = base64.b64encode(icon.read())
        for website in self.search([]):
            if not website.favicon or base64.b64decode(website.favicon) in stock:
                website.favicon = lantern


class WebsitePage(models.Model):
    _inherit = 'website.page'

    def _get_cache_key(self, request):
        return (*super()._get_cache_key(request), request.website.hotel_sky())
