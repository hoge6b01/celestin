"""Immutable checking data and results."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isqrt
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.domain.answers.algebra import GuardedRational

Kind = Literal["choice", "number", "expression", "interval", "set", "point", "word", "mapping"]
Basis = Literal["material", "computed", "both"]
Verdict = Literal["correct", "incorrect", "unreadable", "precision", "unit_differs",
                  "form_differs", "form_unchecked", "undecided"]
Form = Literal["unit", "fraction", "reduced", "mixed", "decimal", "scientific", "power",
               "vertex", "factored", "expanded"]
RECORDABLE = ("correct", "incorrect", "precision", "unit_differs", "form_differs")


@dataclass(frozen=True)
class Surd:
    a: Fraction
    b: Fraction
    c: int

    def __new__(cls, a: Fraction, b: Fraction, c: int):
        if not isinstance(c, int) or c < 0:
            raise ValueError("unsupported radicand")
        if c > 10**12:
            from app.domain.answers.budget import BudgetExceeded
            raise BudgetExceeded
        if not b:
            return Fraction(a)
        root = isqrt(c)
        if root * root == c:
            return Fraction(a) + Fraction(b) * root
        return super().__new__(cls)

    def __post_init__(self) -> None:
        from app.domain.answers.budget import check_budget

        c, factor, p = self.c, 1, 2
        while p * p <= c:
            if p % 128 == 0:
                check_budget()
            while c % (p * p) == 0:
                factor *= p
                c //= p * p
            p += 1
        object.__setattr__(self, "a", Fraction(self.a))
        object.__setattr__(self, "b", Fraction(self.b) * factor)
        object.__setattr__(self, "c", c)


@dataclass(frozen=True)
class PiLinear:
    a: Fraction
    b: Fraction

    def __new__(cls, a: Fraction, b: Fraction):
        if not b:
            return Fraction(a)
        return super().__new__(cls)


@dataclass(frozen=True)
class Undefined:
    """A material key explicitly says that the value is not defined."""


UNDEFINED = Undefined()
Exact = Fraction | Surd | PiLinear | Undefined


@dataclass(frozen=True)
class Unit:
    dimension: str
    factor: Fraction
    symbol: str


@dataclass(frozen=True)
class Rule:
    mode: Literal["exact", "tolerance", "round", "approx"] = "exact"
    tolerance: Fraction | None = None
    round: int | None = None


@dataclass(frozen=True)
class Quantity:
    value: Exact
    decimals: int
    unit: Unit | None
    written: str


@dataclass(frozen=True)
class Bound:
    value: Exact | None
    closed: bool


@dataclass(frozen=True)
class Interval:
    low: Bound
    high: Bound


@dataclass(frozen=True)
class ChoiceKey:
    option: str
    options: tuple[str, ...]


@dataclass(frozen=True)
class NumberKey:
    quantity: Quantity
    rule: Rule = Rule()
    form: Form | None = None
    remainder: Fraction | None = None


@dataclass(frozen=True)
class ExpressionKey:
    function: GuardedRational
    variable: str
    form: Form | None = None


@dataclass(frozen=True)
class IntervalKey:
    union: tuple[Interval, ...]
    rule: Rule = Rule()


@dataclass(frozen=True)
class SetKey:
    values: tuple[Exact, ...] | Literal["reals"]
    rule: Rule = Rule()


@dataclass(frozen=True)
class PointKey:
    coords: tuple[Exact, ...]
    rule: Rule = Rule()


@dataclass(frozen=True)
class WordKey:
    words: tuple[str, ...]
    accents: bool = False


@dataclass(frozen=True)
class MappingKey:
    pairs: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class Checked:
    verdict: Verdict
    kind: Kind
    basis: Basis
    expected: str | None = None
    reason: str | None = None
