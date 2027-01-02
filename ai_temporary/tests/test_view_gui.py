"""ウィンドウの固定、クリックでの入力、メニューの並び、1 行だけのテーブルの印。"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QContextMenuEvent, QIcon, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton

from conftest import table
from table_master import VERSION
from table_master.adapters import settings, view
from table_master.gui import help, theme, tree as tree_module, window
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


def test_kind_marks(drive, sandbox):  # noqa: F811
    """印は、種類を色で、行数を形で表す。"""
    d = drive(sandbox)
    values = lambda name, **items: dict(op="SetTable", table=name, values=items)
    d.window.apply([dict(op="DuplicateTable", table="InitialMoney", to=f"Money{n}") for n in (1, 2)] + [dict(op="DuplicateTable", table="Storage", to=f"Storage{n}") for n in (1, 2)]
                   + [dict(op="DeleteRows", table="Money2", rows=[1])] + [values(f"{name}{n}", kind=kind) for name in ("Money", "Storage") for n, kind in ((1, "readWrite"), (2, "type"))], "x")
    d.answers = []
    tree, looks = d.window.tree, {}
    for name, kind, text in (("Item", ("readOnly", False), "読み出し専用（マスターデータ）、複数の行"), ("InitialMoney", ("readOnly", True), "読み出し専用（マスターデータ）、1 行だけ"),
                             ("Storage1", ("readWrite", False), "読み書き可能"), ("Money1", ("readWrite", True), "1 行だけ"),
                             ("Storage2", ("type", False), "型だけを定義"), ("Money2", ("type", True), "型だけを定義"), ("ItemCategory", ("enum", False), "定数（列挙子）")):
        item = tree.find(name)
        assert item.icon(0).cacheKey() == tree.icons[kind].cacheKey() and text in item.toolTip(0), name
        # 選んでいても、色は変わらない
        images = [item.icon(0).pixmap(QSize(16, 16), 2, mode).toImage() for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected)]
        assert images[0] == images[1]
        looks[kind] = images[0].pixelColor(14, 4).name(), bytes(images[0].constBits())
    assert len({colour for colour, _ in looks.values()}) == 4 and len({data for _, data in looks.values()}) == 7
    assert all(looks[kind, False][0] == looks[kind, True][0] for kind in ("readOnly", "readWrite", "type"))
    assert tree.find(group="Enums").icon(0).cacheKey() == tree.icons["folder"].cacheKey()


def test_tab_marks(drive, sandbox):  # noqa: F811
    """タブの印は、一覧と同じものにし、種類や配色の変更に合わせる。"""
    d = drive(sandbox)
    w = d.window
    for name in ("Item", "ItemCategory", "InitialMoney"):
        d.open(name)

    def same(**kinds):
        for number, page in enumerate(w.pages()):
            kind = tree_module.kind_of(w.session.catalog.tables[page.name])
            assert w.tabs.tabIcon(number).cacheKey() == w.tree.icons[kind].cacheKey() and kinds.get(page.name, kind[0]) == kind[0]
    same(Item="readOnly", ItemCategory="enum", InitialMoney="readOnly")
    w.apply([dict(op="SetTable", table="InitialMoney", values=dict(kind="readWrite"))], "x")
    same(InitialMoney="readWrite")
    d.do("undo")
    same(InitialMoney="readOnly")
    w.change_theme("light" if theme.current == "dark" else "dark")
    same()
    w.tabs.tabBar().moveTab(0, 2)
    w.refresh()
    same()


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
    assert {"TableMaster", f"Version {VERSION}", "MIT", "Copyright (c) 2026 DS-Works"} <= set(texts) and VERSION == "0.2.5"
    assert f"<h2>Version {VERSION}</h2>" in (help.ROOT / "ReleaseNote/index.html").read_text("utf-8")
    about.license.click()
    pages = [seen[1].tabs.widget(n).toPlainText() for n in range(seen[1].tabs.count())]
    assert "参考訳" in pages[0] and pages[1].startswith("MIT License") and all("DS-Works" in page for page in pages)
    assert all(button.toolTip() for dialog in seen for button in dialog.findChildren(QPushButton))
    for dialog in seen[::-1]:
        dialog.close()


def hold(d, start, *points, button=Qt.MouseButton.RightButton, during=None):
    """右ボタンで押し、動かして離し、Windows と同じく、離した後にメニューの要求を送る。"""
    port = d.sheet.viewport()
    QTest.mousePress(port, button, NONE, QPoint(*start))
    for point in points:
        QTest.mouseMove(port, QPoint(*point))
    if during:
        during()
    end = QPoint(*(points or [start])[-1])
    QTest.mouseRelease(port, button, NONE, end)
    QApplication.sendEvent(port, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, end, port.mapToGlobal(end)))


def test_scroll_by_right_drag(drive, big):  # noqa: F811
    d = drive(big)
    s, opened = d.open("T"), []
    d.window.open_menu = lambda point: opened.append(point)
    s.customContextMenuRequested.disconnect()
    s.customContextMenuRequested.connect(d.window.open_menu)
    down, across, port = s.verticalScrollBar(), s.horizontalScrollBar(), s.viewport()
    down.setValue(50)
    across.setValue(300)
    s.select(55, 6, show=False)
    down.setValue(50)
    across.setValue(300)
    x, y = 400, s.top + 105
    shape = lambda: port.cursor().shape()
    # 上と左へ引くと、下と右が見える
    looks = []
    hold(d, (x, y), (x - 20, y - 20), (x - 90, y - 3 * ROW), during=lambda: looks.append(shape()))
    assert (down.value(), across.value()) == (53, 390) and looks == [Qt.CursorShape.ClosedHandCursor] and shape() == Qt.CursorShape.ArrowCursor
    assert s.current == (55, 6) and not opened and not s.editor.active
    hold(d, (x, y), (x + 90, y + 3 * ROW))
    assert (down.value(), across.value()) == (50, 300) and not opened
    # 端で止まる
    hold(d, (x, y), (x + 900, y + 90 * ROW))
    assert (down.value(), across.value()) == (0, 0)
    # わずかな動きは、右クリックとして扱う
    hold(d, (x, y), (x + 2, y + 1))
    assert len(opened) == 1 and s.current == (s.row_at(y), s.column_at(x)) != (55, 6)
    # キーで開くメニューは、ドラッグの後でも使える
    hold(d, (x, y), (x, y - 60))
    d.app.processEvents()
    QApplication.sendEvent(port, QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(x, y), port.mapToGlobal(QPoint(x, y))))
    assert len(opened) == 2
    # 続けて押すと、ダブルクリックになるが、入力は始めない
    place = QPointF(x, y)
    QApplication.sendEvent(port, QMouseEvent(QEvent.Type.MouseButtonDblClick, place, port.mapToGlobal(place), Qt.MouseButton.RightButton, Qt.MouseButton.RightButton, NONE))
    QTest.mouseMove(port, QPoint(x, y - 40))
    QTest.mouseRelease(port, Qt.MouseButton.RightButton, NONE, QPoint(x, y - 40))
    assert not s.editor.active and s.hand is None
    # システム行では、これまでどおり、すぐに選ぶ
    before = down.value()
    hold(d, (x, 3), (x, 60))
    assert s.picked and s.picked[0] == 0 and down.value() == before and len(opened) == 3


def test_right_drag_keeps_the_input_and_the_left_drag(drive, big):  # noqa: F811
    d = drive(big)
    s = d.open("T")
    s.select(3, 1)
    d.type("12")
    hold(d, (400, s.top + 205), (400, s.top + 145))
    assert s.editor.active and s.editor.text() == "12" and s.verticalScrollBar().value() == 3
    d.key(K.Key_Escape)
    s.verticalScrollBar().setValue(0)
    port, right = s.viewport(), Qt.MouseButton.RightButton
    QTest.mousePress(port, LEFT, NONE, QPoint(s.x(1) + 8, s.y(1) + 5))
    QTest.mousePress(port, right, NONE, QPoint(s.x(1) + 8, s.y(1) + 5))
    QTest.mouseRelease(port, right, NONE, QPoint(s.x(1) + 8, s.y(1) + 5))
    QTest.mouseMove(port, QPoint(s.x(2) + 8, s.y(4) + 5))
    QTest.mouseRelease(port, LEFT, NONE, QPoint(s.x(2) + 8, s.y(4) + 5))
    assert (s.current, s.extent) == ((1, 1), (4, 2)) and s.drag is None


def test_right_drag_on_a_single_row_table(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("InitialMoney")
    d.window.resize(500, 400)
    d.app.processEvents()
    bar = s.horizontalScrollBar()
    assert bar.maximum() > 60
    x, y = s.x(1) + 100, s.y(0) + 5
    hold(d, (x, y), (x - 60, y), during=lambda: None)
    assert bar.value() == 60 and s.picked is None
    bar.setValue(0)
    d.click(s.x(0) + 5, y, button=Qt.MouseButton.RightButton)
    assert s.picked == (5, 0)
    d.click(x, y, button=Qt.MouseButton.RightButton)
    assert s.picked is None and s.current == (0, 0) and not s.editor.active


def test_menus_after_a_right_drag(drive, big):  # noqa: F811
    """窓を経由した、実際と同じ順番の操作。メニューの要求は、離した場所の部品に届く。"""
    d = drive(big)
    s, w, opened = d.open("T"), d.window, []
    d.app.styleHints().setContextMenuTrigger(Qt.ContextMenuTrigger.Release)
    w.resize(1000, 700)
    w.show()
    QTest.qWait(50)
    w.open_menu = lambda point: opened.append("table")
    w.tree.customContextMenuRequested.disconnect()
    w.tree.customContextMenuRequested.connect(lambda point: opened.append("tree"))
    port, tree, right = s.viewport(), w.tree.viewport(), Qt.MouseButton.RightButton

    def press(start, *points):
        QTest.mousePress(w.windowHandle(), right, NONE, start)
        for point in points:
            QTest.mouseMove(w.windowHandle(), point)
        shape = port.cursor().shape()
        QTest.mouseRelease(w.windowHandle(), right, NONE, (points or [start])[-1])
        d.app.processEvents()
        return shape
    place, inside = port.mapTo(w, QPoint(300, s.top + 105)), tree.mapTo(w, QPoint(40, 60))
    press(place)
    assert opened == ["table"] and s.current == (5, s.column_at(300))
    chosen = s.current
    assert press(place, place - QPoint(20, 20), place - QPoint(100, 60)) == Qt.CursorShape.ClosedHandCursor
    assert opened == ["table"] and (s.verticalScrollBar().value(), s.horizontalScrollBar().value()) == (3, 100)
    press(place, place - QPoint(20, 0), inside)
    assert opened == ["table"] and s.current == chosen
    # その後の右クリックは、どちらも使える
    press(inside)
    press(place)
    assert opened == ["table", "tree", "table"]


def test_fold_the_panels(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w, s = d.window, d.open("Item")
    w.resize(1000, 700)
    w.show()
    QTest.qWait(50)
    side, panel, port = w.side, w.inspection, s.viewport()
    w.splitter.setSizes([300, 700])
    w.halves.setSizes([400, 220])
    d.app.processEvents()
    wide, tall, size = side.width(), panel.height(), port.size()
    # たたんだ分だけ、表が広がる
    panel.fold.click()
    d.app.processEvents()
    assert panel.height() == panel.head.height() and port.height() == size.height() + tall - panel.height() and side.width() == wide
    w.tree.setFocus()
    side.fold.click()
    d.app.processEvents()
    assert side.width() == side.strip() and port.width() == size.width() + wide - side.width() and not w.tree.isVisible() and side.fold.isVisible()
    assert w.focusWidget() is s.editor and "開きます" in side.fold.toolTip()
    # たたんだ幅と高さは、窓の大きさを変えても変わらない
    w.resize(1100, 800)
    d.app.processEvents()
    assert (side.width(), panel.height()) == (side.strip(), panel.head.height())
    w.resize(1000, 700)
    w.remember()
    seen = view.load(sandbox.root)
    assert seen["side"] == dict(open=False, width=wide) and seen["panel"] == dict(open=False, height=tall)
    # 開き直しても、たたんだまま、元の広さを覚えている
    w.open_project(sandbox.root)
    d.app.processEvents()
    assert (side.width(), panel.height()) == (side.strip(), panel.head.height())
    side.fold.click()
    panel.fold.click()
    d.app.processEvents()
    assert (side.width(), panel.height()) == (wide, tall) and w.tree.isVisible() and w.search.isVisible()


def test_wrong_side_state(sandbox):
    path = sandbox.root / view.FILE
    path.parent.mkdir(exist_ok=True)
    for wrong in (b"{}", b'{"side": 3}', b'{"side": {"open": 1, "width": 5}}', b'{"side": {"width": "300"}}'):
        path.write_bytes(wrong)
        assert view.load(sandbox.root)["side"] == dict(open=True, width=240)
