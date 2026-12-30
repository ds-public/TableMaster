"""JSON の正式な書式。documents/02-DataFormat.md 第 2 章と第 4 章に従う。

canonical と filled のコピー元: TileMapMaster tile_map_master/core/forms.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
"""

import json

DISABLED = "#disabled"
LABEL = "#label"  # 区切りの行の文字。ほかの項目を持たない
DUPLICATE = "#duplicate"  # ユニークなキーがほかのレコードと重なり、直すまで無効として扱う印
# レコードの先頭に、この順で書く
MARKS = (DISABLED, DUPLICATE, LABEL)


def canonical(schema, data):
    """検査済みの値を、項目の順と省略の規則を揃えた複製にする。"""
    return _walk(schema, data, False)


def filled(schema, data):
    """省略された項目に既定値を補った複製を返す。"""
    return _walk(schema, data, True)


def _walk(schema, value, fill):
    if isinstance(value, dict) and "properties" in schema:
        result = {}
        for key, part in schema["properties"].items():
            if key not in value and not (fill and "default" in part):
                continue
            item = _walk(part, value.get(key, part.get("default")), fill)
            if fill or "default" not in part or item != part["default"]:
                result[key] = item
        return result
    if isinstance(value, list) and "items" in schema:
        return [_walk(schema["items"], item, fill) for item in value]
    return value


def inline(value):
    """1 行に収めた JSON。"""
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{inline(k)}: {inline(v)}" for k, v in value.items()) + " }" if value else "{}"
    if isinstance(value, (list, tuple)):
        return "[ " + ", ".join(map(inline, value)) + " ]" if value else "[]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def encode(data, expanded=()):
    """最上位の項目を 1 行ずつ書く。

    オブジェクトの配列は、要素を 1 行ずつ書く。expanded に挙げた項目のオブジェクトは、中の項目を 1 行ずつ書く。
    """
    parts = []
    for key, value in data.items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            text = "[\n" + ",\n".join("\t\t" + inline(item) for item in value) + "\n\t]"
        elif key in expanded and value:
            text = "{\n" + ",\n".join(f"\t\t{inline(k)}: {inline(v)}" for k, v in value.items()) + "\n\t}"
        else:
            text = inline(value)
        parts.append(f"\t{inline(key)}: {text}")
    return ("{\n" + ",\n".join(parts) + "\n}\n").encode()
