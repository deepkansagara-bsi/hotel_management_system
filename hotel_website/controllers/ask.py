from collections import Counter

from lxml import html

from odoo import fields, http
from odoo.addons.hotel_base.tools.words import meaning
from odoo.http import request

from .main import hotel_values

NEW_PER_VISITOR = 5  # questions without an answer one visitor puts on the manager's list in a day
# The same for one internet address, so that a script that drops the cookie cannot use up the hotel's share of the day.
# Higher, as all guests on the hotel's Wi-Fi have one address. Counted in memory only: nothing about who asked is stored.
NEW_PER_ADDRESS = 20
asked_today = {}  # {day: Counter of (database, hashed address)}


class HotelAsk(http.Controller):

    def _page_answers(self):
        """[(question, answer, link or False)] of /your-stay: the page that shows them stays the only place they are written."""
        page = html.fromstring(str(request.env['ir.qweb']._render('hotel_website.answers', hotel_values())))
        result = []
        for item in page.xpath('//details'):
            paragraph, link = item.find('.//p'), item.find('.//p/a')
            more = False
            if link is not None:
                more = {'url': link.get('href'), 'label': link.text_content().strip()}
                link.drop_tree()
            result.append((item.find('summary').text_content().strip(), " ".join(paragraph.text_content().split()), more))
        return result

    def _collect(self, text):
        today, key = fields.Date.to_string(fields.Date.today()), " ".join(sorted(set(meaning(text))))
        day, asked = request.session.get('hotel_asked') or (today, [])
        asked = asked if day == today else []
        counts = asked_today.get(today)
        if counts is None:
            asked_today.clear()  # yesterday's counts are of no use
            counts = asked_today.setdefault(today, Counter())
        address = (request.db, hash(request.httprequest.remote_addr))
        if key in asked or len(asked) >= NEW_PER_VISITOR or counts[address] >= NEW_PER_ADDRESS:
            return
        counts[address] += 1
        request.session['hotel_asked'] = (today, [*asked, key])
        user = request.env.user
        request.env['hotel.question']._hotel_collect(
            text, 'guest', request.env.company, names=() if user._is_public() else [user.partner_id.name])

    @http.route('/hotel/ask', type='jsonrpc', auth='public', website=True)
    def ask(self, text, quiet=False):
        """{'known', 'text', 'more': {'url', 'label'} or False}. ``quiet``: the page knows what to do if the hotel does not,
        so the question is not noted."""
        text = " ".join(str(text or '').split())[:200]
        answer = request.env['hotel.assistant']._guest_ask(text, self._page_answers())
        if not answer['known'] and not quiet:
            self._collect(text)
        return answer
