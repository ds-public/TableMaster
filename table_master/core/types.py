"""カラムの型。値の検査と、文字で書かれた値の読み取り。"""

import json
import math
import re
import struct

INTEGERS = dict(byte=(0, 2**8 - 1), sbyte=(-2**7, 2**7 - 1), short=(-2**15, 2**15 - 1), ushort=(0, 2**16 - 1),
                int=(-2**31, 2**31 - 1), uint=(0, 2**32 - 1), long=(-2**63, 2**63 - 1), ulong=(0, 2**64 - 1))
REALS = ("float", "double")
# この順に、バイナリでの型の番号を 1 から付ける
TYPES = ("bool", *INTEGERS, "char", *REALS, "string")
NUMBERS = (*INTEGERS, *REALS)
# 単独ではキーにできないものを含む、キーに使える型
KEY_TYPES = (*INTEGERS, "string", "bool", "char")
LONG_MAXIMUM = INTEGERS["long"][1]
# 32 ビットに丸めると無限大になる、最小の値
FLOAT_LIMIT = 2.0**128 - 2.0**103


def _bool(value):
    if type(value) is not bool:
        raise ValueError("true か false を指定してください")
    return value


def _integer(low, high):
    def check(value):
        if type(value) is not int:
            raise ValueError("整数を指定してください")
        if not low <= value <= high:
            raise ValueError(f"{low}～{high} の整数を指定してください")
        return value
    return check


def _real(limit):
    def check(value):
        if type(value) is int:
            try:
                value = float(value)
            except OverflowError:
                value = math.inf
        if type(value) is not float:
            raise ValueError("数値を指定してください")
        if not abs(value) < limit:
            raise ValueError("表せない大きさの数値です")
        return value
    return check


def _string(value):
    if type(value) is not str:
        raise ValueError("文字列を指定してください")
    if not value.isascii() and any("\ud800" <= c <= "\udfff" for c in value):
        raise ValueError("文字として正しくない値を含んでいます")
    return value


def _char(value):
    if len(_string(value)) != 1 or value > "\uffff":
        raise ValueError("U+0000～U+FFFF の 1 文字を指定してください")
    return value


# 型の名前から、正しい値を返し、誤りなら ValueError を出す関数を得る
CHECKS = dict(bool=_bool, char=_char, string=_string, float=_real(FLOAT_LIMIT), double=_real(math.inf),
              **{name: _integer(*limits) for name, limits in INTEGERS.items()})


def read_text(kind, text):
    """コマンドの引数などに文字で書かれた値を読む。空欄は扱わない。"""
    if kind in ("string", "char"):
        if len(text) >= 2 and text[0] == text[-1] == '"':
            try:
                text = json.loads(text, strict=False)
            except ValueError:
                raise ValueError('" で囲む場合は、JSON の文字列として書いてください') from None
        return CHECKS[kind](text)
    if kind == "bool":
        if text not in ("true", "false"):
            raise ValueError("true か false を指定してください")
        return text == "true"
    if kind in INTEGERS:
        # 桁数の多い文字の変換には時間がかかるため、先に長さを制限する
        if not re.fullmatch(r"[+-]?[0-9]{1,30}", text):
            raise ValueError("整数を指定してください")
        return CHECKS[kind](int(text))
    if not re.fullmatch(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?", text):
        raise ValueError("数値を指定してください")
    return CHECKS[kind](float(text))


def convert(kind, value):
    """正しい値を、別の型の値に変える。元の値に戻せない場合は ValueError を出す。"""
    if type(value) is str:
        if kind in ("string", "char"):
            return CHECKS[kind](value)
        result = read_text(kind, value)
        if kind in INTEGERS and str(result) != value:
            raise ValueError("先頭の 0 などが失われます")
        return result
    if kind in ("string", "char"):
        return CHECKS[kind](json.dumps(value))
    if type(value) is bool:
        return value if kind == "bool" else CHECKS[kind](int(value))
    if type(value) is float and kind not in REALS:
        if not value.is_integer():
            raise ValueError("小数部が失われます")
        value = int(value)
    if kind == "bool":
        if value not in (0, 1):
            raise ValueError("0 か 1 だけを変換できます")
        return bool(value)
    result = CHECKS[kind](value)
    if type(value) is int and kind in REALS and int(struct.unpack("f", struct.pack("f", result))[0] if kind == "float" else result) != value:
        raise ValueError("下位の桁が失われます")
    return result


def all_valid(kind, values):
    """全部の値が、変換せずに使える正しい値だと、まとめて確かめられれば True。False は、1 つずつ調べる必要があることを表す。"""
    if not values:
        return True
    found = set(map(type, values))
    if kind in INTEGERS:
        low, high = INTEGERS[kind]
        return found == {int} and min(values) >= low and max(values) <= high
    if kind in REALS:
        return found == {float} and all(map(math.isfinite, values)) and (kind == "double" or max(map(abs, values)) < FLOAT_LIMIT)
    if kind == "string":
        # 片方だけのサロゲートは、UTF-8 にできない
        return found == {str} and (all(map(str.isascii, values)) or _encodable("".join(values)))
    return kind == "bool" and found == {bool}


def _encodable(text):
    try:
        text.encode()
        return True
    except UnicodeEncodeError:
        return False
