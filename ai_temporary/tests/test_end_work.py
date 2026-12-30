"""AI の応答の終了時に、画面の操作を戻す処理。

コピー元: TileMapMaster ai_temporary/tests/test_end_work.py（9c6f68b）
"""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from table_master import system_folder
from table_master.adapters import work, working

TOOL = Path(__file__).resolve().parents[2] / "tools" / "end_work.bat"


@pytest.fixture
def projects(tmp_path):
    """AI が作業を始めたままの、2 つのプロジェクト。"""
    roots = [tmp_path / "一つ目 #1", tmp_path / "二つ目"]
    for root in roots:
        root.mkdir()
        work.begin(root, "作業中")
    return roots


def finish(folder):
    return subprocess.run([str(TOOL), "claude", "Stop"], cwd=folder, input=b"{}", capture_output=True, timeout=20)


def log():
    return (system_folder.system_folder() / "end_work.log").read_text("utf-8").splitlines()


def test_every_project_is_finished(projects, tmp_path):
    done = finish(tmp_path)
    # 標準出力は、AI のアプリが結果として読むことがある
    assert done.returncode == 0 and done.stdout == b"", done.stderr
    assert [work.read(root).state for root in projects] == ["idle", "idle"] and working.roots() == []
    assert len(log()) == 2 and all(" claude Stop " in line and line.endswith(" OK") for line in log())


def test_working_projects(projects):
    """終えたプロジェクトと、なくなったプロジェクトは、控えに残さない。"""
    first, second = projects
    assert set(working.roots()) == {first.resolve(), second.resolve()}
    work.end(first)
    assert working.roots() == [second.resolve()]
    shutil.rmtree(second)
    assert working.roots() == [] and not list(working.folder().iterdir())


def test_failure_is_reported(projects, tmp_path):
    """1 つで失敗しても、ほかは戻す。AI に続けさせる意味になる 2 は返さない。"""
    broken, other = projects
    path = broken / work.FILE
    path.unlink()
    path.mkdir()
    (path / "x").write_text("")
    done = finish(tmp_path)
    assert done.returncode == 1 and done.stdout == b"" and done.stderr
    assert work.read(other).state == "idle"
    assert sorted(line.endswith(" OK") for line in log()) == [False, True]


def test_claude_code_calls_the_tool():
    """Claude Code の設定が、応答とセッションの終わりに、この処理を呼ぶ。"""
    root = TOOL.parents[1]
    hooks = json.loads((root / ".claude" / "settings.json").read_text("utf-8"))["hooks"]
    assert set(hooks) == {"Stop", "StopFailure", "SessionEnd"}
    for event, groups in hooks.items():
        commands = [hook["command"] for group in groups for hook in group["hooks"]]
        assert commands == [f'"$CLAUDE_PROJECT_DIR/tools/end_work.bat" claude {event}']
