import struct

import pytest

from table_master.core import types

LIMITS = dict(byte=(0, 255), sbyte=(-128, 127), short=(-32768, 32767), ushort=(0, 65535), int=(-2147483648, 2147483647),
              uint=(0, 4294967295), long=(-9223372036854775808, 9223372036854775807), ulong=(0, 18446744073709551615))


@pytest.mark.parametrize("kind", LIMITS)
def test_integer_limits(kind):
    low, high = LIMITS[kind]
    check = types.CHECKS[kind]
    assert (check(low), check(high)) == (low, high)
    assert types.read_text(kind, str(high)) == high
    for value in (low - 1, high + 1, 1.0, "1", True, None):
        with pytest.raises(ValueError):
            check(value)


@pytest.mark.parametrize("kind, good, bad", [
    ("bool", [True, False], [1, "true"]),
    ("char", ["a", "あ", "\uffff", "\0"], ["", "ab", "😀", "\ud800", 1]),
    ("string", ["", "改行\nとタブ\t", "😀"], ["\ud800", 1, True]),
    ("float", [0, -1.5, 3.4028234663852886e38], [3.5e38, float("inf"), float("nan"), "1", True]),
    ("double", [1.7976931348623157e308], [float("inf"), 10**400]),
])
def test_other_types(kind, good, bad):
    for value in good:
        assert types.CHECKS[kind](value) == value
    for value in bad:
        with pytest.raises(ValueError):
            types.CHECKS[kind](value)


def test_float_limit_matches_32_bit_rounding():
    below = 3.4028235677973362e38  # 上限のすぐ下の値
    assert struct.pack("<f", types.CHECKS["float"](below))
    with pytest.raises(OverflowError):
        struct.pack("<f", types.FLOAT_LIMIT)
    assert type(types.CHECKS["float"](1)) is float


def test_text():
    assert types.read_text("string", '"a\\n"') == "a\n" and types.read_text("string", '""') == "" and types.read_text("string", '"') == '"'
    assert types.read_text("bool", "true") is True and types.read_text("double", "-.5e1") == -5
    for kind, text in (("int", "1.0"), ("int", "１"), ("int", "1_0"), ("bool", "True"), ("double", "nan"), ("double", ""), ("string", '"a"b"')):
        with pytest.raises(ValueError):
            types.read_text(kind, text)
