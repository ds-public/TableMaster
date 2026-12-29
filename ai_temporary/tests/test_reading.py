"""読み込み、正式な書式、読み込む範囲。"""

import copy
import json
import random

import pytest

from conftest import CATEGORY, ITEM, MONEY, SETTINGS, table
from table_master.adapters import json_io, project as files
from table_master.core import records
from table_master.core.problem import Problem, Problems


def meaning(data):
    """省略された項目と空欄を補った、比べるための内容。"""
    data = json_io.filled("Table", data)
    data["rows"] = [{k: v for k, v in row.items() if v is not None} for row in data["rows"]]
    return data


def written(project, name):
    project.load(name)
    return records.write(project.catalog.tables[name])


def test_examples_keep_their_meaning_and_become_stable(sandbox):
    project = sandbox.project()
    assert set(project.catalog.tables) == {"Item", "ItemCategory", "InitialMoney", "InventoryItem", "Storage"}
    first = {}
    for name, item in project.catalog.tables.items():
        first[item.file] = written(project, name)
        assert meaning(json.loads(first[item.file])) == meaning(json.loads((sandbox.root / item.file).read_bytes()))
    for file, data in first.items():
        sandbox.write(file, data)
    again = sandbox.project()
    assert {t.file: written(again, name) for name, t in again.catalog.tables.items()} == first


def test_written_form_is_the_documented_one(empty):
    """文書の例の書き方が、そのまま正式な書式になっている。"""
    from conftest import TEXT
    empty.put(Item=ITEM, ItemCategory=CATEGORY, Money=MONEY)
    project = empty.project()
    for name in ("Item", "ItemCategory", "Money"):
        text = written(project, name).decode()
        assert text in TEXT, text


def test_values_are_normalized(empty):
    empty.put(A=table(dict(f=dict(type="float", range=[0, 2], default=1), s=dict(type="string", nullable=True), a=dict(type="byte", length=2, nullable=True)),
                      [{"a": [None, None], "s": "", "#disabled": False, "f": 2}, {"s": None, "f": 0.1}], target="shared", secondaryKeys=[]))
    text = written(empty.project(), "A").decode()
    assert '"range": [ 0.0, 2.0 ], "default": 1.0' in text and "target" not in text and "secondaryKeys" not in text
    assert text.endswith('\t"rows": [\n\t\t{ "f": 2.0, "s": "" },\n\t\t{ "f": 0.1 }\n\t]\n}\n')


@pytest.mark.parametrize("change, code", [
    (b'{"type": "Table",', "INVALID_JSON"),
    (b"\xef\xbb\xbf{}", "INVALID_JSON"),
    (b"\xff", "INVALID_JSON"),
    (b'{"type": "Table", "type": "Table"}', "INVALID_JSON"),
    (b'{"type": "Table", "a": NaN}', "INVALID_JSON"),
    (b'{"type": "Table", "displayName": "\\ud800"}', "INVALID_JSON"),
    (b'{"type": "Other"}', "INVALID_DEFINITION"),
    (b"[]", "INVALID_DEFINITION"),
    (b'{"type": "Table", "formatVersion": 2}', "UNSUPPORTED_VERSION"),
    (b'{"type": "Table", "formatVersion": 1, "rows": [], "extra": 1}', "INVALID_DEFINITION"),
])
def test_broken_file(empty, change, code):
    empty.write("Tables/Bad.json", change)
    empty.put(Good=table(dict(a=dict(type="int"))))
    project = empty.project()
    with pytest.raises(Problems) as caught:
        project.load("Bad")
    assert caught.value.items[0].code == code
    assert caught.value.items[0].place["file"] == "Tables/Bad.json" and caught.value.items[0].place["table"] == "Bad"
    project.load("Good")
    assert (code, "Bad", None, None) in empty.check()[0]


@pytest.mark.parametrize("row, column", [
    (dict(a="x"), "a"), (dict(a=2**31), "a"), (dict(a=1.5), "a"), (dict(b=1), "b"), (dict(c=1), "c"), (dict(c=[1]), "c"),
    (dict(c=[1, "x"]), "c"), ({"#disabled": 1}, "#disabled"), (1, None)])
def test_wrong_values_are_errors_even_for_saving(empty, row, column):
    empty.put(A=table(dict(a=dict(type="int", nullable=True), c=dict(type="int", length=2, nullable=True)), [{}, row]))
    assert empty.check()[0] == empty.check(export=True)[0] == [("INVALID_VALUE", "A", column, 2)]


def test_opening_reads_only_definitions(sandbox, monkeypatch):
    """関係のないテーブルのレコードを読まない。"""
    rows = [dict(ITEM["rows"][0], id=n) for n in range(5000)]
    big = table({c["name"]: {k: v for k, v in c.items() if k != "name"} for c in copy.deepcopy(ITEM["columns"])}, rows, primaryKey=dict(columns=["id"]))
    empty = table(dict(id=dict(type="long")), primaryKey=dict(columns=["id"]))
    # 参照先を自分自身の名前に合わせる
    big["columns"][5]["reference"]["table"] = "Unrelated"
    sandbox.put(Unrelated=big, Empty=empty)
    project = sandbox.project()
    sandbox.write("Tables/Unrelated.json", written(project, "Unrelated"))
    size = (sandbox.root / "Tables/Unrelated.json").stat().st_size
    assert size > files.CHUNK * 4
    assert len(files.read_head(sandbox.root / "Tables/Unrelated.json", "")) < files.CHUNK
    opened = []
    real = files.read_bytes
    monkeypatch.setattr(files, "read_bytes", lambda path, file: opened.append(file) or real(path, file))
    data = sandbox.run("get", "Item", "--resolve")
    assert data["success"] and opened == ["Demo.tm.json", "Tables/Item.json", "Tables/Enums/ItemCategory.json"]
    opened.clear()
    assert sandbox.run("get", "InventoryItem", "--resolve")["success"]
    assert opened == ["Demo.tm.json", "Tables/InventoryItem.json", "Tables/Item.json"]
    opened.clear()
    sandbox.run("validate", "Item")
    assert opened == ["Demo.tm.json", "Tables/Item.json", "Tables/Enums/ItemCategory.json"]


def test_head_is_found_across_chunks(tmp_path, monkeypatch):
    raw = b'{\n\t"type": "Table",\n\t"note": "\\n\\t\\"rows\\": [",\n\t"rows": [\n\t\t{ "a": 1 }\n\t]\n}\n'
    path = tmp_path / "a.json"
    path.write_bytes(raw)
    for size in range(1, len(raw) + 1):
        monkeypatch.setattr(files, "CHUNK", size)
        head = files.read_head(path, "")
        assert json.loads(head)["rows"] == [] and json.loads(head)["note"] == '\n\t"rows": ['
    # 書式が違えば、全体を読む
    path.write_bytes(b'{"rows": [1], "a": {\n\t"rows": [1]}}')
    assert files.read_head(path, "") == path.read_bytes()


@pytest.mark.parametrize("last", [dict(displayName="x"), dict(secondaryKeys=[dict(name="k", columns=["a"])])])
def test_rows_must_be_the_last_item(empty, last):
    empty.put(T=table(dict(a=dict(type="int"))) | last)
    text = (empty.root / "Tables/T.json").read_bytes()
    empty.write("Tables/T.json", text + b"\n")
    assert empty.check()[0] == [("INVALID_DEFINITION", "T", None, None)]


def test_change_while_reading_is_found(sandbox):
    project = sandbox.project()
    sandbox.write("Tables/Enums/ItemCategory.json", dict(CATEGORY, displayName="変更後"))
    with pytest.raises(Problem) as caught:
        project.load("ItemCategory")
    assert caught.value.code == "EXTERNAL_MODIFICATION"


def test_names_and_unexpected_files(empty):
    good = table(dict(a=dict(type="int", nullable=True)))
    empty.put(Item=good)
    empty.write("Tables/Sub/item.json", good)
    empty.write("Tables/1st.json", good)
    empty.write("Tables/readme.md", b"")
    empty.write("Tables/.hidden", b"")
    errors, warnings = empty.check()
    assert sorted(errors) == [("INVALID_DEFINITION", "1st", None, None), ("INVALID_DEFINITION", "item", None, None)]
    assert warnings == [("UNEXPECTED_FILE", None, None, None)]


@pytest.mark.parametrize("settings", [
    dict(SETTINGS, export=dict(client="C:/Out")), dict(SETTINGS, export=dict(client="/Out")), dict(SETTINGS, export=dict(client="a\\b")),
    dict(SETTINGS, export=dict(client="Out", server="x/../out")), dict(SETTINGS, displayName=""), {k: v for k, v in SETTINGS.items() if k != "displayName"}])
def test_wrong_settings(empty, settings):
    empty.write("Demo.tm.json", settings)
    result = empty.run("list")
    assert result["exitCode"] == 3 and result["errors"][0]["code"] == "INVALID_DEFINITION"


def test_two_project_files(empty):
    empty.write("Other.tm.json", SETTINGS)
    assert empty.run("list")["errors"][0]["code"] == "INVALID_DEFINITION"


def test_quick_reading_agrees_with_the_full_reading(empty, monkeypatch):
    """まとめて確かめる読み込みと、1 件ずつの読み込みの、結果と診断が一致する。"""
    pick = random.Random(5)
    samples = dict(b=([True, False], [1]), i=([0, 255], [256, -1, 1.0, True]), d=([0.5, -1e300], [1, 10 ** 400]), f=([0.5, -1e30], [1e39, 2]),
                   s=(["", "日本", "😀"], ["\ud83d", 5]), c=(["a", "あ"], ["ab", ""]), l=([[1, None], [2, 3]], [[1], [None, None], 4, [1, 2.0]]))
    columns = dict(b=dict(type="bool"), i=dict(type="byte"), d=dict(type="double"), f=dict(type="float"), s=dict(type="string"), l=dict(type="short", length=2))
    quick = records._quick
    seen = {True: 0, False: 0}
    for number in range(400):
        used = columns | (dict(c=dict(type="char")) if number % 4 == 0 else {})
        empty.put(T=table(used))
        items = []
        for _ in range(pick.randint(0, 5)):
            item = {n: pick.choice(samples[n][pick.random() < .02]) for n in used if pick.random() < .9}
            item |= {k: v for k, v, chance in (("#disabled", True, .1), ("#disabled", False, .02), ("s", None, .02), ("x", 1, .01)) if pick.random() < chance}
            names = list(item)
            if pick.random() < .3:
                pick.shuffle(names)
            items.append({n: item[n] for n in names})
        each = empty.project().catalog.tables["T"]

        def read():
            problems = []
            rows = records.read(each, copy.deepcopy(items), problems.append)
            return [list(row.items()) for row in rows], [p.diagnostic() for p in problems]
        first = read()
        seen[quick(each, items) is not None] += 1
        with monkeypatch.context() as patch:
            patch.setattr(records, "_quick", lambda *_: None)
            assert repr(first) == repr(read())
    assert min(seen.values()) > 50
