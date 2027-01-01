{
    'name': 'Hotel Management',
    'version': '19.0.1.3.0',
    'category': 'Services/Hotel',
    'summary': 'Rooms, rates, reservations, front desk, folio and night audit',
    'author': 'Botspot Infoware Pvt. Ltd.',
    'license': 'LGPL-3',
    'depends': ['sale_management', 'account', 'mail', 'portal', 'spreadsheet_dashboard', 'web_tour', 'base_setup', 'base_import', 'iap', 'loyalty', 'sale_loyalty'],
    'data': [
        # core (skeleton)
        'security/hotel_security.xml',
        'security/ir.model.access.csv',
        'views/hotel_menus.xml',
        'views/hotel_brand_templates.xml',
        'views/hotel_brand_views.xml',
        'data/hotel_brand_data.xml',
        # setup & rates
        'views/hotel_room_views.xml',
        'views/hotel_rate_views.xml',
        'views/res_partner_views.xml',
        'views/res_company_views.xml',
        # reservations & billing
        'data/hotel_data.xml',
        'report/hotel_report_templates.xml',
        'report/hotel_reports.xml',
        'report/hotel_owner_report_templates.xml',
        'data/hotel_mail_templates.xml',
        'data/hotel_owner_report_data.xml',
        'wizard/hotel_booking_wizard_views.xml',
        'views/hotel_booking_views.xml',
        'report/hotel_group_templates.xml',
        'views/hotel_group_views.xml',
        # front desk UI & analysis
        'views/hotel_frontdesk_views.xml',
        'views/hotel_shift_views.xml',
        'data/hotel_points_data.xml',
        'views/hotel_points_views.xml',
        'views/hotel_offer_views.xml',
        'data/hotel_offer_data.xml',
        'report/hotel_analysis_views.xml',
        # channel manager (booking sites)
        'data/hotel_channel_data.xml',
        'views/hotel_channel_views.xml',
        'views/hotel_owner_report_views.xml',
        # guest services
        'data/hotel_request_data.xml',
        'views/hotel_request_views.xml',
        'views/hotel_guest_request_templates.xml',
        'views/hotel_lost_item_views.xml',
        'views/hotel_foreign_guest_views.xml',
        'views/hotel_question_views.xml',
        # tables, spa, activities, transport
        'data/hotel_places_data.xml',
        'views/hotel_activity_views.xml',
    ],
    'demo': [
        'data/hotel_demo.xml',
        'data/hotel_channel_demo.xml',
    ],
    'assets': {
        'web._assets_primary_variables': [('prepend', 'hotel_base/static/brand/variables.scss')],
        'web.assets_backend': [
            ('prepend', 'hotel_base/static/brand/backend_variables.scss'),
            'hotel_base/static/src/scss/hotel_tokens.scss',
            'hotel_base/static/src/**/*',
        ],
        'web.assets_backend_lazy': [
            ('prepend', 'hotel_base/static/brand/backend_variables.scss'),
        ],
        'web.report_assets_common': [
            'hotel_base/static/report/hotel_report.scss',
        ],
        'web.assets_tests': [
            'hotel_base/static/tests/tours/**/*',
        ],
    },
    'application': True,
    'installable': True,
}
