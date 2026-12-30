"""レコードの指定。documents/03-CliSpecification.md 第 2 章に従う。"""

import json
import operator
import re

from . import records, types
from .forms import DISABLED, DUPLICATE, LABEL
from .problem import Problem

OPERATORS = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
             "contains": operator.contains}
CONDITION = re.compile(r"\s*(#?\w+)(?:\[([0-9]{1,4})\])?\s*(!=|<=|>=|=|<|>|contains(?=\s))\s*(.*?)\s*", re.S)


def wrong(text, value=None):
    return Problem("INVALID_ARGUMENT", text, **({} if value is None else dict(value=value)))


def read_label(table, label):
    """「名前」か「名前[番号]」を、名前と番号に分ける。"""
    match = re.fullmatch(r"(\w+)(?:\[([0-9]{1,4})\])?", label)
    name = match[1] if match else label
    if name not in table.column:
        raise Problem("UNKNOWN_COLUMN", f"{table.name} に {name} というカラムはありません。", table=table.name, value=name)
    if match[2] is None:
        return name, None
    if int(match[2]) >= table.column[name].length:
        raise Problem("INVALID_VALUE", f"{label} という要素はありません。", table=table.name, column=name)
    return name, int(match[2])


def read_assignments(table, texts):
    """「名前=値」の一覧を、JSON の値の辞書に直す。"""
    result = {}
    for text in texts:
        label, sign, value = text.partition("=")
        if not sign:
            raise wrong(f"値は「名前=値」の形で指定してください。{text}", text)
        name, index = read_label(table, label.strip())
        column = table.column[name]
        try:
            if value == "":
                result[label.strip()] = None
            elif column.length and index is None:
                result[name] = json.loads(value)
            else:
                result[label.strip()] = types.read_text(column.type, value)
        except (ValueError, RecursionError) as exc:
            raise wrong(f"{label} の値を読めません。{exc}。" if not isinstance(exc, json.JSONDecodeError)
                        else f"{label} の値は、JSON の配列で書いてください。", text) from None
    return result


def read_key(table, text):
    """カンマで区切ったキーの値を読む。"""
    key = table.primary
    if not key or not key.unique:
        raise wrong(f"{table.name} には、ユニークなプライマリーキーがありません。行番号で指定してください。")
    parts = [text] if len(key.columns) == 1 else text.split(",")
    if len(parts) != len(key.columns):
        raise wrong(f"キーは、{'、'.join(key.columns)} の順に , で区切って指定してください。", text)
    try:
        return tuple(types.read_text(table.column[name].type, part) for name, part in zip(key.columns, parts))
    except ValueError as exc:
        raise wrong(f"キー {text} を読めません。{exc}。", text) from None


def key_places(table):
    """キーの値の組から、0 始まりの行の番号を得る辞書。キーが重なって無効になっているレコードは含めない。"""
    places = {}
    for number, row in enumerate(table.rows):
        if DUPLICATE in row or LABEL in row:
            continue
        places.setdefault(records.key_values(table, table.primary, row), number)
    return places


def by_keys(table, keys, places=None):
    """キーの値の組から、0 始まりの行の番号を得る。"""
    places = key_places(table) if places is None else places
    for key in keys:
        if key not in places:
            raise Problem("UNKNOWN_KEY", f"{table.name} に、キーが {'、'.join(map(str, key))} のレコードはありません。",
                          table=table.name, key=list(key))
    return list(dict.fromkeys(places[key] for key in keys))


def by_rows(table, text):
    """3,5-8 の形の行番号から、0 始まりの行の番号を得る。"""
    result = {}
    for part in text.split(","):
        match = re.fullmatch(r"\s*([0-9]{1,9})(?:-([0-9]{1,9}))?\s*", part)
        first, last = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
        if not 1 <= first <= last:
            raise wrong(f"行番号は、3,5-8 の形で指定してください。{text}", text)
        if last > len(table.rows):
            raise wrong(f"{table.name} は {len(table.rows)} 行です。{last} 行目はありません。", text)
        result |= dict.fromkeys(range(first - 1, last))
    return list(result)


def condition(table, text):
    """条件を読み、レコードが満たすかを返す関数にする。配列では、要素のどれか 1 つが満たせばよい。"""
    match = CONDITION.fullmatch(text)
    if not match:
        raise wrong(f"条件は「カラム 演算子 値」の形で書いてください。{text}", text)
    name, index, sign, value = match.groups()
    compare = OPERATORS[sign]
    if name in (DISABLED, DUPLICATE):
        if sign not in ("=", "!=") or value not in ("true", "false") or index:
            raise wrong(f"{name} は、= か != で true か false と比べてください。", text)
        return lambda row: compare(name in row, value == "true")
    column = table.column.get(name)
    if column is None:
        raise Problem("UNKNOWN_COLUMN", f"{table.name} に {name} というカラムはありません。", table=table.name, value=name)
    if index is not None and int(index) >= column.length:
        raise wrong(f"{name}[{index}] という要素はありません。", text)
    if value == "null":
        if sign not in ("=", "!="):
            raise wrong("null は、= か != で比べてください。", text)
        value = None
    elif sign == "contains" and column.type != "string":
        raise wrong("contains は、string のカラムだけに使えます。", text)
    elif column.type == "bool" and sign not in ("=", "!="):
        raise wrong("bool は、= か != で比べてください。", text)
    elif not value:
        raise wrong('値がありません。空欄は null、長さ 0 の文字列は "" と書いてください。', text)
    else:
        try:
            value = types.read_text(column.type, value)
        except ValueError as exc:
            raise wrong(f"条件の値を読めません。{exc}。", text) from None

    def test(cell):
        if cell is None and sign not in ("=", "!="):
            return False
        return compare(cell, value)
    if index is None:
        return lambda row: any(test(cell) for _, cell in records.cells(column, row))
    return lambda row: test(list(records.cells(column, row))[int(index)][1])
