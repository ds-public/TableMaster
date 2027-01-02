"""テーブルの種類（kind）の、操作、検査、エクスポート。"""

import json

import pytest

from conftest import table
from test_editing import ID, KEY, failed, good, ops, to
from test_operations import head, op, tidy, undone  # noqa: F401
from test_editing import files
from test_export import out, verify

MANY = [dict(id=1, a=5), dict(id=2, a=6)]


@pytest.fixture
def box(empty):
    """型だけのテーブルと、それを使う読み書き可能なテーブルと、1 行だけの 3 種類。"""
    columns = dict(id=dict(type="int"), a=dict(type="int"))
    share = lambda kind, rows: dict(type="Table", formatVersion=1, kind=kind, definition="Shape", rows=rows)
    empty.put(Shape=table(columns, kind="type", **KEY), Bag=share("readWrite", MANY), Shop=share("readOnly", []), Plain=table(columns, MANY, **KEY),
              One=table(dict(x=dict(type="int")), kind="type", rowMode="single"), Rule=table(dict(x=dict(type="int")), [dict(x=3)], rowMode="single"),
              Save=table(dict(x=dict(type="int")), [dict(x=4)], rowMode="single", kind="readWrite"))
    return empty


def kinds(sandbox):
    return {t["id"]: t["kind"] for t in good(sandbox.run("list"))["tables"]}


def test_valid(box):
    assert box.check() == ([], []) and box.check(export=True) == ([], [])
    assert kinds(box) == dict(Shape="type", Bag="readWrite", Shop="readOnly", Plain="readOnly", One="type", Rule="readOnly", Save="readWrite")
    assert good(box.run("info", "Bag"))["kind"] == "readWrite"


def test_export(box):
    """型だけのテーブルは、Schema.json だけに含める。"""
    good(box.run("export"))
    reader, schema, expected = out(box)
    verify(reader, schema, expected)
    tables = {t["name"]: t for t in schema["tables"] + schema["types"]}
    assert [t["name"] for t in schema["types"]] == ["One", "Shape"]
    assert {n: (t["kind"], t["rowMode"]) for n, t in tables.items()} == dict(
        Shape=("type", "multiple"), Bag=("readWrite", "multiple"), Shop=("readOnly", "multiple"), Plain=("readOnly", "multiple"),
        One=("type", "single"), Rule=("readOnly", "single"), Save=("readWrite", "single"))
    assert [c["name"] for c in tables["Shape"]["columns"]] == ["id", "a"] and tables["Shape"]["keys"]
    assert tables["Bag"]["definition"] == tables["Shop"]["definition"] == "Shape"
    assert [t["name"] for t in expected["tables"]] == ["Bag", "Plain", "Rule", "Save", "Shop"] and b"Shape" not in reader.body


def test_export_of_types_only(empty):
    empty.put(Shape=table(ID, kind="type", **KEY))
    found = good(empty.run("export"))["targets"][0]
    assert (found["tableCount"], found["typeCount"], found["rowCount"]) == (0, 1, 0)
    _, schema, expected = out(empty)
    assert [t["name"] for t in schema["types"]] == ["Shape"] and schema["tables"] == expected["tables"] == []


def test_kind_does_not_change_the_binary(box):
    """読み出し専用と読み書き可能は、値の格納が同じで、読み込みコードも使い続けられる。"""
    good(box.run("export"))
    before = out(box)[1]["schemaHash"], (box.root / "Output/Client/Demo.tmb").read_bytes()
    good(ops(box, op("SetTable", "Plain", values=dict(kind="readWrite"))))
    good(box.run("export"))
    assert before == (out(box)[1]["schemaHash"], (box.root / "Output/Client/Demo.tmb").read_bytes())


def test_wrong_kinds(box):
    """型だけのテーブルは、レコードを持てず、参照もできない。"""
    assert failed(box.run("set", "Shape", "--key", "1", "a=2")) != "INTERNAL_ERROR"
    for item in (op("PutRows", "Shape", rows=[dict(id=1)]), op("PutRows", "One", mode="insert", rows=[{}]), op("PutRows", "Shape", mode="insert", rows=[{"#label": "x"}])):
        assert failed(ops(box, item)) == "INVALID_VALUE", item
    assert failed(ops(box, op("AddColumn", "Plain", column=to("Shape") | dict(name="s")))) == "INVALID_DEFINITION"
    good(ops(box, op("PutRows", "Shape", mode="replace", rows=[])))
    # 直接書かれた行は、保存では警告、エクスポートではエラーにする。行は消せる
    box.put(Shape=table(dict(id=dict(type="int"), a=dict(type="int")), MANY, kind="type", **KEY))
    assert [e[:2] for e in box.check()[1]] == [("TYPE_WITH_ROWS", "Shape")] and [e[:2] for e in box.check(export=True)[0]] == [("TYPE_WITH_ROWS", "Shape")]
    good(ops(box, op("DeleteRows", "Shape", rows=[1, 2]), args=("--confirm",)))
    assert box.check(export=True) == ([], [])


def test_change_to_a_type(tidy):  # noqa: F811
    """種類を型だけに変えると、確認してから行を消す。元に戻せる。"""
    before = files(tidy)
    item = op("SetTable", "InventoryItem", values=dict(kind="type"))
    assert failed(ops(tidy, item)) == "CONFIRMATION_REQUIRED" and files(tidy) == before
    good(ops(tidy, item, args=("--confirm",)))
    assert json.loads((tidy.root / "Tables/InventoryItem.json").read_bytes())["rows"] == [] and tidy.check(export=True)[0] == []
    assert undone(tidy, before)


def test_enum_and_other_kinds_replace_each_other(tidy):  # noqa: F811
    constants = dict(name="name", value="id")
    good(ops(tidy, op("SetTable", "ItemCategory", values=dict(kind="readWrite"))))
    assert head(tidy, "ItemCategory")["kind"] == "readWrite" and "constants" not in head(tidy, "ItemCategory")
    good(ops(tidy, op("SetTable", "ItemCategory", values=dict(constants=constants))))
    assert head(tidy, "ItemCategory")["constants"] == constants and "kind" not in head(tidy, "ItemCategory")
    # 両方を指定すれば、食い違いとして断る
    assert failed(ops(tidy, op("SetTable", "ItemCategory", values=dict(constants=constants, kind="type")))) == "INVALID_DEFINITION"
    # 列挙子の定義を共有すると、自身の種類を捨てる
    good(ops(tidy, op("SetTable", "Storage", values=dict(kind="readWrite"))))
    good(ops(tidy, op("SetTable", "Storage", values=dict(definition="ItemCategory"))))
    assert kinds(tidy)["Storage"] == "enum" and "kind" not in head(tidy, "Storage")
