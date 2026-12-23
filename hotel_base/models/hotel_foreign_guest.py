"""Register of foreign guests (in India: Form C). The hotel types each record into the government's portal by hand: this
system has no connection to it. One record per foreign guest per stay; identity comes from the contact, the rest is here."""
import csv
import io
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime

SEXES = [('female', 'Female'), ('male', 'Male'), ('x', 'Other or unspecified')]
VISA_TYPES = [
    ('tourist', 'Tourist'), ('business', 'Business'), ('employment', 'Employment'), ('student', 'Student'),
    ('medical', 'Medical'), ('conference', 'Conference'), ('entry', 'Entry or family'),
    ('resident', 'Resident or overseas citizen'), ('free', 'No visa needed'), ('other', 'Other'),
]
PURPOSES = [
    ('tourism', 'Holiday and sightseeing'), ('business', 'Business'), ('family', 'Visiting family or friends'),
    ('medical', 'Medical treatment'), ('studies', 'Studies'), ('conference', 'Conference or event'),
    ('transit', 'Transit'), ('other', 'Other'),
]
# What the register asks, grouped and in the order it is typed into the portal.
SHEET = [
    ('Guest', ['partner_id', 'sex', 'birthdate', 'nationality_id', 'home_address', 'local_contact']),
    ('Passport', ['passport_number', 'passport_place', 'passport_issued', 'passport_expiry']),
    ('Visa', ['visa_type', 'visa_number', 'visa_place', 'visa_issued', 'visa_expiry']),
    ('Journey', ['arrived_from', 'arrival_date', 'arrived_on', 'departure', 'room_names', 'purpose', 'next_destination']),
]
REQUIRED = ('sex', 'birthdate', 'nationality_id', 'home_address', 'local_contact', 'passport_number', 'passport_place',
            'passport_issued', 'passport_expiry', 'visa_type', 'visa_number', 'visa_place', 'visa_issued', 'visa_expiry',
            'arrived_from', 'arrival_date', 'purpose', 'next_destination')
VISA_PAPER = ('visa_number', 'visa_place', 'visa_issued', 'visa_expiry')  # not asked without a visa
# A cell a spreadsheet would run as a formula; a phone number may start with a plus.
FORMULA = re.compile(r'[=@\t\r]|[+-](?![\d\s()/-]*$)')
# Facts of a person that stay true from one stay to the next.
CARRIED = ('sex', 'passport_place', 'passport_issued', 'passport_expiry', 'home_address')


class HotelForeignGuest(models.Model):
    _name = 'hotel.foreign.guest'
    _description = 'Foreign Guest Registration'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'due, id'

    booking_id = fields.Many2one('hotel.booking', required=True, index=True, ondelete='cascade', readonly=True)
    partner_id = fields.Many2one('res.partner', string="Guest", required=True, index=True, ondelete='restrict', readonly=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True)
    guest_lantern = fields.Json(related='booking_id.guest_lantern')
    nationality_id = fields.Many2one(related='partner_id.hotel_nationality_id', readonly=False)
    birthdate = fields.Date(related='partner_id.hotel_birthdate', readonly=False)
    passport_number = fields.Char(related='partner_id.hotel_passport_number', readonly=False)
    visa_number = fields.Char(related='partner_id.hotel_visa_number', readonly=False)
    visa_expiry = fields.Date(related='partner_id.hotel_visa_expiry', readonly=False, string="Visa Valid Until")
    id_document = fields.Binary(related='partner_id.hotel_id_document', readonly=False, string="Passport Photo Page")
    sex = fields.Selection(SEXES)
    passport_place = fields.Char(string="Passport Issued At")
    passport_issued = fields.Date(string="Passport Issued On")
    passport_expiry = fields.Date(string="Passport Valid Until")
    visa_type = fields.Selection(VISA_TYPES)
    visa_place = fields.Char(string="Visa Issued At")
    visa_issued = fields.Date(string="Visa Issued On")
    arrived_from = fields.Char(help="City and country the guest came from.")
    arrival_date = fields.Date(string="Arrival in the Country")
    purpose = fields.Selection(PURPOSES, string="Purpose of Visit")
    next_destination = fields.Char()
    home_address = fields.Char(string="Address at Home", compute='_compute_home_address', store=True, readonly=False)
    local_contact = fields.Char(
        string="Contact in the Country", compute='_compute_local_contact', store=True, readonly=False,
        help="Phone number or address where the guest can be reached during the visit.")
    arrived_on = fields.Datetime(string="Checked In", readonly=True, copy=False)
    checked_in_by = fields.Many2one('res.users', readonly=True, copy=False)
    departure = fields.Datetime(related='booking_id.check_out', string="Departure")
    room_names = fields.Char(string="Room", compute='_compute_room_names')
    due = fields.Datetime(string="Register By", compute='_compute_due', store=True)
    submitted_ref = fields.Char(string="Portal Reference", copy=False, tracking=True,
                                help="The number the government portal gave after you typed the form in.")
    submitted_on = fields.Datetime(string="Submitted On", readonly=True, copy=False, tracking=True)
    submitted_by = fields.Many2one('res.users', readonly=True, copy=False)
    state = fields.Selection(
        [('incomplete', 'Incomplete'), ('ready', 'Ready'), ('submitted', 'Submitted')],
        compute='_compute_state', store=True, default='incomplete', tracking=True)
    missing = fields.Char(string="Still Missing", compute='_compute_missing')
    urgency = fields.Selection(
        # The keys sort as they are read: groups come most urgent first.
        [('1_overdue', 'Overdue'), ('2_soon', 'Due now'), ('3_later', 'Due later'), ('4_done', 'Submitted')],
        compute='_compute_urgency', store=True)
    reminded_on = fields.Datetime(readonly=True, copy=False)
    escalated_on = fields.Datetime(readonly=True, copy=False)
    sheet = fields.Json(compute='_compute_sheet')

    _booking_guest = models.Constraint('unique(booking_id, partner_id)', "This guest already has a record for the stay.")

    @api.depends('partner_id.name', 'booking_id.name')
    def _compute_display_name(self):
        for record in self:
            record.display_name = f"{record.partner_id.name} · {record.booking_id.name}"

    @api.depends('partner_id')
    def _compute_home_address(self):
        for record in self:
            partner = record.partner_id
            if not record.home_address and (partner.street or partner.city):
                record.home_address = ", ".join(filter(None, (
                    partner.street, partner.street2, partner.city, partner.zip, partner.country_id.name)))

    @api.depends('partner_id')
    def _compute_local_contact(self):
        for record in self:
            record.local_contact = record.local_contact or record.partner_id.phone

    @api.depends('booking_id.line_ids.room_id')
    def _compute_room_names(self):
        for record in self:
            record.room_names = ", ".join(record.booking_id.line_ids.room_id.mapped('name'))

    @api.depends('arrived_on', 'booking_id.company_id.hotel_register_hours')
    def _compute_due(self):
        for record in self:
            record.due = record.arrived_on and record.arrived_on + timedelta(hours=record.company_id.hotel_register_hours)

    def _hotel_missing(self):
        """Names of the fields the register still asks for."""
        self.ensure_one()
        skip = VISA_PAPER if self.visa_type == 'free' else ()
        return [name for name in REQUIRED if name not in skip and not self[name]]

    @api.depends('submitted_on', *REQUIRED)
    def _compute_state(self):
        for record in self:
            record.state = 'submitted' if record.submitted_on else 'incomplete' if record._hotel_missing() else 'ready'

    @api.depends(*REQUIRED)
    def _compute_missing(self):
        for record in self:
            record.missing = ", ".join(record._fields[name]._description_string(self.env) for name in record._hotel_missing())

    def _hotel_lead(self):
        """How long before the deadline the desk is reminded."""
        return timedelta(hours=min(6, self.company_id.hotel_register_hours / 2))

    def _hotel_urgency(self):
        """Urgency at this moment; the stored field, for grouping, is only as fresh as its last computation."""
        now = fields.Datetime.now()
        return ('4_done' if self.submitted_on else '3_later' if not self.due else '1_overdue' if self.due <= now else
                '2_soon' if self.due - self._hotel_lead() <= now else '3_later')

    @api.depends('due', 'submitted_on')
    def _compute_urgency(self):
        for record in self:
            record.urgency = record._hotel_urgency()

    def _hotel_value(self, name):
        """The value as it is typed into the portal: dates as day/month/year, lists by their words."""
        self.ensure_one()
        field, value = self._fields[name], self[name]
        if not value:
            return ''
        if field.type == 'date':
            return value.strftime('%d/%m/%Y')
        if field.type == 'datetime':
            return format_datetime(self.env, value, tz=self.company_id.partner_id.tz or 'UTC', dt_format='dd/MM/yyyy HH:mm')
        if field.type == 'selection':
            return dict(field._description_selection(self.env))[value]
        return value.display_name if field.type == 'many2one' else value

    @api.depends(*REQUIRED, 'arrived_on', 'departure', 'room_names')
    def _compute_sheet(self):
        for record in self:
            record.sheet = [{'group': group, 'rows': [
                {'label': record._fields[name]._description_string(self.env),
                 'value': record.partner_id.name if name == 'partner_id' else record._hotel_value(name)}
                for name in names if record.visa_type != 'free' or name not in VISA_PAPER]} for group, names in SHEET]

    @api.model_create_multi
    def create(self, vals_list):
        """A returning guest is not asked again for what does not change from stay to stay."""
        for vals in vals_list:
            previous = self.sudo().search([('partner_id', '=', vals['partner_id'])], order='id desc', limit=1)
            for name in CARRIED:
                if previous[name]:
                    vals.setdefault(name, previous[name])
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_submit(self):
        """The receptionist typed the record into the portal and notes its reference."""
        for record in self:
            if record.state != 'ready':
                raise UserError(self.env._("%(guest)s: complete the record first. Missing: %(fields)s",
                                           guest=record.partner_id.name, fields=record.missing or '-'))
            if not record.submitted_ref:
                raise UserError(self.env._("Enter the reference the portal gave for %(guest)s.", guest=record.partner_id.name))
            record.write({'submitted_on': fields.Datetime.now(), 'submitted_by': self.env.uid})
            record.activity_ids.action_done()

    def action_reopen(self):
        self.write({'submitted_on': False, 'submitted_by': False})

    @api.model
    def action_open(self):
        """The register, most urgent first: urgency changes with the clock, so it is worked out again when opened."""
        self.search([('submitted_on', '=', False)])._compute_urgency()
        return self.env['ir.actions.act_window']._for_xml_id('hotel_base.action_hotel_foreign_guest')

    def _hotel_chosen(self):
        """The selected records, or the whole register when nothing is selected."""
        return self or self.search([('arrived_on', '!=', False)])

    def action_print_register(self):
        return self.env.ref('hotel_base.action_report_hotel_foreign_guests').report_action(self._hotel_chosen())

    def action_export_csv(self):
        records = self._hotel_chosen()
        if not records:
            raise UserError(self.env._("There is nothing to export yet."))
        names = [name for _group, group in SHEET for name in group] + ['state', 'submitted_ref', 'submitted_on']
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(records._fields[name]._description_string(self.env) for name in names)
        for record in records:
            row = (record.partner_id.name if name == 'partner_id' else record._hotel_value(name) for name in names)
            writer.writerow(f"'{cell}" if FORMULA.match(cell) else cell for cell in row)
        filename = f'foreign-guests-{fields.Date.context_today(self)}.csv'
        Attachment = self.env['ir.attachment']
        Attachment.search([('res_model', '=', self._name), ('name', '=', filename), ('create_uid', '=', self.env.uid)]).unlink()
        export = Attachment.create({'name': filename, 'raw': out.getvalue().encode('utf-8-sig'), 'mimetype': 'text/csv',
                                    'res_model': self._name, 'res_id': records[0].id})
        return {'type': 'ir.actions.act_url', 'url': f'/web/content/{export.id}?download=true', 'target': 'download'}

    # ------------------------------------------------------------------
    # Reminders and the attention list
    # ------------------------------------------------------------------
    def _hotel_due_text(self):
        self.ensure_one()
        when = format_datetime(self.env, self.due, tz=self.company_id.partner_id.tz or 'UTC', dt_format='EEE d MMM, HH:mm')
        name = self.company_id.hotel_register_name
        if self._hotel_urgency() == '1_overdue':
            return self.env._("%(register)s was due %(when)s", register=name, when=when)
        return self.env._("%(register)s due by %(when)s", register=name, when=when)

    @api.model
    def _hotel_remind(self):
        """Hourly: tell the front desk before a registration is due, and once more when it is overdue."""
        waiting = self.sudo().search([('arrived_on', '!=', False), ('submitted_on', '=', False),
                                      ('company_id.hotel_register_enabled', '=', True)])
        waiting._compute_urgency()
        now = fields.Datetime.now()
        for record in waiting.filtered(lambda r: r.urgency in ('1_overdue', '2_soon')):
            stamp = 'escalated_on' if record.urgency == '1_overdue' else 'reminded_on'
            if record[stamp]:
                continue
            record[stamp] = now
            text = record._hotel_due_text()
            self.env['hotel.frontdesk']._hotel_live(
                'foreign_guest', record.partner_id.name, text, record=record, booking=record.booking_id,
                tone='danger' if stamp == 'escalated_on' else 'warning')
            user = record.checked_in_by
            if not user or user._is_superuser() or user.share:
                user = self.env.ref('hotel_base.group_hotel_receptionist').sudo().all_user_ids.filtered(
                    lambda u: record.company_id in u.company_ids and not u._is_superuser())[:1]
            record.activity_schedule('mail.mail_activity_data_todo', summary=text, user_id=user.id or self.env.uid,
                                     date_deadline=fields.Date.context_today(record, record.due))

    @api.model
    def _hotel_attention(self):
        if not self.has_access('read'):
            return []
        records = self.search([('arrived_on', '!=', False), ('submitted_on', '=', False),
                               ('company_id', 'in', self.env.companies.filtered('hotel_register_enabled').ids)])
        tones = {'1_overdue': 'danger', '2_soon': 'warning', '3_later': 'info'}
        return [{
            'key': f'foreign_guest-{record.id}', 'tone': tones[record._hotel_urgency()], 'icon': 'fa-globe',
            'title': f'{record.company_id.hotel_register_name}: {record.partner_id.name}',
            'text': self.env._("ready to submit") if record.state == 'ready' else self.env._("details missing"),
            'due': fields.Datetime.to_string(record.due), 'room_id': record.booking_id.line_ids.room_id[:1].id,
            'booking_id': record.booking_id.id, 'res_model': self._name, 'res_id': record.id,
        } for record in records.sorted('due')]


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    foreign_guest_ids = fields.One2many('hotel.foreign.guest', 'booking_id', string="Foreign Guest Records",
                                        groups='hotel_base.group_hotel_receptionist')

    def _hotel_foreign_partners(self):
        """Everyone on the stay who is not of the hotel's country: the main guest first, then the others."""
        self.ensure_one()
        home = self.company_id.country_id
        return (self.partner_id | self.guest_ids.sorted('id')).filtered(
            lambda partner: home and partner.hotel_nationality_id and partner.hotel_nationality_id != home)

    def _hotel_foreign_record(self, partner):
        """The registration record of ``partner`` on this stay, made when it is first needed."""
        self.ensure_one()
        Register = self.env['hotel.foreign.guest'].sudo()
        return Register.search([('booking_id', '=', self.id), ('partner_id', '=', partner.id)]) \
            or Register.create({'booking_id': self.id, 'partner_id': partner.id})

    def _hotel_foreign_sync(self, arrived=None):
        """Keep one record per foreign guest of the stay; guests in house get the time their deadline runs from."""
        for booking in self.sudo():
            foreign = booking._hotel_foreign_partners()
            booking.foreign_guest_ids.filtered(
                lambda record: record.partner_id not in foreign and not record.submitted_on).unlink()
            if booking.state != 'checked_in' or not booking.company_id.hotel_register_enabled:
                continue
            for partner in foreign:
                record = booking._hotel_foreign_record(partner)
                if not record.arrived_on:
                    record.write({'arrived_on': arrived or fields.Datetime.now(), 'checked_in_by': self.env.uid})

    def action_check_in(self):
        res = super().action_check_in()
        self._hotel_foreign_sync()
        return res

    def write(self, vals):
        res = super().write(vals)
        if {'partner_id', 'guest_ids'} & vals.keys():
            self.filtered(lambda booking: booking.state == 'checked_in')._hotel_foreign_sync()
        return res
