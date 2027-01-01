import logging
import re
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import clean_context, format_amount, format_datetime

from .hotel_activity import ICONS

_logger = logging.getLogger(__name__)

STATES = [('confirmed', 'Confirmed'), ('done', 'Done'), ('no_show', 'No Show'), ('cancelled', 'Cancelled')]
PAYMENTS = [('free', 'Free'), ('room', 'Goes on the room'), ('bill', 'On the room bill'), ('desk', 'To pay at the desk'), ('paid', 'Paid'), ('refunded', 'Money Given Back')]
IN_HOUSE = ('confirmed', 'checked_in')  # stays whose room bill still takes charges
MESSAGES = {
    'confirmation': ('hotel_base.mail_template_hotel_reservation', 'hotel_msg_reservation'),
    'reminder': ('hotel_base.mail_template_hotel_reservation_reminder', 'hotel_msg_reservation_reminder'),
}


class HotelReservation(models.Model):
    """One table, treatment, trip or car, on a day at a time for some people."""
    _name = 'hotel.reservation'
    _description = 'Table, Spa and Transport Booking'
    _inherit = ['mail.thread', 'portal.mixin']
    _order = 'start, id'

    activity_id = fields.Many2one('hotel.activity', string="What", required=True, index=True, ondelete='restrict', tracking=True)
    kind = fields.Selection(related='activity_id.kind', store=True)
    company_id = fields.Many2one(related='activity_id.company_id', store=True, index=True)
    partner_id = fields.Many2one('res.partner', string="Guest", index=True, tracking=True)
    guest_name = fields.Char(string="Name", compute='_compute_guest_name', store=True, readonly=False,
                             help="For somebody who walks in: a name is enough.")
    booking_id = fields.Many2one(
        'hotel.booking', string="Stay", compute='_compute_booking_id', store=True, readonly=False, precompute=True, index=True,
        help="The stay of the guest on that day: the price goes on its room bill.")
    room_names = fields.Char(string="Room", compute='_compute_room_names', compute_sudo=True)
    start = fields.Datetime(string="When", required=True, index=True, tracking=True)
    stop = fields.Datetime(string="Until", compute='_compute_stop', store=True, precompute=True)
    people = fields.Integer(default=1, required=True, tracking=True)
    state = fields.Selection(STATES, default='confirmed', required=True, index=True, tracking=True, copy=False)
    note = fields.Text(help="Wishes, or the flight number for a car.")
    pickup = fields.Char(string="Pick-up Place")
    staff_id = fields.Many2one('res.partner', string="Driver or Host", compute='_compute_staff_id', store=True, readonly=False,
                               precompute=True, tracking=True)
    car = fields.Char()
    source = fields.Selection([('website', 'Website'), ('desk', 'Front Desk')], required=True, default='desk')
    place = fields.Char(string="Table", compute='_compute_place')  # filled by hotel_pos
    price_unit = fields.Monetary(compute='_compute_price', store=True, precompute=True, help="Price before taxes, as agreed.")
    currency_id = fields.Many2one('res.currency', compute='_compute_price', store=True, precompute=True)
    amount = fields.Monetary(string="Price with Tax", compute='_compute_amount', compute_sudo=True)
    payment = fields.Selection(PAYMENTS, compute='_compute_payment', compute_sudo=True)
    folio_line_id = fields.Many2one('sale.order.line', string="Charge", readonly=True, copy=False)
    invoice_id = fields.Many2one('account.move', readonly=True, copy=False)
    refund_id = fields.Many2one('account.move', string="Money Given Back With", readonly=True, copy=False)
    reminder_sent = fields.Boolean(readonly=True, copy=False)
    stay_changed = fields.Boolean(readonly=True, copy=False)  # it lost its stay: the desk checks it is still wanted
    no_show_count = fields.Integer(string="Missed Before", related='partner_id.hotel_no_show_count')

    _people_positive = models.Constraint('CHECK(people > 0)', "A booking is for one person or more.")

    @api.constrains('partner_id', 'guest_name')
    def _check_guest(self):
        if self.filtered(lambda reservation: not reservation.partner_id and not reservation.guest_name):
            raise ValidationError(self.env._("Choose the guest, or write the name."))

    @api.depends('partner_id')
    def _compute_guest_name(self):
        for reservation in self:
            reservation.guest_name = reservation.partner_id.name or reservation.guest_name

    @api.depends('partner_id', 'start', 'activity_id')
    def _compute_booking_id(self):
        for reservation in self:
            if reservation.folio_line_id or reservation.invoice_id:
                reservation.booking_id = reservation.booking_id  # charged: it stays where it is
                continue
            booking = False
            if reservation.partner_id and reservation.start and reservation.activity_id:
                activity = reservation.activity_id.sudo()
                day = activity._hotel_local(reservation.start).date()
                stays = [('check_out', '>=', activity._hotel_utc(day))]
                if day <= activity._hotel_today():  # who should have left and has not is still in house
                    stays = Domain.OR([stays, [('state', '=', 'checked_in')]])
                booking = self.env['hotel.booking'].sudo().search(Domain([
                    ('partner_id', '=', reservation.partner_id.id), ('company_id', '=', activity.company_id.id),
                    ('state', 'in', IN_HOUSE), ('check_in', '<', activity._hotel_utc(day, 24 * 60))]) & Domain(stays),
                    order='state, check_in', limit=1)
            reservation.booking_id = booking

    @api.depends('booking_id')
    def _compute_room_names(self):
        for reservation in self:
            reservation.room_names = ", ".join(reservation.booking_id.line_ids.room_id.mapped('name'))

    @api.depends('start', 'activity_id')
    def _compute_stop(self):
        for reservation in self:
            reservation.stop = reservation.start and reservation.start + timedelta(minutes=reservation.activity_id.sudo().minutes)

    @api.depends('activity_id')
    def _compute_staff_id(self):
        for reservation in self:
            reservation.staff_id = reservation.activity_id.sudo().staff_id

    def _compute_place(self):
        self.place = False

    @api.depends('activity_id')
    def _compute_price(self):
        for reservation in self:
            activity = reservation.activity_id.sudo()
            product, booking = activity.product_id, reservation.sudo().booking_id
            reservation.price_unit = (booking._hotel_service_price(product) if booking
                                      else product.with_company(activity.company_id).lst_price) if product else 0.0
            reservation.currency_id = booking.currency_id or activity.company_id.currency_id

    def _hotel_quantity(self):
        return self.people if self.activity_id.sudo().price_per == 'person' else 1

    @api.depends('price_unit', 'people', 'booking_id', 'partner_id')
    def _compute_amount(self):
        for reservation in self:
            product, price = reservation.activity_id.product_id, reservation.price_unit
            if not price:
                reservation.amount = 0.0
            elif reservation.booking_id:
                reservation.amount = reservation.booking_id._hotel_taxed(product, price, reservation._hotel_quantity())
            else:
                reservation.amount = product.with_company(reservation.company_id)._hotel_taxed(
                    price, reservation._hotel_quantity(), reservation.partner_id)

    @api.depends('price_unit', 'folio_line_id', 'invoice_id.payment_state', 'refund_id', 'booking_id.state', 'state')
    def _compute_payment(self):
        for reservation in self:
            if reservation.folio_line_id:
                payment = 'bill'
            elif reservation.refund_id:
                payment = 'refunded'
            elif reservation.invoice_id.payment_state in ('paid', 'in_payment'):
                payment = 'paid'
            elif not reservation.price_unit:
                payment = 'free'
            elif reservation.state in ('cancelled', 'no_show'):
                payment = False
            else:
                payment = 'room' if reservation.booking_id.state in IN_HOUSE and not reservation.invoice_id else 'desk'
            reservation.payment = payment

    @api.depends('activity_id', 'guest_name', 'start')
    def _compute_display_name(self):
        for reservation in self:
            reservation.display_name = " · ".join(filter(None, (
                reservation.activity_id.name, reservation.guest_name, reservation.start and reservation._hotel_when())))

    def _hotel_when(self):
        """"Tue 5 Jan, 19:30" in the hotel's time."""
        activity = self.activity_id.sudo()
        return format_datetime(self.env, self.start, tz=activity._hotel_tz().zone, dt_format='EEE d MMM, HH:mm')

    def _compute_access_url(self):
        super()._compute_access_url()
        for reservation in self:
            reservation.access_url = f'/my/experiences#r{reservation.id}'

    # ------------------------------------------------------------------
    # Places: checked after every change that can fill them
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        reservations = super().create(vals_list)
        reservations._hotel_check_places()
        now = fields.Datetime.now()
        reservations.filtered(lambda reservation: reservation.start > now)._hotel_send('confirmation')
        return reservations

    def write(self, vals):
        moved = self.browse()
        if 'start' in vals:
            start = fields.Datetime.to_datetime(vals['start'])
            moved = self.filtered(lambda reservation: reservation.start != start)
            vals = {'reminder_sent': False, 'stay_changed': False, **vals}
        result = super().write(vals)
        if {'activity_id', 'start', 'people'} & vals.keys() or vals.get('state') == 'confirmed':
            self._hotel_check_places()
        now = fields.Datetime.now()
        # The guest's email and calendar file say the old time
        moved.filtered(lambda reservation: reservation.state == 'confirmed' and reservation.start > now)._hotel_send('confirmation')
        return result

    def _hotel_check_places(self):
        for reservation in self.filtered(lambda reservation: reservation.state == 'confirmed').sudo():
            reservation.activity_id._hotel_lock()
            reservation._hotel_seat()

    def _hotel_seat(self):
        """Raise when this booking does not fit. Extension point: hotel_pos chooses the table."""
        if not self.activity_id._hotel_left(self.start, self.stop, self.people, exclude=self):
            raise UserError(self.env._("%(what)s is full at %(when)s.", what=self.activity_id.name, when=self._hotel_when()))

    @api.model
    def _hotel_follow_stays(self, partners, companies):
        """A stay of these guests was made, moved, shortened or cancelled: what is still to come and not charged is linked
        again. What had a stay and has none now is flagged to the desk; nothing is cancelled for the guest."""
        coming = self.sudo().search([
            ('partner_id', 'in', partners.ids), ('company_id', 'in', companies.ids), ('state', '=', 'confirmed'),
            ('start', '>', fields.Datetime.now()), ('folio_line_id', '=', False), ('invoice_id', '=', False)])
        had = coming.filtered('booking_id')
        self.env.add_to_compute(self._fields['booking_id'], coming)
        coming.mapped('booking_id')
        coming.modified(['booking_id'])
        for reservation in coming:
            lost = reservation in had and not reservation.booking_id
            if lost:
                reservation._hotel_tell_desk(self.env._("Stay changed, still wanted? %s", reservation.activity_id.name), 'warning')
            if lost or reservation.booking_id:
                reservation.stay_changed = lost

    # ------------------------------------------------------------------
    # The staff's steps
    # ------------------------------------------------------------------
    def action_done(self):
        self.check_access('write')
        for reservation in self.filtered(lambda reservation: reservation.state == 'confirmed'):
            if reservation.start > fields.Datetime.now() + timedelta(minutes=30):
                raise UserError(self.env._("%s has not started yet.", reservation.display_name))
            reservation.state = 'done'
            reservation._hotel_charge()

    def _hotel_charge(self):
        """Put the agreed price on the room bill, once. Without a room it is paid at the desk."""
        self.ensure_one()
        reservation = self.sudo()
        booking = reservation.booking_id
        if reservation.payment != 'room':
            return
        activity = reservation.activity_id
        reservation.folio_line_id = booking._hotel_add_service(
            activity.product_id, reservation._hotel_quantity(), reservation.price_unit,
            activity._hotel_local(reservation.start).date())

    def action_no_show(self):
        self.check_access('write')
        if self.filtered(lambda reservation: reservation.start > fields.Datetime.now()):
            raise UserError(self.env._("The time has not come yet."))
        self.filtered(lambda reservation: reservation.state == 'confirmed').state = 'no_show'

    def action_reopen(self):
        """Undo "Done" or "No show" tapped by mistake. What is on the bill already is corrected on the bill."""
        self.check_access('write')
        if self.sudo().folio_line_id:
            raise UserError(self.env._("It is on the room bill already. Correct the bill instead."))
        if self.sudo().refund_id:
            raise UserError(self.env._("The money was given back. Write a new booking instead."))
        self.filtered(lambda reservation: reservation.state != 'confirmed').state = 'confirmed'

    def action_cancel(self):
        self.check_access('write')
        open_ones = self.filtered(lambda reservation: reservation.state == 'confirmed')
        open_ones.state = 'cancelled'
        for reservation in open_ones.sudo().filtered(lambda reservation: reservation.payment == 'paid'):
            reservation._hotel_tell_desk(self.env._(
                "Give back %s: the booking is cancelled", format_amount(self.env, reservation.amount, reservation.currency_id)), 'warning')

    def _hotel_can_cancel(self):
        """Whether the guest may still cancel it themselves."""
        self.ensure_one()
        reservation = self.sudo()
        return (reservation.state == 'confirmed' and reservation.payment != 'paid'
                and fields.Datetime.now() <= reservation.start - timedelta(hours=reservation.activity_id.cancel_hours))

    def _hotel_cancel(self):
        """The guest cancels, until the time the activity sets."""
        self.ensure_one()
        if not self._hotel_can_cancel():
            raise UserError(self.env._("It is too late to cancel here. Please call the front desk."))
        reservation = self.sudo()
        reservation.state = 'cancelled'
        reservation._hotel_tell_desk(self.env._("Cancelled by the guest: %s", reservation.activity_id.name), 'warning')

    def _hotel_tell_desk(self, title, tone):
        booking = self.sudo().booking_id
        self.env['hotel.frontdesk']._hotel_live(
            'place', title, " · ".join((self.sudo().guest_name, self._hotel_when(), self._hotel_party())),
            record=self, booking=booking or None, tone=tone)

    def _hotel_party(self):
        return self.env._("1 person") if self.people == 1 else self.env._("%s people", self.people)

    def action_pay_cash(self):
        return self._hotel_take_payment('cash')

    def action_pay_card(self):
        return self._hotel_take_payment('bank')

    def _hotel_take_payment(self, journal_type):
        """Somebody without a room pays at the desk: an invoice and its payment, in the open shift."""
        self.ensure_one()
        self.check_access('write')
        reservation = self.sudo().with_context(clean_context(self.env.context)).with_company(self.sudo().company_id)
        if reservation.payment != 'desk' or reservation.state in ('cancelled', 'no_show'):
            raise UserError(self.env._("There is nothing to pay at the desk for this booking."))
        env, company = reservation.env, reservation.company_id
        Journal = env['account.journal']
        journal = Journal.search([*Journal._hotel_front_desk_domain(company), ('type', '=', journal_type)], limit=1)
        if not journal:
            raise UserError(self.env._("The hotel has no journal for this way of paying."))
        if not reservation.partner_id:
            reservation.partner_id = env['res.partner'].create({'name': reservation.guest_name})
        if not reservation.invoice_id:
            reservation.invoice_id = env['account.move'].create({
                'move_type': 'out_invoice', 'partner_id': reservation.partner_id.id, 'company_id': company.id,
                'currency_id': reservation.currency_id.id,
                'fiscal_position_id': reservation.partner_id.property_account_position_id.id,
                'invoice_line_ids': [Command.create({
                    'product_id': reservation.activity_id.product_id.id, 'quantity': reservation._hotel_quantity(),
                    'name': f"{reservation.activity_id.name}, {reservation._hotel_when()}", 'price_unit': reservation.price_unit})],
            })
            reservation.invoice_id.action_post()
        reservation._hotel_desk_payment(reservation.invoice_id, journal)
        reservation._hotel_tell_desk(self.env._(
            "Paid %s", format_amount(self.env, reservation.invoice_id.amount_total, reservation.currency_id)), 'success')

    def action_give_back(self):
        """Cancelled or missed after it was paid at the desk: a credit note, and the money goes back the way it came."""
        self.ensure_one()
        self.check_access('write')
        reservation = self.sudo().with_context(clean_context(self.env.context)).with_company(self.sudo().company_id)
        if reservation.payment != 'paid' or reservation.state not in ('cancelled', 'no_show'):
            raise UserError(self.env._("Only a paid booking that is cancelled or missed is given back."))
        invoice = reservation.invoice_id
        journal = (invoice.matched_payment_ids | invoice.reconciled_payment_ids).journal_id[:1]
        if not journal:
            raise UserError(self.env._("This was not paid at the desk. Ask your accountant to give the money back."))
        credit = invoice._reverse_moves([{'invoice_date': reservation.company_id._hotel_today()}])
        credit.action_post()
        reservation.refund_id = credit
        reservation._hotel_desk_payment(credit, journal)
        reservation._hotel_tell_desk(self.env._(
            "Given back %s", format_amount(self.env, credit.amount_total, reservation.currency_id)), 'success')

    def _hotel_desk_payment(self, move, journal):
        """The desk takes or gives back the money of ``move`` (invoice or credit note), in the open shift."""
        shift = self.env['hotel.shift']._hotel_current(self.company_id)
        if journal.type == 'cash' and not shift:
            raise UserError(self.env._("No shift is open. Count the cash in the drawer and open one first."))
        payments = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids).create({'journal_id': journal.id})._create_payments()
        payments.sudo().write({'hotel_shift_id': shift.id, 'hotel_reservation_id': self.id})
        if move.move_type == 'out_refund' and journal.type == 'cash':
            shift._hotel_check_drawer()

    # ------------------------------------------------------------------
    # Emails
    # ------------------------------------------------------------------
    def _hotel_send(self, key):
        """Email the guest, with the calendar file, when the hotel has this message switched on."""
        xmlid, switch = MESSAGES[key]
        template = self.env.ref(xmlid, raise_if_not_found=False)
        if not template or self.env.context.get('hotel_no_mail'):
            return
        for reservation in self.sudo().filtered(lambda r: r.partner_id.email and r.company_id[switch]):
            reservation.message_post_with_source(
                template, subtype_xmlid='mail.mt_comment', notify_author_mention=True, attachment_ids=[Command.create({
                    'name': 'booking.ics', 'raw': reservation._hotel_calendar().encode(), 'res_model': 'mail.compose.message'})])

    def _hotel_guest_url(self):
        """Where the guest finds the booking online. Extension point: hotel_website."""
        return ''

    def _hotel_calendar(self):
        """The booking as an iCalendar file (RFC 5545), times in UTC."""
        self.ensure_one()
        hotel = self.company_id

        def text(value):
            return re.sub(r'([\\;,])', r'\\\1', value).replace('\n', '\\n')
        lines = [
            'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//hotel_base//EN', 'BEGIN:VEVENT', f'UID:reservation-{self.id}@hotel',
            f'DTSTAMP:{fields.Datetime.now():%Y%m%dT%H%M%SZ}', f'DTSTART:{self.start:%Y%m%dT%H%M%SZ}', f'DTEND:{self.stop:%Y%m%dT%H%M%SZ}',
            f'SUMMARY:{text(f"{self.activity_id.name} · {hotel.name}")}',
            f"LOCATION:{text(', '.join(filter(None, (hotel.name, hotel.street, hotel.zip, hotel.city))))}",
            'END:VEVENT', 'END:VCALENDAR', '']
        # Long lines go on after a line break and a space
        return '\r\n'.join('\r\n '.join(line[at:at + 60] for at in range(0, max(len(line), 1), 60)) for line in lines)

    @api.model
    def _cron_remind(self):
        """Every hour: the reminder a day before, once."""
        now = fields.Datetime.now()
        due = self.search([('state', '=', 'confirmed'), ('reminder_sent', '=', False), ('start', '>', now),
                           ('start', '<=', now + timedelta(hours=24)), ('create_date', '<', now - timedelta(hours=1))])
        for reservation in due:  # one that fails must not stop the others
            try:
                with self.env.cr.savepoint():
                    reservation._hotel_send('reminder')
                    reservation.reminder_sent = True
            except Exception:  # noqa: BLE001
                _logger.exception("Reminder of reservation %s not sent", reservation.id)

    # ------------------------------------------------------------------
    # Screens
    # ------------------------------------------------------------------
    @api.model
    def _hotel_attention(self):
        """Cars without a driver, and bookings whose time is over but that nobody closed (that is when they are billed)."""
        if not self.has_access('read'):
            return []
        _, now = self.env._, fields.Datetime.now()
        result = []

        def item(reservation, key, tone, icon, title):
            return {'key': f'{key}-{reservation.id}', 'tone': tone, 'icon': icon, 'title': title,
                    'text': " · ".join(filter(None, (reservation.guest_name, reservation._hotel_when(), reservation.pickup))),
                    'due': fields.Datetime.to_string(reservation.start), 'room_id': False, 'booking_id': reservation.booking_id.id,
                    'res_model': self._name, 'res_id': reservation.id}
        for reservation in self.search([('state', '=', 'confirmed'), ('kind', '=', 'transport'), ('staff_id', '=', False),
                                        ('start', '<', now + timedelta(days=2))], limit=20):
            result.append(item(reservation, 'driver', 'danger' if reservation.start < now + timedelta(hours=3) else 'warning', 'fa-car',
                               _("No driver yet: %s", reservation.activity_id.name)))
        for reservation in self.search([('state', '=', 'confirmed'), ('stop', '<', now)], limit=20):
            result.append(item(reservation, 'visit', 'info', ICONS[reservation.kind],
                               _("Done or no show? %s", reservation.activity_id.name)))
        done = self.search([('state', '=', 'done'), ('price_unit', '>', 0), ('folio_line_id', '=', False),
                            '|', ('invoice_id', '=', False), ('invoice_id.payment_state', 'not in', ('paid', 'in_payment'))])
        for reservation in done.filtered(lambda reservation: reservation.payment == 'desk')[:20]:
            result.append(item(reservation, 'unpaid', 'warning', 'fa-money', _("Not paid: %s", reservation.activity_id.name)))
        for reservation in self.search([('state', '=', 'confirmed'), ('start', '>', now),
                                        '|', ('stay_changed', '=', True), ('booking_id.state', '=', 'checked_out')], limit=20):
            result.append(item(reservation, 'stay', 'warning', ICONS[reservation.kind],
                               _("Stay changed, still wanted? %s", reservation.activity_id.name)))
        return result

    @api.model
    def get_day_data(self, day=False, activity_id=False):
        """One day of one outlet (or of all) by time, for the staff's day screen."""
        self.check_access('read')
        activities = self.env['hotel.activity'].search([('company_id', '=', self.env.company.id)])
        shown = activities.filtered(lambda activity: activity.id == activity_id) or activities
        clock = activities[:1] or self.env['hotel.activity'].new({'company_id': self.env.company.id})
        day = fields.Date.to_date(day) if day else clock._hotel_today()
        booked = self.search([('activity_id', 'in', activities.ids), ('start', '>=', clock._hotel_utc(day)),
                              ('start', '<', clock._hotel_utc(day, 24 * 60))])
        states = dict(self._fields['state']._description_selection(self.env))
        payments = dict(self._fields['payment']._description_selection(self.env))
        now = fields.Datetime.now()
        outlet = shown[:1]
        free = outlet._hotel_times(day, 1) if outlet else []
        slots = {}
        for reservation in booked.filtered(lambda reservation: reservation.activity_id in shown):
            slots.setdefault(clock._hotel_local(reservation.start).strftime('%H:%M'), []).append({
                'id': reservation.id, 'name': reservation.guest_name, 'what': reservation.activity_id.name,
                'icon': ICONS[reservation.kind], 'people': reservation.people, 'room': reservation.room_names,
                'place': reservation.place or '', 'note': reservation.note or '', 'pickup': reservation.pickup or '',
                'staff': reservation.staff_id.name or '', 'car': reservation.car or '', 'no_driver': reservation.kind == 'transport' and not reservation.staff_id,
                'missed': reservation.sudo().no_show_count, 'state': reservation.state, 'state_label': states[reservation.state],
                'payment': reservation.payment, 'payment_label': reservation.payment and payments[reservation.payment] or '',
                'price': reservation.amount and format_amount(self.env, reservation.amount, reservation.currency_id) or '',
                'started': reservation.start <= now + timedelta(minutes=30), 'past': reservation.start <= now,
                'charged': bool(reservation.sudo().folio_line_id),
            })
        live = booked.filtered(lambda reservation: reservation.state != 'cancelled')
        return {
            'day': fields.Date.to_string(day), 'today': fields.Date.to_string(clock._hotel_today()),
            'new_start': fields.Datetime.to_string(free[0]['start'] if free else clock._hotel_utc(day, 12 * 60)),
            'label': format_datetime(self.env, fields.Datetime.to_datetime(day), tz='UTC', dt_format='EEEE d MMMM y'),
            'activities': [{
                'id': activity.id, 'name': activity.name, 'icon': ICONS[activity.kind],
                'count': len(live.filtered(lambda reservation: reservation.activity_id == activity)),
            } for activity in activities],
            'active': shown.id if len(shown) == 1 and activity_id else False,
            'people': sum(live.filtered(lambda reservation: reservation.activity_id in shown).mapped('people')),
            'slots': [{'time': key, 'cards': cards} for key, cards in sorted(slots.items())],
        }


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    reservation_ids = fields.One2many('hotel.reservation', 'booking_id', string="Tables, Spa and Transport")

    def write(self, vals):
        if 'partner_id' not in vals and vals.get('state') not in ('confirmed', 'cancelled', 'no_show'):
            return super().write(vals)
        partners = self.partner_id
        result = super().write(vals)
        self.env['hotel.reservation']._hotel_follow_stays(partners | self.partner_id, self.company_id)
        return result

    def _hotel_follow_dates(self):
        """The dates of these stays changed. A draft has no reservations yet."""
        stays = self.filtered(lambda booking: booking.state in IN_HOUSE)
        if stays:
            self.env['hotel.reservation']._hotel_follow_stays(stays.partner_id, stays.company_id)

    def _hotel_unbilled(self):
        """What goes on the room bill and has started, but is not on it yet: check-out waits for it."""
        now = fields.Datetime.now()
        return self.sudo().reservation_ids.filtered(
            lambda reservation: reservation.state == 'confirmed' and reservation.payment == 'room' and reservation.start <= now)

    def _hotel_booked_later(self):
        now = fields.Datetime.now()
        return self.sudo().reservation_ids.filtered(
            lambda reservation: reservation.state == 'confirmed' and reservation.start > now).sorted('start')

    def action_check_out(self):
        for booking in self:
            if unbilled := booking._hotel_unbilled():
                text = self.env._(
                    "Not on the bill of %(booking)s yet: %(list)s. Mark each as Done or No Show, then check out.",
                    booking=booking.name, list="; ".join(unbilled.mapped('display_name')))
                if later := booking._hotel_booked_later():
                    text += "\n\n" + self.env._("Still booked for later: %s", "; ".join(later.mapped('display_name')))
                raise RedirectWarning(
                    text, unbilled._get_records_action(name=self.env._("Not on the bill yet")), self.env._("Open"))
        return super().action_check_out()

    def _hotel_after_checkout(self):
        super()._hotel_after_checkout()
        for booking in self:
            if later := booking._hotel_booked_later():
                text = self.env._("Still booked for later: %s", "; ".join(later.mapped('display_name')))
                booking.message_post(body=text)
                self.env['hotel.frontdesk']._hotel_live(
                    'place', text, booking.partner_id.name, record=booking, booking=booking, tone='warning')

    def _hotel_moments(self):
        return super()._hotel_moments() + [{
            'at': reservation.start, 'key': f'place-{reservation.id}', 'icon': ICONS[reservation.kind],
            'label': reservation.activity_id.name, 'detail': reservation._hotel_party(),
        } for reservation in self.sudo().reservation_ids if reservation.state != 'cancelled']

    def _hotel_service_lines(self):
        return super()._hotel_service_lines() - self.sudo().reservation_ids.folio_line_id

    def _hotel_places_url(self):
        """The page on which a guest books a table, the spa or a car. Extension point: hotel_website."""
        return ''


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.booking_id._hotel_follow_dates()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if {'check_in', 'check_out'} & vals.keys():
            self.booking_id._hotel_follow_dates()
        return result

    def unlink(self):
        bookings = self.booking_id
        result = super().unlink()
        bookings._hotel_follow_dates()
        return result


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hotel_no_show_count = fields.Integer(string="Missed Bookings", compute='_compute_hotel_no_show_count', compute_sudo=True,
                                         help="Tables, treatments and cars the guest booked and did not come to.")

    def _compute_hotel_no_show_count(self):
        counts = dict(self.env['hotel.reservation']._read_group(
            [('partner_id', 'in', self.ids), ('state', '=', 'no_show')], ['partner_id'], ['__count']))
        for partner in self:
            partner.hotel_no_show_count = counts.get(partner, 0)


class ResCompany(models.Model):
    _inherit = 'res.company'

    hotel_msg_reservation = fields.Boolean(string="Table, Spa and Transport Confirmation", default=True)
    hotel_msg_reservation_reminder = fields.Boolean(string="Reminder a Day Before")
