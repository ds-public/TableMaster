"""テーブルとグループの追加と設定、テーブルの複製、カラムの追加、参照元の一覧のダイアログ。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from ..core import groups, records, types
from ..core.tables import CHECK_ITEMS, ENUM, NAME, READ_ONLY, TYPE
from .forms import KINDS, TypeForm, combo, fill, targets, titled
from .panels import buttons
from .system import NAMES, Memo, difference
from .tips import about, Dialog

IDS = "ID は、英字で始まる半角英数字と _ の 64 文字以内にしてください"
ROW_MODES = [("複数の行", None), ("1 行だけ", "single")]
ENUM_DATA = dict(constants=dict(name="name", value="value"),
            columns=[dict(name="value", type="int", displayName="値"), dict(name="name", type="string", displayName="名前"),
                     dict(name="label", type="string", nullable=True, displayName="表示名", target="none")],
            primaryKey=dict(columns=["value"]), secondaryKeys=[dict(name="by_name", columns=["name"], unique=True)])


class Form(Dialog):
    """項目を入力し、操作列として適用するダイアログ。"""

    title, accept_text, label = "", "OK", ""
    rule = IDS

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
        """グループの ID。今あるものから選ぶか、新しい ID を書く。"""
        box = QComboBox(editable=True, toolTip="グループの ID（フォルダ名）。空なら、どのグループにも入れません。新しい ID を書くと、グループを加えます。グループの中のグループは、/ で区切ります")
        box.addItems(["", *groups.known(self.catalog)])
        box.setCurrentText(value)
        return box

    def problem(self):
        return "" if NAME.fullmatch(self.name.text().strip()) else self.rule

    def finish(self):
        if text := self.problem():
            self.fail(text)
            return
        items = self.operations()
        if not items or self.window_.submit(items, self.label, None, self.fail):
            self.accept()

    def fail(self, text):
        self.notice.setText(text)


def written(kind):
    """ファイルに書く種類。既定の種類と、constants で決まる列挙子は書かない。"""
    return None if kind in (ENUM, READ_ONLY) else kind


class TableForm(Form):
    """テーブルの種類と行数と、定義の共有元の関わりを扱う。"""

    def kind_fields(self, kind, single):
        self.kind = combo((), None, "")
        about(self.kind, "テーブルの使い方。コードの作られ方が変わります\n・定数（列挙子）: 名前と番号の一覧\n・型だけを定義: 汎用のデータの型。キー、検査、値は使いません\n"
                         "・読み出し専用: ゲーム中に変わらないデータ。1 行だけなら、定数の定義に使います\n・読み書き可能: ゲーム中に変わるデータ。行は初期値です")
        self.mode = combo(ROW_MODES, "single" if single else None)
        about(self.mode, "1 行だけのテーブルは、設定値などを縦に並べて編集します")
        self.picked = kind, "single" if single else None  # 共有元や列挙子に合わせる前に、選んでいた種類と行数

    def base(self):
        """種類と行数を決める共有元。なければ None。"""
        return self.catalog.tables.get(self.source.currentData())

    def sync_kind(self):
        """選べる種類と行数を、定義の共有元に合わせる。"""
        base, (kind, mode) = self.base(), self.picked
        enum = bool(base and base.constants)
        names = [ENUM] if enum else [k for k in KINDS if not base or k != ENUM]
        fill(self.kind, [(KINDS[k], k) for k in names], ENUM if enum else kind if kind in names else READ_ONLY)
        self.kind.setEnabled(not enum)
        chosen = self.kind.currentData()
        fill(self.mode, ROW_MODES, ("single" if base.single else None) if base else None if chosen == ENUM else mode)
        self.mode.setEnabled(not base and chosen != ENUM)
        self.mode.setToolTip("定義の共有元の設定に従います" if base else "定数（列挙子）のテーブルは、複数の行だけです" if chosen == ENUM else "")

    def pick_kind(self):
        self.picked = self.kind.currentData(), self.picked[1]
        self.sync()

    def pick_mode(self):
        self.picked = self.picked[0], self.mode.currentData()
        self.sync()

    def watch(self):
        self.kind.currentIndexChanged.connect(self.pick_kind)
        self.mode.currentIndexChanged.connect(self.pick_mode)
        self.source.currentIndexChanged.connect(self.sync)
        self.sync()

    def sync(self):
        self.sync_kind()


class NewTable(TableForm):
    title, accept_text, label = "テーブルを追加", "追加", "テーブルの追加"

    def __init__(self, window, folder=""):
        self.place = folder
        super().__init__(window)

    def build(self):
        self.name = QLineEdit(maxLength=64, placeholderText="例: Item", toolTip="ID。英字で始まる半角英数字と _ で書きます。ファイル名と、コードの中の名前になります")
        self.shown = QLineEdit(placeholderText="例: アイテム", toolTip="画面に示す名前。空なら、ID をそのまま示します")
        self.folder = self.folders(self.place)
        self.kind_fields(READ_ONLY, False)
        sources = [t for t in self.catalog.tables.values() if self.catalog.usable(t.name) and "definition" not in t.data]
        self.source = combo([("共有しない", None), *((titled(t), t.name) for t in sorted(sources, key=lambda t: t.name.lower()))], None,
                            "選ぶと、そのテーブルと同じカラムとキーを使います")
        self.target = targets("shared")
        self.memo = Memo("", "テーブルの説明。一覧でマウスを重ねると示します。改行は Alt+Enter で入れます")
        for text, widget in (("ID", self.name), ("表示名", self.shown), ("説明", self.memo), ("グループ", self.folder), ("種類", self.kind),
                             ("行数", self.mode), ("定義の共有元", self.source), ("出力先", self.target)):
            self.form.addRow(text, widget)
        self.watch()

    def operations(self):
        kind, single, source = self.kind.currentData(), self.mode.currentData() is not None, self.source.currentData()
        data = (dict(definition=source) if source else ENUM_DATA if kind == ENUM else
                dict(rowMode="single", columns=[dict(name="value", type="int")]) if single else
                dict(columns=[dict(name="id", type="int")]) | ({} if kind == TYPE else dict(primaryKey=dict(columns=["id"]))))
        head = dict(name=self.shown.text().strip(), memo=self.memo.toPlainText().strip(), kind=written(kind))
        # 1 行だけのテーブルは、はじめから 1 行を持たせ、空欄を検査で示す
        rows = dict(rows=[{}]) if single and kind != TYPE else {}
        self.made = self.name.text().strip()
        return [dict(op="CreateTable", table=self.made, folder=self.folder.currentText().strip().strip("/"),
                     data={k: v for k, v in head.items() if v} | dict(target=self.target.currentData()) | data | rows)]


class NewGroup(Form):
    title, accept_text, label = "グループを追加", "追加", "グループの追加"

    def __init__(self, window, group="", outer=""):
        """group は設定するグループ、outer は加える場所のグループ。"""
        self.group, self.outer = group, groups.parent(group) if group else outer
        super().__init__(window)

    def build(self):
        info = groups.info(self.catalog, self.group)
        self.name = QLineEdit(groups.leaf(self.group), placeholderText="例: Enums",
                              toolTip="グループの ID。Tables/ の中のフォルダ名になります")
        choices = [g for g in groups.known(self.catalog) if not self.group or not groups.under(g, self.group)]
        self.place = combo([("（なし）", ""), *((groups.path(self.catalog, g), g) for g in choices)], self.outer,
                           "このグループを入れる、外側のグループ")
        self.shown = QLineEdit(info.get("name", ""), placeholderText="例: 列挙子", toolTip="一覧に示す名前。空なら、ID をそのまま示します")
        self.memo = Memo(info.get("memo", ""), "グループの説明。一覧でマウスを重ねると示します。改行は Alt+Enter で入れます")
        for text, widget in (("ID", self.name), ("表示名", self.shown), ("説明", self.memo), ("外側のグループ", self.place)):
            self.form.addRow(text, widget)

    def read(self):
        """（id、表示名と説明）。空の項目は None とする。"""
        return groups.join(self.place.currentData(), self.name.text().strip()), dict(name=self.shown.text().strip() or None, memo=self.memo.toPlainText().strip() or None)

    def problem(self):
        if not groups.FOLDER.fullmatch(self.name.text().strip()):
            return "ID は、フォルダに使える名前にしてください。\\ / : * ? \" < > | と、先頭と末尾の空白とピリオドは使えません"
        return ""

    def operations(self):
        group, values = self.read()
        return [dict(op="CreateGroup", group=group) | {k: v for k, v in values.items() if v}]


class GroupSettings(NewGroup):
    title, accept_text, label = "グループの設定", "設定する", "グループの設定"

    def operations(self):
        group, values = self.read()
        values = difference(groups.info(self.catalog, self.group), values)
        items = [dict(op="RenameGroup", group=self.group, to=group)] if group != self.group else []
        return items + ([dict(op="SetGroup", group=group, values=values)] if values else [])


class CopyTable(Form):
    title, accept_text, label = "テーブルの複製", "複製", "テーブルの複製"

    def __init__(self, window, table):
        self.table = table
        super().__init__(window)

    def build(self):
        used = {n.lower() for n in (*self.catalog.tables, *self.catalog.broken)}
        name = next(n for n in (f"{self.table.name[:58]}{i}" for i in range(2, 9999)) if n.lower() not in used)
        self.name = QLineEdit(name, maxLength=64, toolTip="ID。英字で始まる半角英数字と _ で書きます。ファイル名と、コードの中の名前になります")
        self.shown = QLineEdit(placeholderText="元のテーブルとは別の表示名", toolTip="画面に示す名前。空なら、ID をそのまま示します")
        self.folder = self.folders("/".join(self.session.folder(self.table)))
        self.only = QCheckBox("定義だけを複製する", toolTip="レコードを含めません")
        self.form.addRow("元のテーブル", QLabel(titled(self.table), textFormat=Qt.TextFormat.PlainText))
        self.form.addRow("新しい ID", self.name)
        self.form.addRow("表示名", self.shown)
        self.form.addRow("グループ", self.folder)
        self.form.addRow("", self.only)

    def operations(self):
        self.made = self.name.text().strip()
        shown = self.shown.text().strip()
        return [dict(op="DuplicateTable", table=self.table.name, to=self.made, folder=self.folder.currentText().strip().strip("/"),
                     definitionOnly=self.only.isChecked()),
                *([dict(op="SetTable", table=self.made, values=dict(name=shown))] if shown else [])]


class TableSettings(TableForm):
    title, accept_text, label = "テーブルの設定", "設定する", "テーブルの設定"

    def __init__(self, window, table):
        self.table = table
        super().__init__(window)

    def build(self):
        table, data = self.table, self.table.data
        self.place = "/".join(self.session.folder(table))
        self.name = QLineEdit(table.name, maxLength=64, toolTip="ID。英字で始まる半角英数字と _ で書きます。ファイル名と、コードの中の名前になります\n変えると、ほかのテーブルからの参照も合わせて変わります")
        self.shown = QLineEdit(data.get("name", ""), placeholderText=table.name, toolTip="画面に示す名前。空なら、ID をそのまま示します")
        self.folder = self.folders(self.place)
        self.target = targets(table.target)
        self.obsolete = QLineEdit(data.get("obsolete", ""), placeholderText="非推奨にする場合に入力", toolTip="理由や、代わりに使うものを書きます。コードにも含めます")
        self.memo = Memo(data.get("memo", ""), "テーブルの説明。一覧でマウスを重ねると示します。改行は Alt+Enter で入れます")
        others = [t for t in self.catalog.tables.values() if t.name != table.name and "definition" not in t.data and self.catalog.usable(t.name)]
        self.source = combo([("共有しない", None), *((titled(t), t.name) for t in sorted(others, key=lambda t: t.name.lower()))], data.get("definition"),
                            "選ぶと、このテーブルのカラムとキーを捨てて、共有元に従います")
        self.kind_fields(table.kind, table.single)
        constants = table.constants or {}
        columns = lambda kinds: [(c.name, c.name) for c in table.columns if c.type in kinds and table.unique_alone(c.name)]
        self.constant = combo(columns(("string",)), constants.get("name"), "定数の名前のカラム。文字列の、重複不可のキーに限ります")
        self.value = combo(columns(tuple(types.INTEGERS)), constants.get("value"), "定数の値のカラム。整数の、重複不可のキーに限ります")
        for text, widget in (("ID", self.name), ("表示名", self.shown), ("説明", self.memo), ("グループ", self.folder),
                             ("非推奨の文言", self.obsolete), ("出力先", self.target), ("種類", self.kind), ("行数", self.mode),
                             ("定数の名前", self.constant), ("定数の値", self.value), ("定義の共有元", self.source)):
            self.form.addRow(text, widget)
        self.watch()

    def base(self):
        # 共有をやめると、共有元の定義の写しを持つため、行数と、列挙子かどうかは変わらない
        return super().base() or self.table.source

    def sync(self):
        self.sync_kind()
        for widget in (self.constant, self.value):
            self.form.setRowVisible(widget, self.enumerates())

    def enumerates(self):
        """定数の名前と値のカラムを、このテーブルで決めるか。"""
        return self.kind.currentData() == ENUM and not self.base()

    def problem(self):
        if self.enumerates() and self.constant.currentData() is None:
            return "定数の名前にできるカラムがありません。文字列のカラムを、重複不可のキーにしてください"
        if self.enumerates() and self.value.currentData() is None:
            return "定数の値にできるカラムがありません。整数のカラムを、重複不可のキーにしてください"
        return super().problem()

    def operations(self):
        table, name = self.table, self.name.text().strip()
        folder = self.folder.currentText().strip().strip("/")
        items = [dict(op="RenameTable", table=table.name, to=name)] if name != table.name else []
        items += [dict(op="MoveTable", table=name, folder=folder)] if folder != self.place else []
        kind = self.kind.currentData()
        now = table.data | dict(target=table.target, rowMode="single" if table.single else None, kind=written(table.kind))
        values = dict(name=self.shown.text().strip() or None, memo=self.memo.toPlainText().strip() or None,
                      obsolete=self.obsolete.text().strip() or None, target=self.target.currentData(), definition=self.source.currentData(),
                      kind=written(kind))
        if not self.base():
            values |= dict(rowMode=self.mode.currentData(), constants=dict(name=self.constant.currentData(), value=self.value.currentData()) if kind == ENUM else None)
        values = difference(now, values)
        # 値を持てるようにした 1 行だけのテーブルには、1 行を持たせる
        filled = [dict(op="PutRows", table=name, mode="insert", rows=[{}])] if table.kind == TYPE != kind and self.mode.currentData() and not records.data(table.rows) else []
        return items + ([dict(op="SetTable", table=name, values=values)] if values else []) + filled


def place_combo(table, after):
    """カラムを加える場所。はじめは、after のすぐ後ろを選んでおく。"""
    names = [c.name for c in table.columns]
    start = names.index(after) + 1 if after in names else len(names)
    return combo([*((f"{n} の前", n) for n in names), ("末尾", None)], names[start] if start < len(names) else None, "カラムを加える場所")


class NewColumn(Form):
    title, accept_text, label = "カラムの追加", "追加", "カラムの追加"
    rule = NAMES

    def __init__(self, window, table, after):
        """after は、すぐ前になるカラム。None なら末尾に加える。"""
        self.table, self.after = table, after
        super().__init__(window)

    def build(self):
        self.name = QLineEdit(maxLength=64, placeholderText="例: price", toolTip="コードで使う名前")
        self.shown = QLineEdit(placeholderText="例: 価格", toolTip="画面に示す名前。空なら、名前をそのまま示します")
        self.type = TypeForm(self.catalog, {})
        self.before = place_combo(self.table, self.after)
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
        self.name = QLineEdit(next(n for n in (f"{self.column.name[:58]}{i}" for i in range(2, 9999)) if n.lower() not in used), maxLength=64,
                              toolTip="コードで使う名前")
        self.only = QCheckBox("設定だけを複製する", toolTip="レコードの値を写しません", checked=self.table.kind == TYPE, enabled=self.table.kind != TYPE)
        self.form.addRow("元のカラム", QLabel(self.column.name))
        self.form.addRow("新しい名前", self.name)
        self.form.addRow("", self.only)

    def place(self):
        """すぐ後ろになるカラム。末尾なら None。"""
        names = [c.name for c in self.table.columns]
        return dict(zip(names, names[1:])).get(self.column.name)

    def operations(self):
        self.made, before = self.name.text().strip(), self.place()
        # 型が不明なカラムには値を書けないため、値を写してから不明にする
        source, lost = self.column.canonical(), self.column.lost
        source.pop("lostReference", None)
        if self.table.kind == TYPE:
            source = {k: v for k, v in source.items() if k not in CHECK_ITEMS}
        item = dict(op="AddColumn", table=self.table.name, column=source | dict(name=self.made))
        items, values = [item | (dict(before=before) if before else {})], {}
        if not self.only.isChecked():
            for number, row in enumerate(self.table.rows, 1):
                if (value := row.get(self.column.name)) is not None:
                    values.setdefault(repr(value), (value, []))[1].append(number)
        return items + [dict(op="SetCells", table=self.table.name, rows=rows, values={self.made: value}) for value, rows in values.values()] + (
            [dict(op="SetColumn", table=self.table.name, name=self.made, values=dict(lostReference=lost))] if lost else [])


class InsertColumn(CopyColumn):
    """コピーしたカラムを、選んだ場所に加える。"""

    title, accept_text, label = "カラムの挿入", "挿入", "カラムの挿入"

    def __init__(self, window, table, column, after):
        """after は、すぐ前になるカラム。None なら末尾に加える。"""
        self.after = after
        super().__init__(window, table, column)

    def build(self):
        super().build()
        self.only.setText("設定だけを写す")
        self.before = place_combo(self.table, self.after)
        self.form.addRow("位置", self.before)

    def place(self):
        return self.before.currentData()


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
