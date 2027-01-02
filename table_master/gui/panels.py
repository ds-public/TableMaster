"""表のまわりの部品。並べ替えと絞り込み、連番、検索と置換、表の上の帯。"""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
    QWidget)

from ..adapters.settings import SCALES
from ..core import records, types
from ..core.forms import DUPLICATE
from ..core.tables import TYPE
from . import document
from .tips import Dialog

# 絞り込みの一覧に示す値の数
CHOICES = 2000


def buttons(dialog, layout, accept="OK"):
    box = QDialogButtonBox()
    made = box.addButton(accept, QDialogButtonBox.ButtonRole.AcceptRole)
    box.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
    box.accepted.connect(dialog.finish)
    box.rejected.connect(dialog.reject)
    layout.addWidget(box) if isinstance(layout, QVBoxLayout) else layout.addRow(box)
    return made


class Arrange(Dialog):
    """1 つの列の、並べ替えと絞り込み。見た目だけを変える。"""

    def __init__(self, parent, doc, cell):
        super().__init__(parent)
        self.doc, self.cell = doc, cell
        self.setWindowTitle(f"{document.system(doc.table, doc.cells[cell][0], 5)[0]} 行の並べ替えと絞り込み")
        self.resize(320, 440)
        layout = QVBoxLayout(self)
        line = QHBoxLayout()
        self.up, self.down = (QPushButton(text, checkable=True, autoDefault=False, toolTip=tip) for text, tip in (
            ("▲ 昇順", "小さい順に示します。保存する順番は変えません"), ("▼ 降順", "大きい順に示します。保存する順番は変えません")))
        for button, other, descending in ((self.up, self.down, False), (self.down, self.up, True)):
            button.setChecked(doc.sort == (cell, descending))
            button.clicked.connect(lambda on, other=other: other.setChecked(False))
            line.addWidget(button)
        layout.addLayout(line)
        self.search = QLineEdit(placeholderText="値を探す", clearButtonEnabled=True, toolTip="入力した文字を含む値だけを、一覧に示します")
        layout.addWidget(self.search)
        self.every = QCheckBox("すべて選ぶ", toolTip="一覧に見えている値を、まとめて選ぶか、外します")
        layout.addWidget(self.every)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        self.notice = QLabel(objectName="warning", wordWrap=True)
        layout.addWidget(self.notice)
        rows, allowed = records.data(doc.table.rows), doc.filters.get(cell)
        # ほかの列の絞り込みで見えない値は、一覧に出さない
        others = {c: v for c, v in doc.filters.items() if c != cell}
        values = {}
        for row in rows:
            if all(doc.shown(row, c) in v for c, v in others.items()):
                values.setdefault(doc.shown(row, cell), doc.effective(row, cell))
        self.values = sorted(values, key=lambda text: (values[text] is None, values[text] if values[text] is not None else 0))
        self.checked = set(self.values) if allowed is None else allowed & values.keys()
        buttons(self, layout, "実行する").setToolTip("選んだ順番と値で、表の見え方を変えます。保存する順番は変えません")
        self.search.textChanged.connect(self.narrow)
        self.every.clicked.connect(self.check_all)
        self.list.itemChanged.connect(self.check)
        self.narrow("")

    def items(self):
        return [self.list.item(n) for n in range(self.list.count())]

    def narrow(self, text):
        """検索の対象はすべての値とし、一覧には先頭だけを示す。"""
        self.found = [value for value in self.values if text.casefold() in value.casefold()]
        self.fill()

    def fill(self):
        self.list.blockSignals(True)
        self.list.clear()
        for text in self.found[:CHOICES]:
            item = QListWidgetItem(text.split("\n")[0][:200])
            item.setData(Qt.ItemDataRole.UserRole, text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if text in self.checked else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.sync()

    def check(self, item):
        text = item.data(Qt.ItemDataRole.UserRole)
        self.checked = self.checked | {text} if item.checkState() == Qt.CheckState.Checked else self.checked - {text}
        self.sync()

    def check_all(self, on):
        self.checked = self.checked | set(self.found) if on else self.checked - set(self.found)
        self.fill()

    def chosen(self):
        """選んだ値。検索している間は、一致するものだけを対象とする。"""
        return self.checked & set(self.found)

    def sync(self):
        chosen = self.chosen()
        self.every.setChecked(bool(self.found) and len(chosen) == len(self.found))
        text = "値を 1 つ以上選んでください" if not chosen and self.values else ""
        self.notice.setText(text or (f"値が多いため、先頭の {CHOICES} 種類だけを示しています。検索は、すべての値を対象とします"
                                     if len(self.found) > CHOICES else ""))

    def finish(self):
        chosen = self.chosen()
        if self.values and not chosen:
            return
        if self.up.isChecked() or self.down.isChecked():
            self.doc.sort = self.cell, self.down.isChecked()
        elif self.doc.sort and self.doc.sort[0] == self.cell:
            self.doc.sort = None
        if len(chosen) == len(self.values):
            self.doc.filters.pop(self.cell, None)
        else:
            self.doc.filters[self.cell] = chosen
        self.accept()


class Sequence(Dialog):
    """連番の開始値と間隔。"""

    def __init__(self, parent, column, count, start=1):
        super().__init__(parent)
        self.setWindowTitle("連番を入力")
        self.column, self.count = column, count
        layout = QFormLayout(self)
        self.start, self.step = QLineEdit(str(start), toolTip="最初のセルに入れる値"), QLineEdit("1", toolTip="次のセルへ進むごとに足す値。負の値も使えます")
        layout.addRow("開始値", self.start)
        layout.addRow("間隔", self.step)
        self.notice = QLabel(wordWrap=True)
        self.notice.setMinimumWidth(300)
        layout.addRow(self.notice)
        self.accept_button = buttons(self, layout, "入力する")
        self.start.textChanged.connect(self.check)
        self.step.textChanged.connect(self.check)
        self.check()
        self.start.selectAll()

    def check(self):
        self.values = []
        try:
            read = lambda text: types.read_text(self.column.type if self.column.type in types.REALS else "long", text.strip())
            start, step = read(self.start.text()), read(self.step.text())
            self.values = [types.CHECKS[self.column.type](start + step * n) for n in range(self.count)]
            text = f"{self.count} 個: {document.write_value(self.values[0])} ～ {document.write_value(self.values[-1])}"
        except ValueError as exc:
            text = f"{exc}。"
        self.notice.setText(text)
        self.accept_button.setEnabled(bool(self.values))

    def finish(self):
        if self.values:
            self.accept()


class Scale(QComboBox):
    """行の縦幅の倍率。"""

    def __init__(self):
        super().__init__(toolTip="システム行とデータの行の高さを変えます。すべてのテーブルに共通です。表の上で Ctrl を押しながらホイールを回しても変えられます")
        for percent in SCALES:
            self.addItem(f"{percent} %", percent)
        self.setMaxVisibleItems(len(SCALES))

    def wheelEvent(self, event):
        # 通りすがりのホイールで変えない
        event.ignore()


class Bar(QWidget):
    """表の上の帯。システム行と無効な行の表示、行の縦幅、並べ替えと絞り込みの状態。1 行だけのテーブルでは、行の縦幅だけを示す。"""

    hide_changed = Signal(bool)
    fold_changed = Signal()
    stripe_changed = Signal(bool)
    scale_changed = Signal(int)
    fixed = Signal()
    cleared = Signal()

    def __init__(self, single=False):
        super().__init__(objectName="bar")
        # ボタンの有無で高さが変わると、表が動いて見える
        self.setFixedHeight(32)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        self.folding = QCheckBox("システム行をたたむ", toolTip="表示名の行だけを残します")
        self.hiding = QCheckBox("無効な行を隠す", toolTip="無効にした行を、表に示しません。データは変わりません")
        self.striping = QCheckBox("1 行ごとに色を変える", toolTip="有効な行の下地を、2 色で交互に示します。すべてのテーブルに共通です")
        self.scale = Scale()
        self.state = QLabel()
        self.fix = QPushButton("この順番で並べ替えを確定", toolTip="見えている並び順を、保存する順番にします。絞り込みで見えない行も、同じ規則で並べ替えます")
        self.clear = QPushButton("並べ替えと絞り込みを解除", toolTip="保存する順番で、すべての行を示します")
        self.amount = QLabel()
        for widget in (self.folding, self.hiding, self.striping, QLabel("行の縦幅"), self.scale, self.state, self.fix, self.clear):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            layout.addWidget(widget)
        layout.addStretch()
        layout.addWidget(self.amount)
        self.folding.clicked.connect(lambda: self.fold_changed.emit())
        self.hiding.toggled.connect(self.hide_changed)
        self.striping.clicked.connect(self.stripe_changed)
        self.scale.activated.connect(lambda index: self.scale_changed.emit(self.scale.itemData(index)))
        self.fix.clicked.connect(self.fixed)
        self.single = single
        if single:
            for widget in (self.folding, self.hiding, self.striping, self.state, self.fix, self.clear, self.amount):
                widget.hide()
        self.clear.clicked.connect(self.cleared)

    def refresh(self, doc):
        if self.single:
            return
        title = lambda cell: document.system(doc.table, doc.cells[cell][0], 5)[0] + ("" if doc.cells[cell][1] is None else f"[{doc.cells[cell][1]}]")
        parts = [f"並べ替え: {title(doc.sort[0])} {'▼' if doc.sort[1] else '▲'}"] if doc.sort else []
        parts += [f"絞り込み: {'、'.join(map(title, doc.filters))}"] if doc.filters else []
        self.state.setText("　".join(parts))
        self.fix.setVisible(bool(doc.sort) and doc.table.kind != TYPE and doc.cells[doc.sort[0]][1] is None)
        self.clear.setVisible(bool(parts))
        rows, repeated = records.data(doc.table.rows[n] for n in doc.order), len(doc.repeated)
        total, seen = len(records.data(doc.table.rows)), len(rows)
        off = sum(not records.enabled(row) for row in rows if DUPLICATE not in row)
        notes = "、".join([f"無効 {off}"] * bool(off) + [f"キーの重複 {repeated}"] * bool(repeated))
        self.amount.setText(("" if seen == total else f"{seen} / ") + f"{total} 行" + (f"（{notes}）" if notes else ""))
        self.hiding.blockSignals(True)
        self.hiding.setChecked(doc.hide_disabled)
        self.hiding.blockSignals(False)


class Finder(QWidget):
    """検索と置換。対象は、今のタブの見えている行。範囲を選んでいれば、すべて置換はその中だけとする。"""

    def __init__(self, window):
        super().__init__(objectName="bar")
        self.window_ = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 3)
        self.word, self.other = (QLineEdit(placeholderText=text, toolTip=tip) for text, tip in (
            ("検索する文字", "開いているテーブルの、見えている行から探します"), ("置き換える文字", "空なら、一致した文字を消します")))
        self.notice = QLabel()
        self.replacing = []
        for widget in (self.word, self.other):
            widget.setMaximumWidth(260)
        layout.addWidget(self.word)
        for text, tip, action, replacing in (
                ("前へ", "1 つ前の一致するセルへ移ります（Shift+Enter）", lambda: self.find(-1), False),
                ("次へ", "次の一致するセルへ移ります（Enter）", lambda: self.find(1), False),
                (None, "", None, True),
                ("置換", "選んでいるセルを置き換えて、次へ移ります", self.replace, True),
                ("すべて置換", "一致するすべてのセルを置き換えます。範囲を選んでいれば、その中だけを対象とします", self.replace_all, True)):
            widget = self.other if text is None else QPushButton(text, toolTip=tip, autoDefault=False)
            if action:
                widget.clicked.connect(action)
            if replacing:
                self.replacing.append(widget)
            layout.addWidget(widget)
        layout.addWidget(self.notice)
        layout.addStretch()
        close = QPushButton("✕", toolTip="検索を閉じます（Esc）")
        close.clicked.connect(self.close_)
        layout.addWidget(close)
        self.word.textChanged.connect(lambda _: self.notice.clear())
        self.hide()

    def open(self, replacing):
        for widget in self.replacing:
            widget.setVisible(replacing)
        self.notice.clear()
        self.show()
        self.word.setFocus()
        self.word.selectAll()

    def close_(self):
        self.hide()
        if self.window_.sheet:
            self.window_.sheet.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close_()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.other.hasFocus():
                self.replace()
            else:
                self.find(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
        else:
            super().keyPressEvent(event)

    def matches(self, sheet, row, column):
        if (label := sheet.heading(row)) is not None:
            return column == 0 and self.word.text().casefold() in label.casefold()
        record, cell = sheet.record(row, column)
        value = sheet.doc.value(record, cell)
        return value is not None and self.word.text().casefold() in sheet.doc.present(sheet.doc.cells[cell][0], value).casefold()

    @staticmethod
    def height_of(sheet):
        return sheet.rows() if sheet.doc.table.single else len(sheet.doc.order)

    def find(self, step):
        sheet = self.window_.sheet
        if not sheet or not self.word.text() or not self.window_.flush():
            return False
        rows, columns = self.height_of(sheet), sheet.columns()
        total = rows * columns
        start = sheet.current[0] * columns + sheet.current[1] if total else 0
        for n in range(1, total + 1):
            place = divmod((start + step * n) % total, columns)
            if self.matches(sheet, *place):
                sheet.select(*place)
                self.notice.clear()
                return True
        self.notice.setText("見つかりません")
        return False

    def changed(self, sheet, places):
        """{位置: 置き換えた値}。型に合わないものがあれば、理由を示して None を返す。"""
        pattern, result = re.compile(re.escape(self.word.text()), re.IGNORECASE), {}
        for place in places:
            if sheet.heading(place[0]) is not None or sheet.doc.locked(*sheet.at(*place)):
                continue
            record, cell = sheet.record(*place)
            text = sheet.doc.text(record, cell)
            if text == '""' and sheet.doc.value(record, cell) == "":
                continue
            new = pattern.sub(lambda _: self.other.text(), text)
            if new == text:
                continue
            try:
                # 文字がすべて消えた文字列は、空欄ではなく、長さ 0 の文字列とする
                result[place] = "" if new == "" and sheet.doc.cells[cell][0].type == "string" else sheet.doc.parse(cell, new)
            except ValueError as exc:
                sheet.select(*place)
                self.notice.setText(f"置き換えていません。型に合わなくなる値があります。{exc}。")
                return None
        return result

    def replace(self):
        sheet = self.window_.sheet
        if not sheet or not self.word.text() or not self.window_.flush():
            return
        if sheet.current[0] < self.height_of(sheet) and self.matches(sheet, *sheet.current):
            values = self.changed(sheet, [sheet.current])
            if values is None or values and not sheet.write(values, "置換"):
                return
        self.find(1)

    def replace_all(self):
        sheet = self.window_.sheet
        if not sheet or not self.word.text() or not self.window_.flush():
            return
        r0, r1, c0, c1 = sheet.region()
        places = sheet.places() if (r0, c0) != (r1, c1) else [(r, c) for r in range(self.height_of(sheet)) for c in range(sheet.columns())]
        values = self.changed(sheet, places)
        if values is not None and (not values or sheet.write(values, "置換")):
            self.notice.setText(f"{len(values)} 個のセルを置き換えました" if values else "見つかりません")
