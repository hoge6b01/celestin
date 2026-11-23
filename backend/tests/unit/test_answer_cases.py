import json
import random
import string
from fractions import Fraction as F
from pathlib import Path

import pytest

from app.domain.answers.check import check
from app.domain.answers.kinds import Bound, ChoiceKey, Interval, IntervalKey, MappingKey, NumberKey, PointKey, Quantity, Rule, SetKey, WordKey
from app.domain.answers.units import read_unit

CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "answer_cases.json").read_text())
KEYS = {
    "number": NumberKey(Quantity(F(3, 2), 1, None, "1,5")),
    "set": SetKey((F(1), F(2))),
    "point": PointKey((F(1), F(2))),
    "interval": IntervalKey((Interval(Bound(F(1), True), Bound(F(2), True)),)),
    "word": WordKey(("bleu",)),
    "choice": ChoiceKey("B", ("A", "B")),
    "mapping": MappingKey(frozenset({("a", "2"), ("b", "1")})),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
def test_teacher_examples(case, language):
    answer = case["answers"][language] if "answers" in case else case["answer"] * case.get("repeat", 1)
    result = check(KEYS[case["kind"]], answer, language)
    assert result.verdict == case["verdict"]
    assert result.kind == case["kind"] and result.basis == "material"


def test_rounding_units_and_required_forms():
    rounded = NumberKey(Quantity(F(384, 100), 2, read_unit("cm"), "3,84 cm"), Rule("round", round=2))
    assert check(rounded, "3,842 cm", "de").verdict == "correct"
    assert check(rounded, "3,8 cm", "de").verdict == "precision"
    assert check(rounded, "3,8 m", "de").verdict == "incorrect"
    assert check(rounded, "3,84", "de").verdict == "unit_differs"
    assert check(NumberKey(Quantity(F(90), 0, read_unit("km/h"), "90 km/h")), "25 m/s", "de").verdict == "correct"
    assert check(NumberKey(Quantity(F(50), 0, None, "50"), Rule("round", round=-1)), "46", "de").verdict == "correct"
    assert check(NumberKey(Quantity(F(2), 0, None, "2"), Rule("round")), "2", "de").verdict == "undecided"
    assert check(NumberKey(Quantity(F(1, 2), 0, None, "1/2"), form="fraction"), "0,5", "de").verdict == "form_differs"


def test_checker_never_raises_on_arbitrary_input():
    rng = random.Random(23)
    for key in KEYS.values():
        for _ in range(100):
            answer = "".join(rng.choice(string.printable + "√π±∞̄") for _ in range(rng.randrange(60)))
            assert check(key, answer, "de").kind in KEYS


def test_unions_are_order_independent_and_merged():
    key = IntervalKey((Interval(Bound(F(0), False), Bound(F(3), True)),))
    assert check(key, "[2; 3] ∪ ]0; 2[", "de").verdict == "correct"
    assert check(key, "]0; 2[ ∪ ]2; 3]", "de").verdict == "incorrect"
    infinite = IntervalKey((Interval(Bound(None, False), Bound(F(3), True)),))
    assert check(infinite, "]-∞; 2] ∪ ]-∞; 3]", "de").verdict == "correct"


def test_undefined_and_tolerance():
    from app.domain.answers.kinds import UNDEFINED
    key = NumberKey(Quantity(UNDEFINED, 0, None, "nicht definiert"))
    assert check(key, "nicht definiert", "de").verdict == "correct"
    assert check(key, "0", "de").verdict == "incorrect"
    key = NumberKey(Quantity(F(5), 0, None, "5"), Rule("tolerance", tolerance=F(1, 2)))
    assert check(key, "5,5", "de").verdict == "correct"
    assert check(key, "5,6", "de").verdict == "incorrect"


def test_set_matching_does_not_depend_on_order_with_tolerance():
    key = SetKey((F(0), F(1)), Rule("tolerance", tolerance=F(3, 4)))
    assert check(key, "{0,5; -0,5}", "de").verdict == "correct"


def test_number_rejects_extra_punctuation():
    key = NumberKey(Quantity(F(1), 0, None, "1"))
    assert check(key, "1...", "de").verdict == "unreadable"


def test_required_number_forms_and_remainder():
    value = Quantity(F(1200), 0, None, "1200")
    key = NumberKey(value, form="scientific")
    assert check(key, "1,2 · 10³", "de").verdict == "correct"
    assert check(key, "12 · 10²", "de").verdict == "form_differs"
    fraction = NumberKey(Quantity(F(1, 2), 0, read_unit("m"), "1/2 m"), form="reduced")
    assert check(fraction, "1/2 m", "de").verdict == "correct"
    assert check(fraction, "2/4 m", "de").verdict == "form_differs"
    remainder = NumberKey(Quantity(F(4), 0, None, "4"), remainder=F(7))
    assert check(remainder, "4 Rest 7", "de").verdict == "correct"
    assert check(remainder, "4 Rest 8", "de").verdict == "incorrect"


def test_precision_applies_to_collections():
    rule = Rule("round", round=2)
    assert check(SetKey((F(384, 100),), rule), "{3,8}", "de").verdict == "precision"
    assert check(PointKey((F(384, 100), F(2)), rule), "(3,8 | 2,00)", "de").verdict == "precision"
    key = IntervalKey((Interval(Bound(F(384, 100), True), Bound(F(5), True)),), rule)
    assert check(key, "[3,8; 5,00]", "de").verdict == "precision"


def test_resource_exhaustion_never_produces_a_verdict(monkeypatch):
    import app.domain.answers.budget as budget
    monkeypatch.setattr(budget, "monotonic", lambda: float("inf"))
    assert check(KEYS["number"], "1,5", "de").verdict == "undecided"


def test_unsupported_resource_sizes_are_undecided():
    assert check(KEYS["number"], "√1000000000001", "de").verdict == "undecided"
    assert check(KEYS["number"], "2^101", "de").verdict == "undecided"


def test_mapping_keys_and_ambiguous_boolean_answers():
    key = MappingKey(frozenset({("A", "2"), ("B", "1")}))
    assert check(key, "A–2, B–1", "de").verdict == "correct"
    key = ChoiceKey("true", ("true", "false"))
    assert check(key, "richtig oder falsch", "de").verdict == "unreadable"
    assert check(key, "richtig/falsch", "de").verdict == "unreadable"
    assert check(key, "richtig, falsch", "de").verdict == "unreadable"
    assert check(key, "richtig, weil es stimmt", "de").verdict == "correct"


@pytest.mark.parametrize("language", ["fr", "en", "nl", "de"])
def test_unreadable_has_a_generic_format_example_not_the_key(language):
    key = NumberKey(Quantity(F(937), 0, None, "937"))
    result = check(key, "?", language)
    assert result.verdict == "unreadable" and result.expected
    assert "937" not in result.expected
    assert check(key, "1" * 1001, language).verdict == "undecided"
