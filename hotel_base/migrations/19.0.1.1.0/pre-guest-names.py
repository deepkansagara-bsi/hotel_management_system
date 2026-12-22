"""``hotel.booking.guest_names`` (one name per line) becomes ``guest_ids`` (contacts). The old column goes with the
field, so its text is set aside here for the post script."""
from odoo.tools.sql import column_exists


def migrate(cr, version):
    if column_exists(cr, 'hotel_booking', 'guest_names'):
        cr.execute("""
            CREATE TABLE hotel_guest_names_old AS
            SELECT id AS booking_id, guest_names FROM hotel_booking WHERE TRIM(COALESCE(guest_names, '')) != ''
        """)
