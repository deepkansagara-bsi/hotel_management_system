"""The back office carries the hotel's own identity: app icons, avatars, the assistant's name."""
import base64
import re
from hashlib import sha512

from lxml import etree, html
from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import file_open, file_path
from odoo.tools.misc import html_escape

# Menu module (or module of a model) -> icon file in static/img/apps, where the two names differ.
ICON_ALIASES = {'base.menu_management': 'apps', 'base.menu_administration': 'general_settings',
                'base.menu_tests': 'general_settings', 'sale': 'sale_management', 'hotel_housekeeping': 'hotel_base'}
# The sign-up mails' wording; the layouts that carry hotel documents are styled with the reports.
INVITATION_TEMPLATES = ('auth_signup.set_password_email', 'auth_signup.mail_template_data_unregistered_users',
                        'auth_signup.mail_template_user_signup_account_created', 'auth_signup.portal_set_password_email')
INVITATION_WORDING = (
    (r'Never heard of Odoo\?.*?Enjoy Odoo!', 'Welcome aboard.'),
    (r'Welcome to Odoo', 'Welcome'),
    (r' (to connect|connect) (to|on) Odoo', r' \1'),
    (r'Your Odoo domain is', 'Your sign-in address is'),
    (r'http://yourcompany\.odoo\.com', 'https://www.example.com'),
    (r'OdooBot', 'Assistant'),
)
AVATAR_COLOURS = ('#6b2455', '#2c3075', '#a9315a', '#1f6f6b', '#8a5a22', '#4a5578', '#7a3b2e', '#35603a')


def _app_icon(key, module=None):
    name = ICON_ALIASES.get(key) or ICON_ALIASES.get(module) or module or key
    try:
        file_path(f'hotel_base/static/img/apps/{name}.svg')
    except FileNotFoundError:
        name = 'default'
    return f'/hotel_base/static/img/apps/{name}.svg'


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    def load_web_menus(self, debug):
        menus = super().load_web_menus(debug)
        for menu in menus.values():
            if menu['id'] == menu['appID']:
                url = _app_icon(menu['xmlid'], menu['xmlid'].split('.')[0])
                with file_open(url[1:], 'rb') as icon:
                    data = base64.b64encode(icon.read()).decode()
                menu.update(webIconData=f'data:image/svg+xml;base64,{data}', webIconDataMimetype='image/svg+xml')
        return menus


class AvatarMixin(models.AbstractModel):
    _inherit = 'avatar.mixin'

    def _avatar_generate_svg(self):
        name = self[self._avatar_name_field]
        colour = AVATAR_COLOURS[int(sha512(name.encode()).hexdigest()[:4], 16) % len(AVATAR_COLOURS)]
        return base64.b64encode((
            '<?xml version="1.0" encoding="UTF-8" ?>'
            '<svg height="180" width="180" xmlns="http://www.w3.org/2000/svg">'
            f'<rect fill="{colour}" height="180" width="180"/>'
            '<text fill="#ffffff" font-size="96" text-anchor="middle" x="90" y="125" font-family="sans-serif">'
            f'{html_escape(name[0].upper())}</text></svg>'
        ).encode())


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _compute_tour_enabled(self):
        # No onboarding pointers over the hotel's screens.
        self.tour_enabled = False

    def _get_activity_groups(self):
        groups = super()._get_activity_groups()
        for group in groups:
            module = self.env[group['model']]._original_module
            group['icon'] = _app_icon(module, module)
        return groups


class ResCompany(models.Model):
    _inherit = 'res.company'

    def write(self, vals):
        res = super().write(vals)
        if 'name' in vals and self.env.ref('base.main_company') in self:
            self._hotel_brand_assistant()
        return res

    @api.model
    def _hotel_brand_assistant(self):
        """The system's own partner speaks in the hotel's name, and its scripted introduction stays off."""
        with file_open('hotel_base/static/src/img/lantern.svg', 'rb') as lantern:
            image = base64.b64encode(lantern.read())
        self.env.ref('base.partner_root').sudo().write({
            'name': self.env._("%s Assistant", self.env.ref('base.main_company').name),
            'image_1920': image,
        })
        company_name = self.env.ref('base.main_company').name
        for message in self.env['mail.message'].sudo().search(
                [('author_id', '=', self.env.ref('base.partner_root').id), ('body', 'ilike', 'odoo')]):
            body = re.sub(r'\bOdoo\b(?!\.com)', lambda match: str(Markup.escape(company_name)), str(message.body))
            if body != str(message.body):
                message.body = Markup(body)
        users = self.env['res.users'].sudo().with_context(active_test=False).search([])
        users.tour_enabled = False
        if 'odoobot_state' in users._fields:
            users.odoobot_state = 'disabled'
            self.env['ir.default'].sudo().set('res.users', 'odoobot_state', 'disabled')


class MailTemplate(models.Model):
    _inherit = 'mail.template'

    @api.model
    def _hotel_brand_invitations(self):
        """Take the vendor's name and footer out of the invitation mails, keeping anything the hotel rewrote."""
        for xmlid in INVITATION_TEMPLATES:
            template = self.env.ref(xmlid, raise_if_not_found=False)
            if not template:
                continue
            subject, body = template.subject or '', str(template.body_html or '')
            for pattern, text in INVITATION_WORDING:
                subject = re.sub(pattern, text, subject, flags=re.S)
                body = re.sub(pattern, text, body, flags=re.S)
            root = html.fragment_fromstring(body, create_parent='div')
            for row in root.xpath("//tr[normalize-space(.)='Powered by Odoo']"):
                row.getparent().remove(row)
            body = (root.text or '') + ''.join(etree.tostring(child, encoding='unicode', method='html') for child in root)
            template.write({'subject': subject, 'body_html': body})


class IrModuleModule(models.Model):
    _inherit = 'ir.module.module'

    hotel_icon = fields.Char(compute='_compute_hotel_icon')

    def _compute_hotel_icon(self):
        for module in self:
            module.hotel_icon = _app_icon(module.name, module.name)
