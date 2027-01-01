from datetime import timedelta

from odoo import api, fields, models


class ReportHotelNightAudit(models.AbstractModel):
    _name = 'report.hotel_base.report_night_audit'
    _description = 'Night Audit / Day-close Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        self = self.with_context(tz=self.env.company._hotel_tz_name())
        day = (fields.Date.to_date((data or {}).get('audit_date'))
               or self.env.company.hotel_last_audit_date or self.env.company._hotel_today())
        Line = self.env['hotel.booking.line']
        start, end = Line._hotel_datetime(day, 0), Line._hotel_datetime(day + timedelta(days=1), 0)
        hotel = [('company_id', '=', self.env.company.id)]
        bookings = self.env['hotel.booking'].search(hotel + [('check_in', '<', end), ('check_out', '>=', start)])
        stayed = bookings.filtered(lambda b: b.state in ('checked_in', 'checked_out'))
        # closing today or later, a guest who already left early is not in the house any more
        today = self.env.company._hotel_today()
        in_house = stayed.filtered(lambda b: b.check_out >= end and (b.state == 'checked_in' or day < today))
        rooms = self.env['hotel.room'].search_count(hotel)
        return {
            'company': self.env.company,
            'audit_date': day,
            'arrivals': stayed.filtered(lambda b: b.check_in >= start),
            'departures': stayed.filtered(lambda b: b.check_out < end),
            'in_house': in_house,
            'no_shows': bookings.filtered(lambda b: b.state == 'no_show' and b.check_in >= start),
            'occupancy': len(in_house.line_ids.room_id) / rooms * 100 if rooms else 0.0,
            'room_count': rooms,
            # sudo: the day close is complete, also when a colleague prints it
            'shifts': self.env['hotel.shift'].sudo().search(
                hotel + [('opened_on', '<', end), '|', ('closed_on', '=', False), ('closed_on', '>=', start)], order='opened_on'),
            'charges': self.env['sale.order.line'].search(
                hotel + [('order_id.hotel_booking_id', '!=', False), ('hotel_service_date', '=', day)]),
            'payments': self.env['account.payment'].search(
                hotel + ['|', '|', '|', ('hotel_booking_id', '!=', False), ('hotel_group_id', '!=', False),
                         ('hotel_voucher_order_id', '!=', False), ('hotel_reservation_id', '!=', False),
                         ('date', '=', day), ('state', 'in', ('in_process', 'paid'))]),
        }
