"""参照のセルの入力中に、参照先の候補を示す一覧。入力は入力欄が受け取ったまま、一覧はキーを受け取らない。"""

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QListView

from . import theme
from .document import plain

LINES, LINE, WIDTH = 10, 20, 460


class Choices(QListView):
    class Model(QAbstractListModel):
        items = []

        def rowCount(self, parent=QModelIndex()):
            return 0 if parent.isValid() else len(self.items)

        def data(self, index, role=Qt.ItemDataRole.DisplayRole):
            return self.items[index.row()][1] if role == Qt.ItemDataRole.DisplayRole else None

    def __init__(self, sheet):
        super().__init__(sheet)
        self.sheet, self.every = sheet, []
        self.list = self.Model(self)
        self.setModel(self.list)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.clicked.connect(self.pick)
        self.hide()

    def recolor(self):
        self.setFont(self.sheet.normal)
        self.setStyleSheet(f"QListView {{ background:{theme.code('field')}; color:{theme.code('text')}; border:1px solid {theme.code('accent')};"
                           f" font-size:12px; }} QListView::item {{ padding:0 4px; height:{LINE}px; }}")

    def open(self, items, text=""):
        """items は、（キーの値、示す文字、比べる文字）の一覧。text を含むものだけを、キーの先頭が合うものから順に示す。"""
        word = plain(text)
        found = [item for item in items if word in item[2]] if word else items
        if word:
            found = [i for i in found if i[2].startswith(word)] + [i for i in found if not i[2].startswith(word)]
        self.list.beginResetModel()
        self.list.items = found
        self.list.endResetModel()
        if not found:
            self.hide()
            return
        self.place()
        self.show()
        self.raise_()

    def place(self):
        """入力欄の下に置く。下に収まらなければ、広いほうに置く。"""
        sheet, editor, items = self.sheet, self.sheet.editor, self.list.items
        metrics = QFontMetrics(sheet.normal)
        width = max((metrics.horizontalAdvance(item[1]) for item in items[:100]), default=0) + 34
        width = min(max(width, editor.width()), WIDTH, sheet.width())
        origin = sheet.viewport().mapTo(sheet, editor.pos())
        below, above = sheet.height() - origin.y() - editor.height(), origin.y()
        height = min(len(items), LINES) * LINE + 2
        down = height <= below or below >= above
        height = min(height, below if down else above)
        self.setGeometry(max(0, min(origin.x(), sheet.width() - width)), origin.y() + editor.height() if down else origin.y() - height, width, height)

    @property
    def chosen(self):
        """選んでいる候補。選んでいなければ None。"""
        row = self.currentIndex().row()
        return self.list.items[row] if self.isVisible() and row >= 0 else None

    def highlight(self, value):
        """今の値の候補を選んで、見える位置に出す。"""
        row = next((n for n, item in enumerate(self.list.items) if item[0] == value), None)
        if row is not None:
            index = self.list.index(row)
            self.setCurrentIndex(index)
            self.scrollTo(index, QListView.ScrollHint.PositionAtCenter)

    def move_(self, step):
        row = self.currentIndex().row()
        row = min(max(row + step, 0), len(self.list.items) - 1) if row >= 0 else 0 if step > 0 else len(self.list.items) - 1
        self.setCurrentIndex(self.list.index(row))

    def pick(self, index):
        self.setCurrentIndex(index)
        self.sheet.commit()

    def wheelEvent(self, event):
        super().wheelEvent(event)
        event.accept()
