"""検査の結果の欄。選ぶと、該当するセルへ移る。"""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget

from . import theme

TITLES = ("種類", "テーブル", "場所", "内容")
WIDTHS = (60, 190, 210)


def where(problem):
    """行、カラム、配列の番号を並べた文字。"""
    place = problem.place
    column = place.get("column")
    if column and place.get("index") is not None:
        column += f"[{place['index']}]"
    return "　".join(filter(None, (f"{place['row']} 行" if "row" in place else "", column)))


class Model(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.items = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(TITLES)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        return TITLES[section] if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        problem, stops = self.items[index.row()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{problem}\n{'直すまで、エクスポートできません' if stops else 'このままでも、エクスポートできます'}"
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 0:
            return theme.color("error_mark" if stops else "caution_mark")
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return ("エラー" if stops else "警告", problem.place.get("table") or problem.place.get("file", ""), where(problem), str(problem))[index.column()]


class Inspection(QWidget):
    chosen = Signal(object)
    changed = Signal()  # 対象か、開いているかが変わった
    LEAST = 90  # 開いているときの、最小の高さ

    def __init__(self):
        super().__init__(objectName="bar")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.head = QWidget()
        self.head.setFixedHeight(30)
        line = QHBoxLayout(self.head)
        line.setContentsMargins(6, 2, 8, 2)
        self.fold = QPushButton(checkable=True, checked=True, toolTip="検査の結果の一覧をたたむか、開きます")
        self.fold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.amount = QLabel()
        self.whole = QCheckBox("プロジェクト全体", toolTip="すべてのテーブルを読み込んで調べます。オフの間は、開いているタブと、未保存のテーブルだけを調べます")
        self.whole.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        line.addWidget(self.fold)
        line.addWidget(self.amount)
        line.addStretch()
        line.addWidget(self.whole)
        self.tall = 180  # 開いているときの高さ
        self.model = Model(self)
        self.list = QTableView(showGrid=False, wordWrap=False)
        self.list.setModel(self.model)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setTabKeyNavigation(False)
        self.list.verticalHeader().hide()
        self.list.verticalHeader().setDefaultSectionSize(22)
        self.list.horizontalHeader().setStretchLastSection(True)
        self.list.horizontalHeader().setHighlightSections(False)
        self.list.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column, width in enumerate(WIDTHS):
            self.list.setColumnWidth(column, width)
        layout.addWidget(self.head)
        layout.addWidget(self.list, 1)
        self.list.clicked.connect(self.pick)
        self.list.activated.connect(self.pick)
        self.fold.toggled.connect(self.open_)
        self.whole.toggled.connect(lambda _: self.changed.emit())
        self.open_(True)

    def open_(self, on):
        if not on:
            self.tall = max(self.LEAST, self.height())
        self.fold.setText("▾ 検査の結果" if on else "▸ 検査の結果")
        self.list.setVisible(on)
        self.setMinimumHeight(self.LEAST if on else self.head.height())
        self.setMaximumHeight(16777215 if on else self.head.height())
        self.changed.emit()

    def show_(self, items):
        """items は、（問題、エクスポートを止めるか）の一覧。エラーを先に並べる。"""
        bar = self.list.verticalScrollBar()
        value = bar.value()
        errors = [item for item in items if item[1]]
        self.model.beginResetModel()
        self.model.items = errors + [item for item in items if not item[1]]
        self.model.endResetModel()
        bar.setValue(value)
        count = len(items) - len(errors)
        self.amount.setText(f"エラー {len(errors)}　警告 {count}" if items else "問題はありません")

    def pick(self, index):
        self.chosen.emit(self.model.items[index.row()][0])
