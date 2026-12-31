"""システム行のセルを編集するポップアップ。

別の窓にすると日本語入力と前後関係の扱いが難しくなるため、主画面の中の部品として重ねる。
"""

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QFrame, QGridLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ..core import types
from ..core.tables import NAME
from .document import LABELS, UNKNOWN, write_value
from .forms import TypeForm, combo, targets
from .tips import attach

NAMES = "名前は、英字で始まる半角英数字と _ の 64 文字以内にしてください"


def difference(data, values):
    """今の設定から変わる項目だけ。"""
    return {k: v for k, v in values.items() if data.get(k) != v or type(data.get(k)) is bool != (type(v) is bool)}


class Memo(QPlainTextEdit):
    """Enter は確定に使うため、改行は Alt+Enter で入れる。"""

    def __init__(self, text, tip):
        super().__init__(text, tabChangesFocus=True, toolTip=tip)
        self.setFixedHeight(76)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier):
                self.insertPlainText("\n")
            else:
                event.ignore()
        else:
            super().keyPressEvent(event)


class Popup(QFrame):
    item = None

    def __init__(self, window, tab, column, cell, anchor):
        """cell は、カラムの最初の列。anchor は、窓の中での、システム行のセルの位置。"""
        super().__init__(window, objectName="popup")
        self.window_, self.tab, self.column, self.cell, self.anchor = window, tab, column, cell, anchor
        self.doc, self.table, self.data = tab.doc, tab.doc.table, column.data
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        title = self.data.get("displayName") or column.name
        layout.addWidget(QLabel(f"{LABELS[self.item]}　{title}", objectName="title", textFormat=Qt.TextFormat.PlainText))
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.shared = self.table.data.get("definition")
        if self.shared:
            self.form.addRow(QLabel(f"{self.shared} の定義を共有しています。変更は、共有元で行います。"))
            button = QPushButton(f"{self.shared} を開く", autoDefault=False, toolTip="共有元のテーブルをタブで開きます")
            button.clicked.connect(self.open_shared)
            self.form.addRow(button)
        else:
            self.build()
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.notice.setMinimumWidth(300)
        self.notice.hide()
        layout.addWidget(self.notice)
        hint = QLabel("Esc で閉じます" if self.shared else "Enter か外側のクリックで確定、Esc で取り消し", objectName="hint")
        layout.addWidget(hint)
        attach(self)
        QApplication.instance().installEventFilter(self)
        self.show()
        self.resized()
        self.raise_()
        first = next((w for w in self.findChildren(QWidget) if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.isVisibleTo(self)), self)
        first.setFocus()
        if isinstance(first, QLineEdit):
            first.selectAll()

    # ---- 種類ごとに決めること

    def build(self):
        raise NotImplementedError

    def problem(self):
        """確定できない理由。"""
        return ""

    def operations(self):
        raise NotImplementedError

    def set_column(self, values):
        values = difference(self.data, values)
        return [dict(op="SetColumn", table=self.table.name, name=self.column.name, values=values)] if values else []

    # ---- 開閉

    def resized(self):
        """中身に合わせた大きさで、セルの下に置く。窓からはみ出さないように寄せる。"""
        self.layout().activate()
        self.adjustSize()
        area = self.window_.rect().adjusted(4, 4, -4, -4)
        x, y = self.anchor.left(), self.anchor.bottom() + 1
        self.move(max(area.left(), min(x, area.right() - self.width())), max(area.top(), min(y, area.bottom() - self.height())))

    def fail(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self.resized()

    def finish(self):
        """確定する。誤りか取り消しがあれば、開いたまま偽を返す。"""
        if self.shared:
            self.dismiss()
            return True
        if text := self.problem():
            self.fail(text)
            return False
        items = self.operations()
        if items:
            self.fail("")
            # 確認の画面と重ならないように隠す
            self.hide()
            if not self.window_.submit(items, f"{LABELS[self.item]}の設定", self.tab, self.fail):
                self.show()
                self.raise_()
                self.setFocus()
                return False
            if hasattr(self.tab.sheet, "widen"):
                self.tab.sheet.widen()
        self.dismiss()
        return True

    def dismiss(self):
        QApplication.instance().removeEventFilter(self)
        self.window_.popup = None
        self.hide()
        self.deleteLater()
        if self.window_.sheet:
            self.window_.sheet.setFocus()
        self.window_.update_status()

    def open_shared(self):
        window, name = self.window_, self.shared
        self.dismiss()
        window.guard(lambda: window.open_table(name))

    def eventFilter(self, target, event):
        """外側のクリックで確定する。そのクリックは、ほかの操作には使わない。"""
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and isinstance(target, QWidget) and self.isVisible():
            if target.window() is self.window_ and target is not self and not self.isAncestorOf(target):
                self.window_.guard(self.finish)
                return True
        return False

    def focusNextPrevChild(self, forward):
        """Tab で、外の部品へ移らないようにする。"""
        chain = [w for w in self.findChildren(QWidget) if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.isVisibleTo(self) and w.isEnabled()
                 and not w.objectName().startswith("qt_")]
        if chain:
            now = next((n for n, w in enumerate(chain) if w.hasFocus()), -1 if forward else 0)
            chain[(now + (1 if forward else -1)) % len(chain)].setFocus(Qt.FocusReason.TabFocusReason)
        return True

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.window_.guard(self.finish)
        else:
            # 後ろの表に、キーを渡さない
            event.accept()


class TargetPopup(Popup):
    item = 0

    def build(self):
        self.target = targets(self.data.get("target"), self.table.target)
        self.form.addRow("出力先", self.target)

    def operations(self):
        return self.set_column(dict(target=self.target.currentData()))


class KeyLine:
    """1 つのキーの行。"""

    def __init__(self, popup, key, name=""):
        self.popup, self.key = popup, key
        self.own = popup.column.name
        self.others = [c for c in key.columns if c != self.own] if key else []
        self.primary, self.deleted = key.primary if key else not name, False
        inside = self.own in key.columns if key else bool(name)
        self.use = QCheckBox(checked=inside, toolTip="このカラムをキーに含めるか")
        self.name = QLabel("プライマリーキー") if self.primary else QLineEdit(key.name if key else name, maxLength=64, toolTip="キーの名前。コードから検索に使います")
        self.order = QSpinBox(minimum=1, maximum=len(self.others) + 1, toolTip="キーの中での順番",
                              value=key.columns.index(self.own) + 1 if key and inside else len(self.others) + 1)
        self.unique = QCheckBox("重複不可", checked=key.unique if key else self.primary, toolTip="同じ値のレコードを、問題として示します")
        self.parts = QLabel(textFormat=Qt.TextFormat.PlainText)
        self.remove = QPushButton("キーを削除", autoDefault=False)
        self.widgets = self.use, self.name, self.order, self.unique, self.parts, self.remove
        self.use.toggled.connect(self.sync)
        self.order.valueChanged.connect(self.sync)
        self.remove.clicked.connect(self.delete)
        self.sync()

    @property
    def columns(self):
        if self.deleted:
            return []
        place = self.order.value() - 1
        return [*self.others[:place], self.own, *self.others[place:]] if self.use.isChecked() else self.others

    def sync(self):
        on = self.use.isChecked()
        for widget in (self.name, self.order, self.unique):
            widget.setEnabled(on)
        self.remove.setEnabled(bool(self.key) and on or not self.primary and not self.key)
        self.parts.setText("、".join(self.columns))

    def delete(self):
        self.deleted = True
        for widget in self.widgets:
            widget.hide()
        self.popup.resized()

    def operation(self):
        columns, table = self.columns, self.popup.table.name
        old = self.key and (list(self.key.columns), self.key.unique, self.key.name)
        name = "" if self.primary else self.name.text().strip()
        if not columns and not old or old == (columns, self.unique.isChecked(), name):
            return None
        key = dict(columns=columns, unique=self.unique.isChecked()) if columns else None
        if self.primary:
            return dict(op="SetPrimaryKey", table=table, key=key)
        item = dict(op="SetSecondaryKey", table=table, name=old[2] if old else name, key=key)
        return item | (dict(to=name) if key and old and old[2] != name else {})


class KeyPopup(Popup):
    item = 1

    def build(self):
        self.grid = QGridLayout()
        for number, text in enumerate(("含める", "キー", "順番", "", "構成")):
            self.grid.addWidget(QLabel(text), 0, number)
        # フォームの行に入れると、後から加えた行の高さが足りなくなる
        self.layout().addLayout(self.grid)
        self.lines = []
        if self.table.single:
            self.form.addRow(QLabel("1 行だけのテーブルには、キーを設定できません。"))
            return
        if not self.table.primary:
            self.add(None)
        for key in self.table.keys:
            self.add(key)
        self.more = QPushButton("セカンダリーキーを追加", autoDefault=False, toolTip="このカラムを含む、新しいキーを加えます")
        self.more.clicked.connect(self.add_new)
        self.layout().addWidget(self.more)

    def add(self, key, name=""):
        line = KeyLine(self, key, name)
        self.lines.append(line)
        for number, widget in enumerate(line.widgets):
            self.grid.addWidget(widget, len(self.lines), number)
        return line

    def add_new(self):
        used = {k.name.lower() for k in self.table.keys} | {line.name.text().lower() for line in self.lines if not line.primary}
        base = f"by_{self.column.name}"[:60]
        name = next(n for n in (base, *(f"{base}{i}" for i in range(2, 999))) if n.lower() not in used)
        line = self.add(None, name)
        attach(self)
        for widget in line.widgets:
            # 配色を反映する前の寸法で並べると、文字の下が欠ける
            widget.show()
            widget.ensurePolished()
            widget.updateGeometry()
        self.resized()
        line.name.setFocus()
        line.name.selectAll()

    def problem(self):
        names = [line.name.text().strip() for line in self.lines if not line.primary and line.columns]
        if not all(NAME.fullmatch(n) for n in names):
            return NAMES
        return "同じ名前のキーがあります" if len({n.lower() for n in names}) < len(names) else ""

    def operations(self):
        items = [item for line in self.lines if (item := line.operation())]
        # 消したキーの名前を、ほかのキーで使えるようにする
        return sorted(items, key=lambda item: item["key"] is not None)


class NamePopup(Popup):
    item = 2

    def build(self):
        self.name = QLineEdit(self.column.name, maxLength=64, toolTip="コードで使う名前。変えると、ほかのテーブルからの参照も合わせて変わります")
        self.obsolete = QLineEdit(self.data.get("obsolete", ""), placeholderText="非推奨にする場合に入力", toolTip="理由や、代わりに使うものを書きます。コードにも含めます")
        self.obsolete.setMinimumWidth(300)
        self.form.addRow("名前", self.name)
        self.form.addRow("非推奨の文言", self.obsolete)

    def problem(self):
        return "" if NAME.fullmatch(self.name.text().strip()) else NAMES

    def operations(self):
        name, items = self.name.text().strip(), self.set_column(dict(obsolete=self.obsolete.text().strip() or None))
        if name != self.column.name:
            self.tab.sheet.rename(self.column.name, name)
            self.window_.follow_column(self.tab.name, self.column.name, name)
            items.append(dict(op="RenameColumn", table=self.table.name, name=self.column.name, to=name))
        return items


class TypePopup(Popup):
    item = 3

    def build(self):
        self.type = TypeForm(self.window_.session.catalog, self.data, self.column.type)
        self.type.resized = self.resized
        if lost := self.column.lost:
            note = QLabel(f"参照先の {lost['table']}.{lost['column']} がなくなりました。前の値は、{self.column.type} として残っています。\n型か参照先を選ぶと、入力できるようになります。",
                          objectName="warning", textFormat=Qt.TextFormat.PlainText)
            self.form.addRow(note)
        self.form.addRow(self.type)

    def problem(self):
        return self.type.problem()

    def operations(self):
        if self.type.kind.currentData() == UNKNOWN:
            return []
        values = self.type.values()
        if not self.column.lost:
            return self.set_column(values)
        # 残した型と同じ型を選んだ場合も、不明ではなくなる
        values = {k: v for k, v in values.items() if v is not None and k in ("type", "reference") or v != self.data.get(k) and k not in ("type", "reference")}
        return [dict(op="SetColumn", table=self.table.name, name=self.column.name, values=values)]


class CheckPopup(Popup):
    item = 4

    def build(self):
        column, kind = self.column, self.column.type
        self.low = self.high = self.limit = self.localize = None
        if kind in types.NUMBERS:
            low, high = column.range or (None, None)
            self.low, self.high = (QLineEdit(write_value(v), toolTip=tip) for v, tip in (
                (low, "入力できる最も小さい値。空なら制限しません"), (high, "入力できる最も大きい値。空なら制限しません")))
            self.form.addRow("最小", self.low)
            self.form.addRow("最大", self.high)
        if kind == "string":
            self.limit = QLineEdit(write_value(column.maximum_length), placeholderText="上限なし", toolTip="入力できる文字の数。空なら制限しません")
            self.form.addRow("文字数の上限", self.limit)
        if kind == "bool":
            self.default = combo([("なし", None), ("true", True), ("false", False)], column.default, "空欄のときに使う値")
        else:
            self.default = QLineEdit(write_value(column.default), placeholderText="なし",
                                     toolTip='空欄のときに使う値。長さ 0 の文字列は、"" と書きます' if kind == "string" else "空欄のときに使う値")
        self.form.addRow("既定値", self.default)
        if column.nullable and column.default is None:
            self.default.setEnabled(False)
            self.form.addRow("", QLabel("null を許すカラムには、既定値を設定できません"))
        if kind == "string" and not column.reference:
            self.localize = QCheckBox("ローカライズ対象", checked=bool(self.data.get("localize")), toolTip="翻訳するテキストとして、コードに印を付けます")
            self.form.addRow("", self.localize)

    def read(self):
        """変える項目。誤りがあれば ValueError を出す。"""
        def value(title, field):
            try:
                return self.doc.parse(self.cell, field.text())
            except ValueError as exc:
                raise ValueError(f"{title}: {exc}") from None
        result = {}
        if self.low:
            pair = [value("最小", self.low), value("最大", self.high)]
            result["range"] = None if pair == [None, None] else pair
        if self.limit:
            text = self.limit.text().strip()
            if text and (not text.isdecimal() or not 0 < int(text) < 1 << 31):
                raise ValueError("文字数の上限: 1 以上の整数を指定してください")
            result["maxLength"] = int(text) if text else None
        result["default"] = self.default.currentData() if self.column.type == "bool" else value("既定値", self.default)
        if self.localize:
            result["localize"] = self.localize.isChecked() or None
        return result

    def problem(self):
        try:
            self.read()
        except ValueError as exc:
            return str(exc)
        return ""

    def operations(self):
        return self.set_column(self.read())


class TitlePopup(Popup):
    item = 5

    def build(self):
        self.title = QLineEdit(self.data.get("displayName", ""), placeholderText=self.column.name,
                               toolTip="画面に示す名前。空なら、カラムの名前を示します")
        self.memo = Memo(self.data.get("description", ""), "カラムの説明。表示名にマウスを重ねると示します。改行は Alt+Enter で入れます")
        self.title.setMinimumWidth(300)
        self.form.addRow("表示名", self.title)
        self.form.addRow("説明", self.memo)

    def operations(self):
        return self.set_column(dict(displayName=self.title.text().strip() or None, description=self.memo.toPlainText().strip() or None))


POPUPS = (TargetPopup, KeyPopup, NamePopup, TypePopup, CheckPopup, TitlePopup)


def open_popup(window, tab, item, cell, rect):
    """rect は、表の中での、システム行のセルの位置。"""
    port = tab.sheet.viewport()
    seen = rect.intersected(port.rect())
    seen.moveTopLeft(port.mapTo(window, seen.topLeft() if not seen.isEmpty() else QPoint(0, 0)))
    return POPUPS[item](window, tab, tab.doc.cells[cell][0], cell, seen)
