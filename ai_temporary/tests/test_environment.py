"""起動の入口と、実行環境の不足の案内。

手順のコピー元: TileMapMaster ai_temporary/tests/test_environment.py（9c6f68b）
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from table_master import bootstrap

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = os.environ.get("SystemRoot", r"C:\Windows")
BATCHES = ["tm.bat", "tm-gui.bat", "setup.bat"]


def launch(name, *args, folder=ROOT, cwd=None, **env):
    command = [os.path.join(SYSTEM, "System32", "cmd.exe"), "/d", "/c", str(folder / name), *args]
    return subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, cwd=cwd, env=os.environ | env, timeout=60)


def test_cli_does_not_load_qt():
    code = ("import sys; from table_master.cli import execute; execute(['capabilities']);"
            "print([m for m in sys.modules if m.startswith('PySide6')])")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=ROOT, text=True)
    assert done.stdout.strip() == "[]"


def test_wrapper_passes_arguments_and_status():
    done = launch("tm.bat", "version", "--json")
    assert done.returncode == 0 and json.loads(done.stdout)["command"] == "version"
    assert launch("tm.bat", "bogus").returncode == 2


@pytest.mark.parametrize("name", ["tm.bat", "tm-gui.bat"])
def test_wrapper_without_python(name, tmp_path):
    """仮想環境も PATH の Python もない場所では、導入方法を表示する。"""
    (tmp_path / "tools").mkdir()
    for file in (name, "tools/find_python.ps1"):
        shutil.copy(ROOT / file, tmp_path / file)
    done = launch(name, "version", folder=tmp_path, PATH=os.path.join(SYSTEM, "System32"))
    assert done.returncode == 9009 and (done.stdout == b"" or name == "tm-gui.bat")
    assert b"Python" in done.stderr or b"python" in done.stderr


def test_setup_without_python(tmp_path):
    shutil.copy(ROOT / "setup.bat", tmp_path)
    done = launch("setup.bat", "--cli", folder=tmp_path, PATH=os.path.join(SYSTEM, "System32"))
    assert done.returncode == 1 and b"Python 3.15 or later is required" in done.stdout


def test_wrapper_without_virtual_environment(tmp_path):
    """.venv がなく、PATH の Python にライブラリもない場合は、setup.bat を案内する。"""
    shutil.copy(ROOT / "tm.bat", tmp_path)
    shutil.copytree(ROOT / "table_master", tmp_path / "table_master", ignore=shutil.ignore_patterns("__pycache__"))
    done = launch("tm.bat", "version", "--json", folder=tmp_path, PATH=sys.base_prefix + os.pathsep + os.environ["PATH"])
    assert done.returncode == 1 and "setup.bat" in json.loads(done.stdout)["errors"][0]["message"]


def test_gui_can_be_checked_without_opening():
    done = subprocess.run([sys.executable, "-m", "table_master.gui", "--check"], capture_output=True, cwd=ROOT, timeout=60)
    assert done.returncode == 0 and done.stdout == done.stderr == b""


def test_gui_without_pyside(monkeypatch, capsys):
    real = bootstrap.find_spec
    monkeypatch.setattr(bootstrap, "find_spec", lambda name: None if name == "PySide6" else real(name))
    assert bootstrap.gui_main() == 1 and "setup.bat" in capsys.readouterr().err


@pytest.mark.parametrize("name", BATCHES)
def test_batch_files_use_crlf(name):
    """ラベルを含むバッチは、LF だけだと正しく動かない場合がある。"""
    data = (ROOT / name).read_bytes()
    assert data.isascii() and data.count(b"\n") == data.count(b"\r\n")


def test_tool_is_not_replaced_by_files_in_current_folder(tmp_path):
    (tmp_path / "json.py").write_text("raise SystemExit(77)", "utf-8")
    done = launch("tm.bat", "version", "--json", cwd=tmp_path)
    assert done.returncode == 0 and json.loads(done.stdout)["success"]


def test_old_python_is_explained(monkeypatch):
    monkeypatch.setattr(bootstrap.sys, "version_info", (3, 14, 0))
    assert "3.15 以上" in bootstrap.obstacle(())


def test_missing_package_is_explained(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "SHARED", ("no_such_package",))
    monkeypatch.setattr(bootstrap.sys, "argv", ["tm", "version", "--json"])
    assert bootstrap.main() == 1
    output = capsys.readouterr()
    assert json.loads(output.out)["errors"][0]["code"] == "MISSING_DEPENDENCY"
    assert "setup.bat" in output.err


def test_shortcut_icon_matches_the_window_icon():
    """ショートカット用の .ico は、画面のアイコンから作り直したものと同じで、大きい寸法も持つ。"""
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QImage, QImageReader
    sys.path.insert(0, str(ROOT / "ai_temporary/tools"))
    import make_icon
    assert make_icon.SOURCE == bootstrap.ICON
    reader, sizes = QImageReader(str(bootstrap.ICON.with_suffix(".ico"))), []
    for number in range(reader.imageCount()):
        assert reader.jumpToImage(number)
        shown = reader.read()
        sizes.append(shown.width())
        expected = make_icon.scaled(QImage(str(bootstrap.ICON)), shown.width())
        assert shown.convertToFormat(QImage.Format.Format_ARGB32) == expected.convertToFormat(QImage.Format.Format_ARGB32)
    assert tuple(sizes) == make_icon.SIZES
