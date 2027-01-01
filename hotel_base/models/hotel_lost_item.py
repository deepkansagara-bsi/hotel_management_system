import re
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

LOST_STATES = [
    ('reported', 'Reported by Guest'), ('found', 'Found'), ('told', 'Guest Told'),
    ('returned', 'Returned'), ('sent', 'Sent'), ('disposed', 'Disposed'),
]
LOST_CATEGORIES = [
    ('electronics', 'Electronics'), ('clothing', 'Clothing'), ('documents', 'Documents and Cards'),
    ('jewellery', 'Jewellery and Watches'), ('bags', 'Bags'), ('toiletries', 'Toiletries'),
    ('money', 'Money'), ('keys', 'Keys'), ('toys', 'Toys'), ('other', 'Other'),
]
MAX_OPEN_REPORTS = 5  # per booking: the website cannot flood the desk
MATCH_SCORE = 4
COMMON_WORDS = {'the', 'and', 'for', 'with', 'left', 'lost', 'found', 'room', 'behind', 'think', 'have', 'was', 'one', 'item',
                'near', 'from', 'that', 'this', 'small', 'large', 'pair', 'please', 'maybe', 'forgot', 'your', 'his', 'her'}


class HotelLostItem(models.Model):
    """Something a housekeeper found, or something a guest says they left behind; matching the two brings it home."""
    _name = 'hotel.lost.item'
    _description = 'Lost and Found'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'id desc'
    _rec_names_search = ['name', 'room_id', 'booking_id']

    name = fields.Char(string="What", required=True, tracking=True)
    description = fields.Text(string="Details")
    guest_report = fields.Text(string="The Guest's Words", readonly=True, copy=False)
    category = fields.Selection(LOST_CATEGORIES, default='other', required=True)
    state = fields.Selection(LOST_STATES, default='found', required=True, index=True, tracking=True, copy=False,
                             group_expand=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    room_id = fields.Many2one('hotel.room', string="Room", index=True, tracking=True)
    found_by = fields.Many2one('res.users', string="Found By", default=lambda self: self.env.user, copy=False)
    found_on = fields.Datetime(string="Found On", default=fields.Datetime.now, copy=False)
    location = fields.Char(string="Kept At", tracking=True)
    booking_id = fields.Many2one(
        'hotel.booking', string="Stay", index='btree_not_null', tracking=True,
        help="The stay it most likely belongs to: the last guest of the room. Change it when you know better.")
    partner_id = fields.Many2one(related='booking_id.partner_id', string="Guest", store=True)
    keep_until = fields.Date(string="Keep Until", compute='_compute_keep_until', store=True)
    suggestion_ids = fields.Many2many('hotel.lost.item', string="Possible Matches", compute='_compute_suggestion_ids')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('room_id') and not vals.get('booking_id'):
                room = self.env['hotel.room'].browse(vals['room_id'])
                vals['booking_id'] = self.env['hotel.booking.line']._hotel_room_stay(room).booking_id.id
                vals.setdefault('company_id', room.company_id.id)
        return super().create(vals_list)

    @api.depends('found_on', 'company_id.hotel_lost_keep_days')
    def _compute_keep_until(self):
        for item in self:
            item.keep_until = item.found_on and item.found_on.date() + timedelta(days=item.company_id.hotel_lost_keep_days)

    # ------------------------------------------------------------------
    # Matching reports with finds
    # ------------------------------------------------------------------
    def _hotel_words(self):
        text = " ".join(filter(None, (self.name, self.description, self.guest_report))).lower()
        return {word.rstrip('s') for word in re.findall(r'\w{3,}', text) if word not in COMMON_WORDS}

    def _hotel_match_score(self, report):
        """How likely the find ``self`` is what ``report`` describes (0: no)."""
        stay = report.booking_id
        if self.found_on and stay.check_in and self.found_on < stay.check_in - timedelta(days=1):
            return 0
        words = len(self._hotel_words() & report._hotel_words())
        same_category = self.category == report.category != 'other'
        if not words and 'other' not in (self.category, report.category) and not same_category:
            return 0
        return 3 * words + 4 * (self.booking_id == stay) + 3 * bool(self.room_id & stay.line_ids.room_id) + same_category

    @api.depends('state', 'name', 'description', 'category', 'room_id', 'booking_id')
    def _compute_suggestion_ids(self):
        reports = self.search([('state', '=', 'reported')])
        finds = self.search([('state', '=', 'found'), ('guest_report', '=', False)])
        for item in self:
            if item.state == 'reported':
                scored = [(find._hotel_match_score(item), find) for find in finds]
            elif item.state == 'found' and not item.guest_report:
                scored = [(item._hotel_match_score(report), report) for report in reports]
            else:
                scored = []
            best = sorted((pair for pair in scored if pair[0] >= MATCH_SCORE), key=lambda pair: -pair[0])[:6]
            item.suggestion_ids = [Command.set([other.id for _score, other in best])]

    def action_hotel_match(self):
        """One tap on a suggestion: ``self`` and the record in the context are the same thing. The find stays, takes the
        stay and the words of the report, and the guest is told."""
        self.ensure_one()
        pair = self | self.browse(self.env.context.get('hotel_match_id'))
        report = pair.filtered(lambda item: item.state == 'reported')
        find = pair - report
        if len(report) != 1 or len(find) != 1 or find.state != 'found':
            raise UserError(self.env._("Link one report of a guest with one item that was found."))
        find.write({'booking_id': report.booking_id.id,
                    'guest_report': "\n".join(filter(None, (report.name, report.description)))})
        find.message_post(body=self.env._("Matched with the guest's report: %s", report.name))
        report.message_post(body=self.env._("Found: %s", find._get_html_link()))
        report.active = False
        if find.partner_id.email:
            find.action_tell_guest()
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': find.id, 'views': [(False, 'form')]}

    # ------------------------------------------------------------------
    # What happens to the item
    # ------------------------------------------------------------------
    def action_tell_guest(self):
        template = self.env.ref('hotel_base.mail_template_hotel_lost_found')
        for item in self:
            if not item.partner_id.email:
                raise UserError(self.env._(
                    "There is no email address for the guest of \"%s\". Choose the stay, or call the guest.", item.name))
            item.message_post_with_source(template, subtype_xmlid='mail.mt_comment', attachment_ids=[
                Command.create({'name': f'{item.name}.jpg', 'datas': item.image_1024, 'res_model': 'mail.compose.message'})
            ] if item.image_1024 else [])
        self.state = 'told'

    def action_returned(self):
        self.state = 'returned'

    def action_sent(self):
        self.state = 'sent'

    def action_disposed(self):
        self.state = 'disposed'

    # ------------------------------------------------------------------
    # Website, desk and reminders
    # ------------------------------------------------------------------
    @api.model
    def _hotel_report_lost(self, booking, name, description=''):
        """A guest says they left something behind (website): one report for the desk to match with the finds."""
        booking.ensure_one()
        name = (name or '').strip()[:80]
        if not name or booking.state not in ('checked_in', 'checked_out'):
            raise UserError(self.env._("Tell us what you left behind during your stay."))
        Item = self.sudo()
        reports = Item.search([('booking_id', '=', booking.id), ('state', '=', 'reported')])
        if same := reports.filtered(lambda item: item.name.lower() == name.lower()):
            return same[0]
        if len(reports) >= MAX_OPEN_REPORTS:
            raise UserError(self.env._("We have your reports and will be in touch. Call us for anything else."))
        rooms = booking.line_ids.room_id
        item = Item.create({
            'name': name, 'description': (description or '').strip()[:1000], 'state': 'reported',
            'booking_id': booking.id, 'company_id': booking.company_id.id, 'found_by': False, 'found_on': False,
        })
        item.room_id = rooms[:1] if len(rooms) == 1 else False
        self.env['hotel.frontdesk']._hotel_live(
            'lost', self.env._("A guest is missing something"),
            self.env._("%(guest)s: %(item)s", guest=booking.partner_id.name, item=name),
            record=item, booking=booking, tone='warning')
        return item

    @api.model
    def _hotel_attention(self):
        if not self.has_access('read'):
            return []
        today = self.env.company._hotel_today()
        items = self.search(['|', ('state', '=', 'reported'), '&', ('state', 'in', ('found', 'told')),
                             ('keep_until', '<=', today)], order='state desc, id')
        result = []
        for item in items:
            reported = item.state == 'reported'
            result.append({
                'key': f'lost-{item.id}', 'tone': 'warning' if reported else 'info',
                'icon': 'fa-search' if reported else 'fa-hourglass-end',
                'title': self.env._("Guest is missing: %s", item.name) if reported else
                self.env._("Kept long enough: %s", item.name),
                'text': " · ".join(filter(None, (item.partner_id.name, item.booking_id.name, item.location))),
                'due': False, 'room_id': item.room_id.id, 'booking_id': item.booking_id.id,
                'res_model': self._name, 'res_id': item.id,
            })
        return result

    @api.model
    def _cron_keep_reminder(self):
        """Once a day: tell the desk about the items that were kept long enough."""
        items = self.search([('state', 'in', ('found', 'told'))]).filtered(
            lambda item: item.keep_until and item.keep_until <= item.company_id._hotel_today())
        for company, late in items.grouped('company_id').items():
            self.env['hotel.frontdesk']._hotel_live(
                'lost', self.env._("Lost and found"),
                self.env._("%(count)s item(s) of %(hotel)s are past their keeping time.", count=len(late), hotel=company.name),
                record=late[0], tone='warning')
