from odoo import fields, models
from odoo.tools import SQL

from .hotel_booking import BOOKING_SOURCES, BOOKING_STATES
from .hotel_booking_line import STAY_TYPES


class HotelBookingReport(models.Model):
    """One row per booked night (one row per day-use) for occupancy and revenue analysis."""
    _name = 'hotel.booking.report'
    _description = 'Hotel Booking Analysis'
    _auto = False
    _order = 'date desc'

    date = fields.Date(readonly=True)
    booked_on = fields.Date(readonly=True, help="Day the booking was made.")
    closed_on = fields.Date(readonly=True, help="Day a cancelled or no-show booking was closed.")
    booking_id = fields.Many2one('hotel.booking', readonly=True)
    partner_id = fields.Many2one('res.partner', string="Guest", readonly=True)
    room_type_id = fields.Many2one('hotel.room.type', readonly=True)
    room_id = fields.Many2one('hotel.room', readonly=True)
    floor_id = fields.Many2one('hotel.floor', readonly=True)
    source = fields.Selection(BOOKING_SOURCES, readonly=True)
    pricelist_id = fields.Many2one('product.pricelist', string="Rate Plan", readonly=True)
    state = fields.Selection(BOOKING_STATES, readonly=True)
    stay_type = fields.Selection(STAY_TYPES, readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    room_nights = fields.Integer(readonly=True)
    guests = fields.Integer(string="Guest Nights", readonly=True)
    revenue = fields.Monetary(string="Room Revenue", readonly=True)
    upsell = fields.Monetary(
        string="Extra Sales", readonly=True, help="Better rooms, hours and extras guests added after booking, per night.")

    @property
    def _table_query(self):
        return SQL("""
            SELECT row_number() OVER (ORDER BY line.id, night.day) AS id,
                   night.day::date AS date,
                   (booking.create_date AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(hotel.tz, 'UTC'))::date AS booked_on,
                   CASE WHEN booking.state IN ('cancelled', 'no_show')
                        THEN (COALESCE(booking.closed_on, booking.write_date) AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(hotel.tz, 'UTC'))::date
                   END AS closed_on,
                   line.booking_id, booking.partner_id, line.room_type_id, line.room_id, room.floor_id,
                   booking.source, booking.pricelist_id, booking.state, line.stay_type,
                   booking.company_id, company.currency_id,
                   CASE WHEN line.stay_type = 'night' THEN 1 ELSE 0 END AS room_nights,
                   line.adults + line.children AS guests,
                   COALESCE(line.price_total, 0) / GREATEST(line.nights, 1) AS revenue,
                   COALESCE(booking.hotel_upsell_amount, 0) / COUNT(*) OVER (PARTITION BY booking.id) AS upsell
              FROM hotel_booking_line line
              JOIN hotel_booking booking ON booking.id = line.booking_id
              JOIN res_company company ON company.id = booking.company_id
        CROSS JOIN LATERAL (
                   SELECT COALESCE((SELECT tz FROM res_partner WHERE id = company.partner_id), 'UTC') AS tz) AS hotel
         LEFT JOIN hotel_room room ON room.id = line.room_id
        CROSS JOIN LATERAL generate_series(
                   line.check_in::date::timestamp,
                   GREATEST(line.check_out::date - 1, line.check_in::date)::timestamp,
                   interval '1 day') AS night(day)
             WHERE booking.company_id IN %s
        """, tuple(self.env.companies.ids))
