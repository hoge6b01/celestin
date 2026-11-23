import pytest

from app.domain.expression import ExprError, parse


@pytest.mark.parametrize("language", ["fr", "nl", "de"])
def test_exact_decimal_comma_and_implicit_product(language):
    assert parse("1,50x", exact=True, language=language) == ("bin", "*", ("num", "1,50"), ("var",))


def test_exact_lexemes_and_operations():
    assert parse("0001.250 ÷ 2:3", exact=True, language="en") == (
        "bin", "/", ("bin", "/", ("num", "0001.250"), ("num", "2")), ("num", "3")
    )
    assert parse("2√(x)+π", exact=True) == (
        "bin", "+", ("bin", "*", ("num", "2"), ("call", "sqrt", ("var",))),
        parse("π", exact=True),
    )
    assert parse("π", exact=True) == ("num", "π", "π")


@pytest.mark.parametrize("source", ["1,5x", "2:3", "2÷3", "√(x)"])
def test_plot_mode_still_rejects_new_syntax(source):
    with pytest.raises(ExprError):
        parse(source)


def test_english_decimal_comma_is_not_accepted():
    with pytest.raises(ExprError):
        parse("1,5x", exact=True, language="en")
