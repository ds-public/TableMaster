"""型の決定、定義の共有、参照と、定義の検査。"""

import copy

import pytest

from conftest import CATEGORY, table

KEY = dict(primaryKey=dict(columns=["id"]))
ID = dict(id=dict(type="int"))


def to(name, column="id", **items):
    return dict(reference=dict(table=name, column=column), **items)


def types_of(sandbox, name):
    return {c.name: c.type for c in sandbox.project().catalog.require(name).columns}


def test_type_follows_references(empty):
    empty.put(A=table(dict(id=dict(type="ushort")), **KEY), B=table(dict(id=to("A")), **KEY), C=table(dict(id=to("B"), x=to("C")), **KEY))
    assert types_of(empty, "C") == dict(id="ushort", x="ushort")


def test_tables_can_refer_to_each_other(empty):
    empty.put(A=table(ID | dict(b=to("B", nullable=True)), [dict(id=1, b=2)], **KEY), B=table(ID | dict(a=to("A")), [dict(id=2, a=1)], **KEY))
    assert types_of(empty, "A") == dict(id="int", b="int") and empty.check(export=True) == ([], [])


def test_undecidable_loop(empty):
    empty.put(A=table(dict(id=to("B")), **KEY), B=table(dict(id=to("A")), **KEY), C=table(dict(id=to("C")), **KEY))
    assert sorted(empty.check()[0]) == [("INVALID_DEFINITION", n, "id", None) for n in "ABC"]


def test_shared_definition(sandbox):
    catalog = sandbox.project().catalog
    assert [c.name for c in catalog.require("Storage").columns] == ["item_id", "count"]
    assert sandbox.check(export=True) == ([], [])
    sandbox.put(Storage=dict(type="Table", formatVersion=1, definition="InventoryItem", rows=[dict(item_id=1), dict(item_id=100101), dict(item_id=100101)]))
    assert sandbox.check("Storage")[1] == [("BROKEN_REFERENCE", "Storage", "item_id", 1), ("DUPLICATE_KEY", "Storage", "item_id", 3)]


@pytest.mark.parametrize("data", [
    dict(definition="Missing"), dict(definition="S"), dict(definition="Chain"), dict(definition="Base", rowMode="multiple"),
    dict(definition="Base", columns=[dict(name="a", type="int")]), dict()])
def test_wrong_sharing(empty, data):
    head = dict(type="Table", formatVersion=1)
    empty.put(Base=table(ID, **KEY), Chain=dict(head, definition="Base", rows=[]), S=dict(head, **data, rows=[]))
    errors, _ = empty.check()
    assert errors and set(errors) == {("INVALID_DEFINITION", "S", None, None)}


@pytest.mark.parametrize("column", [
    dict(), dict(type="int", reference=dict(table="Base", column="id")), dict(type="text"), dict(type="int", nullable=True, default=1),
    dict(type="int", default="1"), dict(type="int", default=1.5), dict(type="int", range=[2, 1]), dict(type="int", range=[None, None]),
    dict(type="byte", range=[0, 256]), dict(type="string", range=[0, 1]), dict(type="int", range=[0]), dict(type="int", maxLength=1),
    dict(type="int", localize=True), dict(type="int", range=[0, 5], default=6), dict(type="string", maxLength=2, default="abc"),
    dict(type="int", length=65), dict(type="int", length=0), dict(type="int", target="all"),
    to("Missing"), to("Base", "missing"), to("Base", "group"), to("Base", "part"),
    dict(reference=dict(table="Base", column="id", display="missing")), dict(reference=dict(table="Base", column="id", display="list"))])
def test_wrong_column(empty, column):
    base = ID | dict(group=dict(type="int"), part=dict(type="int"), list=dict(type="int", length=2, nullable=True))
    empty.put(Base=table(base, **KEY, secondaryKeys=[dict(name="g", columns=["group"]), dict(name="p", columns=["part", "group"], unique=True)]),
              A=table(dict(x=column)))
    errors, _ = empty.check()
    assert errors and {(e[0], e[1]) for e in errors} == {("INVALID_DEFINITION", "A")}


@pytest.mark.parametrize("items", [
    dict(primaryKey=dict(columns=["missing"])), dict(primaryKey=dict(columns=["id", "id"])), dict(primaryKey=dict(columns=["empty"])),
    dict(primaryKey=dict(columns=["list"])), dict(primaryKey=dict(columns=["real"])), dict(primaryKey=dict(columns=["flag"])),
    dict(primaryKey=dict(columns=["letter"])), dict(primaryKey=dict(columns=[])), dict(rowMode="single", **KEY),
    dict(secondaryKeys=[dict(name="a", columns=["id"]), dict(name="A", columns=["id"])]),
    dict(constants=dict(name="text", value="id"), **KEY),
    dict(constants=dict(name="missing", value="id"), **KEY),
    dict(constants=dict(name="id", value="id"), **KEY)])
def test_wrong_keys_and_constants(empty, items):
    columns = ID | dict(empty=dict(type="int", nullable=True), list=dict(type="int", length=2), real=dict(type="float"),
                        flag=dict(type="bool"), letter=dict(type="char"), text=dict(type="string"))
    empty.put(A=table(columns, **items))
    errors, _ = empty.check()
    assert errors and {(e[0], e[1]) for e in errors} == {("INVALID_DEFINITION", "A")}


def test_flags_and_letters_can_be_a_part_of_a_key(empty):
    empty.put(A=table(ID | dict(flag=dict(type="bool"), letter=dict(type="char")), [dict(id=1, flag=True, letter="a")],
                      primaryKey=dict(columns=["id", "flag", "letter"])))
    assert empty.check(export=True) == ([], [])


def test_duplicate_columns(empty):
    data = table(dict(a=dict(type="int", nullable=True)))
    data["columns"].append(dict(data["columns"][0], name="A"))
    empty.put(T=data)
    assert empty.check()[0] == [("INVALID_DEFINITION", "T", None, None)]


def test_error_in_a_referenced_table(empty):
    broken = copy.deepcopy(CATEGORY)
    broken["rows"][0]["id"] = "x"
    empty.put(ItemCategory=broken, A=table(dict(k=to("ItemCategory")), [dict(k=1)]), B=table(dict(k=to("Bad"))))
    empty.write("Tables/Bad.json", b"{")
    assert empty.check("A")[0] == [("INVALID_DEFINITION", "A", None, None)]
    assert sorted(e[:2] for e in empty.check()[0]) == [("INVALID_DEFINITION", "B"), ("INVALID_JSON", "Bad"), ("INVALID_VALUE", "ItemCategory")]
