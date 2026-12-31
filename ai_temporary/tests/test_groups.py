"""テーブルのグループと並び順、参照先を失ったカラム。"""

import json

import pytest

from conftest import table
from table_master.application.session import Session
from table_master.core import groups
from table_master.core.problem import Problem, Problems
from test_editing import KEY
from test_operations import column, failed, good, op, ops, rows, tidy, to  # noqa: F401

LOST = dict(table="ItemCategory", column="id", display="display_name")


def group(kind, each, **items):
    return dict(op=kind, group=each, **items)


def tree(sandbox):
    """一覧の結果を、グループの id から、（名前、説明、テーブル）を得る辞書にする。"""
    return {g["id"]: (g.get("name"), g.get("memo"), g["tables"]) for g in good(sandbox.run("list"))["groups"]}


def every(sandbox):
    """作業用のフォルダを除く、全ファイルの内容とフォルダ。"""
    return {p.relative_to(sandbox.root).as_posix(): p.read_bytes() if p.is_file() else None for p in sandbox.root.rglob("*")
            if ".TableMaster" not in p.parts and p.name != ".TableMaster"}


@pytest.fixture
def plain(tidy):  # noqa: F811
    """管理ファイルも正式な書式にした見本。"""
    good(tidy.run("set-project", "--display-name", "x"))
    good(tidy.run("set-project", "--display-name", "見本"))
    return tidy


def test_old_projects_are_unchanged(plain):
    """グループの設定がないプロジェクトは、フォルダと名前の順で示し、ほかの編集で管理ファイルを変えない。"""
    assert tree(plain) == {"": (None, None, ["InitialMoney", "InventoryItem", "Item", "Storage"]), "Enums": (None, None, ["ItemCategory"])}
    assert good(ops(plain, op("RenameTable", to="Goods")))["modifiedFiles"] == ["Tables/InventoryItem.json"]


def test_create_set_and_delete_an_empty_group(plain):
    before = every(plain)
    result = good(ops(plain, group("CreateGroup", "Bag", name="持ち物", memo="1 行目\n2 行目")))
    assert result["modifiedFiles"] == ["Demo.tm.json"] and (plain.root / "Tables/Bag").is_dir()
    assert tree(plain)["Bag"] == ("持ち物", "1 行目\n2 行目", [])
    good(ops(plain, group("SetGroup", "bag", values=dict(name="袋", memo=None)), group("SetGroup", "Enums", values=dict(name="列挙子"))))
    assert tree(plain)["Bag"] == ("袋", None, []) and tree(plain)["Enums"] == ("列挙子", None, ["ItemCategory"])
    assert good(plain.run("set-project", "--description", "変更"))["changed"] and tree(plain)["Enums"][0] == "列挙子"
    good(ops(plain, group("SetGroup", "Enums", values=dict(name=None)), group("DeleteGroup", "Bag")))
    assert not (plain.root / "Tables/Bag").exists() and "Bag" not in tree(plain)
    for _ in range(4):
        good(plain.run("undo"))
    assert {k: v for k, v in every(plain).items() if not k.startswith("Tables/Bag")} == before


def test_order(plain):
    order = lambda: tree(plain)[""][2]
    good(ops(plain, op("MoveTable", "Storage", folder="", before="Item")))
    assert order() == ["InitialMoney", "InventoryItem", "Storage", "Item"]
    assert good(ops(plain, op("MoveTable", "Storage", folder="", before="Item")))["changed"] is False
    good(ops(plain, op("MoveTable", "InitialMoney", folder="", before=None)))
    assert order() == ["InventoryItem", "Storage", "Item", "InitialMoney"]
    # 改名は順番を保ち、新しいものは末尾に加わる
    good(ops(plain, op("RenameTable", "Storage", to="Zoo"), op("CreateTable", "Abc", data=table(dict(id=dict(type="int")), **KEY))))
    assert order() == ["InventoryItem", "Zoo", "Item", "InitialMoney", "Abc"]
    good(ops(plain, op("MoveTable", "Zoo", folder="Enums", before="ItemCategory"), op("DeleteTable", "Abc"), args=("--confirm",)))
    assert order() == ["InventoryItem", "Item", "InitialMoney"] and tree(plain)["Enums"][2] == ["Zoo", "ItemCategory"]
    # 順番を指定しない移動
    good(ops(plain, op("MoveTable", "Item", folder="Enums")))
    assert tree(plain)["Enums"][2] == ["Zoo", "ItemCategory", "Item"]
    assert json.loads((plain.root / "Demo.tm.json").read_bytes())["tableOrder"] == ["InventoryItem", "InitialMoney", "Zoo", "ItemCategory"]


def test_a_group_stays_without_tables(plain):
    good(ops(plain, op("MoveTable", "ItemCategory", folder="")))
    assert tree(plain)["Enums"] == (None, None, []) and (plain.root / "Tables/Enums").is_dir()
    good(ops(plain, op("MoveTable", "ItemCategory", folder="Enums"), op("DeleteTable", "ItemCategory"), args=("--confirm",)))
    assert tree(plain)["Enums"] == (None, None, [])


def test_rename_a_group(plain):
    good(ops(plain, group("CreateGroup", "Last"), group("SetGroup", "Enums", values=dict(memo="説明"))))
    result = good(ops(plain, group("RenameGroup", "Enums", to="Kinds")))
    assert result["createdFiles"] == ["Tables/Kinds/ItemCategory.json"] and list(tree(plain)) == ["", "Kinds", "Last"]
    assert tree(plain)["Kinds"] == (None, "説明", ["ItemCategory"])
    assert not (plain.root / "Tables/Enums").exists() and plain.check()[0] == []


def test_order_of_groups(plain):
    order = lambda: list(tree(plain))[1:]
    good(ops(plain, group("CreateGroup", "B"), group("CreateGroup", "A"), op("MoveTable", "Item", folder="New")))
    assert order() == ["Enums", "B", "A", "New"]
    good(ops(plain, group("MoveGroup", "New", before="B")))
    assert order() == ["Enums", "New", "B", "A"]
    assert good(ops(plain, group("MoveGroup", "a", before=None)))["changed"] is False
    good(ops(plain, group("MoveGroup", "Enums", before=None)))
    assert order() == ["New", "B", "A", "Enums"]
    # 空になったグループも、順番を変えずに残る
    good(ops(plain, op("MoveTable", "Item", folder="")))
    assert order() == ["New", "B", "A", "Enums"]
    assert failed(ops(plain, group("MoveGroup", "A", before="A"))) == "INVALID_VALUE"
    assert failed(ops(plain, group("MoveGroup", "A", before="Z"))) == "UNKNOWN_GROUP"


def test_nested_groups(plain):
    """グループの中に、グループを置ける。改名、移動、削除は、中のグループとテーブルにも及ぶ。"""
    order = lambda: list(tree(plain))[1:]
    before = every(plain)
    # 書かれていない外側のグループも加える
    good(ops(plain, op("MoveTable", "Item", folder="Shop/Goods/Used"), group("CreateGroup", "enums/Sub", name="中"), group("CreateGroup", "Shop/Bag")))
    assert order() == ["Enums", "Enums/Sub", "Shop", "Shop/Goods", "Shop/Goods/Used", "Shop/Bag"]
    assert (plain.root / "Tables/Shop/Goods/Used/Item.json").is_file() and (plain.root / "Tables/Enums/Sub").is_dir()
    good(ops(plain, op("MoveTable", "Storage", folder="Shop"), group("RenameGroup", "Shop", to="Store")))
    assert order() == ["Enums", "Enums/Sub", "Store", "Store/Goods", "Store/Goods/Used", "Store/Bag"]
    assert tree(plain)["Store/Goods/Used"][2] == ["Item"] and tree(plain)["Store"][2] == ["Storage"] and not (plain.root / "Tables/Shop").exists()
    good(plain.run("validate"))
    # 同じ場所での順番と、別の場所への移動
    good(ops(plain, group("MoveGroup", "Store/Bag", before="Store/Goods")))
    assert order()[2:] == ["Store", "Store/Bag", "Store/Goods", "Store/Goods/Used"]
    good(ops(plain, group("MoveGroup", "Store/Goods", before="Enums/Sub", parent="Enums")))
    assert order() == ["Enums", "Enums/Goods", "Enums/Goods/Used", "Enums/Sub", "Store", "Store/Bag"]
    good(ops(plain, group("MoveGroup", "Enums/Goods", before=None, parent="")))
    assert order() == ["Enums", "Enums/Sub", "Store", "Store/Bag", "Goods", "Goods/Used"] and tree(plain)["Goods/Used"][2] == ["Item"]
    good(ops(plain, group("MoveGroup", "Enums", before="Goods"), group("MoveGroup", "Goods", before="Store")))
    assert order() == ["Goods", "Goods/Used", "Store", "Store/Bag", "Enums", "Enums/Sub"]
    good(plain.run("undo"))
    good(ops(plain, group("RenameGroup", "Goods", to="New/Goods")))
    assert order()[-3:] == ["New", "New/Goods", "New/Goods/Used"]
    for _ in range(6):
        good(plain.run("undo"))
    assert every(plain) == before


def test_wrong_nesting(plain):
    good(ops(plain, *(group("CreateGroup", g) for g in ("A/B/C", "D/B", "E"))))
    for item in (group("MoveGroup", "A", before=None, parent="A/B"), group("MoveGroup", "A", before=None, parent="a"), group("RenameGroup", "A", to="a/B/X"),
                 group("MoveGroup", "A/B", before="E"), group("MoveGroup", "A", before="D/B"), group("MoveGroup", "E", before="D/B", parent="A"),
                 *(group("CreateGroup", name) for name in ("A//X", "/X", "A/", "A/../X", "A/CON", "A/x:y", "A/.X"))):
        assert failed(ops(plain, item)) == "INVALID_VALUE", item
    assert failed(ops(plain, group("CreateGroup", "a/b"))) == "DUPLICATE_NAME"
    assert failed(ops(plain, group("MoveGroup", "A/B", before=None, parent="D"))) == "DUPLICATE_NAME"
    assert failed(ops(plain, group("MoveGroup", "A/B", before=None, parent="Z"))) == "UNKNOWN_GROUP"
    # 表示名は、同じ場所の中だけで重ねられない
    good(ops(plain, group("CreateGroup", "A/F", name="E"), group("CreateGroup", "D/F", name="E")))
    assert failed(ops(plain, group("SetGroup", "A/B", values=dict(name="E")))) == "DUPLICATE_NAME"
    assert failed(ops(plain, group("MoveGroup", "A/F", before=None, parent=""))) == "DUPLICATE_NAME"


def test_delete_nested_groups(plain):
    good(ops(plain, op("MoveTable", "Storage", folder="A/B/C"), op("MoveTable", "InitialMoney", folder="A"), group("CreateGroup", "AB")))
    assert failed(ops(plain, group("DeleteGroup", "A"))) == "CONFIRMATION_REQUIRED"
    # 中のグループだけを消すと、外側は残る
    good(ops(plain, group("DeleteGroup", "A/B"), args=("--confirm",)))
    assert list(tree(plain)) == ["", "A", "Enums", "AB"] and not (plain.root / "Tables/A/B").exists()
    good(plain.run("undo"))
    good(ops(plain, group("DeleteGroup", "A"), args=("--confirm",)))
    assert list(tree(plain)) == ["", "Enums", "AB"] and not (plain.root / "Tables/A").exists()
    assert "Storage" not in str(tree(plain)) and tree(plain)[""][2] == ["InventoryItem", "Item"]


def test_old_nested_folders(plain):
    """以前の版で作られた入れ子のフォルダは、外側のグループの中に示す。"""
    (plain.root / "Tables/Enums/Old").mkdir()
    (plain.root / "Tables/Storage.json").rename(plain.root / "Tables/Enums/Old/Storage.json")
    assert tree(plain)["Enums"][2] == ["ItemCategory"] and tree(plain)["Enums/Old"][2] == ["Storage"]
    good(ops(plain, op("MoveTable", "Item", folder="enums/old"), group("RenameGroup", "Enums/Old", to="Old")))
    assert tree(plain)["Old"][2] == ["Item", "Storage"] and not (plain.root / "Tables/Enums/Old").exists()


def test_titles_are_distinct(plain):
    """表示名は重ならない。表示名がなければ、ID を表示名とみなす。"""
    good(ops(plain, group("CreateGroup", "A", name="甲"), group("CreateGroup", "B")))
    for item in (op("SetTable", "Storage", values=dict(name="アイテム")), op("SetTable", "Storage", values=dict(name="Money")),
                 group("SetGroup", "B", values=dict(name="甲")), group("SetGroup", "B", values=dict(name="A2")),
                 group("CreateGroup", "C", name="B"), op("CreateTable", "New", data=table(dict(id=dict(type="int")), name="アイテム", **KEY))):
        extra = (op("SetTable", "InitialMoney", values=dict(name=None)), op("RenameTable", "InitialMoney", to="Money"), group("RenameGroup", "A", to="A2"),
                 group("SetGroup", "A2", values=dict(name=None))) if "Money" in str(item) or "A2" in str(item) else ()
        assert failed(ops(plain, *extra, item)) == "DUPLICATE_NAME", item
    # 複製した側は、表示名のない状態で始まる
    good(ops(plain, op("DuplicateTable", to="Copy"), op("SetTable", "Storage", values=dict(name=None))))
    names = {t["id"]: t["name"] for t in good(plain.run("list"))["tables"]}
    assert names["Copy"] is None and names["Storage"] is None and names["Item"] == "アイテム"


def test_old_names_are_read(plain):
    """以前の版が書いた displayName と description を読み、保存するときに name と memo へ直す。"""
    path = plain.root / "Tables/Item.json"
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b'\t"name":', b'\t"displayName":', 1).replace(b'\t"memo":', b'\t"description":', 1))
    assert path.read_bytes() != raw and next(t for t in good(plain.run("list"))["tables"] if t["id"] == "Item")["memo"] == "道具と装備の基本情報"
    good(ops(plain, op("SetCells", rows=[1], values=dict(name="草"))))
    assert b'\t"displayName":' not in path.read_bytes().split(b'"columns"')[0] and b'\t"name": "' in path.read_bytes().split(b'"columns"')[0]


def test_delete_a_group_with_tables(plain):
    """参照元の型は不明になり、値は残る。グループの中だけの参照は、確認に出さない。"""
    good(ops(plain, op("CreateTable", "Sub", data=table(dict(id=to("ItemCategory")), **KEY), folder="Enums")))
    before, items = every(plain), rows(plain, "Item")
    result = ops(plain, group("DeleteGroup", "Enums"))
    assert failed(result) == "CONFIRMATION_REQUIRED" and every(plain) == before
    assert "2 個のテーブル" in result["errors"][0]["message"] and {(e.get("table"), e.get("column")) for e in result["errors"]} == {
        (None, None), ("ItemCategory", None), ("Sub", None), ("Item", "category")}
    result = good(ops(plain, group("DeleteGroup", "Enums"), args=("--confirm",)))
    assert result["deletedFiles"] == ["Tables/Enums/ItemCategory.json", "Tables/Enums/Sub.json"] and not (plain.root / "Tables/Enums").exists()
    assert column(plain, "Item", "category") == dict(name="category", type="int", lostReference=LOST, displayName="種別") and rows(plain, "Item") == items
    good(plain.run("undo"))
    assert every(plain) == before


@pytest.fixture
def lost(plain):
    good(ops(plain, group("DeleteGroup", "Enums"), args=("--confirm",)))
    return plain


def test_an_unknown_column_is_locked(lost):
    assert lost.check() == ([], [("UNRESOLVED_TYPE", "Item", "category", None)])
    assert ("UNRESOLVED_TYPE", "Item", "category", None) in lost.check(export=True)[0]
    assert lost.run("export")["exitCode"] == 3
    assert next(c for c in good(lost.run("info", "Item"))["columns"] if c["name"] == "category")["resolvedType"] is None
    for item in (op("SetCells", rows=[1], values=dict(category=2)), op("SetCells", rows=[1], values=dict(category=None)),
                 op("PutRows", mode="insert", rows=[dict(id=5, name="a", category=1)]), op("PutRows", rows=[dict(id=100101, category=2)])):
        assert failed(ops(lost, item)) == "UNRESOLVED_TYPE"
    # 値を変えない書き込みと、ほかのカラムは止めない
    good(ops(lost, op("PutRows", rows=[dict(id=100101, category=1, name="草")]), op("PutRows", mode="insert", rows=[dict(id=5, name="a")])))
    assert rows(lost, "Item")[0]["name"] == "草"


@pytest.mark.parametrize("values, expected", [(dict(type="int"), 1), (dict(type="string"), "1"), (dict(reference=dict(table="InitialMoney", column="id")), None)])
def test_choosing_a_type_unlocks(lost, values, expected):
    """同じ型を選んでも不明ではなくなり、残した値を新しい型で使える。"""
    if expected is None:
        good(ops(lost, op("CreateTable", "Kind", data=table(dict(id=dict(type="int")), [dict(id=1)], **KEY))))
        values, expected = dict(reference=dict(table="Kind", column="id")), 1
    good(ops(lost, op("SetColumn", name="category", values=values)))
    assert "lostReference" not in column(lost, "Item", "category") and rows(lost, "Item")[0]["category"] == expected
    assert not [w for w in lost.check()[1] if w[0] == "UNRESOLVED_TYPE"]


def test_wrong_settings(plain):
    for value in (dict(groups=[dict(id="a"), dict(id="A")]), dict(groups=[dict(id="../x")]), dict(groups=[dict(name="x")]), dict(tableOrder=["1"])):
        data = json.loads((plain.root / "Demo.tm.json").read_bytes())
        plain.write("Demo.tm.json", data | value)
        assert failed(plain.run("list")) == "INVALID_DEFINITION"
        plain.write("Demo.tm.json", data)
    # 直接の編集で残った、ないテーブルの名前は無視する
    plain.write("Demo.tm.json", data | dict(tableOrder=["Gone", "Storage"]))
    assert tree(plain)[""][2] == ["Storage", "InitialMoney", "InventoryItem", "Item"]


# ---- 画面と同じ編集の処理


@pytest.fixture
def session(plain):
    s = Session(plain.root)
    yield s
    s.release()


def shape(s):
    return groups.known(s.catalog), groups.tables(s.catalog), {n: [(c.name, c.data) for c in t.columns] for n, t in s.catalog.tables.items()}


def test_undo_and_redo(session):
    s = session
    steps = [([group("CreateGroup", "New", name="新")], {groups.LAYOUT}), ([op("MoveTable", "Item", folder="New", before=None)], {groups.LAYOUT, "Item"}),
             ([op("MoveTable", "Storage", folder="", before="InitialMoney")], {groups.LAYOUT, "Item"}),
             ([group("DeleteGroup", "Enums")], {groups.LAYOUT, "Item", "ItemCategory"})]
    seen = [shape(s)]
    for items, dirty in steps:
        assert s.perform(items, confirm=True) and s.dirty == dirty
        seen.append(shape(s))
    assert s.catalog.tables["Item"].column["category"].lost == LOST
    with pytest.raises(Problem, match="型が不明"):
        s.perform([op("SetCells", rows=[1], values=dict(category=2))])
    for state in reversed(seen[:-1]):
        s.undo()
        assert shape(s) == state
    assert not s.dirty and not s.holding and not s.catalog.tables["Item"].column["category"].lost
    for state in seen[1:]:
        s.redo()
        assert shape(s) == state
    # 動かしても順番が変わらなければ、履歴に加えない
    assert not s.perform([op("MoveTable", "Item", folder="New", before=None)]) and len(s.undo_stack) == 4


def test_confirmation(session):
    session.perform([group("CreateGroup", "Empty")])
    assert session.perform([group("DeleteGroup", "Empty")])  # 空なら尋ねない
    with pytest.raises(Problems) as found:
        session.perform([group("DeleteGroup", "Enums")])
    assert {p.code for p in found.value.items} == {"CONFIRMATION_REQUIRED"} and any("不明" in p.message for p in found.value.items)


def test_save_and_open_again(session, plain):
    s = session
    s.perform([group("CreateGroup", "New", name="新"), op("MoveTable", "Storage", folder="", before="InitialMoney")])
    s.save()
    assert not s.dirty and not s.holding and "groups" in s.project.data
    s.verify()
    s.perform([group("SetGroup", "New", values=dict(memo="説明"))])
    s.save()
    s.configure(dict(displayName="別の名前"))
    s.perform([group("DeleteGroup", "Enums")], confirm=True)
    s.save()
    again = Session(plain.root)
    assert shape(again) == shape(s) and groups.info(again.catalog, "New") == dict(id="New", name="新", memo="説明") and again.title == "別の名前"
    assert again.catalog.tables["Item"].column["category"].lost == LOST and again.table("Item").rows[0]["category"] == 1
    s.travel(True)
    assert "ItemCategory" in s.catalog.tables and s.catalog.tables["Item"].column["category"].reference == LOST


def test_stash_and_restore(session, plain):
    s = session
    s.perform([group("CreateGroup", "New", name="新")])
    s.stash(True)
    token = s.stashes[-1]
    changed = shape(s)
    s.release()  # 異常終了の代わり
    other = Session(plain.root)
    assert other.restore(token) == [groups.LAYOUT] and shape(other) == changed and other.dirty == {groups.LAYOUT}
    other.undo()
    assert not other.dirty and "New" not in groups.known(other.catalog)
    good(plain.run("recover", "--id", token))
    assert tree(plain)["New"][0] == "新"
