"""Generate statements and independently computed keys for mathematical variants."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isqrt
import re
from time import monotonic

from app.domain.answers.algebra import (
    GuardedRational, IsolatedRoot, NotAlgebraic, Polynomial, isolate_roots, parse_rational,
    quadratic_roots, rational_factors, root_count, gcd, round_exact, round_isolated, round_rational, square_free,
)
from app.domain.answers.budget import BudgetExceeded, check_budget, deadline
from app.domain.answers.exact import add, compare, multiply, scale, surd
from app.domain.answers.kinds import UNDEFINED, Bound, Exact, Interval, IntervalKey, NumberKey, PiLinear, Quantity, Rule, SetKey, Surd
from app.domain.answers.readers import UnsupportedExact, _expression_value, read_number
from app.domain.expression import ExprError, parse
from app.domain.language import CourseLanguage, by_language
from app.domain.notation import THOUSANDS_DOT


@dataclass(frozen=True)
class Evaluate:
    expression: str
    variable: str
    at: str


@dataclass(frozen=True)
class Solve:
    relation: str
    variable: str


@dataclass(frozen=True)
class NotCheckable:
    reason: str


_EVALUATE = by_language(fr="Calcule {expression} pour {variable} = {at}.",
                        en="Evaluate {expression} for {variable} = {at}.",
                        nl="Bereken {expression} voor {variable} = {at}.",
                        de="Berechne {expression} für {variable} = {at}.")
_SOLVE = by_language(fr="Résous : {relation}.", en="Solve: {relation}.",
                     nl="Los op: {relation}.", de="Löse: {relation}.")
_ROUND_DECIMALS = by_language(fr="Arrondis à {digits} décimales.", en="Round to {digits} decimal places.",
                              nl="Rond af op {digits} decimalen.", de="Runde auf {digits} Nachkommastellen.")
_ROUND_INTEGER = by_language(fr="Arrondis à l'unité.", en="Round to the nearest integer.",
                             nl="Rond af op een geheel getal.", de="Runde auf eine ganze Zahl.")
_ROUND_PLACE = by_language(fr="Arrondis au multiple de {place} le plus proche.", en="Round to the nearest {place}.",
                           nl="Rond af op het dichtstbijzijnde veelvoud van {place}.", de="Runde auf das nächste Vielfache von {place}.")
_TOLERANCE = by_language(fr="Tolérance : ±{value}.", en="Tolerance: ±{value}.",
                         nl="Tolerantie: ±{value}.", de="Toleranz: ±{value}.")
_ROUND_NAMED = by_language(fr={-1: "Arrondis à la dizaine près.", -2: "Arrondis à la centaine près.",
                               -3: "Arrondis au millier près."}, en={}, nl={}, de={})
_DECIMAL_COMMA = by_language(fr=True, en=False, nl=True, de=True)
_GROUPED_POINT = by_language(fr=False, en=False, nl=False, de=True)


def _display_math(text: str, language: CourseLanguage, *, grouped: bool = False) -> str:
    """Show the task's operators and decimal separators in the course's notation."""
    text = text.replace("*", "·")
    if not _DECIMAL_COMMA[language]:
        return text

    def number(match: re.Match[str]) -> str:
        written = match.group()
        if grouped and _GROUPED_POINT[language] and THOUSANDS_DOT.fullmatch(written):
            return written
        return written.replace(".", ",")

    return re.sub(r"(?<![\d.,])\d+(?:[.,]\d+)*", number, text)


def task_statement(task: Evaluate | Solve, rule: Rule, language: CourseLanguage) -> str:
    if isinstance(task, Evaluate):
        statement = _EVALUATE[language].format(expression=_display_math(task.expression, language), variable=task.variable,
                                                at=_display_math(task.at, language, grouped=True))
    else:
        statement = _SOLVE[language].format(relation=_display_math(task.relation, language))
    if rule.mode in ("round", "approx") and rule.round is not None:
        if rule.round > 0:
            statement += " " + _ROUND_DECIMALS[language].format(digits=rule.round)
        elif rule.round == 0:
            statement += " " + _ROUND_INTEGER[language]
        elif rule.round >= -100:
            statement += " " + _ROUND_NAMED[language].get(rule.round, _ROUND_PLACE[language].format(place=10 ** -rule.round))
    elif rule.mode == "tolerance" and rule.tolerance is not None:
        statement += " " + _TOLERANCE[language].format(value=rule.tolerance)
    return statement


def _number_node(value: Fraction) -> tuple:
    if value.denominator == 1:
        return ("num", str(value.numerator))
    return ("bin", "/", ("num", str(value.numerator)), ("num", str(value.denominator)))


def _exact_node(value: Exact) -> tuple | None:
    if isinstance(value, Fraction):
        return _number_node(value)
    if isinstance(value, Surd):
        irrational = ("call", "sqrt", _number_node(Fraction(value.c)))
    elif isinstance(value, PiLinear):
        irrational = ("num", "π", "π")
    else:
        return None
    return ("bin", "+", _number_node(value.a), ("bin", "*", _number_node(value.b), irrational))


def _division_by_zero(node: tuple) -> bool:
    if node[0] == "bin" and node[1] == "/":
        return _expression_value(node[3]) == 0 or _division_by_zero(node[2]) or _division_by_zero(node[3])
    if node[0] == "bin" and node[1] == "^":
        exponent = _expression_value(node[3])
        if isinstance(exponent, Fraction) and exponent < 0 and _expression_value(node[2]) == 0:
            return True
    return any(_division_by_zero(item) for item in node[1:] if isinstance(item, tuple))


def _interval_value(node: tuple, precision: int) -> tuple[Fraction, Fraction] | None:
    """Rational enclosure of a closed numeric AST; never use sampled values as proof."""
    check_budget()
    kind = node[0]
    if kind == "num":
        if len(node) == 3:
            if node[2] not in ("pi", "π"):
                return None
            return (Fraction(314159265358979323846264338326, 10**29),
                    Fraction(314159265358979323846264338328, 10**29))
        value = Fraction(node[1].replace(",", "."))
        return value, value
    if kind == "neg":
        value = _interval_value(node[1], precision)
        return None if value is None else (-value[1], -value[0])
    if kind == "call" and node[1] == "sqrt":
        value = _interval_value(node[2], precision)
        if value is None or value[0] < 0:
            return None
        scale = 10**precision

        def bounds(x: Fraction) -> tuple[Fraction, Fraction]:
            floor = isqrt(x.numerator * scale * scale // x.denominator)
            low = Fraction(floor, scale)
            return low, low if low * low == x else Fraction(floor + 1, scale)

        return bounds(value[0])[0], bounds(value[1])[1]
    if kind != "bin":
        return None
    left, right = _interval_value(node[2], precision), _interval_value(node[3], precision)
    if left is None or right is None:
        return None
    if node[1] == "+":
        return left[0] + right[0], left[1] + right[1]
    if node[1] == "-":
        return left[0] - right[1], left[1] - right[0]

    def product(a: tuple[Fraction, Fraction], b: tuple[Fraction, Fraction]) -> tuple[Fraction, Fraction]:
        products = (a[0] * b[0], a[0] * b[1], a[1] * b[0], a[1] * b[1])
        return min(products), max(products)

    if node[1] == "*":
        return product(left, right)
    if node[1] == "/":
        if right[0] <= 0 <= right[1]:
            return None
        return product(left, (1 / right[1], 1 / right[0]))
    if node[1] == "^" and right[0] == right[1] and right[0].denominator == 1:
        exponent = right[0].numerator
        if abs(exponent) > 24:
            raise BudgetExceeded
        result = (Fraction(1), Fraction(1))
        for _ in range(abs(exponent)):
            result = product(result, left)
        if exponent < 0:
            if result[0] <= 0 <= result[1]:
                return None
            result = (1 / result[1], 1 / result[0])
        return result
    return None


def _certified_value(node: tuple, digits: int) -> Fraction | None:
    for precision in range(1, 201):
        check_budget()
        bounds = _interval_value(node, precision)
        if bounds is None:
            return None
        low, high = (round_rational(bound, digits) for bound in bounds)
        if low == high:
            return low
    return None


def _apply_rounding(value: Exact, rule: Rule) -> Exact | None:
    if rule.mode in ("round", "approx") and rule.round is not None and value is not UNDEFINED:
        return round_exact(value, rule.round)
    return value


def _substitute(node: tuple, replacement: tuple) -> tuple:
    if node[0] == "var":
        return replacement
    return tuple(_substitute(item, replacement) if isinstance(item, tuple) else item for item in node)


def _evaluate(task: Evaluate, kind: str, rule: Rule, language: CourseLanguage) -> NumberKey | NotCheckable:
    if kind != "number":
        return NotCheckable("kind_mismatch")
    point = read_number(task.at, language)
    if point is None or point.quantity.unit is not None:
        return NotCheckable("parse")
    replacement = _exact_node(point.quantity.value)
    if replacement is None:
        return NotCheckable("irrational")
    tree = parse(task.expression, frozenset({task.variable}), exact=True, language=language)
    substituted = _substitute(tree, replacement)
    if _division_by_zero(substituted):
        return NumberKey(Quantity(UNDEFINED, 0, None, ""), rule)
    value = _expression_value(substituted)
    if value is None:
        if rule.mode not in ("round", "approx") or rule.round is None:
            return NotCheckable("irrational")
        value = _certified_value(substituted, rule.round)
        if value is None:
            return NotCheckable("boundary")
    value = _apply_rounding(value, rule)
    if value is None:
        return NotCheckable("boundary")
    return NumberKey(Quantity(value, max(0, rule.round or 0), None, ""), rule)


def _poly_at_exact(poly: Polynomial, value: Exact) -> Exact | None:
    result: Exact = Fraction(0)
    for coefficient in reversed(poly.coefficients):
        result = multiply(result, value)
        if result is None:
            return None
        result = add(result, coefficient)
        if result is None:
            return None
    return result


def _root_is_guarded(root: Exact | IsolatedRoot, guard: Polynomial) -> bool | None:
    if isinstance(root, IsolatedRoot):
        shared = gcd(root.polynomial, guard)
        if shared.degree == 0:
            return False
        if shared.at(root.low) == 0 or shared.at(root.high) == 0:
            return None
        return root_count(shared, root.low, root.high) > 0
    value = _poly_at_exact(guard, root)
    if value is None:
        return None
    comparison = compare(value, Fraction(0))
    return None if comparison is None else comparison == 0


def _roots(poly: Polynomial, *, pure_power: bool = False) -> list[tuple[Exact | IsolatedRoot, IsolatedRoot]]:
    intervals = isolate_roots(poly, pure_power=pure_power)
    factors, remainder = rational_factors(poly)
    known: list[Exact] = [value for value, _ in factors]
    simple = square_free(remainder) if remainder.degree else remainder
    if simple.degree <= 2 and simple.degree > 0:
        known.extend(value for value, _ in quadratic_roots(simple))
    if poly.degree == 4 and poly.coefficients[1] == poly.coefficients[3] == 0:
        substitution = Polynomial((poly.coefficients[0], poly.coefficients[2], poly.coefficients[4]))
        for value, _ in quadratic_roots(substitution):
            if isinstance(value, Fraction) and value >= 0:
                root = surd(Fraction(0), Fraction(1, value.denominator), value.numerator * value.denominator)
                known.extend((scale(root, Fraction(-1)), root))
    roots = []
    for interval in intervals:
        matched: Exact | IsolatedRoot = interval
        for value in known:
            left, right = compare(value, interval.low), compare(value, interval.high)
            if left is not None and right is not None and left > 0 and right < 0:
                matched = value
                break
        roots.append((matched, interval))
    return roots


def _pure_power(left: str, right: str, variable: str, language: CourseLanguage) -> bool:
    """Recognise precisely x^n = c, with an integer exponent and rational c."""
    tree = parse(left, frozenset({variable}), exact=True, language=language)
    if tree[0] != "bin" or tree[1] != "^" or tree[2][0] != "var":
        return False
    exponent = _expression_value(tree[3])
    value = read_number(right, language)
    return isinstance(exponent, Fraction) and exponent.denominator == 1 and value is not None and isinstance(value.quantity.value, Fraction)


def _solve(task: Solve, kind: str, rule: Rule, language: CourseLanguage) -> NumberKey | SetKey | IntervalKey | NotCheckable:
    match = re.fullmatch(r"\s*(.+?)\s*(<=|>=|≤|≥|=|<|>)\s*(.+?)\s*", task.relation)
    if not match:
        return NotCheckable("parse")
    left_text, operator, right_text = match.groups()
    left = parse_rational(left_text, language, task.variable)
    right = parse_rational(right_text, language, task.variable)
    relation = GuardedRational(left.numerator * right.denominator - right.numerator * left.denominator,
                               left.denominator * right.denominator, left.guards + right.guards)
    poly = relation.numerator
    if operator != "=" and relation.denominator.degree:
        return NotCheckable("not_polynomial")
    if poly.degree == 0:
        if operator == "=":
            if kind == "number":
                return NotCheckable("no_unique_number")
            if kind != "set":
                return NotCheckable("kind_mismatch")
            if not poly.zero:
                return SetKey((), rule)
            if any(root_count(guard) for guard in relation.guards):
                return NotCheckable("boundary")
            return SetKey("reals", rule)
        if kind != "interval":
            return NotCheckable("kind_mismatch")
        if any(root_count(guard) for guard in relation.guards):
            return NotCheckable("not_polynomial")
        value = poly.coefficients[0] * relation.denominator.coefficients[0]
        accepted = {"<": value < 0, "<=": value <= 0, "≤": value <= 0,
                    ">": value > 0, ">=": value >= 0, "≥": value >= 0}[operator]
        return IntervalKey((Interval(Bound(None, False), Bound(None, False)),) if accepted else (), rule)
    pure = operator == "=" and _pure_power(left_text, right_text, task.variable, language)
    if poly.degree > 4 and not pure:
        return NotCheckable("degree")
    roots = _roots(poly, pure_power=pure)
    usable: list[tuple[Exact | IsolatedRoot, IsolatedRoot]] = []
    for root, interval in roots:
        statuses = [_root_is_guarded(root, guard) for guard in relation.guards]
        if None in statuses:
            return NotCheckable("boundary")
        if True not in statuses:
            usable.append((root, interval))
    if operator == "=":
        if kind not in ("number", "set"):
            return NotCheckable("kind_mismatch")
        if kind == "number" and len(usable) != 1:
            return NotCheckable("no_unique_number")
        values: list[Exact] = []
        for root, _ in usable:
            if isinstance(root, IsolatedRoot):
                if rule.mode not in ("round", "approx") or rule.round is None:
                    return NotCheckable("irrational")
                root = round_isolated(root, rule.round)
            root = _apply_rounding(root, rule)
            if root is None:
                return NotCheckable("boundary")
            if values:
                order = compare(values[-1], root)
                if order is None or order >= 0:
                    return NotCheckable("boundary")
            values.append(root)
        if kind == "number":
            return NumberKey(Quantity(values[0], max(0, rule.round or 0), None, ""), rule)
        return SetKey(tuple(values), rule)
    if kind != "interval":
        return NotCheckable("kind_mismatch")
    if any(guard.degree for guard in relation.guards):
        return NotCheckable("not_polynomial")
    values = []
    for root, _ in roots:
        if isinstance(root, IsolatedRoot):
            if rule.mode not in ("round", "approx") or rule.round is None:
                return NotCheckable("irrational")
            root = round_isolated(root, rule.round)
        root = _apply_rounding(root, rule)
        if root is None:
            return NotCheckable("boundary")
        if values:
            order = compare(values[-1], root)
            if order is None or order >= 0:
                return NotCheckable("boundary")
        values.append(root)
    intervals = [entry[1] for entry in roots]
    sample_points = ([intervals[0].low - 1] +
                     [(a.high + b.low) / 2 for a, b in zip(intervals, intervals[1:])] +
                     [intervals[-1].high + 1]) if intervals else [Fraction(0)]
    positive = operator in (">", ">=", "≥")
    inclusive = operator in ("<=", ">=", "≤", "≥")
    denominator_sign = relation.denominator.coefficients[0]
    selected = [(poly.at(point) * denominator_sign > 0) == positive for point in sample_points]
    union: list[Interval] = []
    for i, selected_part in enumerate(selected):
        if selected_part:
            union.append(Interval(Bound(None, False) if i == 0 else Bound(values[i - 1], inclusive),
                                  Bound(None, False) if i == len(values) else Bound(values[i], inclusive)))
    if inclusive:
        for i, value in enumerate(values):
            if not selected[i] and not selected[i + 1]:
                union.append(Interval(Bound(value, True), Bound(value, True)))
    return IntervalKey(tuple(union), rule)


def task_key(task: Evaluate | Solve, kind: str, rule: Rule, language: CourseLanguage) -> NumberKey | SetKey | IntervalKey | NotCheckable:
    token = deadline.set(monotonic() + 0.05)
    try:
        if rule.mode in ("round", "approx"):
            if rule.round is None:
                return NotCheckable("boundary")
            if abs(rule.round) > 100:
                return NotCheckable("size")
        if rule.mode == "tolerance" and (rule.tolerance is None or rule.tolerance < 0):
            return NotCheckable("boundary")
        result = _evaluate(task, kind, rule, language) if isinstance(task, Evaluate) else _solve(task, kind, rule, language)
        check_budget()
        return result
    except BudgetExceeded:
        return NotCheckable("size")
    except UnsupportedExact:
        return NotCheckable("irrational")
    except NotAlgebraic as error:
        reason = str(error)
        return NotCheckable({"zero divisor": "undefined", "variables": "variables", "unsupported expression": "not_polynomial"}.get(reason, "parse"))
    except (ExprError, ValueError, ZeroDivisionError, RecursionError):
        return NotCheckable("parse")
    finally:
        deadline.reset(token)
