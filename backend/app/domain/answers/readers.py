"""Closed readers for learner answers. Unrecognised or ambiguous input returns None."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from fractions import Fraction

from app.domain.answers.budget import BudgetExceeded, check_budget, deadline
from app.domain.answers.exact import add, divide, multiply, scale, surd
from app.domain.answers.kinds import UNDEFINED, Bound, Exact, Interval, PiLinear, Quantity
from app.domain.answers.units import read_unit
from app.domain.expression import ExprError, parse
from app.domain.language import CourseLanguage, by_language
from app.domain.notation import THOUSANDS_DOT

APPROX_WORDS = by_language(fr=("environ", "approximativement"), en=("approximately", "about"),
                           nl=("ongeveer", "circa"), de=("ungefähr", "etwa", "rund", "ca."))
SET_SEPARATOR = by_language(fr=";", en=",", nl=";", de=";")
JOINERS = by_language(fr=("ou",), en=("or",), nl=("of",), de=("oder",))
NO_SOLUTION = by_language(fr=("aucune solution", "pas de solution"), en=("no solution",),
                          nl=("geen oplossing",), de=("keine lösung",))
UNDEFINED_WORDS = by_language(fr=("non défini", "indéfini"), en=("undefined", "not defined"),
                              nl=("niet gedefinieerd",), de=("nicht definiert",))
TRUE_FALSE = by_language(fr=(("vrai", "true"), ("faux", "false")),
                         en=(("true", "true"), ("false", "false")),
                         nl=(("waar", "true"), ("onwaar", "false")),
                         de=(("richtig", "true"), ("falsch", "false")))
_COMMA_DECIMAL = by_language(fr=True, en=False, nl=True, de=True)
_GERMAN_GROUPING = by_language(fr=False, en=False, nl=False, de=True)
_ENGLISH_GROUPING = by_language(fr=False, en=True, nl=False, de=False)
_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_SUPER = re.compile(r"(?<=[\d)])[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+")
_LABEL = re.compile(r"^\s*[A-Za-z][\w₀-₉]*\s*=\s*")
_UNIT = re.compile(r"\s*(km/h|m/s|°C|€|%|[A-Za-z]+(?:[²³23])?)\s*$")
_EN_MEMBER_SEPARATOR = re.compile(r",(?!\d{3}(?:\D|$))")
ARTICLES = by_language(fr=("le", "la", "les", "un", "une", "l'"), en=("the", "a", "an"),
                       nl=("de", "het", "een"), de=("der", "die", "das", "ein", "eine"))


class UnsupportedExact(Exception):
    """The syntax parsed, but its value is outside the supported exact classes."""


@dataclass(frozen=True)
class ReadNumber:
    quantity: Quantity
    remainder: Fraction | None = None
    approximate: bool = False
    form_text: str | None = None


def _normal(text: str) -> str:
    text = _SUPER.sub(lambda m: "^" + m.group().translate(_SUPERSCRIPT), text)
    return unicodedata.normalize("NFKC", text).replace("−", "-").replace("–", "-").strip().strip("$").strip()


def _expression_value(node: tuple) -> Exact | None:
    check_budget()
    kind = node[0]
    if kind == "num":
        if len(node) == 3:
            return PiLinear(Fraction(0), Fraction(1)) if node[2] in ("π", "pi") else None
        return Fraction(node[1].replace(",", "."))
    if kind == "neg":
        value = _expression_value(node[1])
        return scale(value, Fraction(-1)) if value is not None else None
    if kind == "call" and node[1] == "sqrt":
        value = _expression_value(node[2])
        if not isinstance(value, Fraction) or value < 0:
            return None
        return surd(Fraction(0), Fraction(1, value.denominator), value.numerator * value.denominator)
    if kind != "bin":
        return None
    op, left, right = node[1], _expression_value(node[2]), _expression_value(node[3])
    if left is None or right is None:
        return None
    if op == "+":
        return add(left, right)
    if op == "-":
        return add(left, scale(right, Fraction(-1)))
    if op == "*":
        return multiply(left, right)
    if op == "/":
        return divide(left, right)
    if op == "^" and isinstance(right, Fraction) and right.denominator == 1:
        if abs(right.numerator) > 100:
            raise BudgetExceeded
        if isinstance(left, Fraction) and not (left == 0 and right < 0):
            return left ** right.numerator
        if not isinstance(left, Fraction):
            result: Exact = Fraction(1)
            for _ in range(abs(right.numerator)):
                check_budget()
                product = multiply(result, left)
                if product is None:
                    return None
                result = product
            return divide(Fraction(1), result) if right.numerator < 0 else result
    return None


def read_number(text: str, language: CourseLanguage) -> ReadNumber | None:
    if not isinstance(text, str) or len(text) > 1000:
        return None
    written = text.strip()
    text = _normal(text)
    if text.endswith(".") and not text.endswith(".."):
        text = text[:-1].strip()
    approximate = bool(re.match(r"^(?:≈|~)", text))
    text = re.sub(r"^(?:≈|~)\s*", "", text)
    for word in APPROX_WORDS[language]:
        if text.casefold().startswith(word + " "):
            approximate = True
            text = text[len(word):].strip()
            break
    text = _LABEL.sub("", text)
    if re.match(r"^(?:≈|~)", text):
        approximate = True
        text = re.sub(r"^(?:≈|~)\s*", "", text)
    for word in APPROX_WORDS[language]:
        if text.casefold().startswith(word + " "):
            approximate = True
            text = text[len(word):].strip()
            break
    if text.casefold() in UNDEFINED_WORDS[language]:
        return ReadNumber(Quantity(UNDEFINED, 0, None, written), approximate=approximate)
    form_text = text
    remainder = None
    rest = re.fullmatch(r"(.+?)\s+(?:Rest|remainder|reste|rest)\s+([+-]?\d+)", text, re.I)
    if rest:
        text, remainder = rest.group(1), Fraction(int(rest.group(2)))
    unit = None
    unit_match = _UNIT.search(text)
    if unit_match and text[:unit_match.start()].strip():
        symbol = unit_match.group(1)
        # Named constants and variables are expressions, not units.
        if symbol not in ("pi", "sqrt"):
            unit, text = read_unit(symbol), text[:unit_match.start()].strip()
    if text.count("/") > 1:
        return None
    if _GERMAN_GROUPING[language]:
        text = re.sub(r"(?<![\d.])[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?(?![\d.])",
                      lambda m: m.group().replace(".", "") if THOUSANDS_DOT.fullmatch(m.group()) else m.group(), text)
    if _ENGLISH_GROUPING[language]:
        text = re.sub(r"(?<!\d)\d{1,3}(?:,\d{3})+(?!\d)", lambda m: m.group().replace(",", ""), text)
    text = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?:\D|$))", "", text)
    mixed = re.fullmatch(r"([+-]?\d+)\s+(\d+)\s*/\s*(\d+)", text)
    try:
        if mixed:
            whole, numerator, denominator = map(int, mixed.groups())
            if not denominator or numerator >= denominator:
                return None
            value = Fraction(whole) + (-1 if mixed.group(1).startswith("-") else 1) * Fraction(numerator, denominator)
        else:
            repeating = re.fullmatch(r"([+-]?\d+)[,.](\d*)(?:\\overline\{(\d+)\}|((?:\d[\u0304\u0305])+))", text)
            if repeating:
                whole, pre, overline, barred = repeating.groups()
                repeat = overline or re.sub(r"[\u0304\u0305]", "", barred)
                unsigned = Fraction(abs(int(whole))) + Fraction(int(pre or "0"), 10 ** len(pre))
                unsigned += Fraction(int(repeat), 10 ** len(pre) * (10 ** len(repeat) - 1))
                value = -unsigned if whole.startswith("-") else unsigned
            else:
                value = _expression_value(parse(text, exact=True, language=language))
        if value is None:
            raise UnsupportedExact
    except UnsupportedExact:
        if deadline.get() is not None:
            raise
        return None
    except BudgetExceeded:
        if deadline.get() is not None:
            raise
        return None
    except ExprError as error:
        if error.code == "depth" and deadline.get() is not None:
            raise BudgetExceeded from error
        return None
    except (ValueError, ZeroDivisionError, OverflowError, RecursionError):
        return None
    decimal = re.search(r"[,.](\d+)", text)
    decimals = len(decimal.group(1)) if decimal else 0
    return ReadNumber(Quantity(value, decimals, unit, written), remainder, approximate, form_text)


def read_word(text: str, accents: bool = False, language: CourseLanguage = "fr") -> str:
    text = " ".join(unicodedata.normalize("NFKC", text).replace("’", "'").casefold().split())
    while text and (text[-1].isspace() or unicodedata.category(text[-1]).startswith("P")):
        text = text[:-1]
    for article in ARTICLES[language]:
        if article.endswith("'") and text.startswith(article):
            text = text[len(article):].lstrip()
            break
        if text.startswith(article + " "):
            text = text[len(article):].lstrip()
            break
    return text if accents else "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def read_choice(text: str, options: tuple[str, ...], language: CourseLanguage) -> str | None:
    text = _normal(text).casefold()
    for spelling, value in TRUE_FALSE[language]:
        if re.match(rf"^{re.escape(spelling)}(?:\b|$)", text):
            tail = text[len(spelling):].strip()
            alternatives = "|".join(re.escape(word) for word in JOINERS[language])
            candidate = tail.lstrip(" ,;:")
            if (candidate.startswith(("/", "&")) or re.match(rf"^(?:{alternatives})\s+", candidate)
                    or any(re.match(rf"^{re.escape(other)}\b", candidate) for other, _ in TRUE_FALSE[language])):
                return None
            return next((o for o in options if o.casefold() in (spelling, value)), None)
    match = re.fullmatch(r"(?:antwort|answer|réponse|reponse|antwoord)?\s*\(?([\w-]+)\)?[.)]?", text)
    if not match:
        return None
    return next((option for option in options if option.casefold() == match.group(1)), None)


def read_mapping(text: str) -> frozenset[tuple[str, str]] | None:
    text = _normal(text)
    pattern = re.compile(r"\s*([A-Za-z])\s*(?:[-→:=]\s*)?(\d+)\s*(?:[,;]|\s+|$)")
    pairs: list[tuple[str, str]] = []
    position = 0
    while position < len(text):
        match = pattern.match(text, position)
        if not match:
            return None
        pairs.append((match.group(1).casefold(), match.group(2)))
        position = match.end()
    return frozenset(pairs) if pairs and len({a for a, _ in pairs}) == len(pairs) else None


def _value(text: str, language: CourseLanguage) -> Exact | None:
    number = read_number(text, language)
    if number is None or number.quantity.value is UNDEFINED or number.quantity.unit is not None or number.remainder is not None:
        return None
    return number.quantity.value


def _detail(text: str, language: CourseLanguage) -> tuple[Exact, int] | None:
    number = read_number(text, language)
    if number is None or number.quantity.value is UNDEFINED or number.quantity.unit is not None or number.remainder is not None:
        return None
    return number.quantity.value, number.quantity.decimals


def read_set_details(text: str, language: CourseLanguage) -> tuple[tuple[Exact, int], ...] | str | None:
    text = _normal(text).strip()
    text = re.sub(r"^\s*[Ll]\s*=\s*", "", text)
    if text.casefold() in NO_SOLUTION[language] or text in ("∅", "{}", "{ }"):
        return ()
    if text in ("ℝ", "R"):
        return "reals"
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1].strip()
        if not text:
            return ()
        if _ENGLISH_GROUPING[language] and re.search(r",\d{3}(?!\d)", text):
            return None
    for joiner in JOINERS[language]:
        text = re.sub(rf"\s+{re.escape(joiner)}\s+", ";", text, flags=re.I)
    text = re.sub(r",\s*(?=[A-Za-z][\w]*\s*=)", ";", text)
    separator = SET_SEPARATOR[language]
    parts = text.split(";") if ";" in text else _EN_MEMBER_SEPARATOR.split(text) if separator == "," else text.split(separator)
    values: list[tuple[Exact, int]] = []
    for part in parts:
        part = _LABEL.sub("", part).strip()
        if part.startswith("±"):
            detail = _detail(part[1:], language)
            if detail is None:
                return None
            value, decimals = detail
            values.extend(((value, decimals), (scale(value, Fraction(-1)), decimals)))
        else:
            detail = _detail(part, language)
            if detail is None:
                return None
            values.append(detail)
    return tuple(values)


def read_set(text: str, language: CourseLanguage) -> tuple[Exact, ...] | str | None:
    details = read_set_details(text, language)
    return details if details is None or isinstance(details, str) else tuple(value for value, _ in details)


def read_point_details(text: str, language: CourseLanguage) -> tuple[tuple[Exact, int], ...] | None:
    text = _normal(text)
    match = re.fullmatch(r"(?:[A-Za-z]\s*)?\((.*)\)", text)
    if not match:
        return None
    body = match.group(1)
    separator = "|" if "|" in body else ";" if ";" in body else "," if not _COMMA_DECIMAL[language] else None
    if not separator:
        return None
    parts = _EN_MEMBER_SEPARATOR.split(body) if separator == "," else body.split(separator)
    values = tuple(_detail(part.strip(), language) for part in parts)
    return values if len(values) >= 2 and all(value is not None for value in values) else None


def read_point(text: str, language: CourseLanguage) -> tuple[Exact, ...] | None:
    details = read_point_details(text, language)
    return None if details is None else tuple(value for value, _ in details)


def read_interval_details(text: str, language: CourseLanguage) -> tuple[tuple[Interval, tuple[int | None, int | None]], ...] | None:
    text = re.sub(r"^\s*[Ll]\s*=\s*", "", _normal(text))
    if text in ("∅", "{}", "{ }") or text.casefold() in NO_SOLUTION[language]:
        return ()
    if text in ("ℝ", "R"):
        return ((Interval(Bound(None, False), Bound(None, False)), (None, None)),)
    double = re.fullmatch(r"(.+?)\s*(<=|>=|<|>|≤|≥)\s*[xX]\s*(<=|>=|<|>|≤|≥)\s*(.+)", text)
    if double:
        left, op1, op2, right = double.groups()
        left_detail, right_detail = _detail(left, language), _detail(right, language)
        less, greater = ("<", "<=", "≤"), (">", ">=", "≥")
        if left_detail is None or right_detail is None or not ((op1 in less and op2 in less) or (op1 in greater and op2 in greater)):
            return None
        lbound = Bound(left_detail[0], op1 in ("<=", ">=", "≤", "≥"))
        rbound = Bound(right_detail[0], op2 in ("<=", ">=", "≤", "≥"))
        return ((Interval(lbound, rbound), (left_detail[1], right_detail[1])),) if op1 in less else (
            (Interval(rbound, lbound), (right_detail[1], left_detail[1])),)
    inequality = re.fullmatch(r"[xX]\s*(<=|>=|<|>|≤|≥)\s*(.+)", text)
    if inequality:
        op, raw = inequality.groups()
        detail = _detail(raw, language)
        if detail is None:
            return None
        value, decimals = detail
        closed = op in ("<=", ">=", "≤", "≥")
        return ((Interval(Bound(value, closed), Bound(None, False)), (decimals, None)),) if op in (">", ">=", "≥") else (
            (Interval(Bound(None, False), Bound(value, closed)), (None, decimals)),)
    intervals: list[tuple[Interval, tuple[int | None, int | None]]] = []
    for part in text.split("∪"):
        part = part.strip()
        if len(part) < 5 or part[0] not in "[](" or part[-1] not in "[])":
            return None
        separator = ";" if ";" in part else "," if not _COMMA_DECIMAL[language] else None
        if not separator:
            return None
        parts = _EN_MEMBER_SEPARATOR.split(part[1:-1]) if separator == "," else part[1:-1].split(separator)
        if len(parts) != 2:
            return None
        bounds: list[Bound] = []
        decimals_by_bound: list[int | None] = []
        for index, raw in enumerate(parts):
            raw = raw.strip().casefold()
            infinite = raw in (("-∞", "-inf", "-infinity", "-unendlich") if index == 0
                               else ("∞", "+∞", "inf", "+inf", "infinity", "+infinity", "unendlich", "+unendlich"))
            detail = None if infinite else _detail(raw, language)
            if detail is None and not infinite:
                return None
            value = None if detail is None else detail[0]
            closed = part[0] == "[" if index == 0 else part[-1] == "]"
            if infinite and closed:
                return None
            bounds.append(Bound(value, closed))
            decimals_by_bound.append(None if detail is None else detail[1])
        intervals.append((Interval(*bounds), (decimals_by_bound[0], decimals_by_bound[1])))
    return tuple(intervals) if intervals else None


def read_intervals(text: str, language: CourseLanguage) -> tuple[Interval, ...] | None:
    details = read_interval_details(text, language)
    return None if details is None else tuple(interval for interval, _ in details)
