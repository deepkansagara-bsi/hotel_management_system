from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """A taxi and the hotel's car are booked under Transport now: their old request types are switched off, and every
    hotel that had them gets the taxi of its own."""
    cr.execute("""
        UPDATE hotel_request_type SET active = FALSE WHERE id IN (
            SELECT res_id FROM ir_model_data WHERE module = 'hotel_base' AND model = 'hotel.request.type'
               AND name IN ('request_type_taxi', 'request_type_airport_car'))""")
    env = api.Environment(cr, SUPERUSER_ID, {})
    taxi = env.ref('hotel_base.activity_taxi', raise_if_not_found=False)
    for company in taxi and env['hotel.room.type'].search([]).company_id - taxi.company_id or ():
        taxi.copy({'company_id': company.id, 'name': taxi.name})
