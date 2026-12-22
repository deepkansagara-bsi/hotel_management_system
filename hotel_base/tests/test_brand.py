import base64
from unittest import skipUnless

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.hotel_base.tests.test_frontdesk import FrontdeskCommon

try:
    import websocket
except ImportError:
    websocket = None

ROLES = ('hotel_base.group_hotel_receptionist', 'hotel_base.group_hotel_manager',
         'base.group_system,hotel_base.group_hotel_manager')


@tagged('post_install', '-at_install')
class TestBrand(TransactionCase):

    def test_menus_complete_per_role_with_own_icons(self):
        """The new frame changes how menus look, never which ones a user has."""
        for index, group in enumerate(ROLES):
            user = new_test_user(self.env, f'brand_{index}', groups=f'base.group_user,{group}')
            Menu = self.env['ir.ui.menu'].with_user(user)
            web = Menu.load_web_menus(False)
            self.assertEqual(set(web) - {'root'}, set(Menu.load_menus(False)) - {False, 'root'})
            apps = [web[app] for app in web['root']['children']]
            self.assertIn('hotel_base.menu_hotel_root', [app['xmlid'] for app in apps])
            for app in apps:
                icon = app['webIconData']
                self.assertTrue(icon.startswith('data:image/svg+xml;base64,'), app['xmlid'])
                self.assertIn(b'#191c58', base64.b64decode(icon.split(',')[1]), "Not the hotel's icon set")

    def test_assistant_and_avatars_follow_the_hotel(self):
        company = self.env.ref('base.main_company')
        company.name = "Harbour House"
        self.assertEqual(self.env.ref('base.partner_root').name, "Harbour House Assistant")
        partner = self.env['res.partner'].create({'name': "Zoya"})
        self.assertIn('<rect fill="#', base64.b64decode(partner.avatar_128).decode())


@tagged('post_install', '-at_install')
class TestBrandWeb(HttpCase, FrontdeskCommon):

    def test_name_and_icons_from_the_company(self):
        self.env.company.name = "Harbour House"
        self.authenticate('admin', 'admin')
        page = self.url_open('/odoo').text
        self.assertIn('<title>Harbour House</title>', page)
        self.assertIn('/hotel_base/static/src/img/lantern.svg', page)
        self.assertIn('content="#0e1440"', page)
        manifest = self.url_open('/web/manifest.webmanifest').json()
        self.assertEqual((manifest['name'], manifest['theme_color']), ("Harbour House", '#0e1440'))
        self.assertTrue(all('hotel_base' in icon['src'] for icon in manifest['icons']))
        self.authenticate(None, None)
        self.assertNotIn('odoo.com', self.url_open('/web/login').text)

    @skipUnless(websocket, "The websocket-client package is needed to run tours")
    def test_shell_tour(self):
        self._book(self.r101, 0, 2)
        self.start_tour('/odoo/front-desk', 'hotel_shell_tour', login='fd_manager')
