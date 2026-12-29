"""排他制御、保存、中断後の復旧。

手順のコピー元: TileMapMaster ai_temporary/tests/test_saving.py（9c6f68b）
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from conftest import table
from table_master.adapters import history, locking, transactions
from table_master.application import saving
from table_master.cli import execute
from table_master.core.problem import Problem

ROOT = Path(__file__).resolve().parents[2]
WORKERS = max(2, min(8, (os.cpu_count() or 4) // 3))
# 新しいテーブル、キーの変更による 3 つのテーブルへの波及を、1 回で行う
CHANGE = [dict(op="CreateTable", table="New", folder="Sub", data=table(dict(id=dict(type="int")), [dict(id=1)])),
          dict(op="SetCells", table="Item", keys=[[100101]], values=dict(id=5))]


def operations(items):
    return json.dumps(dict(type="Operations", formatVersion=1, operations=items), ensure_ascii=False).encode()


def tree(root):
    """制作データと通し番号。"""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and (".TableMaster" not in p.parts or p.name == "State.json" or "Transactions" in p.parts)}


def apply(sandbox, items=CHANGE, checkpoint=lambda phase: None, **options):
    return saving.apply(sandbox.root, operations(items), [], checkpoint=checkpoint, confirm=True, **options)


def code(action):
    with pytest.raises(Problem) as caught:
        action()
    return caught.value.code


def start(script, *args):
    return subprocess.Popen([sys.executable, *script, *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=ROOT, env=os.environ | dict(PYTHONPATH=str(ROOT)))


@pytest.mark.parametrize("command", ["apply", "undo"])
def test_kill_at_every_file_change(sandbox, tmp_path, command):
    """ファイルを変える処理 1 回ごとに、その直前で強制終了して復旧を確かめる。"""
    source, nothing = tmp_path / "Operations.json", tmp_path / "Nothing.json"
    source.write_bytes(operations(CHANGE))
    nothing.write_bytes(operations([]))
    args = ["apply", "--input", source, "--confirm"] if command == "apply" else ["undo"]
    if command == "undo":
        apply(sandbox)
    before = tree(sandbox.root)

    def attempt(number):
        root = tmp_path / f"run{number}"
        shutil.copytree(sandbox.root, root)
        process = start(["ai_temporary/tests/killer.py"], number, *args, "--project", root)
        _, errors = process.communicate()
        read = execute(["info", "Item", "--project", str(root)])["exitCode"]
        # 復旧そのものも途中で強制終了させ、もう一度復旧できることを確かめる。
        recover = ["apply", "--input", nothing, "--project", root]
        start(["ai_temporary/tests/killer.py"], 1 + number % 7, *recover).communicate()
        done = execute([str(c) for c in recover])
        assert done["success"], (number, done["errors"])
        # 履歴の位置も、データと同じ側にそろう
        count = history.read(root)["position"]
        return process.returncode, errors, read, tree(root), count

    status, errors, _, after, last = attempt(0)
    assert status == 0 and after != before
    count = int(errors.split()[-1])
    assert count > 20
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(attempt, range(1, count + 1)))
    outcomes = set()
    for number, (status, _, read, final, position) in enumerate(results, 1):
        assert status == 99 and read in (0, 5), number
        assert final in (before, after) and position == (last if final == after else 1 - last), number
        outcomes.add((read, final == after))
    # 反映前、反映の途中、反映後のすべてを通ったこと。
    assert outcomes == {(0, False), (5, False), (0, True)}


@pytest.mark.parametrize("phase", ["Prepared", "Applying", "Applied"])
def test_error_while_saving_restores_everything(sandbox, phase):
    before = tree(sandbox.root)

    def fail(current):
        if current == phase:
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        apply(sandbox, checkpoint=fail)
    assert tree(sandbox.root) == before and not (sandbox.root / "Tables/Sub").exists()


def test_failed_restore_keeps_backup(sandbox):
    """戻す前に他のプログラムが書き換えた場合は上書きせず、退避も消さない。"""
    path = sandbox.root / "Tables/Item.json"

    def fail(phase):
        if phase == "Applied" and b'"id": 5' in path.read_bytes():
            path.write_bytes(b"other")
            raise KeyboardInterrupt
    assert code(lambda: apply(sandbox, checkpoint=fail)) == "EXTERNAL_MODIFICATION"
    assert transactions.pending(sandbox.root) and sandbox.run("list")["errors"][0]["code"] == "RECOVERY_REQUIRED"
    assert code(lambda: apply(sandbox)) == "EXTERNAL_MODIFICATION"
    assert path.read_bytes() == b"other"


@pytest.mark.parametrize("file", ["Tables/Item.json", "Tables/Enums/ItemCategory.json", "Tables/Sub/New.json", "Demo.tm.json"])
def test_external_change_before_saving(sandbox, file):
    """読み込んだファイルが保存の直前に変わっていたら、変更対象でなくても保存しない。"""
    def change(phase):
        if phase == "Prepared":
            sandbox.write(file, b"other")
    before = tree(sandbox.root)
    assert code(lambda: apply(sandbox, checkpoint=change)) == "EXTERNAL_MODIFICATION"
    assert tree(sandbox.root) == before | {file: b"other"}


def test_editing_right_is_exclusive(sandbox):
    holder = start(["-c"], "import sys, time, pathlib; from table_master.adapters.locking import editing\n"
                           "with editing(pathlib.Path(sys.argv[1]), 'GUI'): print('ready', flush=True); time.sleep(60)", sandbox.root)
    assert holder.stdout.readline().strip() == b"ready"
    args = ("set", "Item", "--key", "100101", "price_buy=1")
    result = sandbox.run(*args)
    assert result["exitCode"] == 5 and result["errors"][0]["value"]["owner"] == "GUI"
    assert sandbox.run("info", "Item")["success"] and sandbox.run(*args, "--dry-run")["success"]
    holder.kill()
    holder.communicate()
    # 強制終了した所有者のロックは残らない。
    assert sandbox.run(*args)["success"]


def test_simultaneous_writers(sandbox, tmp_path):
    """同時に起動しても、成功した分だけが反映される。"""
    processes = []
    for number in range(8):
        source = tmp_path / f"{number}.json"
        source.write_text(json.dumps([dict(id=number, name="x", category=0)]), "utf-8")
        processes.append(start(["-m", "table_master"], "put", "Item", "--input", source, "--project", sandbox.root, "--json"))
    results = [json.loads(p.communicate()[0]) for p in processes]
    assert {r["exitCode"] for r in results} <= {0, 5} and any(r["success"] for r in results)
    expected = {n for n, r in enumerate(results) if r["success"]}
    found = {r["values"]["id"] for r in sandbox.run("get", "Item")["data"]["rows"]}
    assert found == expected | {100101, 100102, 100103} and sandbox.check() == ([], [])
    assert json.loads((sandbox.root / saving.STATE).read_bytes())["serial"] == len(expected)


def test_readers_wait_for_writer(sandbox):
    with locking.access(sandbox.root):
        with locking.access(sandbox.root, wait=0):
            pass
        assert code(lambda: locking.access(sandbox.root, write=True, wait=0.1).__enter__()) == "SESSION_BUSY"


def test_locked_target_file(sandbox):
    """ほかのプログラムがファイルを開いたままの場合は、書き込みに失敗しても元の状態に戻る。"""
    before = tree(sandbox.root)
    with (sandbox.root / "Tables/Item.json").open("rb"):
        assert code(lambda: apply(sandbox)) == "WRITE_FAILED"
    assert tree(sandbox.root) == before


def test_private_folder_is_ignored_by_git(sandbox):
    sandbox.run("list")
    assert (sandbox.root / ".TableMaster/.gitignore").read_bytes() == b"*\n"
