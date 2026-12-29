"""画面での編集の状態。元に戻す、保存、CLI との一致を確かめる。"""

import random

import pytest

from table_master.application.session import Session
from table_master.core import records, validation
from table_master.core.problem import Problem, Problems


def op(name, table="Item", /, **items):
    return dict(op=name, table=table) | items


def files(box):
    return {p.relative_to(box.root).as_posix(): p.read_bytes() for p in (box.root / "Tables").rglob("*.json")}


def sandbox_rows(box):
    project = box.project()
    project.load("Item")
    return project.catalog.tables["Item"].rows


def written(session):
    return {name: records.write(t) for name, t in session.catalog.tables.items() if t.rows is not None}


def loaded(box):
    session = Session(box.root)
    for name in session.catalog.tables:
        session.table(name)
    return session


STEPS = [
    [op("SetCells", rows=[1], values={"price_buy": 5})],
    [op("PutRows", mode="insert", rows=[dict(id=9, name="新"), {}])],
    [op("SetCells", rows=[1], values={"id": 777})],  # 参照元に波及する
    [op("MoveRows", rows=[1], before=3)],
    [op("SortRows", by=[dict(column="id", descending=True)])],
    [op("DisableRows", rows=[2])],
    [op("DeleteRows", rows=[1])],
    [op("RenameColumn", name="price_buy", to="cost")],
    [op("RenameTable", to="Goods")],
    [op("DeleteTable", table="Goods")],
    [op("PutRows", table="ItemCategory", mode="insert", rows=[dict(name="New", display_name="新")]), op("DeleteTable", table="Storage")],
]


def test_undo_and_redo_restore_every_state(sandbox):
    session = loaded(sandbox)
    states = [written(session)]
    for step in STEPS:
        assert session.perform(step, confirm=True)
        states.append(written(session))
    for state in reversed(states[:-1]):
        assert session.undo() and written(session) == state
    assert not session.dirty and session._lock is None and session.undo() is None
    for state in states[1:]:
        assert session.redo() and written(session) == state
    for _ in STEPS:
        session.undo()
    assert written(session) == states[0]


def test_tables_loaded_later_survive_undo_of_definitions(sandbox):
    """定義を変えた後に読み込み、変えて保存したテーブルを、定義を戻しても古い内容に戻さない。"""
    session = Session(sandbox.root)
    session.perform([op("RenameColumn", name="price_buy", to="cost")])
    session.table("InitialMoney")
    session.perform([op("SetCells", table="InitialMoney", rows=[1], values={session.catalog.tables["InitialMoney"].columns[0].name: 3})])
    session.save()
    kept = written(session)["InitialMoney"]
    session.undo()
    session.undo()
    session.redo()
    session.redo()
    assert written(session)["InitialMoney"] == kept == files(sandbox)["Tables/InitialMoney.json"] and not session.dirty


@pytest.mark.parametrize("step", STEPS)
def test_same_result_as_the_command(sandbox, tmp_path, step):
    """同じ操作の結果が、CLI と 1 バイトも違わない。"""
    import json
    import shutil
    from conftest import Sandbox
    if step[0]["table"] == "Goods":
        step = [step[0] | dict(table="Item")]
    shutil.copytree(sandbox.root, tmp_path / "copy")
    other = Sandbox(tmp_path / "copy")
    path = other.write("../ops.json", dict(type="Operations", formatVersion=1, operations=step))
    result = other.run("apply", "--input", str(path), "--confirm")
    assert result["success"], result["errors"]
    session = Session(sandbox.root)
    session.perform(step, confirm=True)
    session.save()
    assert files(sandbox) == files(other) and session._lock is None


def test_failure_and_confirmation_change_nothing(sandbox):
    session = loaded(sandbox)
    before = written(session)
    for step, code in (([op("SetCells", rows=[1], values={"price_buy": 1}), op("SetCells", rows=[1], values={"price_buy": "x"})], "INVALID_VALUE"),
                       ([op("DeleteRows", rows=[2]), op("SetCells", rows=[1], values={"id": 777})], "CONFIRMATION_REQUIRED"),
                       ([op("RenameColumn", name="price_buy", to="cost"), op("DeleteTable")], "CONFIRMATION_REQUIRED")):
        with pytest.raises((Problem, Problems)) as caught:
            session.perform(step)
        problems = caught.value.items if isinstance(caught.value, Problems) else [caught.value]
        assert problems[0].code == code and written(session) == before and not session.dirty and session._lock is None


def test_nothing_happens_without_a_difference(sandbox):
    session = loaded(sandbox)
    value = session.table("Item").rows[0]["id"]
    assert not session.perform([op("SetCells", rows=[1], values={"id": value})]) and not session.undo_stack and session.save() == []


def test_save_is_one_generation(sandbox):
    session, before = loaded(sandbox), files(sandbox)
    session.perform([op("SetCells", rows=[1], values={"price_buy": 5})])
    session.perform([op("SetCells", table="InventoryItem", rows=[1], values={"count": 9})])
    assert session.dirty == {"Item", "InventoryItem"} and sandbox.run("set", "Item", "--rows", "1", "price_buy=1")["errors"][0]["code"] == "SESSION_LOCKED"
    session.save()
    assert not session.dirty and sum(a != b for a, b in zip(before.values(), files(sandbox).values())) == 2
    session.undo()
    assert session.dirty == {"InventoryItem"}
    session.save()
    session.redo()
    session.undo()
    assert not session.dirty
    assert sandbox.run("undo")["success"] and sandbox.run("undo")["success"] and files(sandbox) == before


def test_external_changes_are_found_before_editing(sandbox):
    session = loaded(sandbox)
    path = sandbox.root / "Tables/Item.json"
    path.write_bytes(path.read_bytes())  # 日時だけの違いは問わない
    assert session.perform([op("SetCells", rows=[1], values={"price_buy": 5})])
    session.undo()
    result = sandbox.run("disable", "Item", "--key", "100102", "--confirm")
    assert result["success"], result["errors"]
    with pytest.raises(Problem) as caught:
        session.perform([op("SetCells", rows=[1], values={"price_buy": 6})])
    assert caught.value.code == "EXTERNAL_MODIFICATION" and session._lock is None
    session.open()
    assert session.perform([op("SetCells", rows=[1], values={"price_buy": 6})])


def test_random_edits(sandbox):
    """無作為な編集と、戻す、やり直す、保存を繰り返しても、控えと内容が食い違わない。"""
    session, pick = loaded(sandbox), random.Random(3)
    history, place = [written(session)], 0
    for number in range(150):
        choice, rows = pick.random(), len(session.table("Item").rows)
        if choice < .25 and place:
            session.undo()
            place -= 1
        elif choice < .4 and place + 1 < len(history):
            session.redo()
            place += 1
        elif choice < .5:
            session.save()
            assert not session.dirty and sandbox_rows(sandbox) == session.table("Item").rows
        else:
            some = lambda: sorted(pick.sample(range(1, rows + 1), pick.randint(1, min(3, rows)))) if rows else []
            step = pick.choice([lambda: op("PutRows", mode="insert", rows=[dict(id=1000 + number)], before=pick.randint(1, rows + 1)),
                                lambda: op("SetCells", rows=some(), values={"price_buy": number}), lambda: op("DeleteRows", rows=some()),
                                lambda: op("MoveRows", rows=some(), before=pick.randint(1, rows + 1))])()
            if step.get("rows") and session.perform([step], confirm=True):
                place += 1
                history = [*history[:place], written(session)]
        assert written(session) == history[place]
        # 省いた検査があっても、控えは全体を調べ直した結果と同じになる
        for name, table in session.catalog.tables.items():
            fresh = validation.check_records(session.catalog, table)
            assert [(p.diagnostic(), f) for p, f in session._records(name)] == [(p.diagnostic(), f) for p, f in fresh]


def test_unrelated_referrers_are_left_alone(sandbox):
    """参照しているキーに関わらない変更では、参照元を読み込まない。関わる変更では、検査の結果も変える。"""
    session = Session(sandbox.root)
    session.table("Item")
    other = session.catalog.tables["InventoryItem"]
    assert session.perform([op("SetCells", rows=[1], values={"price_buy": 5})]) and other.rows is None
    session.inspect()
    broken = lambda: [(p.place["table"], p.place["row"]) for p, _ in session.inspect() if p.code == "BROKEN_REFERENCE"]
    before = broken()
    assert session.perform([op("SetCells", rows=[1], values={"price_buy": 6})]) and broken() == before
    assert session.perform([op("DisableRows", rows=[1])], confirm=True) and ("InventoryItem", 1) in broken()
    assert session.perform([op("SetCells", rows=[1], values={"price_buy": 7})]) and ("InventoryItem", 1) in broken()
    session.undo(), session.undo()
    assert broken() == before
    assert session.perform([op("SetCells", rows=[1], values={"id": 777})], confirm=True)
    assert session.table("InventoryItem").rows[0]["item_id"] == 777 and broken() == before
