from fractions import Fraction as F

import pytest

from app.domain.answers.kinds import UNDEFINED, Bound, Interval, PiLinear, Surd
from app.domain.answers.readers import read_choice, read_intervals, read_mapping, read_number, read_point, read_set, read_word


@pytest.mark.parametrize("language,decimal", [("fr", "1,5"), ("en", "1.5"), ("nl", "1,5"), ("de", "1,5")])
def test_number_notation_and_other_readers(language, decimal):
    assert read_number(decimal, language).quantity.value == F(3, 2)
    assert read_number("2 1/4", language).quantity.value == F(9, 4)
    assert read_number("2√2", language).quantity.value == Surd(F(0), F(2), 2)
    assert read_number("90 km/h", language).quantity.unit.dimension == "speed"
    assert read_number("3 dm²", language).quantity.unit.dimension == "area"
    assert read_number("4 cm³", language).quantity.unit.dimension == "volume"
    assert read_number("garbage", language) is None
    assert read_choice("b)", ("A", "B"), language) == "B"
    assert read_mapping("A–2, B–1") == frozenset({("a", "2"), ("b", "1")})
    assert read_word(" ÉLÈVE ") == "eleve"


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
def test_number_rejects_chained_fractions_but_keeps_units_and_mixed_numbers(language):
    assert read_number("2 / 3 / 6", language) is None
    assert read_number("2 / 3 / 4 / 6 / 12", language) is None
    assert read_number("3/4", language).quantity.value == F(3, 4)
    assert read_number("2 1/4", language).quantity.value == F(9, 4)
    assert read_number("3/4 km/h", language).quantity.value == F(3, 4)


def test_german_forms_and_unambiguous_sets():
    assert read_number("12.500", "de").quantity.value == F(12500)
    assert read_number("0,1̄", "de").quantity.value == F(1, 9)
    assert read_number("0,12̄", "de").quantity.value == F(11, 90)
    assert read_number("0,1̄2̄", "de").quantity.value == F(4, 33)
    assert read_set("x₁ = −1,5, x₂ = 0,5", "de") == (F(-3, 2), F(1, 2))
    assert read_set("x = ±3", "de") == (F(3), F(-3))
    assert read_point("P(2 | −1,5)", "de") == (F(2), F(-3, 2))
    assert read_intervals("]−∞; 3[ ∪ ]4; +∞[", "de") == (
        Interval(Bound(None, False), Bound(F(3), False)),
        Interval(Bound(F(4), False), Bound(None, False)),
    )


@pytest.mark.parametrize("language,decimal", [("fr", ","), ("en", "."), ("nl", ","), ("de", ",")])
def test_number_forms_in_each_language(language, decimal):
    assert read_number("2 1/4", language).quantity.value == F(9, 4)
    assert read_number(f"0{decimal}\\overline{{1}}", language).quantity.value == F(1, 9)
    assert read_number(f"1{decimal}15 · 10⁴", language).quantity.value == F(11500)
    assert read_number("(3 + √2) cm", language).quantity.value == Surd(F(3), F(1), 2)
    assert read_number("3 + 2π", language).quantity.value == PiLinear(F(3), F(2))
    assert read_number("4 Rest 7", language).remainder == F(7)


@pytest.mark.parametrize("language,no_solution,undefined,truth", [
    ("fr", "aucune solution", "non défini", "vrai"),
    ("en", "no solution", "undefined", "true"),
    ("nl", "geen oplossing", "niet gedefinieerd", "waar"),
    ("de", "keine Lösung", "nicht definiert", "richtig"),
])
def test_localised_special_answers(language, no_solution, undefined, truth):
    assert read_set(no_solution, language) == ()
    assert read_number(undefined, language).quantity.value == UNDEFINED
    assert read_choice(truth + ", because ...", ("true", "false"), language) == "true"


def test_english_thousands_commas_are_not_member_separators():
    assert read_set("{1,000, 2,000}", "en") is None
    assert read_point("(1,000, 2,000)", "en") == (F(1000), F(2000))
    assert read_intervals("[1,000, 2,000]", "en") == (
        Interval(Bound(F(1000), True), Bound(F(2000), True)),
    )


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
@pytest.mark.parametrize("text,low_closed,high_closed", [
    ("1<x<2", False, False), ("1≤x<2", True, False),
    ("1<x≤2", False, True), ("1≤x≤2", True, True),
    ("2>x>1", False, False), ("2>x≥1", True, False),
    ("2≥x>1", False, True), ("2≥x≥1", True, True),
])
def test_double_inequalities_in_each_language(language, text, low_closed, high_closed):
    assert read_intervals(text, language) == (Interval(Bound(F(1), low_closed), Bound(F(2), high_closed)),)
