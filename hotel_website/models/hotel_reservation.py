from datetime import timedelta

from odoo import models
from odoo.tools.i18n import format_list


class HotelActivity(models.Model):
    _name = 'hotel.activity'
    _inherit = 'hotel.activity'

    def _compute_website_url(self):
        for activity in self:
            activity.website_url = f"/experiences/{self.env['ir.http']._slug(activity)}"

    def _hotel_next_day(self, people):
        """The first free time of the next two weeks: (day, time) or (False, False)."""
        today = self._hotel_today()
        for ahead in range(14 if people <= self._hotel_largest() else 0):
            if times := self._hotel_times(today + timedelta(days=ahead), people, first=True):
                return today + timedelta(days=ahead), times[0]
        return False, False

    def _hotel_kinds_label(self):
        """What these are, for a link or a sentence: "Tables, spa and cars"."""
        _ = self.env._
        words = {'table': _("tables"), 'spa': _("spa"), 'activity': _("trips"), 'transport': _("cars")}
        kinds = set(self.mapped('kind'))
        label = format_list(self.env, [word for kind, word in words.items() if kind in kinds])
        return label[:1].upper() + label[1:]


class HotelReservation(models.Model):
    _inherit = 'hotel.reservation'

    def _hotel_guest_url(self):
        return f'{self.get_base_url()}/my/experiences'


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    def _hotel_places_url(self):
        return '/experiences' if self.env['hotel.activity']._hotel_offered(self.company_id) else ''


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _hotel_reservations(self):
        """The signed-in guest's own bookings (as superuser: a member of staff without rights on them has some too)."""
        return self.env['hotel.reservation'].sudo().search([('partner_id', 'child_of', self.commercial_partner_id.id)])
