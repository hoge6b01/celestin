from fractions import Fraction as F

import pytest

from app.domain.answers.kinds import UNDEFINED, IntervalKey, NumberKey, PiLinear, Rule, SetKey, Surd
from app.domain.answers.variants import Evaluate, NotCheckable, Solve, task_key, task_statement
from app.domain.answers.check import check


def test_evaluate_and_independent_statement():
    key = task_key(Evaluate("2x+1", "x", "3"), "number", Rule(), "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(7)
    assert task_statement(Evaluate("2x+1", "x", "3"), Rule(), "de") == "Berechne 2x+1 für x = 3."
    assert isinstance(task_key(Evaluate("2x+1", "x", "3"), "set", Rule(), "de"), NotCheckable)
    key = task_key(Evaluate("x²", "x", "√2"), "number", Rule(), "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(2)
    key = task_key(Evaluate("2x", "x", "π"), "number", Rule(), "de")
    assert isinstance(key, NumberKey) and key.quantity.value == PiLinear(F(0), F(2))
    key = task_key(Evaluate("1/x", "x", "0"), "number", Rule(), "de")
    assert isinstance(key, NumberKey) and key.quantity.value == UNDEFINED
    task = Evaluate("√2+√3", "x", "0")
    assert task_key(task, "number", Rule(), "de") == NotCheckable("irrational")
    key = task_key(task, "number", Rule("round", round=2), "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(315, 100)


def test_complete_equation_solutions_and_excluded_root():
    key = task_key(Solve("(x²-1)/(x-1)=0", "x"), "set", Rule(), "de")
    assert isinstance(key, SetKey) and key.values == (F(-1),)
    key = task_key(Solve("x²=2", "x"), "set", Rule(), "de")
    assert isinstance(key, SetKey) and key.values == (Surd(F(0), F(-1), 2), Surd(F(0), F(1), 2))
    assert task_key(Solve("x²=2", "x"), "number", Rule(), "de") == NotCheckable("no_unique_number")


@pytest.mark.parametrize("equation,expected", [("x⁵=1024", (F(4),)), ("x⁻²=1/9", (F(-3), F(3)))])
def test_pure_powers(equation, expected):
    key = task_key(Solve(equation, "x"), "set", Rule(), "de")
    assert isinstance(key, SetKey) and key.values == expected


def test_even_quartic_with_rational_substitution_roots():
    key = task_key(Solve("x⁴-5x²+6=0", "x"), "set", Rule(), "de")
    assert isinstance(key, SetKey)
    assert key.values == (Surd(F(0), F(-1), 3), Surd(F(0), F(-1), 2),
                          Surd(F(0), F(1), 2), Surd(F(0), F(1), 3))
    key = task_key(Solve("x⁴-5x²+4=0", "x"), "set", Rule(), "de")
    assert isinstance(key, SetKey) and key.values == (F(-2), F(-1), F(1), F(2))


def test_constant_equations_never_invent_a_root():
    assert task_key(Solve("x⁻⁵=0", "x"), "set", Rule(), "de") == SetKey(())
    assert task_key(Solve("x-x=0", "x"), "set", Rule(), "de") == SetKey("reals")
    assert task_key(Solve("x/x=1", "x"), "set", Rule(), "de") == NotCheckable("boundary")
    assert check(task_key(Solve("x²+1<0", "x"), "interval", Rule(), "de"), "∅", "de").verdict == "correct"
    assert check(task_key(Solve("x²+1>0", "x"), "interval", Rule(), "de"), "ℝ", "de").verdict == "correct"


def test_irrational_pure_power_requires_certified_rounding():
    assert task_key(Solve("x⁵=2", "x"), "set", Rule(), "de") == NotCheckable("irrational")
    key = task_key(Solve("x⁵=2", "x"), "set", Rule("round", round=2), "de")
    assert isinstance(key, SetKey) and key.values == (F(115, 100),)


def test_computed_rational_solutions_use_the_rule_shown_to_the_learner():
    rule = Rule("round", round=2)
    key = task_key(Solve("3x=1", "x"), "number", rule, "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(33, 100)
    assert check(key, "0,33", "de").verdict == "correct"
    key = task_key(Evaluate("πx²", "x", "3"), "number", rule, "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(2827, 100)
    assert check(key, "28,27", "de").verdict == "correct"
    key = task_key(Evaluate("x/3", "x", "1"), "number", rule, "de")
    assert isinstance(key, NumberKey) and key.quantity.value == F(33, 100)
    assert check(key, "0,33", "de").verdict == "correct"
    assert task_key(Solve("(x-1)(x-1,001)>0", "x"), "interval", rule, "de") == NotCheckable("boundary")


def test_inequality_is_solved_with_exact_signs():
    key = task_key(Solve("x²-1≤0", "x"), "interval", Rule(), "de")
    assert isinstance(key, IntervalKey)
    assert len(key.union) == 1 and key.union[0].low.value == F(-1) and key.union[0].high.value == F(1)
    assert key.union[0].low.closed and key.union[0].high.closed
    assert task_key(Solve("1/x>0", "x"), "interval", Rule(), "de") == NotCheckable("not_polynomial")
    key = task_key(Solve("x/2<1", "x"), "interval", Rule(), "de")
    assert isinstance(key, IntervalKey) and key.union[0].high.value == F(2)
    key = task_key(Solve("x³<2", "x"), "interval", Rule("round", round=2), "de")
    assert isinstance(key, IntervalKey) and key.union[0].high.value == F(126, 100)


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
def test_generated_statements_are_present_in_every_language(language):
    assert "x+1" in task_statement(Evaluate("x+1", "x", "2"), Rule(), language)
    assert "x=2" in task_statement(Solve("x=2", "x"), Rule(), language)
    assert "2" in task_statement(Solve("x⁵=2", "x"), Rule("round", round=2), language)


@pytest.mark.parametrize("language,number,at", [("fr", "3,5", "1,5"), ("en", "3.5", "1.5"),
                                                 ("nl", "3,5", "1,5"), ("de", "3,5", "1,5")])
def test_variants_display_course_notation_in_all_languages(language, number, at):
    evaluated = task_statement(Evaluate("3.5*x+2", "x", "1.5"), Rule(), language)
    solved = task_statement(Solve("3.5*x=7", "x"), Rule(), language)
    assert f"{number}·x+2" in evaluated and f"x = {at}" in evaluated
    assert f"{number}·x=7" in solved
    assert "*" not in evaluated and "*" not in solved
    assert task_key(Evaluate("3.5*x+2", "x", "1.5"), "number", Rule(), language).quantity.value == F(29, 4)


def test_german_grouped_evaluation_point_is_not_reinterpreted_as_decimal():
    task = Evaluate("3*x", "x", "12.500")
    assert task_statement(task, Rule(), "de") == "Berechne 3·x für x = 12.500."
    assert task_key(task, "number", Rule(), "de").quantity.value == F(37500)


def test_the_displayed_rule_is_visible_in_the_generated_statement():
    assert "2 Nachkommastellen" in task_statement(Solve("x⁵=2", "x"), Rule("round", round=2), "de")
    assert "Vielfache von 10" in task_statement(Evaluate("x", "x", "4"), Rule("round", round=-1), "de")
    assert "±1/2" in task_statement(Solve("x=2", "x"), Rule("tolerance", tolerance=F(1, 2)), "de")
    assert "à la dizaine près" in task_statement(Solve("x=2", "x"), Rule("round", round=-1), "fr")
    assert "à la centaine près" in task_statement(Solve("x=2", "x"), Rule("round", round=-2), "fr")
    assert "au millier près" in task_statement(Solve("x=2", "x"), Rule("round", round=-3), "fr")


def test_noncheckable_reasons():
    assert task_key(Solve("x⁵+x=1", "x"), "set", Rule(), "de") == NotCheckable("degree")
    assert task_key(Solve("x+y=1", "x"), "set", Rule(), "de") == NotCheckable("variables")
    assert task_key(Solve("1/0=1", "x"), "set", Rule(), "de") == NotCheckable("undefined")
    assert task_key(Solve("x^25=1", "x"), "set", Rule(), "de") == NotCheckable("size")
    assert task_key(Solve("x+=1", "x"), "set", Rule(), "de") == NotCheckable("parse")
    assert task_key(Solve("sqrt(x)=1", "x"), "set", Rule(), "de") == NotCheckable("not_polynomial")


def test_unresolved_guard_never_returns_a_key(monkeypatch):
    import app.domain.answers.variants as variants
    monkeypatch.setattr(variants, "_root_is_guarded", lambda root, guard: None)
    assert task_key(Solve("(x²-1)/(x-1)=0", "x"), "set", Rule(), "de") == NotCheckable("boundary")
