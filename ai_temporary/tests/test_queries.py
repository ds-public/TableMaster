"""読み取りのコマンド。"""

import json

from jsonschema import Draft202012Validator
import pytest

from conftest import ITEM, SETTINGS, table
from table_master.adapters import json_io

VALIDATOR = Draft202012Validator(json_io.schema("CommandResult"))


@pytest.fixture
def run(sandbox):
    def call(*args):
        result = sandbox.run(*args)
        VALIDATOR.validate(json.loads(json.dumps(result)))
        return result
    return call


def rows(result):
    assert result["success"], result["errors"]
    return [r["row"] for r in result["data"]["rows"]]


def test_list(run, sandbox):
    sandbox.write("Tables/Bad.json", b"{")
    result = run("list")
    tables = {t["id"]: t for t in result["data"]["tables"]}
    assert tables["Item"] == dict(id="Item", name="アイテム", memo="道具と装備の基本情報", file="Tables/Item.json", kind="readOnly", rowMode="multiple", target="shared", rowCount=3, enabledCount=2)
    assert tables["Bad"]["broken"] and result["warnings"][0]["code"] == "INVALID_JSON" and result["success"]


def test_info(run):
    data = run("info", "Item")["data"]
    assert data["referencesTo"] == ["ItemCategory", "Item"] and data["referencedBy"] == ["InventoryItem", "Item", "Storage"]
    types = {c["name"]: (c["resolvedType"], c["outputs"]) for c in data["columns"]}
    assert types["category"] == ("int", ["client", "server"]) and types["name"][1] == ["client"] and types["memo"][1] == []
    assert data["revision"].startswith("sha256:")


def test_project_revision_changes_with_any_table(run, sandbox):
    before = run("list")["data"]["revision"]
    assert run("list")["data"]["revision"] == before
    sandbox.write("Demo.tm.json", dict(SETTINGS, description="変更後"))
    assert run("list")["data"]["revision"] != before


def test_get_and_resolve(run):
    assert rows(run("get", "Item")) == [1, 2, 3]
    assert rows(run("get", "Item", "--key", "100102", "--key", "100101")) == [2, 1]
    assert rows(run("get", "Item", "--rows", "2-3,1")) == [2, 3, 1]
    data = run("get", "Item", "--rows", "2", "--columns", "material_ids,category,price_sell", "--resolve")["data"]["rows"][0]
    assert data == dict(row=2, enabled=True, values=dict(material_ids=[100101, None, None], category=1),
                        resolved=dict(material_ids=[100101, None, None], category=1, price_sell=None),
                        display=dict(material_ids=["薬草", None, None], category="道具"))
    assert run("get", "InventoryItem", "--resolve")["data"]["rows"][0]["resolved"] == dict(item_id=100101, count=1)
    page = run("get", "Item", "--limit", "1", "--offset", "1")["data"]
    assert (page["total"], page["matched"], [r["row"] for r in page["rows"]]) == (3, 3, [2])


@pytest.mark.parametrize("text, found", [
    ("price_buy >= 50", [2]), ("price_buy<50", [1]), ("price_buy = null", [3]), ("price_buy != 10", [2, 3]), ("price_buy != null", [1, 2]),
    ("name contains 鱗粉", [2]), ('name = "薬草"', [1]), ("name = 薬草", [1]), ("material_ids = 100101", [2]), ("material_ids[1] = 100101", []),
    ("material_ids[1] = null", [1, 2, 3]), ("#disabled = true", [3]), ("#disabled != true", [1, 2]), ("memo = 調整のため保留", [3])])
def test_where(run, text, found):
    assert rows(run("get", "Item", "--where", text)) == found


def test_conditions_are_combined(run):
    assert rows(run("get", "Item", "--where", "category = 1", "--where", "price_buy > 10")) == [2]


@pytest.mark.parametrize("args, code", [
    (["--where", "missing = 1"], "UNKNOWN_COLUMN"), (["--where", "price_buy"], "INVALID_ARGUMENT"), (["--where", "price_buy = x"], "INVALID_ARGUMENT"),
    (["--where", "price_buy ="], "INVALID_ARGUMENT"), (["--where", "price_buy < null"], "INVALID_ARGUMENT"),
    (["--where", "price_buy contains 1"], "INVALID_ARGUMENT"), (["--where", "material_ids[3] = 1"], "INVALID_ARGUMENT"),
    (["--where", "id[0] = 1"], "INVALID_ARGUMENT"), (["--where", "#disabled = 1"], "INVALID_ARGUMENT"),
    (["--key", "1"], "UNKNOWN_KEY"), (["--key", "x"], "INVALID_ARGUMENT"), (["--rows", "4"], "INVALID_ARGUMENT"), (["--rows", "2-1"], "INVALID_ARGUMENT"),
    (["--rows", "0"], "INVALID_ARGUMENT"), (["--rows", "1", "--key", "100101"], "INVALID_ARGUMENT"), (["--columns", "id,x"], "UNKNOWN_COLUMN"),
    (["--limit", "0"], "INVALID_ARGUMENT")])
def test_wrong_selection(run, args, code):
    result = run("get", "Item", *args)
    assert result["errors"][0]["code"] == code and result["data"] is None


def test_composite_and_missing_keys(run, sandbox):
    columns = dict(a=dict(type="int"), b=dict(type="string"))
    sandbox.put(Pair=table(columns, [dict(a=1, b="x"), dict(a=1, b="y")], primaryKey=dict(columns=["a", "b"])),
                Loose=table(columns, [dict(a=1, b="x")], primaryKey=dict(columns=["a"], unique=False)))
    assert rows(run("get", "Pair", "--key", "1,y")) == [2]
    assert run("get", "Pair", "--key", "1")["exitCode"] == run("get", "Loose", "--key", "1")["exitCode"] == 2


def test_refs(run):
    data = run("refs", "Item")["data"]["references"]
    assert data == [dict(table=t, column=c, to="id") for t, c in (("InventoryItem", "item_id"), ("Item", "material_ids"), ("Storage", "item_id"))]
    data = run("refs", "Item", "--key", "100101")["data"]["references"]
    assert [(r["table"], r["count"], r["rows"][0]) for r in data] == [
        ("InventoryItem", 1, dict(row=1, enabled=True, key=[100101])), ("Item", 1, dict(row=2, enabled=True, key=[100102]))]
    assert run("refs", "Item", "--key", "100102")["data"]["references"] == []


def test_unknown_table(run):
    for command in ("info", "get", "refs", "validate"):
        result = run(command, "Missing")
        assert (result["exitCode"], result["errors"][0]["code"]) == (3, "UNKNOWN_TABLE")


def test_validate_response(run, sandbox):
    assert run("validate", "--export")["data"] == dict(target=None, basis="export", errorCount=0, warningCount=0)
    broken = dict(ITEM, rows=[dict(id=n, name="a", category=n) for n in range(3, 1503)])
    sandbox.put(Item=broken)
    result = run("validate", "Item")
    assert result["success"] and len(result["warnings"]) == 1000 and result["data"]["warningCount"] == 1500
    assert result["warnings"][0] == dict(code="BROKEN_REFERENCE", message="ItemCategory の id に 3 はありません。", table="Item", row=1, key=[3],
                                         column="category", value=3)
    assert run("validate", "Item", "--export")["exitCode"] == run("validate", "Item", "--strict")["exitCode"] == 3
    # 指定したテーブルだけを調べる
    assert run("validate", "ItemCategory", "--export")["success"]


@pytest.mark.parametrize("kind", json_io.KINDS)
def test_schema(run, kind):
    from table_master.cli import execute
    assert execute(["schema", kind])["data"]["schema"]["title"] == kind


def test_project_is_searched_upward(sandbox, monkeypatch, tmp_path):
    from table_master.cli import execute
    monkeypatch.chdir(sandbox.root / "Tables" / "Enums")
    assert execute(["list"])["data"]["project"] == "Demo"
    monkeypatch.setenv("TABLEMASTER_PROJECT", str(tmp_path))
    assert execute(["list"])["exitCode"] == 2
    assert sandbox.run("list")["success"]
