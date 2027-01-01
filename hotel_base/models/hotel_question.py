import re

from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.tools import SQL, clean_context, mute_logger

from ..tools.words import FILLERS, closest, meaning, words

NEW_A_DAY = 100  # new questions a hotel collects in a day: nobody can fill the list
PERSONAL = (  # e-mail and web addresses, phone and other long numbers, booking references, "my name is …", room numbers
    r'\S+@\S+', r'(https?://|www\.)\S+', r'\+?\d[\d\s().-]{5,}\d', r'\b\d{4,}\b', r'\b(?=\w*\d{3})(?=\w*[A-Za-z])\w+\b',
    r'(?i:\bmy name is|\bi am|\bthis is|\bmrs?\b\.?|\bms\b\.?)\s+[A-Z][\w\'-]*(\s+[A-Z][\w\'-]*)?', r'(?i)(?<=\broom)\s+\d+',
)


def _key(text):
    return " ".join(sorted(set(meaning(text)))) or " ".join(words(text))


class HotelQuestion(models.Model):
    """What "Ask the hotel" could not answer, without who asked. A manager writes the answer once; from then on it is known."""
    _name = 'hotel.question'
    _description = 'Question to the Hotel'
    _order = 'answered, count desc, id desc'

    name = fields.Char(string="Question", required=True)
    key = fields.Char(compute='_compute_key', store=True, precompute=True, help="The words that count, to know the same question again.")
    answer = fields.Text(help="Write it once; Ask the hotel says it from then on.")
    answered = fields.Boolean(compute='_compute_answered', store=True)
    for_guests = fields.Boolean(string="Tell Guests", default=True)
    for_staff = fields.Boolean(string="Tell Staff", default=True)
    asked_by = fields.Selection([('guest', 'A Guest'), ('staff', 'The Staff')], string="First Asked By", readonly=True)
    count = fields.Integer(string="Times Asked", readonly=True)
    last_asked = fields.Datetime(readonly=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)

    _same_question = models.UniqueIndex("(company_id, key)", "This question is on the list already (see also the archived ones).")

    @api.depends('name')
    def _compute_key(self):
        for question in self:
            question.key = _key(question.name)

    @api.depends('answer')
    def _compute_answered(self):
        for question in self:
            question.answered = bool((question.answer or '').strip())

    @api.model
    def _hotel_known(self, text, audience, company, least=0.6):
        """The written answer for ``audience`` ('guests' or 'staff') that fits ``text``, or an empty recordset."""
        found = self.search([('company_id', '=', company.id), ('answered', '=', True), (f'for_{audience}', '=', True)])
        score, question = closest(meaning(text), [(item.name, '', item) for item in found])
        return question if score >= least else self.browse()

    @api.model
    def _hotel_anonymous(self, text, names=()):
        """``text`` without anything that says who asked or about whom. ``names``: words to leave out in any case."""
        for pattern in PERSONAL:
            text = re.sub(pattern, ' ', text)
        secret = {word for name in names for word in words(name)}
        candidates = {word for word in re.findall(r'[^\W\d_]{3,}', text) if not set(words(word)) <= FILLERS}
        if candidates:
            # sudo: only to leave out the names of guests, nothing of them is returned
            guests = self.env['res.partner'].sudo().search(
                [('hotel_booking_ids', '!=', False), *(['|'] * (len(candidates) - 1)),
                 *(('name', 'ilike', word) for word in candidates)])
            secret |= {word for name in guests.mapped('name') for word in words(name)} - FILLERS
        text = re.sub(r'[^\W_]+', lambda found: ' ' if set(words(found[0])) & secret else found[0], text)
        return " ".join(text.split())[:200].strip(' ,.;:-')

    @api.model
    def _hotel_collect(self, text, asked_by, company, names=()):
        """Count a question nobody could answer, or add it. sudo: the visitor who asked has no right on the list."""
        text = self._hotel_anonymous(text, names)
        if not any(len(word) > 2 for word in meaning(text)):
            return
        questions = self.sudo().with_context(clean_context(self.env.context), active_test=False)
        known = questions.search([('company_id', '=', company.id), ('key', '=', _key(text))])
        now = fields.Datetime.now()
        if not known:
            today = now.replace(hour=0, minute=0, second=0)
            if questions.search_count([('company_id', '=', company.id), ('create_date', '>=', today)]) >= NEW_A_DAY:
                return
            try:
                with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                    questions.create({
                        'name': text, 'company_id': company.id, 'asked_by': asked_by, 'count': 1, 'last_asked': now,
                        # what the staff asked among themselves is not told to guests until a manager says so
                        'for_guests': asked_by == 'guest'})
                return
            except UniqueViolation:  # asked twice at the same second
                known = questions.search([('company_id', '=', company.id), ('key', '=', _key(text))])
        known.flush_recordset()
        # counted in the database: two askers at once are two
        self.env.cr.execute(SQL("UPDATE hotel_question SET count = count + 1, last_asked = %s WHERE id IN %s", now, tuple(known.ids)))
        known.invalidate_recordset(['count', 'last_asked'])
