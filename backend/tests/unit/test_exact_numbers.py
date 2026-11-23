from fractions import Fraction as F

from app.domain.answers.exact import add, compare, multiply, scale, surd
from app.domain.answers.kinds import PiLinear, Surd


def test_surd_normalisation_and_arithmetic():
    assert surd(F(0), F(2), 12) == Surd(F(0), F(4), 3)
    assert surd(F(1), F(2), 9) == F(7)
    x = surd(F(1), F(1), 2)
    assert multiply(x, x) == Surd(F(3), F(2), 2)
    assert add(x, scale(x, F(-1))) == F(0)
    assert add(x, PiLinear(F(0), F(1))) is None


def test_ordering_is_exact_for_surds_and_certified_for_pi():
    assert compare(surd(F(0), F(1), 2), F(7, 5)) == 1
    assert compare(surd(F(0), F(1), 2), surd(F(0), F(1), 3)) == -1
    assert compare(surd(F(3), F(-1), 2), surd(F(0), F(1), 2)) == 1
    assert compare(PiLinear(F(0), F(1)), F(22, 7)) == -1
