"""画面での、グループと並び順の操作と、型が不明なカラム。"""

import json

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFormLayout, QLineEdit, QTreeWidget

from table_master.application.session import Session
from table_master.core import groups
from table_master.gui import document, tables, theme
from table_master.gui.document import UNKNOWN
from test_gui import K, app, drive  # noqa: F401
from test_gui_definitions import choose, dialog, popup

MOVE, LEFT, NO = Qt.DropAction.MoveAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


def lines(d):
    """一覧の（深さ、文字）。"""
    def visit(parent, depth):
        for n in range(parent.childCount()):
            yield depth, parent.child(n).text(0)
            yield from visit(parent.child(n), depth + 1)
    return list(visit(d.window.tree.invisibleRootItem(), 0))


def menu(d, item):
    found = d.window.tree_menu(item)
    return {a.text(): a for a in found.actions() if not a.isSeparator()}


def drag(d, name, point, monkeypatch, group=None):
    """項目を選んでドラッグし、一覧の point に落とす。示した印の位置を返す。"""
    tree, seen = d.window.tree, []

    def run(self, actions):
        data = QMimeData()
        event = QDragMoveEvent(point, MOVE, data, LEFT, NO)
        tree.dragMoveEvent(event)
        assert event.isAccepted()
        seen.append(tree.place)
        tree.viewport().grab()
        tree.dropEvent(QDropEvent(QPointF(point), MOVE, data, LEFT, NO))
    monkeypatch.setattr(QTreeWidget, "startDrag", run)
    tree.setCurrentItem(tree.find(name, group))
    tree.startDrag(MOVE)
    d.app.processEvents()
    assert tree.moving is None and tree.place is None
    return seen[0]


def spot(d, item, after=False):
    box = d.window.tree.visualItemRect(item)
    return QPoint(box.center().x(), box.bottom() - 2 if after else box.top() + 2)


def do(d, item, text, change):
    """右クリックの項目を選び、開いたダイアログに入力して確定する。"""
    d.window.actions_["test"] = menu(d, item)[text]
    return dialog(d, "test", change)


def test_add_set_and_delete_a_group(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    tree = d.window.tree
    assert list(menu(d, None)) == ["テーブルを追加…", "グループを追加…", "すべて展開", "すべて折畳"]
    assert list(menu(d, tree.find(group="Enums"))) == ["名前を変更", "グループの設定…", "グループを追加…", "グループを削除", "テーブルを追加…", "テーブルをすべて開く", "テーブルをすべて閉じる", "すべて展開", "すべて折畳"]
    assert {"テーブルを削除", "テーブルを追加…", "グループを追加…"} <= menu(d, tree.find("Item")).keys() and "グループを削除" not in menu(d, tree.find("Item"))
    form = do(d, None, "グループを追加…", lambda f: (f.name.setText("a:b"), f.finish(), f.name.setText("Player"), f.shown.setText("プレイヤー"),
                                                f.memo.setPlainText("持ち物と\n初期値")))
    assert form.windowTitle() == "グループを追加" and form.result()
    item = tree.find(group="Player")
    assert item.text(0) == "プレイヤー (0)" and item.toolTip(0) == "ID: Player\n持ち物と\n初期値" and tree.find(group="Enums").toolTip(0) == "ID: Enums"
    assert "グループ" in d.window.unsaved.text() and not (sandbox.root / "Tables/Player").exists()
    # グループの中に加えるテーブルは、はじめからそのグループになる
    do(d, item, "テーブルを追加…", lambda f: (f.name.setText("Bag"), pytest.fail("場所") if f.folder.currentText() != "Player" else None))
    assert tree.find("Bag").parent() is tree.find(group="Player")
    do(d, tree.find(group="Player"), "グループの設定…", lambda f: (f.name.setText("User"), f.shown.setText("")))
    assert tree.find("Bag").parent().text(0) == "User (1)" and tree.find(group="User").toolTip(0) == "ID: User\n持ち物と\n初期値"
    d.do("save")
    assert (sandbox.root / "Tables/User/Bag.json").is_file() and not d.window.session.dirty
    d.answers = [1]
    menu(d, tree.find(group="User"))["グループを削除"].trigger()
    assert tree.find("Bag") and "1 個のテーブル" in d.asked[-1][1]
    d.answers = [0]
    menu(d, tree.find(group="User"))["グループを削除"].trigger()
    assert not tree.find("Bag") and not tree.find(group="User")
    d.do("undo")
    assert tree.find("Bag")
    # たたんだグループと、空のグループの絞り込み
    tree.find(group="User").setExpanded(False)
    do(d, None, "グループを追加…", lambda f: f.name.setText("Empty"))
    assert not tree.find(group="User").isExpanded() and not tree.find(group="Empty").isHidden()
    d.window.search.setText("bag")
    assert tree.find(group="Empty").isHidden() and not tree.find(group="User").isHidden()


def test_drag_tables(drive, sandbox, monkeypatch):  # noqa: F811
    d = drive(sandbox)
    tree, names = d.window.tree, lambda group="": groups.tables(d.window.session.catalog).get(group, [])
    assert names() == ["InitialMoney", "InventoryItem", "Item", "Storage"]
    assert tree.find("Item").flags() & Qt.ItemFlag.ItemIsDragEnabled
    place = drag(d, "Storage", spot(d, tree.find("InitialMoney")), monkeypatch)
    assert place[:2] == ("", "InitialMoney") and place[2].height() == 1
    assert names() == ["Storage", "InitialMoney", "InventoryItem", "Item"] and tree.currentItem() is tree.find("Storage")
    drag(d, "Storage", spot(d, tree.find("InventoryItem"), True), monkeypatch)
    assert names() == ["InitialMoney", "InventoryItem", "Storage", "Item"]
    count = len(d.window.session.undo_stack)
    drag(d, "Storage", spot(d, tree.find("InventoryItem"), True), monkeypatch)
    drag(d, "Storage", spot(d, tree.find("Storage"), True), monkeypatch)
    assert len(d.window.session.undo_stack) == count
    place = drag(d, "Item", spot(d, tree.find(group="Enums")), monkeypatch)
    assert place[:2] == ("Enums", None) and place[2].height() > 1 and names("Enums") == ["ItemCategory", "Item"]
    drag(d, "Storage", spot(d, tree.find("ItemCategory")), monkeypatch)
    assert names("Enums") == ["Storage", "ItemCategory", "Item"]
    drag(d, "ItemCategory", QPoint(20, tree.viewport().height() - 3), monkeypatch)
    assert names() == ["InitialMoney", "InventoryItem", "ItemCategory"]
    for _ in range(5):
        d.do("undo")
    assert names() == ["InitialMoney", "InventoryItem", "Item", "Storage"] and not d.window.session.dirty


def test_drag_groups(drive, sandbox, monkeypatch):  # noqa: F811
    """グループの上端と下端では順番を変え、中ほどと、属するテーブルの上では、中へ入れる。"""
    d = drive(sandbox)
    d.window.apply([dict(op="CreateGroup", group=g) for g in ("A", "B")], "x")
    tree, order = d.window.tree, lambda: groups.known(d.window.session.catalog)
    middle = lambda item: tree.visualItemRect(item).center()
    find = lambda each: tree.find(group=each)
    assert order() == ["Enums", "A", "B"]
    place = drag(d, None, spot(d, find("Enums")), monkeypatch, "B")
    assert place[:2] == ("", "Enums") and place[2].height() == 1 and order() == ["B", "Enums", "A"] and tree.currentItem() is find("B")
    count = len(d.window.session.undo_stack)
    for point in (spot(d, find("B")), spot(d, find("B"), True), spot(d, find("Enums"))):
        drag(d, None, point, monkeypatch, "B")
    assert len(d.window.session.undo_stack) == count and order() == ["B", "Enums", "A"]
    drag(d, None, spot(d, find("A"), True), monkeypatch, "B")
    assert order() == ["Enums", "A", "B"]
    # 中へ入れる
    place = drag(d, None, middle(find("A")), monkeypatch, "B")
    assert place[:2] == ("A", None) and place[2].height() > 1 and order() == ["Enums", "A", "A/B"] and tree.currentItem() is find("A/B")
    assert find("A/B").parent() is find("A")
    drag(d, None, middle(tree.find("ItemCategory")), monkeypatch, "A")
    assert order() == ["Enums", "Enums/A", "Enums/A/B"]
    # 開いているグループの下端では、中の先頭に入れる
    d.window.apply([dict(op="CreateGroup", group="C")], "x")
    place = drag(d, None, spot(d, find("Enums"), True), monkeypatch, "C")
    assert place[:2] == ("Enums", "Enums/A") and order() == ["Enums", "Enums/C", "Enums/A", "Enums/A/B"]
    # 自分と、自分の中には落とせない
    tree.moving = None, "Enums/A"
    assert tree.target(middle(find("Enums/A"))) is None and tree.target(middle(find("Enums/A/B"))) is None and tree.target(spot(d, find("Enums/A/B"))) is None
    tree.moving = None
    # グループより下は、最も外側の末尾とする
    drag(d, None, spot(d, tree.find("Storage")), monkeypatch, "Enums/A")
    assert order() == ["Enums", "Enums/C", "A", "A/B"] and groups.tables(d.window.session.catalog)["Enums"] == ["ItemCategory"]
    d.do("undo")
    assert order() == ["Enums", "Enums/C", "Enums/A", "Enums/A/B"]
    # 中のグループにも、テーブルを落とせる
    drag(d, "Storage", middle(find("Enums/A/B")), monkeypatch)
    assert d.window.session.catalog.tables["Storage"].file == "Tables/Enums/A/B/Storage.json"


def test_nested_groups_in_the_list(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w, tree = d.window, d.window.tree
    find = lambda each: tree.find(group=each)
    form = do(d, find("Enums"), "グループを追加…", lambda f: (f.name.setText("Sub"), f.shown.setText("中")))
    assert form.place.currentData() == "Enums" and find("Enums/Sub").parent() is find("Enums")
    do(d, None, "グループを追加…", lambda f: (f.name.setText("Deep"), choose(f.place, "Enums/Sub")))
    w.apply([dict(op="MoveTable", table="Storage", folder="Enums/Sub/Deep")], "x")
    assert [each for each in lines(d) if "(" in each[1]][:4] == [(0, "Enums (2)"), (1, "中 (1)"), (2, "Deep (1)"), (3, tree.find("Storage").text(0))]
    opened = lambda: [each for each in ("Enums", "Enums/Sub", "Enums/Sub/Deep", "Other") if find(each).isExpanded()]
    w.apply([dict(op="CreateGroup", group="Other"), dict(op="MoveTable", table="Item", folder="Other")], "x")
    menu(d, None)["すべて展開"].trigger()
    assert len(opened()) == 4
    # 選んだグループと、その中だけを開閉する
    menu(d, find("Enums/Sub"))["すべて折畳"].trigger()
    assert opened() == ["Enums", "Other"]
    menu(d, find("Enums"))["すべて折畳"].trigger()
    assert opened() == ["Other"]
    menu(d, find("Enums"))["すべて展開"].trigger()
    menu(d, find("Other"))["すべて折畳"].trigger()
    assert opened() == ["Enums", "Enums/Sub", "Enums/Sub/Deep"]
    # タブを選ぶと、外側のグループもすべて開く
    menu(d, None)["すべて折畳"].trigger()
    tree.point("Storage")
    assert opened() == ["Enums", "Enums/Sub", "Enums/Sub/Deep"]
    menu(d, find("Enums"))["テーブルをすべて開く"].trigger()
    assert {tab.name for tab in w.pages()} == {"ItemCategory", "Storage"}
    # 設定で外側のグループを変えると、中のグループも移る。自分の中は選べない
    form = do(d, find("Enums/Sub"), "グループの設定…", lambda f: choose(f.place, "Other"))
    assert [form.place.itemData(n) for n in range(form.place.count())] == ["", "Enums", "Other"]
    assert find("Other/Sub/Deep") and w.session.catalog.tables["Storage"].file == "Tables/Other/Sub/Deep/Storage.json"
    d.answers = [0]
    menu(d, find("Other/Sub"))["グループを削除"].trigger()
    assert "中の 1 個のグループ" in d.asked[-1][1] and not find("Other/Sub") and not tree.find("Storage")
    d.do("undo")
    d.do("save")
    assert (sandbox.root / "Tables/Other/Sub/Deep/Storage.json").is_file()


def click(d, item):
    d.app.processEvents()
    QTest.mouseClick(d.window.tree.viewport(), LEFT, NO, QPoint(d.window.tree.visualItemRect(item).left() + 12, d.window.tree.visualItemRect(item).center().y()))


def editor(d, wait=True):
    if wait:
        QTest.qWait(d.window.tree.waiting.interval() + 80)
    return next((w for w in d.window.tree.viewport().findChildren(QLineEdit) if w.isVisible()), None)


def write(d, text, key=K.Key_Return):
    field = editor(d, False)
    field.setText(text)
    QTest.keyClick(field, key)
    d.app.processEvents()
    d.app.processEvents()


def test_rename_in_the_list(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    tree, find = d.window.tree, d.window.tree.find
    tree.waiting.setInterval(60)
    assert find("Item").text(0).startswith("アイテム (2)") and find("Item").toolTip(0) == "ID: Item\n道具と装備の基本情報\n読み出し専用（マスターデータ）、複数の行"
    # 初めのクリックは開くだけで、もう一度のクリックで書き換えを始める
    click(d, find("Item"))
    assert d.window.tab.name == "Item" and not editor(d)
    click(d, find("Item"))
    assert editor(d).text() == "アイテム" and editor(d, False).placeholderText() == "Item"
    write(d, "道具")
    assert find("Item").text(0) == "道具 (2)" and d.window.tabs.tabText(0) == "道具 *"
    d.do("undo")
    assert find("Item").text(0) == "アイテム (2)" and not d.window.session.dirty
    # Esc は取り消し、空は ID、重なりは断る
    tree.rename(find("Item"))
    write(d, "別", K.Key_Escape)
    assert find("Item").text(0) == "アイテム (2)" and not d.window.session.dirty
    tree.setCurrentItem(find("Item"))
    QTest.keyClick(tree, K.Key_F2)
    write(d, " ")
    assert find("Item").text(0) == "Item (2)" and "name" not in d.window.session.table("Item").data
    d.answers = [0]
    tree.rename(find("Item"))
    write(d, d.window.session.table("Storage").title)
    assert "使っています" in str(d.asked[-1]) and find("Item").text(0) == "Item (2)"
    # グループ。ダブルクリックでは、書き換えを始めない
    click(d, find(group="Enums"))
    assert not editor(d)
    click(d, find(group="Enums"))
    assert editor(d).text() == ""
    write(d, "列挙子")
    assert find(group="Enums").text(0) == "列挙子 (1)"
    click(d, find(group="Enums"))
    QTest.mouseDClick(tree.viewport(), LEFT, NO, spot(d, find(group="Enums")))
    assert not editor(d)
    d.window.search.setText("itemcat")
    assert not find("ItemCategory").isHidden() and find("Item").isHidden()


def test_the_list_follows_the_tab(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w, tree = d.window, d.window.tree
    current = lambda: tree.currentItem() and tree.identity(tree.currentItem())[0]
    d.open("ItemCategory")
    d.open("Item")
    assert current() == "Item"
    tree.find(group="Enums").setExpanded(False)
    bar = w.tabs.tabBar()
    QTest.mouseClick(bar, LEFT, NO, bar.tabRect(0).center())
    assert w.tab.name == current() == "ItemCategory" and tree.find(group="Enums").isExpanded() and tree.currentItem().isSelected()
    # 前面のテーブルのグループをたたんでも、編集では開かず、タブを押すと開く
    tree.find(group="Enums").setExpanded(False)
    w.apply([dict(op="SetTable", table="ItemCategory", values=dict(memo="説明"))], "x")
    assert not tree.find(group="Enums").isExpanded() and current() == "ItemCategory"
    QTest.mouseClick(bar, LEFT, NO, bar.tabRect(0).center())
    assert tree.find(group="Enums").isExpanded()
    # 閉じて前面に出たテーブルと、ID を変えたテーブルにも合わせる
    d.answers = [0]
    w.close_tab(0)
    assert w.tab.name == current() == "Item"
    w.apply([dict(op="RenameTable", table="Item", to="Goods")], "x")
    assert w.tab.name == current() == "Goods"


def test_counts(drive, sandbox):  # noqa: F811
    """有効なレコードの数は、レコードを読み込まずに数え、編集に合わせて変わる。"""
    d = drive(sandbox)
    session, text = d.window.session, lambda name: d.window.tree.find(name).text(0)
    expected = {name: sum("#disabled" not in r for r in json.loads((sandbox.root / t.file).read_bytes())["rows"]) for name, t in session.catalog.tables.items()}
    assert all(t.rows is None for t in session.catalog.tables.values()) and all(text(name).endswith(f" ({n})") for name, n in expected.items())
    d.open("Item")
    d.sheet.select(0, 0)
    d.answers = [0]
    d.do("enabled")
    assert text("Item") == f"アイテム ({expected['Item'] - 1})"
    d.do("undo")
    assert text("Item") == f"アイテム ({expected['Item']})"
    # 正式な書式に直した後の、解析しない数え方も同じになる
    session.perform([dict(op="SetCells", table="Item", rows=[1], values=dict(name='"#disabled": true'))])
    session.save()
    raw = (sandbox.root / "Tables/Item.json").read_bytes()
    other = Session(sandbox.root)
    assert raw.endswith(b"\n\t]\n}\n") and other.count("Item") == expected["Item"] and other.catalog.tables["Item"].rows is None


def test_table_dialog(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    form = tables.TableSettings(d.window, d.window.session.table("Item"))
    labels = [form.form.itemAt(n, QFormLayout.ItemRole.LabelRole).widget().text() for n in range(form.form.rowCount()) if form.form.itemAt(n, QFormLayout.ItemRole.LabelRole)]
    assert labels == ["ID", "表示名", "説明", "グループ", "非推奨の文言", "出力先", "種類", "行数", "定数の名前", "定数の値", "定義の共有元"]
    for name in ("", "アイテム", "a b", "1a"):
        form.name.setText(name)
        assert form.problem() == tables.IDS


def test_an_unknown_column(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    s = d.open("Item")
    d.open("ItemCategory")
    d.answers = [0]
    menu(d, d.window.tree.find(group="Enums"))["グループを削除"].trigger()
    assert "種別" in d.asked[-1][1] or "category" in d.asked[-1][1]
    assert [tab.name for tab in d.window.pages()] == ["Item"] and "型が不明" in d.window.tree.find("Item").text(0)
    place, before = d.column("category"), [dict(r) for r in d.values()]
    column = s.doc.cells[place][0]
    assert document.system(s.doc.table, column, 3)[0] == UNKNOWN
    # 型の行に赤い文字がある
    box, image = s.system_rect(3, place), s.viewport().grab().toImage()
    red = theme.color("error_mark")
    assert any(abs(image.pixelColor(x, y).red() - red.red()) + abs(image.pixelColor(x, y).green() - red.green()) < 60
               for x in range(box.left() + 9, box.right()) for y in range(box.top(), box.bottom()))
    s.select(0, place)
    assert s.arrow() is None
    said = []
    s.complain = lambda text, *_: said.append(text)
    d.type("5")
    d.compose("５")
    for key in (K.Key_F2, K.Key_Backspace, K.Key_Delete):
        d.key(key)
    d.do("copy")
    d.do("paste")
    assert not s.editor.active and said == [document.LOST] * 6 and d.values() == before
    s.select(0, d.column("name"))
    d.compose("草")
    d.key(K.Key_Return)
    assert d.values()[0]["name"] == "草"
    d.do("undo")
    # 型を選ばずに閉じると、不明のまま
    popup(d, 3, "category", lambda f: pytest.fail("型") if f.type.kind.currentData() != UNKNOWN else None)
    assert s.doc.cells[place][0].lost
    popup(d, 3, "category", lambda f: choose(f.type.kind, "int"))
    assert not s.doc.cells[place][0].lost and s.doc.cells[place][0].type == "int"
    s.select(0, place)
    d.type("5")
    d.key(K.Key_Return)
    assert d.values()[0]["category"] == 5
    for _ in range(3):
        d.do("undo")
    assert d.window.tree.find("ItemCategory") and s.doc.cells[place][0].reference and d.values() == before and not d.window.session.dirty


def test_copy_an_unknown_column(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    d.open("Item")
    d.answers = [0]
    menu(d, d.window.tree.find("ItemCategory"))["テーブルを削除"].trigger()
    d.sheet.select(0, d.column("category"))
    dialog(d, "copy_column", lambda f: None)
    assert d.sheet.doc.table.column["category2"].lost and d.values()[0]["category2"] == d.values()[0]["category"]


def test_titles(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    assert d.window.actions_["new_table"].text() == "テーブルを追加…"
    form = tables.NewTable(d.window)
    assert form.windowTitle() == "テーブルを追加"
    for each in (tables.NewGroup(d.window), tables.GroupSettings(d.window, "Enums")):
        each.show()
        assert all(w.toolTip() for w in (each.name, each.shown, each.memo))
        each.close()


def test_order_of_the_context_menu(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    tree = d.window.tree
    texts = lambda item: [a.text().removesuffix("…") for a in d.window.tree_menu(item).actions()]
    assert texts(tree.find("Item")) == ["開く", "名前を変更", "テーブルの設定", "テーブルを追加", "テーブルを複製", "テーブルを削除", "", "参照元を表示する", "", "グループを追加", "", "すべて展開", "すべて折畳"]
    assert texts(tree.find(group="Enums")) == ["名前を変更", "グループの設定", "グループを追加", "グループを削除", "", "テーブルを追加", "テーブルをすべて開く", "テーブルをすべて閉じる", "", "すべて展開", "すべて折畳"]
    assert texts(None) == ["テーブルを追加", "", "グループを追加", "", "すべて展開", "すべて折畳"]


def test_open_and_fold_all_groups(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w, tree = d.window, d.window.tree
    do(d, None, "グループを追加…", lambda f: f.name.setText("Player"))
    do(d, tree.find(group="Player"), "テーブルを追加…", lambda f: f.name.setText("Bag"))
    opened = lambda: [tree.find(group=g).isExpanded() for g in ("Enums", "Player")]
    tree.find(group="Enums").setExpanded(True)
    tree.find(group="Player").setExpanded(False)
    steps = len(w.session.undo_stack)
    menu(d, None)["すべて展開"].trigger()
    assert opened() == [True, True]
    # たたんでも、開いているタブは変わらず、一覧を作り直しても保つ
    tree.point("Bag")
    tab = w.tab
    menu(d, tree.find("Item"))["すべて折畳"].trigger()
    d.app.processEvents()
    assert opened() == [False, False] and w.tab is tab and len(w.session.undo_stack) == steps
    w.fill_tree()
    assert opened() == [False, False]
    w.actions_["open_groups"].trigger()
    assert opened() == [True, True]
    w.actions_["fold_groups"].trigger()
    assert opened() == [False, False]


def test_no_groups_to_open(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    w = d.window
    assert w.actions_["open_groups"].isEnabled() and w.actions_["fold_groups"].isEnabled()
    d.answers = [0]
    menu(d, w.tree.find(group="Enums"))["グループを削除"].trigger()
    assert not w.tree.has_groups() and not w.actions_["open_groups"].isEnabled() and not menu(d, None)["すべて折畳"].isEnabled()


def test_rows_are_striped(drive, sandbox):  # noqa: F811
    d = drive(sandbox)
    tree = d.window.tree
    rows = [item for item in tree.each() if tree.reachable(item) and not item.isSelected()][:4]
    image = tree.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    colours = [image.pixelColor(int((tree.viewport().width() - 3) * ratio), int(tree.visualItemRect(item).center().y() * ratio)).name() for item in rows]
    assert set(colours) == {theme.color("field").name(), theme.color("stripe").name()}
