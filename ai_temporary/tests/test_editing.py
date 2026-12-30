"""操作列と、書き込みのコマンド。"""

import io
import json
import sys

import pytest

from conftest import CATEGORY, ITEM, table
from table_master.cli import execute

KEY = dict(primaryKey=dict(columns=["id"]))
ID = dict(id=dict(type="int"))


def to(name, column="id", **items):
    return dict(reference=dict(table=name, column=column), **items)


def files(sandbox):
    return {p.relative_to(sandbox.root).as_posix(): p.read_bytes() for p in sandbox.root.rglob("*") if p.is_file() and ".TableMaster" not in p.parts}


def rows(sandbox, name):
    return json.loads(next(sandbox.root.rglob(f"Tables/**/{name}.json")).read_bytes())["rows"]


def ops(sandbox, *items, args=()):
    path = sandbox.root.parent / "Operations.json"
    path.write_text(json.dumps(dict(type="Operations", formatVersion=1, operations=items), ensure_ascii=False), "utf-8")
    return sandbox.run("apply", "--input", str(path), *args)


def put(sandbox, name, items, *args):
    path = sandbox.root.parent / "Rows.json"
    path.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    return sandbox.run("put", name, "--input", str(path), *args)


def good(result):
    assert result["success"], result["errors"]
    return result["data"]


def failed(result):
    assert not result["success"]
    return result["errors"][0]["code"]


def test_make_the_documented_example_from_an_empty_folder(tmp_path):
    root = tmp_path / "Sample"
    root.mkdir()
    run = lambda *args: execute([*args, "--project", str(root)])
    assert good(execute(["create-project", str(root), "--display-name", "見本"]))["createdFiles"] == ["Sample.tm.json"]
    for name, data in (("ItemCategory", CATEGORY), ("Item", dict(ITEM, rows=[]))):
        (tmp_path / "in.json").write_text(json.dumps(data), "utf-8")
        good(run("create", name, "--input", str(tmp_path / "in.json"), "--folder", "Enums" if name == "ItemCategory" else ""))
    (tmp_path / "in.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(ITEM["rows"]).encode())
    assert good(run("put", "Item", "--input", str(tmp_path / "in.json")))["changedRows"] == 3
    from conftest import TEXT
    for file in ("Enums/ItemCategory", "Item"):
        assert (root / f"Tables/{file}.json").read_text("utf-8") in TEXT
    assert run("validate", "--export")["data"]["errorCount"] == 0
    assert failed(execute(["create-project", str(root)])) == failed(execute(["create-project", str(tmp_path / "名前")])) == "INVALID_ARGUMENT"


def test_tables_that_refer_to_each_other_are_made_at_once(empty):
    a, b = table(ID | dict(b=to("B")), [dict(id=1, b=2)], **KEY), table(ID | dict(a=to("A")), [dict(id=2, a=1)], **KEY)
    assert failed(ops(empty, dict(op="CreateTable", table="A", data=a))) == "INVALID_DEFINITION"
    assert not files(empty).keys() - {"Demo.tm.json"}
    data = good(ops(empty, dict(op="CreateTable", table="A", data=a), dict(op="CreateTable", table="B", data=b), dict(op="PutRows", table="A", rows=[dict(id=3, b=2)])))
    assert data["createdFiles"] == ["Tables/A.json", "Tables/B.json"] and data["changedRows"] == 3


@pytest.mark.parametrize("name, items, code", [
    ("item", {}, "DUPLICATE_NAME"), ("1a", {}, "INVALID_VALUE"), ("Con", {}, "INVALID_DEFINITION"), ("New", dict(extra=1), "INVALID_DEFINITION"),
    ("New", dict(rows=[dict(id="x")]), "INVALID_VALUE")])
def test_wrong_table(sandbox, name, items, code):
    before = files(sandbox)
    assert failed(ops(sandbox, dict(op="CreateTable", table=name, data=table(ID) | items))) == code
    assert files(sandbox) == before


@pytest.mark.parametrize("folder", ["../x", "/x", "a//b", "a\\b", "C:/x", ".x", "a/", "a. "])
def test_wrong_folder(empty, folder):
    assert failed(ops(empty, dict(op="CreateTable", table="A", data=table(ID), folder=folder))) == "INVALID_VALUE"


def test_upsert_changes_only_written_items(sandbox):
    data = good(put(sandbox, "Item", [{"id": 100102, "price_buy": 60, "material_ids": [None, 100101, None]}, {"id": 1, "name": "新", "category": 0},
                                      {"id": 100101, "price_buy": None}, {"id": 100103, "#disabled": False}]))
    assert data["changedRows"] == 4 and data["modifiedFiles"] == ["Tables/Item.json"]
    found = {r["id"]: r for r in rows(sandbox, "Item")}
    assert list(found) == [100101, 100102, 100103, 1]
    assert found[100102] == dict(id=100102, name="回復鱗粉", category=1, price_buy=60, material_ids=[None, 100101, None])
    assert "price_buy" not in found[100101] and "#disabled" not in found[100103]


def test_nothing_is_written_when_nothing_changes(sandbox):
    before = files(sandbox)
    data = good(put(sandbox, "Item", [dict(id=100101, name="薬草")]))
    assert (data["committed"], data["changed"], data["changedRows"]) == (False, False, 0) and files(sandbox) == before
    assert good(sandbox.run("history"))["generations"] == []


def test_insert_and_replace(sandbox):
    assert failed(put(sandbox, "Item", [dict(id=100101)], "--mode", "insert")) == "DUPLICATE_KEY"
    good(ops(sandbox, dict(op="PutRows", table="Item", mode="insert", before=2, rows=[dict(id=5, name="a", category=0), dict(id=6, name="b", category=0)])))
    assert [r["id"] for r in rows(sandbox, "Item")] == [100101, 5, 6, 100102, 100103]
    new = [dict(id=100101, name="x", category=0)]
    assert failed(put(sandbox, "Item", new, "--mode", "replace")) == "CONFIRMATION_REQUIRED"
    assert len(rows(sandbox, "Item")) == 5
    good(put(sandbox, "Item", new, "--mode", "replace", "--confirm"))
    assert rows(sandbox, "Item") == new


@pytest.mark.parametrize("mode", ["upsert", "insert", "replace"])
def test_same_key_twice_in_the_input(sandbox, mode):
    assert failed(put(sandbox, "Item", [dict(id=7), dict(id=7)], "--mode", mode, "--confirm")) == "DUPLICATE_KEY"


def test_put_without_a_unique_key(empty):
    empty.put(T=table(ID, [dict(id=1)]))
    assert failed(put(empty, "T", [dict(id=1)])) == "INVALID_VALUE"
    good(put(empty, "T", [dict(id=1)], "--mode", "insert"))
    assert rows(empty, "T") == [dict(id=1), dict(id=1)]


def test_missing_key(sandbox):
    assert failed(put(sandbox, "Item", [dict(name="x")])) == "INVALID_VALUE"


def test_constant_values_are_assigned_once(sandbox):
    good(put(sandbox, "ItemCategory", [{"id": 9, "name": "Old", "#disabled": True}, dict(name="A"), dict(name="B", display_name="び")]))
    assert [(r["id"], r["name"]) for r in rows(sandbox, "ItemCategory")][3:] == [(9, "Old"), (10, "A"), (11, "B")]
    assert list(rows(sandbox, "ItemCategory")[-1]) == ["id", "name", "display_name"]
    good(ops(sandbox, dict(op="CreateTable", table="E", data=dict(CATEGORY, name="別の種別", rows=[dict(name="X"), dict(name="Y")]))))
    assert [r["id"] for r in rows(sandbox, "E")] == [0, 1]


def test_set(sandbox):
    good(sandbox.run("set", "Item", "--key", "100102", "price_buy=20", "name=上 薬草=1", "memo=", "price_sell=-5",
                     "material_ids[2]=100102", "material_ids[0]="))
    assert rows(sandbox, "Item")[1] == dict(id=100102, name="上 薬草=1", category=1, price_buy=20, price_sell=-5, material_ids=[None, None, 100102])
    good(sandbox.run("set", "Item", "--where", "price_buy < 100", "material_ids=[100101, null, null]", 'memo=""'))
    assert [r.get("memo") for r in rows(sandbox, "Item")] == ["", "", "調整のため保留"]


@pytest.mark.parametrize("args, code", [
    (["price_buy=1"], "INVALID_ARGUMENT"), (["--rows", "1", "price_buy=1"], "INVALID_ARGUMENT"), (["--key", "100101", "price_buy"], "INVALID_ARGUMENT"),
    (["--key", "100101", "price_buy=x"], "INVALID_ARGUMENT"), (["--key", "100101", "missing=1"], "UNKNOWN_COLUMN"),
    (["--key", "1", "price_buy=1"], "UNKNOWN_KEY"), (["--key", "100101", "material_ids=1"], "INVALID_VALUE"), (["--key", "100101", "material_ids=x"], "INVALID_ARGUMENT"),
    (["--key", "100101", "material_ids[3]=1"], "INVALID_VALUE"), (["--key", "100101", "material_ids[0]=1", "material_ids="], "INVALID_VALUE"),
    (["--rows", "1", "--expect-revision", "sha256:0", "price_buy=1"], "EXTERNAL_MODIFICATION")])
def test_wrong_set(sandbox, args, code):
    before = files(sandbox)
    assert failed(sandbox.run("set", "Item", *args)) == code and files(sandbox) == before


def test_rows_with_the_expected_revision(sandbox):
    revision = good(sandbox.run("info", "Item"))["revision"]
    data = good(sandbox.run("set", "Item", "--rows", "1", "--expect-revision", revision, "price_buy=11"))
    assert data["revision"] == good(sandbox.run("info", "Item"))["revision"] != revision


def test_changed_key_is_followed(sandbox):
    """参照元のテーブル、自分自身、定義を共有するテーブルのすべてが変わる。"""
    sandbox.put(Storage=dict(type="Table", formatVersion=1, definition="InventoryItem", rows=[dict(item_id=100101)]))
    args = ("set", "Item", "--key", "100101", "id=5")
    before = files(sandbox)
    result = sandbox.run(*args)
    assert failed(result) == "CONFIRMATION_REQUIRED" and result["errors"][0]["value"] == 3 and files(sandbox) == before
    preview = sandbox.run(*args, "--dry-run")
    assert preview["warnings"][0]["code"] == "CONFIRMATION_REQUIRED" and files(sandbox) == before
    data = good(sandbox.run(*args, "--confirm"))
    assert data["modifiedFiles"] == ["Tables/InventoryItem.json", "Tables/Item.json", "Tables/Storage.json"] and data["changedRows"] == 4
    assert rows(sandbox, "Storage") == rows(sandbox, "InventoryItem") == [dict(item_id=5)]
    assert rows(sandbox, "Item")[1]["material_ids"] == [5, None, None]
    assert sandbox.check(export=True) == ([], [])
    good(sandbox.run("undo"))
    assert files(sandbox).keys() == before.keys() and rows(sandbox, "InventoryItem") == [dict(item_id=100101)]


def test_changed_key_is_followed_through_a_chain(empty):
    empty.put(A=table(ID, [dict(id=1), dict(id=2)], **KEY), B=table(dict(id=to("A")), [dict(id=1), dict(id=2)], **KEY),
              C=table(dict(b=to("B", length=2)), [dict(b=[1, 2])]))
    good(empty.run("set", "A", "--key", "1", "id=9", "--confirm"))
    assert rows(empty, "B") == [dict(id=9), dict(id=2)] and rows(empty, "C") == [dict(b=[9, 2])]


def test_swapped_and_duplicated_values(empty):
    columns = ID | dict(code=dict(type="string"))
    unique = dict(secondaryKeys=[dict(name="code", columns=["code"], unique=True)])
    empty.put(A=table(columns, [dict(id=1, code="x"), dict(id=2, code="y"), dict(id=3, code="z"), dict(id=4, code="z")], **KEY, **unique),
              B=table(dict(c=to("A", "code")), [dict(c="x"), dict(c="y"), dict(c="z")]))
    good(put(empty, "A", [dict(id=1, code="y"), dict(id=2, code="x"), dict(id=3, code="w")], "--confirm"))
    # 入れ替えは追い、同じ値がほかのレコードに残る場合は変えない
    assert rows(empty, "B") == [dict(c="y"), dict(c="x"), dict(c="z")]


def test_explicit_references_are_not_changed_twice(empty):
    columns = ID | dict(code=dict(type="string"), next=to("A", "code", nullable=True))
    empty.put(A=table(columns, [dict(id=1, code="x"), dict(id=2, code="y", next="x")], **KEY, secondaryKeys=[dict(name="c", columns=["code"], unique=True)]))
    good(put(empty, "A", [dict(id=1, code="y"), dict(id=2, code="x", next="y")], "--confirm"))
    assert rows(empty, "A") == [dict(id=1, code="y"), dict(id=2, code="x", next="y")]


def test_disabling_a_referenced_record_needs_confirmation(sandbox):
    assert failed(put(sandbox, "Item", [{"id": 100101, "#disabled": True}])) == "CONFIRMATION_REQUIRED"
    result = put(sandbox, "Item", [{"id": 100101, "#disabled": True}], "--confirm")
    good(result)
    assert sorted((w["code"], w["table"]) for w in result["warnings"]) == [("BROKEN_REFERENCE", "InventoryItem"), ("BROKEN_REFERENCE", "Item")]


def test_failure_in_the_middle_changes_nothing(sandbox):
    before = files(sandbox)
    result = ops(sandbox, dict(op="SetCells", table="Item", keys=[[100101]], values=dict(price_buy=1)),
                 dict(op="CreateTable", table="New", data=table(ID)), dict(op="SetCells", table="Item", keys=[[1]], values=dict(price_buy=1)))
    assert failed(result) == "UNKNOWN_KEY" and result["errors"][0]["operation"] == 2 and files(sandbox) == before


@pytest.mark.parametrize("item", [
    dict(op="Bogus"), dict(op="SetCells", table="Item"), dict(op="SetCells", table="Item", values=dict(id=1)), dict(op="PutRows", table="Item", rows=[], mode="x"),
    dict(op="SetCells", table="Item", values=dict(price_buy=1), keys=[["x"]]), dict(op="SetCells", table="Item", values=dict(price_buy=1), rows=[9]),
    dict(op="SetCells", table="Item", values=dict(price_buy=1), rows=[1], keys=[[1]]), dict(op="PutRows", table="Item", rows=[], before=9),
    dict(op="PutRows", table="Item", rows=[dict(x=1)]), dict(op="PutRows", table="Item", rows=[], extra=1)])
def test_wrong_operations(sandbox, item):
    before = files(sandbox)
    result = ops(sandbox, dict(op="PutRows", table="Item", rows=[]), item)
    assert failed(result) == "INVALID_VALUE" and result["errors"][0]["operation"] == 1 and files(sandbox) == before


def test_warnings_strict_and_dry_run(sandbox):
    before, bad = files(sandbox), [dict(id=100101, category=99)]
    assert failed(put(sandbox, "Item", bad, "--strict")) == "STRICT_WARNING"
    preview = put(sandbox, "Item", bad, "--dry-run")
    assert files(sandbox) == before and not good(preview)["committed"] and preview["data"]["changed"]
    result = put(sandbox, "Item", bad)
    assert good(result)["revision"] == preview["data"]["revision"] and [w["code"] for w in result["warnings"]] == ["BROKEN_REFERENCE"]


def test_unrelated_broken_table_does_not_stop_saving(sandbox):
    sandbox.write("Tables/Bad.json", b"{")
    good(sandbox.run("set", "ItemCategory", "--key", "1", "display_name=道具類"))


def test_undo_redo_and_history(sandbox):
    states = [files(sandbox)]
    good(sandbox.run("set", "Item", "--key", "100101", "price_buy=1", "--message", "値下げ"))
    states.append(files(sandbox))
    good(ops(sandbox, dict(op="CreateTable", table="New", data=table(ID), folder="Sub")))
    states.append(files(sandbox))
    good(sandbox.run("set-project", "--compress", "off", "--description", "説明"))
    states.append(files(sandbox))
    data = good(sandbox.run("history"))
    assert [g["command"] for g in data["generations"]] == ["set-project", "apply", "set"] and data["generations"][2]["message"] == "値下げ"
    assert good(sandbox.run("undo", "--dry-run"))["modifiedFiles"] == ["Demo.tm.json"] and files(sandbox) == states[3]
    for number in (2, 1, 0):
        data = good(sandbox.run("undo"))
        assert files(sandbox) == states[number] and data["revision"] == good(sandbox.run("list"))["revision"]
    assert not (sandbox.root / "Tables/Sub").exists()
    assert failed(sandbox.run("undo")) == "NO_HISTORY"
    for number in (1, 2, 3):
        good(sandbox.run("redo"))
        assert files(sandbox) == states[number]
    good(sandbox.run("undo"))
    good(sandbox.run("set", "Item", "--key", "100101", "price_buy=2"))
    assert failed(sandbox.run("redo")) == "NO_HISTORY" and good(sandbox.run("history"))["undoCount"] == 3
    # 保存の後に変えられたファイルは、上書きしない
    path = sandbox.root / "Tables/Item.json"
    path.write_bytes(path.read_bytes() + b"\n")
    assert failed(sandbox.run("undo")) == "EXTERNAL_MODIFICATION"


def test_history_limits(sandbox, monkeypatch):
    from table_master.adapters import history, settings
    monkeypatch.setitem(settings.NUMBERS, "historyGenerations", (2, 1, 1000))
    for price in (1, 2, 3):
        good(sandbox.run("set", "Item", "--key", "100101", f"price_buy={price}"))
    assert good(sandbox.run("history"))["undoCount"] == 2
    assert len([p for p in (sandbox.root / history.FOLDER).iterdir() if p.is_dir()]) == 2
    monkeypatch.setattr(history, "capacity", lambda: 10)
    result = sandbox.run("set", "Item", "--key", "100101", "price_buy=4")
    assert good(result)["committed"] and result["warnings"][-1]["code"] == "HISTORY_NOT_KEPT"
    assert good(sandbox.run("history"))["generations"] == []


def test_set_project(sandbox):
    good(sandbox.run("set-project", "--display-name", "新", "--client-output", "../Game"))
    assert json.loads((sandbox.root / "Demo.tm.json").read_bytes()) == dict(
        type="TableProject", formatVersion=1, displayName="新", description="道具と装備の見本", export=dict(client="../Game"))
    good(sandbox.run("set-project", "--description", ""))
    assert "description" not in json.loads((sandbox.root / "Demo.tm.json").read_bytes())
    assert failed(sandbox.run("set-project", "--client-output", "C:/x")) == "INVALID_VALUE"
    assert failed(sandbox.run("set-project", "--client-output", "Output/Server")) == "INVALID_DEFINITION"
    assert failed(sandbox.run("set-project")) == "INVALID_ARGUMENT"


def test_standard_input(sandbox, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps([dict(id=100101, price_buy=3)]).encode())))
    good(sandbox.run("put", "Item", "--input", "-"))
    assert rows(sandbox, "Item")[0]["price_buy"] == 3
    assert failed(sandbox.run("put", "Item", "--input", "missing.json")) == "READ_FAILED"
