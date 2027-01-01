"""Stay points, gift vouchers, vouchers the hotel gives away and friends' codes, on Odoo's loyalty programs and cards.

Using a card puts a reward line on the folio (`sale_loyalty` takes the points and gives them back with the line). A booking
that has no folio yet (a website hold) keeps what it uses in `hotel_rewards_held`; the card is charged at once."""
import secrets
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import clean_context, float_round, hmac

CODE_LETTERS = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'  # no 0/O, 1/I/L: codes are read aloud
FRIEND_PREFIX = 'FR'
VOUCHER_KINDS = ('gift', 'offer')
OPEN_STATES = ('draft', 'confirmed', 'checked_in')
# what decides how much a card of the hotel is worth, and to whom
BALANCE_FIELDS = {'points', 'hotel_percent', 'program_id', 'partner_id', 'active', 'expiration_date'}
# what changes the price of a booked room
PRICE_FIELDS = {'room_type_id', 'stay_type', 'check_in', 'check_out', 'price_total', 'dayuse_product_id'}
# kind: (program type of Odoo, discount product)
PROGRAMS = {
    'points': ('loyalty', 'hotel_base.product_hotel_points'),
    'gift': ('gift_card', 'hotel_base.product_hotel_gift_voucher'),
    'offer': ('coupons', 'hotel_base.product_hotel_offer_voucher'),
}
SETTINGS = ('hotel_points_per_amount', 'hotel_points_block', 'hotel_points_block_value')


class ResCompany(models.Model):
    _inherit = 'res.company'

    hotel_points_per_amount = fields.Float(
        string="Points per 1 Spent", default=1.0,
        help="Given at check-out for what the guest pays for the stay, before tax: the room bill without the parts paid "
             "with points or a voucher, and without what a company or the organiser of a group pays. Restaurant and bar "
            "bills get their points at the till.")
    hotel_points_block = fields.Integer(string="Points", default=100)
    hotel_points_block_value = fields.Float(
        string="Are Worth", default=5.0, help="Taken off a room bill. Taxes stay as they are on the full price.")
    hotel_referral_points = fields.Integer(
        string="Points for a Friend", default=500,
        help="Given to the member and to their friend after the friend's first completed stay.")

    _hotel_points_values = models.Constraint(
        'CHECK(hotel_points_per_amount >= 0 AND hotel_points_block > 0 AND hotel_points_block_value > 0'
        ' AND hotel_referral_points >= 0)', "Points values cannot be negative, and points must be worth something.")

    def write(self, vals):
        res = super().write(vals)
        if any(name in vals for name in SETTINGS):
            self.flush_recordset(SETTINGS)  # refuses points that are worth nothing before they are divided by
            self.env['loyalty.program'].sudo()._hotel_setup_points()
        return res

    def _hotel_points_worth(self, points):
        """Money value of ``points``, rounded down to the currency."""
        self.ensure_one()
        return float_round(points * self.hotel_points_block_value / self.hotel_points_block,
                           precision_rounding=self.currency_id.rounding, rounding_method='DOWN')


class LoyaltyProgram(models.Model):
    _inherit = 'loyalty.program'

    hotel_kind = fields.Selection([('points', 'Stay points'), ('gift', 'Gift vouchers'), ('offer', 'Vouchers the hotel gives')],
                                  string="Hotel Program", readonly=True, copy=False)

    _hotel_kind_once = models.UniqueIndex('(company_id, hotel_kind) WHERE hotel_kind IS NOT NULL',
                                          "A hotel has one program of each kind.")

    @api.model
    def _hotel_program(self, kind, company):
        return self.sudo().with_context(active_test=False).search([('hotel_kind', '=', kind), ('company_id', '=', company.id)])

    @api.model
    def _hotel_setup_points(self):
        """The programs of every hotel with a chart of accounts, created once; the point values follow the hotel's
        settings. A sold voucher is a debt of the hotel until it is used, so its product books on a liability account."""
        Program = self.sudo().with_context(clean_context(self.env.context), loyalty_skip_reward_check=True)
        names = {'points': self.env._("Stay points"), 'gift': self.env._("Gift vouchers"), 'offer': self.env._("Hotel vouchers")}
        for company in self.env['res.company'].sudo().search([('chart_template', '!=', False)]):
            self._hotel_voucher_account(company)
            for kind, (program_type, product) in PROGRAMS.items():
                program = self._hotel_program(kind, company)
                if not program:
                    program = Program.create({
                        'name': names[kind], 'hotel_kind': kind, 'company_id': company.id, 'program_type': program_type,
                        'applies_on': 'both' if kind == 'points' else 'future', 'trigger': 'auto',
                        'portal_visible': False, 'portal_point_name': self.env._("Points") if kind == 'points'
                        else company.currency_id.symbol,
                        'sale_ok': False,  # only the hotel's own code uses them: nothing fires on a sales order
                        'communication_plan_ids': [Command.clear()],
                        'rule_ids': [Command.create({'reward_point_mode': 'money', 'minimum_qty': 0})]
                        if kind == 'points' else [Command.clear()],
                        'reward_ids': [Command.create({
                            'reward_type': 'discount', 'discount_mode': 'per_point', 'discount_applicability': 'order',
                            'required_points': 1, 'discount': 1, 'description': self.env.ref(product).name,
                            'discount_line_product_id': self.env.ref(product).id,
                        })],
                    })
                program.portal_visible = False  # the hotel's own pages show them; set after create, which computes it
                if 'pos_ok' in program._fields:  # points are given and used at the tills too, vouchers are for the hotel
                    program.pos_ok = kind == 'points'
                if kind == 'points':
                    program.rule_ids.reward_point_amount = company.hotel_points_per_amount
                    program.reward_ids.discount = company.hotel_points_block_value / company.hotel_points_block

    @api.model
    def _hotel_voucher_account(self, company):
        product = self.env.ref('hotel_base.product_hotel_gift_voucher').sudo().with_company(company)
        if product.property_account_income_id.account_type == 'liability_current':
            return
        Account = self.env['account.account'].sudo().with_company(company)
        name = self.env._("Gift vouchers not used yet")
        account = Account.search([('name', '=', name), ('company_ids', 'in', company.ids)], limit=1) or Account.create({
            'name': name, 'code': Account._search_new_account_code('251000', cache=set()),
            'account_type': 'liability_current', 'company_ids': [Command.link(company.id)],
        })
        product.property_account_income_id = account

    @api.model
    def _hotel_voucher(self, partner, reason, percent=0, amount=0, days=365):
        """A voucher the hotel gives to ``partner`` (nobody paid for it): either ``percent`` of the rooms of one stay or
        ``amount`` of money, used in parts. Returns the loyalty.card, its code ready to use on a booking."""
        company = self.env.company
        program = self._hotel_program('offer', company)
        if not program.active or bool(percent) == bool(amount) or not 0 <= percent <= 100 or amount < 0:
            raise UserError(self.env._("A voucher is a percentage (up to 100) or an amount."))
        return self.env['loyalty.card']._hotel_new(program, {
            'partner_id': partner.id, 'points': amount or 1, 'hotel_percent': percent, 'hotel_reason': reason,
            'expiration_date': self.env.company._hotel_today() + timedelta(days=days),
        })


class LoyaltyCard(models.Model):
    _inherit = 'loyalty.card'

    hotel_kind = fields.Selection(related='program_id.hotel_kind', store=True, index='btree_not_null')
    hotel_percent = fields.Float(string="Percent of the Rooms", readonly=True)
    hotel_reason = fields.Char(string="Given For", readonly=True)
    hotel_to_name = fields.Char(string="For", readonly=True)
    hotel_to_email = fields.Char(string="Sent To", readonly=True)
    hotel_message = fields.Text(string="Message", readonly=True)
    hotel_value_label = fields.Char(string="Left", compute='_compute_hotel_value_label')

    @api.depends('points', 'hotel_percent', 'hotel_kind')
    def _compute_hotel_value_label(self):
        for card in self:
            if not card.hotel_kind or card.hotel_kind == 'points':
                card.hotel_value_label = card.points_display
            elif card.hotel_percent:
                card.hotel_value_label = self.env._("%s%% off the rooms", f"{card.hotel_percent:g}") \
                    if card.points > 0 else self.env._("Used")
            else:
                card.hotel_value_label = card.company_id._hotel_money(card.points)

    # Points and voucher balances are money: they change only through the hotel's own steps (sale, use, giving back,
    # all run as superuser) or by a hotel manager.
    @api.model_create_multi
    def create(self, vals_list):
        cards = super().create(vals_list)
        cards._hotel_check_balance_rights()
        return cards

    def write(self, vals):
        if not vals.keys() & BALANCE_FIELDS:
            return super().write(vals)
        self._hotel_check_balance_rights()
        res = super().write(vals)
        self._hotel_check_balance_rights()  # also a card moved into a program of the hotel
        return res

    def _hotel_check_balance_rights(self):
        if not self.env.su and not self.env.user.has_group('hotel_base.group_hotel_manager') \
                and any(self.sudo().mapped('hotel_kind')):
            raise AccessError(self.env._(
                "Points and vouchers change only when they are sold, used or given back. Ask a hotel manager to correct one."))

    @api.model
    def _hotel_new(self, program, vals):
        """A card of a hotel program, with a code people can read out."""
        code = '-'.join(''.join(secrets.choice(CODE_LETTERS) for _i in range(4)) for _j in range(2))
        prefix = {'gift': 'GV', 'offer': 'HV', 'points': 'SP'}[program.hotel_kind]
        return self.sudo().with_context(clean_context(self.env.context), loyalty_no_mail=True).create({
            'program_id': program.id, 'code': f'{prefix}-{code}', **vals})

    @api.model
    def _hotel_find(self, code, company):
        """The voucher (given or sold) of ``company`` with this code."""
        code = (code or '').strip().upper()
        return self.sudo().search([
            ('code', '=', code), ('hotel_kind', 'in', VOUCHER_KINDS), ('company_id', '=', company.id)]) if code else self.browse()

    def _hotel_refusal(self, partner):
        """Why ``partner`` cannot use this voucher now; empty when they can."""
        self.ensure_one()
        _ = self.env._
        card = self.sudo()
        if not card.active or not card.program_id.active:
            return _("This voucher is not valid.")
        if card.expiration_date and card.expiration_date < self.env.company._hotel_today():
            return _("This voucher has run out: it was valid until %s.", fields.Date.to_string(card.expiration_date))
        if card.currency_id.compare_amounts(card.points, 0) <= 0:
            return _("This voucher is used up.")
        if card.hotel_kind == 'offer' and card.partner_id and card.partner_id != partner and (
                not partner.email_normalized or card.partner_id.email_normalized != partner.email_normalized):
            return _("This voucher was given to another guest.")
        return ''


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hotel_referral_code = fields.Char(string="Friend Code", compute='_compute_hotel_referral_code', compute_sudo=True)

    def _hotel_code_check(self):
        return hmac(self.env(su=True), 'hotel-friend-code', self.id)[:6].upper()

    def _compute_hotel_referral_code(self):
        for partner in self:
            partner.hotel_referral_code = partner.id and f'{FRIEND_PREFIX}{partner.id}-{partner._hotel_code_check()}'

    @api.model
    def _hotel_friend(self, code):
        """The member whose code this is, or no record."""
        number, _sep, check = (code or '').strip().upper().removeprefix(FRIEND_PREFIX).partition('-')
        partner = self.sudo().browse(int(number)).exists() if number.isdigit() and len(number) < 10 else self.browse()
        return partner if partner and check == partner._hotel_code_check() else self.browse()

    def _hotel_points(self):
        """Stay points of this guest in the current hotel: {'points', 'worth' (money), 'card'}."""
        self.ensure_one()
        if not (self.env.su or self == self.env.user.partner_id or self.env.user.has_group('hotel_base.group_hotel_receptionist')):
            raise AccessError(self.env._("These are the points of another guest."))
        company = self.env.company
        program = self.env['loyalty.program']._hotel_program('points', company)
        card = self.env['loyalty.card'].sudo().search(
            [('program_id', '=', program.id), ('partner_id', '=', self.id)], order='id', limit=1) if program else self.env['loyalty.card']
        points = int(card.points)
        return {'points': points, 'worth': company._hotel_points_worth(points), 'card': card}

    def _hotel_give_points(self, company, points, description, folio):
        """Add ``points`` to the guest's card of ``company``, with its line in the history."""
        self.ensure_one()
        program = self.env['loyalty.program']._hotel_program('points', company)
        if not program.active or points <= 0:
            return
        card = self.with_company(company).sudo()._hotel_points()['card'] \
            or self.env['loyalty.card']._hotel_new(program, {'partner_id': self.id, 'points': 0})
        card.points += points
        self.env['loyalty.history'].sudo().create({
            'card_id': card.id, 'description': description, 'issued': points, 'order_model': 'sale.order', 'order_id': folio.id})


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _action_cancel(self):
        if any(self.order_line.coupon_id.sudo().mapped('hotel_kind')):  # cancelling gives back: a step of the hotel
            self.check_access('write')
            self = self.sudo()
        return super()._action_cancel()

    def _update_programs_and_rewards(self):
        """A folio fills day by day: no program applies itself to it, and nothing already on it is worked out again."""
        if not (self.hotel_booking_id or self.hotel_voucher_to):
            return super()._update_programs_and_rewards()

    def _update_loyalty_history(self, coupon_id, points):
        super()._update_loyalty_history(coupon_id, points)
        if self.hotel_booking_id:
            history = self.env['loyalty.history'].search(
                [('card_id', '=', coupon_id.id), ('order_model', '=', self._name), ('order_id', '=', self.id)], limit=1)
            if history.issued or history.used:
                history.description = self.env._("Stay %s", self.hotel_booking_id.name)
            else:
                history.sudo().unlink()  # given back in full


class HotelBooking(models.Model):
    _inherit = 'hotel.booking'

    referred_by_id = fields.Many2one(
        'res.partner', string="Invited By", copy=False, index='btree_not_null',
        help="The member whose friend code this guest used. Both get points after the guest's first completed stay.")
    hotel_rewards_held = fields.Json(
        copy=False, help="Points and vouchers reserved before the folio exists: [{'card', 'points', 'amount'}].")
    hotel_rewards_amount = fields.Monetary(string="Points and Vouchers", compute='_compute_hotel_rewards_amount')

    @api.depends('folio_id.order_line.price_total', 'hotel_rewards_held')
    def _compute_hotel_rewards_amount(self):
        for booking in self:
            booking.hotel_rewards_amount = booking._hotel_held_amount() - sum(booking._hotel_reward_lines().mapped('price_total'))

    def _hotel_reward_lines(self):
        """Folio lines that use a card of the hotel."""
        return self.sudo().folio_id.order_line.filtered(lambda line: line.coupon_id.hotel_kind and line.product_uom_qty)

    def _hotel_held_amount(self):
        return sum(held['amount'] for held in self.hotel_rewards_held or [])

    def _hotel_unposted_total(self):
        return super()._hotel_unposted_total() - self._hotel_held_amount()

    # ------------------------------------------------------------------
    # Using points and vouchers
    # ------------------------------------------------------------------
    def _hotel_reward_room(self):
        """What points and vouchers may still pay: what the guest owes, never more than the room bill itself
        (restaurant bills charged to the room are paid to the till)."""
        self.ensure_one()
        bill = self.folio_id.amount_total + self._hotel_unposted_total()
        return self.currency_id.round(max(min(self._hotel_amount_to_pay(), bill), 0.0))

    def _hotel_use_card(self, card):
        """Take as much of ``card`` (points or a voucher) off the bill as there is to pay. Returns the amount."""
        self.ensure_one()
        _ = self.env._
        if self.state not in OPEN_STATES:
            raise UserError(_("Points and vouchers are used before check-out."))
        card = card.sudo()
        # Two people at the same second: the second waits here and then sees what the first one left.
        self.env.cr.execute('UPDATE loyalty_card SET write_date = write_date WHERE id = %s', [card.id])
        self.env.cr.execute('UPDATE hotel_booking SET write_date = write_date WHERE id = %s', [self.id])
        company = self.company_id
        if not card or card.company_id != company or not card.hotel_kind:
            raise UserError(_("We don't know this voucher."))
        if card.hotel_kind == 'points':
            if card.partner_id != self.partner_id:
                raise UserError(_("These are the points of another guest."))
            if not card.program_id.active or card.points < 1:
                raise UserError(_("There are no points to use."))
        elif refusal := card._hotel_refusal(self.partner_id):
            raise UserError(refusal)
        booking = self.sudo()
        left = booking._hotel_reward_room()
        if booking.currency_id.compare_amounts(left, 0) <= 0:
            raise UserError(_("There is nothing left to pay on this booking."))
        if card.hotel_kind == 'points':
            points = int(min(card.points, left * company.hotel_points_block / company.hotel_points_block_value + 1e-6))
            amount = company._hotel_points_worth(points)
        elif card.hotel_percent:
            if card in booking._hotel_reward_lines().coupon_id or any(
                    held['card'] == card.id for held in booking.hotel_rewards_held or []):
                raise UserError(_("This voucher is on the booking already."))
            points, amount = card.points, booking._hotel_percent_amount(card)
        else:
            points = amount = booking.currency_id.round(min(card.points, left))
        if booking.currency_id.compare_amounts(amount, 0) <= 0:
            raise UserError(_("There are not enough points to take anything off."))
        if booking.folio_id:
            booking._hotel_reward_line(card, points, amount)
        else:
            card.points -= points
            self.env['loyalty.history'].sudo().create({
                'card_id': card.id, 'used': points, 'order_model': self._name, 'order_id': self.id,
                'description': _("Held for %s", self.name)})
            booking.hotel_rewards_held = [*(booking.hotel_rewards_held or []), {'card': card.id, 'points': points, 'amount': amount}]
        return amount

    def _hotel_percent_amount(self, card, own=0.0):
        """What a percent voucher takes off: that percent of the rooms as they are now. Where a company or organiser pays
        the rooms, never more than the guest owes (``own``: what the voucher takes off already)."""
        rooms = sum(line._hotel_price_taxed() for line in self.line_ids)
        amount = self.currency_id.round(rooms * card.hotel_percent / 100)
        return min(amount, self._hotel_reward_room() + own) if self.bill_to_partner_id else amount

    def _hotel_refit_percent(self):
        """The stay or its price changed: percent vouchers on open bookings follow it, on the folio or still held."""
        for booking in self.sudo().filtered(lambda booking: booking.state in OPEN_STATES):
            for line in booking._hotel_reward_lines():
                if line.coupon_id.hotel_percent and not line.qty_invoiced:
                    amount = booking._hotel_percent_amount(line.coupon_id, -line.price_total)
                    if booking.currency_id.compare_amounts(amount, -line.price_total):
                        line.price_unit = -amount
            held = []
            for entry in booking.hotel_rewards_held or []:
                card = self.env['loyalty.card'].sudo().browse(entry['card'])
                held.append({**entry, 'amount': booking._hotel_percent_amount(card, entry['amount'])}
                            if card.hotel_percent else entry)
            if held != (booking.hotel_rewards_held or []):
                booking.hotel_rewards_held = held

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._hotel_check_held_rights(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._hotel_check_held_rights(vals)
        res = super().write(vals)
        if 'pricelist_id' in vals:
            self._hotel_refit_percent()
        return res

    def _hotel_check_held_rights(self, vals):
        """What is held goes back to the cards later: written by hand it would make points."""
        if 'hotel_rewards_held' in vals and not self.env.su:
            raise AccessError(self.env._("Points and vouchers on a booking change only when they are used or taken off."))

    def _hotel_reward_line(self, card, points, amount):
        """The discount on the folio. `sale_loyalty` takes the points off the card as the line is created."""
        reward = card.program_id.reward_ids[:1]
        label = self.env._("Stay points used (%s)", f"{points:g}") if card.hotel_kind == 'points' \
            else f"{reward.discount_line_product_id.name} {card.code}"
        self.env['sale.order.line'].sudo().with_context(clean_context(self.env.context)).create({
            'order_id': self.folio_id.id, 'product_id': reward.discount_line_product_id.id, 'name': label,
            'product_uom_qty': 1, 'price_unit': -amount, 'tax_ids': [Command.clear()],
            'reward_id': reward.id, 'coupon_id': card.id, 'points_cost': points,
            'hotel_service_date': self.env.company._hotel_today(),
        })

    def _hotel_release_held(self):
        """Give the reserved points and vouchers back to their cards."""
        for booking in self.sudo().filtered('hotel_rewards_held'):
            for held in booking.hotel_rewards_held:
                self.env['loyalty.card'].sudo().browse(held['card']).points += held['points']
            self.env['loyalty.history'].sudo().search([('order_model', '=', self._name), ('order_id', '=', booking.id)]).unlink()
            booking.hotel_rewards_held = False

    def _hotel_give_back_rewards(self, keep=0.0):
        """Give points and vouchers back to their cards, but for the first ``keep`` of money they pay."""
        self.ensure_one()
        self._hotel_release_held()
        # percent vouchers stay first: they are a share of the rooms, points and amounts fill what is left
        for line in self._hotel_reward_lines().sorted(lambda line: not line.coupon_id.hotel_percent):
            amount = -line.price_total
            kept = self.currency_id.round(min(amount, max(keep, 0.0)))
            keep -= kept
            if kept >= amount:
                continue
            card = line.coupon_id
            cost = line.points_cost * kept / amount
            if card.hotel_kind == 'points':
                cost = float_round(cost, precision_rounding=1, rounding_method='UP')
            elif card.hotel_percent:
                cost = line.points_cost if kept else 0
            line.write({'price_unit': -kept, 'points_cost': cost, **({} if kept else {'product_uom_qty': 0})})

    def action_confirm(self):
        held = {booking: booking.hotel_rewards_held for booking in self.sudo()}
        res = super().action_confirm()
        for booking, rewards in held.items():
            if rewards:  # held until the folio exists, so that the confirmation shows what is left to pay
                booking._hotel_release_held()
                for reward in rewards:
                    booking._hotel_reward_line(
                        self.env['loyalty.card'].sudo().browse(reward['card']), reward['points'], reward['amount'])
        return res

    def _hotel_close(self, penalty, label):
        """A cancelled stay gives points and vouchers back; they stay only as far as they pay the charge."""
        charge = self._hotel_penalty_taxed(penalty) if self.currency_id.compare_amounts(penalty, 0) > 0 else 0.0
        self._hotel_give_back_rewards(keep=charge - self.amount_paid)
        return super()._hotel_close(penalty, label)

    def action_check_out(self):
        for booking in self.filtered(lambda booking: booking.state == 'checked_in'):
            booking._hotel_refit_percent()
            # A stay cut short may cost less than the points and vouchers on it: the rest goes back to the card
            rewards = booking.hotel_rewards_amount
            over = -(booking.folio_id.amount_total + booking._hotel_unposted_total())
            if booking.currency_id.compare_amounts(over, 0) > 0 and rewards:
                booking._hotel_give_back_rewards(keep=rewards - over)
        return super().action_check_out()

    @api.ondelete(at_uninstall=False)
    def _hotel_unlink_release(self):
        self._hotel_release_held()

    # ------------------------------------------------------------------
    # One code field: a voucher or a friend's code
    # ------------------------------------------------------------------
    @api.model
    def _hotel_code(self, code, partner, company):
        """What ``code`` typed by (or for) ``partner`` is: ('voucher', card, '') or ('friend', member, ''), else
        (False, None, why not). Rate codes are the website's."""
        _ = self.env._
        card = self.env['loyalty.card']._hotel_find(code, company)
        if card:
            refusal = card._hotel_refusal(partner)
            return (False, None, refusal) if refusal else ('voucher', card, '')
        if friend := self.env['res.partner']._hotel_friend(code):
            refusal = self._hotel_friend_refusal(friend, partner)
            return (False, None, refusal) if refusal else ('friend', friend, '')
        return False, None, _("We don't recognise this code. Check it and try again.")

    @api.model
    def _hotel_stays_of(self, partner):
        """Every booking of this guest, also under another contact with the same email address."""
        email = partner.sudo().email_normalized
        domain = [('partner_id.email_normalized', '=', email)] if email else [('partner_id', '=', partner.id)]
        return self.sudo().search(domain)

    @api.model
    def _hotel_friend_refusal(self, friend, partner):
        _ = self.env._
        if not partner:
            return ''  # a visitor who has not signed in yet: checked again when they book
        if friend == partner or friend.email_normalized and friend.email_normalized == partner.sudo().email_normalized:
            return _("This is your own code: it is for your friends.")
        others = self._hotel_stays_of(partner)
        if others.filtered(lambda other: other.state in ('checked_in', 'checked_out')):
            return _("A friend's code is for the first stay, and you have stayed with us before.")
        if others.filtered(lambda other: other.referred_by_id and other.state in ('confirmed', 'checked_in')):
            return _("A friend's code is on another booking of yours already.")
        return ''

    # ------------------------------------------------------------------
    # Points for the stay, given once at check-out
    # ------------------------------------------------------------------
    def _hotel_after_checkout(self):
        super()._hotel_after_checkout()
        for booking in self.sudo():
            booking._hotel_give_stay_points()

    def _hotel_give_stay_points(self):
        self.ensure_one()
        company, folio, partner = self.company_id, self.folio_id, self.partner_id
        program = self.env['loyalty.program']._hotel_program('points', company)
        if not program.active or not folio or partner.hotel_is_blacklisted or self.env['loyalty.history'].sudo().search_count(
                [('order_model', '=', 'sale.order'), ('order_id', '=', folio.id), ('issued', '>', 0)], limit=1):
            return
        lines = folio.order_line.filtered(
            lambda line: not line.display_type and not (self.bill_to_partner_id and line.hotel_booking_line_id)
        ) - self._hotel_organiser_lines()  # of a group: points only for what the guest pays
        paid = max(sum(lines.mapped('price_subtotal')), 0.0)
        partner._hotel_give_points(
            company, int(paid * company.hotel_points_per_amount + 1e-6), self.env._("Stay %s", self.name), folio)
        # Friend and member: after the friend's first completed stay, never twice
        friend = self.referred_by_id
        if friend and friend != partner and company.hotel_referral_points \
                and not (self._hotel_stays_of(partner) - self).filtered(lambda other: other.state == 'checked_out'):
            partner._hotel_give_points(company, company.hotel_referral_points, self.env._("Welcome, invited by %s", friend.name), folio)
            friend._hotel_give_points(company, company.hotel_referral_points, self.env._("Your friend %s stayed", partner.name), folio)


class HotelBookingLine(models.Model):
    _inherit = 'hotel.booking.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.booking_id._hotel_refit_percent()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if vals.keys() & PRICE_FIELDS:
            self.booking_id._hotel_refit_percent()
        return res

    def unlink(self):
        bookings = self.booking_id
        res = super().unlink()
        bookings._hotel_refit_percent()
        return res


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        posted = super()._post(soft)
        if self.env.context.get('move_reverse_cancel'):  # "reverse and create invoice": a correction, no money goes back
            return posted
        for refund in posted.filtered(lambda move: move.move_type == 'out_refund'):
            refund.sudo()._hotel_money_returned()
        return posted

    def _hotel_money_returned(self):
        """A posted credit note: what the hotel gave for that money goes back too."""
        if self.reversed_entry_id:
            self._hotel_take_back_points()

    def _hotel_take_back_points(self):
        """A stay bill that is given back takes its points with it, in the same proportion. Given back completely, the
        points and vouchers that paid part of it return to their cards and the inviter's reward goes, if still unused."""
        original = self.reversed_entry_id
        billed = original.invoice_line_ids.sale_line_ids
        folio = billed.order_id.filtered('hotel_booking_id')[:1]
        partner = folio.hotel_booking_id.partner_id
        if not folio or original.partner_id != partner \
                or billed & folio.hotel_booking_id._hotel_organiser_lines():  # a group's joint bill never gave points
            return
        refunded = sum(original.reversal_move_ids.filtered(lambda move: move.state == 'posted').mapped('amount_total'))
        complete = original.currency_id.compare_amounts(refunded, original.amount_total) >= 0
        History = self.env['loyalty.history']
        if complete:
            for card in billed.coupon_id.filtered('hotel_kind'):
                cost = sum(billed.filtered(lambda line: line.coupon_id == card).mapped('points_cost'))
                once = [('card_id', '=', card.id), ('order_model', '=', original._name), ('order_id', '=', original.id)]
                if cost and not History.search_count(once, limit=1):
                    card.points += cost
                    History.create({'card_id': card.id, 'issued': cost, 'order_model': original._name,
                                    'order_id': original.id, 'description': self.env._("Given back: %s", self.name)})
        share = min(self.amount_untaxed / original.amount_untaxed, 1.0) if original.amount_untaxed else float(complete)
        self._hotel_take_back_stay_points(partner, folio, share)
        friend = folio.hotel_booking_id.referred_by_id
        if complete and friend and friend != partner:
            self._hotel_take_back_stay_points(friend, folio, 1.0, only_unused=True)

    def _hotel_take_back_stay_points(self, partner, folio, share, only_unused=False):
        """Take ``share`` of the points ``partner`` got for ``folio`` off their card. ``only_unused``: nothing once
        some of them were spent."""
        card = partner.with_company(folio.company_id)._hotel_points()['card']
        issued = self.env['loyalty.history'].search(
            [('card_id', '=', card.id), ('order_model', '=', 'sale.order'), ('order_id', '=', folio.id)]).mapped('issued')
        earned = sum(amount for amount in issued if amount > 0)
        points = min(int(earned * share + 1e-6), card.points, sum(issued))  # sum: what was not taken back before
        if points > 0 and not (only_unused and points < sum(issued)):
            card.points -= points
            self.env['loyalty.history'].create({
                'card_id': card.id, 'issued': -points, 'order_model': 'sale.order', 'order_id': folio.id,
                'description': self.env._("Taken back: %s", self.name)})
