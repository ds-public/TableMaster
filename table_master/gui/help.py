"""ヘルプ。付属のマニュアルとリリースノートを、OS の既定のブラウザで開く。

流用元: TileMapMaster tile_map_master/gui/help.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
"""

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ..core.problem import Problem

ROOT = Path(__file__).resolve().parents[2]


def open_page(name):
    path = ROOT / name
    if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        raise Problem("READ_FAILED", f"ページを開けません。{path}")
