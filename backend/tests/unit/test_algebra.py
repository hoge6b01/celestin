from fractions import Fraction as F

import pytest

from app.domain.answers.algebra import NotAlgebraic, Polynomial, domains_equal, gcd, isolate_roots, parse_rational, quadratic_roots, rational_factors, root_count, round_exact, round_isolated, square_free
from app.domain.answers.budget import BudgetExceeded
from app.domain.answers.kinds import ExpressionKey, NumberKey, PiLinear, Quantity, Rule, Surd
from app.domain.answers.check import check


def test_division_and_negative_power_preserve_domain_guards():
    rational = parse_rational("x/x", "en")
    assert rational.numerator == rational.denominator == Polynomial([0, 1])
    assert rational.guards == (Polynomial([0, 1]),)
    assert parse_rational("x⁻²", "en").guards == (Polynomial([0, 1]),)
    with pytest.raises(NotAlgebraic):
        parse_rational("1/(x-x)", "en")


def test_polynomial_gcd_square_free_and_limits():
    p = Polynomial([-1, 1])
    assert gcd(p * p, p) == p
    assert square_free(p * p) == p
    with pytest.raises(BudgetExceeded):
        parse_rational("x^25", "en")
    with pytest.raises(BudgetExceeded):
        Polynomial([10**12 + 1])


def test_sturm_counts_and_isolates_close_and_repeated_roots():
    a = Polynomial([-1, 1])
    b = Polynomial([-F(10001, 10000), 1])
    poly = a * a * b
    roots = isolate_roots(poly)
    assert root_count(poly) == 2 and len(roots) == 2
    assert roots[0].high <= roots[1].low
    assert roots[0].multiplicity == 2 and roots[1].multiplicity == 1
    assert sum(root_count(poly, root.low, root.high) for root in roots) == 2
    assert isolate_roots(Polynomial([1, 0, 1])) == ()


def test_rational_factors_and_quadratic_surds():
    polynomial = Polynomial([-2, 1]) * Polynomial([-2, 0, 1])
    roots, rest = rational_factors(polynomial)
    assert roots == ((F(2), 1),) and rest == Polynomial([-2, 0, 1])
    assert quadratic_roots(rest) == ((Surd(F(0), F(-1), 2), 1), (Surd(F(0), F(1), 2), 1))


def test_domain_equality_requires_proven_exclusions():
    key = ExpressionKey(parse_rational("(x²-1)/(x-1)", "de"), "x")
    assert check(key, "x+1", "de").verdict == "undecided"
    assert check(key, "x+1 für x ≠ 1", "de").verdict == "correct"
    assert check(key, "x+1; D = ℝ \\ {1}", "de").verdict == "correct"
    assert domains_equal(parse_rational("x", "de"), parse_rational("x(x²+1)/(x²+1)", "de"))
    assert check(ExpressionKey(parse_rational("x", "de"), "x"), "x+1", "de").verdict == "incorrect"
    key = ExpressionKey(parse_rational("1/((x-1)*(x-2))", "en"), "x")
    assert check(key, "1/((x-1)*(x-2)); D = ℝ \\ {1, 2}", "en").verdict == "correct"


def test_certified_rounding_of_pi_surds_and_isolated_roots():
    assert round_exact(PiLinear(F(0), F(1)), 2) == F(314, 100)
    assert round_exact(Surd(F(0), F(1), 2), 2) == F(141, 100)
    roots = isolate_roots(Polynomial([-2, 0, 1]))
    assert round_isolated(roots[0], 2) == F(-141, 100)
    assert round_isolated(roots[1], 2) == F(141, 100)
    assert round_isolated(isolate_roots(Polynomial([-1, 2]))[0], 0) == F(1)
    assert round_isolated(isolate_roots(Polynomial([-F(50001, 100000), 1]))[0], 0) == F(1)
    assert round_exact(PiLinear(F(0), F(1)), 29) is None


def test_quartic_roots_counted_with_multiplicity():
    repeated = Polynomial([-1, 1]) ** 2 * Polynomial([2, 1]) ** 2
    roots = isolate_roots(repeated)
    assert root_count(repeated) == 2 and [root.multiplicity for root in roots] == [2, 2]
    quartic = Polynomial([4, 0, -5, 0, 1])
    assert root_count(quartic) == 4 and len(isolate_roots(quartic)) == 4


def test_expression_form_is_not_claimed_checked():
    key = ExpressionKey(parse_rational("x+1", "en"), "x", form="factored")
    assert check(key, "x+1", "en").verdict == "form_unchecked"
    assert check(key, "f(x) = x+1", "en").verdict == "form_unchecked"
    assert check(key, "g(x) = x+1", "en").verdict == "form_unchecked"
    assert check(key, "y = x+1", "en").verdict == "form_unchecked"
    assert check(key, "z+1", "en").verdict == "unreadable"
    assert check(key, "unknown(x)", "en").verdict == "unreadable"


def test_irrational_rounding_limit_is_inconclusive(monkeypatch):
    import app.domain.answers.algebra as algebra
    def exhaust(value, digits):
        raise BudgetExceeded
    monkeypatch.setattr(algebra, "round_exact", exhaust)
    key = NumberKey(Quantity(Surd(F(0), F(1), 2), 2, None, "√2"), Rule("round", round=2))
    assert check(key, "1,41", "de").verdict == "undecided"
