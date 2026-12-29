"""レコード。1 件を、空欄を除いた {カラムの名前: 値} の辞書で表す。無効なものは "#disabled" を持つ。"""

from . import types
from .forms import DISABLED, encode, inline
from .problem import Problem


def _quick(table, items):
    """すべての値が正しいと、カラムごとにまとめて確かめられた場合に、レコードの一覧を返す。確かめられなければ None。"""
    if set(map(type, items)) != {dict} or not set().union(*items) <= table.column.keys() | {DISABLED}:
        return None
    if any(DISABLED in item and item[DISABLED] is not True for item in items):
        return None
    for column in table.columns:
        name = column.name
        values = [item[name] for item in items if name in item]
        if column.length:
            if set(map(type, values)) - {list} or set(map(len, values)) - {column.length}:
                return None
            if any(not any(v is not None for v in each) for each in values):
                return None
            values = [v for each in values for v in each if v is not None]
        if not types.all_valid(column.type, values):
            return None
    order = [DISABLED, *table.column]
    whole = order[1:]
    return [item if list(item) == whole else {name: item[name] for name in order if name in item} for item in items]


def read(table, items, report):
    """JSON の配列から、型と順番を揃えたレコードの一覧を作る。誤りは report に渡す。"""
    quick = _quick(table, items)
    if quick is not None:
        return quick
    checks = [(c.name, c.length, types.CHECKS[c.type]) for c in table.columns]
    known = {DISABLED, *table.column}
    result = []
    for number, item in enumerate(items, 1):
        def fail(text, **place):
            report(Problem("INVALID_VALUE", text, table=table.name, row=number, **place))
        row = {}
        result.append(row)
        if not isinstance(item, dict):
            fail("レコードは、オブジェクトで書いてください。")
            continue
        if DISABLED in item:
            if type(item[DISABLED]) is not bool:
                fail(f"{DISABLED} は、true か false にしてください。", column=DISABLED)
            elif item[DISABLED]:
                row[DISABLED] = True
        if not item.keys() <= known:
            for name in item.keys() - known:
                fail(f"{name} というカラムはありません。", column=name)
        for name, length, check in checks:
            value = item.get(name)
            if value is None:
                continue
            if not length:
                try:
                    row[name] = check(value)
                except ValueError as exc:
                    fail(f"{name}: {exc}。", column=name, value=value)
                continue
            if not isinstance(value, list) or len(value) != length:
                fail(f"{name}: {length} 個の配列を指定してください。", column=name, value=value)
                continue
            values = []
            for index, element in enumerate(value):
                try:
                    values.append(None if element is None else check(element))
                except ValueError as exc:
                    fail(f"{name}[{index}]: {exc}。", column=name, index=index, value=element)
            if any(v is not None for v in values):
                row[name] = values
    return result


def enabled(row):
    return DISABLED not in row


def cells(column, row):
    """（配列の番号、値）を並べる。配列でなければ、番号は None。"""
    value = row.get(column.name)
    if not column.length:
        return ((None, value),)
    return enumerate(value if value is not None else (None,) * column.length)


def effective(column, row):
    """空欄に既定値を補った値。"""
    value = row.get(column.name)
    if column.length:
        return [column.default if v is None else v for v in (value or (None,) * column.length)]
    return column.default if value is None else value


def key_values(table, key, row):
    """キーの値の組。空欄があれば None。"""
    values = tuple(effective(table.column[name], row) for name in key.columns)
    return None if None in values else values


def identity(table, row):
    """診断と応答に付ける、ユニークなプライマリーキーの値。なければ None。"""
    key = table.primary
    return key_values(table, key, row) if key and key.unique else None


def write(table):
    """テーブルのファイルの内容。"""
    head = encode(table.head() | dict(rows=[])).decode()
    if not table.rows:
        return head.encode()
    names = [(c.name, inline(c.name) + ": ") for c in table.columns]
    lines = []
    for row in table.rows:
        parts = [f'"{DISABLED}": true'] if DISABLED in row else []
        parts += [label + inline(row[name]) for name, label in names if name in row]
        lines.append("\t\t{ " + ", ".join(parts) + " }" if parts else "\t\t{}")
    return (head.removesuffix("[]\n}\n") + "[\n" + ",\n".join(lines) + "\n\t]\n}\n").encode()
