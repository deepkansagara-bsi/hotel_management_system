from itertools import combinations

from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelActivity(models.Model):
    """Table bookings take real tables of the restaurant floor."""
    _inherit = 'hotel.activity'

    floor_ids = fields.Many2many(
        'restaurant.floor', string="Table Floors",
        help="Guests are seated at the tables of these floors. Empty: of every floor of the hotel's tills.")

    def _hotel_tables(self):
        """The tables a booking of this activity can get; empty for other kinds, and for a hotel without table plan."""
        activity = self.sudo()
        if activity.kind != 'table':
            return self.env['restaurant.table'].sudo()
        floors = activity.floor_ids or self.env['restaurant.floor'].sudo().search(
            [('pos_config_ids.company_id', '=', activity.company_id.id)])
        return floors.table_ids.filtered('active')

    def _hotel_free_tables(self, start, stop, exclude=None):
        taken = self.env['hotel.reservation'].sudo().search([
            ('company_id', '=', self.sudo().company_id.id), ('state', 'in', ('confirmed', 'done')), ('start', '<', stop),
            ('stop', '>', start), ('id', 'not in', exclude.ids if exclude else [])]).table_ids
        return self._hotel_tables() - taken

    @api.model
    def _hotel_fit(self, tables, people):
        """The smallest table that fits, else the two of one floor that fit best; empty when the party is too large."""
        singles = tables.filtered(lambda table: table.seats >= people)
        if singles:
            return singles.sorted(lambda table: (table.seats, table.table_number))[:1]
        pairs = [(first, second) for first, second in combinations(tables, 2)
                 if first.floor_id == second.floor_id and first.seats + second.seats >= people]
        if not pairs:
            return tables.browse()
        first, second = min(pairs, key=lambda pair: (pair[0].seats + pair[1].seats, pair[0].table_number, pair[1].table_number))
        return first | second

    def _hotel_left(self, start, stop, people, exclude=None):
        """With a table plan: the free tables, when the party fits one or two of them."""
        if not self._hotel_tables():
            return super()._hotel_left(start, stop, people, exclude)
        free = self._hotel_free_tables(start, stop, exclude)
        return len(free) if self._hotel_fit(free, people) else 0

    def _hotel_largest(self):
        tables = self._hotel_tables()
        if not tables:
            return super()._hotel_largest()
        pairs = [first.seats + second.seats for first, second in combinations(tables, 2) if first.floor_id == second.floor_id]
        return min(self.max_people, max([*tables.mapped('seats'), *pairs]))

    def _hotel_lock(self):
        # Outlets may share tables: every table activity of the hotel waits its turn
        tables = self.filtered(lambda activity: activity.kind == 'table')
        if tables:
            self = self | self.sudo().search([('kind', '=', 'table'), ('company_id', 'in', tables.sudo().company_id.ids)])
        return super(HotelActivity, self)._hotel_lock()


class HotelReservation(models.Model):
    _inherit = 'hotel.reservation'

    table_ids = fields.Many2many('restaurant.table', string="Tables", copy=False, readonly=True)

    @api.depends('table_ids')
    def _compute_place(self):
        for reservation in self:
            tables = reservation.sudo().table_ids
            reservation.place = bool(tables) and self.env._("Table %s", " + ".join(str(table.table_number) for table in tables))

    def _hotel_seat(self):
        activity = self.activity_id
        if not activity._hotel_tables():
            self.table_ids = False
            return super()._hotel_seat()
        free = activity._hotel_free_tables(self.start, self.stop, exclude=self)
        # The table already given stays, while it is still free and large enough
        if self.table_ids and not self.table_ids - free and sum(self.table_ids.mapped('seats')) >= self.people:
            return
        chosen = activity._hotel_fit(free, self.people)
        if not chosen:
            raise UserError(self.env._("No free table for %(people)s at %(when)s.", people=self._hotel_party(), when=self._hotel_when()))
        self.table_ids = chosen
