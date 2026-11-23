from fractions import Fraction as F

from app.domain.answers.units import convert, read_unit


def test_exact_unit_conversion():
    assert convert(F(90), read_unit("km/h"), read_unit("m/s")) == F(25)
    assert convert(F(125), read_unit("ct"), read_unit("€")) == F(5, 4)
    assert convert(F(1), read_unit("dm²"), read_unit("cm²")) == F(100)
    assert convert(F(3), read_unit("°C"), read_unit("°C")) == F(3)
    assert convert(F(3), read_unit("°C"), read_unit("m")) is None
    assert convert(F(3), read_unit("foo"), read_unit("foo")) == F(3)
    assert convert(F(3), read_unit("foo"), read_unit("bar")) is None
