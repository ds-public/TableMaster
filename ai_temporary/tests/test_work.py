"""AI の作業区間。画面との受け渡しは、画面を作る段階で加える。"""

from dataclasses import replace
import threading
import time

import pytest

from table_master.adapters import work, working
from table_master.application import saving
from table_master.core.problem import Problem

SET = ("set", "Item", "--key", "100101", "price_buy=1")


def age(root, seconds):
    with work._state(root):
        work._save(root, replace(work._load(root), updated=time.time() - seconds))


def test_without_screen(sandbox):
    root, run = sandbox.root, sandbox.run
    assert run("work", "status")["data"] == dict(state="idle", text="", screenOpen=False, elapsedSeconds=0)
    assert run("work", "end")["data"]["ended"] is False
    data = run("work", "begin", "一")["data"]
    assert (data["state"], data["text"], data["screenOpen"]) == ("active", "一", False)
    assert working.roots() == [root.resolve()]
    assert run("work", "begin", "二")["data"]["text"] == "二" and run(*SET)["success"]
    assert run("work", "end")["data"]["ended"] is True
    assert not (root / work.FILE).exists() and working.roots() == []
    for args in ([], ["begin"], ["begin", " "], ["begin", "あ" * 201], ["end", "余分"], ["other"]):
        assert run("work", *args)["exitCode"] == 2, args


def test_commands_keep_the_work_alive(sandbox):
    root = sandbox.root
    sandbox.run("work", "begin", "作業")
    age(root, 200)
    sandbox.run("list")
    assert work.read(root).quiet < 10
    age(root, work.TIMEOUT + 1)
    assert work.read(root).state == work.EXPIRED and sandbox.run("work", "status")["data"]["state"] == "idle"
    assert not work.touch(root) and work.touch(root, revive=True) and work.read(root).state == work.ACTIVE


def test_screen_and_command_exclude_each_other(sandbox):
    """作業中は画面から、利用者が解除した後は CLI から書き込めない。"""
    root = sandbox.root
    sandbox.run("work", "begin", "作業")
    with pytest.raises(Problem, match="作業中"):
        saving.writing(root, "GUI").__enter__()
    work.answer(root, work.read(root), work.RELEASED)
    result = sandbox.run(*SET)
    assert result["exitCode"] == 5 and "強制解除" in result["errors"][0]["message"]
    assert sandbox.run("work", "begin", "再開")["success"] and sandbox.run(*SET)["success"]


@pytest.mark.parametrize("state, code", [(work.ACTIVE, 0), (work.REFUSED, 5)])
def test_begin_waits_for_the_screen(sandbox, state, code):
    root = sandbox.root

    def respond():
        while (found := work.read(root)).state != work.REQUESTED:
            time.sleep(0.02)
        work.answer(root, found, state, "断りました")
    with work.screen(root):
        thread = threading.Thread(target=respond, daemon=True)
        thread.start()
        result = sandbox.run("work", "begin", "作業")
        thread.join(5)
    assert result["exitCode"] == code


def test_no_answer(sandbox, monkeypatch):
    monkeypatch.setattr(work, "WAIT", 0.3)
    with work.screen(sandbox.root):
        assert sandbox.run("work", "begin", "作業")["exitCode"] == 5
    assert work.read(sandbox.root).state == work.IDLE
