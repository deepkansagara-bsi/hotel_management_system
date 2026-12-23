from datetime import timedelta

from odoo import api, fields, models


class ReportHotelNightAudit(models.AbstractModel):
    _name = 'report.hotel_base.report_night_audit'
    _description = 'Night Audit / Day-close Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        day = (fields.Date.to_date((data or {}).get('audit_date'))
               or self.env.company.hotel_last_audit_date or fields.Date.context_today(self))
        Line = self.env['hotel.booking.line']
        start, end = Line._hotel_datetime(day, 0), Line._hotel_datetime(day + timedelta(days=1), 0)
        bookings = self.env['hotel.booking'].search([('check_in', '<', end), ('check_out', '>=', start)])
        stayed = bookings.filtered(lambda b: b.state in ('checked_in', 'checked_out'))
        # closing today or later, a guest who already left early is not in the house any more
        today = fields.Date.context_today(self)
        in_house = stayed.filtered(lambda b: b.check_out >= end and (b.state == 'checked_in' or day < today))
        rooms = self.env['hotel.room'].search_count([])
        return {
            'company': self.env.company,
            'audit_date': day,
            'arrivals': stayed.filtered(lambda b: b.check_in >= start),
            'departures': stayed.filtered(lambda b: b.check_out < end),
            'in_house': in_house,
            'no_shows': bookings.filtered(lambda b: b.state == 'no_show' and b.check_in >= start),
            'occupancy': len(in_house.line_ids.room_id) / rooms * 100 if rooms else 0.0,
            'room_count': rooms,
            'charges': self.env['sale.order.line'].search(
                [('order_id.hotel_booking_id', '!=', False), ('hotel_service_date', '=', day)]),
            'payments': self.env['account.payment'].search(
                [('hotel_booking_id', '!=', False), ('date', '=', day), ('state', 'in', ('in_process', 'paid'))]),
        }
