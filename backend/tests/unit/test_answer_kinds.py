from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest

from app.domain.answers.kinds import NumberKey, PiLinear, Quantity, RECORDABLE, Surd


def test_values_normalise_zero_coefficients_and_keys_are_immutable():
    assert Surd(Fraction(3), Fraction(0), 2) == Fraction(3)
    assert PiLinear(Fraction(2), Fraction(0)) == Fraction(2)
    key = NumberKey(Quantity(Fraction(5), 0, None, "5"))
    assert key.rule.mode == "exact"
    with pytest.raises(FrozenInstanceError):
        key.form = "decimal"
    assert "correct" in RECORDABLE and "undecided" not in RECORDABLE
