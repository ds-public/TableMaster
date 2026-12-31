"""配色の切り替えと、TIPS の表示の切り替え。

手順のコピー元: TileMapMaster ai_temporary/tests/test_looks_gui.py（9c6f68b）
"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QMessageBox, QPlainTextEdit, QToolButton, QWidget)

from table_master.adapters import settings, work
from table_master.gui import start, tables, theme, tips
from table_master.gui.exporting import Export
from table_master.gui.grid import CHECK, NUMBER, SIDE
from table_master.gui.sheet import SYSTEM
from table_master.gui.management import History, Recovery
from table_master.gui.panels import Arrange, Sequence
from table_master.gui.texts import Texts
from table_master.gui.tips import Tips
from table_master.gui.window import Window
from test_gui import app, drive  # noqa: F401

THEMES = pytest.mark.parametrize("name", [theme.LIGHT, theme.DARK])
NONE = Qt.MouseButton.NoButton


@pytest.fixture(autouse=True)
def restore(app, monkeypatch):  # noqa: F811
    # 試験の画面は、ほかのアプリの後ろにあることが多い
    monkeypatch.setattr(tips, "active", lambda: True)
    yield
    Tips.set_enabled(True)
    settings.save(theme=None, tips=True)
    theme.restore()


def contrast(a, b):
    def light(name):
        parts = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in QColor(name).getRgbF()[:3]]
        return sum(n * v for n, v in zip((0.2126, 0.7152, 0.0722), parts))
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def corner(widget):
    return widget.grab().toImage().pixelColor(3, 3).name().upper()


def menu(window):
    return next(action.menu() for action in window.menuBar().actions() if action.text().startswith("表示"))


def enter(widget):
    QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))


def move(widget, x, y, buttons=NONE):
    place = QPointF(x, y)
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, place, widget.mapToGlobal(place), NONE, buttons,
                                               Qt.KeyboardModifier.NoModifier))


def shown():
    tip = Tips.shared()
    return tip.text if tip.label is not None and tip.label.isVisible() else None


# ---- 配色


def test_switch_and_remember(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("Item")
    window = d.window
    texts = [a.text() for a in menu(window).actions() if not a.isSeparator()]
    assert texts == ["システム行をたたむ", "無効な行を隠す", "1 行ごとに色を変える", "ウィンドウの固定", "ラベルの範囲をたたむ", "すべてのラベルをたたむ",
                     "すべてのラベルを開く", "ライトモード", "ダークモード", "TIPS を表示"]
    dialog = Export(window)
    dialog.show()
    for name in (theme.LIGHT, theme.DARK, theme.LIGHT):
        window.actions_[f"theme_{name}"].trigger()
        assert [window.actions_[f"theme_{n}"].isChecked() for n in (theme.LIGHT, theme.DARK)] == [name == theme.LIGHT, name == theme.DARK]
        assert theme.current == settings.theme() == name
        # 開いているダイアログと、自前で描く表にも及ぶ
        assert corner(dialog) == corner(window.statusBar()) == theme.code("window")
        port = d.sheet.viewport()
        assert port.grab().toImage().pixelColor(port.width() - 2, port.height() - 2).name().upper() == theme.code("head")
    dialog.close()
    assert not window.session.dirty
    # 次の起動と、主画面より先に開く画面にも使う
    assert corner(start.Start([])) == theme.COLORS["window"][1]
    other = Window()
    assert other.actions_["theme_light"].isChecked()
    other.close()


def test_follow_windows_until_chosen(drive, sandbox):  # noqa: F811
    window = drive(sandbox).window
    settings.save(theme="blue")
    assert settings.theme() is None
    window.show_theme()
    light = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
    assert theme.current == (theme.LIGHT if light else theme.DARK) and window.actions_[f"theme_{theme.current}"].isChecked()


def test_switch_with_a_popup_open(drive, sandbox):  # noqa: F811
    """直していない誤りのあるポップアップがあっても、配色と TIPS は切り替えられ、入力は残る。"""
    d = drive(sandbox)
    d.open("Item")
    d.sheet.select(0, 1)
    d.window.set_system(2)
    d.window.popup.name.setText("だめ")
    for name in (theme.LIGHT, theme.DARK):
        d.window.actions_[f"theme_{name}"].trigger()
        assert theme.current == name
    d.window.actions_["tips"].trigger()
    assert not Tips.enabled and d.window.popup.name.text() == "だめ"
    d.window.popup.dismiss()


@THEMES
@pytest.mark.parametrize("text, back", [("text", "tip"), ("text", "window"), ("text", "panel"), ("text", "field"), ("text", "hover")])
def test_text_is_readable(monkeypatch, name, text, back):
    monkeypatch.setattr(theme, "current", name)
    assert contrast(theme.code(text), theme.code(back)) >= 4.5


@THEMES
def test_chosen_menu_item_is_readable(drive, sandbox, name):  # noqa: F811
    """選んでいる項目の文字が、下地の色に埋もれない。"""
    window = drive(sandbox).window
    window.change_theme(name)
    items, action = menu(window), window.actions_["tips"]
    items.popup(window.mapToGlobal(QPoint(50, 50)))
    items.setActiveAction(action)
    image = items.grab(items.actionGeometry(action)).toImage()
    colors = {image.pixelColor(x, y).name().upper() for x in range(24, image.width()) for y in range(image.height())}
    items.close()
    assert theme.code("hover") in colors and max(contrast(color, theme.code("hover")) for color in colors) >= 4.5


# ---- TIPS


def test_switches_move_together(drive, sandbox):  # noqa: F811
    window = drive(sandbox).window
    box, action = window.tips_box, window.actions_["tips"]
    assert box.isChecked() and action.isChecked() and Tips.enabled
    # 部品は、右下に置く
    place = box.mapTo(window, QPoint(box.width(), box.height()))
    assert place.x() > window.width() - 40 and place.y() > window.height() - 40
    enter(window.search)
    assert shown()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(8, box.height() // 2))
    assert not (box.isChecked() or action.isChecked() or Tips.enabled or settings.tips()) and shown() is None
    enter(window.search)
    assert shown() is None
    other = Window()
    assert not other.tips_box.isChecked() and not other.actions_["tips"].isChecked()
    other.close()
    action.trigger()
    assert box.isChecked() and action.isChecked() and Tips.enabled and settings.tips()


def test_cells_are_explained_at_once(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    port, column = s.viewport(), d.column("price_sell")
    move(port, s.x(column) + 5, 2 * SYSTEM + 3)
    assert "非推奨" in shown() and theme.code("marked") in Tips.shared().label.text()
    assert f'color:{theme.code("obsolete")};">price_sell</span>' in Tips.shared().label.text()
    # セルの下に出し、同じセルの中では動かさない
    place = Tips.shared().label.pos()
    assert place.y() >= port.mapToGlobal(QPoint(0, 3 * SYSTEM)).y()
    move(port, s.x(column) + 15, 2 * SYSTEM + 6)
    assert Tips.shared().label.pos() == place
    # 押すと消え、ほかのセルへ移るまで出さない
    d.click(s.x(column) + 15, 2 * SYSTEM + 6)
    move(port, s.x(column) + 16, 2 * SYSTEM + 6)
    assert shown() is None
    for n, word in enumerate(("出力先", "キー", "名前", "型", "検査", "表示名")):
        move(port, 10, n * SYSTEM + 3)
        assert shown().startswith(word)
    move(port, NUMBER + CHECK // 2, s.top + 5)
    assert "有効なレコード" in shown()
    # キーの入力、範囲のドラッグ、表の外
    d.key(Qt.Key.Key_Down)
    assert shown() is None
    move(port, SIDE + 5, 3, Qt.MouseButton.LeftButton)
    assert shown() is None
    move(port, SIDE + 5, 3)
    assert shown()
    QApplication.sendEvent(port, QEvent(QEvent.Type.Leave))
    assert shown() is None
    move(port, SIDE + 5, 3)
    assert shown()
    d.window.actions_["tips"].trigger()
    assert shown() is None


def test_single_row_table_is_explained(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    name = next(n for n, t in d.window.session.catalog.tables.items() if t.single and d.window.session.catalog.usable(n))
    s = d.open(name)
    move(s.viewport(), s.x(2) + 5, 3)
    assert shown().startswith("名前")
    move(s.viewport(), s.x(3) + 5, s.y(0) + 3)
    assert shown() and Tips.shared().label.y() >= s.viewport().mapToGlobal(QPoint(0, s.y(1))).y()


def test_menus_tabs_and_work(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("Item")
    window, items = d.window, menu(d.window)
    items.popup(window.mapToGlobal(QPoint(50, 50)))
    for key, text in (("tips", tips.SWITCH), ("theme_dark", "暗い配色にします")):
        move(items, *items.actionGeometry(window.actions_[key]).center().toTuple())
        assert shown() == text
    items.close()
    bar = window.tabs.tabBar()
    enter(bar)
    assert "開いているテーブル" in shown()
    enter(next(b for b in bar.findChildren(QAbstractButton) if b.toolTip()))
    assert shown() == "このタブを閉じます"
    enter(window.search)
    window.work_lock.suspend(work.Work())
    assert shown() is None
    enter(window.work_lock.curtain.ask)
    assert "AI の作業を待たずに" in shown()
    window.work_lock.leave()


def test_question_buttons(drive, sandbox, monkeypatch):  # noqa: F811
    window, seen = drive(sandbox).window, []

    def answer(box):
        for button in box.buttons():
            enter(button)
            seen.append((button.text(), shown()))
    monkeypatch.setattr(QMessageBox, "exec", answer)
    Window.ask(window, "題", "文", ["保存", "保存しない", "キャンセル"])
    assert dict(seen) == {text: tips.BUTTONS[text] for text in ("保存", "保存しない", "キャンセル")}


def bare(root):
    """説明のない部品。一覧の角などに、Qt が作る部品は除く。"""
    tips.attach(root)
    kinds = QAbstractButton, QComboBox, QLineEdit, QPlainTextEdit, QAbstractSpinBox
    found = [w for kind in kinds for w in root.findChildren(kind)
             if type(w) not in (QToolButton, QAbstractButton) and not isinstance(w.parent(), (QComboBox, QAbstractSpinBox)) and w.objectName() != "qt_spinbox_lineedit"]
    return found, [(type(w).__name__, getattr(w, "text", str)()) for w in found if not tips.message(w)]


def test_every_control_has_tips(drive, sandbox, tmp_path):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    window, session = d.window, d.window.session
    found, missing = bare(window)
    assert len(found) > 15 and [kind for kind, _ in missing] == ["Editor"], missing
    actions = [a for a in window.actions_.values() if not tips.action_message(a)]
    assert not actions, [a.text() for a in actions]
    for item in range(6):
        for name in ("price_sell", "name", "material_ids"):
            if name in session.catalog.tables["Item"].column:
                s.select(0, d.column(name))
                window.set_system(item)
                assert bare(window.popup)[1] == [], (item, name)
                window.popup.dismiss()
    table = session.catalog.tables["Item"]
    dialogs = [Export(window), History(window), Recovery(window), Texts(window, []), Arrange(window, s.doc, 0), Sequence(window, table.columns[0], 3),
               tables.NewTable(window), tables.CopyTable(window, table), tables.TableSettings(window, table), tables.NewColumn(window, table, None),
               tables.CopyColumn(window, table, table.columns[0]), tables.InsertColumn(window, table, table.columns[0], None),
               tables.NewGroup(window), start.Start(start.existing(), window), start.NewProject(window, tmp_path)]
    for dialog in dialogs:
        found, missing = bare(dialog)
        assert found and not missing, (type(dialog).__name__, missing)
        dialog.deleteLater()


def test_silent_behind_other_apps(drive, sandbox, monkeypatch):  # noqa: F811
    window = drive(sandbox).window
    monkeypatch.setattr(tips, "active", lambda: False)
    enter(window.tips_box)
    assert shown() is None


@THEMES
def test_marked_text(app, monkeypatch, name):  # noqa: F811
    """目立たせる文字も、書かれた記号を書式として解釈しない。"""
    monkeypatch.setattr(theme, "current", name)
    window = QWidget()
    label = tips.label_of(window)
    text = "price\n" + tips.mark("非推奨: <b>a</b> &amp;  b\n<img src=x>")
    tips.dress(label, text)
    page = QTextDocument()
    page.setHtml(label.text())
    assert page.toPlainText() == "price\n非推奨: <b>a</b> &amp;  b\n<img src=x>"
    found = label.sizeHint()
    tips.dress(label, "price\n非推奨: <b>a</b> &amp;  b\n<img src=x>")
    # 目立たせても、大きさはほとんど変わらない
    assert label.textFormat() == Qt.TextFormat.PlainText and abs(found.width() - label.sizeHint().width()) <= 6 and abs(found.height() - label.sizeHint().height()) <= 6
    assert contrast(theme.code("marked"), theme.code("marked_back")) >= 4.5


@THEMES
def test_obsolete_name(drive, sandbox, monkeypatch, name):  # noqa: F811
    """非推奨のカラムだけ、名前の色を変える。"""
    monkeypatch.setattr(theme, "current", name)
    for back, least in (("field", 4.5), ("tip", 4.5), ("disabled", 4.5), ("window", 4.5), ("select", 3.5)):
        assert contrast(theme.code("obsolete"), theme.code(back)) >= least, back
    d = drive(sandbox)
    d.window.change_theme(name)
    s = d.open("Item")
    s.resize(2400, 400)
    image, want = s.viewport().grab().toImage(), theme.color("obsolete")
    near = lambda c: max(abs(c.red() - want.red()), abs(c.green() - want.green()), abs(c.blue() - want.blue())) < 40

    def found(column, item):
        x, y, scale = s.x(d.column(column)), item * SYSTEM, image.devicePixelRatio()
        return sum(near(image.pixelColor(int(n * scale), int(m * scale))) for n in range(x + 4, x + 60) for m in range(y + 1, y + SYSTEM - 1))
    assert found("price_sell", 2) and not found("price_buy", 2) and not found("price_sell", 3)
