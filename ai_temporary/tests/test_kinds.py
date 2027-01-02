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
    assert [c["name"] for c in tables["Shape"]["columns"]] == ["id", "a"] and tables["Shape"]["keys"] == [] != tables["Bag"]["keys"]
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


SHAPE = dict(id=dict(type="int"), a=dict(type="int", range=[0, 50], default=1))


def test_records_cannot_be_changed(box):
    """残っているレコードは、どの操作でも変えられず、検査も出力もしない。"""
    box.put(Shape=table(SHAPE, [dict(id=1, a=99), dict(id=1), {"#label": "x"}], kind="type", **KEY), One=table(dict(x=dict(type="int")), [], kind="type", rowMode="single"))
    assert box.check(export=True) == ([], [])
    before, one = files(box), op("PutRows", "One", mode="insert", rows=[{}])
    for item in (one, op("PutRows", "Shape", rows=[dict(id=3)]), op("PutRows", "Shape", mode="replace", rows=[]), op("SetCells", "Shape", rows=[1], values=dict(a=2)),
                 op("MoveRows", "Shape", rows=[1], before=3), op("SortRows", "Shape", by=[dict(column="a")]), op("DeleteRows", "Shape", rows=[1]),
                 op("DisableRows", "Shape", rows=[1]), op("EnableRows", "Shape", rows=[1]), op("SetLabel", "Shape", rows=[3], label="y"),
                 op("ChangeKey", "Shape", **{"from": [1], "to": [5]})):
        assert failed(ops(box, item, args=("--confirm",))) == "INVALID_VALUE", item
    for args in (("set", "Shape", "--key", "1", "a=2"), ("disable", "Shape", "--key", "1"), ("delete-rows", "Shape", "--key", "1", "--confirm")):
        assert failed(box.run(*args)) == "INVALID_VALUE", args
    assert files(box) == before
    assert failed(ops(box, op("AddColumn", "Plain", column=to("Shape") | dict(name="s")))) == "INVALID_DEFINITION"
    # カラムは変えられ、残っているレコードも合わせて変わる
    good(ops(box, op("RenameColumn", "Shape", name="a", to="b"), op("SetColumn", "Shape", name="b", values=dict(type="long", displayName="B"))))
    good(box.run("export"))
    assert json.loads((box.root / "Tables/Shape.json").read_bytes())["rows"][0] == dict(id=1, b=99)


def test_keys_and_checks_cannot_be_set(box):
    box.put(Shape=table(SHAPE, kind="type", **KEY))
    key = dict(columns=["a"])
    before = files(box)
    for item in (op("SetPrimaryKey", "Shape", key=None), op("SetPrimaryKey", "Shape", key=key), op("SetSecondaryKey", "Shape", name="k", key=key),
                 *(op("SetColumn", "Shape", name="a", values=values) for values in (dict(range=[0, 9]), dict(range=None), dict(default=2), dict(type="string", localize=True, range=None, default=None))),
                 op("AddColumn", "Shape", column=dict(name="n", type="string", maxLength=3)),
                 op("CreateTable", "New", data=table(ID, kind="type", **KEY)), op("CreateTable", "New", data=table(SHAPE, kind="type"))):
        assert failed(ops(box, item, args=("--confirm",))) == "INVALID_VALUE", item
    assert files(box) == before
    # 今と同じ値を書くことと、ほかの項目の変更はできる。種類を変えると、設定できる
    good(ops(box, op("SetColumn", "Shape", name="a", values=dict(default=1, description="x")), op("AddColumn", "Shape", column=dict(name="n", type="string", nullable=True))))
    good(ops(box, op("SetTable", "Shape", values=dict(kind="readOnly")), op("SetColumn", "Shape", name="a", values=dict(range=[0, 9]))))


def test_change_to_a_type_and_back(tidy):  # noqa: F811
    """型だけに変えても、確認は要らず、キー、検査、レコードは残る。"""
    before = files(tidy)
    good(ops(tidy, op("SetTable", "InventoryItem", values=dict(kind="type"))))
    data = json.loads((tidy.root / "Tables/InventoryItem.json").read_bytes())
    assert data.pop("kind") == "type" and data == json.loads(before["Tables/InventoryItem.json"]) and data["rows"]
    assert tidy.check(export=True)[0] == []
    good(ops(tidy, op("SetTable", "InventoryItem", values=dict(kind="readOnly"))))
    assert json.loads((tidy.root / "Tables/InventoryItem.json").read_bytes())["rows"] == data["rows"]
    good(ops(tidy, op("SetTable", "InventoryItem", values=dict(kind=None))))
    assert files(tidy) == before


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
