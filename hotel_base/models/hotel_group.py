import base64
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import clean_context, email_normalize, format_amount, format_date

from .hotel_rate_rules import GUEST_DATE

GROUP_STATES = [
    ('request', 'Request'), ('draft', 'Planning'), ('held', 'Rooms Held'), ('confirmed', 'Confirmed'),
    ('released', 'Released'), ('cancelled', 'Cancelled'),
]
GROUP_KINDS = [('wedding', 'Wedding'), ('tour', 'Tour'), ('conference', 'Conference'), ('other', 'Other')]
BILLING = [
    ('organiser', 'Organiser pays everything'),
    ('rooms', 'Organiser pays the rooms, guests pay their extras'),
    ('own', 'Everybody pays their own'),
]
HOLD_DAYS = 14  # how long rooms are held when no other deadline is set
DEADLINE_SOON = 3  # days before the holds end that the desk is reminded
NAMES_SOON = 7  # days before arrival that missing names are chased
MONEY_DAYS = 365  # how long after a group left the desk is reminded of its money
# Website requests: enough for a family with a few events, too few to fill the desk's list
MAX_OPEN_REQUESTS = 3
MAX_NIGHTS = 30


class HotelGroup(models.Model):
    """A wedding, tour or conference. Every room is a normal booking with ``group_id``; the group holds what they share."""
    _name = 'hotel.group'
    _description = 'Group Booking'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'arrival desc, id desc'
    _rec_names_search = ['name', 'reference', 'partner_id']

    name = fields.Char(string="Event", required=True, tracking=True)
    reference = fields.Char(required=True, readonly=True, copy=False, default='/')
    kind = fields.Selection(GROUP_KINDS, default='wedding', required=True)
    state = fields.Selection(GROUP_STATES, default='draft', required=True, readonly=True, copy=False, index=True, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string="Organiser", required=True, tracking=True, index=True)
    organiser_phone = fields.Char(related='partner_id.phone', readonly=False, string="Phone")
    organiser_email = fields.Char(related='partner_id.email', readonly=False, string="Email")
    lang = fields.Char(default=lambda self: self.env.lang)
    arrival = fields.Date(required=True, tracking=True)
    departure = fields.Date(required=True, tracking=True)
    deadline = fields.Datetime(
        string="Rooms Held Until", tracking=True, default=lambda self: fields.Datetime.now() + timedelta(days=HOLD_DAYS),
        help="Rooms that are not confirmed by then are released.")
    billing = fields.Selection(BILLING, default='rooms', required=True, tracking=True)
    room_plan = fields.Json(string="Rooms and Prices", copy=True,
                            help="[{'type': room type id, 'rooms': number, 'price': group price per night or 0}]")
    request_note = fields.Text(string="Their Wishes")
    note = fields.Text(string="Internal Notes")
    booking_ids = fields.One2many('hotel.booking', 'group_id', string="Bookings")
    room_booking_ids = fields.One2many('hotel.booking', 'group_id', string="Guest List", domain=[('state', '!=', 'cancelled')])
    payment_ids = fields.One2many('account.payment', 'hotel_group_id', string="Group Payments")
    guest_file = fields.Binary(string="Guest List File", attachment=False, copy=False)
    guest_file_name = fields.Char(copy=False)
    room_count = fields.Integer(compute='_compute_rooms', string="Rooms")
    wanted_count = fields.Integer(compute='_compute_rooms', string="Rooms Wanted")
    unnamed_count = fields.Integer(compute='_compute_rooms', string="Rooms to Name")
    in_house_count = fields.Integer(compute='_compute_rooms', string="Checked In")
    amount_stay = fields.Monetary(compute='_compute_amounts', string="All Rooms and Extras")
    amount_total = fields.Monetary(compute='_compute_amounts', string="Organiser's Bill")
    amount_paid = fields.Monetary(compute='_compute_amounts', string="Paid by the Organiser")
    amount_due = fields.Monetary(compute='_compute_amounts', string="Organiser Still to Pay")
    invoice_count = fields.Integer(compute='_compute_invoices')
    to_invoice_count = fields.Integer(compute='_compute_invoices')
    payment_count = fields.Integer(compute='_compute_invoices')

    _dates_check = models.Constraint('CHECK (departure > arrival)', "The departure must be after the arrival.")

    @api.depends('name', 'partner_id.name')
    def _compute_display_name(self):
        for group in self:
            group.display_name = " · ".join(filter(None, (group.name, group.partner_id.name)))

    def _active_bookings(self):
        return self.booking_ids.filtered(lambda booking: booking.state not in ('cancelled', 'no_show'))

    @api.depends('booking_ids.state', 'booking_ids.group_guest_name', 'room_plan')
    def _compute_rooms(self):
        for group in self:
            active = group._active_bookings()
            group.room_count = len(active.line_ids)
            group.wanted_count = sum(entry['rooms'] for entry in group.room_plan or [])
            group.unnamed_count = len(active.filtered(
                lambda booking: booking.state in ('draft', 'confirmed') and not booking.group_guest_name))
            group.in_house_count = len(active.filtered(lambda booking: booking.state == 'checked_in'))

    @api.depends('billing', 'booking_ids.state', 'booking_ids.amount_total', 'booking_ids.line_ids.price_total',
                 'payment_ids.state', 'payment_ids.amount')
    def _compute_amounts(self):
        for group in self:
            total = stay = 0.0
            for booking in group.booking_ids:
                coming = booking._hotel_unposted_total() if booking.state in ('draft', 'confirmed', 'checked_in') else 0.0
                stay += booking.amount_total + coming
                if group.billing != 'own':
                    total += booking._hotel_lines_total(booking._hotel_organiser_lines()) + coming
                if group.billing == 'organiser':
                    total += sum(amount for _date, _label, amount in booking._hotel_extra_charges())
            payments = group.payment_ids.filtered(lambda payment: payment.state in ('in_process', 'paid'))
            group.amount_stay = group.currency_id.round(stay)
            group.amount_total = group.currency_id.round(total)
            group.amount_paid = sum(p.amount if p.payment_type == 'inbound' else -p.amount for p in payments)
            group.amount_due = group.currency_id.round(total - group.amount_paid)

    def _organiser_open_lines(self):
        """Folio lines of the organiser's bill that are on no invoice yet."""
        return self.env['sale.order.line'].union(*(
            booking._hotel_organiser_lines() for booking in self.booking_ids)).filtered(lambda line: line.qty_to_invoice > 0)

    def _invoices(self):
        return self.booking_ids.folio_id.invoice_ids.filtered(lambda move: move.move_type == 'out_invoice')

    @api.depends('booking_ids.folio_id.order_line.qty_to_invoice', 'payment_ids', 'billing')
    def _compute_invoices(self):
        for group in self:
            group.invoice_count = len(group.sudo()._invoices())
            group.to_invoice_count = len(group.sudo()._organiser_open_lines())
            group.payment_count = len(group.payment_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', '/') == '/':
                vals['reference'] = self.env['ir.sequence'].next_by_code('hotel.group') or '/'
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if self.sudo().booking_ids or self.sudo().payment_ids:
            raise UserError(self.env._("A group with bookings or payments is kept. Cancel it instead."))

    def write(self, vals):
        if 'room_plan' in vals:
            self._check_agreed_prices(vals['room_plan'])
        if 'billing' in vals:
            self._check_who_pays(vals['billing'])
        before = {group: (group.arrival, group.departure, group._prices()) for group in self}
        res = super().write(vals)
        for group, (arrival, departure, prices) in before.items():
            bookings = group.booking_ids
            if (arrival, departure) != (group.arrival, group.departure):
                # rooms whose guest has their own dates keep them
                group._move_lines(bookings.filtered(lambda b: b.state in ('draft', 'confirmed')).line_ids, arrival, departure)
            if prices != group._prices():
                lines = bookings.filtered(lambda b: b.state == 'draft').line_ids
                self.env.add_to_compute(lines._fields['price_total'], lines)
            if 'deadline' in vals:
                bookings.filtered(lambda b: b.state == 'draft').hold_expiry = group.deadline
            if 'partner_id' in vals or 'billing' in vals:
                group._apply_billing()
        return res

    def _stay_times(self, arrival, departure):
        """Check-in and check-out moment of the hotel's usual times."""
        Line = self.env['hotel.booking.line'].with_company(self.company_id)
        return (Line._hotel_datetime(arrival, self.company_id.hotel_checkin_time),
                Line._hotel_datetime(departure, self.company_id.hotel_checkout_time))

    def _move_lines(self, lines, arrival, departure):
        old = self._stay_times(arrival, departure)
        check_in, check_out = self._stay_times(self.arrival, self.departure)
        lines.filtered(lambda line: (line.check_in, line.check_out) == old).write(
            {'check_in': check_in, 'check_out': check_out})

    def _prices(self):
        """{room type id: group price per night} of the types that have one."""
        return {entry['type']: entry['price'] for entry in self.room_plan or [] if entry.get('price')}

    def _check_agreed_prices(self, plan):
        """A price the group has confirmed is not changed behind its back."""
        new = {entry['type']: entry.get('price') or 0.0 for entry in plan or []}
        for group in self.filtered(lambda group: group.state == 'confirmed'):
            booked = group._active_bookings().line_ids.room_type_id
            for room_type in booked:
                if room_type.id in new and new[room_type.id] != group._prices().get(room_type.id, 0.0):
                    raise UserError(self.env._(
                        "The price of %s is confirmed. Change single rooms on their bookings.", room_type.name))

    def _check_who_pays(self, billing):
        """What is billed stays with who it was billed to."""
        if any(group._billing_is_fixed(billing) for group in self.sudo() if group.billing != billing):
            raise UserError(self.env._(
                "\"Who pays\" can no longer be changed: a room of this group is checked out, or a bill is already made. "
                "Change single bookings instead."))

    def _billing_is_fixed(self, billing):
        """Whether changing to ``billing`` would move money that is billed already. Extension point: hotel_pos."""
        return 'checked_out' in self.booking_ids.mapped('state') \
            or any(self.booking_ids.folio_id.order_line.mapped('qty_invoiced'))

    @api.model
    def get_room_board(self, group_id, arrival, departure, company_id=False):
        """The room types of the hotel for the widget of ``room_plan``: free on the dates (without the group's own rooms),
        booked for the group, and the usual price of the first night."""
        self.check_access('read')
        group = self.browse(group_id or [])
        group.check_access('read')
        company = group.company_id or self.env['res.company'].browse(company_id) or self.env.company
        types = self.env['hotel.room.type'].search([('company_id', '=', company.id)])
        arrival, departure = fields.Date.to_date(arrival), fields.Date.to_date(departure)
        free, start, end = {}, False, False
        if arrival and departure and arrival < departure:
            start, end = (group or self.new({'company_id': company.id}))._stay_times(arrival, departure)
            free = types._get_availability(start, end, group.booking_ids.line_ids.ids)
        booked = group._active_bookings().line_ids if group else self.env['hotel.booking.line']
        return [{
            'id': room_type.id, 'name': room_type.name, 'free': free.get(room_type.id, '-'),
            'blocked': len(booked.filtered(lambda line: line.room_type_id == room_type)),
            'price': company.currency_id.round(room_type._hotel_quote(start, end)['nights'][0][1])
            if start else room_type.list_price,
        } for room_type in types]

    # ------------------------------------------------------------------
    # Rooms
    # ------------------------------------------------------------------
    def _lock(self):
        """Two people at the same second: the second waits here and then sees what the first did."""
        self.env.cr.execute("UPDATE hotel_group SET id = id WHERE id IN %s", (tuple(self.ids),))

    def action_block(self):
        """Make the bookings match the rooms wanted: one held booking per room in the organiser's name (confirmed
        straight away once the group is confirmed), or fewer of them."""
        for group in self:
            group._lock()
            if group.state == 'cancelled':
                raise UserError(self.env._("This group is cancelled."))
            if not group.wanted_count:
                raise UserError(self.env._("Enter how many rooms of which type the group needs."))
            confirmed = group.state == 'confirmed'
            if not confirmed and (not group.deadline or group.deadline <= fields.Datetime.now()):
                raise UserError(self.env._("Set how long the rooms are held: a time ahead."))
            # rooms are never held past the time their guests are due
            due = group._stay_times(group.arrival, group.departure)[0]
            if not confirmed and group.deadline > due > fields.Datetime.now():
                group.deadline = due
            wanted = {entry['type']: entry['rooms'] for entry in group.room_plan or []}
            active = group._active_bookings()
            new = self.env['hotel.booking']
            for room_type in active.line_ids.room_type_id | self.env['hotel.room.type'].browse(wanted):
                of_type = active.filtered(lambda booking: booking.line_ids[:1].room_type_id == room_type)
                missing = wanted.get(room_type.id, 0) - len(of_type)
                if missing > 0:
                    new |= group._create_rooms(room_type, missing)
                elif missing < 0:
                    group._drop_rooms(of_type, -missing)
            if confirmed:
                new.action_confirm()
            else:
                group.state = 'held'
            group.message_post(body=self.env._(
                "Rooms updated: %(count)s room(s) for the group.", count=len(group._active_bookings())))

    def _create_rooms(self, room_type, count):
        if room_type.company_id != self.company_id:
            raise UserError(self.env._("%s belongs to another hotel.", room_type.name))
        check_in, check_out = self._stay_times(self.arrival, self.departure)
        return self.env['hotel.booking'].with_context(clean_context(self.env.context)).create([{
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'group_id': self.id,
            'source': 'phone',
            'hold_expiry': self.deadline,
            'bill_to_partner_id': self.billing != 'own' and self.partner_id.id,
            'line_ids': [Command.create({
                'room_type_id': room_type.id, 'check_in': check_in, 'check_out': check_out,
                'adults': max(room_type.base_adults, 1),
            })],
        } for _number in range(count)])

    def _drop_rooms(self, bookings, count):
        """Give ``count`` rooms back, free of charge: first those nobody is named for and without a room number."""
        free = bookings.filtered(lambda booking: booking.state in ('draft', 'confirmed')).sorted(
            lambda booking: (bool(booking.group_guest_name), bool(booking.line_ids.room_id), -booking.id))
        if len(free) < count:
            raise UserError(self.env._("Guests of these rooms are already in house: they cannot be given back."))
        free[:count].action_cancel(penalty=0.0)

    def action_assign_rooms(self):
        return self._active_bookings().filtered(
            lambda booking: booking.state in ('draft', 'confirmed')).action_auto_assign_rooms()

    def action_confirm(self):
        for group in self:
            group._lock()
            if group.state != 'held':
                raise UserError(self.env._("Block the rooms first."))
            group._active_bookings().filtered(lambda booking: booking.state == 'draft').action_confirm()
            group.state = 'confirmed'
            group._send('hotel_base.mail_template_hotel_group_confirmed')

    def action_cancel(self):
        for group in self:
            if group.in_house_count:
                raise UserError(self.env._("Guests of this group are in house. Check them out first."))
            group._active_bookings().filtered(lambda booking: booking.state in ('draft', 'confirmed')).action_cancel()
            group.state = 'cancelled'

    def action_check_in_all(self):
        """Check in every room that is ready; say which are not, and why."""
        self.ensure_one()
        today = self.company_id._hotel_today()
        done, waiting = 0, []
        for booking in self._active_bookings().filtered(lambda b: b.state in ('draft', 'confirmed')).sorted(
                lambda b: (b.group_guest_name or '', b.id)):
            rooms = booking.line_ids.room_id
            reason = ''
            if booking.state == 'draft':
                reason = self.env._("not confirmed yet")
            elif fields.Datetime.context_timestamp(booking._hotel_tz(), booking.check_in).date() > today:
                reason = self.env._("arrives later")
            elif not booking.group_guest_name:
                reason = self.env._("no guest name yet")
            elif len(rooms) < len(booking.line_ids):
                reason = self.env._("no room number yet")
            elif dirty := rooms.filtered(lambda room: room.housekeeping_state in ('dirty', 'cleaning')):
                reason = self.env._("room %s is not clean", ", ".join(dirty.mapped('name')))
            else:
                try:
                    with self.env.cr.savepoint():
                        booking.action_check_in()
                    done += 1
                except UserError as error:
                    reason = str(error)
            if reason:
                who = " ".join(filter(None, (", ".join(rooms.mapped('name')) or booking.room_type_names,
                                             booking.group_guest_name or booking.name)))
                waiting.append(f"{who}: {reason}")
        summary = self.env._("%(done)s room(s) checked in, %(left)s not.", done=done, left=len(waiting))
        self.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
            summary, Markup().join(Markup("<li>%s</li>") % line for line in waiting)))
        return self._notify(summary, "\n".join(waiting), 'warning' if waiting else 'success')

    def _notify(self, title, message, kind):
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': title, 'message': message, 'type': kind, 'sticky': kind == 'warning',
            'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    # ------------------------------------------------------------------
    # Money
    # ------------------------------------------------------------------
    def _apply_billing(self):
        """The rooms follow who pays; only what is not invoiced yet can move."""
        self.booking_ids.filtered(lambda booking: booking.state in ('draft', 'confirmed', 'checked_in')).write(
            {'bill_to_partner_id': self.billing != 'own' and self.partner_id.id})

    def action_invoice_organiser(self):
        """One invoice for the organiser over all the rooms, of everything on their bill that is not invoiced yet."""
        self.ensure_one()
        self.check_access('write')
        group = self.sudo()  # like check-out: the front desk invoices without holding accounting rights
        lines = group._organiser_open_lines()
        if not lines:
            raise UserError(self.env._(
                "Nothing to invoice yet: room nights come onto the bill at the night audit and at check-out."))
        moves = lines.order_id.with_context(
            hotel_lines=lines.ids, hotel_invoice_partner_id=group.partner_id.id, raise_if_nothing_to_invoice=False,
        )._create_invoices()
        moves.action_post()
        group._reconcile()
        return lines.order_id.browse(self.booking_ids.folio_id.ids).action_view_invoice(moves.with_env(self.env))

    def _reconcile(self):
        """Apply the organiser's payments to the group's open invoices of the organiser."""
        for group in self.sudo():
            group.payment_ids._hotel_apply_to(group._invoices().filtered(
                lambda move: move.commercial_partner_id == group.partner_id.commercial_partner_id))

    def action_register_payment(self):
        self.ensure_one()
        booking = self._active_bookings()[:1] or self.booking_ids[:1]
        if not booking:
            raise UserError(self.env._("Block the rooms first."))
        action = self.env['ir.actions.act_window']._for_xml_id('hotel_base.action_hotel_payment_wizard')
        action['context'] = {'default_booking_id': booking.id, 'default_group_id': self.id, 'dialog_size': 'medium'}
        return action

    def action_view_invoices(self):
        return self.booking_ids.folio_id.action_view_invoice(self._invoices())

    def action_view_payments(self):
        return self.payment_ids._get_records_action(name=self.env._("Group Payments"))

    def action_view_bookings(self):
        return self.booking_ids._get_records_action(name=self.env._("Bookings of %s", self.name))

    # ------------------------------------------------------------------
    # Guest list
    # ------------------------------------------------------------------
    def action_import_guests(self):
        """Names from a CSV or Excel file, read with Odoo's own import readers. Good lines are taken, bad ones listed."""
        self.ensure_one()
        if not self.guest_file:
            raise UserError(self.env._("Choose a CSV or Excel file first."))
        rows = self._read_guest_file()
        done, errors = self._import_guest_rows(rows)
        self.write({'guest_file': False, 'guest_file_name': False})
        summary = self.env._("%(done)s guest(s) imported, %(bad)s line(s) not.", done=done, bad=len(errors))
        self.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
            summary, Markup().join(Markup("<li>%s</li>") % error for error in errors)))
        return self._notify(summary, "\n".join(errors), 'warning' if errors else 'success')

    def _read_guest_file(self):
        reader = self.env['base_import.import'].sudo().create({
            'res_model': 'hotel.group', 'file_name': self.guest_file_name or 'guests.csv',
            'file': base64.b64decode(self.with_context(bin_size=False).guest_file)})
        try:
            _length, rows = reader._read_file({'quoting': '"', 'separator': '', 'encoding': ''})
        except Exception as error:  # noqa: BLE001 - whatever a broken file makes the readers raise
            raise UserError(self.env._("This file cannot be read. Save it as CSV or Excel (.xlsx) and try again.")) from error
        return [[str(value).strip() for value in row] for row in rows]

    def _import_guest_rows(self, rows):
        """``rows`` with a header line: Name, and if wanted Email, Phone, Room Type, Other Guests. Returns
        (lines taken, messages of those refused). A guest already on the list (same email) is updated."""
        _ = self.env._
        headers = [header.lower().strip() for header in rows[0]] if rows else []
        columns = {key: next((headers.index(name) for name in names if name in headers), None) for key, names in {
            'name': ('name', 'guest', 'guest name'), 'email': ('email', 'e-mail'), 'phone': ('phone', 'mobile'),
            'type': ('room type', 'room'), 'companions': ('other guests', 'companions', 'with'),
        }.items()}
        if columns['name'] is None:
            raise UserError(_("The first line must name the columns, with a column \"Name\"."))
        open_rooms = self._active_bookings().filtered(lambda b: b.state in ('draft', 'confirmed')).sorted('id')
        done, errors, seen = 0, [], set()
        for number, row in enumerate(rows[1:], 2):
            values = {key: row[index][:120] if index is not None and index < len(row) else ''
                      for key, index in columns.items()}
            email = email_normalize(values['email']) if values['email'] else ''
            of_type = open_rooms.filtered(lambda b: not values['type'] or values['type'].lower() in (
                b.line_ids[:1].room_type_id.name.lower(), (b.line_ids[:1].room_type_id.code or '').lower()))
            booking = open_rooms.filtered(lambda b: email and email_normalize(b.partner_id.email) == email
                                          and b.group_guest_name)[:1] or of_type.filtered(lambda b: not b.group_guest_name)[:1]
            if not values['name']:
                problem = _("there is no name")
            elif values['email'] and not email:
                problem = _("\"%s\" is not an email address", values['email'])
            elif email and email in seen:
                problem = _("%s is twice in the file", email)
            elif values['type'] and not of_type:
                problem = _("the group has no room of type \"%s\"", values['type'])
            elif not booking:
                problem = _("there is no room left to name")
            else:
                seen.add(email)
                booking._hotel_name_room(values['name'], email, values['phone'], values['companions'] or None)
                done += 1
                continue
            errors.append(_("Line %(number)s: %(problem)s.", number=number, problem=problem))
        return done, errors

    # ------------------------------------------------------------------
    # Website requests, messages, reminders
    # ------------------------------------------------------------------
    @api.model
    def _hotel_request(self, partner, company, name, kind, arrival, departure, rooms, note='', phone=''):
        """A request from the website. ``rooms``: {room type id: number}. All of it comes from the visitor and is
        checked here; the same request sent twice is one request."""
        _ = self.env._
        Group = self.sudo().with_context(clean_context(self.env.context)).with_company(company)
        name, company = (name or '').strip()[:80], company.sudo()
        types = self.env['hotel.room.type'].sudo().search([('company_id', '=', company.id)])
        plan = [{'type': room_type.id, 'rooms': rooms[room_type.id], 'price': 0.0}
                for room_type in types if rooms.get(room_type.id, 0) > 0]
        total = sum(entry['rooms'] for entry in plan)
        today = company._hotel_today()
        if not name:
            raise UserError(_("Give your event a name."))
        if not arrival or not departure or arrival < today or not arrival < departure:
            raise UserError(_("Choose an arrival from today on and a later departure."))
        if (departure - arrival).days > MAX_NIGHTS:
            raise UserError(_("Call us for a stay longer than %s nights.", MAX_NIGHTS))
        if not 2 <= total <= sum(types.mapped('room_count')):
            raise UserError(_("Tell us how many rooms you need: at least 2, and no more than the hotel has."))
        # Two clicks at once: the second waits here and finds the first
        self.env.cr.execute("UPDATE res_partner SET id = id WHERE id = %s", (partner.id,))
        open_requests = Group.search([('partner_id', '=', partner.id), ('state', '=', 'request'),
                                      ('company_id', '=', company.id)])
        if same := open_requests.filtered(lambda g: (g.name, g.arrival, g.departure) == (name, arrival, departure)):
            return same[0]
        if len(open_requests) >= MAX_OPEN_REQUESTS:
            raise UserError(_("We have your requests and will answer them. Call us for anything more."))
        if phone and not partner.phone:
            partner.sudo().phone = phone[:40]
        group = Group.create({
            'name': name, 'kind': kind if kind in dict(GROUP_KINDS) else 'other', 'state': 'request',
            'company_id': company.id, 'partner_id': partner.id, 'arrival': arrival, 'departure': departure,
            'room_plan': plan, 'request_note': (note or '').strip()[:2000],
        })
        self.env['hotel.frontdesk'].sudo()._hotel_live(
            'group', _("New group request"), _("%(name)s: %(rooms)s rooms", name=group.display_name, rooms=total),
            record=group, tone='warning')
        group._send('hotel_base.mail_template_hotel_group_request')
        return group

    def _send(self, xmlid):
        template = self.env.ref(xmlid, raise_if_not_found=False)
        # not through the chatter: the organiser's link is for the organiser only
        for group in self.filtered(lambda g: g.partner_id.email and g.company_id.hotel_msg_confirmation):
            template.sudo().send_mail(group.id)
            group.sudo().message_post(body=self.env._("Emailed to the organiser: %s", template.name))

    def _hotel_link(self):
        """The organiser's page; hotel_website provides it."""
        return False

    def _hotel_mail_facts(self):
        """[(label, value)] of the group, for the organiser's emails."""
        self.ensure_one()
        _ = self.env._
        day = lambda value: format_date(self.env, value, date_format=GUEST_DATE)  # noqa: E731
        types = self.env['hotel.room.type'].sudo()
        rooms = ", ".join(f"{entry['rooms']} × {types.browse(entry['type']).name}"
                          for entry in self.room_plan or [] if entry['rooms'])
        return [(_("Reference"), self.reference), (_("Arrival"), day(self.arrival)), (_("Departure"), day(self.departure)),
                (_("Rooms"), rooms)]

    def _release_note(self, count):
        for group in self:
            if not group._active_bookings():
                group.state = 'released'
            text = self.env._("The deadline passed: %s unconfirmed room(s) were released.", count[group])
            group.message_post(body=text)
            self.env['hotel.frontdesk']._hotel_live(
                'group', self.env._("Group rooms released"), f"{group.display_name}: {text}", record=group, tone='warning')

    @api.model
    def _hotel_attention(self):
        """New requests, holds about to end, guest lists still empty shortly before arrival, money the organiser
        owes once the group leaves, and money of theirs that nothing is booked against."""
        if not self.has_access('read'):
            return []
        _ = self.env._
        now, today = fields.Datetime.now(), self.env.company._hotel_today()
        items = []

        def add(group, key, tone, icon, title, text, due):
            items.append({'key': f'group{key}-{group.id}', 'tone': tone, 'icon': icon, 'title': title, 'text': text,
                          'due': due, 'room_id': False, 'booking_id': False, 'res_model': self._name, 'res_id': group.id})
        for group in self.search([('state', 'in', ('request', 'held', 'confirmed')), ('departure', '>=', today),
                                  ('company_id', 'in', self.env.companies.ids)], order='arrival'):
            if group.state == 'request':
                add(group, 'request', 'warning', 'fa-envelope', _("Group request: %s", group.name),
                    _("%(who)s asks for %(rooms)s rooms", who=group.partner_id.name, rooms=group.wanted_count), False)
                continue
            if group.state == 'held' and group.deadline and group.deadline <= now + timedelta(days=DEADLINE_SOON):
                add(group, 'deadline', 'warning', 'fa-hourglass-half', _("Held rooms end soon: %s", group.name),
                    _("Confirm the group or move the deadline."), group.deadline)
            if group.arrival <= today + timedelta(days=NAMES_SOON) and group.unnamed_count:
                add(group, 'names', 'info', 'fa-users', _("Names missing: %s", group.name),
                    _("%s room(s) have no guest name.", group.unnamed_count), False)
            paid = group.sudo().amount_paid
            if group.billing == 'own' and group.currency_id.compare_amounts(paid, 0) > 0:
                add(group, 'back', 'warning', 'fa-money', _("Give money back to the organiser: %s", group.name),
                    _("%s is paid, and now each guest pays their own room.", format_amount(self.env, paid, group.currency_id)), False)
        for group in self.search([
                ('state', 'not in', ('request', 'draft')), ('billing', '!=', 'own'), ('departure', '<=', today),
                ('departure', '>=', today - timedelta(days=MONEY_DAYS)), ('company_id', 'in', self.env.companies.ids)],
                order='departure'):
            money = group.sudo()  # like the joint invoice: the desk needs no accounting rights
            open_lines, due = money._organiser_open_lines(), money.amount_due
            owed = money.currency_id.compare_amounts(due, 0) > 0
            if open_lines or owed:
                add(group, 'money', 'warning', 'fa-money', _("Organiser to bill: %s", group.name), " ".join(filter(None, (
                    open_lines and _("The joint invoice is not made yet."),
                    owed and _("%s still to pay.", format_amount(self.env, due, group.currency_id))))), False)
        return items


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    group_id = fields.Many2one('hotel.group', string="Group", index='btree_not_null', copy=False, readonly=True)
    group_billing = fields.Selection(related='group_id.billing')
    group_guest_name = fields.Char(string="Guest List Name", copy=False, readonly=True)
    group_name = fields.Char(string="Guest Name", compute='_compute_group_guest', inverse='_inverse_group_guest')
    group_email = fields.Char(string="Guest Email", compute='_compute_group_guest', inverse='_inverse_group_guest')
    group_phone = fields.Char(string="Guest Phone", compute='_compute_group_guest', inverse='_inverse_group_guest')
    group_companions = fields.Char(string="Also in the Room", compute='_compute_group_guest', inverse='_inverse_group_guest')
    group_room_id = fields.Many2one(
        'hotel.room', string="Room No.", compute='_compute_group_room_id', inverse='_inverse_group_room_id')
    group_room_type_id = fields.Many2one('hotel.room.type', compute='_compute_group_room_id')

    @api.depends('group_guest_name', 'partner_id.email', 'partner_id.phone', 'guest_ids.name')
    def _compute_group_guest(self):
        for booking in self:
            named = bool(booking.group_guest_name)
            booking.group_name = booking.group_guest_name
            booking.group_email = named and booking.partner_id.email
            booking.group_phone = named and booking.partner_id.phone
            booking.group_companions = ", ".join(booking.guest_ids.mapped('name'))

    def _inverse_group_guest(self):
        for booking in self:
            booking._hotel_name_room(booking.group_name, booking.group_email, booking.group_phone,
                                     booking.group_companions or '')

    @api.depends('line_ids.room_id', 'line_ids.room_type_id')
    def _compute_group_room_id(self):
        for booking in self:
            booking.group_room_id = booking.line_ids[:1].room_id
            booking.group_room_type_id = booking.line_ids[:1].room_type_id

    def _inverse_group_room_id(self):
        for booking in self:
            booking.line_ids[:1].room_id = booking.group_room_id

    def _hotel_name_room(self, name, email='', phone='', companions=None, trusted=True):
        """Who sleeps in this room of a group: the guest contact (no second one for the same email), and ``companions``
        (names, comma separated; None leaves them). ``trusted`` False: typed by the organiser, who must not get at
        somebody else's contact by knowing the address. An empty name frees the room again."""
        self.ensure_one()
        if not self.group_id or self.state not in ('draft', 'confirmed'):
            raise UserError(self.env._("Only rooms of a group that have not arrived yet can be named."))
        name = (name or '').strip()[:120]
        phone = (phone or '').strip()[:40]
        typed, email = (email or '').strip(), email_normalize(email) if email else False
        if typed and not email:
            raise UserError(self.env._("\"%s\" is not an email address.", typed))
        Partner = self.env['res.partner'].sudo().with_context(clean_context(self.env.context))
        current = self.partner_id if self.group_guest_name else Partner
        if not name:
            partner = self.group_id.partner_id
        else:
            same_name = lambda contact: (contact.name or '').strip().lower() == name.lower()  # noqa: E731
            if email:
                found = Partner.search([('email_normalized', '=', email),
                                        ('company_id', 'in', (False, self.company_id.id))], order='id')
                if not trusted:
                    ours = self.group_id.booking_ids.filtered('group_guest_name').partner_id
                    found = found.filtered(lambda contact: same_name(contact) or contact in ours)
                partner = found.filtered(same_name)[:1] or found[:1]
            else:
                partner = current.filtered(same_name) or self.group_id.booking_ids.partner_id.filtered(same_name)[:1]
            partner = partner or Partner.create({'name': name, 'email': email, 'phone': phone})
            if phone and not partner.phone:
                partner.phone = phone
        vals = {'group_guest_name': name or False, 'partner_id': partner.id}
        if not name:
            vals['guest_ids'] = [Command.clear()]
        elif companions is not None:
            ids = []
            for other in filter(None, (part.strip()[:120] for part in companions.split(','))):
                contact = self.guest_ids.filtered(lambda c, other=other: c.name.lower() == other.lower())[:1]
                ids.append((contact or Partner.create({'name': other})).id)
            vals['guest_ids'] = [Command.set(ids)]
        if partner != self.partner_id:
            vals.update(online_checkin_date=False, guest_signature=False, guest_signed_by=False)
        self.write(vals)
        self.line_ids.partner_id = partner if name else False

    def write(self, vals):
        if 'partner_id' in vals and 'group_guest_name' not in vals:
            # the desk put somebody else on the booking: the guest list says the same
            for booking in self.filtered('group_id'):
                name = vals['partner_id'] != booking.group_id.partner_id.id and \
                    self.env['res.partner'].browse(vals['partner_id']).name
                super(HotelBooking, booking).write({'group_guest_name': name})
        res = super().write(vals)
        if 'partner_id' in vals:  # the folio, and the invoice made from it, are the guest's
            for booking in self.filtered(lambda b: b.group_id and b.folio_id and not b.folio_id.invoice_ids):
                booking.folio_id.sudo().write({
                    'partner_id': booking.partner_id.id, 'partner_invoice_id': booking.partner_id.id,
                    'partner_shipping_id': booking.partner_id.id,
                })
        return res

    def _hotel_group_pays(self):
        """Whether a group's organiser pays for this room."""
        return self.group_id.billing in ('organiser', 'rooms')

    def _hotel_organiser_lines(self):
        """Folio lines the group's organiser pays. Cancellation charges of the rooms are theirs too."""
        lines = self.folio_id.order_line.filtered(lambda line: not line.display_type)
        if self.group_id.billing == 'organiser':
            return lines
        if self.group_id.billing == 'rooms':
            penalty = self.env.ref('hotel_base.product_hotel_penalty')
            return lines.filtered(lambda line: line.hotel_booking_line_id or line.product_id == penalty)
        return lines.browse()

    @api.depends('group_id.billing')
    def _compute_amount_guest_due(self):
        super()._compute_amount_guest_due()
        for booking in self.filtered(lambda b: b.group_id and b.group_id.billing != 'own'):
            booking.amount_guest_due = booking.currency_id.round(
                -booking.amount_paid if booking.group_id.billing == 'organiser'
                else booking.amount_due - booking._hotel_lines_total(booking._hotel_organiser_lines()))

    def _hotel_invoice(self):
        """Of a group the organiser pays for, check-out invoices the guest's own share only: the rest goes on the
        organiser's joint invoice."""
        joint = self.filtered(lambda b: b.folio_id and b.group_id and b.group_id.billing != 'own')
        super(HotelBooking, self - joint)._hotel_invoice()
        for booking in joint:
            folio = booking.folio_id.sudo()
            own = folio.order_line.filtered(lambda line: not line.display_type) - booking.sudo()._hotel_organiser_lines()
            folio.with_context(
                hotel_lines=own.ids, hotel_invoice_partner_id=booking.partner_id.id, raise_if_nothing_to_invoice=False,
            )._create_invoices().action_post()
        joint._hotel_reconcile_payments()

    def _hotel_send_guest_message(self, key):
        """The organiser hears about the group as a whole; a room nobody is named for has no guest to write to."""
        quiet = self.filtered(lambda b: b.group_id and (key in ('confirmation', 'cancellation') or not b.group_guest_name))
        super(HotelBooking, self - quiet)._hotel_send_guest_message(key)

    @api.model
    def _hotel_release_expired_holds(self):
        expired = self.search([('state', '=', 'draft'), ('group_id', '!=', False),
                               ('hold_expiry', '<=', fields.Datetime.now())])
        count = {group: len(bookings) for group, bookings in expired.grouped('group_id').items()}
        super()._hotel_release_expired_holds()
        expired.group_id._release_note(count)


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    def _hotel_quote(self, check_out=None, room_type=None, check_in=None):
        """A group's price per night replaces the rate plan's, for every night of the stay."""
        quote = super()._hotel_quote(check_out, room_type, check_in)
        price = self.booking_id.group_id._prices().get((room_type or self.room_type_id).id) \
            if self.booking_id.group_id and self.stay_type == 'night' else None
        if price:
            quote = {'total': price * len(quote['nights']), 'nights': [(day, price) for day, _old in quote['nights']]}
        return quote


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _get_invoiceable_lines(self, final=False):
        lines = super()._get_invoiceable_lines(final)
        only = self.env.context.get('hotel_lines')
        return lines if only is None else lines.filtered(lambda line: line.id in only)
