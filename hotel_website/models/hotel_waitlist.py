import uuid
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize, format_datetime


class HotelWaitlist(models.Model):
    """Guests who want to hear when a room gets free for their dates. They are told one after the other, each with some hours'
    lead; the room itself is not held, and nobody is promised one."""
    _name = 'hotel.waitlist'
    _description = 'Waiting List'
    _inherit = ['mail.thread']
    _order = 'arrival, create_date, id'

    name = fields.Char(string="Guest", required=True)
    email = fields.Char(required=True)
    email_normalized = fields.Char(compute='_compute_email_normalized', store=True, index=True)
    phone = fields.Char()
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    state = fields.Selection([
        ('waiting', 'Waiting'), ('told', 'Told'), ('booked', 'Booked'), ('expired', 'Closed'),
    ], default='waiting', required=True, readonly=True, tracking=True, index=True, copy=False)
    stay_type = fields.Selection([('night', 'Overnight'), ('day_use', 'Day Use')], default='night', required=True)
    arrival = fields.Date(required=True)
    departure = fields.Date(required=True)
    start_hour = fields.Integer(string="From (hour)")
    hours = fields.Integer()
    adults = fields.Integer(default=2, required=True)
    children = fields.Integer()
    room_type_id = fields.Many2one('hotel.room.type', check_company=True, help="Empty: any room the guests fit in.")
    offered_type_id = fields.Many2one('hotel.room.type', string="Room Free", readonly=True, copy=False)
    told_on = fields.Datetime(readonly=True, copy=False)
    told_until = fields.Datetime(string="First in Line Until", readonly=True, copy=False)
    booking_id = fields.Many2one('hotel.booking', readonly=True, copy=False)
    lang = fields.Char(string="Language", default=lambda self: self.env.lang)
    access_token = fields.Char(default=lambda self: uuid.uuid4().hex, required=True, readonly=True, copy=False, groups='base.group_system')

    _dates_check = models.Constraint('CHECK (departure >= arrival)', "The departure must not be before the arrival.")

    @api.depends('email')
    def _compute_email_normalized(self):
        for entry in self:
            entry.email_normalized = email_normalize(entry.email)

    def _stay(self):
        """The guest's wish as the website searches it: same rules, same free rooms, same prices."""
        self.ensure_one()
        from ..controllers.stay import Stay  # the controllers are loaded after the models
        params = {'adults': self.adults, 'children': self.children}
        if self.stay_type == 'night':
            params.update(check_in=self.arrival.isoformat(), check_out=self.departure.isoformat())
        else:
            params.update(kind='day_use', date=self.arrival.isoformat(), start=self.start_hour, hours=self.hours)
        return Stay(self.with_company(self.company_id).env, params)

    def _website_url(self, path=''):
        return f'{self.get_base_url()}/waiting-list/{self.sudo().access_token}{path}'

    def _mail_facts(self):
        """[(label, value)] of what the guest is waiting for, for their email and page."""
        stay, _ = self._stay(), self.env._
        return [(_("Dates"), stay.dates_label), (_("Length"), stay.length_label), (_("Guests"), stay.guests_label),
                (_("Room"), (self.offered_type_id or self.room_type_id).name or _("Any room that fits"))]

    def _free_type(self):
        """A room type with a room free for this guest that nobody before them has just been told about."""
        stay = self._stay()
        types = self.room_type_id or self.env['hotel.room.type'].search([('company_id', '=', self.company_id.id)])
        told = self.search([
            ('state', '=', 'told'), ('id', '!=', self.id), ('company_id', '=', self.company_id.id),
            ('arrival', '<=', self.departure), ('departure', '>=', self.arrival)])
        for offer in stay.offers(types):
            if stay.bookable(offer) and offer['free'] > len(told.filtered(lambda entry: entry.offered_type_id == offer['room_type'])):
                return offer['room_type'].with_env(self.env)
        return types.browse()

    def _tell(self, room_type):
        """Email the guest that a room is free, with the link to book it."""
        self.ensure_one()
        now = fields.Datetime.now()
        self.write({'state': 'told', 'offered_type_id': room_type.id, 'told_on': now,
                    'told_until': now + timedelta(hours=self.company_id.hotel_waitlist_hours)})
        self.env.ref('hotel_website.mail_template_hotel_waitlist').sudo().send_mail(
            self.id, email_layout_xmlid='hotel_base.mail_layout_hotel')
        _ = self.env._
        self.env['hotel.frontdesk']._hotel_live('waitlist', _("Waiting list: %s was told", self.name),
                                                _("%(room)s, %(dates)s", room=room_type.name, dates=self._stay().dates_label), record=self)

    @api.model
    def _hotel_room_freed(self):
        """A room may have become free: look at the list now instead of at its next turn."""
        if self.sudo().search_count([('state', '=', 'waiting')], limit=1):
            self.env.ref('hotel_website.ir_cron_hotel_waitlist').sudo()._trigger()

    @api.model
    def _cron_waitlist(self):
        """Close what is over, then tell the first in line of every free room."""
        now = fields.Datetime.now()
        self.search([('state', '=', 'told'), ('told_until', '<=', now)]).state = 'expired'
        for company in self.env['res.company'].search([]):
            today = fields.Date.context_today(self.with_context(tz=company.partner_id.tz or 'UTC'))
            entries = self.search([('company_id', '=', company.id), ('state', 'in', ('waiting', 'told'))], order='create_date, id')
            over = entries.filtered(lambda entry: entry.arrival < today)
            over.state = 'expired'
            for entry in (entries - over).filtered(lambda entry: entry.state == 'waiting'):
                if room_type := entry._free_type():
                    entry._tell(room_type)

    # ------------------------------------------------------------------
    # Staff
    # ------------------------------------------------------------------
    def action_tell(self):
        """Tell this guest now, before those ahead of them."""
        for entry in self:
            room_type = entry._free_type()
            if not room_type:
                raise UserError(self.env._("No room is free for %s yet.", entry.name))
            entry._tell(room_type)

    def action_close(self):
        self.filtered(lambda entry: entry.state != 'booked').state = 'expired'

    def action_book(self):
        """A new booking with everything the guest asked for; it closes the entry when it is confirmed."""
        self.ensure_one()
        stay = self._stay()
        partner = self.env['res.partner'].search([('email_normalized', '=', self.email_normalized)], limit=1) \
            or self.env['res.partner'].create({'name': self.name, 'email': self.email, 'phone': self.phone})
        room_type = self.offered_type_id or self.room_type_id or self._free_type()
        line = {'stay_type': self.stay_type, 'check_in': stay.check_in, 'check_out': stay.check_out, 'adults': self.adults,
                'children': self.children, 'room_type_id': room_type.id}
        if self.stay_type == 'day_use' and room_type:
            line['dayuse_product_id'] = stay.dayuse_product(room_type).id
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hotel.booking', 'views': [(False, 'form')],
            'context': {'default_partner_id': partner.id, 'default_line_ids': [Command.create(line)]},
        }

    @api.model
    def _hotel_attention(self):
        """Guests who were told and have not booked: a call helps before the next one is asked."""
        if not self.has_access('read'):
            return []
        _ = self.env._
        return [{
            'key': f'waitlist-{entry.id}', 'tone': 'warning', 'icon': 'fa-phone', 'title': _("Call %s from the waiting list", entry.name),
            'text': _("Told that a room is free (%(room)s), has not booked yet. First in line until %(time)s.", room=entry.offered_type_id.name,
                      time=format_datetime(self.env, entry.told_until, tz=entry.company_id.partner_id.tz, dt_format='EEE HH:mm')),
            'due': fields.Datetime.to_string(entry.told_until), 'room_id': False, 'booking_id': False, 'res_model': self._name, 'res_id': entry.id,
        } for entry in self.search([('state', '=', 'told'), ('company_id', 'in', self.env.companies.ids)], order='told_until')]


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    def write(self, vals):
        res = super().write(vals)
        if vals.keys() & {'check_in', 'check_out', 'room_type_id'}:
            self.env['hotel.waitlist']._hotel_room_freed()
        return res


class HotelRoomBlock(models.Model):
    _inherit = 'hotel.room.block'

    def write(self, vals):
        res = super().write(vals)
        self.env['hotel.waitlist']._hotel_room_freed()
        return res

    def unlink(self):
        res = super().unlink()
        self.env['hotel.waitlist']._hotel_room_freed()
        return res
