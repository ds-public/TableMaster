"""ラベルの行と、キーが重なるレコード。形式と CLI。"""

import json

import pytest

from conftest import table
from test_editing import ID, KEY, files, ops as apply_, rows
from test_operations import csv


L, D = "#label", "#duplicate"


def ops(box, *items, args=()):
    done(apply_(box, *items, args=args))


def op(name, **items):
    return dict(op=name, table="T") | items



@pytest.fixture
def box(empty):
    empty.put(T=table(ID | dict(a=dict(type="int", nullable=True)), [
        {L: "道具"}, dict(id=3), dict(id=1), {L: "装備"}, {"#disabled": True, "id": 5}, dict(id=4, a=9)], **KEY),
        R=table(dict(t=dict(reference=dict(table="T", column="id"))), [dict(t=3), dict(t=1)]))
    return empty


def done(result):
    assert result["success"], result
    return result


def ids(box):
    return [row.get(L, row.get("id")) for row in rows(box, "T")]


def test_label_is_not_a_record(box):
    assert box.check(export=True) == ([], [])
    listed = {t["id"]: t for t in done(box.run("list"))["data"]["tables"]}["T"]
    assert (listed["rowCount"], listed["enabledCount"]) == (4, 3)
    # 読み込まずに数えても同じ
    project = box.project()
    assert project.count(project.catalog.tables["T"]) == 3
    found = done(box.run("get", "T"))["data"]
    assert found["rows"][0] == dict(row=1, label="道具") and found["rows"][1]["row"] == 2
    assert [r["row"] for r in done(box.run("get", "T", "--where", "a = null"))["data"]["rows"]] == [2, 3, 5]


def test_label_is_not_exported(box):
    before = done(box.run("export", "--json"))
    raw = [p.read_bytes() for p in (box.root / "Output").rglob("*") if p.is_file()]
    assert raw and not any("道具".encode() in data for data in raw)


def test_written_form(box):
    ops(box, op("SetCells", keys=[[4]], values=dict(a=1)), op("SetLabel", rows=[4], label='防"具'))
    text = (box.root / "Tables/T.json").read_text("utf-8")
    assert '\t\t{ "#label": "道具" },\n\t\t{ "id": 3 },' in text and '{ "#label": "防\\"具" }' in text
    assert '{ "#disabled": true, "id": 5 }' in text


@pytest.mark.parametrize("row", [{L: 1}, {L: "x", "id": 1}, {L: None}, {L: "x", "#disabled": True}, {D: 1, "id": 1}])
def test_wrong_label(box, row):
    box.put(T=table(ID, [row], **KEY))
    assert box.check()[0][0][0] == "INVALID_VALUE"


def test_label_commands(box):
    done(box.run("label", "T", "末尾"))
    assert ids(box)[-1] == "末尾"
    assert not box.run("label", "T", "x", "--rows", "1")["success"]
    mark = done(box.run("info", "T"))["data"]["revision"]
    done(box.run("label", "T", "先頭", "--before", "1", "--expect-revision", mark))
    mark = done(box.run("info", "T"))["data"]["revision"]
    done(box.run("label", "T", "どうぐ", "--rows", "2", "--expect-revision", mark))
    assert ids(box)[:3] == ["先頭", "どうぐ", 3]
    mark = done(box.run("info", "T"))["data"]["revision"]
    assert not box.run("label", "T", "x", "--rows", "3", "--expect-revision", mark)["success"]
    assert not box.run("set", "T", "--rows", "1", "id=9", "--expect-revision", mark)["success"]


def test_sort_within_labels(box):
    ops(box, op("SortRows", by=[dict(column="id")]))
    assert ids(box) == ["道具", 1, 3, "装備", 4, 5]


def test_csv_with_labels(box):
    done(csv(box, "T", "#label,id,a\n武器,,\n,10,1\n", "--mode", "insert"))
    assert ids(box)[-2:] == ["武器", 10]
    assert not csv(box, "T", "#label,id\n武器,11\n", "--mode", "insert")["success"]


def test_single_table_refuses_labels(box):
    box.put(S=table(ID, [dict(id=1)], rowMode="single"))
    before = files(box)
    assert not box.run("label", "S", "x")["success"] and files(box) == before


def test_convert_and_rename_keep_labels(box):
    ops(box, dict(op="SetColumn", table="T", name="a", values=dict(type="string")), dict(op="RenameColumn", table="T", name="a", to="b"))
    assert rows(box, "T")[0] == {L: "道具"} and rows(box, "T")[-1] == dict(id=4, b="9")


# ---- キーの重複


def copy(box, **options):
    return ops(box, op("PutRows", mode="insert", rows=[dict(id=3, a=7)], allowDuplicates=True, **options))


@pytest.mark.parametrize("before", [1, 4])
def test_copy_is_disabled_until_fixed(box, before):
    copy(box, before=before)
    number = before - 1
    assert rows(box, "T")[number] == {D: True, "id": 3, "a": 7}
    errors, warnings = box.check(export=True)
    assert not errors and [w[0] for w in warnings] == ["DUPLICATE_KEY"]
    # キーでの指定と参照は、元のレコードを指す
    found = done(box.run("get", "T", "--key", "3"))["data"]["rows"]
    assert [r["values"] for r in found] == [dict(id=3)]
    ops(box, op("SetCells", rows=[number + 1], values=dict(id=30)))
    assert rows(box, "T")[number] == dict(id=30, a=7) and box.check(export=True) == ([], [])
    assert [r["t"] for r in rows(box, "R")] == [3, 1]


def test_original_changes_or_disappears(box):
    copy(box)
    ops(box, op("SetCells", keys=[[3]], values=dict(id=33)), args=["--confirm"])
    # 参照は元のレコードに付いていき、写しは有効になる
    assert [r["t"] for r in rows(box, "R")] == [33, 1] and rows(box, "T")[-1] == dict(id=3, a=7)
    copy(box)
    ops(box, op("DeleteRows", rows=[7]), args=["--confirm"])
    assert rows(box, "T")[-1] == dict(id=3, a=7)


def test_edited_row_is_the_one_to_fix(box):
    ops(box, op("SetCells", rows=[3], values=dict(id=4)), args=["--confirm"])
    assert rows(box, "T")[2] == {D: True, "id": 4} and D not in rows(box, "T")[5]


def test_existing_duplicates_still_stop_the_export(box):
    box.put(T=table(ID, [dict(id=1), dict(id=1)], **KEY), R=table(ID, []))
    assert [e[0] for e in box.check(export=True)[0]] == ["DUPLICATE_KEY"]
    ops(box, op("PutRows", mode="insert", rows=[dict(id=2)]))
    assert [e[0] for e in box.check(export=True)[0]] == ["DUPLICATE_KEY"]


def test_stale_mark_is_reported_and_removed(box):
    box.put(T=table(ID, [{D: True, "id": 1}], **KEY), R=table(ID, []))
    assert [w[0] for w in box.check()[1]] == ["DUPLICATE_KEY"]
    ops(box, op("PutRows", mode="insert", rows=[dict(id=2)]))
    assert rows(box, "T")[0] == dict(id=1)


def test_only_insert_allows_duplicates(box):
    before = files(box)
    path = box.root.parent / "Rows.json"
    path.write_text(json.dumps([dict(id=3)]), "utf-8")
    assert not box.run("put", "T", "--input", str(path), "--mode", "insert")["success"]
    assert not box.run("put", "T", "--input", str(path), "--allow-duplicates")["success"] and files(box) == before
    done(box.run("put", "T", "--input", str(path), "--mode", "insert", "--allow-duplicates"))
    assert rows(box, "T")[-1] == {D: True, "id": 3}
