"""ウィンドウの固定、クリックでの入力、メニューの並び、1 行だけのテーブルの印。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QIcon, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton

from conftest import table
from table_master import VERSION
from table_master.adapters import settings, view
from table_master.gui import help, theme, window
from table_master.gui.grid import SIDE
from table_master.gui.sheet import ROW, SYSTEM, Sheet
from test_editing import KEY
from test_gui import K, LEFT, NONE, app, drive  # noqa: F401


@pytest.fixture
def big(empty):
    columns = dict(id=dict(type="int")) | {f"c{n}": dict(type="int", nullable=True, **(dict(length=3) if n == 2 else {})) for n in range(30)}
    empty.put(T=table(columns, [dict(id=n, c0=n) for n in range(1, 201)], **KEY))
    return empty


def consistent(s):
    """見えているすべてのセルで、描く位置と、位置から求めたセルが一致する。"""
    size = s.viewport().size()
    for y in range(s.top + 3, min(size.height(), s.y(s.rows())), s.row_height):
        row = s.row_at(y)
        assert s.y(row) <= y < s.y(row) + s.row_height
    for x in range(SIDE + 2, size.width(), 7):
        column = s.column_at(x)
        assert s.x(column) <= x < s.right(column) or column == s.columns() - 1
    s.viewport().grab()


def test_freeze(drive, big):  # noqa: F811
    d = drive(big)
    s = d.open("T")
    s.select(2, 2)
    d.do("freeze")
    assert s.frozen == (0, 2, 0, 2) and d.window.actions_["freeze"].isChecked()
    y, x = s.y(1), s.x(1)
    s.verticalScrollBar().setValue(50)
    s.horizontalScrollBar().setValue(333)
    assert (s.y(1), s.x(1)) == (y, x) and s.row_at(s.top + 2 * ROW + 1) == 52
    consistent(s)
    # 動く部分と固定した部分のクリックと、固定した部分への入力
    d.click(s.pane(100, 20).left() + 30, s.top + 2 * ROW + 5)
    assert s.current[0] == 52 and s.current[1] > 2
    d.cell(1, 1)
    assert s.current == (1, 1) and s.verticalScrollBar().value() == 50
    d.type("77")
    d.key(K.Key_Return)
    assert d.values()[1]["c0"] == 77 and s.current == (2, 1) and s.verticalScrollBar().value() == 0
    # キーで動くと、固定した部分に隠れない位置まで送る
    for row, column in ((199, 31), (2, 2), (120, 5), (3, 10), (200, 0)):
        s.select(row, column)
        assert s.pane(row, column).contains(s.rect(row, column).topLeft()), (row, column)
        consistent(s)
    d.do("freeze")
    assert s.frozen is None and not d.window.actions_["freeze"].isChecked()
    consistent(s)


def test_freeze_after_scrolling(drive, big):  # noqa: F811
    """スクロールした位置では、見えている行と列だけを固定し、前の行も見られる。配列の途中でも切れる。"""
    d = drive(big)
    s = d.open("T")
    s.verticalScrollBar().setValue(100)
    s.horizontalScrollBar().setValue(s.lefts[2])
    s.select(103, 4)
    d.do("freeze")
    assert s.frozen == (100, 103, 2, 4) and s.row_at(s.top + 3 * ROW + 1) == 103 and s.column_at(s.pane(103, 4).left() + 1) == 4
    consistent(s)
    for row, column in ((0, 0), (99, 1), (103, 4), (200, 32)):
        s.select(row, column)
        assert s.pane(row, column).contains(s.rect(row, column).topLeft())
        consistent(s)
    # 記憶して、次に開いたときに戻す
    d.window.remember()
    assert view.load(big.root)["tables"]["T"]["frozen"] == (100, 103, 2, 4)
    d.window.close_tab(0)
    assert d.open("T").frozen == (100, 103, 2, 4)
    # 行が減ったら、範囲を縮める
    d.sheet.select_range((50, 0), (199, 0))
    d.do("delete_rows")
    assert d.sheet.frozen == (50, 50, 2, 4)
    consistent(d.sheet)


def test_nothing_to_freeze(drive, big):  # noqa: F811
    d = drive(big)
    s, said = d.open("T"), []
    s.complain = lambda text, *_: said.append(text)
    s.select(0, 0)
    d.do("freeze")
    assert s.frozen is None and said and not d.window.actions_["freeze"].isChecked()
    s.select(1, 0)
    d.do("freeze")
    assert s.frozen == (0, 1, 0, 0)
    consistent(s)


def test_click_to_edit(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    name = d.column("name")
    s.select(0, 0)
    d.cell(1, name)
    assert s.current == (1, name) and not s.editor.active
    d.cell(1, name)
    assert s.editor.active and s.editor.text() == d.values()[1]["name"]
    d.key(K.Key_Escape)
    # 参照は 2 回目のクリックでも始めない。範囲を選ぶドラッグと、Shift でも始めない
    for _ in range(2):
        d.cell(1, d.column("category"))
    assert not s.editor.active
    s.select(0, name)
    d.drag((s.x(name) + 8, s.y(0) + 5), (s.x(name) + 8, s.y(1) + 5))
    assert not s.editor.active and s.extent == (1, name)
    d.cell(0, name)
    assert not s.editor.active and s.extent == (0, name)
    # 1 行だけのテーブル
    s = d.open("InitialMoney")
    s.select(1, 0)
    for active in (False, True):
        QTest.mouseClick(s.viewport(), LEFT, NONE, s.rect(0, 0).topLeft() + QPoint(9, 9))
        assert s.editor.active is active


def test_menus(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w = d.window
    assert [a.text() for a in w.menuBar().actions()] == ["ファイル", "編集", "表示", "行", "カラム", "テーブル", "グループ", "ヘルプ"]
    assert w.actions_["new_group"].isEnabled() and not w.actions_["delete_group"].isEnabled()
    d.open("ItemCategory")
    assert w.chosen_group() == "Enums" and w.actions_["delete_group"].text() == "グループ「Enums」を削除" and w.actions_["set_group"].isEnabled()
    d.open("Item")
    assert not w.actions_["set_group"].isEnabled() and w.actions_["set_group"].text() == "グループの設定…"
    w.tree.setCurrentItem(w.tree.find(group="Enums"))
    d.do("delete_group")
    assert "Enums" in d.asked[-1][1]


def test_right_click(drive, sandbox, monkeypatch):  # noqa: F811
    d, seen = drive(sandbox), []

    class Menu(QMenu):
        def exec(self, *_):
            seen.append([a.text() for a in self.actions()])
    monkeypatch.setattr(window, "QMenu", Menu)
    for name in ("Item", "InitialMoney"):
        d.open(name)
        d.window.open_menu(QPoint())
    assert "ウィンドウの固定" in seen[0] and "ウィンドウの固定" not in seen[1]


def test_fold_box(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    box = d.window.tab.bar.folding
    box.click()
    assert s.folded and box.isChecked() and d.window.actions_["fold"].isChecked()
    s.fold()
    assert not s.folded and not box.isChecked()


def test_single_mark(drive, sandbox):  # noqa: F811
    tree = drive(sandbox).window.tree
    frames = set()
    for name, kind, text in (("Item", "several", "複数の行"), ("InitialMoney", "single", "1 行だけ"), ("ItemCategory", "enum", "列挙子")):
        item = tree.find(name)
        assert item.icon(0).cacheKey() == tree.icons[kind].cacheKey() and text in item.toolTip(0)
        # 枠の色は種類ごとに違い、選んでいても変わらない
        looks = {item.icon(0).pixmap(QSize(16, 16), 2, mode).toImage().pixelColor(14, 4).name() for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected)}
        assert len(looks) == 1
        frames |= looks
    assert len(frames) == 3 and all(tree.find(group=g).icon(0).isNull() for g in ("Enums",))


def test_table_menu_follows_the_tree(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w, keys = d.window, ("set_table", "copy_table", "delete_table", "table_uses")
    on = lambda: [w.actions_[key].isEnabled() for key in keys]
    menu = next(a.menu() for a in w.menuBar().actions() if a.text() == "テーブル")
    assert [a.text() for a in menu.actions()] == ["テーブルの設定…", "テーブルを追加…", "テーブルを複製…", "テーブルを削除", "", "参照元を表示する"]
    s = d.open("Item")
    assert on() == [True] * 4
    w.tree.setFocus()
    w.tree.setCurrentItem(w.tree.find(group="Enums"))
    assert on() == [False] * 4 and w.actions_["new_table"].isEnabled()
    # 表を押すと、その表が対象に戻る。たたんだグループは開かない
    d.cell(0, 1)
    assert on() == [True] * 4 and w.chosen_table() == "Item"
    d.open("ItemCategory")
    group = w.tree.find(group="Enums")
    group.setExpanded(False)
    w.tree.setFocus()
    w.tree.setCurrentItem(group)
    d.cell(0, 1)
    assert w.chosen_table() == "ItemCategory" and not group.isExpanded() and on() == [True] * 4
    # 開いていないテーブルを選んでいれば、それが対象になる
    w.tree.setCurrentItem(w.tree.find("Storage"))
    d.answers = [0]
    d.do("delete_table")
    assert "Storage" not in w.session.catalog.tables and w.tab.name == "ItemCategory"


def turn(widget, delta, held=Qt.KeyboardModifier.ControlModifier):
    place = QPointF(widget.width() / 2, widget.height() / 2)
    QApplication.sendEvent(widget, QWheelEvent(place, widget.mapToGlobal(place), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton, held, Qt.ScrollPhase.NoScrollPhase, False))


def test_row_scale(drive, big):  # noqa: F811
    d = drive(big)
    s, port = d.open("T"), d.sheet.viewport()
    box = d.window.tab.bar.scale
    assert [box.itemText(n) for n in range(box.count())] == [f"{n} %" for n in range(100, 201, 10)]
    assert (box.currentData(), s.row_height, s.system_height, s.top) == (100, ROW, SYSTEM, 6 * SYSTEM + 1)
    choose = lambda percent: (box.setCurrentIndex(box.findData(percent)), box.activated.emit(box.currentIndex()))
    s.verticalScrollBar().setValue(30)
    for percent, row, system in ((110, 22, 18), (150, 30, 24), (200, 40, 32)):
        choose(percent)
        assert (s.row_height, s.system_height, s.top, settings.row_scale()) == (row, system, 6 * system + 1, percent)
        # 見えている最初の行は変えない
        assert s.first_row() == 30
        consistent(s)
    # 固定、システム行、入力も、変えた高さで働く
    s.select(33, 3)
    d.do("freeze")
    consistent(s)
    d.click(s.x(1) + 5, 3 * s.system_height + 3)
    assert s.picked[0] == 3
    s.select(199, 1)
    assert s.y(199) + s.row_height <= port.height()
    d.type("5")
    assert s.editor.geometry().height() == s.row_height + 1
    # 入力中の文字の高さは、示しているときと同じにする
    middle = s.editor.y() + s.editor.viewport().y() + s.editor.cursorRect().center().y()
    assert abs(middle - s.rect(199, 1).center().y()) <= 2
    turn(s.editor.viewport(), -120)
    assert s.scale == 190 and s.editor.active and s.y(199) + s.row_height <= port.height()
    d.key(K.Key_Return)
    assert d.values()[199]["c0"] == 5


def test_row_scale_with_the_wheel(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("InitialMoney")
    money = d.window.tab
    s = d.open("Item")
    port, box = s.viewport(), d.window.tab.bar.scale
    turn(port, 120)
    assert s.scale == box.currentData() == 110 and s.verticalScrollBar().value() == 0
    # 細かく回るマウスでは、1 段分たまるまで変えない
    turn(port, 60)
    assert s.scale == 110
    turn(port, 60)
    assert s.scale == 120
    turn(port, 120 * 30)
    assert s.scale == 200
    turn(port, -120 * 30)
    assert s.scale == 100
    turn(port, 240)
    # 開いているほかのタブと、次の起動にも及ぶ
    assert money.bar.scale.currentData() == 120 and money.sheet.top == s.system_height + 1
    turn(money.sheet.viewport(), 120)
    assert s.scale == box.currentData() == 130
    turn(box, -120, NONE)
    assert s.scale == 130 and not d.window.session.dirty
    other = window.Window()
    assert Sheet.scale == settings.row_scale() == 130
    other.close()
    settings.save(rowScale=105)
    assert settings.row_scale() == 100


def test_colour_of_the_shown_names(drive, big):  # noqa: F811
    d = drive(big)
    s = d.open("T")
    s.select(0, 0)
    for name in (theme.LIGHT, theme.DARK):
        d.window.change_theme(name)
        image = s.viewport().grab().toImage()
        colour = lambda x, item: image.pixelColor(x, item * SYSTEM + 2).name()
        assert colour(SIDE - 4, 5) == colour(s.x(3) - 20, 5) == theme.color("heading").name() != colour(s.x(3) - 20, 4) == theme.color("head").name()
        assert colour(s.x(1) - 20, 5) == theme.color("select").name()


def test_place_of_the_window(app, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("TABLEMASTER_SYSTEM", str(tmp_path / "System"))
    made = []

    def start():
        made.append(window.Window())
        return made[-1]
    first = start()
    assert first.size() == QSize(1400, 820)
    # 見せていない画面の位置は残さない
    first.close()
    assert settings.window() == ""
    first = start()
    first.show()
    area = first.screen().availableGeometry()
    place = QRect(area.x() + 30, area.y() + 40, 500, 400)
    first.setGeometry(place)
    first.close()
    second = start()
    assert second.geometry() == place and not second.isMaximized()
    second.showMaximized()
    second.close()
    third = start()
    third.show()
    assert third.isMaximized() and third.normalGeometry() == place
    third.close()
    for wrong in ("こわれた値", "AAAA", 5):
        settings.save(window=wrong)
        assert start().size() == QSize(1400, 820)
    for each in made:
        each.close()
        each.deleteLater()


def test_about(drive, sandbox):  # noqa: F811
    w = drive(sandbox).window
    guide = next(a.menu() for a in w.menuBar().actions() if a.text() == "ヘルプ")
    assert [a.text() for a in guide.actions()] == ["このソフトウェアについて", "", "マニュアル", "困ったとき", "リリースノート"]
    seen = []
    w.run_dialog = lambda dialog: (dialog.show(), seen.append(dialog))
    w.actions_["about"].trigger()
    about = seen[0]
    texts = [label.text() for label in about.findChildren(QLabel)]
    assert {"TableMaster", f"Version {VERSION}", "MIT", "Copyright (c) 2026 DS-Works"} <= set(texts) and VERSION == "0.2.0"
    assert f"<h2>Version {VERSION}</h2>" in (help.ROOT / "ReleaseNote/index.html").read_text("utf-8")
    about.license.click()
    pages = [seen[1].tabs.widget(n).toPlainText() for n in range(seen[1].tabs.count())]
    assert "参考訳" in pages[0] and pages[1].startswith("MIT License") and all("DS-Works" in page for page in pages)
    assert all(button.toolTip() for dialog in seen for button in dialog.findChildren(QPushButton))
    for dialog in seen[::-1]:
        dialog.close()
