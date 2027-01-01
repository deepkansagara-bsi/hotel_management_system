import logging
import re
import time

from odoo import api, fields, models
from odoo.tools import email_normalize
from odoo.tools.misc import hmac

from odoo.addons.auth_totp.models.totp import TOTP, hotp

_logger = logging.getLogger(__name__)
CODE_SECONDS = 3600  # a code in an email works for one to two hours


class ResUsers(models.Model):
    _inherit = 'res.users'

    hotel_confirmed_email = fields.Char(
        string="Confirmed Email", readonly=True, copy=False,
        help="The address this guest has shown to be theirs. After a change of address they confirm the new one.")

    @api.model
    def signup(self, values, token=None):
        """An invitation or a new password comes with a link by email: who uses it has that mailbox."""
        partner = self.env['res.partner']._signup_retrieve_partner(token) if token else self.env['res.partner']
        email = email_normalize(partner.email)
        result = super().signup(values, token)
        partner.user_ids.hotel_confirmed_email = email
        return result

    def reset_password(self, login):
        """The sign-in page answers the same whether or not an account exists, so it cannot be used to find
        out who is a guest: the reason is only logged."""
        try:
            with self.env.cr.savepoint():
                return super().reset_password(login)
        except Exception as error:  # noqa: BLE001 - no account, several accounts, mail server down: same answer
            _logger.info("Password reset for <%s> not sent: %s", login, error)
            return False

    # ------------------------------------------------------------------
    # Guests confirm their email address before they book
    # ------------------------------------------------------------------
    def _hotel_must_confirm_email(self):
        """Only once the hotel has an outgoing mail server (Settings): without one no code can reach the guest."""
        user = self.sudo()
        email = email_normalize(user.email)
        return bool(user.share and email and email != user.hotel_confirmed_email and self.env['ir.mail_server'].sudo().search_count(
            [('owner_user_id', '=', False)], limit=1))

    def _hotel_email_code_key(self):
        return hmac(self.env(su=True), 'hotel_website-confirm-email', (self.id, email_normalize(self.email))).encode()

    def _hotel_send_email_code(self):
        """Email the code to the guest. False when the mail server did not take it: the reason is in the list of emails."""
        self._totp_rate_limit('send_email')
        user = self.sudo()
        code = str(hotp(user._hotel_email_code_key(), int(time.time() / CODE_SECONDS))).zfill(6)
        mail = self.env['mail.mail'].sudo().browse(
            self.env.ref('hotel_website.mail_template_hotel_email_code').sudo().with_context(hotel_code=code).send_mail(
                user.id, force_send=True, email_layout_xmlid='hotel_base.mail_layout_hotel'))
        return not mail.exists() or mail.state == 'sent'  # a sent one is deleted

    def _hotel_confirm_email(self, code):
        self._totp_rate_limit('code_check')
        user, digits = self.sudo(), re.sub(r'\D', '', code)
        if len(digits) != 6 or TOTP(user._hotel_email_code_key()).match(int(digits), window=CODE_SECONDS, timestep=CODE_SECONDS) is None:
            return False
        user.hotel_confirmed_email = email_normalize(user.email)
        self._totp_rate_limit_purge('code_check')
        self._totp_rate_limit_purge('send_email')
        return True
