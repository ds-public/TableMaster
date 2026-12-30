"""画面。実際のキーとマウスの操作を送り、CLI の結果とファイルのバイト列で比べる。"""

import json
import shutil

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox
from shiboken6 import delete

from conftest import Sandbox, table
from table_master.adapters import settings, view
from table_master.gui import clipboard, start
from table_master.gui.grid import NUMBER, SIDE, Grid
from table_master.gui.sheet import SYSTEM
from table_master.gui.panels import Arrange, Sequence
from table_master.gui.single import Single
from table_master.gui.window import Window
from test_editing import ID, KEY

K = Qt.Key
NONE, CONTROL, SHIFT, ALT = (getattr(Qt.KeyboardModifier, f"{n}Modifier") for n in ("No", "Control", "Shift", "Alt"))
LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    yield app
    # 画面を出さない環境では、写した内容を残したまま終わると異常終了する
    app.clipboard().clear()


class Driver:
    """画面を操作する人の代わり。確認の画面には、answers の順に答える。"""

    def __init__(self, app, box):
        self.app, self.box, self.asked, self.answers = app, box, [], []
        self.window = Window()
        self.window.ask = self.ask
        self.window.show()
        self.window.activateWindow()
        self.window.open_project(box.root)
        # ショートカットは、使用中の窓にだけ届く
        assert QTest.qWaitForWindowActive(self.window, 2000)

    def ask(self, title, text, buttons, detail=""):
        self.asked.append((title, text))
        return self.answers.pop(0) if self.answers else len(buttons) - 1

    @property
    def sheet(self):
        return self.window.sheet

    def open(self, name):
        self.window.open_table(name)
        self.app.processEvents()
        return self.sheet

    def key(self, key, held=NONE, times=1):
        for _ in range(times):
            QTest.keyClick(self.sheet.editor, key, held)

    def type(self, text):
        QTest.keyClicks(self.sheet.editor, text)

    def compose(self, text):
        """日本語入力の変換と確定。"""
        self.app.sendEvent(self.sheet.editor, QInputMethodEvent(text, []))
        event = QInputMethodEvent()
        event.setCommitString(text)
        self.app.sendEvent(self.sheet.editor, event)

    def click(self, x, y, held=NONE, button=LEFT):
        QTest.mouseClick(self.sheet.viewport(), button, held, QPoint(x, y))

    def cell(self, row, column, held=NONE):
        self.click(self.sheet.x(column) + 8, self.sheet.y(row) + 5, held)

    def drag(self, start, end):
        port = self.sheet.viewport()
        QTest.mousePress(port, LEFT, NONE, QPoint(*start))
        for n in (1, 2):
            QTest.mouseMove(port, QPoint(start[0] + (end[0] - start[0]) * n // 2, start[1] + (end[1] - start[1]) * n // 2))
        QTest.mouseRelease(port, LEFT, NONE, QPoint(*end))

    def do(self, name):
        self.window.actions_[name].trigger()

    def values(self, name=None):
        return self.window.session.table(name or self.window.tab.name).rows

    def column(self, name):
        return [c.name for c, _ in self.sheet.doc.cells].index(name)

    def files(self):
        return {p.name: p.read_bytes() for p in (self.box.root / "Tables").rglob("*.json")}

    def close(self):
        self.answers = [1]
        self.window.close()
        # 終了処理まで残すと、Qt の後片付けの順番によって異常終了する
        delete(self.window)


@pytest.fixture
def drive(app, monkeypatch):
    made = []

    def run(box):
        made.append(Driver(app, box))
        return made[-1]
    # 試していない確認が出たら、止まらずに失敗させる
    monkeypatch.setattr(QMessageBox, "exec", lambda self: pytest.fail(self.text()))
    yield run
    for each in made:
        each.close()


@pytest.fixture
def small(empty):
    columns = dict(id=dict(type="int"), name=dict(type="string", nullable=True), flag=dict(type="bool", nullable=True), rate=dict(type="float", default=1),
                   list=dict(type="short", nullable=True, length=3), letter=dict(type="char", nullable=True))
    empty.put(T=table(columns, [dict(id=n, name=f"N{n}") for n in range(1, 7)], **KEY))
    return empty


# ---- CLI との一致


def test_same_files_as_the_command_line(drive, sandbox, tmp_path):
    """人間の操作と CLI の操作で、同じ変更をした結果が 1 バイトも違わない。"""
    shutil.copytree(sandbox.root, tmp_path / "copy")
    other = Sandbox(tmp_path / "copy")
    d = drive(sandbox)
    d.open("Item")
    d.sheet.select(0, d.column("price_buy"))
    d.type("250")
    d.key(K.Key_Return)
    d.sheet.select(1, d.column("name"))
    d.compose("鱗粉")
    d.key(K.Key_Tab)
    d.sheet.select(1, d.column("material_ids") + 1)
    d.type("100101")
    d.key(K.Key_Return)
    d.sheet.select(0, 0)
    d.answers = [0]
    d.type("777")
    d.key(K.Key_Return)  # 参照元に波及する
    d.sheet.select(len(d.sheet.doc.order), 0)
    d.type("900")
    d.key(K.Key_Return)
    d.click(SIDE - 10, d.sheet.y(1) + 5)
    d.do("save")
    items = [dict(op="SetCells", table="Item", rows=[1], values=dict(price_buy=250)), dict(op="SetCells", table="Item", rows=[2], values=dict(name="鱗粉")),
             dict(op="SetCells", table="Item", rows=[2], values={"material_ids[1]": 100101}), dict(op="SetCells", table="Item", rows=[1], values=dict(id=777)),
             dict(op="PutRows", table="Item", mode="insert", rows=[dict(id=900)]), dict(op="DisableRows", table="Item", rows=[2])]
    path = other.write("../ops.json", dict(type="Operations", formatVersion=1, operations=items))
    result = other.run("apply", "--input", str(path), "--confirm")
    assert result["success"], result["errors"]
    assert d.files() == {p.name: p.read_bytes() for p in (other.root / "Tables").rglob("*.json")}
    assert len(d.asked) == 1 and "参照元" in d.asked[0][1] and not d.window.session.dirty


# ---- 入力と移動


def test_typing_and_moving(drive, small):
    d = drive(small)
    s = d.open("T")
    assert isinstance(s, Grid) and s.rows() == 7 and s.columns() == 8
    d.type("10")
    assert s.editor.active and s.editor.text() == "10"
    d.key(K.Key_Tab)
    d.type("a")
    d.key(K.Key_Return)
    assert s.current == (1, 0) and d.values()[0] == dict(id=10, name="a")  # Tab で移り始めた列へ戻る
    d.type("x")
    d.key(K.Key_Return)
    assert s.editor.active and s.current == (1, 0)  # 型に合わなければ確定しない
    d.key(K.Key_Escape)
    assert not s.editor.active and d.values()[1]["id"] == 2
    d.key(K.Key_F2)
    d.type("5")
    d.key(K.Key_Left)
    assert s.editor.active
    d.key(K.Key_Return)
    assert d.values()[1]["id"] == 25
    d.type("7")
    d.key(K.Key_Down)
    assert d.values()[2]["id"] == 7 and s.current == (3, 0)
    d.key(K.Key_Right)
    d.compose("やくそう")
    d.key(K.Key_Return, ALT)
    d.type("b")
    d.key(K.Key_Return)
    assert d.values()[3]["name"] == "やくそう\nb"
    d.key(K.Key_Delete)
    assert "name" not in d.values()[4]
    d.type('""')
    d.key(K.Key_Return)
    assert d.values()[4]["name"] == ""
    d.sheet.select(0, 3)
    d.compose("１．５")
    d.key(K.Key_Return)
    assert d.values()[0]["rate"] == 1.5
    d.key(K.Key_End, CONTROL)
    assert s.current == (6, 7)
    d.key(K.Key_Home, CONTROL)
    assert s.current == (0, 0)
    d.key(K.Key_Down, CONTROL)
    assert s.current == (5, 0)
    d.key(K.Key_Up, CONTROL | SHIFT)
    assert s.region() == (0, 5, 0, 0) and s.current == (5, 0)


def test_moving_inside_the_selection(drive, small):
    d = drive(small)
    s = d.open("T")
    s.select_range((1, 0), (2, 1))
    seen = []
    for _ in range(5):
        seen.append(s.current)
        d.key(K.Key_Tab)
    assert seen == [(1, 0), (1, 1), (2, 0), (2, 1), (1, 0)] and s.region() == (1, 2, 0, 1)
    s.select_range((1, 0), (2, 1))
    seen = []
    for _ in range(4):
        seen.append(s.current)
        d.key(K.Key_Return)
    assert seen == [(1, 0), (2, 0), (1, 1), (2, 1)]
    d.key(K.Key_Down)
    assert s.region() == (2, 2, 0, 0)


def test_check_boxes(drive, small):
    d = drive(small)
    s = d.open("T")
    s.select(0, 2)
    d.key(K.Key_Space)
    assert d.values()[0]["flag"] is True
    box = s.rect(1, 2).center()
    d.click(box.x(), box.y())
    d.click(box.x(), box.y())
    assert d.values()[1]["flag"] is False
    s.select_range((0, 2), (3, 2))
    d.key(K.Key_Space)
    assert [r["flag"] for r in d.values()[:4]] == [False] * 4 and len(d.values()) == 6
    d.key(K.Key_Delete)
    assert not any("flag" in r for r in d.values())


# ---- コピーと貼り付け


EXCEL = [("a\tb\r\nc\td\r\n", [["a", "b"], ["c", "d"]]), ('"x\ny"\t"p\tq"\r\n', [["x\ny", "p\tq"]]), ('"a ""b""\nc"\r\n', [['a "b"\nc']]),
         ('"abc"\t"d" e\r\n', [['"abc"', '"d" e']]), ("\t\r\n", [["", ""]]), ("a", [["a"]]), ("", []), ("\r\n", [[""]]), ("a\tb\nc", [["a", "b"], ["c", ""]])]


@pytest.mark.parametrize("text, lines", EXCEL)
def test_reading_text_from_excel(text, lines):
    assert clipboard.read(text) == lines


def test_text_round_trip():
    lines = [['"abc"', "a\tb", "x\ny"], ["", 'q"r', '"'], ['""', "\n", 'a\n"b"']]
    assert clipboard.read(clipboard.write(lines)) == lines


def test_only_row_ends_use_crlf():
    assert clipboard.write([["x\ny", 'a"b'], ['"q"\n', ""]], "\r\n") == '"x\ny"\ta"b\r\n"""q""\n"\t\r\n'


def test_copy_and_paste(drive, small):
    d = drive(small)
    s = d.open("T")
    s.write({(0, 1): "x\ny\tz", (0, 2): True, (1, 1): ""}, "")
    s.select_range((0, 1), (1, 3))
    d.key(K.Key_C, CONTROL)
    assert QApplication.clipboard().text() == '"x\ny\tz"\tTRUE\t\n\t\t\n'
    s.select(5, 1)
    d.key(K.Key_V, CONTROL)
    assert d.values()[5] == dict(id=6, name="x\ny\tz", flag=True) and d.values()[6] == dict(name="") and len(d.values()) == 7
    d.key(K.Key_Z, CONTROL)
    assert len(d.values()) == 6 and s.current == (5, 1)
    # Excel からの文字
    QApplication.clipboard().setText("7\t\"改\n行\"\tTRUE\t1,234.5\t1\t2\t3\tz\r\n8\t\tFALSE\t\t\t\t\t\r\n")
    s.select(2, 0)
    d.key(K.Key_V, CONTROL)
    assert d.values()[2] == dict(id=7, name="改\n行", flag=True, rate=1234.5, list=[1, 2, 3], letter="z") and d.values()[3] == dict(id=8, flag=False)
    # 型に合わない値が 1 つでもあれば、何も変えずに、その位置を示す
    before = d.files(), json.dumps(d.values())
    QApplication.clipboard().setText("1\tok\r\nx\tok")
    s.select(0, 0)
    d.key(K.Key_V, CONTROL)
    assert json.dumps(d.values()) == before[1] and s.current == (1, 0)
    # 表の右へはみ出す場合も、貼り付けない
    s.select(0, 7)
    d.key(K.Key_V, CONTROL)
    assert json.dumps(d.values()) == before[1]
    # 1 つの値で、範囲を埋める
    QApplication.clipboard().setText("w")
    s.select_range((0, 1), (2, 1))
    d.key(K.Key_V, CONTROL)
    assert [r["name"] for r in d.values()[:3]] == ["w"] * 3
    s.select_range((0, 1), (1, 1))
    d.key(K.Key_X, CONTROL)
    assert "name" not in d.values()[0] and QApplication.clipboard().text() == "w\nw\n"
    s.select_range((2, 1), (4, 1))
    d.key(K.Key_D, CONTROL)
    assert [r["name"] for r in d.values()[2:5]] == ["w"] * 3


def test_reference_cells(drive, sandbox):
    d = drive(sandbox)
    s = d.open("InventoryItem")
    record, cell = s.record(0, 0)
    name = d.window.session.table("Item").rows[0]["name"]
    assert s.doc.shown(record, cell) == f"100101: {name}" and s.text(0, 0) == "100101"
    d.key(K.Key_C, CONTROL)
    assert QApplication.clipboard().text() == "100101\n"
    QApplication.clipboard().setText("100102: なにか")
    d.key(K.Key_V, CONTROL)
    assert d.values()[0]["item_id"] == 100102 and not any(t.name == "Item" for t in d.window.pages())


# ---- 行


def test_rows(drive, small):
    d = drive(small)
    s = d.open("T")
    ids = lambda: [r.get("id") for r in d.values()]
    d.click(10, s.y(1) + 5)
    d.click(10, s.y(2) + 5, SHIFT)
    assert s.region() == (1, 2, 0, 7)
    d.do("insert_rows")
    assert ids() == [1, None, None, 2, 3, 4, 5, 6] and s.region() == (1, 2, 0, 7)
    d.do("delete_rows")
    assert ids() == [1, 2, 3, 4, 5, 6]
    d.click(10, s.y(0) + 5)
    d.click(10, s.y(1) + 5, SHIFT)
    d.drag((10, s.y(1) + 5), (10, s.y(4) + 2))
    assert ids() == [3, 4, 1, 2, 5, 6] and s.region() == (2, 3, 0, 7)
    d.drag((10, s.y(2) + 5), (10, s.y(0) + 1))
    assert ids() == [1, 2, 3, 4, 5, 6]
    s.select_range((1, 0), (3, 0))
    d.click(NUMBER + 10, s.y(2) + 5)
    assert [n for n in range(6) if not s.doc.enabled(n)] == [1, 2, 3]
    d.click(NUMBER + 10, s.y(5) + 5)
    assert not s.doc.enabled(5) and d.asked == []
    d.window.tab.bar.hiding.click()
    assert list(s.doc.order) == [0, 4] and d.window.tab.bar.amount.text().startswith("2 / 6")
    s.select(1, 1)
    d.compose("五")
    d.key(K.Key_Return)
    assert d.values()[4]["name"] == "五"
    d.do("undo")
    d.window.tab.bar.hiding.click()
    assert len(s.doc.order) == 6


def test_deleting_referred_rows_asks(drive, sandbox):
    d = drive(sandbox)
    d.open("Item").select(0, 0)
    before = len(d.values())
    d.do("delete_rows")
    assert len(d.asked) == 1 and "参照切れ" in d.asked[0][1] and len(d.values()) == before
    d.answers = [0]
    d.do("delete_rows")
    assert len(d.values()) == before - 1


# ---- 並べ替え、絞り込み、連番、検索


def arrange(d, cell, change):
    dialog = Arrange(d.window, d.sheet.doc, cell)
    change(dialog)
    dialog.finish()
    d.window.rearrange()


def test_sort_and_filter_only_change_the_view(drive, small):
    d = drive(small)
    s = d.open("T")
    s.write({(0, 3): 5.0, (1, 3): 3.0, (2, 3): 4.0}, "")
    d.do("save")
    before = d.files()
    arrange(d, 3, lambda a: a.down.setChecked(True))
    assert [r + 1 for r in s.doc.order] == [1, 3, 2, 4, 5, 6] and d.window.tab.bar.fix.isVisibleTo(d.window)
    s.select(1, 1)
    d.type("three")
    d.key(K.Key_Return)
    assert d.values()[2]["name"] == "three"
    # 値を変えても、もう一度並べ替えるまで行は動かない
    s.select(0, 3)
    d.type("0")
    d.key(K.Key_Return)
    assert [r + 1 for r in s.doc.order] == [1, 3, 2, 4, 5, 6]
    s.select(6, 0)
    d.type("70")
    d.key(K.Key_Return)
    assert [r + 1 for r in s.doc.order][-1] == 7
    d.drag((10, s.y(0) + 5), (10, s.y(3) + 5))
    assert [r["id"] for r in d.values()] == [1, 2, 3, 4, 5, 6, 70]
    for _ in range(3):
        d.do("undo")
    assert not d.window.session.dirty and d.files() == before
    d.window.fix_order()
    assert [r["id"] for r in d.values()] == [1, 3, 2, 4, 5, 6] and not s.doc.viewing
    d.do("undo")

    def only(a):
        a.search.setText("n")
        a.every.click()
        a.every.click() if not a.every.isChecked() else None
        for item in a.items():
            item.setCheckState(Qt.CheckState.Checked if item.text() in ("N2", "N5") else Qt.CheckState.Unchecked)
    arrange(d, 1, only)
    assert list(s.doc.order) == [1, 4]
    s.select_range((0, 1), (1, 1))
    d.key(K.Key_Delete)
    assert [n for n, r in enumerate(d.values()) if "name" not in r] == [1, 4] and list(s.doc.order) == [1, 4]
    d.window.clear_view()
    assert len(s.doc.order) == 6


def test_filter_needs_a_value(drive, small):
    d = drive(small)
    d.open("T")
    dialog = Arrange(d.window, d.sheet.doc, 1)
    assert dialog.windowTitle().endswith(" 行の並べ替えと絞り込み") and "実行する" in [b.text() for b in dialog.findChildren(QAbstractButton)]
    dialog.every.click()
    dialog.finish()
    assert not d.sheet.doc.filters and "1 つ以上" in dialog.notice.text()


def test_sequence(drive, small, monkeypatch):
    d = drive(small)
    s = d.open("T")
    s.select_range((1, 0), (3, 0))

    def answer(dialog):
        dialog.start.setText("x")
        assert not dialog.accept_button.isEnabled()
        dialog.start.setText("100")
        dialog.step.setText("-10")
        dialog.finish()
        return dialog.result()
    monkeypatch.setattr(Sequence, "exec", answer)
    d.do("sequence")
    assert [r["id"] for r in d.values()] == [1, 100, 90, 80, 5, 6]
    s.select_range((0, 0), (1, 1))
    d.do("sequence")
    assert "1 列だけ" in d.asked[-1][1]


def test_find_and_replace(drive, small):
    d = drive(small)
    s, finder = d.open("T"), d.window.finder
    d.do("replace")
    finder.word.setText("n3")
    assert finder.find(1) and s.current == (2, 1)
    finder.word.setText("ない")
    assert not finder.find(1) and "見つかりません" in finder.notice.text()
    finder.word.setText("N")
    finder.other.setText("\\1x")
    s.select(0, 0)
    finder.replace_all()
    assert [r["name"] for r in d.values()] == [f"\\1x{n}" for n in range(1, 7)]
    finder.word.setText("6")
    finder.other.setText("z")
    before = json.dumps(d.values())
    finder.replace_all()
    assert json.dumps(d.values()) == before and "型に合わなく" in finder.notice.text()
    s.select_range((0, 1), (1, 1))
    finder.word.setText("x")
    finder.other.setText("")
    finder.replace_all()
    assert [r["name"] for r in d.values()][:3] == ["\\11", "\\12", "\\1x3"]


# ---- 1 行だけのテーブル


def test_single_row_table(drive, sandbox):
    d = drive(sandbox)
    s = d.open("InitialMoney")
    assert isinstance(s, Single) and s.columns() == 1 and not d.window.tab.bar.folding.isVisibleTo(d.window) and d.window.tab.bar.scale.isVisibleTo(d.window)
    name = s.doc.cells[0][0].name
    d.type("55")
    d.key(K.Key_Return)
    assert d.values()[0][name] == 55 and s.current == (min(1, s.rows() - 1), 0)
    s.select_all()
    d.key(K.Key_C, CONTROL)
    assert len(QApplication.clipboard().text().splitlines()) == s.rows()
    d.key(K.Key_V, CONTROL)
    assert not d.asked and len(d.values()) == 1


def test_empty_tables(drive, empty):
    empty.put(S=table(dict(a=dict(type="int"), b=dict(type="int", length=2)), rowMode="single"), E=table(ID, **KEY))
    d = drive(empty)
    s = d.open("S")
    s.select(2, 0)
    d.type("4")
    d.key(K.Key_Return)
    assert d.values() == [dict(b=[None, 4])]
    d.open("E")
    QApplication.clipboard().clear()
    for key in (K.Key_Return, K.Key_Tab, K.Key_Delete, K.Key_F2, K.Key_Escape, K.Key_Down, K.Key_Space):
        d.key(key)
    for action in ("copy", "paste", "clear", "delete_rows", "enabled", "fill_down"):
        d.do(action)
    d.window.grab()
    assert d.values() == []
    d.type('""')
    d.key(K.Key_Return)
    assert d.sheet.editor.active and d.values() == []


# ---- 保存と復元


def test_tabs_and_places_are_restored(drive, sandbox):
    d = drive(sandbox)
    d.open("InventoryItem")
    s = d.open("Item")
    d.open("InitialMoney")
    d.window.tabs.setCurrentIndex(1)
    s.select(1, 3)
    s.fold()
    x = s.x(1) - 1
    d.drag((x, 5), (x + 30, 5))
    width = s.sizes["id"]
    d.window.close()
    data = view.load(sandbox.root)
    assert data["tabs"] == ["InventoryItem", "Item", "InitialMoney"] and data["current"] == "Item"
    again = drive(sandbox)
    s = again.sheet
    assert [t.name for t in again.window.pages()] == data["tabs"] and again.window.tab.name == "Item"
    assert s.current == (1, 3) and s.folded and s.sizes["id"] == width
    # なくなったテーブルのタブは省く
    again.window.close()
    (sandbox.root / "Tables/InitialMoney.json").unlink()
    assert [t.name for t in drive(sandbox).window.pages()] == data["tabs"][:2]


@pytest.mark.parametrize("raw", [b"", b"[]", b"{", b'{"tabs": 3, "tables": {"Item": {"row": -1, "widths": {"id": "x"}}}}', b'{"tabs": ["Item", 4, "None"], "tables": 5}',
                                 b'{"tabs": ["Item"], "tables": {"Item": {"row": 99999, "column": 9999, "top": 5000, "folded": 1}}}'])
def test_broken_view_file_is_ignored(drive, sandbox, raw):
    sandbox.write(".TableMaster/View.json", raw)
    d = drive(sandbox)
    d.open("Item")
    d.window.grab()


def test_closing_asks_about_unsaved_changes(drive, small):
    d = drive(small)
    d.open("T")
    before = d.files()
    d.type("50")
    d.answers = [2]
    assert not d.window.close() and "未保存" in d.asked[0][1] and d.window.tabs.tabText(0) == "T *" and d.window.unsaved.text()
    d.answers = [0]
    assert d.window.close() and d.files() != before
    assert small.run("set", "T", "--key", "50", "name=cli")["success"]  # 編集権を手放している


def test_undo_shows_the_table(drive, sandbox):
    d = drive(sandbox)
    d.open("Item").select(1, 2)
    d.sheet.write({(1, d.column("price_buy")): 1}, "入力")
    d.open("InitialMoney")
    d.key(K.Key_Z, CONTROL)
    assert d.window.tab.name == "Item" and d.sheet.current == (1, 2) and not d.window.session.dirty
    d.key(K.Key_Y, CONTROL)
    assert d.values()[1]["price_buy"] == 1


def test_outside_changes(drive, small):
    d = drive(small)
    s = d.open("T")
    assert small.run("set", "T", "--key", "1", "name=cli")["success"]
    d.type("9")
    d.key(K.Key_Return)
    assert d.values()[0] == dict(id=1, name="cli") and not d.asked  # 読み直しだけを行い、古い内容で上書きしない
    s.select(0, 0)
    d.type("9")
    d.key(K.Key_Return)
    assert d.values()[0] == dict(id=9, name="cli")
    path = small.root / "Tables/T.json"
    path.write_bytes(path.read_bytes().replace(b"cli", b"git"))
    d.do("save")
    assert "外部" in d.asked[-1][0] and b"git" in path.read_bytes() and d.window.session.dirty
    d.answers = [0]
    d.do("save")
    assert d.values()[0]["name"] == "git" and not d.window.session.dirty


def test_invalid_input_when_leaving(drive, small, sandbox):
    d = drive(small)
    d.open("T")
    d.type("abc")
    d.do("save")
    assert d.sheet.editor.active and not d.window.session.dirty
    assert not d.window.close()


# ---- 一覧、配色、起動の画面


def test_table_list(drive, sandbox):
    sandbox.write("Tables/Broken.json", b"{")
    d = drive(sandbox)
    texts = {}

    def walk(item):
        texts[item.text(0)] = item
        for n in range(item.childCount()):
            walk(item.child(n))
    walk(d.window.tree.invisibleRootItem())
    assert "Enums (1)" in texts and any("誤りあり" in text for text in texts)
    d.window.search.setText("money")
    assert [t for t, item in texts.items() if t and not item.isHidden()] == [d.window.tree.find("InitialMoney").text(0)]
    d.window.pick(next(item for text, item in texts.items() if "Broken" in text))
    assert d.asked and d.window.tab is None


def test_system_rows_and_colors(drive, sandbox):
    d = drive(sandbox)
    s = d.open("Item")
    column = d.column("price_sell")
    for item, word in ((2, "非推奨"), (3, "int"), (5, "")):
        assert word in s.describe(s.x(column) + 5, item * SYSTEM + 3)
    assert "型: long" in s.describe(s.x(d.column("material_ids")) + 5, 3 * SYSTEM + 3)
    d.click(s.x(1) + 5, 3 * SYSTEM + 3)
    assert s.picked == (3, 1)
    d.click(s.x(column) + 5, 5 * SYSTEM + 3)
    assert s.picked is None and s.region() == (0, len(s.doc.order) - 1, column, column)
    d.click(10, 5 * SYSTEM + 3)
    assert s.folded and s.top == SYSTEM + 1
    for name in ("dark", "light"):
        d.window.change_theme(name)
        assert settings.theme() == name and not d.window.grab().isNull()


def test_start_screen(app, sandbox, empty, tmp_path):
    settings.remember(tmp_path / "ない")
    settings.remember(sandbox.root)
    dialog = start.Start(start.existing())
    assert dialog.path == str(sandbox.root) and len(settings.recent()) == 1
    make = start.NewProject(dialog, tmp_path)
    make.name.setText("新しい")
    make.folder.setText("だめ")
    assert not make.accept_button.isEnabled()
    make.folder.setText("New")
    make.finish()
    assert start.examine(make.path).name == "新しい" and not start.examine(make.path).problem
    dialog.deleteLater()


def test_project_name_can_be_changed_while_open(drive, sandbox):
    d = drive(sandbox)
    d.open("Item")
    d.window.describe(dict(displayName="別名", description=None))
    assert d.window.windowTitle().startswith("別名") and start.examine(sandbox.root).name == "別名"
    d.type("5")
    d.answers = [0]
    d.key(K.Key_Return)
    assert d.values()[0]["id"] == 5
