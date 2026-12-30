"""ラベルの行、折り畳み、キーが重なる行、1 行ごとの色。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest

from conftest import table
from table_master.adapters import settings, view
from table_master.gui import clipboard, document, theme
from table_master.gui.grid import FOLD, NUMBER, SIDE, Grid
from test_editing import KEY
from test_gui import K, LEFT, SHIFT, app, drive  # noqa: F401

L, D = "#label", "#duplicate"


@pytest.fixture
def box(empty):
    columns = dict(id=dict(type="int"), name=dict(type="string", nullable=True), on=dict(type="bool", default=False))
    empty.put(T=table(columns, [{L: "道具"}, dict(id=1, name="a"), dict(id=2, name="b"), {"#disabled": True, "id": 3}, dict(id=4), {L: "装備"}, dict(id=5, name="c")], **KEY))
    return empty


def shown(d):
    rows = d.values()
    return [rows[n].get(L, rows[n].get("id")) for n in d.sheet.doc.order]


def head(d, row, x=6):
    d.click(x, d.sheet.y(row) + 5)


def test_label_edit_by_one_click(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select(1, 1)
    d.cell(0, 2)
    assert s.editor.active and s.editor.text() == "道具"
    # 入力欄は、どの列を押しても、左端から示す
    assert s.editor.geometry().left() == SIDE - 1
    d.compose("箱")
    d.key(K.Key_Return)
    assert d.values()[0] == {L: "道具箱"} and s.current[0] == 1 and not d.asked
    d.window.step(False)
    assert d.values()[0] == {L: "道具"}
    # Delete は文字だけを消し、値を書く操作は行を変えない
    s.select(0, 0)
    d.do("clear")
    assert d.values()[0] == {L: ""}
    s.viewport().grab()


def test_insert_label_and_fold(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    assert [s.doc.amount(n) for n in (0, 5)] == [3, 1]
    s.select(2, 1)
    d.do("insert_label")
    assert s.editor.active
    d.compose("薬")
    d.key(K.Key_Return)
    assert shown(d) == ["道具", 1, "薬", 2, 3, 4, "装備", 5] and [s.doc.amount(n) for n in (0, 2, 6)] == [1, 2, 1]
    head(d, 2)
    assert shown(d) == ["道具", 1, "薬", "装備", 5] and s.doc.is_closed(2)
    s.viewport().grab()
    # 隠れた範囲の後ろに行を加えると、開いて見せる
    s.select(3, 0)
    d.do("insert_rows")
    assert shown(d) == ["道具", 1, "薬", 2, 3, 4, None, "装備", 5] and s.current == (6, 0)
    d.do("undo")
    d.do("fold_labels")
    assert shown(d) == ["道具", "薬", "装備"]
    d.window.remember()
    d.window.close_tab(0)
    d.open("T")
    assert shown(d) == ["道具", "薬", "装備"]
    # 検査の結果などから開くと、隠れた行も示す
    d.window.goto("T", 2, "id")
    assert shown(d) == ["道具", 1, "薬", "装備"] and d.sheet.current == (1, 0)
    d.do("open_labels")
    assert len(shown(d)) == 8 and not d.sheet.doc.closed


def test_reload_keeps_folding(drive, box):  # noqa: F811
    d = drive(box)
    d.open("T")
    head(d, 0)
    data = box.root / "Tables/T.json"
    data.write_bytes(data.read_bytes().replace(b'"c"', b'"z"'))
    d.window.session.open()
    d.window.rebuild()
    assert shown(d) == ["道具", "装備", 5] and view.load(box.root)


def test_move_and_duplicate_folded(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    head(d, 0)
    s.move_rows(range(0, 1), 3)
    assert [r.get(L, r.get("id")) for r in d.values()] == ["装備", 5, "道具", 1, 2, 3, 4]
    d.do("undo")
    head(d, 0) if len(shown(d)) > 3 else None
    s.select(0, 0)
    d.do("duplicate_rows")
    assert [r.get(L, r.get("id")) for r in d.values()] == ["道具", 1, 2, 3, 4, "道具", 1, 2, 3, 4, "装備", 5]
    assert [D in r for r in d.values()] == [False] * 6 + [True] * 4 + [False] * 2


def test_freeze_with_folding(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select(6, 1)
    d.do("freeze")
    head(d, 0)
    assert s.frozen == (0, 2, 0, 1)
    s.viewport().grab()
    head(d, 0)
    assert s.frozen == (0, 6, 0, 1)


def test_duplicated_row(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select(1, 0)
    d.do("duplicate_rows")
    assert d.values()[2] == {D: True, "id": 1, "name": "a"} and s.current == (2, 0) and not d.asked
    said = []
    s.complain = lambda text, *_: said.append(text)
    assert s.doc.locked(2, 1) and not s.doc.locked(2, 0) and not s.doc.enabled(2)
    s.select(2, 1)
    d.type("x")
    assert not s.editor.active and said.pop() == document.REPEATED
    d.do("clear")
    assert said.pop() == document.REPEATED
    d.cell(2, 2)
    head(d, 2, NUMBER + 10)
    assert said and d.values()[2] == {D: True, "id": 1, "name": "a"}
    s.viewport().grab()
    d.do("hide")
    assert shown(d) == ["道具", 1, 1, 2, 4, "装備", 5]
    s = d.sheet
    assert "キーの重複 1" in d.window.tab.bar.amount.text()
    s.select(2, 0)
    d.type("9")
    d.key(K.Key_Return)
    assert d.values()[2] == dict(id=9, name="a") and not s.doc.locked(2, 1)
    d.do("undo")
    assert D in d.values()[2]


def test_insert_copied_rows(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select_range((0, 0), (2, 2))
    d.do("copy")
    assert [line[0] for line in clipboard.fetch()] == ["1", "2"]
    s.select(5, 1)
    d.do("insert_copied")
    assert shown(d) == ["道具", 1, 2, 3, 4, 1, 2, "装備", 5] and [D in r for r in d.values()[5:7]] == [True, True]
    d.do("undo")
    # 貼り付けは、ラベルの行を飛ばす
    s.select(4, 0)
    d.do("paste")
    assert [r.get(L, r.get("id")) for r in d.values()] == ["道具", 1, 2, 3, 1, "装備", 2]
    assert [D in r for r in d.values()] == [False] * 4 + [True, False, True]


def test_clear_skips_labels_and_locked(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select(1, 0)
    d.do("duplicate_rows")
    s.select_range((0, 1), (7, 1))
    d.do("clear")
    assert [r.get("name") for r in d.values()] == [None, None, "a", None, None, None, None, None] and d.values()[0] == {L: "道具"}


def test_sort_and_filter_keep_labels(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.doc.sort = (0, True)
    d.window.rearrange()
    assert shown(d) == ["道具", 4, 3, 2, 1, "装備", 5]
    d.window.fix_order()
    assert [r.get(L, r.get("id")) for r in d.values()] == ["道具", 4, 3, 2, 1, "装備", 5]
    s.doc.filters = {1: {"c"}}
    d.window.rearrange()
    assert shown(d) == ["装備", 5]
    d.window.clear_view()
    d.window.finder.word.setText("装")
    assert d.window.finder.find(1) and s.current == (5, 0)


def test_stripes(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    assert Grid.striped and s.doc.striped == [False, False, True, False, False, False, False]
    paint = lambda row: s.viewport().grab().toImage().pixelColor(s.x(2) - 4, s.y(row) + 3).name()
    s.select(6, 0)
    assert paint(2) == theme.color("stripe").name() != paint(1) == theme.color("field").name()
    bar = d.window.tab.bar
    bar.striping.click()
    assert paint(2) == paint(1) and not settings.stripes() and not d.window.actions_["stripe"].isChecked()
    d.do("stripe")
    assert settings.stripes() and bar.striping.isChecked() and paint(2) != paint(1)


def test_keys_on_labels(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    s.select(4, 2)
    d.key(K.Key_Down)
    assert s.current == (5, 2) and not s.editor.active and s.arrow() is None
    d.key(K.Key_F2)
    assert s.editor.text() == "装備"
    d.key(K.Key_Escape)
    d.key(K.Key_Down)
    assert s.current == (6, 2)
    QTest.mouseClick(s.viewport(), LEFT, SHIFT, QPoint(SIDE + 9, s.y(5) + 5))
    assert not s.editor.active and s.extent[0] == 5
    # 折り畳みの印の右は、行の選択
    head(d, 5, FOLD + 8)
    assert s.region() == (5, 5, 0, 2) and not s.doc.closed
    assert "1 行" in s.describe(FOLD + 8, s.y(5) + 5)


def test_deleted_label_does_not_hide_rows(drive, box):  # noqa: F811
    """ラベルを消して、折り畳んだラベルの範囲に入った行は、開いて示す。"""
    d = drive(box)
    s = d.open("T")
    d.do("fold_labels")
    s.select(1, 0)
    d.do("delete_rows")
    assert shown(d) == ["道具", 1, 2, 3, 4, 5] and not d.asked
    d.do("undo")
    assert shown(d) == ["道具", 1, 2, 3, 4, "装備", 5]
    d.do("fold_labels")
    s.select(0, 0)
    d.do("delete_rows")
    assert shown(d) == [1, 2, 3, 4, "装備"]


def test_enabled_item(drive, box):  # noqa: F811
    d = drive(box)
    s, action = d.open("T"), d.window.actions_["enabled"]
    state = lambda: (action.isEnabled(), action.isChecked())
    s.select(0, 0)
    assert state() == (False, False)
    s.select(1, 0)
    assert state() == (True, True)
    d.do("enabled")
    assert d.values()[1]["#disabled"] and state() == (True, False)
    # 混ざっていれば、すべてを有効にする。ラベルの行は変えない
    s.select_range((0, 0), (6, 0))
    assert state() == (True, False)
    d.do("enabled")
    assert not any("#disabled" in r for r in d.values()) and state() == (True, True)
    s.select(1, 0)
    d.do("duplicate_rows")
    assert state() == (False, False)
    s.select(len(s.doc.order), 0)
    assert state() == (False, False)


def test_cancelled_switch_restores_the_check(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("Item").select(0, 0)
    d.do("enabled")
    assert d.asked and d.window.actions_["enabled"].isChecked() and "#disabled" not in d.values()[0]


def test_colour_of_the_new_row(drive, box):  # noqa: F811
    d = drive(box)
    s = d.open("T")
    image = s.viewport().grab().toImage()
    assert {image.pixelColor(x, s.y(7) + 3).name() for x in (3, SIDE - 4, s.x(2) - 4)} == {theme.color("append").name()}
