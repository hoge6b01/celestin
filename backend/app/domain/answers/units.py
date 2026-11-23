"""Exact unit conversions; unknown units retain their written identity."""

from fractions import Fraction as F

from app.domain.answers.exact import scale
from app.domain.answers.kinds import Exact, Unit


def _units(dimension: str, entries: dict[str, F]) -> dict[str, Unit]:
    return {symbol: Unit(dimension, factor, symbol) for symbol, factor in entries.items()}


UNITS = {
    **_units("length", {"mm": F(1, 1000), "cm": F(1, 100), "dm": F(1, 10), "m": F(1), "km": F(1000)}),
    **_units("mass", {"mg": F(1, 1000000), "g": F(1, 1000), "kg": F(1), "t": F(1000)}),
    **_units("time", {"s": F(1), "min": F(60), "h": F(3600), "d": F(86400)}),
    **_units("speed", {"m/s": F(1), "km/h": F(5, 18)}),
    **_units("volume", {"ml": F(1, 1000000), "cl": F(1, 100000), "dl": F(1, 10000),
                        "l": F(1, 1000), "cm³": F(1, 1000000), "dm³": F(1, 1000), "m³": F(1)}),
    **_units("area", {"mm²": F(1, 1000000), "cm²": F(1, 10000), "dm²": F(1, 100),
                      "m²": F(1), "km²": F(1000000), "a": F(100), "ha": F(10000)}),
    **_units("ratio", {"%": F(1, 100)}),
    **_units("currency", {"€": F(1), "ct": F(1, 100)}),
    **_units("temperature", {"°C": F(1)}),
}


def read_unit(symbol: str) -> Unit:
    normalized = symbol.strip().replace(" ", "").replace("²", "2").replace("³", "3")
    aliases = {"L": "l", "mL": "ml", "cL": "cl", "dL": "dl", "l": "l", "ml": "ml", "cl": "cl", "dl": "dl"}
    normalized = aliases.get(normalized, normalized)
    for key, unit in UNITS.items():
        if key.replace("²", "2").replace("³", "3") == normalized:
            return unit
    return Unit("unknown:" + normalized, F(1), normalized)


def convert(value: Exact, source: Unit, target: Unit) -> Exact | None:
    if source.dimension != target.dimension:
        return None
    return scale(value, source.factor / target.factor)
