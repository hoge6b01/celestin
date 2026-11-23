"""Shared notation readers for course languages."""

import re

from app.domain.language import by_language

# Both families of pattern read a label as `_bare` leaves it: no `$`, no spaces,
# the LaTeX spellings the subject prompt teaches (`0{,}45`, `\,`, `\left(`) undone.
#
# Coordinates or an interval written by hand: the board writes both itself. Each
# bound starts like a number (a sign, a digit, ∞, or `\frac`, `\sqrt`, `\pi`,
# `\infty`), so `[AB]`, `]AB)`, `(O ; \vec{i}, \vec{j})` and « (2 ; exclu) » pass.
_BOUND = r"[+−-]?(?:\d|∞|\\(?:[dt]?frac|sqrt|pi|infty)(?![A-Za-z]))"
_INTERVAL = re.compile(rf"[\[\]]{_BOUND}[^;\[\]]*;{_BOUND}[^;\[\]]*[\[\]]")
_COORDS = re.compile(rf"\({_BOUND}[^;()]*;{_BOUND}[^;()]*\)")
# An English course writes `(2, 3)`, `[2, 5)`, `(−∞, 2]` and `(2, −1.5)` (spec 011 §4.6): the
# members are split by a comma (or by the French `;`, which is no better by hand), any
# bracket opens and any closes. A frame `(O, \vec{i}, \vec{j})` still passes: its first
# member is no bound, and a third member keeps `[^,;…]*` from reaching the closing bracket.
_INTERVAL_EN = re.compile(rf"[\[\](]{_BOUND}[^,;\[\]()]*[,;]{_BOUND}[^,;\[\]()]*[\[\])]")
_COORDS_EN = re.compile(rf"\({_BOUND}[^,;()]*[,;]{_BOUND}[^,;()]*\)")
# Dutch (spec 017 §4.6): the board writes `]a ; b[` and `(a ; b)`, with a decimal comma inside a member
# (`(2 ; −1,5)`): the French shape. But a Flemish teacher also writes `]a, b[` and `(a, b)`: the English shape,
# a comma between members. Either is recognised. A decimal alone in brackets (`]0,5[`) is read as an interval
# too, which on an open exercise's label is the safe direction (one rewrite, never a leaked answer).
_INTERVAL_NL = re.compile(f"(?:{_INTERVAL.pattern})|(?:{_INTERVAL_EN.pattern})")
_COORDS_NL = re.compile(f"(?:{_COORDS.pattern})|(?:{_COORDS_EN.pattern})")
# German (spec 021 §4.6): NRW material writes intervals as French does (`[0 ; 1]`, `]a ; b[`) and points with a
# bar, `P(2 | −1,5)`; by hand a German student also writes `(2; 3)`, `(2, 3)` or `(a; b)`. All are recognised.
_COORDS_BAR = re.compile(rf"\({_BOUND}[^;|()]*\|{_BOUND}[^;|()]*\)")
_COORDS_DE = re.compile(f"(?:{_COORDS_NL.pattern})|(?:{_COORDS_BAR.pattern})")
_INTERVAL_DE = _INTERVAL_NL
INTERVAL = by_language(fr=_INTERVAL, en=_INTERVAL_EN, nl=_INTERVAL_NL, de=_INTERVAL_DE)
COORDS = by_language(fr=_COORDS, en=_COORDS_EN, nl=_COORDS_NL, de=_COORDS_DE)
_THOUSANDS_DOT = re.compile(r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?")


def _decimal_comma(text: str) -> float:
    return float(text.replace(",", "."))


def _thousands_comma(text: str) -> float:
    return float(text.replace(",", ""))



def _german_number(text: str) -> float:
    """`12.500` and `1.500,5` group thousands with a dot (spec 021 §4.6); anything else has a decimal comma
    (`1,5`) or, written the English way, a decimal point (`0.125`)."""
    if _THOUSANDS_DOT.fullmatch(text):
        text = text.replace(".", "")
    return float(text.replace(",", "."))


# How a course writes a number: a decimal comma in French, thousands commas in English, a decimal comma and
# thousands dots in German.
NUMBER = by_language(fr=_decimal_comma, en=_thousands_comma, nl=_decimal_comma, de=_german_number)
