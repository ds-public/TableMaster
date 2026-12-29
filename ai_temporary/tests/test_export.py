"""エクスポート。書き出した内容を、別に作った読み込み処理で確かめる。"""

import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

from conftest import CATEGORY, EXAMPLES, ROOT, table
from reader import Reader
from table_master.application import exporting
from table_master.cli import execute
from table_master.core import binary, types
from test_editing import ID, KEY, failed, good, to

sys.path.insert(0, str(ROOT / "ai_temporary/tools"))
import make_format
import make_sample

DOCUMENT = (ROOT / "documents/05-BinaryFormat.md").read_text("utf-8")
SCHEMA, EXPECTED = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", DOCUMENT, re.S)]
NAMES = ("Schema.json", "Format.md", "Expected.json")


def load(folder):
    folder = Path(folder)
    blob = next(folder.glob("*.tmb")).read_bytes()
    return Reader(blob), json.loads((folder / "Schema.json").read_bytes()), json.loads((folder / "Expected.json").read_bytes())


def out(sandbox, target="Client"):
    return load(sandbox.root / "Output" / target)


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def verify(reader, schema, expected):
    """共通コードの全項目を、バイナリの内容と照らし合わせる。"""
    assert reader.hash == schema["schemaHash"] == expected["schemaHash"] and reader.names == [t["name"] for t in schema["tables"]]
    for item in expected["tables"]:
        assert reader.tables[item["name"]][0] == item["rowCount"]
        for row in item["rows"]:
            assert reader.row(item["name"], row["index"]) == row["values"]
        for lookup in item["lookups"]:
            assert reader.find(item["name"], lookup["key"], lookup["values"])[:100] == lookup["indexes"] and lookup["indexes"]


@pytest.fixture
def documented(tmp_path):
    from conftest import Sandbox
    box = Sandbox(tmp_path / "Sample")
    (box.root / "Demo.tm.json").rename(box.root / "Sample.tm.json")
    box.put(ItemCategory=dict(CATEGORY, columns=CATEGORY["columns"][:2], rows=[{k: r[k] for k in ("id", "name")} for r in CATEGORY["rows"]]))
    return box


def test_documented_example(documented):
    """仕様書の例と、本体が 1 バイトも違わない。"""
    good(documented.run("export"))
    folder = documented.root / "Output/Client"
    reader, schema, expected = load(folder)
    dump = bytes.fromhex("".join(re.findall(r"^[0-9a-f]{4}  (.+)$", DOCUMENT, re.M)))
    assert reader.body == dump and len(dump) == 264 and f"{zlib.crc32(dump):08x}" in DOCUMENT
    assert schema == SCHEMA and expected == EXPECTED
    examples = re.findall(r"```json\n(.*?)```", DOCUMENT, re.S)
    assert [(folder / n).read_text("utf-8") for n in ("Schema.json", "Expected.json")] == examples


def test_format_is_the_same_as_the_document():
    assert exporting.FORMAT.read_bytes() == make_format.make(), "ai_temporary/tools/make_format.py を実行してください"
    assert "ItemCategory" in DOCUMENT and "](" not in make_format.make().decode()


LIMITS = {name: list(limits) + [0] for name, limits in types.INTEGERS.items()} | dict(
    bool=[False, True], char=["\0", "\uffff", "\ud7ff", "\ue000", "あ", '"'], string=["", "𠮷野家", "\uffee", "日本語\n改行\t", "a", "\0", "𝄞"],
    float=[-3.4028234663852886e38, 3.4028234663852886e38, 0.1, 1e-45, -0.5, 16777217.0], double=[-sys.float_info.max, sys.float_info.max, 5e-324, 0.1, 2.0**53])


@pytest.fixture
def every(empty):
    """全型の、最小値と最大値、null、配列、空のテーブル、複合キーを含む。"""
    pick, columns = random.Random(1), {"no": dict(type="int")}
    for name in types.TYPES:
        columns[f"v_{name}"] = dict(type=name)
        columns[f"n_{name}"] = dict(type=name, nullable=True)
        columns[f"a_{name}"] = dict(type=name, nullable=True, length=3)
    rows = []
    for n in range(300):
        row = dict(no=n * 7 - 1000)
        for name in types.TYPES:
            choose = lambda: LIMITS[name][n % len(LIMITS[name])] if n < 20 else pick.choice(LIMITS[name])
            row |= {f"v_{name}": choose(), f"n_{name}": pick.choice([None, choose()]), f"a_{name}": [pick.choice([None, choose()]) for _ in range(3)]}
        rows.append(row)
    pick.shuffle(rows)
    many = dict(a=dict(type="string"), b=dict(type="bool"), c=dict(type="char"), d=dict(type="long"), e=dict(type="int", default=7))
    empty.put(Every=table(columns, rows, primaryKey=dict(columns=["no"]),
                          secondaryKeys=[dict(name=f"by_{t}", columns=[f"v_{t}"]) for t in types.KEY_TYPES if t not in ("bool", "char")]),
              Multi=table(many, [dict(a=pick.choice(["い", "a", "𠮷", "\uffee", ""]), b=pick.random() < .5, c=pick.choice("aZあ"), d=pick.choice([-1, 2**62, 5]))
                                 for _ in range(700)],
                          primaryKey=dict(columns=["a", "b", "d"], unique=False), secondaryKeys=[dict(name="cb", columns=["c", "b"]), dict(name="e", columns=["e"])]),
              Empty=table(columns, primaryKey=dict(columns=["no"]), secondaryKeys=[dict(name="s", columns=["v_string", "v_bool"])]),
              Single=table(dict(x=dict(type="float", length=2, default=0.1)), [{}], rowMode="single"), NoKey=table(ID, [dict(id=3), dict(id=1), dict(id=2)]))
    return empty


def as_single(value):
    return struct.unpack("f", struct.pack("f", value))[0] if type(value) is float else value


def test_every_value_is_read_back(every):
    good(every.run("export"))
    reader, schema, expected = out(every)
    verify(reader, schema, expected)
    project = every.project()
    for name, item in project.catalog.tables.items():
        project.load(name)
        found = [reader.row(name, r) for r in range(reader.tables[name][0])]
        want = []
        for row in item.rows:
            values = {}
            for column in item.columns:
                value = row.get(column.name)
                fix = (lambda v: as_single(column.default if v is None else v)) if column.type == "float" else lambda v: column.default if v is None else v
                values[column.name] = [fix(v) for v in value or [None] * column.length] if column.length else fix(value)
            want.append(values)
        text = lambda row, names: tuple(row[n].encode() if type(row[n]) is str else row[n] for n in names)
        if item.primary:
            want.sort(key=lambda row: text(row, item.primary.columns))
        assert found == want and json.dumps(found) == json.dumps(want), name
        for key in item.keys:
            for row in found[::37]:
                values = [row[c] for c in key.columns]
                assert reader.find(name, key.name, values) == [n for n, r in enumerate(found) if [r[c] for c in key.columns] == values]
    assert reader.find("Every", "", [12345]) == [] and reader.find("Every", "by_string", ["ない"]) == []
    # 本体の配列は、すべて 8 の倍数の位置から始まる
    for rows, columns, keys in reader.tables.values():
        assert not any(c[6] % 8 or c[7] != 0xFFFFFFFF and c[7] % 8 for c in columns) and not any(k[6] % 8 or k[7] != 0xFFFFFFFF and k[7] % 8 for k in keys)
    # 照合用の値は、各カラムの最小値と最大値、null を含む
    item = next(t for t in expected["tables"] if t["name"] == "Every")
    assert {-2**63, 2**63 - 1} <= {r["values"]["v_long"] for r in item["rows"]} and any(r["values"]["n_long"] is None for r in item["rows"])


@pytest.mark.parametrize("values, form", [([], 1), ([0, 255], 1), ([256], 3), ([65536], 5), ([2**32], 7), ([-1, 127], 2), ([-1, 128], 4), ([-32769], 6),
                                          ([-1, 2**31], 8), ([2**64 - 1], 7), ([-2**63], 8)])
def test_smallest_form(values, form):
    assert binary.narrow(values) == form


def test_uncompressed_when_not_smaller(sandbox):
    good(sandbox.run("export"))
    whole = out(sandbox)[0]
    good(sandbox.run("set-project", "--compress", "off"))
    good(sandbox.run("export"))
    assert (whole.method, out(sandbox)[0].method) == (1, 0) and whole.body == out(sandbox)[0].body
    assert binary.pack(b"\1", bytes(32), 0)[6] == 0


# ---- 出力してはならないもの


def test_nothing_private_is_leaked(empty):
    """無効なレコード、出力しないもの、サーバー専用のものの、名前と値と説明が、どの出力ファイルにも現れない。"""
    words = dict(server="SERVER", none="HIDDEN")
    extra = {f"{word}_column": dict(type="string", target=target, displayName=f"{word}_d", description=f"{word}_e", obsolete=f"{word}_o")
             for target, word in words.items()}
    row = lambda n, **items: dict(id=n, name=f"Name{n}", **{f"{w}_column": f"{w}_value{n}" for w in words.values()}, **items)
    empty.put(Shared=table(ID | dict(name=dict(type="string")) | extra, [row(2), row(1), {"#disabled": True} | row(3) | dict(name="DISABLED")], **KEY,
                           secondaryKeys=[dict(name="SERVER_key", columns=["SERVER_column", "id"]), dict(name="HIDDEN_key", columns=["HIDDEN_column"])]),
              SERVER_table=table(ID, [dict(id=1)], displayName="SERVER_t", target="server"), HIDDEN_table=table(ID, [dict(id=1)], target="none"),
              Only=table(dict(SERVER_only=dict(type="int", target="server")), [dict(SERVER_only=1)]),
              Copy=dict(type="Table", formatVersion=1, target="client", definition="SERVER_table", rows=[]),
              Kinds=table(ID | dict(name=dict(type="string", target="server")), [dict(id=1, name="SERVER_constant")], constants=dict(name="name", value="id"),
                          secondaryKeys=[dict(name="u", columns=["id"], unique=True), dict(name="v", columns=["name"], unique=True)]))
    good(empty.run("export"))
    for target, banned in (("Client", (b"SERVER", b"HIDDEN", b"DISABLED")), ("Server", (b"HIDDEN", b"DISABLED"))):
        reader, schema, expected = out(empty, target)
        verify(reader, schema, expected)
        contents = [reader.body, *snapshot(empty.root / "Output" / target).values()]
        assert len(contents) == 5 and not any(word in data for word in banned for data in contents)
        found = {t["name"]: t for t in schema["tables"]}
        assert ("Only" in found, "constants" in found["Kinds"], "SERVER_table" in found) == ((target == "Server"),) * 3
    assert b"SERVER_constant" in snapshot(empty.root / "Output/Server")["Schema.json"]
    assert "definition" not in {k for t in out(empty)[1]["tables"] for k in t}


def test_schema(sandbox):
    good(sandbox.run("export"))
    tables = {t["name"]: t for t in out(sandbox)[1]["tables"]}
    columns = {c["name"]: c for c in tables["Item"]["columns"]}
    assert columns["name"]["localize"] and columns["price_sell"]["obsolete"] and columns["price_buy"]["description"] == "店で買うときの価格"
    assert columns["material_ids"] == dict(name="material_ids", type="long", nullable=True, length=3, displayName="素材", reference=dict(table="Item", column="id"))
    assert tables["Storage"]["definition"] == "InventoryItem" and tables["InitialMoney"]["rowMode"] == "single"
    assert tables["ItemCategory"]["constants"][0] == dict(name="None", value=0) and "constants" not in tables["Item"]
    assert "name" not in {c["name"] for t in out(sandbox, "Server")[1]["tables"] if t["name"] == "Item" for c in t["columns"]}


# ---- コマンド


def test_failure_keeps_the_previous_output(sandbox, monkeypatch):
    good(sandbox.run("export"))
    before = snapshot(sandbox.root / "Output")
    good(sandbox.run("set", "Item", "--key", "100102", "category=99", "price_buy=1"))
    result = sandbox.run("export")
    assert failed(result) == "BROKEN_REFERENCE" and result["data"]["errorCount"] == 1 and snapshot(sandbox.root / "Output") == before
    good(sandbox.run("set", "Item", "--key", "100102", "category=1"))
    # 書き込みの途中で失敗しても、全部を元に戻す
    real, count = os.replace, []

    def broken(source, target):
        count.append(target)
        if len(count) == 3:
            raise OSError(28, "空き容量がありません")
        real(source, target)
    monkeypatch.setattr(exporting.os, "replace", broken)
    assert failed(sandbox.run("export")) == "WRITE_FAILED" and snapshot(sandbox.root / "Output") == before
    monkeypatch.undo()
    good(sandbox.run("export"))
    assert snapshot(sandbox.root / "Output") != before


def test_targets_and_output(sandbox, tmp_path):
    data = good(sandbox.run("export", "--target", "client"))
    assert [t["target"] for t in data["targets"]] == ["client"] and len(data["changedFiles"]) == 4 and not (sandbox.root / "Output/Server").exists()
    assert not good(sandbox.run("export", "--target", "client"))["committed"]
    good(sandbox.run("export", "--target", "server", "--output", str(tmp_path / "外/Data")))
    assert snapshot(tmp_path / "外/Data").keys() == {"Demo.tmb", *NAMES}
    for args in (["--output", str(tmp_path)], ["--target", "x"], ["--target", "client", "--output", str(sandbox.root / "Tables/Sub")],
                 ["--target", "client", "--output", str(sandbox.root / ".TableMaster")], ["--target", "client", "--output", str(sandbox.root / "Output/Server")]):
        assert failed(sandbox.run("export", *args)) == "INVALID_ARGUMENT", args
    assert sandbox.check() == ([], [])


def test_nothing_to_export(empty):
    empty.put(A=table(ID, [dict(id=1)], target="server"))
    result = empty.run("export")
    assert [t["target"] for t in good(result)["targets"]] == ["server"] and [w["code"] for w in result["warnings"]] == ["NOTHING_TO_EXPORT"]
    assert failed(empty.run("export", "--strict")) == "STRICT_WARNING" and not (empty.root / "Output/Client").exists()


def test_same_content_makes_the_same_bytes(sandbox):
    good(sandbox.run("export"))
    before = snapshot(sandbox.root / "Output")
    shutil.rmtree(sandbox.root / "Output")
    good(sandbox.run("export"))
    assert snapshot(sandbox.root / "Output") == before


# ---- .NET


def test_csharp_reader(every, sandbox, documented, tmp_path):
    """共通コードだけを基に作った C# の読み込みで、Expected.json の全項目に一致する。"""
    if not shutil.which("dotnet"):
        pytest.skip(".NET SDK がない")
    folders = []
    every.put(**{name: data for name, data in (("Money", EXAMPLES[3]),)})
    for number, box in enumerate((every, documented)):
        for target in ("client", "server"):
            folders.append(tmp_path / f"out{number}_{target}")
            good(box.run("export", "--target", target, "--output", str(folders[-1])))
    # 見本も、2 つの読み込みで確かめる
    make_sample.make(tmp_path / "Adventure")
    good(execute(["export", "--project", str(tmp_path / "Adventure")]))
    folders += [tmp_path / "Adventure/Output/Client", tmp_path / "Adventure/Output/Server"]
    settings = os.environ | dict(DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", MSBUILDDISABLENODEREUSE="1")
    built = tmp_path / "built"
    done = subprocess.run(["dotnet", "build", str(ROOT / "ai_temporary/tests/csharp_reader"), "--artifacts-path", str(tmp_path / "artifacts"), "-o", str(built),
                           "-p:UseSharedCompilation=false"], capture_output=True, env=settings)
    assert done.returncode == 0, done.stdout.decode("utf-8", "replace")
    run = lambda *args: subprocess.run([str(built / "csharp_reader.exe"), *map(str, args)], capture_output=True, encoding="utf-8")
    done = run(*folders)
    assert done.returncode == 0, done.stderr
    counts = [line.split() for line in done.stdout.splitlines()]
    assert [title for title, _ in counts] == ["OK", "Unity"] * 6 and int(counts[0][1]) > 1000 and all(int(n) > 10 for _, n in counts)
    # 食い違いを見逃さないこと
    path = folders[0] / "Expected.json"
    data = json.loads(path.read_bytes())
    next(t for t in data["tables"] if t["name"] == "Every")["rows"][0]["index"] += 1
    path.write_text(json.dumps(data), "utf-8")
    assert run(folders[0]).returncode != 0
