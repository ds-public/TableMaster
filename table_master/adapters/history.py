"""保存履歴。世代の一覧と、各世代の変更前・変更後の内容を History/ に残す。

コピー元: TileMapMaster tile_map_master/adapters/history.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: プロジェクト全体で 1 つの一覧とする。

- Index.json  世代の一覧と、現在の位置。保存と同じ保存単位で更新する。
- {識別子}/   反映を終えた復旧記録のフォルダ。形式は transactions.py と同じ。

Index.json にない世代のフォルダは不要なもので、次の保存で片付ける。
"""

import json
import shutil

from ..core.forms import encode
from ..core.problem import Problem
from . import settings, transactions
from .files import content, digest, safe
from .locking import FOLDER as PRIVATE

FOLDER = f"{PRIVATE}/History"
INDEX = f"{FOLDER}/Index.json"
FIELDS = dict(id=str, createdAt=str, owner=str, command=str, message=str, size=int, fileCount=int)


def capacity():
    """プロジェクト全体の上限。バイト数。"""
    return settings.number("historyMegabytes") * (1 << 20)


def read(root):
    """世代の一覧（古い順）と、適用済みの世代数。読めない場合は履歴なしとみなす。"""
    try:
        data = json.loads(content(safe(root, INDEX)) or b"{}")
        items, position = data["generations"], data["position"]
        if data["type"] == "History" and data["formatVersion"] == 1 and type(position) is int \
                and 0 <= position <= len(items) \
                and all(item.keys() == FIELDS.keys() and all(type(item[k]) is t for k, t in FIELDS.items())
                        for item in items):
            return dict(generations=items, position=position)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        pass
    return dict(generations=[], position=0)


def write(book):
    return encode(dict(type="History", formatVersion=1, position=book["position"], generations=book["generations"]))


def add(root, item):
    """新しい世代を加えた一覧の、書き込む内容と、世代を残せるかを返す。残せない場合は、履歴を空にする。"""
    book, limit = read(root), capacity()
    kept = item["size"] <= limit
    # 間の世代が抜けると以前の世代へ戻せないので、残せないときは全部除く。
    items = book["generations"][:book["position"]] + [item] if kept else []
    while len(items) > settings.number("historyGenerations") or sum(g["size"] for g in items) > limit:
        del items[0]
    return {INDEX: write(dict(generations=items, position=len(items)))}, kept


def clean(root):
    """一覧にない世代のフォルダを削除する。編集権を取得してから呼ぶ。"""
    folder = safe(root, FOLDER)
    used = {item["id"] for item in read(root)["generations"]}
    for item in folder.iterdir() if folder.is_dir() else ():
        if item.is_dir() and item.name not in used:
            shutil.rmtree(item, ignore_errors=True)


def step(root, token, undo):
    """世代に含まれる制作ファイルの、（変更前の照合値、変更後の内容）を得る。undo なら、向きを逆にする。"""
    folder = safe(root, f"{FOLDER}/{token}")
    part, old, new = ("Original", "after", "before") if undo else ("Modified", "before", "after")
    result = {}
    for number, item in enumerate(transactions.read_record(folder)["files"]):
        if item["path"].startswith(PRIVATE + "/"):
            continue
        data = content(folder / part / str(number))
        if (None if data is None else digest(data)) != item[new]:
            raise Problem("READ_FAILED", f"保存履歴にある {item['path']} の内容が壊れています。", file=item["path"])
        result[item["path"]] = item[old], data
    return result
