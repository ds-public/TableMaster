"""見本のプロジェクト。実装計画の M8 が求める内容を含み、CLI だけで同じものを作れること。"""

from pathlib import Path
import shutil
import sys

from conftest import ROOT, Sandbox
from table_master.adapters.project import Project

sys.path.insert(0, str(ROOT / "ai_temporary/tools"))
import make_sample

SAMPLE = ROOT / "Samples/Adventure"


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob("*") if p.is_file() and p.relative_to(root).parts[0] not in (".TableMaster", "Output")}


def test_sample_is_made_with_commands_only(tmp_path):
    assert make_sample.make(tmp_path / "Adventure")["warningCount"] == 0
    assert files(tmp_path / "Adventure") == files(SAMPLE)


def test_sample_contents():
    project = Project(SAMPLE)
    tables = project.catalog.tables
    project.load(*tables)
    assert {(t.kind, t.single) for t in tables.values()} >= {("enum", False), ("type", False), ("readOnly", False), ("readOnly", True), ("readWrite", False), ("readWrite", True)}
    # グループは、種類ごとに分かれている
    places = {"enum": "Enums", "type": "GlobalData", "readOnly": "MasterData", "readWrite": "PlayerData"}
    assert all(t.file == f"Tables/{places[t.kind]}{'/Constant' if t.kind == 'readOnly' and t.single else ''}/{t.name}.json" for t in tables.values())
    assert any(t.source is not t and t.source for t in tables.values())
    columns = [(t.name, c) for t in tables.values() for c in t.columns]
    assert any(c.length for _, c in columns) and any(c.reference and c.reference["table"] == name for name, c in columns)
    assert any("#disabled" in row for t in tables.values() for row in t.rows)


def test_sample_exports(tmp_path):
    shutil.copytree(SAMPLE, tmp_path / "Adventure", ignore=shutil.ignore_patterns(".TableMaster", "Output"))
    box = Sandbox.__new__(Sandbox)
    box.root = tmp_path / "Adventure"
    result = box.run("export")
    assert result["success"] and not result["warnings"] and [t["target"] for t in result["data"]["targets"]] == ["client", "server"]
    # サーバーだけの情報を、クライアント用に含めない
    assert not any(b"EnemyDrop" in p.read_bytes() for p in (box.root / "Output/Client").iterdir())
