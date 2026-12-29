"""個人設定。制作データや出力の結果に影響するものは含めない。

コピー元: TileMapMaster tile_map_master/adapters/settings.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: マップとプレビューの設定を除いた。
"""

import json

from ..system_folder import system_folder
from .files import replace

RECENT = 10
# 自動退避の間隔（分）の選択肢と、既定の値。0 は退避しない
BACKUPS, BACKUP = (0, 5, 10, 30, 60), 10

# 数値の設定の、既定値・下限・上限。
NUMBERS = dict(undoLimit=(100, 1, 1000), historyGenerations=(50, 1, 1000), historyMegabytes=(512, 1, 65536))


def load():
    """読めない、または壊れている場合は、既定の設定として扱う。"""
    try:
        data = json.loads((system_folder() / "Settings.json").read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**items):
    """保存できなくても編集は続けられるので、失敗は無視する。"""
    try:
        system_folder().mkdir(parents=True, exist_ok=True)
        data = dict(type="Settings", formatVersion=1) | load() | items
        replace(system_folder() / "Settings.json", json.dumps(data, ensure_ascii=False, indent="\t").encode() + b"\n")
    except OSError:
        pass


def number(key):
    """範囲外の値は、既定の設定として扱う。"""
    standard, low, high = NUMBERS[key]
    value = load().get(key)
    return value if type(value) is int and low <= value <= high else standard


def backup():
    """自動退避の間隔（分）。0 なら退避しない。"""
    minutes = load().get("autosaveMinutes")
    return minutes if type(minutes) is int and minutes in BACKUPS else BACKUP


def theme():
    """選んである配色の名前。選んでいなければ None。"""
    name = load().get("theme")
    return name if name in ("light", "dark") else None


def tips():
    """部品の説明を表示するか。"""
    return load().get("tips") is not False


def auto_open():
    """最後に開いたプロジェクトを、起動したときに自動で開くか。"""
    return load().get("autoOpen") is True


def recent():
    found = load().get("recentProjects", [])
    return [item for item in found if isinstance(item, str)] if isinstance(found, list) else []


def remember(root):
    root = str(root)
    save(recentProjects=[root, *(item for item in recent() if item.casefold() != root.casefold())][:RECENT])


def forget(root):
    """最近開いたプロジェクトの一覧から除く。"""
    save(recentProjects=[item for item in recent() if item.casefold() != str(root).casefold()])
