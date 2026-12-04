"""Check what the AI says before it reaches the screen.

Rule for every AI feature: a claim is shown as fact only when it was checked, against the official page it cites
or against the app's own live data, with that source beside it. Anything that cannot be checked is marked
'unchecked' (the page shows a warning sign) and never presented as fact. Predictions are 'estimate': they cannot
be checked until the number is released, and the accuracy tracker grades them afterwards.

Two checks:
- quotes: a verbatim excerpt must appear in the cited document (normalise, quote_found, closest);
- numbers: every number in a sentence must match a number in the data the AI was given, allowing for the rounding
  and unit changes (fraction to percent, percent points to basis points, units to thousands) it may apply.
A sentence with no number and no checkable source is interpretation, so it is unchecked.
"""
from fractions import Fraction
import math
import re
import unicodedata

CHECKED, UNCHECKED, ESTIMATE = 'checked', 'unchecked', 'estimate'


def normalise(text):
    text = unicodedata.normalize('NFKC', text or '').lower()
    text = text.translate(str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '–': '-', '—': '-', ' ': ' '}))
    return re.sub(r'\s+', ' ', text).strip(' .,;:"\'')


def quote_found(quote, normalised_text):
    """True when every part of the quote (split at ellipses) is in the document and together they are 5+ words."""
    parts = [normalise(p) for p in re.split(r'\s*(?:\.\.\.|…)\s*', quote or '')]
    parts = [p for p in parts if p]
    return bool(parts) and sum(len(p.split()) for p in parts) >= 5 and all(p in normalised_text for p in parts)


def closest(quote, text):
    """The sentence of the document that shares the most words with a quote that was not found, if it shares most of them."""
    want = set(normalise(quote).split())
    if len(want) < 5:
        return None
    best, score = None, 0.0
    for sentence in re.split(r'(?<=[.!?])\s+|\n', text or ''):
        have = set(normalise(sentence).split())
        overlap = len(want & have) / len(want)
        if overlap > score:
            best, score = sentence.strip(), overlap
    return best[:700] if best and score >= 0.6 else None


# --- numbers -------------------------------------------------------------------------------------------------

_UNIT = r'(?:\s?(?:%|percent(?:age points?)?|pp|bps?|basis points?|[kKmMbB]\b|bn\b|mn\b|million|billion|thousand|trillion))?'
_NUMBER = re.compile(r'(?<![\w.\-/])(?P<sign>[+\-−]?)\$?(?:(?P<whole>\d+)-(?P<fnum>\d)/(?P<fden>\d)|(?P<frac>\d)/(?P<fden2>\d)\b|(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?))(?P<unit>' + _UNIT + ')')
_SKIP = [re.compile(p) for p in (
    r'\b\d{4}-\d{2}-\d{2}(?:[T ][\d:.+Z\-]*)?',       # ISO dates and timestamps
    r'\b\d{1,2}:\d{2}(?::\d{2})?\b',                    # clock times
    r'\[\d+(?:\s*,\s*\d+)*\]',                          # citation markers like [3] or [2, 4]
    r'\b(?:Q[1-4]|H[12])\b',                            # quarters and halves
    r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b',   # 'Dec 4'
    r'\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\b',      # '4 Dec'
    r'\b(?:\d+(?:st|nd|rd|th))\b',                      # ordinals
    r'\b\d+-(?:month|year|week|day|hour|minute)s?\b',   # '3-month annualised', '10-year'
    r'\b\d+[ -]?(?:[mhdwy])\b(?!\w)',                   # '60m', '4h', '1d' windows
)]


def numbers_in(text):
    """[(raw, value)] for each number that states a quantity. Years, dates, times, citation markers, ordinals,
    period lengths and bare counts up to 12 are not claims to check."""
    masked = text or ''
    for pattern in _SKIP:
        masked = pattern.sub(lambda m: ' ' * len(m.group(0)), masked)
    out = []
    for m in _NUMBER.finditer(masked):
        unit = (m.group('unit') or '').strip().lower()
        if m.group('whole'):
            value = int(m.group('whole')) + Fraction(int(m.group('fnum')), int(m.group('fden')))
        elif m.group('frac'):
            value = Fraction(int(m.group('frac')), int(m.group('fden2')))
        else:
            raw = m.group('num').replace(',', '')
            if not unit and '.' not in raw and (1900 <= int(raw) <= 2100 or int(raw) <= 12):
                continue
            value = float(raw)
        value = float(value)
        if m.group('sign') in ('-', '−'):
            value = -value
        out.append((m.group(0).strip(), value))
    return out


def pool(*sources):
    """Every number in the data given to the AI: numeric values anywhere in nested JSON, and numbers in its strings."""
    found = []

    def walk(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            if math.isfinite(x):
                found.append(float(x))
        elif isinstance(x, str):
            found.extend(v for _, v in numbers_in(x))
            found.extend(float(n) for n in re.findall(r'(?<![\d.])\d+(?:\.\d+)?', x) if len(n) <= 12)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple, set)):
            for v in x:
                walk(v)
    for s in sources:
        walk(s)
    return sorted({round(abs(v), 6) for v in found})


def _decimals(raw):
    digits = re.search(r'\d+(?:\.(\d+))?', raw.replace(',', ''))
    return len(digits.group(1)) if digits and digits.group(1) else 0


def number_found(raw, value, numbers):
    """True when value (as written, raw) matches a number in the pool after rounding to the decimals it shows,
    or after a common unit change: x100 (fraction to percent, points to bp), /100, x1000 or /1000."""
    target = abs(value)
    places = 2 if '/' in raw else _decimals(raw)
    # A whole number may round its source only slightly (2%): '4%' does not confirm 4.25, '218K' does confirm 218.4K.
    tolerance = min(0.5, max(0.02 * target, 0.05)) if places == 0 else 10 ** -places / 2
    for p in numbers:
        for candidate in (p, p * 100, p / 100, p * 1000, p / 1000):
            if abs(candidate - target) <= tolerance + 1e-9:
                return True
    return False


# --- sentences -------------------------------------------------------------------------------------------------

_ABBREV = re.compile(r'(?:\b[A-Z]|\b(?:vs|e\.g|i\.e|U\.S|U\.K|Mr|Mrs|Ms|Dr|No|approx|est|Inc|Corp|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec))\.$')


def sentences(text):
    """Sentences and bullet lines with Markdown bullets and bold removed; a short line ending in ':' is a label."""
    out = []
    for line in (text or '').splitlines():
        line = re.sub(r'^\s*(?:[-*•]|\d+[.)])\s+', '', line).replace('**', '').strip()
        line = re.sub(r'^#{1,6}\s*', '', line)
        if not line:
            continue
        if line.endswith(':') and len(line.split()) <= 8:
            out.append({'text': line, 'label': True})
            continue
        pieces = re.split(r'(?<=[.!?])\s+(?=[A-Z0-9"“(\[])', line)
        merged = []
        for piece in pieces:
            if merged and _ABBREV.search(merged[-1]):
                merged[-1] += ' ' + piece
            else:
                merged.append(piece)
        out.extend({'text': p.strip()} for p in merged if p.strip())
    return out


def check_sentence(text, numbers, source='the data given to the AI', cites=None):
    """{text, status, why}: checked only when every number in it is in the data, unchecked otherwise."""
    found = numbers_in(text)
    missing = [raw for raw, v in found if not number_found(raw, v, numbers)]
    cited = [int(n) for group in re.findall(r'\[(\d+(?:\s*,\s*\d+)*)\]', text) for n in re.split(r'\s*,\s*', group)]
    bad_cites = [n for n in cited if cites is not None and n not in cites]
    if missing:
        return {'text': text, 'status': UNCHECKED, 'why': f"{', '.join(missing[:4])} {'is' if len(missing) == 1 else 'are'} not in {source}."}
    if bad_cites:
        return {'text': text, 'status': UNCHECKED, 'why': f"Cites input {', '.join(f'[{n}]' for n in bad_cites)}, which does not exist."}
    if found:
        return {'text': text, 'status': CHECKED, 'why': f"Every number matches {source}."}
    return {'text': text, 'status': UNCHECKED, 'why': 'Interpretation: there is no number or quote in it to check against a source.'}


def check_text(text, data, source='the data given to the AI', cites=None):
    """Split AI text into claims and check each. data: anything pool() accepts; cites: valid [n] numbers, if any."""
    numbers = pool(data)
    claims = []
    for s in sentences(text):
        claims.append({'text': s['text'], 'status': 'label', 'why': ''} if s.get('label') else check_sentence(s['text'], numbers, source, cites))
    return summarise(claims)


def summarise(claims):
    counted = [c for c in claims if c['status'] != 'label']
    return {'claims': claims, 'checked': sum(c['status'] == CHECKED for c in counted),
            'unchecked': sum(c['status'] == UNCHECKED for c in counted), 'estimates': sum(c['status'] == ESTIMATE for c in counted),
            'total': len(counted)}


def estimate(text, why='A prediction: it cannot be checked until the number is released. The accuracy tracker grades it afterwards.'):
    return {'text': text, 'status': ESTIMATE, 'why': why}


def opinion(text, why="The model's view of likely market impact. It cannot be checked against a source."):
    return summarise([{'text': text, 'status': UNCHECKED, 'why': why}])
