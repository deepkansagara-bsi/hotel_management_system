"""What the guest app shows of a stay: which one, its next step, the tiles, and the facts the phone keeps for when
there is no internet."""
import json
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import format_date

from odoo.addons.hotel_base.models.hotel_rate_rules import GUEST_DATE

# more than four rows of two crowd a phone
TILES_MAX = 8


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    @api.model
    def _website_current(self, partner):
        """The stay a guest's phone is about: in house, else the next one, else the one that just ended. Read with the
        guest's own rights, returned for the page as superuser."""
        now = fields.Datetime.now()
        mine = [('partner_id', 'child_of', partner.commercial_partner_id.id)]
        for domain, order in (
                ([('state', '=', 'checked_in')], 'check_out'),
                ([('state', '=', 'confirmed'), ('check_out', '>', now)], 'check_in'),
                ([('state', '=', 'draft'), ('hold_expiry', '>', now)], 'check_in'),
                ([('state', '=', 'checked_out'), ('check_out', '>', now - timedelta(days=2))], 'check_out desc')):
            if booking := self.search(mine + domain, order=order, limit=1):
                return booking.sudo()
        return self.sudo().browse()

    def _hotel_app_next(self):
        """{'days': where the stay is in days, 'step': the next thing, 'room': numbers} for the front page of the app."""
        self.ensure_one()
        booking = self._hotel_tz()
        _ = self.env._
        stage = booking._website_stage()
        arrives, leaves = (fields.Datetime.context_timestamp(booking, moment)
                           for moment in (booking.check_in, booking.check_out))

        def day(moment):
            return format_date(self.env, moment.date(), date_format=GUEST_DATE)
        days = booking._website_days_to(booking.check_in)
        if stage in ('house', 'leaving'):
            nights = (leaves.date() - arrives.date()).days
            when = _("Night %(night)s of %(nights)s", night=min(1 - days, nights), nights=nights) if nights else _("Day use")
            step = _("Check out today, until %s.", f'{leaves:%H:%M}') if stage == 'leaving' \
                else _("Check-out %(day)s, until %(time)s.", day=day(leaves), time=f'{leaves:%H:%M}')
        elif stage == 'after':
            when, step = _("Checked out"), _("Thank you. Your bill is ready.")
        else:
            when = _("Today") if days <= 0 else _("Tomorrow") if days == 1 else _("In %s days", days)
            rooms = booking.line_ids.room_id
            ready = booking.state == 'confirmed' and booking.check_in <= fields.Datetime.now() and rooms \
                and all(state in ('clean', 'inspected') for state in rooms.mapped('housekeeping_state'))
            if stage == 'held':
                step = _("Pay to keep your room.")
            elif ready:
                step = _("Your room is ready. Collect your key.")
            elif booking.online_checkin_date:
                step = _("You are checked in online. Come from %(time)s on %(day)s.", time=f'{arrives:%H:%M}', day=day(arrives))
            elif booking._hotel_online_checkin_open():
                step = _("Check in online now and skip the queue.")
            else:
                step = _("We expect you %(day)s from %(time)s.", day=day(arrives), time=f'{arrives:%H:%M}')
        return {'days': when, 'step': step, 'room': ", ".join(booking.line_ids.room_id.mapped('name'))}

    @api.model
    def _hotel_app_tiles(self, booking):
        """The big buttons of the app's front page, only what works for this guest now, what helps most first; calling the
        desk is always the last one. ``booking``: the current stay, or empty. Extension point: each tile is
        {'key', 'icon', 'label', 'url'}."""
        _ = self.env._
        company = booking.company_id or self.env.company
        partner = booking.partner_id if self.env.user._is_public() else self.env.user.partner_id
        tiles = []

        def tile(key, icon, label, url):
            tiles.append({'key': key, 'icon': icon, 'label': label, 'url': url})
        if booking:
            booking = booking._hotel_tz()
            stage = booking._website_stage()
            in_house = stage in ('house', 'leaving')
            page = f'/my/bookings/{booking.id}?access_token={booking._portal_ensure_token()}'
            tile('stay', 'fa-suitcase', _("My stay"), page)
            if stage == 'ahead' and booking._hotel_online_checkin_open() and not booking.online_checkin_date:
                tile('checkin', 'fa-id-card-o', _("Check in online"), page.replace('?', '/checkin?'))
            if in_house:
                menus = booking._hotel_guest_links().get('room_service', {})
                for room, url in menus.items():
                    tile('room_service', 'fa-cutlery', _("Room service %s", room) if len(menus) > 1 else _("Room service"), url)
                if not booking._hotel_request_refusal() and self.env['hotel.request.type']._hotel_offered(company):
                    tile('requests', 'fa-bell-o', _("Ask for something"), f'{page}#ask')
            bill = booking._website_bill()
            if bill['days'] or bill['payments']:
                tile('bill', 'fa-file-text-o', _("Check out") if stage == 'leaving' else _("My bill"),
                     f"{page}#{'leave' if stage == 'leaving' else 'bill'}")
            if in_house and company.hotel_wifi_name:
                tile('wifi', 'fa-wifi', _("Wi-Fi"), f'{page}#wifi')
        if partner and partner._hotel_reservations().filtered(
                lambda reservation: reservation.state == 'confirmed' and reservation.stop >= fields.Datetime.now()):
            tile('reservations', 'fa-calendar-check-o', _("My reservations"), '/my/experiences')
        if offered := self.env['hotel.activity']._hotel_offered(company):
            tile('experiences', 'fa-compass', offered._hotel_kinds_label(), '/experiences')
        if partner and (groups := self.env['hotel.group'].sudo().search([
                ('partner_id', '=', partner.id), ('state', 'not in', ('released', 'cancelled')),
                ('departure', '>=', company._hotel_today())])):
            tile('group', 'fa-users', _("My group"), f'/my/groups/{groups.id}' if len(groups) == 1 else '/my/groups')
        if (not booking or booking._website_stage() in ('held', 'ahead')) and company.partner_id.city:
            tile('directions', 'fa-map-marker', _("Directions"), company.partner_id.google_map_link())
        if partner and self.env['loyalty.program']._hotel_program('points', company).active:
            tile('points', 'fa-star', _("My points"), '/my/points')
        if company.phone:
            del tiles[TILES_MAX - 1:]
            tile('call', 'fa-phone', _("Call the desk"), f'tel:{company.phone}')
        return tiles[:TILES_MAX]

    def _hotel_app_saved(self, partner):
        """What the guest's phone keeps to show without internet, as JSON; 'null' when there is nothing to keep (the phone
        then forgets). Only the current stay of ``partner``; the Wi-Fi only while in house."""
        current = self._website_current(partner)
        if not current or current._website_stage() == 'after':
            return 'null'
        booking = current._hotel_tz()
        _ = self.env._
        company, stage = booking.company_id, booking._website_stage()

        def when(moment):
            local = fields.Datetime.context_timestamp(booking, moment)
            return f"{format_date(self.env, local.date(), date_format=GUEST_DATE)}, {local:%H:%M}"
        facts = [
            (_("Room"), ", ".join(booking.line_ids.room_id.mapped('name'))),
            (_("Booking"), booking.name),
            (_("Arrival"), when(booking.check_in)),
            (_("Check-out"), when(booking.check_out)),
        ]
        if stage in ('house', 'leaving') and company.hotel_wifi_name:
            facts += [(_("Wi-Fi network"), company.hotel_wifi_name), (_("Wi-Fi password"), company.hotel_wifi_password)]
        return json.dumps({'hotel': company.name, 'phone': company.phone or '',
                           'facts': [[label, value] for label, value in facts if value]})
