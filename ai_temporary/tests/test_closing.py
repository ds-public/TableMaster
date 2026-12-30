"""一部のテーブルだけの保存と破棄。"""

import random

import pytest

from table_master.application.session import Session
from table_master.core import records
from table_master.core.groups import LAYOUT
from table_master.core.problem import Problem, Problems
from conftest import table
from test_editing import KEY
from test_session import files, loaded, op, written

PRICE = [op("SetCells", rows=[1], values={"price_buy": 5})]
STORE = [op("PutRows", "Storage", mode="insert", rows=[{}])]
NEW = table(dict(id=dict(type="int")), **KEY)


def saved(box):
    """ファイルに書かれている全テーブルの内容。"""
    return written(loaded(box))


def test_save_one_table(sandbox):
    session, before, first = loaded(sandbox), files(sandbox), saved(sandbox)
    session.perform(PRICE)
    session.perform(STORE)
    assert session.linked("Item") == {"Item"} and session.linked("Storage") == {"Storage"}
    now = written(session)
    session.save({"Item"})
    after = files(sandbox)
    assert {n for n in after if after[n] != before[n]} == {"Tables/Item.json"} and session.dirty == {"Storage"} and session.holding
    assert written(session) == now and saved(sandbox)["Item"] == now["Item"]
    # 履歴は続き、保存した操作を戻すと、また未保存になる
    session.undo()
    assert not session.dirty and not session.holding
    session.undo()
    assert session.dirty == {"Item"}
    session.save()
    assert saved(sandbox) == first and not session.dirty


def test_revert_one_table(sandbox):
    session, before = loaded(sandbox), files(sandbox)
    first = written(session)
    session.perform(PRICE)
    session.perform(STORE)
    now, kept = written(session), session.catalog.tables["Storage"].rows
    session.revert({"Item"})
    assert session.dirty == {"Storage"} and session.catalog.tables["Storage"].rows is kept and "Storage" in session.kept
    assert written(session)["Item"] == first["Item"] and written(session)["Storage"] == now["Storage"]
    session.undo()
    assert written(session) == now and session.dirty == {"Item", "Storage"}
    session.redo()
    session.undo()
    session.undo()
    session.undo()
    assert written(session) == first and not session.dirty and files(sandbox) == before


def test_changes_of_one_operation_stay_together(sandbox):
    session = loaded(sandbox)
    session.perform([op("SetCells", rows=[1], values={"id": 777})], confirm=True)  # 参照元に波及する
    both = session.linked("Item")
    assert len(both) > 1 and all(session.linked(name) == both for name in both)
    first = saved(sandbox)
    session.revert(both)
    assert written(session) == first
    session.undo()
    session.save(both)
    assert not session.dirty and written(session) == saved(sandbox)
    # 保存した後の、別々の変更は、まとめない
    for name in both:
        session.perform([op("SetTable", name, values=dict(memo="x"))])
    assert all(session.linked(name) == {name} for name in both)
    # 保存した操作を戻すと、また一緒になる
    for _ in both:
        session.undo()
    session.undo()
    assert session.linked("Item") == both


def test_definitions_that_depend_on_each_other(sandbox):
    """別々の操作でも、定義が関わるものは一緒に扱い、読めないファイルを残さない。"""
    session = loaded(sandbox)
    session.perform([op("CreateTable", "Kind", data=NEW)])
    session.perform([op("AddColumn", "InventoryItem", column=dict(name="kind", reference=dict(table="Kind", column="id"), nullable=True))])
    assert {"Kind", "InventoryItem"} <= session.linked("InventoryItem") == session.linked("Kind")
    session.perform(PRICE)
    assert session.linked("Item") == {"Item"}
    session.save(session.linked("Kind"))
    assert session.dirty == {"Item"} and not sandbox.project().catalog.broken and sandbox.project().catalog.usable("InventoryItem")


def test_autosave_follows_the_rest(sandbox):
    session = loaded(sandbox)
    session.perform(PRICE)
    session.perform(STORE)
    session.stash(True)
    session.save({"Item"})
    session._join()
    found = session.autosaves(True)
    assert len(found) == 1 and not found[0]["baseChanged"]
    session.revert({"Storage"})
    assert not session.autosaves() and not session.holding


def test_outside_change_is_found(sandbox):
    session = loaded(sandbox)
    session.perform(PRICE)
    path = sandbox.root / "Tables/Item.json"
    path.write_bytes(path.read_bytes().replace("薬草".encode(), "毒草".encode()) + b"\n")
    for run in (session.save, session.revert):
        session.perform(STORE)
        with pytest.raises(Problem, match="外部|読み込み後"):
            run({"Item"})
        assert "Item" in session.dirty


def test_random_order(sandbox):
    """どの順で一部を保存や破棄しても、画面の内容とファイルが食い違わず、すべて元に戻せる。"""
    done = set()
    for seed in range(16):
        pick, session = random.Random(seed), loaded(sandbox)
        states = [written(session)]
        for turn in range(14):
            names = sorted(n for n in session.catalog.tables if session.catalog.usable(n))
            name, kind = pick.choice(names), pick.randrange(12)
            steps = {0: op("SetTable", name, values=dict(memo=f"{seed}-{turn}")), 1: op("RenameTable", name, to=f"T{seed}x{turn}"),
                     2: op("CreateTable", f"N{seed}x{turn}", data=NEW),
                     3: op("AddColumn", name, column=dict(name=f"c{seed}x{turn}", type="int", nullable=True)),
                     4: op("MoveTable", name, folder=pick.choice(["", "Enums", "Box"])),
                     5: op("DeleteTable", name), 6: op("SetCells", name, rows=[1], values={}),
                     7: op("RenameColumn", name, name=session.catalog.tables[name].columns[0].name, to=f"r{seed}x{turn}")}
            if kind in steps:
                try:
                    if session.perform([steps[kind]], confirm=True):
                        states.append(written(session))
                        done.add(steps[kind]["op"])
                except (Problem, Problems):
                    continue
            elif session.dirty - {LAYOUT}:
                chosen = session.linked(pick.choice(sorted(session.dirty - {LAYOUT})))
                rest = session.dirty - chosen
                now = written(session)
                if kind % 2:
                    session.save(chosen)
                    done.add("save")
                    assert written(session) == now
                else:
                    session.revert(chosen)
                    done.add("revert")
                    after = written(session)
                    assert {n: d for n, d in after.items() if n not in chosen} == {n: d for n, d in now.items() if n not in chosen}
                    disk = saved(sandbox)
                    assert all(after.get(n) == disk.get(n) for n in chosen - {LAYOUT})
                    states.append(after)
                assert session.dirty == rest and not sandbox.project().catalog.broken
        for state in reversed(states[:-1]):
            assert session.undo() and written(session) == state
        for state in states[1:]:
            assert session.redo() and written(session) == state
        session.save()
        assert written(session) == saved(sandbox) and not session.holding
    assert {"save", "revert", "RenameTable", "CreateTable", "DeleteTable", "AddColumn", "RenameColumn", "MoveTable"} <= done
