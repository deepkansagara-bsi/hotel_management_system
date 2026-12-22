from odoo import SUPERUSER_ID, Command, api
from odoo.tools.sql import table_exists


def migrate(cr, version):
    """One contact per name, shared by the stays of the same main guest; guests already in house join the register."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    if table_exists(cr, 'hotel_guest_names_old'):
        cr.execute("SELECT booking_id, guest_names FROM hotel_guest_names_old ORDER BY booking_id")
        known = {}
        for booking_id, names in cr.fetchall():
            booking = env['hotel.booking'].browse(booking_id)
            guests = env['res.partner']
            for name in filter(None, (line.strip() for line in names.splitlines())):
                key = (booking.partner_id.id, name.casefold())
                if key not in known:
                    known[key] = env['res.partner'].create({'name': name, 'company_id': booking.company_id.id})
                guests |= known[key]
            booking.guest_ids = [Command.set(guests.ids)]
        cr.execute("DROP TABLE hotel_guest_names_old")
    for booking in env['hotel.booking'].search([('state', '=', 'checked_in')]):
        booking._hotel_foreign_sync(arrived=booking.check_in)
