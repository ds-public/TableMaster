"""テーブルの作成、設定、複製と、カラムの追加、参照元の一覧のダイアログ。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from ..core import types
from ..core.tables import NAME
from .forms import TypeForm, combo, targets, titled
from .panels import buttons
from .system import NAMES, Memo, difference
from .tips import Dialog

MULTIPLE, CONSTANTS, SINGLE, SHARING = "複数の行", "列挙子（定数として出力）", "1 行だけ", "ほかのテーブルと同じ定義"
ENUM = dict(constants=dict(name="name", value="value"),
            columns=[dict(name="value", type="int", displayName="値"), dict(name="name", type="string", displayName="名前"),
                     dict(name="label", type="string", nullable=True, displayName="表示名", target="none")],
            primaryKey=dict(columns=["value"]), secondaryKeys=[dict(name="by_name", columns=["name"], unique=True)])


class Form(Dialog):
    """項目を入力し、操作列として適用するダイアログ。"""

    title, accept_text, label = "", "OK", ""

    def __init__(self, window):
        super().__init__(window)
        self.window_, self.session, self.catalog = window, window.session, window.session.catalog
        self.setWindowTitle(self.title)
        self.resize(460, 0)
        self.form = QFormLayout(self)
        self.build()
        self.notice = QLabel(objectName="warning", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.form.addRow(self.notice)
        self.accept_button = buttons(self, self.form, self.accept_text)

    def folders(self, value=""):
        """Tables/ の中のフォルダ。今あるものから選ぶか、新しい名前を書く。"""
        names = sorted({"/".join(self.session.folder(t)) for t in self.catalog.tables.values()} | {"", value}, key=str.lower)
        box = QComboBox(editable=True, toolTip="Tables/ の中のフォルダ。空なら直下に置きます。/ で区切ると、中のフォルダを指定できます")
        box.addItems(names)
        box.setCurrentText(value)
        return box

    def problem(self):
        return "" if NAME.fullmatch(self.name.text().strip()) else NAMES

    def finish(self):
        if text := self.problem():
            self.fail(text)
            return
        items = self.operations()
        if not items or self.window_.submit(items, self.label, None, self.fail):
            self.accept()

    def fail(self, text):
        self.notice.setText(text)


class NewTable(Form):
    title, accept_text, label = "新しいテーブル", "作成", "テーブルの作成"

    def __init__(self, window, folder=""):
        self.place = folder
        super().__init__(window)

    def build(self):
        self.name = QLineEdit(maxLength=64, placeholderText="例: Item", toolTip="コードとファイルで使う名前")
        self.shown = QLineEdit(placeholderText="例: アイテム")
        self.folder = self.folders(self.place)
        self.kind = combo([(k, k) for k in (MULTIPLE, CONSTANTS, SINGLE, SHARING)])
        sources = [t for t in self.catalog.tables.values() if self.catalog.usable(t.name) and "definition" not in t.data]
        self.source = combo([(titled(t), t.name) for t in sorted(sources, key=lambda t: t.name.lower())], None, "カラムとキーを共有するテーブル")
        self.target = targets("shared")
        self.memo = Memo("", "テーブルの説明。改行は Alt+Enter で入れます")
        for text, widget in (("名前", self.name), ("表示名", self.shown), ("フォルダ", self.folder), ("種類", self.kind),
                             ("定義の共有元", self.source), ("出力先", self.target), ("説明", self.memo)):
            self.form.addRow(text, widget)
        self.kind.currentIndexChanged.connect(self.sync)
        self.sync()

    def sync(self):
        self.form.setRowVisible(self.source, self.kind.currentData() == SHARING)

    def problem(self):
        if self.kind.currentData() == SHARING and self.source.currentData() is None:
            return "定義を共有できるテーブルがありません"
        return super().problem()

    def operations(self):
        kind = self.kind.currentData()
        data = {MULTIPLE: dict(columns=[dict(name="id", type="int")], primaryKey=dict(columns=["id"])), CONSTANTS: ENUM,
                SINGLE: dict(rowMode="single", columns=[dict(name="value", type="int")]), SHARING: dict(definition=self.source.currentData())}[kind]
        head = dict(displayName=self.shown.text().strip(), description=self.memo.toPlainText().strip())
        # 1 行だけのテーブルは、はじめから 1 行を持たせ、空欄を検査で示す
        rows = dict(rows=[{}]) if kind == SINGLE or kind == SHARING and self.catalog.tables[data["definition"]].single else {}
        self.made = self.name.text().strip()
        return [dict(op="CreateTable", table=self.made, folder=self.folder.currentText().strip().strip("/"),
                     data={k: v for k, v in head.items() if v} | dict(target=self.target.currentData()) | data | rows)]


class CopyTable(Form):
    title, accept_text, label = "テーブルの複製", "複製", "テーブルの複製"

    def __init__(self, window, table):
        self.table = table
        super().__init__(window)

    def build(self):
        used = {n.lower() for n in (*self.catalog.tables, *self.catalog.broken)}
        name = next(n for n in (f"{self.table.name[:58]}{i}" for i in range(2, 9999)) if n.lower() not in used)
        self.name = QLineEdit(name, maxLength=64)
        self.folder = self.folders("/".join(self.session.folder(self.table)))
        self.only = QCheckBox("定義だけを複製する", toolTip="レコードを含めません")
        self.form.addRow("元のテーブル", QLabel(titled(self.table), textFormat=Qt.TextFormat.PlainText))
        self.form.addRow("新しい名前", self.name)
        self.form.addRow("フォルダ", self.folder)
        self.form.addRow("", self.only)

    def operations(self):
        self.made = self.name.text().strip()
        return [dict(op="DuplicateTable", table=self.table.name, to=self.made, folder=self.folder.currentText().strip().strip("/"),
                     definitionOnly=self.only.isChecked())]


class TableSettings(Form):
    title, accept_text, label = "テーブルの設定", "設定する", "テーブルの設定"

    def __init__(self, window, table):
        self.table = table
        super().__init__(window)

    def build(self):
        table, data = self.table, self.table.data
        self.place = "/".join(self.session.folder(table))
        self.name = QLineEdit(table.name, maxLength=64, toolTip="コードとファイルで使う名前。変えると、ほかのテーブルからの参照も合わせて変わります")
        self.shown = QLineEdit(data.get("displayName", ""), placeholderText=table.name)
        self.folder = self.folders(self.place)
        self.target = targets(table.target)
        self.obsolete = QLineEdit(data.get("obsolete", ""), placeholderText="非推奨にする場合に入力")
        self.memo = Memo(data.get("description", ""), "テーブルの説明。改行は Alt+Enter で入れます")
        others = [t for t in self.catalog.tables.values() if t.name != table.name and "definition" not in t.data and self.catalog.usable(t.name)]
        self.source = combo([("共有しない", None), *((titled(t), t.name) for t in sorted(others, key=lambda t: t.name.lower()))], data.get("definition"),
                            "選ぶと、このテーブルのカラムとキーを捨てて、共有元に従います")
        self.mode = combo([("複数の行", None), ("1 行だけ", "single")], "single" if table.single else None)
        constants = table.constants or {}
        columns = lambda kinds: [(c.name, c.name) for c in table.columns if c.type in kinds and table.unique_alone(c.name)]
        self.constant = combo([("しない", None), *columns(("string",))], constants.get("name"),
                              "列挙子として使うテーブルで、定数の名前のカラムを選びます。文字列の、重複不可のキーに限ります")
        self.value = combo(columns(tuple(types.INTEGERS)), constants.get("value"), "定数の値のカラム。整数の、重複不可のキーに限ります")
        for text, widget in (("名前", self.name), ("表示名", self.shown), ("フォルダ", self.folder), ("出力先", self.target),
                             ("非推奨の文言", self.obsolete), ("説明", self.memo), ("定義の共有元", self.source), ("行数", self.mode),
                             ("定数として出力", self.constant), ("定数の値", self.value)):
            self.form.addRow(text, widget)
        self.source.currentIndexChanged.connect(self.sync)
        self.constant.currentIndexChanged.connect(self.sync)
        self.sync()

    def sync(self):
        # 共有している間の行数と定数は、共有元で決まる
        own = self.source.currentData() is None and "definition" not in self.table.data
        for widget in (self.mode, self.constant):
            widget.setEnabled(own)
        self.value.setEnabled(own and self.constant.currentData() is not None)

    def problem(self):
        if self.value.isEnabled() and self.value.currentData() is None:
            return "定数の値にできるカラムがありません。整数のカラムを、重複不可のキーにしてください"
        return super().problem()

    def operations(self):
        table, name = self.table, self.name.text().strip()
        folder = self.folder.currentText().strip().strip("/")
        items = [dict(op="RenameTable", table=table.name, to=name)] if name != table.name else []
        items += [dict(op="MoveTable", table=name, folder=folder)] if folder != self.place else []
        now = table.data | dict(target=table.target, rowMode="single" if table.single else None)
        values = dict(displayName=self.shown.text().strip() or None, description=self.memo.toPlainText().strip() or None,
                      obsolete=self.obsolete.text().strip() or None, target=self.target.currentData(), definition=self.source.currentData())
        if self.mode.isEnabled():
            constant = self.constant.currentData()
            values |= dict(rowMode=self.mode.currentData(), constants=constant and dict(name=constant, value=self.value.currentData()))
        values = difference(now, values)
        return items + ([dict(op="SetTable", table=name, values=values)] if values else [])


class NewColumn(Form):
    title, accept_text, label = "カラムの追加", "追加", "カラムの追加"

    def __init__(self, window, table, after):
        """after は、すぐ前になるカラム。None なら末尾に加える。"""
        self.table, self.after = table, after
        super().__init__(window)

    def build(self):
        names = [c.name for c in self.table.columns]
        self.name = QLineEdit(maxLength=64, placeholderText="例: price", toolTip="コードで使う名前")
        self.shown = QLineEdit(placeholderText="例: 価格")
        self.type = TypeForm(self.catalog, {})
        start = names.index(self.after) + 1 if self.after in names else len(names)
        self.before = combo([*((f"{n} の前", n) for n in names), ("末尾", None)], names[start] if start < len(names) else None)
        self.form.addRow("名前", self.name)
        self.form.addRow("表示名", self.shown)
        self.form.addRow(self.type)
        self.form.addRow("位置", self.before)

    def problem(self):
        return super().problem() or self.type.problem()

    def operations(self):
        shown, before = self.shown.text().strip(), self.before.currentData()
        column = dict(name=self.name.text().strip(), displayName=shown or None) | self.type.values()
        self.made = column["name"]
        item = dict(op="AddColumn", table=self.table.name, column={k: v for k, v in column.items() if v is not None})
        return [item | (dict(before=before) if before else {})]


class CopyColumn(Form):
    title, accept_text, label = "カラムの複製", "複製", "カラムの複製"

    def __init__(self, window, table, column):
        self.table, self.column = table, column
        super().__init__(window)

    def build(self):
        used = {c.name.lower() for c in self.table.columns}
        self.name = QLineEdit(next(n for n in (f"{self.column.name[:58]}{i}" for i in range(2, 9999)) if n.lower() not in used), maxLength=64)
        self.only = QCheckBox("設定だけを複製する", toolTip="レコードの値を写しません")
        self.form.addRow("元のカラム", QLabel(self.column.name))
        self.form.addRow("新しい名前", self.name)
        self.form.addRow("", self.only)

    def operations(self):
        self.made, names = self.name.text().strip(), [c.name for c in self.table.columns]
        place = names.index(self.column.name) + 1
        item = dict(op="AddColumn", table=self.table.name, column=self.column.canonical() | dict(name=self.made))
        items, groups = [item | (dict(before=names[place]) if place < len(names) else {})], {}
        if not self.only.isChecked():
            for number, row in enumerate(self.table.rows, 1):
                if (value := row.get(self.column.name)) is not None:
                    groups.setdefault(repr(value), (value, []))[1].append(number)
        return items + [dict(op="SetCells", table=self.table.name, rows=rows, values={self.made: value}) for value, rows in groups.values()]


class Places(Dialog):
    """参照元の一覧。選ぶと、その場所を開く。"""

    def __init__(self, window, title, places):
        """places は、（テーブル、カラム、行番号、キー）の一覧。行番号とキーは None でもよい。"""
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle(title)
        self.resize(560, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{len(places)} 件あります。選ぶと、その場所を開きます。" if places else "参照元はありません。"))
        self.list = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self.list.setHeaderLabels(["テーブル", "カラム", "行", "キー"])
        for place in places:
            table, column, row, key = place
            item = QTreeWidgetItem([table, column, "" if row is None else str(row), "、".join(map(str, key or ()))])
            item.setData(0, Qt.ItemDataRole.UserRole, place)
            self.list.addTopLevelItem(item)
        for number, width in enumerate((180, 160, 60)):
            self.list.setColumnWidth(number, width)
        self.list.itemActivated.connect(self.pick)
        self.list.itemClicked.connect(self.pick)
        layout.addWidget(self.list)
        self.setVisible(False)

    def pick(self, item, _=0):
        table, column, row, _ = item.data(0, Qt.ItemDataRole.UserRole)
        self.accept()
        self.window_.guard(lambda: self.window_.goto(table, row, column))
