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
    widths = data.get("widths")
    if isinstance(widths, dict):
        result["widths"] = {name: value for name, value in widths.items() if whole(value) and 8 <= value <= 4000}
    return result


def _panel(data):
    """検査の結果の欄の、開いているかと高さ。"""
    data = data if isinstance(data, dict) else {}
    height = data.get("height")
    return dict(open=data.get("open") is not False, height=height if type(height) is int and 60 <= height <= 4000 else 180)


def load(root):
    try:
        data = json.loads(content(safe(root, FILE)) or b"{}")
    except (Problem, OSError, ValueError, RecursionError):
        data = {}
    data = data if isinstance(data, dict) else {}
    tabs, tables, current = data.get("tabs"), data.get("tables"), data.get("current")
    return dict(tabs=list(dict.fromkeys(n for n in tabs if isinstance(n, str))) if isinstance(tabs, list) else [],
                current=current if isinstance(current, str) else None, panel=_panel(data.get("panel")),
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
