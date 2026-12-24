"""Lightweight "search by function/class, not just name" support.

No runtime AI call — just a hand-maintained synonym map so a query like "display" or
"motor driver" surfaces parts whose name doesn't literally contain that word but whose
category/description does (e.g. "1.8 inch spi tft module" for "display").

Also bridges fractions and decimals, so "3/4" finds "0.75" and "1.25" finds "1-1/4".
"""

import re
from fractions import Fraction

from django.db.models import Q

KEYWORD_SYNONYMS = {
    "display": ["display", "oled", "tft", "lcd", "screen", "e-ink", "eink", "epaper"],
    "screen": ["display", "oled", "tft", "lcd", "screen"],
    "relay": ["relay", "switch"],
    "motor": ["motor", "servo", "stepper"],
    "motor driver": ["motor driver", "h-bridge", "hbridge", "l298", "l293", "bts7960", "stepper driver", "driver"],
    "driver": ["driver", "h-bridge", "controller"],
    "wifi": ["wifi", "esp32", "esp8266", "wireless", "nodemcu", "wemos"],
    "bluetooth": ["bluetooth", "ble", "bluefruit", "nrf51", "nrf52"],
    "gps": ["gps", "gnss"],
    "camera": ["camera", "cam", "lens"],
    "sensor": [
        "sensor", "accelerometer", "gyroscope", "temperature", "humidity", "pressure",
        "proximity", "touch", "imu", "magnetometer", "compass",
    ],
    "audio": ["audio", "speaker", "microphone", "mic", "amp", "amplifier", "sound", "voice", "bonnet"],
    "power": ["power", "battery", "charger", "regulator", "boost", "buck", "psu", "power supply"],
    "battery": ["battery", "liion", "li-ion", "lipo", "li-po", "cell"],
    "case": ["case", "enclosure", "housing"],
    "enclosure": ["case", "enclosure", "housing"],
    "cable": ["cable", "wire", "cord", "lead"],
    "connector": ["connector", "header", "terminal", "plug", "jack"],
    "led": ["led", "neopixel", "light", "lighting"],
    "microcontroller": ["microcontroller", "board", "mcu", "dev board", "development board"],
    "raspberry pi": ["raspberry pi", "raspi", "pi zero", "pi 4", "pi 400"],
    "pi": ["raspberry pi", "raspi", "pi zero"],
    "arduino": ["arduino"],
    "3d printing": ["3d print", "filament", "nozzle", "extruder", "print bed"],
    "filament": ["filament", "3d print"],
    "tool": ["tool", "screwdriver", "wrench", "drill", "pliers", "hammer"],
    "rfid": ["rfid", "nfc"],
    "keyboard": ["keyboard", "keypad", "macropad"],
}


def expand_terms(query):
    """Given a free-text query, return the extra keywords implied by any matching
    function/class term (e.g. "display" -> also search oled/tft/lcd/screen)."""
    q_lower = query.strip().lower()
    if not q_lower:
        return []
    extra = set()
    for key, synonyms in KEYWORD_SYNONYMS.items():
        if key in q_lower or q_lower in key:
            extra.update(synonyms)
    extra.discard(q_lower)
    return sorted(extra)


# --- fractions and decimals -------------------------------------------------
# The same size gets written both ways depending on who typed the label: a part
# may be "3/4 WASHER" while the search says "0.75", or "1-1/4" against "1.25".
# Whole numbers are examined only when they are the whole number: the lookbehind
# stops "M1.25" or "M3x8" being read as arithmetic.

_NUMBER_RE = re.compile(
    r"(?<![\w.])(?:(\d+)[-\s]+(\d+)/(\d+)|(\d+)/(\d+)|(\d*\.\d+))(?![\w])"
)


def _decimal_text(value):
    """0.75 -> '0.75'; 1.0 -> '1' (trailing zeros dropped)."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return text or "0"


def _fraction_forms(value):
    """Fraction spellings of a decimal, in the styles part names use."""
    whole = int(value)
    remainder = round(value - whole, 6)
    if remainder <= 0:
        return []
    frac = Fraction(remainder).limit_denominator(64)
    if frac.numerator >= frac.denominator or frac.numerator == 0:
        return []
    if whole:
        return [
            f"{whole}-{frac.numerator}/{frac.denominator}",
            f"{whole} {frac.numerator}/{frac.denominator}",
        ]
    return [f"{frac.numerator}/{frac.denominator}"]


def numeric_equivalents(query):
    """Every other spelling of a fraction/decimal in the query worth searching for.

    "3/4" -> ["0.75", ".75"]; "1.25" -> ["1 1/4", "1-1/4"].
    """
    found = set()
    for match in _NUMBER_RE.finditer(query or ""):
        whole_s, num_s, den_s, simple_num_s, simple_den_s, decimal_s = match.groups()
        try:
            if whole_s:
                value = int(whole_s) + int(num_s) / int(den_s)
            elif simple_num_s:
                value = int(simple_num_s) / int(simple_den_s)
            else:
                value = float(decimal_s)
        except (ValueError, ZeroDivisionError):
            continue
        if value <= 0:
            continue
        found.add(_decimal_text(value))
        found.update(_fraction_forms(value))
        if value < 1:
            # ".75" is written without the leading zero just as often
            found.add(_decimal_text(value).lstrip("0"))
    found.discard((query or "").strip().lower())
    return sorted(v for v in found if v)


def _term_q(term):
    """One search word: plain substring, plus any synonyms and fraction spellings it implies."""
    q_obj = (
        Q(name__icontains=term)
        | Q(description__icontains=term)
        | Q(manufacturer__icontains=term)
        | Q(category__name__icontains=term)
    )
    for extra in expand_terms(term):
        pattern = rf"\b{re.escape(extra)}\b"
        q_obj |= (
            Q(name__iregex=pattern)
            | Q(description__iregex=pattern)
            | Q(manufacturer__iregex=pattern)
            | Q(category__name__iregex=pattern)
        )
    for alt in numeric_equivalents(term):
        # boundaries so "0.75" doesn't match inside "10.75" and "3/4" doesn't
        # match inside a longer fraction like "13/4"
        pattern = rf"(?<![\d.]){re.escape(alt)}(?![\d])"
        q_obj |= Q(name__iregex=pattern) | Q(description__iregex=pattern)
    return q_obj


def build_search_query(query, within=""):
    """Every word in the query must match somewhere in the part, in any order.

    Words used to be matched as one phrase, so "M3 8 pan" only found a part whose name
    contained that exact run of characters; splitting them means the words can appear
    anywhere and in any order, which is how people actually search. ``within`` adds more
    words to the same AND, which is what the "narrow these results" box on the results
    page sends.
    """
    text = " ".join(part.strip() for part in (query or "", within or "") if part and part.strip())
    tokens = text.split()
    if not tokens:
        return Q()

    q_obj = Q()
    for token in tokens:
        q_obj &= _term_q(token)
    return q_obj


# --- "did you mean" ---------------------------------------------------------
# Soundex groups names that sound alike, but it is blunt: MOLEX shares M420 with
# MILLS, which nobody would call a match. So edit distance decides, with Soundex
# breaking ties — a name one typo away ranks above a merely similar-sounding one.

_SOUNDEX_CODES = {}
for _letters, _digit in (("BFPV", "1"), ("CGJKQSXZ", "2"), ("DT", "3"),
                         ("L", "4"), ("MN", "5"), ("R", "6")):
    for _letter in _letters:
        _SOUNDEX_CODES[_letter] = _digit


def soundex(word):
    """Classic American Soundex: MILLS -> M420, MILES -> M420, MILLER -> M460."""
    letters = re.sub(r"[^A-Za-z]", "", word or "").upper()
    if not letters:
        return ""
    out = [letters[0]]
    previous = _SOUNDEX_CODES.get(letters[0], "")
    for char in letters[1:]:
        digit = _SOUNDEX_CODES.get(char, "")
        if digit and digit != previous:
            out.append(digit)
            if len(out) == 4:
                break
        previous = digit
    return "".join(out).ljust(4, "0")


def _edit_distance(a, b, cap):
    """Levenshtein distance, abandoned as soon as it cannot come in under `cap`."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (char_a != char_b),
            ))
        previous = current
    return previous[-1]


def _allowed_edits(word):
    """Short words get less rope: 3 letters one edit, 5-7 two, 8+ three."""
    length = len(word)
    if length <= 4:
        return 1
    if length <= 7:
        return 2
    return 3


def _word_score(query_word, name_word):
    """How well one word matches another. None means no match; lower is better."""
    if query_word == name_word:
        return 0.0
    if name_word[:1] != query_word[:1]:
        return None
    limit = _allowed_edits(query_word)
    distance = _edit_distance(query_word, name_word, limit)
    if distance > limit:
        return None
    if soundex(query_word) == soundex(name_word):
        return distance - 0.5          # sounds alike and close: rank it first
    return float(distance)


def find_similar_parts(query, limit=8, exclude_ids=()):
    """Parts whose names are close to the query — one typo or one letter off.

    Returns [] when the query holds no word worth comparing, so a search for
    "M3" or "10k" never produces a "did you mean" list.
    """
    tokens = [t for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9./-]{2,}", query or "")]
    tokens = [t for t in tokens if not t.isdigit()]  # "8" alone says nothing about a name
    if not tokens:
        return []

    from .models import Part  # local import: this module is also used without models

    excluded = set(exclude_ids)
    scored = []
    for pk, name in Part.objects.values_list("pk", "name"):
        if pk in excluded:
            continue
        words = re.findall(r"[A-Za-z]{3,}", name or "")
        best = None
        for token in tokens:
            token = token.upper()
            for word in words:
                score = _word_score(token, word.upper())
                if score is not None and (best is None or score < best):
                    best = score
        if best is not None:
            scored.append((best, (name or "").upper(), pk))

    scored.sort()
    top = [pk for _, _, pk in scored[:limit]]
    by_pk = {p.pk: p for p in Part.objects.filter(pk__in=top).select_related("category")}
    return [by_pk[pk] for pk in top if pk in by_pk]
