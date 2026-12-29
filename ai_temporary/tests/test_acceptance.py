"""受け入れ試験。マニュアルの「はじめてのテーブル」のとおりに、人間の画面での操作と AI の CLI を、作るところから出力まで通す。"""

import json

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest

from conftest import Sandbox
from reader import Reader
from table_master.cli import execute
from table_master.gui import tables
from table_master.gui.forms import ENUM
from test_gui import K, LEFT, NONE, app, drive  # noqa: F401
from test_gui_definitions import choose, codes, dialog
from test_gui_sharing import blocked, cli, until  # noqa: F401


def enter(d, row, **values):
    """「+」の行か、既存の行に、キーで入力する。"""
    for name, text in values.items():
        d.sheet.select(row, d.column(name))
        d.compose(text)
        d.key(K.Key_Return)


def test_from_nothing_to_the_game(drive, tmp_path, monkeypatch):
    root = tmp_path / "First"
    assert execute(["create-project", str(root), "--display-name", "はじめてのプロジェクト"])["success"]
    box = Sandbox.__new__(Sandbox)
    box.root = root
    d = drive(box)

    # 人間が、種別とアイテムのテーブルを作る
    dialog(d, "new_table", lambda f: (f.name.setText("ItemCategory"), f.shown.setText("アイテム種別"), choose(f.kind, tables.CONSTANTS)))
    enter(d, 0, name="Goods"), enter(d, 1, name="Equipment")
    dialog(d, "new_table", lambda f: (f.name.setText("Item"), f.shown.setText("アイテム")))
    dialog(d, "add_column", lambda f: (f.name.setText("name"), choose(f.type.kind, "string")))
    dialog(d, "add_column", lambda f: (f.name.setText("price"), choose(f.type.kind, "int")))
    dialog(d, "add_column", lambda f: (f.name.setText("category"), choose(f.type.kind, ENUM)))
    d.sheet.select(0, d.column("name"))
    dialog(d, "add_column", lambda f: (f.name.setText("next_id"), choose(f.type.kind, "int"), f.type.nullable.click()))
    enter(d, 0, id="1", name="薬草", price="10", category="goods")
    enter(d, 1, id="2", name="銅の剣", price="12000", category="equipment")
    assert [r["category"] for r in d.values()] == [0, 1]
    assert codes(d) == []
    # OS と同じ経路でダブルクリックし、離したことまで画面に伝える
    d.sheet.select(0, d.column("price"))
    place = d.sheet.system_rect(4, d.column("price")).topLeft() + QPoint(6, 6)
    QTest.mouseDClick(d.window.windowHandle(), LEFT, NONE, d.sheet.viewport().mapTo(d.window, place))
    d.window.popup.low.setText("0"), d.window.popup.high.setText("9999")
    QTest.keyClick(d.window.popup, K.Key_Return)
    assert codes(d) == ["OUT_OF_RANGE"]
    enter(d, 1, price="120")
    assert codes(d) == []
    d.do("save")
    assert not d.window.session.dirty

    # AI が、画面を止めてレコードを加える
    assert cli(d, "work", "begin", "道具を追加")["success"]
    until(d, lambda: blocked(d))
    path = tmp_path / "items.json"
    path.write_text(json.dumps([dict(id=n, name=f"道具{n}", price=n, category=0, next_id=None) for n in range(3, 23)]), "utf-8")
    assert cli(d, "put", "Item", "--input", str(path), "--message", "道具を追加")["data"]["changedRows"] == 20
    found = cli(d, "apply", "--input", str(operations(tmp_path)))
    assert found["success"], found["errors"]
    assert cli(d, "validate", "--export")["success"] and cli(d, "work", "end")["success"]
    until(d, lambda: not blocked(d))
    d.window.check_outside()
    assert len(d.values()) == 22 and d.window.tab.name == "Item"

    # 人間が調整し、参照切れを直して、出力する
    enter(d, 2, name="毒消し", next_id="1")
    d.sheet.select(0, 0)
    d.answers = [0]  # 参照元が 1 件あることの確認に、続けると答える
    d.do("disable")
    assert "参照切れ" in d.asked[-1][1]
    assert codes(d) == ["BROKEN_REFERENCE"]
    d.do("save")
    exported = lambda: list((root / "Output").rglob("*"))
    dialog(d, "export", lambda f: None)
    assert d.asked[-1][0] == "エクスポートできません" and not exported()
    d.do("undo")
    d.do("save")
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda *_: pytest.fail("フォルダを開かない"))
    dialog(d, "export", lambda f: None)
    assert d.asked[-1][0] == "エクスポート"

    # ゲーム側の読み込みで、値と検索が一致する
    for target in ("Client", "Server"):
        folder = root / "Output" / target
        data = Reader((folder / "First.tmb").read_bytes())
        names = {t["name"]: t for t in json.loads((folder / "Schema.json").read_bytes())["tables"]}
        assert names["ItemCategory"]["constants"] == [dict(name="Goods", value=0), dict(name="Equipment", value=1)]
        for item in json.loads((folder / "Expected.json").read_bytes())["tables"]:
            assert data.tables[item["name"]][0] == item["rowCount"] == (22 if item["name"] == "Item" else 2)
            assert item["rows"] and item["lookups"]
            assert all(data.row(item["name"], row["index"]) == row["values"] for row in item["rows"])
            assert all(data.find(item["name"], look["key"], look["values"])[:100] == look["indexes"] for look in item["lookups"])
        assert data.row("Item", 2) == dict(id=3, name="毒消し", next_id=1, price=3, category=0)


def operations(folder):
    path = folder / "operations.json"
    path.write_text(json.dumps(dict(type="Operations", formatVersion=1, operations=[
        dict(op="SetColumn", table="Item", name="next_id", values=dict(reference=dict(table="Item", column="id", display="name"), displayName="強化先")),
        dict(op="SetSecondaryKey", table="Item", name="by_category", key=dict(columns=["category"]))])), "utf-8")
    return path
