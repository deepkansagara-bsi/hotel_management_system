import logging

from odoo import models

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = 'res.users'

    def reset_password(self, login):
        """The sign-in page answers the same whether or not an account exists, so it cannot be used to find
        out who is a guest: the reason is only logged."""
        try:
            with self.env.cr.savepoint():
                return super().reset_password(login)
        except Exception as error:  # noqa: BLE001 - no account, several accounts, mail server down: same answer
            _logger.info("Password reset for <%s> not sent: %s", login, error)
            return False
