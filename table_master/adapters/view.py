"""画面の状態の記憶（.TableMaster/View.json）。制作データではないため、読めなければ初めの状態として扱う。"""

import json

from .files import content, replace, safe
from .locking import FOLDER
from ..core.problem import Problem

FILE = f"{FOLDER}/View.json"


def _table(data):
    """型の合う項目だけを残す。"""
    if not isinstance(data, dict):
        return {}
    whole = lambda value: type(value) is int and 0 <= value < 1 << 31
    result = {key: data[key] for key in ("row", "column", "top", "left") if whole(data.get(key))}
    result |= {key: data[key] for key in ("folded", "hideDisabled") if type(data.get(key)) is bool}
    frozen = data.get("frozen")
    # 固定した行の最初と、最後の次、同じく列
    if isinstance(frozen, list) and len(frozen) == 4 and all(map(whole, frozen)) and frozen[0] <= frozen[1] and frozen[2] <= frozen[3]:
        result["frozen"] = tuple(frozen)
    # 折り畳んだラベルの、文字と、同じ文字の中での順番
    closed = data.get("closed")
    if isinstance(closed, list):
        result["closed"] = [tuple(item) for item in closed if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and whole(item[1])]
    widths = data.get("widths")
    if isinstance(widths, dict):
        result["widths"] = {name: value for name, value in widths.items() if whole(value) and 8 <= value <= 4000}
    return result


def _panel(data):
    """検査の結果の欄の、開いているかと高さ。"""
    data = data if isinstance(data, dict) else {}
    height = data.get("height")
    return dict(open=data.get("open") is not False, height=height if type(height) is int and 60 <= height <= 4000 else 180)


def _side(data):
    """テーブルの一覧の、開いているかと幅。"""
    data = data if isinstance(data, dict) else {}
    width = data.get("width")
    return dict(open=data.get("open") is not False, width=width if type(width) is int and 120 <= width <= 4000 else 240)


def load(root):
    try:
        data = json.loads(content(safe(root, FILE)) or b"{}")
    except (Problem, OSError, ValueError, RecursionError):
        data = {}
    data = data if isinstance(data, dict) else {}
    tabs, tables, current = data.get("tabs"), data.get("tables"), data.get("current")
    return dict(tabs=list(dict.fromkeys(n for n in tabs if isinstance(n, str))) if isinstance(tabs, list) else [],
                current=current if isinstance(current, str) else None, panel=_panel(data.get("panel")), side=_side(data.get("side")),
                tables={name: _table(item) for name, item in tables.items()} if isinstance(tables, dict) else {})


def save(root, data):
    """保存できなくても編集には影響しないので、失敗は無視する。"""
    try:
        path = safe(root, FILE)
        path.parent.mkdir(exist_ok=True)
        ignore = path.with_name(".gitignore")
        if not ignore.exists():
            ignore.write_bytes(b"*\n")
        replace(path, json.dumps(dict(type="ProjectView", formatVersion=1) | data, ensure_ascii=False, indent="\t").encode() + b"\n")
    except (Problem, OSError):
        pass
