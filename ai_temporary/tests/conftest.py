"""試験用のプロジェクト。文書の例を基に作り、各試験で一部だけを書き換える。"""

import copy
import json
from pathlib import Path
import re

import pytest

from table_master.adapters.project import Project
from table_master.application import queries
from table_master.cli import execute

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "documents/02-DataFormat.md").read_text("utf-8")
EXAMPLES = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", TEXT, re.S)]
SETTINGS, ITEM, CATEGORY, MONEY, STORAGE = EXAMPLES


@pytest.fixture(autouse=True)
def personal(tmp_path, monkeypatch):
    """利用者の個人設定を、読み書きしない。"""
    monkeypatch.setenv("TABLEMASTER_SYSTEM", str(tmp_path / "System"))
    monkeypatch.delenv("TABLEMASTER_PROJECT", raising=False)


def table(columns, rows=(), **items):
    """最小のテーブル。カラムは {名前: 設定} で書く。"""
    return dict(type="Table", formatVersion=1, columns=[dict(name=n, **c) for n, c in columns.items()], **items, rows=list(rows))


class Sandbox:
    def __init__(self, root):
        self.root = root
        self.write("Demo.tm.json", SETTINGS)

    def write(self, file, data):
        path = self.root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, indent="\t").encode())
        return path

    def put(self, **tables):
        for name, data in tables.items():
            self.write(f"Tables/{name}.json", data)

    def project(self):
        return Project(self.root)

    def run(self, *args):
        return execute([args[0], *args[1:], "--project", str(self.root)])

    def check(self, name=None, export=False):
        """（エラー、警告）のそれぞれを、（コード、テーブル、カラム、行）の一覧で返す。"""
        found = queries.validate(self.project(), name, export)[:2]
        return tuple([(p.code, *(p.place.get(k) for k in ("table", "column", "row"))) for p in part] for part in found)


@pytest.fixture
def empty(tmp_path):
    return Sandbox(tmp_path / "プロジェクト")


@pytest.fixture
def sandbox(empty):
    empty.put(Item=copy.deepcopy(ITEM), InitialMoney=MONEY, InventoryItem=table(
        dict(item_id=dict(reference=dict(table="Item", column="id", display="name")), count=dict(type="int", default=1)),
        [dict(item_id=100101)], primaryKey=dict(columns=["item_id"])), Storage=STORAGE)
    empty.write("Tables/Enums/ItemCategory.json", CATEGORY)
    return empty
