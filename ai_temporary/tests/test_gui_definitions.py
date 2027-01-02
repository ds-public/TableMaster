"""画面でのシステム行、参照、検査、カラムとテーブルの操作。"""

import json
import random
import re
import shutil

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from conftest import ROOT, Sandbox, table
from table_master.adapters import view
from table_master.application.operations import OPERATIONS
from table_master.gui.tips import message
from table_master.gui import tables
from table_master.gui.forms import ENUM, REFERENCE
from table_master.gui.single import Single
from test_editing import KEY
from test_gui import ALT, K, LEFT, NONE, app, drive, small  # noqa: F401


def popup(d, item, column, change=None, key=K.Key_Return):
    """システム行のセルをダブルクリックして開き、change で入力して key を押す。"""
    s = d.sheet
    if isinstance(s, Single):
        rect = s.system_rect(item, d.column(column))
    else:
        s.pick(item, d.column(column))
        rect = s.system_rect(item, d.column(column))
    QTest.mouseDClick(s.viewport(), LEFT, NONE, rect.center() if isinstance(s, Single) else rect.topLeft() + QPoint(6, 6))
    found = d.window.popup
    assert found and found.item == item and found.column.name == column and found.isVisible()
    if change:
        change(found)
    if key:
        QTest.keyClick(d.app.focusWidget() if found.isAncestorOf(d.app.focusWidget()) else found, key)
    return found


def dialog(d, action, change):
    """ダイアログを開く操作を行い、change で入力して確定する。"""
    seen = []

    def run(form):
        seen.append(form)
        change(form)
        if hasattr(form, "finish"):
            form.finish()
        return form.result()
    d.window.run_dialog = run
    d.do(action)
    d.app.processEvents()
    assert seen
    return seen[0]


def choose(box, value):
    index = next(n for n in range(box.count()) if box.itemData(n) == value)
    box.setCurrentIndex(index)


def recorded(d):
    """画面から適用した操作列を集める。"""
    session, items = d.window.session, []
    real = session.perform

    def perform(ops, *args):
        done = real(ops, *args)
        items.extend(json.loads(json.dumps(ops)))
        return done
    session.perform = perform
    return items


def codes(d, name=None):
    return [p.code for p, _ in d.window.inspection.model.items if name is None or p.place.get("table") == name]


# ---- システム行


def test_every_operation_has_a_counterpart(drive, sandbox, tmp_path):
    """画面の操作だけで操作列の全種類を行い、同じ操作列を CLI で適用した結果と、1 バイトも違わない。"""
    shutil.copytree(sandbox.root, tmp_path / "copy")
    other = Sandbox(tmp_path / "copy")
    d = drive(sandbox)
    d.open("Item")
    items = recorded(d)
    d.answers = [0] * 20
    w = d.window
    popup(d, 0, "price_buy", lambda p: choose(p.target, "server"))
    popup(d, 1, "price_buy", lambda p: (p.more.click(), p.lines[-1].name.setText("by_price")))
    popup(d, 2, "price_buy", lambda p: (p.name.setText("cost"), p.obsolete.setText("使わない")))
    popup(d, 3, "cost", lambda p: choose(p.type.kind, "long"))
    popup(d, 4, "cost", lambda p: (p.low.setText("1"), p.high.setText("５００"), p.default.setText("10")))
    popup(d, 5, "cost", lambda p: (p.title.setText("原価"), p.memo.setPlainText("説明\n2 行目")))
    popup(d, 1, "id", lambda p: p.lines[0].unique.click())
    popup(d, 1, "id", lambda p: p.lines[0].unique.click())
    dialog(d, "add_column", lambda f: (f.name.setText("weight"), choose(f.type.kind, "float"), f.type.nullable.click()))
    assert d.sheet.doc.cells[d.sheet.info()][0].name == "weight"
    dialog(d, "copy_column", lambda f: None)
    d.do("take_column")
    dialog(d, "insert_column", lambda f: None)
    d.do("delete_column")
    d.sheet.select(1, d.column("weight2"))
    d.do("column_left")
    d.do("delete_column")
    d.sheet.select(1, d.column("name"))
    d.compose("値")
    d.key(K.Key_Return)
    d.sheet.select(len(d.sheet.doc.order), 0)
    d.type("900")
    d.key(K.Key_Return)
    d.sheet.select(0, 0)
    d.type("901")  # ChangeKey にあたる、キーの変更
    d.key(K.Key_Return)
    d.do("enabled")
    d.do("enabled")
    d.sheet.move_rows(range(0, 1), 2)
    d.sheet.doc.sort = (0, True)
    w.rearrange()
    w.fix_order()
    d.do("delete_rows")
    d.do("insert_label")
    d.compose("区切り")
    d.key(K.Key_Return)
    dialog(d, "copy_table", lambda f: f.name.setText("Copy"))
    dialog(d, "set_table", lambda f: (f.name.setText("Goods"), f.folder.setCurrentText("Shop"), f.shown.setText("商品")))
    assert w.tab.name == "Goods" and w.session.catalog.tables["Goods"].file == "Tables/Shop/Goods.json"
    d.do("delete_table")
    dialog(d, "new_table", lambda f: f.name.setText("Made"))
    assert w.tab.name == "Made"
    w.actions_["new_group"] = next(a for a in w.tree_menu(None).actions() if a.text() == "グループを追加…")
    dialog(d, "new_group", lambda f: (f.name.setText("Kinds"), f.shown.setText("種別")))
    for group in ("Kinds", "Enums"):
        w.actions_["set_group"] = next(a for a in w.tree_menu(w.tree.find(group=group)).actions() if a.text() == "グループの設定…")
        dialog(d, "set_group", lambda f: (f.name.setText(f.group + "2"), f.memo.setPlainText("説明")))
    w.move_group("Kinds2", "", "Enums2")
    w.delete_group("Kinds2")
    used = {item["op"] for item in items}
    assert used == OPERATIONS.keys() - {"ChangeKey"}
    d.do("save")
    path = other.write("../ops.json", dict(type="Operations", formatVersion=1, operations=items))
    result = other.run("apply", "--input", str(path), "--confirm")
    assert result["success"], result["errors"]
    assert d.files() == {p.name: p.read_bytes() for p in (other.root / "Tables").rglob("*.json")}


def test_table_of_counterparts_is_complete():
    """GUI 仕様の対応表に、CLI の全コマンドと全操作がある。"""
    from table_master.cli.commands import COMMANDS
    text = (ROOT / "documents/04-GuiSpecification.md").read_text("utf-8").partition("## 7.")[2]
    found = set(re.findall(r"`([^`]+)`", "\n".join(line.split("|")[1] for line in text.splitlines() if line.startswith("|"))))
    assert found == COMMANDS.keys() | OPERATIONS.keys()


def test_popup_can_be_cancelled_or_corrected(drive, small):
    d = drive(small)
    s = d.open("T")
    s.write({(0, 1): "x"}, "")
    d.do("save")
    before = json.dumps(d.window.session.table("T").data)
    popup(d, 2, "name", lambda p: p.name.setText("other"), K.Key_Escape)
    assert d.window.popup is None and not d.window.session.dirty
    # 誤りがある間は、Enter でも外側のクリックでも閉じない
    p = popup(d, 2, "name", lambda p: p.name.setText("1x"))
    assert d.window.popup is p and "英字で始まる" in p.notice.text()
    current = s.current
    d.click(s.x(0) + 5, s.y(3) + 5)
    assert d.window.popup is p and s.current == current
    p.name.setText("ID")
    QTest.keyClick(p.name, K.Key_Return)
    assert d.window.popup is p and p.isVisible() and "すでにあります" in p.notice.text()
    # 直して外側をクリックすると確定する。そのクリックは、ほかの操作に使わない
    p.name.setText("title")
    d.click(s.x(0) + 5, s.y(3) + 5)
    assert d.window.popup is None and s.current == current and d.column("title") == 1 and d.values()[0]["title"] == "x"
    d.do("undo")
    assert json.dumps(d.window.session.table("T").data) == before
    # 値が失われる変更は確認し、取り消したら続けて直せる
    d.answers = [1]
    p = popup(d, 3, "name", lambda p: choose(p.type.kind, "int"))
    assert d.window.popup is p and p.isVisible() and "失われます" in d.asked[-1][1] and not d.window.session.dirty
    d.answers = [0]
    QTest.keyClick(p, K.Key_Return)
    assert d.window.popup is None and "name" not in d.values()[0]
    # 変えずに確定しても、変更とみなさない
    d.do("save")
    for item in range(6):
        popup(d, item, "rate")
        assert d.window.popup is None
    assert not d.window.session.dirty and not d.window.session._lock


def test_popup_and_shortcuts(drive, small):
    """ポップアップを開いたまま保存しても、入力した内容が入る。"""
    d = drive(small)
    d.open("T")
    popup(d, 5, "name", lambda p: p.title.setText("名称"), None)
    d.do("save")
    assert d.window.popup is None and "名称" in (small.root / "Tables/T.json").read_text("utf-8")
    popup(d, 2, "name", lambda p: p.name.setText("?"), None)
    d.do("save")
    assert d.window.popup and not d.window.close()
    QTest.keyClick(d.window.popup, K.Key_Escape)


def test_system_cells_by_keyboard(drive, small):
    d = drive(small)
    s = d.open("T")
    d.key(K.Key_Up)
    assert s.picked == (5, 0)
    before = json.dumps(d.values())
    for key in (K.Key_Delete, K.Key_Space, K.Key_A):
        d.key(key)
    for action in ("paste", "cut", "fill_down", "insert_rows", "delete_rows", "enabled"):
        d.do(action)
    assert json.dumps(d.values()) == before and s.picked == (5, 0) and not s.editor.active
    d.key(K.Key_Up, times=9)
    d.key(K.Key_Right, times=4)
    assert s.picked == (0, 4)
    d.key(K.Key_Right)
    assert s.picked == (0, 7)  # 配列のカラムは 1 つのセルとする
    d.key(K.Key_Left)
    d.key(K.Key_F2)
    assert d.window.popup.item == 0 and d.window.popup.column.name == "list"
    QTest.keyClick(d.window.popup, K.Key_Escape)
    d.key(K.Key_Down, times=6)
    assert s.picked is None and s.current == (0, 4)


def test_key_popup(drive, small):
    d = drive(small)
    d.open("T")
    session = d.window.session
    keys = lambda: {k.name: (list(k.columns), k.unique) for k in session.table("T").keys}
    popup(d, 1, "id", lambda p: p.more.click())
    dialog(d, "add_column", lambda f: (f.name.setText("sub"), choose(f.type.kind, "int")))
    popup(d, 1, "sub", lambda p: (p.lines[1].use.click(), p.lines[1].order.setValue(1), p.lines[1].name.setText("pair"), p.lines[1].unique.click()))
    assert keys() == {"": (["id"], True), "pair": (["sub", "id"], True)}
    # 複数のキーを一度に変え、消したキーの名前を使い回せる
    popup(d, 1, "id", lambda p: (p.lines[1].remove.click(), p.more.click(), p.lines[-1].name.setText("pair")))
    assert keys() == {"": (["id"], True), "pair": (["id"], False)}
    p = popup(d, 1, "id", lambda p: (p.more.click(), p.lines[-1].name.setText("PAIR")))
    assert "同じ名前" in p.notice.text()
    QTest.keyClick(p, K.Key_Escape)
    p = popup(d, 1, "rate", lambda p: p.lines[0].use.click())  # 小数はキーにできない
    assert "float" in p.notice.text()
    QTest.keyClick(p, K.Key_Escape)
    popup(d, 1, "id", lambda p: p.lines[0].use.click())
    assert "" not in keys()


def test_type_popup_and_references(drive, sandbox):
    d = drive(sandbox)
    d.open("InventoryItem")
    column = lambda name: d.window.session.table("InventoryItem").column[name]
    popup(d, 3, "count", lambda p: choose(p.type.kind, ENUM))
    assert column("count").reference == dict(table="ItemCategory", column=column("count").reference["column"], display="name")
    p = popup(d, 3, "count", None, None)
    assert p.type.kind.currentData() == ENUM and "実際の型" in p.type.result.text()
    choose(p.type.kind, REFERENCE)
    choose(p.type.table, "Item")
    assert p.type.column.currentData() == "id" and p.type.display.currentData() == "name"
    QTest.keyClick(p, K.Key_Return)
    assert column("count").reference == dict(table="Item", column="id", display="name") and column("count").type == "long"
    popup(d, 3, "count", lambda p: (choose(p.type.kind, "int"), p.type.array.click(), p.type.length.setValue(3)))
    assert column("count").reference is None and column("count").length == 3 and d.sheet.columns() == 4


def test_check_popup(drive, small):
    d = drive(small)
    d.open("T")
    data = lambda name: d.window.session.table("T").column[name].data
    p = popup(d, 4, "id", lambda p: (p.low.setText("5"), p.high.setText("x")))
    assert "最大: " in p.notice.text()
    p.high.setText("")
    p.default.setText("4")
    QTest.keyClick(p, K.Key_Return)
    assert "既定値が検査の条件に合いません" in p.notice.text()
    p.default.setText("9")
    QTest.keyClick(p, K.Key_Return)
    assert data("id")["range"] == [5, None] and data("id")["default"] == 9
    p = popup(d, 4, "name", None, None)
    assert p.low is None and not p.default.isEnabled()
    p.limit.setText("2")
    p.localize.click()
    QTest.keyClick(p, K.Key_Return)
    assert data("name")["maxLength"] == 2 and data("name")["localize"] is True and "limit" not in data("name")
    popup(d, 3, "flag", lambda p: p.type.nullable.click())
    popup(d, 4, "flag", lambda p: choose(p.default, False))
    assert data("flag")["default"] is False
    popup(d, 4, "flag", lambda p: choose(p.default, None))
    assert "default" not in data("flag")


def test_shared_definition_is_read_only(drive, sandbox):
    d = drive(sandbox)
    d.open("Storage")
    p = popup(d, 3, "item_id", None, None)
    assert p.shared == "InventoryItem"
    from PySide6.QtWidgets import QPushButton
    p.findChild(QPushButton).click()
    assert d.window.popup is None and d.window.tab.name == "InventoryItem"
    d.open("Storage")
    d.window.update_status()
    assert not d.window.actions_["add_column"].isEnabled()
    # 共有をやめると、自分で持つ
    dialog(d, "set_table", lambda f: choose(f.source, None))
    popup(d, 5, "count", lambda p: p.title.setText("数"))
    assert d.window.session.table("Storage").data["columns"][1]["displayName"] == "数"


def test_single_table_popup(drive, sandbox):
    d = drive(sandbox)
    s = d.open("InitialMoney")
    popup(d, 5, "ticket", lambda p: p.title.setText("券"))
    assert d.window.session.table("InitialMoney").column["ticket"].data["displayName"] == "券"
    s.select(0, 0)
    d.key(K.Key_Right)
    assert s.picked == (2, 0)
    d.key(K.Key_Return)
    assert d.window.popup.item == 2
    QTest.keyClick(d.window.popup, K.Key_Escape)
    d.key(K.Key_Left)
    assert s.picked is None and s.current == (0, 0)


# ---- 参照の入力


@pytest.fixture
def linked(empty):
    target = table(dict(id=dict(type="int"), name=dict(type="string")),
                   [dict(id=n, name=t) for n, t in ((10, "薬草"), (11, "毒消し草"), (12, "鉄の剣"), (110, "鉄の盾"))] + [{"#disabled": True, "id": 13, "name": "没"}], **KEY)
    source = table(dict(id=dict(type="int"), ref=dict(reference=dict(table="A", column="id", display="name"), nullable=True)),
                   [dict(id=1, ref=10), dict(id=2, ref=13), dict(id=3)], **KEY)
    empty.put(A=target, B=source)
    return empty


def listed(s):
    return [item[1] for item in s.choices.list.items] if s.choices.isVisible() else None


def test_choices_without_opening_the_target(drive, linked):
    d = drive(linked)
    s = d.open("B")
    assert [t.name for t in d.window.pages()] == ["B"]
    s.select(2, 1)
    d.key(K.Key_Down, ALT)
    assert listed(s) == ["10: 薬草", "11: 毒消し草", "12: 鉄の剣", "110: 鉄の盾"]  # 無効なものは出さない
    d.key(K.Key_Down, times=2)
    d.key(K.Key_Return)
    assert d.values()[2]["ref"] == 11 and not s.choices.isVisible() and s.current == (3, 1)
    # 表示の文字で絞り込み、1 つに決まれば Enter で入る
    s.select(2, 1)
    d.compose("鉄の")
    assert listed(s) == ["12: 鉄の剣", "110: 鉄の盾"]
    d.key(K.Key_Return)
    assert s.editor.active and d.values()[2]["ref"] == 11
    d.compose("盾")
    d.key(K.Key_Return)
    assert d.values()[2]["ref"] == 110
    # キーでも絞り込み、先頭が合うものを先に並べる
    s.select(2, 1)
    d.type("1")
    assert listed(s)[0].startswith("1")
    d.type("0")
    assert listed(s) == ["10: 薬草", "110: 鉄の盾"]
    d.key(K.Key_Tab)
    assert d.values()[2]["ref"] == 10
    # クリックで選ぶ
    s.select(2, 1)
    s.edit()
    assert s.choices.currentIndex().row() == 0  # 今の値
    QTest.mouseClick(s.choices.viewport(), LEFT, NONE, s.choices.visualRect(s.choices.list.index(2)).center())
    assert d.values()[2]["ref"] == 12 and not s.editor.active
    # 印のクリックで開く
    box = s.arrow()
    d.click(box.center().x(), box.center().y())
    assert s.choices.isVisible()
    d.key(K.Key_Escape)
    assert not s.choices.isVisible() and d.values()[2]["ref"] == 12


def test_value_outside_the_choices_is_marked(drive, linked):
    d = drive(linked)
    s = d.open("B")
    assert codes(d) == ["BROKEN_REFERENCE"] and list(s.doc.marks) == [(1, 1)]
    s.select(2, 1)
    d.type("999")
    assert listed(s) is None
    d.key(K.Key_Return)
    assert d.values()[2]["ref"] == 999 and codes(d) == ["BROKEN_REFERENCE"] * 2
    text = s.describe(s.x(1) + 3, s.y(2) + 3)
    assert text.startswith("エラー: ") and "999" in text
    s.select(2, 1)
    d.type("abc")
    d.key(K.Key_Return)
    assert s.editor.active
    d.key(K.Key_Escape)


def test_changing_the_target_is_seen_at_once(drive, linked):
    """参照先を変えると、保存しなくても、参照元の表示と検査の結果が変わる。"""
    d = drive(linked)
    b = d.open("B")
    a = d.open("A")
    a.select(0, 1)
    d.compose("上薬草")
    d.key(K.Key_Return)
    a.switch([4], True)
    assert "B" not in {p.place.get("table") for p, _ in d.window.inspection.model.items}
    d.answers = [0]
    a.switch([0], False)
    assert codes(d, "B") == ["BROKEN_REFERENCE"]
    d.open("B")
    assert b.doc.shown(d.values()[0], 1) == "10: 上薬草" and list(b.doc.marks) == [(0, 1)]
    b.select(0, 1)
    d.key(K.Key_Down, ALT)
    assert "10: 上薬草" not in listed(b) and "13: 没" in listed(b)
    d.key(K.Key_Escape)
    d.do("undo")
    d.do("undo")
    d.do("undo")
    assert not d.window.session.dirty and codes(d, "B") == ["BROKEN_REFERENCE"] and [p.place["row"] for p, _ in d.window.inspection.model.items] == [2]


def test_going_to_the_target_and_back(drive, linked):
    d = drive(linked)
    s = d.open("B")
    s.select(0, 1)
    d.window.open_table("A")
    d.sheet.doc.filters = {0: {"11"}}
    d.window.rearrange()
    d.open("B")
    d.do("target")
    assert d.window.tab.name == "A" and d.sheet.current == (0, 0) and not d.sheet.doc.filters
    seen = []
    d.window.run_dialog = seen.append
    d.do("uses")
    d.do("table_uses")
    assert [[p.list.topLevelItem(n).data(0, Qt.ItemDataRole.UserRole) for n in range(p.list.topLevelItemCount())] for p in seen] == [
        [("B", "ref", 1, [1])], [("B", "ref", None, None)]]
    seen[0].pick(seen[0].list.topLevelItem(0))
    assert d.window.tab.name == "B" and d.sheet.current == (0, 1)
    d.open("A")
    seen[1].pick(seen[1].list.topLevelItem(0))
    assert d.window.tab.name == "B" and d.sheet.picked == (0, 1)
    for p in seen:
        p.deleteLater()


# ---- 検査


def test_inspection_panel(drive, sandbox):
    data = json.loads((sandbox.root / "Tables/Item.json").read_text("utf-8"))
    data["rows"][1]["price_buy"] = -5
    sandbox.put(Item=data, Bad=table(dict(id=dict(type="int"), x=dict(type="int", target="client")), [dict(id=1), dict(id=1, x=2)], target="server", **KEY))
    d = drive(sandbox)
    s = d.open("Item")
    panel = d.window.inspection
    assert codes(d) == ["OUT_OF_RANGE"] and "エラー 1" in panel.amount.text()
    s.doc.filters = {0: {"100101"}}
    d.window.rearrange()
    panel.pick(panel.model.index(0, 0))
    assert s.current == (1, d.column("price_buy")) and not s.doc.filters
    # 全体を調べると、開いていないテーブルの問題も出て、CLI と同じ結果になる
    panel.whole.click()
    names = {"Bad"}
    assert names < {p.place.get("table") for p, _ in panel.model.items}
    errors, warnings = sandbox.check(export=True)
    found = [((p.code, *(p.place.get(k) for k in ("table", "column", "row"))), stops) for p, stops in panel.model.items]
    assert sorted(map(str, errors)) == sorted(str(f) for f, stops in found if stops)
    assert sorted(map(str, warnings)) == sorted(str(f) for f, stops in found if not stops)
    row = next(n for n, (p, _) in enumerate(panel.model.items) if p.code == "NEVER_EXPORTED")
    panel.pick(panel.model.index(row, 0))
    assert d.window.tab.name == "Bad" and d.sheet.picked == (0, 1) and "警告" in d.sheet.describe(d.sheet.x(1) + 3, 3)
    d.window.grab()
    panel.fold.click()
    d.window.close()
    assert view.load(sandbox.root)["panel"]["open"] is False
    again = drive(sandbox)
    assert not again.window.inspection.fold.isChecked() and not again.window.inspection.whole.isChecked()


def test_kept_findings_match_a_fresh_check(drive, sandbox):
    """控えを使った検査の結果が、無作為な操作と、元に戻す操作の後も、調べ直した結果と一致する。"""
    d, rng = drive(sandbox), random.Random(6)
    d.window.inspection.whole.click()
    session = d.window.session
    plain = lambda found: [(str(p), p.code, p.place, s) for p, s in found]
    for step in range(80):
        kind, name = rng.random(), rng.choice(["Item", "InventoryItem", "Storage", "ItemCategory"])
        rows = session.load(name).rows
        try:
            if kind < 0.25:
                session.undo()
            elif kind < 0.4:
                session.redo()
            elif kind < 0.6 and rows:
                session.perform([dict(op=rng.choice(["DisableRows", "EnableRows", "DeleteRows"]), table=name, rows=[rng.randrange(len(rows)) + 1])], "", True)
            elif kind < 0.9 and rows:
                column = rng.choice([c for c in session.table(name).columns if not c.length and c.type in ("int", "long")])
                session.perform([dict(op="SetCells", table=name, rows=[rng.randrange(len(rows)) + 1],
                                      values={column.name: rng.choice([None, -1, 1, 100101, 100102, 7])})], "", True)
            else:
                session.perform([dict(op="SetTable", table=name, values=dict(target=rng.choice(["shared", "client", "none"])))], "", True)
        except Exception as exc:
            assert "Problem" in type(exc).__name__, exc
        kept = plain(session.inspect())
        saved, session.findings = session.findings, {}
        assert kept == plain(session.inspect()), step
        session.findings = saved


# ---- テーブル


def test_making_tables_and_a_relation(drive, empty):
    """確認 3 の流れ。画面だけで列挙子とテーブルを作り、参照を設定して、値を選ぶ。"""
    d = drive(empty)
    dialog(d, "new_table", lambda f: (f.name.setText("Color"), choose(f.kind, "enum"), f.folder.setCurrentText("Enums"), f.shown.setText("色")))
    for name in ("Red", "Blue"):
        d.sheet.select(len(d.values()), 1)
        d.type(name)
        d.key(K.Key_Return)
    assert [r["value"] for r in d.values()] == [0, 1]
    dialog(d, "new_table", lambda f: f.name.setText("Flower"))
    dialog(d, "add_column", lambda f: (f.name.setText("color"), choose(f.type.kind, ENUM)))
    d.sheet.select(0, 0)
    d.type("1")
    d.key(K.Key_Tab)
    d.compose("blue")
    d.key(K.Key_Return)
    assert d.values() == [dict(id=1, color=1)] and codes(d) == []
    d.do("save")
    assert empty.run("validate", "--export")["success"] and (empty.root / "Tables/Enums/Color.json").exists()
    found = d.window.tree.findItems("色", Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive)
    assert found and found[0].parent().text(0) == "Enums (1)"


@pytest.mark.parametrize("source", [None, "InventoryItem", "InitialMoney"])
@pytest.mark.parametrize("mode", [None, "single"])
@pytest.mark.parametrize("kind", ["enum", "type", "readOnly", "readWrite"])
def test_new_tables_are_valid(drive, sandbox, kind, mode, source):
    d = drive(sandbox)
    # 選ぶ順番を変えても、選べないものは選ばれない
    dialog(d, "new_table", lambda f: (f.name.setText("New"), choose(f.mode, mode), choose(f.kind, kind), source and choose(f.source, source)))
    table = d.window.session.catalog.tables["New"]
    assert d.window.tab.name == "New" and d.window.session.catalog.usable("New")
    assert table.kind == ("readOnly" if kind == "enum" and source else kind)
    assert table.single == (source == "InitialMoney" if source else mode == "single" and kind != "enum")
    assert len(table.rows) == (table.single and kind != "type") and table.data.get("kind") == (None if table.kind in ("enum", "readOnly") else kind)
    assert source or bool(table.keys) == (not table.single and kind != "type")
    d.do("save")
    assert sandbox.check()[0] == []


def test_wrong_names_stay_in_the_dialog(drive, sandbox):
    d = drive(sandbox)

    def change(f):
        f.finish()
        assert "英字で始まる" in f.notice.text()
        f.name.setText("item")
        f.finish()
        assert "すでにあります" in f.notice.text()
        f.name.setText("Ok")
    dialog(d, "new_table", change)
    assert d.window.tab.name == "Ok"
    dialog(d, "set_table", lambda f: (choose(f.mode, "single"), f.finish(), f.reject()) and None or setattr(f, "finish", lambda: None))
    assert not d.window.session.catalog.tables["Ok"].single


def test_enum_and_single_row_are_exclusive(drive, sandbox):
    """列挙子では、行数を選べず、名前と値のカラムを選ぶ。ほかの種類では、逆になる。"""
    d = drive(sandbox)
    d.open("ItemCategory")
    states = []

    def change(f):
        state = lambda: states.append((f.mode.isEnabled(), f.form.isRowVisible(f.constant), f.form.isRowVisible(f.value), f.mode.currentData()))
        state()
        assert "複数の行だけ" in message(f.mode)
        choose(f.kind, "readWrite")
        state()
        choose(f.mode, "single")
        state()
        choose(f.kind, "enum")
        state()
        f.shown.setText("種別")
    before = d.window.session.catalog.tables["ItemCategory"].data
    dialog(d, "set_table", change)
    assert states == [(False, True, True, None), (True, False, False, None), (True, False, False, "single"), (False, True, True, None)]
    assert d.window.session.catalog.tables["ItemCategory"].data == before | dict(name="種別")
    dialog(d, "set_table", lambda f: choose(f.kind, "readOnly"))
    found = d.window.session.catalog.tables["ItemCategory"]
    assert not found.constants and found.kind == "readOnly" and "kind" not in found.data
    dialog(d, "set_table", lambda f: choose(f.kind, "enum"))
    assert found.data | dict(constants=before["constants"]) == d.window.session.catalog.tables["ItemCategory"].data
    # 名前にできるカラムがなければ、理由を示す
    d.open("InventoryItem")

    def refused(f):
        choose(f.kind, "enum")
        f.finish()
        assert "定数の名前にできるカラムがありません" in f.notice.text()
        choose(f.kind, "readOnly")
    dialog(d, "set_table", refused)


def test_kind_of_a_sharing_table(drive, sandbox):
    """定義を共有するテーブルも、種類は自分で決める。列挙子かどうかと行数は、共有元に従う。"""
    d = drive(sandbox)
    d.open("Storage")
    seen = []
    look = lambda f: seen.append(([f.kind.itemData(n) for n in range(f.kind.count())], f.kind.isEnabled(), f.mode.isEnabled()))
    dialog(d, "set_table", lambda f: (look(f), choose(f.kind, "readWrite")))
    assert d.window.session.catalog.tables["Storage"].kind == "readWrite" and d.window.session.catalog.tables["InventoryItem"].kind == "readOnly"
    dialog(d, "set_table", lambda f: (choose(f.source, "ItemCategory"), look(f)))
    assert seen == [(["type", "readOnly", "readWrite"], True, False), (["enum"], False, False)]
    assert d.window.session.catalog.tables["Storage"].kind == "enum" and "kind" not in d.window.session.catalog.tables["Storage"].data
    dialog(d, "set_table", lambda f: choose(f.source, None))
    assert d.window.session.catalog.tables["Storage"].constants


def test_renamed_table_keeps_its_tab(drive, sandbox):
    d = drive(sandbox)
    s = d.open("Item")
    s.select(1, 2)
    d.open("InventoryItem")
    d.open("Item")
    dialog(d, "set_table", lambda f: f.name.setText("Goods"))
    assert [t.name for t in d.window.pages()] == ["Goods", "InventoryItem"] and d.sheet is s and s.current == (1, 2)
    assert d.window.session.table("InventoryItem").columns[0].reference["table"] == "Goods"
    d.do("undo")
    assert [t.name for t in d.window.pages()] == ["Item", "InventoryItem"] and d.sheet is s
    d.do("redo")
    assert d.window.tab.name == "Goods"
    d.do("undo")
    d.answers = [0]
    d.do("delete_table")
    assert [t.name for t in d.window.pages()] == ["InventoryItem"] and d.window.session.table("InventoryItem").columns[0].reference is None
    d.do("undo")
    assert d.window.session.catalog.usable("Item") and not d.window.session.dirty


def test_empty_grid_and_column_width_after_rename(drive, small):
    d = drive(small)
    s = d.open("T")
    s.sizes["name"] = 123
    s.apply()
    popup(d, 2, "name", lambda p: p.name.setText("title"))
    assert s.sizes["title"] == 123
    for name in ("light", "dark"):
        d.window.change_theme(name)
        popup(d, 1, "id", None, None)
        assert not d.window.grab().isNull()
        QTest.keyClick(d.window.popup, K.Key_Escape)
