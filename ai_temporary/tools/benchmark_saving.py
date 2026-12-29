"""1 万行のテーブルを変えて保存する時間を測る。"""

import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from table_master.cli import execute

(ROOT / "ai_temporary/work").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / "ai_temporary/work") as folder:
    root = Path(folder) / "Demo"

    def run(title, *args):
        start = perf_counter()
        result = execute([*args, "--project", str(root)])
        assert result["success"], result["errors"][:1]
        print(f"{title}: {perf_counter() - start:.2f} 秒、{result['data'].get('changedRows')} 件", flush=True)

    execute(["create-project", str(root)])
    path = Path(folder) / "in.json"

    def write(data):
        path.write_text(json.dumps(data), "utf-8")
        return "--input", str(path)
    number = lambda n: dict(name=f"p{n}", type="int", range=[0, 99999])
    for name, extra in (("A", []), ("B", [dict(name="a", reference=dict(table="A", column="id"))])):
        columns = [dict(name="id", type="int"), *extra, *map(number, range(14 - len(extra)))]
        rows = [dict(id=r, **{c["name"]: r for c in columns[1:]}) for r in range(10000)]
        run(f"{name} を 1 万行 × 15 列で作る", "create", name, *write(dict(columns=columns, primaryKey=dict(columns=["id"]), rows=rows)))
    run("1 セルを変える", "set", "B", "--key", "5", "p0=7")
    run("1 万行を更新する", "put", "A", *write([dict(id=r, p0=r + 1) for r in range(10000)]))
    run("キーを変えて参照元に波及させる", "set", "A", "--key", "5", "id=50000", "--confirm")
    cells = [dict(op="SetCells", table="A", keys=[[r]], values=dict(p1=1)) for r in range(6, 306)]
    apply = lambda items: ("apply", *write(dict(type="Operations", formatVersion=1, operations=items)), "--confirm")
    run("300 個の操作を適用する", *apply(cells))
    run("1 万個の操作を適用する", *apply([dict(op="SetCells", table="A", keys=[[r]], values=dict(p1=2)) for r in range(6, 10000)]))
    run("カラムを改名する", *apply([dict(op="RenameColumn", table="A", name="p1", to="q1")]))
    run("キーの型を変えて参照元に波及させる", *apply([dict(op="SetColumn", table="A", name="id", values=dict(type="long"))]))
    run("1 万行を並べ替える", *apply([dict(op="SortRows", table="A", by=[dict(column="p0", descending=True)])]))
    run("テーブルを改名する", "rename", "A", "--to", "C")
