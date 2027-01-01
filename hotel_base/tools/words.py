"""How "Ask the hotel" reads a question, without any outside service: words, plurals, typing mistakes, other words for the
same thing, and the days that are meant. static/src/js/concierge.js of hotel_website finds names on its page the same way."""
import re
import unicodedata
from datetime import date, timedelta

FILLERS = frozenset(
    "a an the is are am was be do doe did can could would will i im me my we us our you your it its of to at on in for and or "
    "please show see want like need give have has there thi that some any what which how when where who with take go let "
    "bring make tell about much many long one".split())
# Another word for the same thing: the word on the right is the one the topics know
SAME_AS = {
    'arriving': 'arrival', 'arrive': 'arrival', 'coming': 'arrival', 'departing': 'departure', 'depart': 'departure',
    'leaving': 'departure', 'leave': 'departure', 'owing': 'owe', 'owed': 'owe', 'unpaid': 'owe', 'outstanding': 'owe',
    'vacant': 'free', 'empty': 'free', 'available': 'free', 'vacancy': 'free', 'unclean': 'dirty', 'income': 'revenue',
    'turnover': 'revenue', 'earning': 'revenue', 'earn': 'revenue', 'earned': 'revenue', 'cancelled': 'cancellation',
    'canceled': 'cancellation', 'cancel': 'cancellation', 'occupied': 'occupancy', 'full': 'occupancy', 'wifi': 'wi fi', 'charge': 'price',
    'activitie': 'activity', 'supplie': 'supply', 'tommorow': 'tomorrow', 'tommorrow': 'tomorrow',
}
MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
PERIOD_WORDS = ('today', 'tonight', 'yesterday', 'tomorrow', 'week', 'weekend', 'month', 'day', 'last', 'next', 'thi', *MONTHS, *WEEKDAYS)


def words(text):
    """The words of ``text``: small letters, no accents, one and many alike."""
    plain = ''.join(char for char in unicodedata.normalize('NFD', text or '') if not unicodedata.combining(char))
    return [word[:-1] if len(word) > 3 and word.endswith('s') and not word.endswith('ss') else word
            for word in re.findall(r'[^\W_]+', plain.lower())]


def meaning(text):
    return [word for word in words(text) if word not in FILLERS]


def same(a, b):
    """The same word, also when it is cut short, misheard by a letter or mistyped."""
    if a == b or (min(len(a), len(b)) > 4 and (a.startswith(b) or b.startswith(a))):
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    start = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    x, y = a[start:], b[start:]
    return x[1:] == y or x == y[1:] or x[1:] == y[1:] or (len(x) > 1 and len(y) > 1 and x[:2] == y[1::-1] and x[2:] == y[2:])


def understood(text, vocabulary):
    """The words of ``text`` as the topics know them: synonyms replaced, typing mistakes in words of ``vocabulary`` mended."""
    # a mistyped "arriving" is mended too, and then read as "arrival"
    known_words = sorted(vocabulary | {other for other, word in SAME_AS.items() if word in vocabulary})
    result = []
    for word in words(text):
        word = SAME_AS.get(word, word)
        if word not in vocabulary and word not in FILLERS:
            word = next((known for known in known_words if same(word, known)), word)
            word = SAME_AS.get(word, word)
        result += word.split()
    return result


def hits(asked, name):
    return sum(1 for word in name if any(same(word, other) for other in asked))


def closest(asked, items, meant=None):
    """(score, item) of the question and answer that fits ``asked`` (meaning words) best; items are (question, answer, value).
    ``meant``: words that stand for others, {asked: 'words'}. A score of 0.5 or more is an answer."""
    also = [*asked, *(word for key, others in (meant or {}).items() if any(same(key, said) for said in asked) for word in others.split())]
    best = (0.0, None)
    for question, answer, value in items:
        score = asked and (hits(also, meaning(question)) + hits(asked, meaning(answer)) * 0.4) / max(len(asked), 1.5)
        if score and score > best[0]:
            best = (score, value)
    return best


def _number_of(word, names):
    return next((index for index, name in enumerate(names) if word in (name, name[:3])), None)


def period(text, said, today, weekend):
    """The days meant by a question, as (first, last) or None. ``said``: its words as ``understood``; ``weekend``: the ISO
    weekdays of the hotel's weekend nights."""
    pairs = set(zip(said, said[1:]))
    monday = today - timedelta(days=today.weekday())

    def month(year, number):
        return date(year, number, 1), date(year + number // 12, number % 12 + 1, 1) - timedelta(days=1)

    if iso := re.search(r'\b(\d{4})-(\d\d?)-(\d\d?)\b', text):
        try:
            day = date(*map(int, iso.groups()))
        except ValueError:
            return None
        return day, day
    if span := re.search(r'\b(last|past|next)\s+(\d{1,3})\s+(day|night)', text.lower()):
        length = timedelta(days=max(int(span[2]), 1) - 1)
        return (today, today + length) if span[1] == 'next' else (today - length, today)
    for index, word in enumerate(said):
        number = _number_of(word, MONTHS)
        if number is None:
            continue
        beside = [other for other in (said[index - 1:index] + said[index + 1:index + 2]) if re.fullmatch(r'\d{1,2}(st|nd|rd|th)?', other)]
        year = next((int(other) for other in said if re.fullmatch(r'20\d\d', other)), None)
        if beside:
            try:
                day = date(year or today.year, number + 1, int(re.match(r'\d+', beside[0])[0]))
                if not year and abs((day - today).days) > 182:  # the one nearest to today
                    day = day.replace(year=day.year + (1 if day < today else -1))
            except ValueError:
                return None
            return day, day
        if word != 'may' or ('in', 'may') in pairs:
            return month(year or today.year - (number + 1 > today.month), number + 1)
    for word, offset in (('yesterday', -1), ('tomorrow', 1), ('today', 0), ('tonight', 0)):
        if word in said:
            day = today + timedelta(days=offset)
            return day, day

    def step(index):
        """-1, 0 or 1 by the word before: "this week against last week" is about this week."""
        return {'last': -1, 'next': 1}.get(said[index - 1] if index else '', 0)

    for index, word in enumerate(said):
        if word == 'weekend':
            first = monday + timedelta(weeks=step(index), days=min(weekend) - 1)
            return first, first + timedelta(days=len(weekend) - 1)
        if word == 'week':
            first = monday + timedelta(weeks=step(index))
            return first, first + timedelta(days=6)
        if word == 'month':
            number = today.month - 1 + step(index)
            return month(today.year + number // 12, number % 12 + 1)
        if word in WEEKDAYS:
            ahead = (WEEKDAYS.index(word) - today.weekday()) % 7
            day = today + timedelta(days=ahead - 7 if step(index) < 0 else ahead)
            return day, day
    return None
