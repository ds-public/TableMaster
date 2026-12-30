"""タブとグループを、まとめて開く、閉じる。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QTabBar

from conftest import table
from table_master.gui import window
from test_editing import KEY
from test_gui import app, drive  # noqa: F401
from test_groups_gui import menu


@pytest.fixture
def box(empty):
    columns = dict(id=dict(type="int"), name=dict(type="string", nullable=True))
    for name in ("Box/A", "Box/B", "Box/C", "X", "Y"):
        empty.write(f"Tables/{name}.json", table(columns, [dict(id=1, name="old")], **KEY))
    return empty


def tabs(d):
    return [tab.name for tab in d.window.pages()]


def edit(d, *names):
    for name in names:
        d.open(name)
        d.window.apply([dict(op="SetCells", table=name, rows=[1], values=dict(name="new"))], "x", d.window.tab)


def on_disk(d, name):
    return b"new" in d.files()[f"{name}.json"]


def choose(d, tab, text):
    pages = d.window.pages()
    next(a for a in d.window.tab_menu(pages[tab]).actions() if a.text() == text).trigger()
    d.app.processEvents()


def test_open_and_close_a_group(drive, box):  # noqa: F811
    d = drive(box)
    group = lambda: d.window.tree.find(group="Box")
    d.open("X")
    d.open("B")
    assert menu(d, group())["テーブルをすべて閉じる"].isEnabled()
    menu(d, group())["テーブルをすべて開く"].trigger()
    assert tabs(d) == ["X", "B", "A", "C"] and d.window.tab.name == "B" and not d.asked
    assert not menu(d, group())["テーブルをすべて開く"].isEnabled()
    menu(d, group())["テーブルをすべて閉じる"].trigger()
    assert tabs(d) == ["X"] and d.sheet.isVisible() and not d.asked and not menu(d, group())["テーブルをすべて閉じる"].isEnabled()
    # ほかのグループの表を開いているときは、最初のテーブルを前に出す
    menu(d, group())["テーブルをすべて開く"].trigger()
    d.app.processEvents()
    assert tabs(d) == ["X", "A", "B", "C"] and d.window.tab.name == "A" and d.sheet.isVisible()


def test_ask_for_each_table(drive, box):  # noqa: F811
    d = drive(box)
    edit(d, "A", "B", "C", "X")
    d.open("Y")
    d.answers = [0, 1, 2]
    menu(d, d.window.tree.find(group="Box"))["テーブルをすべて閉じる"].trigger()
    # 保存、破棄、中断。閉じたのは、中断する前までとする
    assert [text.split("」")[0] for _, text in d.asked] == ["「A", "「B", "「C"]
    assert tabs(d) == ["C", "X", "Y"] and d.window.tab.name == "C" and d.sheet.isVisible() and d.window.session.dirty == {"C", "X"}
    assert on_disk(d, "A") and not on_disk(d, "B") and not on_disk(d, "C")
    assert d.values("B")[0]["name"] == "old" and d.values("C")[0]["name"] == "new"
    # 捨てた変更も、元に戻せる
    d.do("undo")
    assert d.values("B")[0]["name"] == "new" and d.window.tab.name == "B"


def test_close_all_and_the_others(drive, box):  # noqa: F811
    d = drive(box)
    d.open("X")
    assert [a.isEnabled() for a in d.window.tab_menu(d.window.tab).actions()] == [True, False]
    edit(d, "A", "B")
    d.answers = [1]
    choose(d, 1, "このテーブル以外を閉じる")
    assert tabs(d) == ["A"] and d.window.tab.name == "A" and d.window.session.dirty == {"A"} and len(d.asked) == 1
    d.open("Y")
    d.answers = [0]
    choose(d, 0, "すべてのテーブルを閉じる")
    assert tabs(d) == [] and not d.window.session.dirty and on_disk(d, "A") and not d.window.session.holding
    assert d.open("A").isVisible()


def test_close_button_asks_too(drive, box):  # noqa: F811
    d = drive(box)
    edit(d, "A", "X")
    bar = d.window.tabs.tabBar()
    side = next(s for s in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide) if bar.tabButton(0, s))
    d.answers = [2]
    bar.tabButton(0, side).click()
    assert tabs(d) == ["A", "X"] and len(d.asked) == 1
    d.answers = [1]
    bar.tabButton(0, side).click()
    assert tabs(d) == ["X"] and d.window.session.dirty == {"X"} and d.window.tab.name == "X"
    d.answers = [0]
    bar.tabButton(0, side).click()
    assert tabs(d) == [] and on_disk(d, "X") and not on_disk(d, "A")


def test_linked_changes_and_new_tables(drive, sandbox):  # noqa: F811
    d, seen = drive(sandbox), []
    d.open("Item")
    d.answers = [0]
    d.window.apply([dict(op="SetCells", table="Item", rows=[1], values=dict(id=777))], "x", d.window.tab)
    linked = d.window.session.linked("Item") - {"Item"}
    for name in linked:
        d.open(name)
    ask = d.window.ask
    d.window.ask = lambda title, text, buttons, detail="": (seen.append(detail), ask(title, text, buttons, detail))[1]
    d.answers = [1]
    choose(d, 0, "すべてのテーブルを閉じる")
    # 一緒に捨てたテーブルは、もう尋ねない
    assert len(seen) == 1 and all(d.window.title(name) in seen[0] for name in linked) and tabs(d) == [] and not d.window.session.dirty
    # 保存していない新しいテーブルは、捨てると一覧からも消える
    d.window.apply([dict(op="CreateTable", table="Fresh", data=table(dict(id=dict(type="int")), **KEY))], "x")
    d.open("Fresh")
    d.answers = [1]
    choose(d, 0, "すべてのテーブルを閉じる")
    assert tabs(d) == [] and not d.window.tree.find("Fresh") and not d.window.session.dirty


def test_context_menu_of_the_tab(drive, box, monkeypatch):  # noqa: F811
    d, seen = drive(box), []
    d.open("X")
    bar = d.window.tabs.tabBar()

    class Menu(QMenu):
        def exec(self, *_):
            seen.append([a.text() for a in self.actions()])
    monkeypatch.setattr(window, "QMenu", Menu)
    bar.customContextMenuRequested.emit(bar.tabRect(0).center())
    bar.customContextMenuRequested.emit(QPoint(bar.tabRect(0).right() + 200, 5))
    assert seen == [["すべてのテーブルを閉じる", "このテーブル以外を閉じる"]] and bar.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


def test_save_the_table_or_the_project(drive, box):  # noqa: F811
    d = drive(box)
    actions, session = d.window.actions_, d.window.session
    texts = [a.text() for a in next(a.menu() for a in d.window.menuBar().actions() if a.text() == "ファイル").actions()]
    assert texts[1:3] == ["テーブルを保存", "プロジェクトを保存"]
    state = lambda: (actions["save_table"].isEnabled(), actions["save"].isEnabled())
    assert state() == (False, False)
    edit(d, "A", "X")
    d.window.apply([dict(op="CreateGroup", group="New")], "x")
    d.open("Y")
    assert state() == (False, True)
    d.open("X")
    assert state() == (True, True)
    d.do("save_table")
    assert on_disk(d, "X") and not on_disk(d, "A") and session.dirty == {"A", ""} and state() == (False, True)
    assert "「X」を保存しました" in d.window.statusBar().currentMessage() and not (box.root / "Tables/New").exists()
    # 入力の途中の値も、確定してから保存する
    d.sheet.select(0, 1)
    d.type("new2")
    assert state() == (True, True)
    d.do("save_table")
    assert b"new2" in d.files()["X.json"] and session.dirty == {"A", ""}
    d.do("save")
    assert on_disk(d, "A") and (box.root / "Tables/New").is_dir() and not session.dirty and state() == (False, False) and not d.asked


def test_save_the_table_with_its_links(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("Item")
    d.answers = [0]
    d.window.apply([dict(op="SetCells", table="Item", rows=[1], values=dict(id=777))], "x", d.window.tab)
    assert len(d.window.session.dirty) > 1
    d.do("save_table")
    assert not d.window.session.dirty and "関係する変更も保存しました" in d.window.statusBar().currentMessage()


def test_keys_to_save(drive, box):  # noqa: F811
    d = drive(box)
    edit(d, "A", "X")
    d.key(Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert d.window.session.dirty == {"A"} and on_disk(d, "X")
    # 前面のテーブルに変更がなければ、何も保存しない
    d.key(Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert d.window.session.dirty == {"A"}
    d.key(Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert not d.window.session.dirty and on_disk(d, "A")
