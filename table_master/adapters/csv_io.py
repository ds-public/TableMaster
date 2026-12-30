"""CSV の入力。documents/03-CliSpecification.md 第 3.3 節に従う。"""

import csv
import io

from ..core import selection, types
from ..core.forms import DISABLED, LABEL
from ..core.problem import Problem, Problems

# 1 つのセルの、文字数の上限
LIMIT = 1 << 24


def read(raw, table):
    """CSV の内容を、put の入力と同じ、レコードの辞書の一覧に直す。空のセルは None とする。"""
    def wrong(text, **place):
        return Problem("INVALID_VALUE", text, table=table.name, **place)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise wrong("CSV は、UTF-8 で保存してください。") from None
    csv.field_size_limit(LIMIT)
    try:
        lines = [line for line in csv.reader(io.StringIO(text, newline=""), strict=True) if line]
    except csv.Error as exc:
        raise wrong(f"CSV を読み取れません。{exc}。") from None
    if not lines:
        raise wrong("CSV の 1 行目に、カラム名を書いてください。")
    places, seen = [], {}
    for label in map(str.strip, lines[0]):
        place = (label, None) if label in (DISABLED, LABEL) else selection.read_label(table, label)
        if place in places:
            raise wrong(f"{label} という見出しが 2 回あります。")
        places.append(place)
        seen.setdefault(place[0], set()).add(place[1])
    for name, indices in seen.items():
        length = 0 if name in (DISABLED, LABEL) else table.column[name].length
        if length and indices != set(range(length)):
            raise wrong(f"配列の {name} には、{name}[0] から {name}[{length - 1}] までのすべての見出しが必要です。", column=name)
    result, problems = [], []
    for number, line in enumerate(lines[1:], 1):
        if len(line) != len(places):
            problems.append(wrong(f"セルの数が、見出しの {len(places)} 個と違います。{len(line)} 個あります。", row=number))
            continue
        item = {}
        for (name, index), cell in zip(places, line):
            try:
                value = _cell("bool" if name == DISABLED else "string" if name == LABEL else table.column[name].type, cell)
            except ValueError as exc:
                problems.append(wrong(f"{name}: {exc}。", row=number, column=name, value=cell))
                continue
            if index is None:
                item[name] = bool(value) if name == DISABLED else value
            else:
                item.setdefault(name, [None] * table.column[name].length)[index] = value
        # ラベルは、文字を書いた行だけに付ける
        if item.get(LABEL) is None:
            item.pop(LABEL, None)
        else:
            if any(value is not None and value is not False and value != [None] * len(value if isinstance(value, list) else ())
                   for name, value in item.items() if name != LABEL):
                problems.append(wrong(f"{LABEL} を書いた行のほかのセルは、空にしてください。", row=number, column=LABEL))
            item = {LABEL: item[LABEL]}
        result.append(item)
    if problems:
        raise Problems(problems)
    return result


def _cell(kind, text):
    if text == "":
        return None
    if kind in ("string", "char"):
        return types.CHECKS[kind](text)
    # Excel は、真偽値を大文字で書く
    text = text.strip()
    return types.read_text(kind, text.lower() if kind == "bool" else text)
