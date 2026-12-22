from markupsafe import Markup

from odoo import http
from odoo.http import request


class OwnerReportController(http.Controller):

    @http.route('/hotel/owner_report/preview', type='http', auth='user', readonly=True)
    def preview(self):
        """The owner report email as it would be sent today (managers)."""
        page = request.env['hotel.owner.report'].render_email()
        return request.make_response(
            Markup('<!DOCTYPE html><html><head><meta charset="utf-8"/><title>Owner report</title>'
                   '<meta name="viewport" content="width=device-width, initial-scale=1"/></head>'
                   '<body style="margin: 0;">%s</body></html>') % page,
            headers=[('Content-Type', 'text/html; charset=utf-8')])
