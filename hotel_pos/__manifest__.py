{
    'name': 'Hotel POS',
    'version': '19.0.1.1.0',
    'category': 'Services/Hotel',
    'summary': 'Charge restaurant, bar and room-service orders to a guest room; requests and room service by QR code',
    'author': 'Botspot Infoware Pvt. Ltd.',
    'license': 'LGPL-3',
    'depends': ['hotel_base', 'pos_restaurant', 'pos_self_order', 'pos_loyalty'],
    'data': [
        'security/ir.model.access.csv',
        'views/pos_views.xml',
        # Inherit views built in hotel_base by the Reservations & billing area.
        'views/hotel_booking_views.xml',
        'report/hotel_bill_templates.xml',
        'report/hotel_room_qr_templates.xml',
        'views/hotel_room_views.xml',
        'views/room_service_templates.xml',
        'views/hotel_activity_views.xml',
    ],
    'demo': [
        'data/hotel_pos_demo.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            ('prepend', 'hotel_pos/static/src/pos_variables.scss'),
            'hotel_base/static/src/scss/hotel_tokens.scss',
            'hotel_pos/static/src/app/**/*',
        ],
        'point_of_sale.customer_display_assets': [
            'hotel_pos/static/src/customer_display/*',
        ],
        # The room's page opened from its QR card (standalone page, no web client).
        'hotel_pos.assets_room_service': [
            'web/static/src/module_loader.js',
            'web/static/src/libs/fontawesome/css/font-awesome.css',
            'hotel_base/static/src/scss/hotel_tokens.scss',
            'hotel_base/static/src/stay/*',
            'hotel_pos/static/src/room_service/*',
        ],
        'web.assets_tests': [
            'hotel_pos/static/tests/tours/**/*',
        ],
    },
    'installable': True,
}
