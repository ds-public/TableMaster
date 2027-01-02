"""型だけを定義するテーブルの表。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QToolTip

from conftest import table
from test_editing import KEY
from test_gui import CONTROL, K, app, drive  # noqa: F401
from test_gui_definitions import choose, dialog

KEYS = [K.Key_Down, K.Key_Up, K.Key_Left, K.Key_Right, K.Key_Home, K.Key_End, K.Key_PageDown, K.Key_PageUp, K.Key_Return, K.Key_Tab, K.Key_Delete, K.Key_F2, K.Key_Space, K.Key_Backspace]


@pytest.fixture
def box(empty):
    columns = dict(id=dict(type="int"), b=dict(type="bool", default=True), c=dict(type="string", nullable=True, length=2))
    empty.put(Shape=table(columns, kind="type", **KEY), One=table(columns, kind="type", rowMode="single"), Many=table(columns, [dict(id=1), dict(id=2)], **KEY))
    return empty


@pytest.mark.parametrize("name", ["Shape", "One"])
def test_nothing_can_be_entered(drive, box, name):  # noqa: F811
    d = drive(box)
    d.open("Many")
    d.sheet.select(0, 0)
    d.do("copy")
    s = d.open(name)
    assert s.rows() == (4 if name == "One" else 0)
    s.viewport().grab()
    for held in (None, CONTROL):
        for key in KEYS:
            d.key(key, *([held] if held else []))
            if d.window.popup:
                d.window.popup.dismiss()
    s.picked = None
    d.type("5")
    assert not s.editor.active and "値を持ちません" in QToolTip.text()
    s.paste()
    s.clear()
    s.toggle()
    s.drop_down()
    for x in (5, 60, 120, 400):
        for y in (s.top + 5, s.top + 40):
            d.click(x, y)
            if d.window.popup:
                d.window.popup.dismiss()
            s.describe(x, y)
    d.window.update_status()
    off = ("paste", "clear", "cut", "sequence", "insert_rows", "insert_label", "insert_copied", "freeze", "replace")
    assert not any(d.window.actions_[key].isEnabled() for key in off)
    assert d.values() == [] and not d.window.session.dirty


@pytest.mark.parametrize("name", ["Shape", "One"])
def test_columns_can_be_changed(drive, box, name):  # noqa: F811
    d = drive(box)
    s = d.open(name)
    dialog(d, "add_column", lambda f: f.name.setText("x"))
    dialog(d, "copy_column", lambda f: None)
    names = [c.name for c in s.doc.table.columns]
    assert "x" in names and len(names) == 5 and s.doc.cells[s.info()][0].name.startswith("x")
    s.viewport().grab()
    if name == "Shape":
        # 表の端からシステム行に移り、下へは出ない
        s.pick(5, 0)
        d.key(K.Key_Down)
        assert s.picked == (5, 0)
    d.do("save")


def test_change_the_kind_while_open(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("Many")
    s.select(1, 1)
    d.do("freeze")
    d.answers = [1]
    table = lambda name="Many": d.window.session.catalog.tables[name]
    d.window.run_dialog = lambda f: (choose(f.kind, "type"), f.finish())
    d.do("set_table")
    assert len(d.values()) == 2 and table().kind == "readOnly" and "2 件を削除" in d.asked[-1][1]
    d.answers = [0]
    dialog(d, "set_table", lambda f: choose(f.kind, "type"))
    assert d.values() == [] and d.sheet.rows() == 0 and d.sheet.frozen is None
    d.sheet.viewport().grab()
    d.do("undo")
    assert len(d.values()) == 2 and d.sheet.rows() == 3
    d.do("redo")
    dialog(d, "set_table", lambda f: choose(f.kind, "readWrite"))
    assert d.sheet.rows() == 1 and table().kind == "readWrite"
    # 1 行だけのテーブルは、値を持てるようになると、1 行を持つ
    d.open("One")
    dialog(d, "set_table", lambda f: choose(f.kind, "readOnly"))
    assert d.values() == [{}] and "kind" not in table("One").data
    d.do("save")


def test_a_type_is_not_a_reference_target(drive, box):  # noqa: F811
    d = drive(box)
    d.open("Many")

    def change(f):
        f.name.setText("r")
        choose(f.type.kind, "参照")
        assert [f.type.table.itemData(n) for n in range(f.type.table.count())] == ["Many"]
    dialog(d, "add_column", change)
