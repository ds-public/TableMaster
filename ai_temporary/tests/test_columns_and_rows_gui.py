"""カラムのコピーと挿入、「+」での行の追加。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QMenu

from conftest import table
from table_master.gui import window
from test_editing import KEY
from test_gui import K, SHIFT, app, drive  # noqa: F401
from test_gui_definitions import choose, dialog


def names(d):
    return [c.name for c in d.sheet.doc.table.columns]


def test_copy_and_insert_a_column(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    action = d.window.actions_["insert_column"]
    assert not action.isEnabled()
    s.select(0, d.column("price_buy"))
    d.do("take_column")
    assert action.isEnabled() and not d.window.session.dirty
    before, values = names(d), [row.get("price_buy") for row in d.values()]
    # はじめは、選んでいるカラムのすぐ右
    s.select(0, d.column("id"))
    form = dialog(d, "insert_column", lambda f: None)
    assert form.made == "price_buy2" and names(d) == [before[0], "price_buy2", *before[1:]]
    assert [row.get("price_buy2") for row in d.values()] == values
    old, new = (d.sheet.doc.table.column[n].canonical() for n in ("price_buy", "price_buy2"))
    assert old | dict(name="price_buy2") == new
    # 場所を選べ、先頭と末尾にも加えられる。続けて挿入できる
    dialog(d, "insert_column", lambda f: (f.name.setText("first"), choose(f.before, before[0]), f.only.click()))
    dialog(d, "insert_column", lambda f: (f.name.setText("last"), choose(f.before, None)))
    assert names(d) == ["first", before[0], "price_buy2", *before[1:], "last"] and all("first" not in row for row in d.values())
    # 改名すると追い、消すと無効になる。ほかのテーブルでも使えない
    d.window.actions_["take_column"].trigger()
    assert d.window.taken == ("Item", "last")
    d.window.follow_column("Item", "last", "first")
    assert d.window.taken_column().name == "first"
    d.open("ItemCategory")
    assert not action.isEnabled()
    d.open("Item")
    assert action.isEnabled()
    d.sheet.select(0, d.column("first"))
    d.answers = [0]
    d.do("delete_column")
    assert "first" not in names(d), d.asked
    assert not action.isEnabled()


def test_order_of_the_column_menu(drive, sandbox, monkeypatch):  # noqa: F811
    seen = []

    class Menu(QMenu):
        def exec(self, *_):
            seen.extend("---" if a.isSeparator() else a.text() for a in self.actions())
    d = drive(sandbox)
    s = d.open("Item")
    monkeypatch.setattr(window, "QMenu", Menu)
    s.pick(2, 1)
    s.customContextMenuRequested.emit(s.system_rect(2, 1).center())
    assert seen[:8] == ["カラムを追加…", "カラムをコピー", "カラムを挿入…", "カラムを複製…", "カラムを削除", "左へ移動", "右へ移動", "---"]


def press(d, held=None):
    s = d.sheet
    d.click(10, s.y(len(s.doc.order)) + 5, *([held] if held else []))


@pytest.mark.parametrize("ids, extra, made", [
    ((1, 2, 3, 4), {}, 5), ((7, 8), {}, 9), ((10110, 10120, 10130), {}, None), ((1, 2, 4), {}, None), ((3, 2, 1), {}, None),
    ((1,), {}, None), ((), {}, None), ((1, 2, 3), dict(range=[0, 3]), None), ((254, 255), dict(type="byte"), None)])
def test_plus_adds_a_default_row(drive, empty, ids, extra, made):  # noqa: F811
    empty.put(T=table(dict(id=dict(type="int") | extra, a=dict(type="int", default=9), b=dict(type="string", nullable=True)), [dict(id=n, a=1) for n in ids], **KEY))
    d = drive(empty)
    s = d.open("T")
    press(d)
    assert d.values() == [*(dict(id=n, a=1) for n in ids), {} if made is None else dict(id=made)]
    assert s.doc.effective(s.doc.table.rows[-1], 1) == 9 and s.region()[:2] == (len(ids), len(ids))
    d.do("undo")
    assert len(d.values()) == len(ids)


def test_plus_again_and_again(drive, empty):  # noqa: F811
    """続けて押すと、続きの番号になる。無効な行とラベルがあっても、並べ替えて見ていても、保存する順番の最後に続ける。"""
    empty.put(T=table(dict(id=dict(type="int"), k=dict(type="int")), [{"id": 1, "k": 5}, {"#label": "x"}, {"#disabled": True, "id": 2, "k": 1}], primaryKey=dict(columns=["id"])))
    d = drive(empty)
    s = d.open("T")
    for _ in range(40):
        press(d)
    assert [row.get("id") for row in d.values()] == [1, None, *range(2, 43)]
    assert s.y(s.rows() - 1) < s.viewport().height()
    # 入力の途中で押すと、確定してから加える。Shift では、行を選ぶだけにする
    s.select(0, 1)
    d.type("8")
    press(d)
    assert d.values()[0]["k"] == 8 and d.values()[-1] == dict(id=43)
    count = len(d.values())
    press(d, SHIFT)
    assert len(d.values()) == count


def test_plus_with_other_keys(drive, empty):  # noqa: F811
    """複合キーでは、連番のカラムだけを進める。文字列のキーは空欄にする。"""
    empty.put(T=table(dict(a=dict(type="int"), b=dict(type="int"), c=dict(type="string")),
                      [dict(a=1, b=1, c="x"), dict(a=1, b=2, c="y")], primaryKey=dict(columns=["a", "b", "c"])))
    d = drive(empty)
    d.open("T")
    press(d)
    assert d.values()[-1] == dict(b=3)
