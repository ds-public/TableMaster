"""カラムの型と参照先を選ぶ部品。システム行のポップアップと、カラムの追加で共用する。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QSpinBox, QWidget

from ..core import tables, types
from ..core.tables import TYPE
from .document import TARGETS, UNKNOWN

ENUM, REFERENCE = "列挙子", "参照"


def combo(items, value=None, tip=""):
    """items は、（示す文字、値）の一覧。"""
    box = QComboBox(toolTip=tip)
    fill(box, items, value)
    return box


def fill(box, items, value=None):
    """選択肢を入れ替える。value がなければ、先頭を選ぶ。"""
    box.blockSignals(True)
    box.clear()
    for text, data in items:
        box.addItem(text, data)
    box.setCurrentIndex(max(0, next((n for n, (_, data) in enumerate(items) if data == value), 0)) if items else -1)
    box.blockSignals(False)


def targets(value, inherit=None):
    """出力先の選択肢。inherit は、テーブルに従う場合の出力先。"""
    items = [(text, name) for name, text in TARGETS.items()]
    if inherit is not None:
        items.insert(0, (f"テーブルに従う（{TARGETS[inherit]}）", None))
    return combo(items, value, "どのデータに含めるか。サーバー用は、クライアントのデータに含めません")


# テーブルの種類と、画面に示す名前
KINDS = {tables.ENUM: "定数（列挙子）", TYPE: "型だけを定義（値を持たない）", tables.READ_ONLY: "読み出し専用（マスターデータ）", tables.READ_WRITE: "読み書き可能（ユーザーデータ）"}


def titled(table):
    title = table.data.get("name")
    return f"{table.name}　{title}" if title else table.name


class TypeForm(QWidget):
    """型、参照先、null 許容、配列。"""

    def __init__(self, catalog, data, resolved=None):
        """data は、今のカラムの設定。resolved は、今の実際の型。"""
        super().__init__()
        self.catalog = catalog
        self.resized = None  # 示す行が変わったときに呼ぶ関数
        self.tables = {name: [c.name for c in table.columns if table.unique_alone(c.name)]
                       for name, table in catalog.tables.items() if catalog.usable(name) and table.kind != TYPE}
        self.tables = {name: columns for name, columns in self.tables.items() if columns}
        self.enums = {name: catalog.tables[name].constants for name in self.tables if catalog.tables[name].constants}
        reference = data.get("reference") or {}
        name = reference.get("table")
        enum = name in self.enums and reference == self.enum(name)
        kind = (ENUM if enum else REFERENCE) if reference else data.get("type", "int")
        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        kind = UNKNOWN if data.get("lostReference") else kind
        self.kind = combo([*([(UNKNOWN, UNKNOWN)] if kind == UNKNOWN else []), *((t, t) for t in types.TYPES), (ENUM, ENUM), (REFERENCE + "（ほかのテーブルのレコード）", REFERENCE)], kind,
                          "値の種類。参照と列挙子では、値を一覧から選べます")
        self.kind.setMaxVisibleItems(20)
        self.table = combo((), None, "値を選ぶ先のテーブル")
        self.column = combo((), None, "保存する値のカラム。1 つのカラムだけのユニークなキーから選びます")
        self.display = combo((), None, "画面で値に添えて示すカラム。保存する値は変わりません")
        self.nullable = QCheckBox("null を許す", checked=bool(data.get("nullable")), toolTip="空欄を、値なしとして出力します")
        self.array = QCheckBox("配列にする", checked=bool(data.get("length")), toolTip="1 つのレコードに、同じ型の値を並べて持たせます")
        self.length = QSpinBox(minimum=1, maximum=64, value=data.get("length") or 2, toolTip="要素の数。固定です")
        line = QHBoxLayout()
        line.addWidget(self.array)
        line.addWidget(self.length)
        line.addStretch()
        self.result = QLabel()
        layout.addRow("型", self.kind)
        layout.addRow("テーブル", self.table)
        layout.addRow("カラム", self.column)
        layout.addRow("表示に使うカラム", self.display)
        layout.addRow("", self.result)
        layout.addRow("", self.nullable)
        layout.addRow("", line)
        self.layout_ = layout
        self.first = reference, resolved
        self.kind.currentIndexChanged.connect(self.choose_kind)
        self.table.currentIndexChanged.connect(self.choose_table)
        self.column.currentIndexChanged.connect(self.sync)
        self.array.toggled.connect(self.sync)
        self.choose_kind()

    def enum(self, name):
        constants = self.enums[name]
        return dict(table=name, column=constants["value"], display=constants["name"])

    def choose_kind(self):
        """選べるテーブルを、種類に合わせる。"""
        kind = self.kind.currentData()
        names = {ENUM: self.enums, REFERENCE: self.tables}.get(kind, ())
        value = self.table.currentData() or self.first[0].get("table")
        fill(self.table, [(titled(self.catalog.tables[n]), n) for n in sorted(names, key=str.lower)], value)
        self.choose_table()

    def choose_table(self):
        name, before = self.table.currentData(), self.first[0]
        if name is None:
            fill(self.column, ())
            fill(self.display, ())
        else:
            table, same = self.catalog.tables[name], before.get("table") == name
            fill(self.column, [(c, c) for c in self.tables[name]], before.get("column") if same else None)
            guess = next((c.name for c in table.columns if c.type == "string" and not c.length and c.name != self.column.currentData()), None)
            fill(self.display, [("なし", None), *((c.name, c.name) for c in table.columns if not c.length)], before.get("display") if same else guess)
        self.sync()

    def sync(self):
        kind = self.kind.currentData()
        for widget, on in ((self.table, kind in (ENUM, REFERENCE)), (self.column, kind == REFERENCE), (self.display, kind == REFERENCE),
                           (self.result, kind in (ENUM, REFERENCE))):
            self.layout_.setRowVisible(widget, on)
        self.length.setEnabled(self.array.isChecked())
        name, found = self.table.currentData(), self.reference()
        self.result.setText(f"実際の型: {self.catalog.tables[name].column[found['column']].type}" if found else
                            "列挙子のテーブルがありません" if kind == ENUM else "参照できるテーブルがありません")
        if self.resized:
            self.resized()

    def reference(self):
        kind, name = self.kind.currentData(), self.table.currentData()
        if kind not in (ENUM, REFERENCE) or name is None:
            return None
        if kind == ENUM:
            return self.enum(name)
        display = self.display.currentData()
        return dict(table=name, column=self.column.currentData()) | (dict(display=display) if display else {})

    def problem(self):
        return "参照先のテーブルを選んでください" if self.kind.currentData() in (ENUM, REFERENCE) and not self.reference() else ""

    def values(self):
        """カラムの設定。消す項目は None とする。"""
        found = self.reference()
        return dict(type=None if found else self.kind.currentData(), reference=found, length=self.length.value() if self.array.isChecked() else None,
                    nullable=self.nullable.isChecked() or None)
