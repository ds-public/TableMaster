"""ヘルプ。ソフトウェアの情報とライセンスを示し、付属のページを OS の既定のブラウザで開く。

流用元: TileMapMaster tile_map_master/gui/help.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
情報とライセンスの画面は、SpriteMaster と EventSceneMaster の help.py に合わせた。
"""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout

from .. import VERSION
from ..bootstrap import ICON
from ..core.problem import Problem
from . import theme
from .tips import Dialog

ROOT = Path(__file__).resolve().parents[2]
ICON_SIZE = 96
LICENSES = (("日本語（参考訳）", "LICENSE.ja.txt"), ("English", "LICENSE.txt"))


def open_page(name):
    path = ROOT / name
    if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        raise Problem("READ_FAILED", f"ページを開けません。{path}")


class About(Dialog):
    """名称、版、制作者、ライセンスを示す。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("このソフトウェアについて")
        icon, ratio = QLabel(), self.devicePixelRatioF()
        picture = QPixmap(str(ICON)).scaled(round(ICON_SIZE * ratio), round(ICON_SIZE * ratio), mode=Qt.TransformationMode.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        icon.setPixmap(picture)
        information = QVBoxLayout(spacing=4)
        for text, style in (("TableMaster", "font-size:26px; font-weight:bold;"), (f"Version {VERSION}", "font-size:14px;"),
                            ("人と AI が共同で、ゲームのテーブルデータを作るツール", "")):
            information.addWidget(QLabel(text, styleSheet=style))
        information.addSpacing(8)
        information.addWidget(QFrame(minimumHeight=1, maximumHeight=1, styleSheet=f"background:{theme.code('button_edge')};"))
        information.addSpacing(8)
        table = QGridLayout(horizontalSpacing=24, verticalSpacing=6)
        table.setColumnStretch(1, 1)
        for row, (title, text) in enumerate((("制作", "DS-Works"), ("ライセンス", "MIT"))):
            table.addWidget(QLabel(title), row, 0)
            table.addWidget(QLabel(text), row, 1)
        information.addLayout(table)
        information.addSpacing(10)
        information.addWidget(QLabel("Copyright (c) 2026 DS-Works", objectName="hint"))
        information.addStretch()
        whole = QHBoxLayout(spacing=28)
        whole.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        whole.addLayout(information, 1)
        buttons = QDialogButtonBox()
        close = buttons.addButton("閉じる", QDialogButtonBox.ButtonRole.AcceptRole)
        close.setToolTip("この画面を閉じます（Esc）")
        close.setDefault(True)
        self.license = buttons.addButton("ライセンス全文", QDialogButtonBox.ButtonRole.ActionRole)
        self.license.setToolTip("日本語の参考訳と、英語の原文を示します")
        self.license.setAutoDefault(False)
        self.license.clicked.connect(lambda: parent.run_dialog(License(self)))
        buttons.accepted.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 20)
        layout.setSpacing(20)
        layout.addLayout(whole)
        layout.addWidget(buttons)
        # 大きさを変えても示す内容は増えないため、固定する
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)


class License(Dialog):
    """ライセンス文を、言語ごとのタブで示す。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("MIT ライセンス")
        self.resize(680, 520)
        self.tabs = QTabWidget()
        for label, name in LICENSES:
            try:
                text = (ROOT / name).read_text("utf-8")
            except (OSError, UnicodeDecodeError):
                text = f"ライセンス文を読み込めません。\n{ROOT / name}"
            self.tabs.addTab(QPlainTextEdit(text, readOnly=True, toolTip="ライセンス文。効力を持つのは、英語の原文です"), label)
        buttons = QDialogButtonBox()
        buttons.addButton("閉じる", QDialogButtonBox.ButtonRole.RejectRole).setToolTip("この画面を閉じます（Esc）")
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)
