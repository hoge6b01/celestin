"""Checks non-algebraic answers against explicit keys; never infer correctness from prose."""

from __future__ import annotations

import re
from time import monotonic
from functools import cmp_to_key
from fractions import Fraction

from app.domain.answers.budget import BudgetExceeded, check_budget, deadline
from app.domain.answers.exact import add, compare, scale
from app.domain.answers.kinds import (
    Basis, Bound, Checked, ChoiceKey, Exact, ExpressionKey, Interval, IntervalKey, MappingKey, NumberKey, PointKey, Rule, SetKey, Undefined, Unit, WordKey,
)
from app.domain.answers.readers import UnsupportedExact, read_choice, read_interval_details, read_mapping, read_number, read_point_details, read_set_details, read_word
from app.domain.answers.units import convert
from app.domain.language import CourseLanguage, by_language

_EXAMPLES = by_language(
    fr={"number": "1,5", "set": "{1; 2}", "point": "(1; 2)", "interval": "[1; 2]", "word": "abc", "choice": "A", "mapping": "A–2, B–1", "expression": "2x+1"},
    en={"number": "1.5", "set": "{1, 2}", "point": "(1, 2)", "interval": "[1, 2]", "word": "abc", "choice": "A", "mapping": "A–2, B–1", "expression": "2x+1"},
    nl={"number": "1,5", "set": "{1; 2}", "point": "(1; 2)", "interval": "[1; 2]", "word": "abc", "choice": "A", "mapping": "A–2, B–1", "expression": "2x+1"},
    de={"number": "1,5", "set": "{1; 2}", "point": "(1 | 2)", "interval": "[1; 2]", "word": "abc", "choice": "A", "mapping": "A–2, B–1", "expression": "2x+1"},
)


def _round(value: Fraction, digits: int) -> Fraction:
    if abs(digits) > 100:
        raise ValueError("rounding out of range")
    factor = Fraction(10) ** digits
    scaled = value * factor
    sign = -1 if scaled < 0 else 1
    scaled = abs(scaled)
    rounded = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    return Fraction(sign * rounded, 1) / factor


def _equal(a: Exact, b: Exact, rule: Rule, decimals: int | None = None) -> str:
    if isinstance(a, Undefined) or isinstance(b, Undefined):
        return "correct" if isinstance(a, Undefined) and isinstance(b, Undefined) else "incorrect"
    comparison = compare(a, b)
    if rule.mode == "exact":
        return "undecided" if comparison is None else "correct" if comparison == 0 else "incorrect"
    if rule.mode == "tolerance":
        if rule.tolerance is None or rule.tolerance < 0:
            return "undecided"
        delta = add(a, scale(b, Fraction(-1)))
        if delta is None:
            return "undecided"
        lo, hi = compare(delta, -rule.tolerance), compare(delta, rule.tolerance)
        return "undecided" if lo is None or hi is None else "correct" if lo >= 0 and hi <= 0 else "incorrect"
    if rule.mode not in ("round", "approx") or rule.round is None:
        return "undecided"
    if not isinstance(a, Fraction) or not isinstance(b, Fraction):
        from app.domain.answers.algebra import round_exact
        rounded_answer, rounded_key = round_exact(a, rule.round), round_exact(b, rule.round)
        if rounded_answer is None or rounded_key is None:
            return "undecided"
        if rounded_answer == rounded_key:
            return "precision" if decimals is not None and decimals < max(0, rule.round) else "correct"
        if decimals is not None and decimals < max(0, rule.round):
            coarse = round_exact(b, decimals)
            if coarse is None:
                return "undecided"
            equivalent = compare(a, coarse)
            if equivalent is None:
                return "undecided"
            if equivalent == 0:
                return "precision"
        return "incorrect"
    digits = rule.round
    if _round(a, digits) == b:
        return "precision" if decimals is not None and decimals < max(0, digits) else "correct"
    if decimals is not None and decimals < max(0, digits) and _round(b, decimals) == a:
        return "precision"
    return "incorrect"


def _form_ok(form: str, written: str, unit: Unit | None, expected_unit: Unit | None) -> bool:
    raw = written.strip().replace("−", "-")
    if form == "unit":
        return unit is not None and expected_unit is not None and unit.symbol == expected_unit.symbol
    if unit is not None:
        raw = re.sub(r"\s*(?:km/h|m/s|°C|€|%|[A-Za-z]+(?:[²³23])?)\s*$", "", raw).strip()
    if form in ("fraction", "reduced"):
        match = re.fullmatch(r"\s*[+-]?(\d+)\s*/\s*(\d+)\s*", raw)
        if not match or int(match.group(2)) == 0:
            return False
        if form == "reduced":
            from math import gcd
            return gcd(int(match.group(1)), int(match.group(2))) == 1
        return True
    if form == "mixed":
        return bool(re.fullmatch(r"\s*[+-]?\d+\s+\d+\s*/\s*\d+\s*", raw))
    if form == "decimal":
        return bool(re.fullmatch(r"\s*[+-]?\d+[.,]\d+\s*", raw))
    if form == "scientific":
        match = re.fullmatch(r"\s*([+-]?\d+(?:[.,]\d+)?)\s*[·×*]\s*10\s*(?:\^\s*[+-]?\d+|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s*", raw)
        if not match:
            return False
        coefficient = abs(Fraction(match.group(1).replace(",", ".")))
        return coefficient == 0 or 1 <= coefficient < 10
    if form == "power":
        return bool(re.fullmatch(r"\s*[+-]?\d+\s*(?:\^\s*[+-]?\d+|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s*", raw))
    return False


def _number(key: NumberKey, answer: str, language: CourseLanguage, basis: Basis) -> Checked:
    def result(verdict: str, reason: str | None = None) -> Checked:
        return Checked(verdict, "number", basis, reason=reason)

    read = read_number(answer, language)
    if read is None:
        return result("unreadable")
    actual, expected = read.quantity, key.quantity
    missing_unit = actual.unit is None and expected.unit is not None
    if actual.unit is not None and expected.unit is None:
        return result("unit_differs")
    if actual.unit is not None and expected.unit is not None:
        value = convert(actual.value, actual.unit, expected.unit)
    else:
        value = actual.value
    if value is None:
        return result("unit_differs")
    verdict = _equal(value, expected.value, key.rule, actual.decimals)
    if verdict != "correct":
        return result(verdict)
    if key.remainder != read.remainder:
        return result("incorrect")
    if missing_unit:
        return result("unit_differs")
    if key.form and not _form_ok(key.form, read.form_text or actual.written, actual.unit, expected.unit):
        return result("form_differs", "required_unit" if key.form == "unit" else None)
    return result("correct")


def _collections(actual: tuple[tuple[Exact, int], ...], expected: tuple[Exact, ...], rule: Rule, *, ordered: bool) -> str:
    if ordered and len(actual) != len(expected):
        return "incorrect"
    if not ordered:
        def unique(values: tuple[tuple[Exact, int], ...]) -> list[tuple[Exact, int]] | None:
            result: list[tuple[Exact, int]] = []
            for value, decimals in values:
                comparisons = [compare(value, other) for other, _ in result]
                if None in comparisons:
                    return None
                if 0 not in comparisons:
                    result.append((value, decimals))
                else:
                    i = comparisons.index(0)
                    result[i] = (value, max(decimals, result[i][1]))
            return result
        a, b = unique(actual), unique(tuple((item, 0) for item in expected))
        if a is None or b is None:
            return "undecided"
        if len(a) != len(b):
            return "incorrect"
        if len(a) > 64:
            return "undecided"
        edges = [[_equal(item, other, rule, decimals) for other, _ in b] for item, decimals in a]

        def has_matching(allowed: tuple[str, ...]) -> bool:
            assigned: dict[int, int] = {}

            def assign(i: int, visited: set[int]) -> bool:
                for j, status in enumerate(edges[i]):
                    if j in visited or status not in allowed:
                        continue
                    visited.add(j)
                    if j not in assigned or assign(assigned[j], visited):
                        assigned[j] = i
                        return True
                return False

            return all(assign(i, set()) for i in range(len(a)))

        if has_matching(("correct",)):
            return "correct"
        if has_matching(("correct", "precision")):
            return "precision"
        return "undecided" if has_matching(("correct", "precision", "undecided")) else "incorrect"
    verdicts = [_equal(a, b, rule, decimals) for (a, decimals), b in zip(actual, expected)]
    return ("incorrect" if "incorrect" in verdicts else "undecided" if "undecided" in verdicts
            else "precision" if "precision" in verdicts else "correct")


def _normal_intervals(intervals: tuple[Interval, ...]) -> tuple[Interval, ...] | None:
    """Sort and merge overlapping or touching intervals when their order is provable."""
    def lower(a: Interval, b: Interval) -> int:
        if a.low.value is None:
            return 0 if b.low.value is None else -1
        if b.low.value is None:
            return 1
        order = compare(a.low.value, b.low.value)
        if order is None:
            raise ValueError("undecidable bound order")
        return order or (int(b.low.closed) - int(a.low.closed))

    try:
        result: list[Interval] = []
        for interval in sorted(intervals, key=cmp_to_key(lower)):
            if interval.low.value is not None and interval.high.value is not None:
                order = compare(interval.low.value, interval.high.value)
                if order is None or order > 0:
                    return None
                if order == 0 and not (interval.low.closed and interval.high.closed):
                    continue
            if not result:
                result.append(interval)
                continue
            previous = result[-1]
            if previous.high.value is None:
                continue
            touching = 1 if interval.low.value is None else compare(previous.high.value, interval.low.value)
            if touching is None:
                return None
            if touching < 0 or (touching == 0 and not (previous.high.closed or interval.low.closed)):
                result.append(interval)
                continue
            if interval.high.value is None:
                high = interval.high
            else:
                order = compare(previous.high.value, interval.high.value)
                if order is None:
                    return None
                high = previous.high if order > 0 else interval.high if order < 0 else Bound(previous.high.value, previous.high.closed or interval.high.closed)
            result[-1] = Interval(previous.low, high)
        return tuple(result)
    except ValueError:
        return None


def _check(key: object, answer: str, language: CourseLanguage, basis: Basis) -> Checked:
    kind = {NumberKey: "number", ChoiceKey: "choice", WordKey: "word", MappingKey: "mapping",
            SetKey: "set", PointKey: "point", IntervalKey: "interval"}.get(type(key), "expression")
    if not isinstance(answer, str):
        return Checked("unreadable", kind, basis)
    if len(answer) > 1000:
        return Checked("undecided", kind, basis, reason="limit")
    try:
        if isinstance(key, ExpressionKey):
            from app.domain.answers.algebra import GuardedRational, NotAlgebraic, NotReadable, domains_equal, parse_rational, values_equal
            if not isinstance(key.function, GuardedRational):
                return Checked("undecided", "expression", basis, reason="expression_class")
            try:
                label = rf"^\s*(?:[fg]\(\s*{re.escape(key.variable)}\s*\)|y)\s*=\s*"
                parsed = parse_rational(re.sub(label, "", answer, count=1), language, key.variable)
                if not domains_equal(key.function, parsed):
                    return Checked("undecided", "expression", basis, reason="domain")
                if not values_equal(key.function, parsed):
                    return Checked("incorrect", "expression", basis)
                return Checked("form_unchecked" if key.form else "correct", "expression", basis)
            except NotReadable:
                return Checked("unreadable", "expression", basis)
            except NotAlgebraic as error:
                if str(error) == "variables":
                    return Checked("unreadable", "expression", basis)
                return Checked("undecided", "expression", basis, reason="expression_class")
        if isinstance(key, NumberKey):
            return _number(key, answer, language, basis)
        if isinstance(key, ChoiceKey):
            choice = read_choice(answer, key.options, language)
            return Checked("unreadable" if choice is None else "correct" if choice == key.option else "incorrect", "choice", basis)
        if isinstance(key, WordKey):
            if not isinstance(answer, str) or not answer.strip():
                return Checked("unreadable", "word", basis)
            found = read_word(answer, key.accents, language)
            return Checked("correct" if found in {read_word(w, key.accents, language) for w in key.words} else "incorrect", "word", basis)
        if isinstance(key, MappingKey):
            pairs = read_mapping(answer)
            expected = frozenset((a.casefold(), b.casefold()) for a, b in key.pairs)
            return Checked("unreadable" if pairs is None else "correct" if pairs == expected else "incorrect", "mapping", basis)
        if isinstance(key, SetKey):
            values = read_set_details(answer, language)
            if values is None:
                return Checked("unreadable", "set", basis)
            if isinstance(values, str) or isinstance(key.values, str):
                verdict = "correct" if values == key.values else "incorrect"
            else:
                verdict = _collections(values, key.values, key.rule, ordered=False)
            return Checked(verdict, "set", basis)
        if isinstance(key, PointKey):
            coords = read_point_details(answer, language)
            return Checked("unreadable" if coords is None else _collections(coords, key.coords, key.rule, ordered=True), "point", basis)
        if isinstance(key, IntervalKey):
            details = read_interval_details(answer, language)
            if details is None:
                return Checked("unreadable", "interval", basis)
            intervals, expected_intervals = _normal_intervals(tuple(interval for interval, _ in details)), _normal_intervals(key.union)
            if intervals is None or expected_intervals is None:
                return Checked("undecided", "interval", basis)
            if len(intervals) != len(expected_intervals):
                return Checked("incorrect", "interval", basis)
            statuses: list[str] = []
            for interval, expected in zip(intervals, expected_intervals):
                if (interval.low.closed, interval.high.closed) != (expected.low.closed, expected.high.closed):
                    return Checked("incorrect", "interval", basis)
                for value, expected_value in ((interval.low.value, expected.low.value), (interval.high.value, expected.high.value)):
                    if value is None or expected_value is None:
                        statuses.append("correct" if value is expected_value else "incorrect")
                        continue
                    decimal_candidates = [d for original, digits in details for v, d in
                                          ((original.low.value, digits[0]), (original.high.value, digits[1]))
                                          if v is not None and d is not None and compare(v, value) == 0]
                    statuses.append(_equal(value, expected_value, key.rule, max(decimal_candidates, default=0)))
            verdict = ("incorrect" if "incorrect" in statuses else "undecided" if "undecided" in statuses
                       else "precision" if "precision" in statuses else "correct")
            return Checked(verdict, "interval", basis)
    except (ValueError, TypeError, OverflowError, ZeroDivisionError, RecursionError):
        return Checked("unreadable", kind, basis)
    return Checked("undecided", "expression", basis, reason="expression_class")


def key_kind(key: object) -> str:
    return {NumberKey: "number", ChoiceKey: "choice", WordKey: "word", MappingKey: "mapping",
            SetKey: "set", PointKey: "point", IntervalKey: "interval"}.get(type(key), "expression")


def check(key: object, answer: str, language: CourseLanguage, basis: Basis = "material") -> Checked:
    """Check a complete answer within the cooperative 50 ms computation budget."""
    kind = key_kind(key)
    token = deadline.set(monotonic() + 0.05)
    try:
        result = _check(key, answer, language, basis)
        check_budget()
        if result.verdict == "unreadable":
            return Checked("unreadable", kind, basis, expected=_EXAMPLES[language][kind])
        return result
    except BudgetExceeded:
        return Checked("undecided", kind, basis, reason="limit")
    except UnsupportedExact:
        return Checked("undecided", kind, basis, reason="expression_class")
    finally:
        deadline.reset(token)
