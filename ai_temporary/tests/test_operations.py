"""テーブル、カラム、キー、レコードの全操作。操作ごとに、成功と失敗を確かめる。"""

import json
import random
import re

import pytest

from conftest import ROOT, table
from table_master.adapters import autosaves
from table_master.adapters.project import Project
from table_master.application import operations
from table_master.application.editing import Edit
from table_master.core import records, types
from test_editing import ID, KEY, failed, files, good, ops, rows, to


def head(sandbox, name):
    data = json.loads(next(sandbox.root.rglob(f"Tables/**/{name}.json")).read_bytes())
    return {k: v for k, v in data.items() if k not in ("type", "formatVersion", "rows")}


def column(sandbox, name, each):
    return next(c for c in head(sandbox, name)["columns"] if c["name"] == each)


def op(kind, table="Item", **items):
    return dict(op=kind, table=table, **items)


def undone(sandbox, before):
    """undo で、全ファイルが元のバイト列に戻る。"""
    good(sandbox.run("undo"))
    return files(sandbox) == before


@pytest.fixture
def tidy(sandbox):
    """全ファイルを正式な書式にした見本。"""
    project = sandbox.project()
    for name, found in project.catalog.tables.items():
        project.load(name)
        sandbox.write(found.file, records.write(found))
    return sandbox


# 操作ごとの、失敗する例。エラーのコードと、何も変わらないことを確かめる
WRONG = [
    (op("CreateTable", "item", data=table(ID)), "DUPLICATE_NAME"),
    (op("DuplicateTable", to="Storage"), "DUPLICATE_NAME"), (op("DuplicateTable", "X", to="Y"), "UNKNOWN_TABLE"),
    (op("DuplicateTable", to="Y", folder="../a"), "INVALID_VALUE"),
    (op("RenameTable", to="Storage"), "DUPLICATE_NAME"), (op("RenameTable", to="ITEM"), "INVALID_VALUE"), (op("RenameTable", to="1"), "INVALID_VALUE"),
    (op("RenameTable", "X", to="Y"), "UNKNOWN_TABLE"), (op("RenameTable", to="Aux"), "INVALID_DEFINITION"),
    (op("MoveTable", folder="a//b"), "INVALID_VALUE"), (op("MoveTable", "X", folder=""), "UNKNOWN_TABLE"),
    (op("DeleteTable", "InventoryItem"), "INVALID_DEFINITION"), (op("DeleteTable", "X"), "UNKNOWN_TABLE"),
    (op("MoveTable", folder="", before="ItemCategory"), "INVALID_VALUE"), (op("MoveTable", folder="", before="Item"), "INVALID_VALUE"),
    (op("SetTable", values=dict(kind="enum")), "INVALID_DEFINITION"), (op("SetTable", values=dict(kind="type")), "INVALID_DEFINITION"),
    (op("CreateTable", "Y", data=table(ID, [dict(id=1)], kind="type")), "INVALID_VALUE"),
    (op("CreateTable", "Y", data=table(ID, kind="type", constants=dict(name="a", value="id"))), "INVALID_DEFINITION"),
    (dict(op="CreateGroup", group="enums"), "DUPLICATE_NAME"), (dict(op="CreateGroup", group="../a"), "INVALID_VALUE"),
    (dict(op="CreateGroup", group=""), "INVALID_VALUE"), (dict(op="CreateGroup", group="con"), "INVALID_VALUE"),
    (dict(op="SetGroup", group="X", values=dict(name="a")), "UNKNOWN_GROUP"), (dict(op="SetGroup", group="Enums", values=dict(id="a")), "INVALID_VALUE"),
    (dict(op="RenameGroup", group="Enums", to="ENUMS"), "INVALID_VALUE"), (dict(op="RenameGroup", group="Enums", to="Enums/A"), "INVALID_VALUE"),
    (dict(op="MoveGroup", group="X", before=None), "UNKNOWN_GROUP"), (dict(op="MoveGroup", group="Enums", before="Enums"), "INVALID_VALUE"),
    (dict(op="RenameGroup", group="X", to="Y"), "UNKNOWN_GROUP"), (dict(op="DeleteGroup", group="X"), "UNKNOWN_GROUP"), (dict(op="DeleteGroup", group=""), "UNKNOWN_GROUP"),
    (op("SetTable", values=dict(target="x")), "INVALID_DEFINITION"), (op("SetTable", values=dict(columns=[])), "INVALID_VALUE"),
    (op("SetTable", values=dict(definition="Storage")), "INVALID_DEFINITION"), (op("SetTable", values=dict(rowMode="single")), "INVALID_DEFINITION"),
    (op("SetTable", values=dict(constants=dict(name="name", value="id"))), "INVALID_DEFINITION"),
    (op("AddColumn", column=dict(name="ID", type="int")), "DUPLICATE_NAME"), (op("AddColumn", column=dict(name="x")), "INVALID_DEFINITION"),
    (op("AddColumn", column=dict(name="x", type="int"), before="y"), "UNKNOWN_COLUMN"), (op("AddColumn", column=dict(type="int")), "INVALID_DEFINITION"),
    (op("AddColumn", "Storage", column=dict(name="x", type="int")), "INVALID_VALUE"),
    (op("SetColumn", name="x", values=dict(target="none")), "UNKNOWN_COLUMN"), (op("SetColumn", name="id", values=dict(name="x")), "INVALID_VALUE"),
    (op("SetColumn", name="price_buy", values=dict(default="a")), "INVALID_DEFINITION"), (op("SetColumn", name="id", values=dict(nullable=True)), "INVALID_DEFINITION"),
    (op("RenameColumn", name="x", to="y"), "UNKNOWN_COLUMN"), (op("RenameColumn", name="id", to="Name"), "DUPLICATE_NAME"),
    (op("RenameColumn", name="id", to="1"), "INVALID_DEFINITION"), (op("RenameColumn", name="id", to="id"), "INVALID_VALUE"),
    (op("MoveColumn", name="x", before=None), "UNKNOWN_COLUMN"), (op("MoveColumn", name="id", before="x"), "UNKNOWN_COLUMN"),
    (op("DeleteColumn", name="x"), "UNKNOWN_COLUMN"), (op("DeleteColumn", name="id"), "INVALID_DEFINITION"), (op("DeleteColumn", name="category"), "INVALID_DEFINITION"),
    (op("SetPrimaryKey", "Storage", key=None), "INVALID_VALUE"), (op("SetPrimaryKey", key=dict(columns=["memo"])), "INVALID_DEFINITION"),
    (op("SetPrimaryKey", key=dict(columns=[])), "INVALID_DEFINITION"),
    (op("SetSecondaryKey", name="x", key=None), "INVALID_VALUE"), (op("SetSecondaryKey", name="x", key=dict(columns=["id"]), to="y"), "INVALID_VALUE"),
    (op("SetSecondaryKey", name="by_category", key=None, to="y"), "INVALID_VALUE"), (op("SetSecondaryKey", name="x", key=dict(columns=["zzz"])), "INVALID_DEFINITION"),
    (op("PutRows", rows=[dict(x=1)]), "INVALID_VALUE"), (op("SetCells", keys=[[1]], values=dict(memo="a")), "UNKNOWN_KEY"),
    (op("MoveRows", rows=[1], before=9), "INVALID_VALUE"), (op("MoveRows", before=1), "INVALID_VALUE"), (op("MoveRows", keys=[[1]], before=1), "UNKNOWN_KEY"),
    (op("SortRows", by=[dict(column="x")]), "UNKNOWN_COLUMN"), (op("SortRows", by=[dict(column="material_ids")]), "INVALID_VALUE"), (op("SortRows", by=[]), "INVALID_VALUE"),
    (op("DeleteRows", keys=[[1]]), "UNKNOWN_KEY"), (op("DeleteRows"), "INVALID_VALUE"), (op("DisableRows", rows=[4]), "INVALID_VALUE"),
    (op("EnableRows", keys=[["a"]]), "INVALID_VALUE"), (op("SetLabel", rows=[1], label="x"), "INVALID_VALUE"),
    (op("ChangeKey", **{"from": [1]}, to=[2]), "UNKNOWN_KEY"), (op("ChangeKey", **{"from": [100101]}, to=[100102]), "DUPLICATE_KEY"),
    (op("ChangeKey", **{"from": [100101]}, to=["a"]), "INVALID_VALUE"), (op("ChangeKey", **{"from": [100101]}, to=[1, 2]), "INVALID_VALUE")]


@pytest.mark.parametrize("item, code", WRONG)
def test_wrong(sandbox, item, code):
    before = files(sandbox)
    assert failed(ops(sandbox, item, args=("--confirm",))) == code and files(sandbox) == before


def test_every_operation_has_a_wrong_example():
    assert {item["op"] for item, _ in WRONG} == set(operations.OPERATIONS)


# ---- テーブル


def test_duplicate_table(tidy):
    before = files(tidy)
    data = good(tidy.run("duplicate", "Item", "--to", "Copy"))
    assert data["createdFiles"] == ["Tables/Copy.json"] and data["modifiedFiles"] == [] and data["changedRows"] == 3
    assert data["revision"] == good(tidy.run("info", "Copy"))["revision"]
    assert rows(tidy, "Copy") == rows(tidy, "Item") and column(tidy, "Copy", "material_ids")["reference"]["table"] == "Copy"
    good(ops(tidy, op("DuplicateTable", "Storage", to="Box", folder="Sub"), op("DuplicateTable", "ItemCategory", to="Kind", definitionOnly=True)))
    assert head(tidy, "Box")["definition"] == "InventoryItem" and rows(tidy, "Kind") == [] and (tidy.root / "Tables/Enums/Kind.json").exists()
    good(tidy.run("undo"))
    assert undone(tidy, before)


def test_rename_table(tidy):
    before = files(tidy)
    data = good(tidy.run("rename", "Item", "--to", "Goods"))
    assert data["deletedFiles"] == ["Tables/Item.json"] and data["createdFiles"] == ["Tables/Goods.json"]
    assert data["modifiedFiles"] == ["Tables/InventoryItem.json"]
    assert column(tidy, "Goods", "material_ids")["reference"]["table"] == column(tidy, "InventoryItem", "item_id")["reference"]["table"] == "Goods"
    good(tidy.run("rename", "InventoryItem", "--to", "Bag"))
    assert head(tidy, "Storage")["definition"] == "Bag" and tidy.check(export=True) == ([], [])
    good(tidy.run("undo"))
    assert undone(tidy, before)


def test_swap_names_and_move(tidy):
    before = files(tidy)
    good(ops(tidy, op("RenameTable", to="Tmp"), op("RenameTable", "ItemCategory", to="Item"), op("RenameTable", "Tmp", to="ItemCategory"),
             op("MoveTable", "Item", folder="")))
    assert head(tidy, "Item")["name"] == "アイテム種別" and column(tidy, "ItemCategory", "category")["reference"]["table"] == "Item"
    assert tidy.check(export=True) == ([], []) and undone(tidy, before)
    # すでにあるフォルダとは、大文字と小文字を合わせる
    assert good(ops(tidy, op("MoveTable", folder="enums")))["createdFiles"] == ["Tables/Enums/Item.json"]
    assert failed(ops(tidy, op("RenameTable", to="Tmp"), op("RenameTable", "Tmp", to="ITEM"))) == "INVALID_VALUE"


def test_delete_table(tidy):
    before = files(tidy)
    result = tidy.run("delete", "InitialMoney")
    assert failed(result) == "CONFIRMATION_REQUIRED" and files(tidy) == before
    data = good(tidy.run("delete", "InitialMoney", "--confirm"))
    assert data["deletedFiles"] == ["Tables/InitialMoney.json"] and data["revision"] is None and data["changedRows"] == 1
    assert undone(tidy, before)
    # 参照元も合わせて直せば、参照されているテーブルも消せる
    good(ops(tidy, op("DeleteTable", "ItemCategory"), op("SetColumn", name="category", values=dict(reference=None, type="int")), args=("--confirm",)))
    assert column(tidy, "Item", "category") == dict(name="category", type="int", displayName="種別") and rows(tidy, "Item")[0]["category"] == 1
    assert undone(tidy, before)


def test_delete_broken_table(sandbox):
    sandbox.write("Tables/Bad.json", b"{")
    good(sandbox.run("delete", "Bad", "--confirm"))
    assert not (sandbox.root / "Tables/Bad.json").exists()
    good(sandbox.run("undo"))
    assert (sandbox.root / "Tables/Bad.json").read_bytes() == b"{"


def test_set_table(tidy):
    good(ops(tidy, op("SetTable", values=dict(name="道具", memo=None, obsolete="使わない", target="client"))))
    data = head(tidy, "Item")
    assert (data["name"], data["obsolete"], data["target"], "memo" in data) == ("道具", "使わない", "client", False)
    good(ops(tidy, op("SetTable", "Storage", values=dict(definition=None)), op("AddColumn", "Storage", column=dict(name="x", type="int", default=0))))
    assert [c["name"] for c in head(tidy, "Storage")["columns"]] == ["item_id", "count", "x"] and head(tidy, "Storage")["primaryKey"]
    good(ops(tidy, op("SetTable", "ItemCategory", values=dict(constants=None)), op("SetTable", "ItemCategory", values=dict(constants=dict(name="name", value="id")))))


def test_share_a_definition(empty):
    empty.put(A=table(ID | dict(x=dict(type="string")), **KEY), B=table(ID | dict(x=dict(type="int"), y=dict(type="int")), [dict(id=1, x=5, y=6)], **KEY))
    share = op("SetTable", "B", values=dict(definition="A"))
    assert failed(ops(empty, share)) == "CONFIRMATION_REQUIRED"
    good(ops(empty, share, args=("--confirm",)))
    assert rows(empty, "B") == [dict(id=1, x="5")] and head(empty, "B") == dict(definition="A")


# ---- カラムとキー


def test_columns(tidy):
    before = files(tidy)
    good(ops(tidy, op("AddColumn", column=dict(name="weight", type="float", default=1), before="memo"), op("AddColumn", column=dict(name="last", type="int", nullable=True)),
             op("PutRows", rows=[dict(id=100101, weight=0.5)]), op("MoveColumn", name="name", before=None), op("MoveColumn", name="last", before="id"),
             op("MoveColumn", name="id", before="id")))
    assert [c["name"] for c in head(tidy, "Item")["columns"]] == ["last", "id", "category", "price_buy", "price_sell", "material_ids", "weight", "memo", "name"]
    assert column(tidy, "Item", "weight")["default"] == 1.0 and list(rows(tidy, "Item")[0]) == ["id", "category", "price_buy", "weight", "name"]
    assert undone(tidy, before)
    assert failed(ops(tidy, op("DeleteColumn", name="memo"))) == "CONFIRMATION_REQUIRED"
    assert good(ops(tidy, op("DeleteColumn", name="memo"), args=("--confirm",)))["changedRows"] == 1
    assert "memo" not in rows(tidy, "Item")[2] and undone(tidy, before)


def test_rename_column(tidy):
    """キー、定数、参照先、表示、定義を共有するテーブルのレコードを、すべて合わせて変える。"""
    tidy.put(Storage=dict(type="Table", formatVersion=1, definition="InventoryItem", rows=[dict(item_id=100101, count=3)]),
             Uses=table(dict(a=to("Storage", "item_id"), b=dict(reference=dict(table="ItemCategory", column="id", display="name"))), [dict(a=100101, b=1)]))
    before = files(tidy)
    good(ops(tidy, op("RenameColumn", name="id", to="code"), op("RenameColumn", name="name", to="title"), op("RenameColumn", name="category", to="kind"),
             op("RenameColumn", "InventoryItem", name="item_id", to="item"), op("RenameColumn", "ItemCategory", name="name", to="label"),
             op("RenameColumn", "ItemCategory", name="id", to="value")))
    item, category = head(tidy, "Item"), head(tidy, "ItemCategory")
    assert item["primaryKey"]["columns"] == ["code"] and item["secondaryKeys"][0]["columns"] == ["kind"]
    assert column(tidy, "Item", "material_ids")["reference"] == dict(table="Item", column="code", display="title")
    assert category["constants"] == dict(name="label", value="value") and category["secondaryKeys"][0]["columns"] == ["label"]
    assert column(tidy, "Uses", "a")["reference"]["column"] == "item" and column(tidy, "Uses", "b")["reference"] == dict(table="ItemCategory", column="value", display="label")
    assert rows(tidy, "Storage") == [dict(item=100101, count=3)] and rows(tidy, "Item")[0] == dict(code=100101, title="薬草", kind=1, price_buy=10)
    assert tidy.check(export=True)[0] == [] and undone(tidy, before)


def test_rename_and_retype_in_one_batch(empty):
    """読み込みの前後に関わらず、改名と型の変更を続けて行える。"""
    empty.put(A=table(ID | dict(x=dict(type="int")), [dict(id=1, x=7)], **KEY), B=table(dict(a=to("A")), [dict(a=1)]))
    good(ops(empty, op("RenameColumn", "A", name="x", to="y"), op("SetColumn", "A", name="y", values=dict(type="string")), op("RenameColumn", "A", name="y", to="x"),
             op("SetColumn", "A", name="id", values=dict(type="string")), op("RenameTable", "A", to="C"), op("RenameTable", "B", to="A")))
    assert rows(empty, "C") == [dict(id="1", x="7")] and rows(empty, "A") == [dict(a="1")]


def test_type_change_reaches_the_referrers(tidy):
    before = files(tidy)
    good(ops(tidy, op("SetColumn", name="id", values=dict(type="string"))))
    assert rows(tidy, "Item")[1]["material_ids"] == ["100101", None, None] and rows(tidy, "InventoryItem") == [dict(item_id="100101")]
    good(ops(tidy, op("SetColumn", name="id", values=dict(type="long"))))
    assert files(tidy) == before


def test_lost_values_need_confirmation(empty):
    empty.put(A=table(dict(x=dict(type="string", nullable=True), y=dict(type="int", length=3, nullable=True)),
                      [dict(x="12", y=[1, None, 3]), dict(x="007", y=[None, None, 4]), dict(x="a")]))
    items = op("SetColumn", "A", name="x", values=dict(type="int")), op("SetColumn", "A", name="y", values=dict(length=2))
    before = files(empty)
    result = ops(empty, *items)
    assert failed(result) == "CONFIRMATION_REQUIRED" and [e["value"] for e in result["errors"]] == [2, 2] and files(empty) == before
    assert [w["value"] for w in ops(empty, *items, args=("--dry-run",))["warnings"]] == [2, 2]
    good(ops(empty, *items, args=("--confirm",)))
    assert rows(empty, "A") == [dict(x=12, y=[1, None]), {}, {}]
    good(ops(empty, op("SetColumn", "A", name="y", values=dict(length=None)), op("SetColumn", "A", name="x", values=dict(length=2))))
    assert rows(empty, "A") == [dict(x=[12, None], y=1), {}, {}]


@pytest.mark.parametrize("kind, value, result", [
    ("string", 5, "5"), ("string", 1.5, "1.5"), ("string", True, "true"), ("int", "12", 12), ("int", "-3", -3), ("int", "012", None), ("int", "+1", None),
    ("int", 2.0, 2), ("int", 2.5, None), ("byte", 256, None), ("bool", 1, True), ("bool", 2, None), ("bool", "true", True), ("int", True, 1),
    ("float", 16777216, 16777216.0), ("float", 16777217, None), ("double", 16777217, 16777217.0), ("double", 2**53 + 1, None), ("double", "1.50", 1.5),
    ("char", "ab", None), ("char", "あ", "あ"), ("char", 5, "5"), ("float", 1e300, None), ("ulong", -1, None), ("double", "x", None)])
def test_convert(kind, value, result):
    if result is None:
        with pytest.raises(ValueError):
            types.convert(kind, value)
    else:
        found = types.convert(kind, value)
        assert found == result and type(found) is type(result)


def test_switch_between_type_and_reference(tidy):
    good(ops(tidy, op("SetColumn", name="category", values=dict(reference=None))))
    assert column(tidy, "Item", "category") == dict(name="category", type="int", displayName="種別")
    good(ops(tidy, op("SetColumn", name="category", values=dict(reference=dict(table="ItemCategory", column="name"))), args=("--confirm",)))
    assert "type" not in column(tidy, "Item", "category") and rows(tidy, "Item")[0]["category"] == "1"
    good(ops(tidy, op("SetColumn", name="category", values=dict(type="string", nullable=True)), op("SetSecondaryKey", name="by_category", key=None)))
    assert "reference" not in column(tidy, "Item", "category")


def test_references_are_cut(tidy):
    """参照されているものを消すと、確認のうえ、参照元の型を不明にし、値を残す。"""
    before = files(tidy)
    for items in ([op("DeleteTable")], [op("SetPrimaryKey", key=None)], [op("SetPrimaryKey", key=dict(columns=["id"], unique=False))],
                  [op("SetPrimaryKey", key=dict(columns=["name"])), op("DeleteColumn", name="id")]):
        result = ops(tidy, *items)
        assert failed(result) == "CONFIRMATION_REQUIRED" and any(e.get("column") == "item_id" for e in result["errors"]) and files(tidy) == before
        good(ops(tidy, *items, args=("--confirm",)))
        assert column(tidy, "InventoryItem", "item_id") == dict(
            name="item_id", type="long", lostReference=dict(table="Item", column="id", display="name")) and rows(tidy, "InventoryItem") == [dict(item_id=100101)]
        assert tidy.check()[0] == []
        if items[0]["op"] != "DeleteTable":
            assert column(tidy, "Item", "material_ids")["type"] == "long" and rows(tidy, "Item")[1 if "name" not in str(items) else 0]["name"]
        assert undone(tidy, before)
    good(ops(tidy, op("DeleteColumn", "ItemCategory", name="display_name"), args=("--confirm",)))
    assert column(tidy, "Item", "category")["reference"] == dict(table="ItemCategory", column="id")


def test_keys(tidy):
    good(ops(tidy, op("SetSecondaryKey", name="by_category", key=dict(columns=["category", "id"], unique=True), to="by_kind"),
             op("SetSecondaryKey", name="by_name", key=dict(columns=["name"]))))
    assert head(tidy, "Item")["secondaryKeys"] == [dict(name="by_kind", columns=["category", "id"], unique=True), dict(name="by_name", columns=["name"])]
    assert failed(ops(tidy, op("SetSecondaryKey", name="by_name", key=dict(columns=["name"]), to="BY_KIND"))) == "DUPLICATE_NAME"
    good(ops(tidy, op("SetSecondaryKey", name="by_kind", key=None), op("SetSecondaryKey", name="by_name", key=None)))
    assert "secondaryKeys" not in head(tidy, "Item")
    good(ops(tidy, op("SetPrimaryKey", "InventoryItem", key=None)))
    good(ops(tidy, op("SetPrimaryKey", "InventoryItem", key=dict(columns=["item_id", "count"], unique=False))))
    assert head(tidy, "InventoryItem")["primaryKey"] == dict(columns=["item_id", "count"], unique=False)


def test_repair_a_broken_definition(empty):
    """参照先がないテーブルも、CLI だけで直せる。レコードは失わない。"""
    empty.put(A=table(dict(b=to("Missing"), c=dict(type="int")), [dict(b=1, c=2)]))
    good(ops(empty, op("RenameColumn", "A", name="c", to="d"), op("SetColumn", "A", name="b", values=dict(type="int"))))
    assert rows(empty, "A") == [dict(b=1, d=2)]


# ---- レコード


def ids(sandbox, name="Item"):
    return [r["id"] for r in rows(sandbox, name)]


def test_move_and_sort_rows(empty):
    empty.put(T=table(ID | dict(x=dict(type="string", nullable=True)), [dict(id=1, x="b"), dict(id=2), dict(id=3, x="a"), dict(id=4, x="b"), dict(id=5, x="ア")], **KEY))
    good(ops(empty, op("MoveRows", "T", rows=[4, 1], before=3)))
    assert ids(empty, "T") == [2, 1, 4, 3, 5]
    good(ops(empty, op("MoveRows", "T", keys=[[2]], before=None)))
    assert ids(empty, "T") == [1, 4, 3, 5, 2]
    good(ops(empty, op("SortRows", "T", by=[dict(column="x")])))
    assert ids(empty, "T") == [3, 1, 4, 5, 2]
    good(ops(empty, op("SortRows", "T", by=[dict(column="x", descending=True), dict(column="id", descending=True)])))
    assert ids(empty, "T") == [5, 4, 1, 3, 2]


def test_disable_enable_and_delete_rows(tidy):
    before = files(tidy)
    result = tidy.run("disable", "Item", "--key", "100101")
    assert failed(result) == "CONFIRMATION_REQUIRED" and sum(e["value"] for e in result["errors"]) == 2
    result = tidy.run("disable", "Item", "--key", "100101", "--confirm")
    assert good(result)["changedRows"] == 1 and {w["code"] for w in result["warnings"]} == {"BROKEN_REFERENCE"}
    good(tidy.run("enable", "Item", "--where", "#disabled = true"))
    assert not any("#disabled" in r for r in rows(tidy, "Item"))
    good(tidy.run("undo"))
    assert undone(tidy, before)
    result = tidy.run("delete-rows", "Item", "--key", "100101")
    assert failed(result) == "CONFIRMATION_REQUIRED" and [e["value"] for e in result["errors"]] == [1, 2] and files(tidy) == before
    good(tidy.run("delete-rows", "Item", "--key", "100101", "--confirm"))
    assert ids(tidy) == [100102, 100103] and tidy.check(export=True)[0] and undone(tidy, before)
    # 参照元ごと消せば、参照切れにならない
    good(ops(tidy, op("DeleteRows", "InventoryItem", rows=[1]), op("DeleteRows", keys=[[100101], [100102]]), args=("--confirm",)))
    assert tidy.check(export=True) == ([], [])


def test_change_key(tidy):
    before = files(tidy)
    assert failed(tidy.run("change-key", "Item", "--from", "100101", "--to", "7")) == "CONFIRMATION_REQUIRED"
    good(tidy.run("change-key", "Item", "--from", "100101", "--to", "7", "--confirm"))
    assert ids(tidy)[0] == 7 and rows(tidy, "InventoryItem") == [dict(item_id=7)] and undone(tidy, before)
    assert not good(ops(tidy, op("ChangeKey", **{"from": [100101]}, to=[100101])))["changed"]


def test_key_places_stay_correct(empty):
    """行の番号の控えが、行の並びとキーを変える操作の後も正しい。"""
    empty.put(T=table(ID | dict(up=to("T", nullable=True)), [dict(id=n) for n in range(30)], **KEY))
    edit, pick = Edit(empty.project()), random.Random(1)
    for step in range(600):
        values = [r["id"] for r in edit.table("T").rows]
        one, new = pick.choice(values), 1000 + step
        operations.run(edit, pick.choice([
            op("ChangeKey", "T", **{"from": [one]}, to=[new]), op("SetCells", "T", keys=[[one]], values=dict(up=pick.choice(values))),
            op("MoveRows", "T", keys=[[one]], before=pick.randint(1, len(values))), op("PutRows", "T", rows=[dict(id=new)], before=1),
            op("SortRows", "T", by=[dict(column="up")]), *([op("DeleteRows", "T", keys=[[one]])] if len(values) > 5 else [])]))
        found = edit.table("T")
        for number in range(0, len(found.rows), 7):
            assert edit.find(found, [(found.rows[number]["id"],)]) == [number]


def test_documented_operations(sandbox):
    text = (ROOT / "documents/03-CliSpecification.md").read_text("utf-8")
    items = next(d for b in re.findall(r"```json\n(.*?)```", text, re.S) if (d := json.loads(b))["type"] == "Operations")["operations"]
    good(ops(sandbox, *items, args=("--confirm",)))
    assert rows(sandbox, "Item")[0]["weight"] == 0.5 and rows(sandbox, "Item")[1]["#disabled"]


# ---- CSV


def csv(sandbox, name, text, *args):
    path = sandbox.root.parent / "Rows.csv"
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return sandbox.run("put", name, "--input", str(path), *args)


def test_csv(sandbox):
    text = "\ufeffid,name,category,price_buy,material_ids[0],material_ids[1],material_ids[2],#disabled\r\n" \
           '100101,"改行\n「""引用""」, 008",1,,,,,\r\n\r\n5,"""x""",0,3,100101,,100102,TRUE\r\n'
    assert good(csv(sandbox, "Item", text))["changedRows"] == 2
    found = {r["id"]: r for r in rows(sandbox, "Item")}
    assert found[100101] == dict(id=100101, name='改行\n「"引用"」, 008', category=1)
    assert found[5] == {"#disabled": True, "id": 5, "name": '"x"', "category": 0, "price_buy": 3, "material_ids": [100101, None, 100102]}
    before = files(sandbox)
    assert failed(csv(sandbox, "Item", "id\n5\n", "--mode", "insert")) == "DUPLICATE_KEY" and files(sandbox) == before


@pytest.mark.parametrize("text, code", [
    ("", "INVALID_VALUE"), ("id,id\n1,2\n", "INVALID_VALUE"), ("id,x\n1,2\n", "UNKNOWN_COLUMN"), ("id,material_ids[0]\n1,2\n", "INVALID_VALUE"),
    ("id,material_ids\n1,2\n", "INVALID_VALUE"), ("id,name\n1\n", "INVALID_VALUE"), ("id,price_buy\n1,1.5\n", "INVALID_VALUE"), ('id,name\n1,"a\n', "INVALID_VALUE"),
    ("id,name\n1,薬草\n".encode("cp932"), "INVALID_VALUE"), ("id,#disabled\n1,yes\n", "INVALID_VALUE"), ("id\n1\n1\n", "DUPLICATE_KEY")])
def test_wrong_csv(sandbox, text, code):
    before = files(sandbox)
    assert failed(csv(sandbox, "Item", text)) == code and files(sandbox) == before


def test_csv_format_option(sandbox):
    path = sandbox.root.parent / "data.txt"
    path.write_text("id,price_buy\n100101,9\n", "utf-8")
    assert failed(sandbox.run("put", "Item", "--input", str(path))) == "INVALID_JSON"
    good(sandbox.run("put", "Item", "--input", str(path), "--format", "csv"))
    assert rows(sandbox, "Item")[0]["price_buy"] == 9


# ---- 自動復旧


def stash(sandbox, *items):
    """操作の結果を保存せずに、自動復旧用に退避する。"""
    edit = Edit(Project(sandbox.root))
    operations.apply(edit, items)
    return autosaves.write(sandbox.root, edit.changes(), Project(sandbox.root).revision())


def test_recover(tidy):
    before = files(tidy)
    token = stash(tidy, op("RenameTable", to="Goods"), op("SetTable", "ItemCategory", values=dict(name="新")))
    item, = good(tidy.run("autosaves"))["autosaves"]
    assert item["id"] == token and item["deletedFiles"] == ["Tables/Item.json"] and not item["baseChanged"]
    preview = good(tidy.run("recover", "--id", token, "--dry-run"))
    assert files(tidy) == before
    assert good(tidy.run("recover", "--id", token)) == preview | dict(committed=True)
    assert head(tidy, "ItemCategory")["name"] == "新" and good(tidy.run("autosaves"))["count"] == 0
    assert good(tidy.run("list"))["revision"] == preview["revision"] and undone(tidy, before)


def test_recover_over_newer_data(tidy):
    token = stash(tidy, op("SetCells", rows=[1], values=dict(price_buy=77)))
    good(tidy.run("set", "Item", "--key", "100102", "price_buy=1"))
    assert good(tidy.run("autosaves"))["autosaves"][0]["baseChanged"]
    assert failed(tidy.run("recover", "--id", token)) == "CONFIRMATION_REQUIRED"
    good(tidy.run("recover", "--id", token, "--confirm"))
    assert [r["price_buy"] for r in rows(tidy, "Item")[:2]] == [77, 50]


def test_autosave_generations_and_damage(tidy):
    tokens = [stash(tidy, op("SetCells", rows=[1], values=dict(price_buy=n))) for n in range(100, 105)]
    assert [i["id"] for i in good(tidy.run("autosaves"))["autosaves"]] == tokens[:1:-1]
    good(tidy.run("discard-autosave", "--id", tokens[3]))
    assert failed(tidy.run("discard-autosave", "--id", tokens[3])) == "UNKNOWN_AUTOSAVE"
    assert failed(tidy.run("discard-autosave", "--id", "../x")) == "INVALID_ARGUMENT"
    (tidy.root / autosaves.path_of(tokens[2])).write_bytes(b"broken")
    result = tidy.run("autosaves")
    assert good(result)["count"] == 1 and result["warnings"][0]["code"] == "READ_FAILED" and failed(tidy.run("recover", "--id", tokens[2])) == "READ_FAILED"
    before = files(tidy)
    for content in ({"Tables/Item.json": b"{"}, {"Tables/../../x.json": b"{}"}, {"x.json": b"{}"}, {"Demo.tm.json": None}, {"Tables/Item.json": None}):
        token = autosaves.write(tidy.root, content, tidy.project().revision())
        assert not tidy.run("recover", "--id", token, "--confirm")["success"], content
        assert files(tidy) == before
