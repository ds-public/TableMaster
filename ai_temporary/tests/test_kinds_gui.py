"""型だけを定義するテーブルの表。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QToolTip

from conftest import table
from test_editing import KEY
from test_gui import CONTROL, K, app, drive  # noqa: F401
from test_gui_definitions import choose, dialog
from table_master.gui import clipboard, theme

KEYS = [K.Key_Down, K.Key_Up, K.Key_Left, K.Key_Right, K.Key_Home, K.Key_End, K.Key_PageDown, K.Key_PageUp, K.Key_Return, K.Key_Tab, K.Key_Delete, K.Key_F2, K.Key_Space, K.Key_Backspace]


@pytest.fixture
def box(empty):
    columns = dict(id=dict(type="int"), b=dict(type="bool", default=True), c=dict(type="string", nullable=True, length=2))
    empty.put(Shape=table(columns, kind="type", **KEY), One=table(columns, kind="type", rowMode="single"), Many=table(columns, [dict(id=1), dict(id=2)], **KEY),
              Kept=table(columns, [dict(id=1, c=["x", None]), {"#label": "L"}, dict(id=2, b=False)], kind="type", **KEY),
              KeptOne=table(columns, [dict(id=1, b=False)], kind="type", rowMode="single"))
    return empty


@pytest.mark.parametrize("name", ["Shape", "One", "Kept", "KeptOne"])
def test_nothing_can_be_entered(drive, box, name):  # noqa: F811
    d = drive(box)
    d.open("Many")
    d.sheet.select(0, 0)
    d.do("copy")
    s = d.open(name)
    assert s.rows() == dict(Shape=0, One=4, Kept=3, KeptOne=4)[name]
    before = list(map(dict, s.doc.table.rows))
    s.viewport().grab()
    for held in (None, CONTROL):
        for key in KEYS:
            d.key(key, *([held] if held else []))
            if d.window.popup:
                d.window.popup.dismiss()
    s.picked = None
    d.type("5")
    assert not s.editor.active and "値は編集できません" in QToolTip.text()
    s.paste()
    s.clear()
    s.toggle()
    s.drop_down()
    for x in (5, 60, 120, 400):
        for y in (s.top + 5, s.top + 30, s.top + 55):
            d.click(x, y)
            if d.window.popup:
                d.window.popup.dismiss()
            s.describe(x, y)
    d.window.update_status()
    off = ("paste", "clear", "cut", "sequence", "insert_rows", "insert_label", "insert_copied", "delete_rows", "duplicate_rows", "enabled", "replace", "system1", "system4")
    assert not any(d.window.actions_[key].isEnabled() for key in off)
    assert list(map(dict, s.doc.table.rows)) == before and not d.window.session.dirty
    # 残っている値は、写すことができる
    if name.startswith("Kept"):
        s.select(0, 0)
        d.do("copy")
        assert clipboard.fetch() == [["1"]] and d.window.actions_["find"].isEnabled()


@pytest.mark.parametrize("name", ["Kept", "KeptOne", "Shape"])
def test_keys_and_checks_are_not_opened(drive, box, name):  # noqa: F811
    d = drive(box)
    s = d.open(name)
    for item in (0, 2, 3, 5, 1, 4)[:5 if name == "KeptOne" else 6]:
        if name == "KeptOne" and item == 1:
            item = 4
        QToolTip.hideText()
        s.pick(item, 0)
        s.ask_system()
        locked = item in (1, 4)
        assert bool(d.window.popup) != locked and (not locked or "キーと検査は設定できません" in QToolTip.text())
        if d.window.popup:
            d.window.popup.dismiss()
    assert not d.window.actions_["system4"].isEnabled() and d.window.actions_["system3"].isEnabled()
    d.open("Many")
    assert d.window.actions_["system4"].isEnabled() and d.window.actions_["system1"].isEnabled()


def test_kept_rows_are_dark(drive, box):  # noqa: F811
    """残っている行と、キーと検査の行は、暗い色で示す。"""
    d = drive(box)
    color = lambda s, x, y: s.viewport().grab().toImage().pixelColor(x, y).name()
    s = d.open("Kept")
    s.select(2, 2)
    off, plain = theme.color("disabled").name(), theme.color("field").name()
    spot = s.rect(0, 0).right() - 3, s.rect(0, 0).top() + 3
    system = lambda item: (s.system_rect(item, 0).right() - 3, s.system_rect(item, 0).top() + 3)
    assert color(s, *spot) == off and [color(s, *system(n)) == off for n in range(6)] == [False, True, False, False, True, False]
    s.freeze(False)
    dialog(d, "set_table", lambda f: choose(f.kind, "readOnly"))
    s.select(2, 2)
    assert color(s, *spot) == plain and not any(color(s, *system(n)) == off for n in range(6))
    s.select(0, 0)
    d.type("7")
    d.key(K.Key_Return)
    assert d.sheet.doc.table.rows[0]["id"] == 7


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
    table = lambda name="Many": d.window.session.catalog.tables[name]
    asked = len(d.asked)
    dialog(d, "set_table", lambda f: choose(f.kind, "type"))
    # 行は残り、確認も出さない。「+」の行だけがなくなる
    assert len(d.values()) == 2 and d.sheet.rows() == 2 and len(d.asked) == asked and table().keys
    d.sheet.viewport().grab()
    d.do("undo")
    assert table().kind == "readOnly" and d.sheet.rows() == 3
    d.do("redo")
    dialog(d, "set_table", lambda f: choose(f.kind, "readWrite"))
    assert len(d.values()) == 2 and d.sheet.rows() == 3 and table().kind == "readWrite"
    # 1 行だけのテーブルは、値を持てるようになると、1 行を持つ
    d.open("One")
    dialog(d, "set_table", lambda f: choose(f.kind, "readOnly"))
    assert d.values() == [{}] and "kind" not in table("One").data
    d.open("KeptOne")
    dialog(d, "set_table", lambda f: choose(f.kind, "readOnly"))
    assert d.values() == [dict(id=1, b=False)]
    d.do("save")


def test_a_type_is_not_a_reference_target(drive, box):  # noqa: F811
    d = drive(box)
    d.open("Many")

    def change(f):
        f.name.setText("r")
        choose(f.type.kind, "参照")
        assert [f.type.table.itemData(n) for n in range(f.type.table.count())] == ["Many"]
    dialog(d, "add_column", change)
