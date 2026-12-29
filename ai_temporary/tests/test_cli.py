import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

import pytest

from table_master import VERSION
from table_master.application.operations import OPERATIONS
from table_master.cli import commands, execute, parse
from table_master.core.problem import EXIT_CODES, Problem

ROOT = Path(__file__).resolve().parents[2]


def test_json_is_one_utf8_line_from_any_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    done = subprocess.run([sys.executable, "-m", "table_master", "help", "--json"], capture_output=True, cwd=tmp_path)
    assert done.returncode == 0 and done.stderr == b""
    assert done.stdout.count(b"\n") == 1 and b"\r" not in done.stdout
    assert list(json.loads(done.stdout)) == ["type", "formatVersion", "success", "exitCode", "command", "target",
                                             "data", "warnings", "errors"]


def test_only_implemented_features_are_listed():
    data = execute(["capabilities"])["data"]
    assert data == dict(version=VERSION, commands=sorted(commands.COMMANDS), operations=sorted(OPERATIONS))


@pytest.mark.parametrize("name", commands.COMMANDS)
def test_help_for_every_command(name):
    direct = execute(["help", name])
    assert direct["success"] and direct["data"]["summary"]
    assert execute([name, "--help"])["data"] == direct["data"]
    for example in direct["data"]["examples"]:
        assert parse(shlex.split(example)[1:])[0] == name


def test_no_command_shows_help():
    assert execute([])["data"] == execute(["help"])["data"] == execute(["--help"])["data"]


@pytest.mark.parametrize("args", [["bogus"], ["version", "extra"], ["version", "--unknown"], ["version", "--pretty"],
                                  ["version", "--js"], ["--bogus"], ["help", "bogus"]])
def test_bad_arguments_exit_2(args):
    result = execute(args)
    assert (result["success"], result["exitCode"], result["data"]) == (False, 2, None)
    assert result["errors"][0]["code"] == "INVALID_ARGUMENT"


@pytest.mark.parametrize("error, status", [(RuntimeError("x"), 1), (KeyboardInterrupt(), 130), (Problem("SESSION_LOCKED", "x"), 5)])
def test_errors_become_a_response(monkeypatch, error, status):
    def fail(args, warnings):
        raise error
    monkeypatch.setitem(commands.COMMANDS, "version", commands.Command("", fail))
    result = execute(["version"])
    assert result["exitCode"] == status and result["errors"][0]["message"]


def test_strict_turns_warnings_into_an_error(monkeypatch):
    monkeypatch.setitem(commands.COMMANDS, "version", commands.Command(
        "", lambda args, warnings: warnings.append(Problem("LARGE_ULONG", "x", table="Item", row=1))))
    assert execute(["version"])["success"]
    result = execute(["version", "--strict"])
    assert result["exitCode"] == 3 and result["warnings"] == [dict(code="LARGE_ULONG", message="x", table="Item", row=1)]


def test_exit_codes_match_the_documents():
    text = (ROOT / "documents/03-CliSpecification.md").read_text("utf-8").split("## 7.")[1]
    table = {code: int(row[1]) for row in re.finditer(r"^\| (\d+) \|(.*)$", text, re.M)
             for code in re.findall(r"`([A-Z_]+)`", row[2])}
    text = (ROOT / "documents/01-Specification.md").read_text("utf-8").split("## 9.")[1].split("## 10.")[0]
    table |= dict.fromkeys(re.findall(r"^\| `([A-Z_]+)`", text, re.M), 3)
    assert table == EXIT_CODES
