"""ローカライズ対象の文字列の一覧。"""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout

from . import clipboard
from .document import plain, write_value
from .tips import Dialog

TITLES = ("テーブル", "キー", "カラム", "文字列")


class Model(QAbstractTableModel):
    def __init__(self, parent, items):
        super().__init__(parent)
        self.items = []
        for table, row, key, column, index, text in items:
            shown = (table, "、".join(map(write_value, key)) or f"{row} 行", column if index is None else f"{column}[{index}]", text)
            self.items.append((shown, plain("\n".join(shown)), (table, row, column, index)))
        self.found = self.items

    def narrow(self, text):
        self.beginResetModel()
        self.found = [item for item in self.items if plain(text) in item[1]]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.found)

    def columnCount(self, parent=QModelIndex()):
        return len(TITLES)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        return TITLES[section] if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.found[index.row()][0][index.column()].replace("\n", " ⏎ ")
        return self.found[index.row()][0][3] if role == Qt.ItemDataRole.ToolTipRole else None


class Texts(Dialog):
    def __init__(self, window, items):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("ローカライズ対象の一覧")
        self.resize(860, 560)
        layout = QVBoxLayout(self)
        self.search = QLineEdit(placeholderText="テーブル、キー、カラム、文字列で絞り込む", clearButtonEnabled=True, toolTip="入力した文字を含むものだけを示します")
        layout.addWidget(self.search)
        self.model = Model(self, items)
        self.list = QTableView(showGrid=False, wordWrap=False)
        self.list.setModel(self.model)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setTabKeyNavigation(False)
        self.list.verticalHeader().hide()
        self.list.verticalHeader().setDefaultSectionSize(22)
        self.list.horizontalHeader().setStretchLastSection(True)
        self.list.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column, width in enumerate((150, 110, 150)):
            self.list.setColumnWidth(column, width)
        layout.addWidget(self.list, 1)
        line = QHBoxLayout()
        self.amount = QLabel()
        line.addWidget(self.amount, 1)
        for text, run, tip in (("コピー", self.copy, "選んだ行を、タブ区切りで写します。選んでいなければ、見えているすべてを写します"),
                               ("セルを開く", self.go, "選んだ文字列のあるセルを開きます"), ("閉じる", self.reject, "")):
            button = QPushButton(text, autoDefault=False, toolTip=tip)
            button.clicked.connect(run)
            line.addWidget(button)
        layout.addLayout(line)
        self.search.textChanged.connect(self.narrow)
        self.list.activated.connect(lambda _: self.go())
        QShortcut(QKeySequence.StandardKey.Copy, self.list, self.copy, context=Qt.ShortcutContext.WidgetShortcut)
        self.narrow("")

    def narrow(self, text):
        self.model.narrow(text)
        self.amount.setText(f"{len(self.model.found)} 件" + (f"（全 {len(self.model.items)} 件）" if text else ""))

    def copy(self):
        rows = sorted(index.row() for index in self.list.selectionModel().selectedRows()) or range(len(self.model.found))
        lines = [list(self.model.found[row][0]) for row in rows]
        if lines:
            clipboard.store(lines, lines)
            self.amount.setText(f"{len(lines)} 件をコピーしました")

    def go(self):
        rows = self.list.selectionModel().selectedRows()
        if rows:
            table, row, column, index = self.model.found[rows[0].row()][2]
            self.accept()
            self.window_.guard(lambda: self.window_.goto(table, row, column, index))
