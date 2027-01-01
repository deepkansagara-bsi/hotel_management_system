from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date

from .hotel_frontdesk import one_hotel

GUEST_DATE = 'EEE d MMM y'  # how guests see a date: Sun 10 Jan 2027
STEP_KINDS = [('occupancy', 'Occupancy'), ('last_minute', 'Last minute'), ('early_bird', 'Early booking')]


class HotelRateStep(models.Model):
    """A price change of a rate plan that follows demand: how full the hotel is, or how soon the guest arrives."""
    _name = 'hotel.rate.step'
    _description = 'Demand Price Step'
    _order = 'pricelist_id, kind, room_type_id, threshold'

    pricelist_id = fields.Many2one('product.pricelist', string="Rate Plan", required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='pricelist_id.company_id', store=True)
    room_type_id = fields.Many2one(
        'hotel.room.type', ondelete='cascade',
        help="Empty: every room type, priced on the occupancy of the whole hotel. A room type with steps of its own "
             "(of the same kind) uses only those, priced on the occupancy of that room type.")
    kind = fields.Selection(STEP_KINDS, required=True, default='occupancy')
    threshold = fields.Integer(
        required=True, help="Occupancy: from this share (%) of rooms booked for the night. "
                            "Last minute: arrival within this many days. Early booking: arrival this many days ahead or more.")
    adjustment = fields.Float(
        string="Price Change (%)", required=True, help="+10 raises the night price by 10%, -15 lowers it by 15%.")

    _threshold_positive = models.Constraint('CHECK(threshold >= 0)', "The threshold cannot be negative.")
    _adjustment_range = models.Constraint('CHECK(adjustment > -100)', "A price cannot go down by 100% or more.")

    @api.constrains('kind', 'threshold')
    def _check_occupancy(self):
        if any(step.kind == 'occupancy' and step.threshold > 100 for step in self):
            raise ValidationError(self.env._("An occupancy step goes from 0 to 100%."))

    @api.depends('kind', 'threshold', 'adjustment', 'room_type_id')
    def _compute_display_name(self):
        _ = self.env._
        for step in self:
            when = {
                'occupancy': _("From %s%% booked", step.threshold),
                'last_minute': _("Arrival within %s days", step.threshold),
                'early_bird': _("Booked %s+ days ahead", step.threshold),
            }[step.kind]
            label = f"{when}: {step.adjustment:+g}%"
            step.display_name = f"{step.room_type_id.name}, {label}" if step.room_type_id else label

    def _hotel_factor(self):
        """Multiplier of the night price for these steps together."""
        factor = 1.0
        for step in self:
            factor *= 1 + step.adjustment / 100
        return factor


class HotelStayRule(models.Model):
    """Restrictions on stays arriving or leaving in a date range: minimum stay, closed to arrival or departure."""
    _name = 'hotel.stay.rule'
    _description = 'Stay Rule'
    _order = 'date_from, room_type_id'

    room_type_id = fields.Many2one('hotel.room.type', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='room_type_id.company_id', store=True)
    date_from = fields.Date(string="From", required=True)
    date_to = fields.Date(string="To", required=True)
    min_stay = fields.Integer(string="Minimum Stay", help="Nights a stay arriving in this period lasts at least.")
    closed_arrival = fields.Boolean(string="Closed to Arrival", help="No stay may start on these dates.")
    closed_departure = fields.Boolean(string="Closed to Departure", help="No stay may end on these dates.")

    _dates_order = models.Constraint('CHECK(date_to >= date_from)', "A stay rule ends on or after its first day.")
    _min_stay_positive = models.Constraint('CHECK(min_stay >= 0)', "The minimum stay cannot be negative.")

    @api.model
    def _hotel_errors(self, room_type, arrival, departure):
        """Why a night stay in ``room_type`` from ``arrival`` to ``departure`` (dates) is refused; empty if it is not."""
        _ = self.env._
        rules = self.search([('room_type_id', '=', room_type.id), ('date_from', '<=', departure), ('date_to', '>=', arrival)])
        on_arrival = rules.filtered(lambda rule: rule.date_from <= arrival <= rule.date_to)
        day = format_date(self.env, arrival, date_format=GUEST_DATE)
        errors = []
        if any(on_arrival.mapped('closed_arrival')):
            errors.append(_("%(type)s is closed to arrival on %(day)s.", type=room_type.name, day=day))
        min_stay = max(on_arrival.mapped('min_stay'), default=0)
        if (departure - arrival).days < min_stay:
            errors.append(_("%(type)s needs a stay of at least %(nights)s nights for an arrival on %(day)s.",
                            type=room_type.name, nights=min_stay, day=day))
        if any(rule.closed_departure and rule.date_from <= departure <= rule.date_to for rule in rules):
            errors.append(_("%(type)s is closed to departure on %(day)s.",
                            type=room_type.name, day=format_date(self.env, departure, date_format=GUEST_DATE)))
        return errors

    # ------------------------------------------------------------------
    # Rate calendar (client action hotel_rate_calendar)
    # ------------------------------------------------------------------
    @api.model
    @one_hotel
    def get_rate_calendar(self, start_date, days=14, pricelist_id=False):
        """Per room type and night: the price of a one-night stay arriving that night, how full it is and its rules."""
        start = fields.Date.to_date(start_date)
        dates = [start + timedelta(days=offset) for offset in range(days)]
        Line = self.env['hotel.booking.line']
        company = self.env.company
        pricelists = self.env['hotel.frontdesk']._rate_plans()
        pricelist = pricelists.browse(pricelist_id) if pricelist_id else pricelists[:1]
        room_types = self.env['hotel.room.type'].search([])
        rules = self.search([('date_from', '<=', dates[-1]), ('date_to', '>=', dates[0])])
        rows = []
        for room_type in room_types:
            occupancy = room_type._hotel_occupancy(dates)
            cells = []
            for day in dates:
                base = pricelist._get_product_price(room_type.product_id, 1.0, date=day) if pricelist else room_type.list_price
                price = room_type._hotel_quote(
                    Line._hotel_datetime(day, company.hotel_checkin_time),
                    Line._hotel_datetime(day + timedelta(days=1), company.hotel_checkout_time), pricelist)['total']
                day_rules = rules.filtered(lambda rule: rule.room_type_id == room_type and rule.date_from <= day <= rule.date_to)
                cells.append({
                    'date': fields.Date.to_string(day), 'price': price, 'base': base,
                    'occupancy': round(occupancy[day]),
                    'min_stay': max(day_rules.mapped('min_stay'), default=0),
                    'closed_arrival': any(day_rules.mapped('closed_arrival')),
                    'closed_departure': any(day_rules.mapped('closed_departure')),
                })
            rows.append({'id': room_type.id, 'name': room_type.name, 'rooms': room_type.room_count, 'cells': cells})
        house = room_types.browse()._hotel_occupancy(dates)
        return {
            'dates': [fields.Date.to_string(day) for day in dates],
            'house': [round(house[day]) for day in dates],
            'today': fields.Date.to_string(self.env.company._hotel_today()),
            'pricelists': [{'id': plan.id, 'name': plan.name} for plan in pricelists],
            'pricelist_id': pricelist.id,
            'steps': [{'id': step.id, 'name': step.display_name, 'kind': step.kind}
                      for step in pricelist.hotel_rate_step_ids],
            'rows': rows,
            'currency_id': company.currency_id.id,
            'can_edit': self.has_access('write'),
            'plan_view_id': self.env.ref('hotel_base.hotel_rate_plan_view_form').id,
        }

    @api.model
    def set_rate_calendar_rules(self, room_type_ids, date_from, date_to, min_stay=0, closed_arrival=False,
                                closed_departure=False):
        """Make the rules of ``room_type_ids`` from ``date_from`` to ``date_to`` exactly these: rules overlapping the
        range are cut around it, then one rule covers it (none when everything is off)."""
        date_from, date_to = sorted((fields.Date.to_date(date_from), fields.Date.to_date(date_to)))
        day = timedelta(days=1)
        for rule in self.search([
                ('room_type_id', 'in', room_type_ids), ('date_from', '<=', date_to), ('date_to', '>=', date_from)]):
            if rule.date_to > date_to:
                rule.copy({'date_from': date_to + day})
            if rule.date_from < date_from:
                rule.date_to = date_from - day
            else:
                rule.unlink()
        if min_stay > 1 or closed_arrival or closed_departure:
            self.create([{
                'room_type_id': room_type_id, 'date_from': date_from, 'date_to': date_to,
                'min_stay': max(min_stay, 0), 'closed_arrival': closed_arrival, 'closed_departure': closed_departure,
            } for room_type_id in room_type_ids])
        return True
