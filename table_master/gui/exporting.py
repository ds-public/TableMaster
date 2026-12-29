"""エクスポートの設定と実行のダイアログ。"""

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton

from ..core.tables import OUTPUTS
from ..core.validation import TITLES
from .panels import buttons
from .qt_dialogs import FileDialog
from .tips import Dialog


class Export(Dialog):
    def __init__(self, window):
        super().__init__(window)
        self.window_, self.root = window, window.session.root
        self.now = window.session.project.settings["export"]
        self.setWindowTitle("エクスポート")
        self.resize(560, 0)
        form = QFormLayout(self)
        self.targets, self.folders = {}, {}
        for target in OUTPUTS:
            check = self.targets[target] = QCheckBox(f"{TITLES[target]}用", checked=True, toolTip=f"{TITLES[target]}に出力するカラムと、共用のカラムを出力します")
            field = self.folders[target] = QLineEdit(self.now[target], toolTip="プロジェクトのフォルダからの相対パス。プロジェクトの設定として保存します")
            button = QPushButton("参照…", autoDefault=False)
            button.clicked.connect(lambda _, target=target: self.browse(target))
            line = QHBoxLayout()
            line.addWidget(field, 1)
            line.addWidget(button)
            form.addRow(check, line)
            check.toggled.connect(self.check)
        self.compress = QCheckBox("圧縮する", checked=self.now["compress"], toolTip="ファイルを小さくします。プロジェクトの設定として保存します")
        form.addRow("", self.compress)
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        form.addRow(self.notice)
        self.accept_button = buttons(self, form, "エクスポート")

    def check(self):
        self.accept_button.setEnabled(any(box.isChecked() for box in self.targets.values()))

    def browse(self, target):
        place = Path(os.path.abspath(self.root / self.folders[target].text()))
        while not place.is_dir():
            place = place.parent
        picked = FileDialog.getExistingDirectory(self, f"{TITLES[target]}用のフォルダを選ぶ", str(place))
        if not picked:
            return
        try:
            self.folders[target].setText(Path(os.path.relpath(picked, self.root)).as_posix())
            self.notice.setText("")
        except ValueError:
            self.notice.setText("プロジェクトと同じドライブのフォルダを選んでください")

    def values(self):
        """今の設定から変わる項目。"""
        found = {target: field.text().strip() for target, field in self.folders.items()} | dict(compress=self.compress.isChecked())
        return {key: value for key, value in found.items() if value != self.now[key]}

    def finish(self):
        if empty := next((TITLES[t] for t, field in self.folders.items() if not field.text().strip()), None):
            self.notice.setText(f"{empty}用のフォルダを指定してください")
            return
        self.notice.setText("")
        if self.window_.export([t for t in OUTPUTS if self.targets[t].isChecked()], self.values(), self.notice.setText):
            self.accept()
