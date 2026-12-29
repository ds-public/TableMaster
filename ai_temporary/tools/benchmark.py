"""最大の規模に近いデータで、読み込みと検査の時間を測る。使い方: benchmark.py [テーブルの数]"""

import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from table_master.adapters.project import Project
from table_master.application import queries
from table_master.cli import execute
from table_master.core import records

COUNT, ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 10, 10000


def build(root):
    (root / "Tables").mkdir()
    (root / "Demo.tm.json").write_text('{"type":"TableProject","formatVersion":1,"displayName":"x"}', "utf-8")
    for number in range(COUNT):
        name, other = f"Table{number:03}", f"Table{(number + 1) % COUNT:03}"
        columns = [dict(name="id", type="long"), dict(name="name", type="string", maxLength=32),
                   dict(name="next", reference=dict(table=other, column="id", display="name")), dict(name="rate", type="float", range=[0, 100]),
                   dict(name="on", type="bool", default=True), *(dict(name=f"p{n}", type="int", range=[0, 99999]) for n in range(10))]
        rows = [dict(id=100000 + r, name=f"アイテム{r}", next=100000 + (r * 7) % ROWS, rate=r % 400 / 4, on=r % 2 == 0,
                     **{f"p{n}": r * n % 99991 for n in range(10)}) for r in range(ROWS)]
        (root / f"Tables/{name}.json").write_text(json.dumps(dict(
            type="Table", formatVersion=1, columns=columns, primaryKey=dict(columns=["id"]),
            secondaryKeys=[dict(name="by_name", columns=["name"], unique=True)], rows=rows), ensure_ascii=False, indent="\t"), "utf-8")


def timed(title, action):
    start = perf_counter()
    result = action()
    print(f"{title}: {perf_counter() - start:.2f} 秒", flush=True)
    return result


def main():
    (ROOT / "ai_temporary/work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "ai_temporary/work") as folder:
        root = Path(folder)
        build(root)
        project = Project(root)
        for name in list(project.catalog.tables):
            project.load(name)
            (root / f"Tables/{name}.json").write_bytes(records.write(project.catalog.tables[name]))
            project.catalog.tables[name].rows = None
        print(f"{COUNT} テーブル × {ROWS} 行 × 15 列、1 ファイル {(root / 'Tables/Table000.json').stat().st_size / 1e6:.1f} MB")
        project = timed("定義だけを開く", lambda: Project(root))
        timed("1 テーブルを読む", lambda: project.load("Table000"))
        timed("1 テーブルを書式に直す", lambda: records.write(project.catalog.tables["Table000"]))
        timed("1 テーブルを検査する", lambda: queries.validate(project, "Table000"))
        errors, warnings, _ = timed("全体を読んで検査する", lambda: queries.validate(Project(root), None, True))
        print("エラー", len(errors), "警告", len(warnings))
        result = timed("エクスポートする", lambda: execute(["export", "--project", str(root)]))
        assert result["success"], result["errors"][:3]
        for item in result["data"]["targets"]:
            print(f"{item['target']}: ファイル {item['size'] / 1e6:.1f} MB、展開後 {item['bodySize'] / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
