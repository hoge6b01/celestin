"""Exact, bounded arithmetic for rational numbers, quadratic surds and linear π forms."""

from __future__ import annotations

from fractions import Fraction
from math import isqrt

from app.domain.answers.budget import BudgetExceeded, check_budget
from app.domain.answers.kinds import Exact, PiLinear, Surd, Undefined


def surd(a: Fraction, b: Fraction, c: int) -> Exact:
    """Remove square factors; refuse absurd radicands before trial division."""
    a, b = Fraction(a), Fraction(b)
    if c < 0:
        raise ValueError("negative radicand")
    if c > 10**12:
        raise BudgetExceeded
    if not c or not b:
        return a
    if isqrt(c) ** 2 == c:
        return a + b * isqrt(c)
    factor, n, p = 1, c, 2
    while p * p <= n:
        if p % 128 == 0:
            check_budget()
        while n % (p * p) == 0:
            factor *= p
            n //= p * p
        p += 1
    return Surd(a, b * factor, n)


def add(x: Exact, y: Exact) -> Exact | None:
    if isinstance(x, Undefined) or isinstance(y, Undefined):
        return None
    if isinstance(x, Fraction):
        if isinstance(y, Fraction):
            return x + y
        if isinstance(y, Surd):
            return surd(x + y.a, y.b, y.c)
        return PiLinear(x + y.a, y.b)
    if isinstance(y, Fraction):
        return add(y, x)
    if isinstance(x, Surd) and isinstance(y, Surd) and x.c == y.c:
        return surd(x.a + y.a, x.b + y.b, x.c)
    if isinstance(x, PiLinear) and isinstance(y, PiLinear):
        return PiLinear(x.a + y.a, x.b + y.b)
    return None


def scale(x: Exact, factor: Fraction) -> Exact:
    factor = Fraction(factor)
    if isinstance(x, Fraction):
        return x * factor
    if isinstance(x, Surd):
        return surd(x.a * factor, x.b * factor, x.c)
    if isinstance(x, Undefined):
        return x
    return PiLinear(x.a * factor, x.b * factor)


def multiply(x: Exact, y: Exact) -> Exact | None:
    if isinstance(x, Undefined) or isinstance(y, Undefined):
        return None
    if isinstance(x, Fraction):
        return scale(y, x)
    if isinstance(y, Fraction):
        return scale(x, y)
    if isinstance(x, Surd) and isinstance(y, Surd) and x.c == y.c:
        return surd(x.a * y.a + x.b * y.b * x.c, x.a * y.b + x.b * y.a, x.c)
    if isinstance(x, Surd) and isinstance(y, Surd) and not x.a and not y.a:
        return surd(Fraction(0), x.b * y.b, x.c * y.c)
    return None


def divide(x: Exact, y: Exact) -> Exact | None:
    if isinstance(y, Fraction):
        return scale(x, 1 / y) if y else None
    if isinstance(y, Surd):
        denominator = y.a * y.a - y.b * y.b * y.c
        if not denominator:
            return None
        conjugate = surd(y.a, -y.b, y.c)
        numerator = multiply(x, conjugate)
        return None if numerator is None else scale(numerator, 1 / denominator)
    return None


def _sign(value: Fraction) -> int:
    return (value > 0) - (value < 0)


def _surd_sign(a: Fraction, b: Fraction, c: int) -> int:
    if not b:
        return _sign(a)
    if not a or _sign(a) == _sign(b):
        return _sign(b)
    return _sign(a) * _sign(a * a - b * b * c)


def compare(x: Exact, y: Exact) -> int | None:
    """Return exact ordering, or None when it is not proven (e.g. π versus a surd)."""
    check_budget()
    if isinstance(x, Undefined) or isinstance(y, Undefined):
        return 0 if isinstance(x, Undefined) and isinstance(y, Undefined) else None
    if isinstance(x, PiLinear) or isinstance(y, PiLinear):
        if isinstance(x, Surd) or isinstance(y, Surd):
            return None
        xa, xb = (x.a, x.b) if isinstance(x, PiLinear) else (x, Fraction(0))
        ya, yb = (y.a, y.b) if isinstance(y, PiLinear) else (y, Fraction(0))
        a, b = xa - ya, xb - yb
        if not b:
            return _sign(a)
        # The design's certified rational bounds; never assert an uncertain order.
        pi_low = Fraction(314159265358979323846264338326, 10**29)
        pi_high = Fraction(314159265358979323846264338328, 10**29)
        signs = {_sign(a + b * pi_low), _sign(a + b * pi_high)}
        return signs.pop() if len(signs) == 1 else None
    xa, xb, xc = (x.a, x.b, x.c) if isinstance(x, Surd) else (x, Fraction(0), 2)
    ya, yb, yc = (y.a, y.b, y.c) if isinstance(y, Surd) else (y, Fraction(0), xc)
    a, b, d = xa - ya, xb, -yb
    if not d or xc == yc:
        return _surd_sign(a, b + d, xc)
    left = _surd_sign(a, b, xc)
    right = _sign(d)
    if not left or left == right:
        return right
    squared = _surd_sign(a * a + b * b * xc - d * d * yc, 2 * a * b, xc)
    return left * squared
