import math
from datetime import datetime, time, timedelta

from odoo import api, fields, models

from .hotel_booking_line import BLOCKING_STATES

# Day-use slab hours and their default price, as a share of the room-night price.
DAYUSE_SLABS = {3: 0.4, 6: 0.6, 12: 0.8}
DAYUSE_EXTRA_HOUR = 0.1


def _slab_hours(product):
    return sum(product.product_template_attribute_value_ids.product_attribute_value_id.mapped('hotel_duration_hours'))


class HotelRoomType(models.Model):
    _name = 'hotel.room.type'
    _description = 'Room Type'
    _inherit = ['image.mixin']
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    product_id = fields.Many2one(
        'product.product', string="Room Night Product", domain=[('hotel_product_type', '=', 'room_night')],
        help="Product used to price and invoice one night in this room type. Created automatically if left empty.")
    list_price = fields.Float(
        related='product_id.list_price', readonly=False, string="Night Price",
        help="Rack price of one night. Rate plans adjust it by season, weekday or weekend.")
    dayuse_product_tmpl_id = fields.Many2one(
        'product.template', string="Day-use Product", domain=[('hotel_product_type', '=', 'day_use')],
        help="Product whose 'Duration' variants are the hourly slabs (plus an 'Extra hour' variant).")
    dayuse_variant_ids = fields.One2many(related='dayuse_product_tmpl_id.product_variant_ids', string="Day-use Slabs")
    base_adults = fields.Integer(default=2)
    max_adults = fields.Integer(default=2)
    max_children = fields.Integer(default=1)
    bed_type = fields.Selection([
        ('single', 'Single'), ('double', 'Double'), ('queen', 'Queen'), ('king', 'King'), ('twin', 'Twin'),
    ], default='double')
    size_sqm = fields.Float(string="Size (m²)")
    amenity_ids = fields.Many2many('hotel.amenity', string="Amenities")
    description = fields.Html(translate=True)
    cleaning_buffer_minutes = fields.Integer(
        default=30, help="Gap kept free after a stay before the room can be sold again.")
    room_ids = fields.One2many('hotel.room', 'room_type_id')
    room_count = fields.Integer(compute='_compute_room_count')

    @api.depends('room_ids')
    def _compute_room_count(self):
        for room_type in self:
            room_type.room_count = len(room_type.room_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('product_id'):
                vals['product_id'] = self.env['product.product'].create({
                    'name': self.env._("%(type)s - Room Night", type=vals['name']),
                    'type': 'service',
                    'hotel_product_type': 'room_night',
                    'hotel_charge_per': 'night',
                }).id
        return super().create(vals_list)

    @api.model
    def _hotel_duration_attribute(self):
        """The day-use 'Duration' attribute (one value per slab plus 'Extra hour'), created on first use."""
        Attribute = self.env['product.attribute']
        return Attribute.search([('value_ids.hotel_duration_hours', '>', 0)], limit=1) or Attribute.create({
            'name': self.env._("Duration"),
            'display_type': 'pills',
            'value_ids': [
                fields.Command.create({'name': self.env._("%(hours)s hours", hours=hours), 'hotel_duration_hours': hours})
                for hours in DAYUSE_SLABS
            ] + [fields.Command.create({'name': self.env._("Extra hour"), 'hotel_is_extra_hour': True})],
        })

    def action_setup_dayuse(self):
        """Create the day-use product with one variant per duration slab plus an 'Extra hour' variant."""
        attribute = self._hotel_duration_attribute()
        for room_type in self.filtered(lambda rt: not rt.dayuse_product_tmpl_id):
            template = self.env['product.template'].create({
                'name': self.env._("%(type)s - Day Use", type=room_type.name),
                'type': 'service',
                'hotel_product_type': 'day_use',
                'taxes_id': room_type.product_id.taxes_id.ids,
                'list_price': 0.0,
                'attribute_line_ids': [fields.Command.create({
                    'attribute_id': attribute.id, 'value_ids': [fields.Command.set(attribute.value_ids.ids)],
                })],
            })
            for ptav in template.attribute_line_ids.product_template_value_ids:
                value = ptav.product_attribute_value_id
                ratio = DAYUSE_EXTRA_HOUR if value.hotel_is_extra_hour else DAYUSE_SLABS.get(value.hotel_duration_hours, 0.0)
                ptav.price_extra = room_type.currency_id.round(room_type.list_price * ratio)
            room_type.dayuse_product_tmpl_id = template

    def action_open_dayuse_prices(self):
        self.ensure_one()
        action = self.dayuse_product_tmpl_id.attribute_line_ids[:1].action_open_attribute_values()
        action['name'] = self.env._("Day-use Slab Prices")
        return action

    def _hotel_dayuse_slabs(self):
        """Return (duration slabs sorted by length, extra-hour variant) of the day-use product."""
        variants = self.dayuse_product_tmpl_id.product_variant_ids
        extra_hour = variants.filtered(
            lambda p: any(p.product_template_attribute_value_ids.product_attribute_value_id.mapped('hotel_is_extra_hour')))
        return (variants - extra_hour).sorted(_slab_hours), extra_hour[:1]

    def _get_availability(self, start, end, exclude_line_ids=None):
        """Return {room_type_id: free room count} for the period [start, end)."""
        Room = self.env['hotel.room']
        busy_room_ids = Room._get_busy_room_ids(start, end, exclude_line_ids)
        unassigned = self.env['hotel.booking.line']._search_overlapping(start, end, exclude_line_ids).filtered(
            lambda line: not line.room_id)
        result = {}
        for room_type in self:
            rooms = room_type.room_ids.filtered(lambda room: room.id not in busy_room_ids)
            result[room_type.id] = len(rooms) - len(unassigned.filtered(lambda line: line.room_type_id == room_type))
        return result

    def _hotel_occupancy(self, days, exclude_line_ids=None):
        """{day: share (%) of the rooms of these room types (all when empty) booked for the night of ``day``}."""
        room_types = self or self.search([('company_id', '=', self.env.company.id)])
        rooms = len(room_types.room_ids)
        lines = self.env['hotel.booking.line'].search([
            ('state', 'in', BLOCKING_STATES), ('stay_type', '=', 'night'), ('room_type_id', 'in', room_types.ids),
            ('id', 'not in', exclude_line_ids or []),
            ('check_in', '<', datetime.combine(max(days) + timedelta(days=1), time())),
            ('check_out', '>', datetime.combine(min(days), time())),
        ])
        return {day: 100.0 * len(lines.filtered(
            lambda line: line.check_in.date() <= day < line.check_out.date())) / rooms if rooms else 0.0 for day in days}

    def _hotel_quote(self, start, end, pricelist=None, stay_type='night', dayuse_product=None, exclude_line_ids=None):
        """Price of one room of this type for [start, end), before taxes.

        Returns {'total': float, 'nights': [(date, price), ...]}. Night stays are priced night by night
        (a night is identified by its date) so seasonal and weekday/weekend pricelist rules apply, then the rate
        plan's demand steps (occupancy of the night, days before arrival). ``exclude_line_ids``: booked rooms that do
        not count in the occupancy (the stay being priced). Day use is priced as the slab (by default the shortest
        one covering the stay) plus each started hour beyond it at the 'Extra hour' variant price.
        """
        self.ensure_one()

        def price(product, date):
            return pricelist._get_product_price(product, 1.0, date=date) if pricelist else product.lst_price

        if stay_type == 'day_use':
            hours = (end - start).total_seconds() / 3600
            slabs, extra_hour = self._hotel_dayuse_slabs()
            product = dayuse_product or next((slab for slab in slabs if _slab_hours(slab) >= hours), slabs[-1:])
            total = price(product, start)
            extra_hours = math.ceil(round(hours - _slab_hours(product), 2))
            if extra_hour and extra_hours > 0:
                total += extra_hours * price(extra_hour, start)
            return {'total': total, 'nights': [(start.date(), total)]}
        days = [start.date() + timedelta(days=offset) for offset in range((end.date() - start.date()).days)]
        lead_days = (fields.Datetime.context_timestamp(self, start).date() - fields.Date.context_today(self)).days
        occupancy = {}

        def booked(room_type, day):
            if room_type not in occupancy:
                occupancy[room_type] = room_type._hotel_occupancy(days, exclude_line_ids)
            return occupancy[room_type][day]
        nights = []
        for day in days:
            night_price = price(self.product_id, day)
            if steps := pricelist and pricelist._hotel_demand_steps(
                    self, lead_days, lambda room_type, day=day: booked(room_type or self.browse(), day)):
                night_price = self.currency_id.round(night_price * steps._hotel_factor())
            nights.append((day, night_price))
        return {'total': sum(night_price for _day, night_price in nights), 'nights': nights}
