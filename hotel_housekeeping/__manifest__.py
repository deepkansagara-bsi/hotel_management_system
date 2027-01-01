{
    'name': 'Hotel Housekeeping',
    'version': '19.0.1.1.0',
    'category': 'Services/Hotel',
    'summary': 'Housekeeping board and phone screen, inspection, maintenance, minibar, laundry, stock and finds',
    'author': 'Botspot Infoware Pvt. Ltd.',
    'license': 'LGPL-3',
    'depends': ['hotel_base', 'maintenance', 'purchase_stock', 'sale_stock'],
    'data': [
        'security/hotel_housekeeping_security.xml',
        'security/ir.model.access.csv',
        'data/hotel_housekeeping_data.xml',
        'views/hotel_housekeeping_task_views.xml',
        'views/maintenance_request_views.xml',
        'views/hotel_room_sale_views.xml',
        'views/hotel_housekeeping_menus.xml',
        'views/hotel_stock_views.xml',
    ],
    'demo': [
        'demo/hotel_room_sale_demo.xml',
        'demo/hotel_housekeeping_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'hotel_housekeeping/static/src/**/*',
        ],
    },
    'installable': True,
}
