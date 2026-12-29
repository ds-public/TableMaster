"""起動環境の検査と、CLI・GUI の組み立て。

コピー元: TileMapMaster tile_map_master/bootstrap.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
古い Python でも案内を表示できるよう、このファイルでは新しい構文を使わない。
"""

import json
import sys
from importlib.util import find_spec
from pathlib import Path

ICON = Path(__file__).with_name("gui") / "table_master.png"
MINIMUM = (3, 15)
SHARED = ("jsonschema",)


def obstacle(modules):
    """起動できない理由を返す。問題がなければ None。"""
    if sys.version_info[:2] < MINIMUM:
        return "Python {}.{} 以上が必要です。現在は {}.{} です。{}".format(
            *(MINIMUM + tuple(sys.version_info[:2]) + (sys.executable,)))
    missing = [name for name in modules if find_spec(name) is None]
    if missing:
        return "依存パッケージが足りません（{}）。ツールのフォルダの setup.bat を実行してください。".format(
            ", ".join(missing))
    return None


def main():
    reason = obstacle(SHARED)
    if reason:
        sys.stderr.write(reason + "\n")
        if "--json" in sys.argv:
            # 文字コードの設定に左右されないよう、ここだけは ASCII で書く。
            print(json.dumps(dict(type="CommandResult", formatVersion=1, success=False, exitCode=1, command=None,
                                  target=None, data=None, warnings=[],
                                  errors=[dict(code="MISSING_DEPENDENCY", message=reason)])))
        return 1
    from .cli import run
    return run(sys.argv[1:])


def taskbar():
    """タスクバーで Python と別のアプリとして扱わせ、窓のアイコンを表示させる。窓を作る前に行わないと効かない。"""
    if sys.platform == "win32":
        import ctypes
        # 失敗しても Python のアイコンになるだけなので、結果は確かめない。
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("TableMaster.Gui"))


def gui_main():
    reason = obstacle(SHARED + ("PySide6",))
    if reason:
        sys.stderr.write(reason + "\n")
        return 1
    if "--check" in sys.argv:
        # コンソールのない pythonw で起動する前に、起動できるかどうかだけを確かめる。
        return 0
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from .gui import start
    from .gui.window import Window
    taskbar()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(ICON)))
    window = Window()
    sys.excepthook = window.unexpected
    if not start.begin(window, *sys.argv[1:2]):
        return 0
    return app.exec()
