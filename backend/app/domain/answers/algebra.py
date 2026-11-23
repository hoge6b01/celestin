"""Bounded exact polynomial and guarded-rational algebra."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, gcd as integer_gcd, isqrt, lcm
import re

from app.domain.answers.budget import BudgetExceeded, check_budget
from app.domain.answers.exact import surd
from app.domain.answers.kinds import Exact, PiLinear, Surd
from app.domain.expression import ExprError, parse
from app.domain.language import CourseLanguage, by_language

MAX_DEGREE = 24
MAX_COEFFICIENTS = 64
MAX_COEFFICIENT = 10**12
DOMAIN_WORDS = by_language(fr="pour", en="for", nl="voor", de="für")


class NotAlgebraic(Exception):
    """The expression cannot be established in the supported rational class."""


class NotReadable(NotAlgebraic):
    """The submitted expression is not syntactically readable."""


@dataclass(frozen=True, init=False)
class Polynomial:
    coefficients: tuple[Fraction, ...]

    def __init__(self, coefficients: tuple[Fraction, ...] | list[Fraction]):
        values = [Fraction(c) for c in coefficients] or [Fraction(0)]
        while len(values) > 1 and not values[-1]:
            values.pop()
        if len(values) > MAX_COEFFICIENTS or len(values) - 1 > MAX_DEGREE:
            raise BudgetExceeded
        if any(abs(c.numerator) > MAX_COEFFICIENT or c.denominator > MAX_COEFFICIENT for c in values):
            raise BudgetExceeded
        object.__setattr__(self, "coefficients", tuple(values))

    @property
    def degree(self) -> int:
        return len(self.coefficients) - 1

    @property
    def zero(self) -> bool:
        return self.coefficients == (0,)

    def __add__(self, other: Polynomial) -> Polynomial:
        n = max(len(self.coefficients), len(other.coefficients))
        return Polynomial([(self.coefficients[i] if i < len(self.coefficients) else 0) +
                           (other.coefficients[i] if i < len(other.coefficients) else 0) for i in range(n)])

    def __neg__(self) -> Polynomial:
        return Polynomial([-c for c in self.coefficients])

    def __sub__(self, other: Polynomial) -> Polynomial:
        return self + -other

    def __mul__(self, other: Polynomial) -> Polynomial:
        check_budget()
        if self.zero or other.zero:
            return ZERO
        if self.degree + other.degree > MAX_DEGREE:
            raise BudgetExceeded
        out = [Fraction(0)] * (len(self.coefficients) + len(other.coefficients) - 1)
        for i, a in enumerate(self.coefficients):
            for j, b in enumerate(other.coefficients):
                out[i + j] += a * b
        return Polynomial(out)

    def __pow__(self, power: int) -> Polynomial:
        if power < 0 or (not self.zero and self.degree * power > MAX_DEGREE):
            raise BudgetExceeded
        result, base = ONE, self
        while power:
            check_budget()
            if power & 1:
                result = result * base
            power //= 2
            if power:
                base = base * base
        return result

    def derivative(self) -> Polynomial:
        return Polynomial([i * c for i, c in enumerate(self.coefficients)][1:])

    def at(self, x: Fraction) -> Fraction:
        result = Fraction(0)
        for coefficient in reversed(self.coefficients):
            result = result * x + coefficient
        return result

    def divmod(self, divisor: Polynomial) -> tuple[Polynomial, Polynomial]:
        if divisor.zero:
            raise NotAlgebraic("zero divisor")
        remainder = list(self.coefficients)
        quotient = [Fraction(0)] * max(1, self.degree - divisor.degree + 1)
        while len(remainder) - 1 >= divisor.degree and any(remainder):
            check_budget()
            offset = len(remainder) - 1 - divisor.degree
            factor = remainder[-1] / divisor.coefficients[-1]
            quotient[offset] = factor
            for i, coefficient in enumerate(divisor.coefficients):
                remainder[i + offset] -= factor * coefficient
            while len(remainder) > 1 and not remainder[-1]:
                remainder.pop()
        return Polynomial(quotient), Polynomial(remainder)


ZERO = Polynomial((Fraction(0),))
ONE = Polynomial((Fraction(1),))
X = Polynomial((Fraction(0), Fraction(1)))


def gcd(a: Polynomial, b: Polynomial) -> Polynomial:
    while not b.zero:
        check_budget()
        _, remainder = a.divmod(b)
        a, b = b, remainder
    if a.zero:
        return ZERO
    return Polynomial([c / a.coefficients[-1] for c in a.coefficients])


def square_free(poly: Polynomial) -> Polynomial:
    if poly.zero:
        raise NotAlgebraic("zero polynomial")
    divisor = gcd(poly, poly.derivative())
    result, remainder = poly.divmod(divisor)
    if not remainder.zero:
        raise NotAlgebraic("inexact division")
    return result


def sturm(poly: Polynomial) -> tuple[Polynomial, ...]:
    """Sturm sequence of the square-free part, without floating-point arithmetic."""
    first = square_free(poly)
    if first.degree == 0:
        return (first,)
    sequence = [first, first.derivative()]
    while not sequence[-1].zero:
        check_budget()
        _, remainder = sequence[-2].divmod(sequence[-1])
        if remainder.zero:
            break
        sequence.append(-remainder)
    return tuple(sequence)


def variations(sequence: tuple[Polynomial, ...], point: Fraction | None, *, positive: bool = True) -> int:
    signs = []
    for poly in sequence:
        if point is None:
            value = poly.coefficients[-1] * (-1 if not positive and poly.degree % 2 else 1)
        else:
            value = poly.at(point)
        if value:
            signs.append(1 if value > 0 else -1)
    return sum(a != b for a, b in zip(signs, signs[1:]))


def root_count(poly: Polynomial, low: Fraction | None = None, high: Fraction | None = None) -> int:
    sequence = sturm(poly)
    return variations(sequence, low, positive=False) - variations(sequence, high, positive=True)


@dataclass(frozen=True)
class IsolatedRoot:
    polynomial: Polynomial
    low: Fraction
    high: Fraction
    multiplicity: int = 1


def isolate_roots(poly: Polynomial, *, pure_power: bool = False) -> tuple[IsolatedRoot, ...]:
    """Isolate all distinct real roots, retaining multiplicity and validating the count."""
    if poly.degree > 4 and not pure_power:
        raise BudgetExceeded
    simple = square_free(poly)
    if simple.degree == 0:
        return ()
    bound = 2 + ceil(max((abs(c / simple.coefficients[-1]) for c in simple.coefficients[:-1]), default=0))
    low, high = Fraction(-bound), Fraction(bound)
    while simple.at(low) == 0 or simple.at(high) == 0:
        low -= 1
        high += 1
    expected = root_count(simple)
    pending = [(low, high, expected, 0)]
    result: list[IsolatedRoot] = []
    while pending:
        check_budget()
        a, b, count, steps = pending.pop()
        if not count:
            continue
        if count == 1:
            multiplicity, repeated = 1, gcd(poly, poly.derivative())
            while not repeated.zero and repeated.degree > 0:
                if repeated.at(a) == 0 or repeated.at(b) == 0:
                    raise NotAlgebraic("root boundary")
                if root_count(repeated, a, b) == 0:
                    break
                multiplicity += 1
                repeated = gcd(repeated, repeated.derivative())
            result.append(IsolatedRoot(simple, a, b, multiplicity))
            continue
        if steps >= 200:
            raise BudgetExceeded
        split = (a + b) / 2
        # Avoid a root as a split point: endpoint conventions must not lose it.
        for _ in range(200):
            if simple.at(split) != 0:
                break
            split = (a + split) / 2
        else:
            raise BudgetExceeded
        left = root_count(simple, a, split)
        right = root_count(simple, split, b)
        if left + right != count:
            raise NotAlgebraic("root count changed")
        pending.extend(((split, b, right, steps + 1), (a, split, left, steps + 1)))
    if len(result) != expected:
        raise NotAlgebraic("incomplete roots")
    return tuple(sorted(result, key=lambda root: root.low))


def _divisors(value: int) -> tuple[int, ...]:
    value = abs(value)
    if not value or value > 10**6:
        raise BudgetExceeded
    result: set[int] = set()
    for candidate in range(1, isqrt(value) + 1):
        check_budget()
        if value % candidate == 0:
            result.add(candidate)
            result.add(value // candidate)
    return tuple(sorted(result))


def rational_factors(poly: Polynomial) -> tuple[tuple[tuple[Fraction, int], ...], Polynomial]:
    """Extract rational roots by the bounded rational root theorem."""
    roots: list[tuple[Fraction, int]] = []
    remainder = poly
    while remainder.degree:
        check_budget()
        if remainder.coefficients[0] == 0:
            candidates = (Fraction(0),)
        else:
            denominator = lcm(*(coefficient.denominator for coefficient in remainder.coefficients))
            coefficients = [int(coefficient * denominator) for coefficient in remainder.coefficients]
            common = 0
            for coefficient in coefficients:
                common = integer_gcd(common, abs(coefficient))
            coefficients = [coefficient // common for coefficient in coefficients]
            if max(map(abs, coefficients)) > 10**6:
                break
            numerators, denominators = _divisors(coefficients[0]), _divisors(coefficients[-1])
            candidates = tuple({Fraction(sign * p, q) for p in numerators for q in denominators for sign in (-1, 1)})
        found = next((candidate for candidate in candidates if remainder.at(candidate) == 0), None)
        if found is None:
            break
        divisor = Polynomial((-found, Fraction(1)))
        multiplicity = 0
        while remainder.degree and remainder.at(found) == 0:
            quotient, rem = remainder.divmod(divisor)
            if not rem.zero:
                raise NotAlgebraic("inexact rational factor")
            multiplicity += 1
            remainder = quotient
        roots.append((found, multiplicity))
    return tuple(sorted(roots)), remainder


def quadratic_roots(poly: Polynomial) -> tuple[tuple[Exact, int], ...]:
    if poly.degree == 1:
        return ((-poly.coefficients[0] / poly.coefficients[1], 1),)
    if poly.degree != 2:
        raise NotAlgebraic("not quadratic")
    c, b, a = poly.coefficients
    discriminant = b * b - 4 * a * c
    if discriminant < 0:
        return ()
    if not discriminant:
        return ((-b / (2 * a), 2),)
    # sqrt(n/d) = sqrt(n*d)/d; normalise without any float approximation.
    root = surd(Fraction(0), Fraction(1, discriminant.denominator),
                discriminant.numerator * discriminant.denominator)
    from app.domain.answers.exact import add, scale
    first = add(-b / (2 * a), scale(root, Fraction(-1, 1) / (2 * a)))
    second = add(-b / (2 * a), scale(root, Fraction(1, 1) / (2 * a)))
    if first is None or second is None:
        raise NotAlgebraic("quadratic root")
    return ((first, 1), (second, 1))


def round_rational(value: Fraction, digits: int) -> Fraction:
    if abs(digits) > 100:
        raise BudgetExceeded
    factor = Fraction(10) ** digits
    value *= factor
    sign = -1 if value < 0 else 1
    value = abs(value)
    return Fraction(sign * ((2 * value.numerator + value.denominator) // (2 * value.denominator)), 1) / factor


def round_exact(value: Exact, digits: int) -> Fraction | None:
    if isinstance(value, Fraction):
        return round_rational(value, digits)
    if isinstance(value, PiLinear):
        bounds = (Fraction(314159265358979323846264338326, 10**29),
                  Fraction(314159265358979323846264338328, 10**29))
        rounded = {round_rational(value.a + value.b * bound, digits) for bound in bounds}
        return rounded.pop() if len(rounded) == 1 else None
    if isinstance(value, Surd):
        for precision in range(1, 201):
            check_budget()
            scale = 10**precision
            lower = Fraction(isqrt(value.c * scale * scale), scale)
            upper = lower + Fraction(1, scale)
            rounded = {round_rational(value.a + value.b * bound, digits) for bound in (lower, upper)}
            if len(rounded) == 1:
                return rounded.pop()
    return None


def round_isolated(root: IsolatedRoot, digits: int) -> Fraction:
    low, high = root.low, root.high
    factor = Fraction(10) ** digits
    for _ in range(200):
        check_budget()
        lower, upper = round_rational(low, digits), round_rational(high, digits)
        if lower == upper:
            return lower
        boundary = (Fraction((low * factor).__floor__()) + Fraction(1, 2)) / factor
        if low < boundary < high and root.polynomial.at(boundary) == 0:
            return round_rational(boundary, digits)
        middle = (low + high) / 2
        if root.polynomial.at(middle) == 0:
            return round_rational(middle, digits)
        if root_count(root.polynomial, low, middle):
            high = middle
        else:
            low = middle
    raise BudgetExceeded


@dataclass(frozen=True)
class GuardedRational:
    numerator: Polynomial
    denominator: Polynomial
    guards: tuple[Polynomial, ...] = ()

    def __post_init__(self) -> None:
        if self.denominator.zero or any(guard.zero for guard in self.guards):
            raise NotAlgebraic("zero divisor")


def from_ast(node: tuple) -> GuardedRational:
    check_budget()
    kind = node[0]
    if kind == "num" and len(node) == 2:
        return GuardedRational(Polynomial((Fraction(node[1].replace(",", ".")),)), ONE)
    if kind == "var":
        return GuardedRational(X, ONE)
    if kind == "neg":
        inner = from_ast(node[1])
        return GuardedRational(-inner.numerator, inner.denominator, inner.guards)
    if kind != "bin":
        raise NotAlgebraic("unsupported expression")
    op = node[1]
    left, right = from_ast(node[2]), from_ast(node[3])
    guards = left.guards + right.guards
    if op == "+":
        return GuardedRational(left.numerator * right.denominator + right.numerator * left.denominator,
                               left.denominator * right.denominator, guards)
    if op == "-":
        return GuardedRational(left.numerator * right.denominator - right.numerator * left.denominator,
                               left.denominator * right.denominator, guards)
    if op == "*":
        return GuardedRational(left.numerator * right.numerator, left.denominator * right.denominator, guards)
    if op == "/":
        return GuardedRational(left.numerator * right.denominator, left.denominator * right.numerator,
                               guards + (right.numerator,))
    if op == "^":
        if right.numerator.degree or right.denominator.degree or right.denominator.zero:
            raise NotAlgebraic("nonconstant exponent")
        power = right.numerator.coefficients[0] / right.denominator.coefficients[0]
        if power.denominator != 1:
            raise NotAlgebraic("noninteger exponent")
        n = power.numerator
        if abs(n) > MAX_DEGREE:
            raise BudgetExceeded
        if n < 0:
            return GuardedRational(left.denominator ** -n, left.numerator ** -n, guards + (left.numerator,))
        return GuardedRational(left.numerator ** n, left.denominator ** n, guards)
    raise NotAlgebraic("unsupported operator")


def parse_rational(text: str, language: CourseLanguage, variable: str = "x") -> GuardedRational:
    try:
        statement = text.strip()
        exclusions: list[Fraction] = []
        annotation = re.fullmatch(rf"(.+?)\s+{DOMAIN_WORDS[language]}\s+{re.escape(variable)}\s*(?:≠|!=)\s*(.+)", statement, re.I)
        domain = re.fullmatch(r"(.+?)\s*;\s*[dD]\s*=\s*(?:ℝ|R)\s*(?:\\|∖)\s*\{([^{}]+)\}\s*", statement)
        if annotation or domain:
            found = annotation or domain
            statement = found.group(1).strip()
            from app.domain.answers.readers import SET_SEPARATOR, read_number
            listed = found.group(2)
            if domain and SET_SEPARATOR[language] == "," and re.search(r",\d{3}(?!\d)", listed):
                raise NotAlgebraic("ambiguous domain")
            separator = ";" if ";" in listed else SET_SEPARATOR[language]
            for part in listed.split(separator):
                value = read_number(part.strip(), language)
                if value is None or value.quantity.unit is not None or not isinstance(value.quantity.value, Fraction):
                    raise NotAlgebraic("unsupported domain")
                exclusions.append(value.quantity.value)
        expression = from_ast(parse(statement, frozenset({variable}), exact=True, language=language))
        extra = tuple(X - Polynomial((value,)) for value in exclusions)
        return GuardedRational(expression.numerator, expression.denominator, expression.guards + extra)
    except ExprError as error:
        if error.code == "depth":
            raise BudgetExceeded from error
        if error.code in ("unknown_name", "variables"):
            raise NotAlgebraic("variables") from error
        raise NotReadable("parse") from error
    except (ValueError, ZeroDivisionError, RecursionError) as error:
        raise NotAlgebraic("parse") from error


def _guard_product(guards: tuple[Polynomial, ...]) -> Polynomial:
    result = ONE
    for guard in guards:
        check_budget()
        result = result * guard
    return square_free(result)


def domains_equal(left: GuardedRational, right: GuardedRational) -> bool:
    """Prove equality of real exclusion sets by gcd and exact Sturm root counts."""
    a, b = _guard_product(left.guards), _guard_product(right.guards)
    shared = gcd(a, b)
    return root_count(a) == root_count(b) == root_count(shared)


def values_equal(left: GuardedRational, right: GuardedRational) -> bool:
    return left.numerator * right.denominator == right.numerator * left.denominator
