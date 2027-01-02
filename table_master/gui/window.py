"""主画面。テーブルの一覧、タブ、メニューと、編集と保存の流れを受け持つ。"""

import traceback

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QSplitter, QTabBar, QTabWidget, QVBoxLayout, QWidget)

from ..adapters import handover, settings, view
from ..application import exporting
from ..application.session import Session
from ..core import groups, records, types
from ..core.forms import DUPLICATE
from ..core.problem import Problem, Problems
from ..core.validation import TITLES
from . import help, start, tables, theme
from .document import LABELS, Document
from .exporting import Export
from .grid import Grid
from .inspection import Inspection
from .management import History, Recovery
from .panels import Arrange, Bar, Finder, Sequence
from .sheet import Sheet
from .single import Single
from .system import open_popup
from .texts import Texts
from .tips import SWITCH, Tips, attach, watch
from .tree import GROUP, NAME, TITLE, Side, Tree, kind_of
from .work_lock import WorkLock

SHOWN = 10
UNSAVED = "画面の変更を保存できなかったため、書き込めません。利用者に確かめてから再実行してください。"
WAITING = ("SESSION_LOCKED", "SESSION_BUSY")


# グループをまとめて開閉する項目の、文言、説明、開くか
OPENING = (("すべて展開", "左の一覧の、すべてのグループを開きます", True), ("すべて折畳", "左の一覧の、すべてのグループをたたみます", False))


class Tab(QWidget):
    """1 つのテーブルのタブ。表は、初めて見せるときに作る。"""

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.doc = self.sheet = self.bar = None
        self.stale = False
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.session, self.view = None, dict(tabs=[], current=None, tables={})
        self.taken = None  # コピーしたカラムの、テーブルとカラムの名前
        self.asking = False
        self.popup = None  # 開いている、システム行のポップアップ
        self.catalog = None  # 一覧に示している定義
        self.box = None  # 開いている確認の画面
        self.request = None  # 答えている AI の要求が、まだ待っているかを調べる関数
        self.setWindowTitle("TableMaster")
        self.resize(1400, 820)
        # 見えない位置になる場合は、Qt が見える位置へ直す
        self.restoreGeometry(QByteArray.fromBase64(settings.window().encode()))
        theme.restore()
        Tips.enabled = settings.tips()
        Grid.striped = settings.stripes()
        Sheet.set_scale(settings.row_scale())
        self.build()
        self.recolor()
        self.work_lock = WorkLock(self)
        attach(self)
        # Windows の設定に従っている間は、その変更にも合わせる
        QApplication.styleHints().colorSchemeChanged.connect(self.show_theme, Qt.ConnectionType.QueuedConnection)
        self.door = QTimer(self, interval=300)
        self.door.timeout.connect(self.check_request)
        self.watch = QTimer(self, interval=1000)
        self.watch.timeout.connect(self.check_outside)
        self.saver = QTimer(self)
        self.saver.timeout.connect(self.autosave)
        self.door.start()
        self.watch.start()
        self.change_backup(settings.backup())

    # ---- 組み立て

    def build(self):
        self.search = QLineEdit(placeholderText="テーブルを探す", clearButtonEnabled=True, toolTip="表示名か ID の一部で、一覧を絞り込みます")
        self.search.textChanged.connect(self.narrow)
        self.tree = Tree()
        # 一覧を作り直すのは、ドラッグの処理が終わってからにする
        self.tree.dropped.connect(lambda *place: self.guard(lambda: self.move_table(*place)), Qt.ConnectionType.QueuedConnection)
        self.tree.group_dropped.connect(lambda *place: self.guard(lambda: self.move_group(*place)), Qt.ConnectionType.QueuedConnection)
        self.tree.renamed.connect(lambda *change: self.guard(lambda: self.rename_item(*change)), Qt.ConnectionType.QueuedConnection)
        self.tree.shown = lambda name: bool(self.tab) and self.tab.name == name
        self.tree.itemClicked.connect(self.pick)
        self.tree.itemActivated.connect(self.pick)
        self.tree.customContextMenuRequested.connect(self.open_tree_menu)
        self.tree.currentItemChanged.connect(lambda *_: self.update_targets())
        self.side = Side(self.search, self.tree)
        self.side.folded.connect(self.fold_side)
        self.tabs = QTabWidget(tabsClosable=True, movable=True, documentMode=True, iconSize=QSize(16, 16))
        self.tabs.tabBar().setToolTip("開いているテーブルです。* は、未保存の変更があることを示します\nドラッグすると、並び順を変えます。右クリックで、まとめて閉じられます")
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self.open_tab_menu)
        # Qt が名前を付けた部品は、まとめて組み込むときに除かれる
        watch(self.tabs.tabBar())
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.show_tab)
        # 前面のタブをもう一度押したときも、一覧で場所を示す
        self.tabs.tabBarClicked.connect(lambda index: index >= 0 and self.tree.point(self.tabs.widget(index).name))
        self.finder = Finder(self)
        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.finder)
        self.inspection = Inspection()
        self.inspection.chosen.connect(lambda problem: self.guard(lambda: self.show_problem(problem)))
        self.inspection.changed.connect(lambda: self.guard(self.inspect))
        self.inspection.fold.toggled.connect(self.place_inspection)
        self.halves = QSplitter(Qt.Orientation.Vertical, childrenCollapsible=False)
        self.halves.addWidget(right)
        self.halves.addWidget(self.inspection)
        self.halves.setStretchFactor(0, 1)
        self.halves.setSizes([640, 180])
        self.splitter = QSplitter(childrenCollapsible=False)
        self.splitter.addWidget(self.side)
        self.splitter.addWidget(self.halves)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([240, 1160])
        self.setCentralWidget(self.splitter)
        self.place, self.unsaved = QLabel(), QLabel()
        self.statusBar().addPermanentWidget(self.unsaved)
        self.statusBar().addPermanentWidget(self.place)
        self.tips_box = QCheckBox("TIPS", checked=Tips.enabled, focusPolicy=Qt.FocusPolicy.NoFocus, toolTip=SWITCH)
        self.tips_box.clicked.connect(self.change_tips)
        self.statusBar().addPermanentWidget(self.tips_box)
        self.build_menus()

    def build_menus(self):
        self.actions_ = {}

        def add(menu, key, text, run, keys=(), tip="", local=False, checkable=False):
            action = QAction(text, self, checkable=checkable, toolTip=tip or text)
            action.setShortcuts([QKeySequence(k) for k in keys])
            if local:
                # 一覧や検索の欄を使っている間は、表への操作としない
                action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.tabs.addAction(action)
            action.triggered.connect(lambda on: self.guard(lambda: self.settled() and (run(on) if checkable else run())))
            menu.addAction(action)
            self.actions_[key] = action
            return action

        bar = self.menuBar()
        file, edit, look, row, column, table, group_menu, guide = (bar.addMenu(text) for text in (
            "ファイル", "編集", "表示", "行", "カラム", "テーブル", "グループ", "ヘルプ"))
        add(file, "open", "プロジェクトを開く…", self.choose_project, ["Ctrl+O"], "別のプロジェクトを選ぶか、新しく作ります")
        add(file, "save_table", "テーブルを保存", self.save_table, ["Ctrl+S"], "前面のタブのテーブルだけを保存します。一緒に変えたテーブルがあれば、それも含めます")
        add(file, "save", "プロジェクトを保存", self.save, ["Ctrl+Shift+S"], "変更のあるすべてのテーブルと、グループと並び順を、まとめて保存します")
        add(file, "reload", "保存済みの内容を読み直す", self.reload, ["F5"], "ファイルを読み直します。未保存の変更があれば、捨ててよいかを確かめます")
        file.addSeparator()
        add(file, "export", "エクスポート…", self.open_export, ["Ctrl+E"], "ゲームで使うデータを出力します。検査のエラーがあれば、何も出力しません")
        add(file, "texts", "ローカライズ対象の一覧…", self.list_texts, (), "ローカライズ対象のカラムの文字列を、すべてのテーブルから集めて示します")
        file.addSeparator()
        add(file, "history", "保存履歴…", self.show_history, (), "保存した内容を、1 世代ずつ戻すか、やり直します")
        add(file, "recovery", "自動復旧…", self.show_recovery, (), "保存しないまま終わった変更の、退避した内容を開きます")
        periods, group = file.addMenu("自動退避の間隔"), QActionGroup(self)
        for minutes in settings.BACKUPS:
            action = add(periods, f"backup_{minutes}", f"{minutes} 分" if minutes else "退避しない", lambda on, minutes=minutes: self.set_backup(minutes), (),
                         "未保存の変更を、この間隔で退避します", checkable=True)
            action.setChecked(settings.backup() == minutes)
            group.addAction(action)
        file.addSeparator()
        add(file, "quit", "終了", self.close, ["Ctrl+Q"], "TableMaster を終わります。未保存の変更があれば、保存するかを確かめます")
        add(edit, "undo", "元に戻す", lambda: self.step(False), ["Ctrl+Z"], "直前の変更を元に戻します。履歴は、すべてのテーブルで共通です")
        add(edit, "redo", "やり直し", lambda: self.step(True), ["Ctrl+Y", "Ctrl+Shift+Z"], "元に戻した変更を、もう一度行います")
        edit.addSeparator()
        for key, text, keys, tip in (("cut", "切り取り", "Ctrl+X", "選んだセルを写して、空欄にします"), ("copy", "コピー", "Ctrl+C", "Excel に貼り付けられる形で写します"),
                                     ("paste", "貼り付け", "Ctrl+V", "型に合わない値が 1 つでもあれば、全体を貼り付けません"),
                                     ("clear", "値を削除", "Delete", "選んだセルを空欄にします"),
                                     ("fill_down", "下へコピー", "Ctrl+D", "範囲の最初の行の値を、下の行へ写します")):
            add(edit, key, text, lambda key=key: self.act(key), [keys], tip, True)
        edit.addSeparator()
        add(edit, "sequence", "連番を入力…", self.sequence, (), "選んだ範囲に、開始値と間隔を決めて連番を入れます")
        edit.addSeparator()
        add(edit, "find", "検索", lambda: self.finder.open(False), ["Ctrl+F"], "開いているテーブルから、文字を含むセルを探します")
        add(edit, "replace", "置換", lambda: self.finder.open(True), ["Ctrl+H"], "開いているテーブルの文字を、別の文字に置き換えます")
        add(row, "insert_rows", "行を挿入", lambda: self.act("insert_rows"), ["Ctrl++", "Ctrl+Shift++", "Ctrl+Shift+;"],
            "選んだ行の前に、同じ数の空の行を加えます", True)
        add(row, "insert_copied", "コピーした行を挿入", lambda: self.act("insert_copied"), (), "コピーした値を持つ行を、選んだ行の前に加えます", True)
        add(row, "duplicate_rows", "行を複製", lambda: self.act("duplicate_rows"), (), "選んだ行の写しを、その次に加えます。重複したキーは、後で直します", True)
        add(row, "insert_label", "ラベルを挿入", lambda: self.act("insert_label"), (), "選んだ行の前に、区切りの行を加えます。出力には含めません", True)
        add(row, "delete_rows", "行を削除", lambda: self.act("delete_rows"), ["Ctrl+-"], "選んだ行を削除します", True)
        row.addSeparator()
        add(row, "enabled", "有効な行", self.switch_rows, (), "チェックを外すと、選んだ行を残したまま、出力から除きます", checkable=True)
        edit.addSeparator()
        add(edit, "target", "参照先を開く", self.open_target, ["F12"], "選んでいるセルの値が指すレコードを、タブで開きます")
        add(edit, "uses", "参照元を表示する", self.list_uses, ["Shift+F12"], "選んでいる行のレコードを使っている、ほかのレコードを示します")
        add(column, "add_column", "カラムを追加…", self.add_column, (), "選んでいるカラムの次に加えます")
        add(column, "take_column", "カラムをコピー", self.take_column, (), "「カラムを挿入」で加える、元のカラムにします")
        add(column, "insert_column", "カラムを挿入…", self.insert_column, (), "コピーしたカラムの設定と値を写して、好きな場所に加えます。同じテーブルで、カラムをコピーした後に使えます")
        add(column, "copy_column", "カラムを複製…", self.copy_column, (), "設定と値を写したカラムを、すぐ右に加えます")
        add(column, "delete_column", "カラムを削除", self.delete_column, (), "カラムと、その値を削除します")
        add(column, "column_left", "左へ移動", lambda: self.move_column(-1), ["Alt+Left"], "カラムの順番を、1 つ前にします", True)
        add(column, "column_right", "右へ移動", lambda: self.move_column(1), ["Alt+Right"], "カラムの順番を、1 つ後ろにします", True)
        column.addSeparator()
        for item, label in enumerate(LABELS):
            add(column, f"system{item}", f"{label}を設定…", lambda item=item: self.set_system(item), (), "システム行のセルの設定を開きます")
        chosen = lambda run: lambda: run(self.chosen_table())
        add(table, "set_table", "テーブルの設定…", chosen(self.set_table), (), "名前、表示名、出力先、行数、定数としての出力などを変えます")
        add(table, "new_table", "テーブルを追加…", self.new_table, ["Ctrl+N"], "テーブルを加えます")
        add(table, "copy_table", "テーブルを複製…", chosen(self.copy_table), (), "別の名前で写します")
        add(table, "delete_table", "テーブルを削除", chosen(self.delete_table), (), "テーブルを削除します。保存するまで、ファイルは残ります")
        table.addSeparator()
        add(table, "table_uses", "参照元を表示する", chosen(self.list_table_uses), (), "このテーブルを参照しているカラムを示します")
        add(group_menu, "new_group", "グループを追加…", self.new_group, (), "テーブルを分けて置く、グループを加えます")
        add(group_menu, "set_group", "グループの設定…", lambda: self.set_group(self.chosen_group()), (), "左の一覧で選んでいるグループの、ID、表示名、説明を変えます")
        group_menu.addSeparator()
        add(group_menu, "delete_group", "グループを削除", lambda: self.delete_group(self.chosen_group()), (),
            "左の一覧で選んでいるグループと、中のグループと、属するテーブルを消します。テーブルがあれば、先に確認します")
        group_menu.addSeparator()
        for text, tip, on in OPENING:
            add(group_menu, "open_groups" if on else "fold_groups", text, lambda on=on: self.tree.open_groups(on), (), tip)
        add(look, "fold", "システム行をたたむ", lambda on: self.fold(), (), "表示名の行だけを残します", checkable=True)
        add(look, "hide", "無効な行を隠す", self.hide_disabled, (), "無効にした行を、表に示しません。データは変わりません", checkable=True)
        add(look, "stripe", "1 行ごとに色を変える", self.change_stripes, (), "有効な行の下地を、2 色で交互に示します。すべてのテーブルに共通です", checkable=True)
        add(look, "freeze", "ウィンドウの固定", self.freeze, (), "選んでいるセルの、上の行と左の列を固定します。もう一度選ぶと、固定を解きます", checkable=True)
        look.addSeparator()
        add(look, "fold_label", "ラベルの範囲をたたむ", lambda on: self.sheet.fold_label(), (), "選んでいる行が属するラベルから、次のラベルまでの行をたたみます", checkable=True)
        add(look, "fold_labels", "すべてのラベルをたたむ", lambda: self.sheet.fold_labels(True), (), "すべてのラベルについて、次のラベルまでの行をたたみます")
        add(look, "open_labels", "すべてのラベルを開く", lambda: self.sheet.fold_labels(False), (), "たたんだ行を、すべて示します")
        look.addSeparator()
        self.add_looks(look)
        add(guide, "about", "このソフトウェアについて", lambda: self.run_dialog(help.About(self)), (), "名称、版、制作者、ライセンスを示します")
        guide.addSeparator()
        for key, text, page in (("manual", "マニュアル", "Manual/index.html"), ("trouble", "困ったとき", "Manual/trouble.html"),
                                ("release_note", "リリースノート", "ReleaseNote/index.html")):
            add(guide, key, text, lambda page=page: help.open_page(page), (), "ブラウザで開きます")

    def add_looks(self, menu):
        """配色と TIPS。編集の状態に関わらないため、ポップアップの確定を待たずに切り替える。"""
        group = QActionGroup(self)
        for key, text, tip, run, on in (
                ("theme_light", "ライトモード", "明るい配色にします", lambda: self.change_theme(theme.LIGHT), theme.current == theme.LIGHT),
                ("theme_dark", "ダークモード", "暗い配色にします", lambda: self.change_theme(theme.DARK), theme.current == theme.DARK),
                ("tips", "TIPS を表示", SWITCH, self.change_tips, Tips.enabled)):
            if key == "tips":
                menu.addSeparator()
            action = self.actions_[key] = QAction(text, self, checkable=True, checked=on, toolTip=tip)
            action.triggered.connect(run)
            menu.addAction(action)
            if key != "tips":
                group.addAction(action)

    def recolor(self):
        self.setStyleSheet(theme.style())
        for tab in self.pages():
            if tab.sheet:
                tab.sheet.recolor()
        self.fill_tree()

    def change_theme(self, name):
        settings.save(theme=name)
        self.show_theme()

    def show_theme(self):
        """今の配色を画面に反映する。開いているダイアログにも伝わる。"""
        before = theme.current
        theme.restore()
        self.actions_[f"theme_{theme.current}"].setChecked(True)
        if theme.current != before:
            self.recolor()

    def change_tips(self, on):
        settings.save(tips=on)
        Tips.set_enabled(on)
        self.tips_box.setChecked(on)
        self.actions_["tips"].setChecked(on)

    def change_stripes(self, on):
        settings.save(stripes=on)
        self.show_stripes()

    def show_stripes(self):
        Grid.striped = settings.stripes()
        self.actions_["stripe"].setChecked(Grid.striped)
        for tab in self.pages():
            if tab.sheet:
                tab.bar.striping.setChecked(Grid.striped)
                tab.sheet.viewport().update()

    def change_scale(self, percent):
        """行の縦幅を変える。すべてのタブに反映する。"""
        if percent != Sheet.scale:
            settings.save(rowScale=percent)
            Sheet.set_scale(percent)
            for tab in self.pages():
                if tab.sheet:
                    tab.sheet.rescale()
                    self.show_scale(tab)

    def step_scale(self, steps):
        scales = settings.SCALES
        self.change_scale(scales[min(max(scales.index(Sheet.scale) + steps, 0), len(scales) - 1)])

    def show_scale(self, tab):
        tab.bar.scale.setCurrentIndex(tab.bar.scale.findData(Sheet.scale))

    # ---- 確認と通知

    def ask(self, title, text, buttons, detail=""):
        """選んだボタンの番号を返す。最後のボタンは取り消しで、Esc と閉じるボタンもこれに当たる。"""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setInformativeText(detail)
        made = [box.addButton(label, QMessageBox.ButtonRole.ActionRole) for label in buttons]
        box.setEscapeButton(made[-1])
        attach(box)
        self.asking, self.box = True, box
        try:
            box.exec()
        finally:
            self.asking, self.box = False, None
            box.deleteLater()
        return made.index(box.clickedButton()) if box.clickedButton() in made else len(made) - 1

    def notify(self, text):
        self.statusBar().showMessage(text, 8000)

    def report(self, exc):
        items = exc.items if isinstance(exc, Problems) else [exc]
        lines = []
        for item in items[:SHOWN]:
            place = item.place
            where = "　".join(str(part) for part in (place.get("table"), f"{place['row']} 行目" if "row" in place else None, place.get("column")) if part)
            lines.append(f"{where}\n{item.message}" if where else item.message)
        more = f"\n\nほかに {len(items) - SHOWN} 件あります。" if len(items) > SHOWN else ""
        self.ask("実行できません", "\n\n".join(lines) + more, ["閉じる"])

    def guard(self, run):
        """画面からの操作の入口。失敗は画面に示す。"""
        # 確認の画面を出している間は、ほかの操作を受け付けない
        if self.asking:
            return None
        try:
            return run()
        except (Problem, Problems) as exc:
            self.report(exc)
            return None

    def unexpected(self, kind, exc, trace):
        """想定していない例外。画面に出し、編集中の内容を残したまま続けられるようにする。"""
        traceback.print_exception(kind, exc, trace)
        if not self.asking:
            self.ask("想定外のエラー", f"処理を完了できませんでした。\n{kind.__name__}: {exc}", ["閉じる"], "未保存の変更は残っています。")

    # ---- プロジェクト

    def choose_project(self):
        if not self.flush():
            return
        opened = str(self.session.root) if self.session else None
        path = start.choose(self, opened=opened, describe=self.describe)
        if path and path != opened and self.leave():
            self.open_project(path)

    def describe(self, values):
        self.session.configure(values)
        self.rebuild()

    def open_project(self, root):
        """プロジェクトを開き、前回のタブを戻す。開けなければ、今の状態を変えずに例外を出す。"""
        session = Session(root)
        self.close_project()
        self.session, self.view = session, view.load(session.root)
        panel, side = self.view["panel"], self.view["side"]
        self.inspection.fold.setChecked(panel["open"])
        self.side.fold.setChecked(side["open"])
        self.inspection.tall, self.side.wide = panel["height"], side["width"]
        self.place_panels()
        settings.remember(session.root)
        self.fill_tree()
        self.tabs.blockSignals(True)
        for name in self.view["tabs"]:
            if session.catalog.usable(name):
                self.add_tab(name)
        found = [tab.name for tab in self.pages()]
        if self.view["current"] in found:
            self.tabs.setCurrentIndex(found.index(self.view["current"]))
        self.tabs.blockSignals(False)
        self.show_tab(self.tabs.currentIndex())
        self.refresh()
        self.work_lock.join(session.root)
        # 起動の途中では窓がまだ見えていないため、画面が出てから尋ねる
        QTimer.singleShot(0, lambda: self.guard(self.offer_recovery))

    def place_panels(self):
        """検査の結果と、テーブルの一覧の広さを決める。たたんだ分は、表に使う。"""
        self.place_inspection()
        self.place_side()

    def place_inspection(self, *_):
        size = self.inspection.tall if self.inspection.fold.isChecked() else self.inspection.head.height()
        self.halves.setSizes([max(200, self.halves.height() - self.halves.handleWidth() - size), size])

    def place_side(self):
        size = self.side.wide if self.side.fold.isChecked() else self.side.strip()
        self.splitter.setSizes([size, max(200, self.splitter.width() - self.splitter.handleWidth() - size)])

    def fold_side(self, on):
        if not on and self.sheet:
            # 見えなくなる一覧に、キーの入力を残さない
            self.sheet.setFocus()
        self.place_side()

    def close_project(self):
        self.work_lock.leave()
        if self.session:
            self.remember()
            self.session.release()
            self.session = self.taken = None
        self.tabs.blockSignals(True)
        for tab in self.pages():
            tab.deleteLater()
        self.tabs.clear()
        self.tabs.blockSignals(False)
        self.inspection.whole.blockSignals(True)
        self.inspection.whole.setChecked(False)
        self.inspection.whole.blockSignals(False)
        self.inspection.show_([])

    def leave(self):
        """未保存の変更の扱いを決め、離れてよければ真。"""
        if not self.session or not self.session.dirty:
            return True
        names = "、".join(self.title(name) for name in sorted(self.session.dirty))
        choice = self.ask("未保存の変更", "未保存の変更があります。保存しますか？", ["保存", "保存しない", "キャンセル"], names)
        if choice == 0:
            return bool(self.guard(self.save))
        if choice == 1:
            self.session.forget()
        return choice == 1

    def saved(self, title):
        """保存済みの内容を対象とする操作の前に、未保存の変更を保存する。続けてよければ真。"""
        if not self.session or not self.flush():
            return False
        if not self.session.dirty:
            return True
        return self.ask(title, "未保存の変更があります。保存してから続けますか？", ["保存して続ける", "キャンセル"]) == 0 and self.save()

    def closeEvent(self, event):
        if self.work_lock.suspended or self.flush() and self.leave():
            for timer in (self.door, self.watch, self.saver):
                timer.stop()
            if self.isVisible():
                settings.save(window=bytes(self.saveGeometry().toBase64()).decode())
            self.close_project()
            event.accept()
        else:
            event.ignore()

    def reload(self):
        """保存済みの内容を読み直す。"""
        if not self.session or not self.flush():
            return
        if self.session.dirty and self.ask("読み直し", "未保存の変更を捨てて、保存済みの内容を読み直しますか？", ["捨てて読み直す", "キャンセル"]):
            return
        self.session.discard()
        self.rebuild()
        self.notify("保存済みの内容を読み直しました")

    def rebuild(self):
        """読み直した内容に、画面を合わせる。"""
        for tab in self.pages():
            tab.stale = True
            if tab.doc and tab.name not in self.session.kept:
                # 前の内容のレコードとは対応しないため、見える行を作り直す
                tab.doc.seen = None
        self.fill_tree()
        self.refresh()

    # ---- 画面の状態の記憶

    def remember(self):
        tables = {name: data for name, data in self.view["tables"].items() if name in self.session.catalog.tables}
        tables |= {tab.name: self.state_of(tab) for tab in self.pages() if tab.sheet}
        page = self.tab
        opened, shown = self.inspection.fold.isChecked(), self.side.fold.isChecked()
        self.view = dict(tabs=[tab.name for tab in self.pages()], current=page.name if page else None, tables=tables,
                         panel=dict(open=opened, height=self.inspection.height() if opened else self.inspection.tall),
                         side=dict(open=shown, width=self.side.width() if shown else self.side.wide))
        view.save(self.session.root, self.view)

    @staticmethod
    def state_of(tab):
        sheet, doc = tab.sheet, tab.doc
        row, column = sheet.current
        top = sheet.verticalScrollBar().value()
        if doc.viewing and not doc.table.single:
            # 並べ替えと絞り込みは記憶しないため、保存する順番での位置に直す
            row = top = doc.order[row] if row < len(doc.order) else 0
        return dict(row=row, column=column, top=top, left=sheet.horizontalScrollBar().value(), folded=sheet.folded,
                    hideDisabled=doc.hide_disabled, widths=dict(sheet.sizes), **(dict(frozen=list(sheet.frozen)) if getattr(sheet, "frozen", None) else {}),
                    **(dict(closed=list(map(list, doc.closed_names))) if doc.closed_names else {}))

    def restore(self, tab):
        data = self.view["tables"].get(tab.name)
        if not data:
            return
        sheet = tab.sheet
        sheet.folded = data.get("folded", False)
        sheet.sizes |= {name: width for name, width in data.get("widths", {}).items()}
        tab.doc.hide_disabled = data.get("hideDisabled", False)
        tab.doc.refresh(True)
        tab.doc.close_named(data.get("closed", ()))
        if isinstance(sheet, Grid):
            sheet.frozen = data.get("frozen")
        sheet.apply()
        sheet.select(data.get("row", 0), data.get("column", 0), show=False)
        sheet.wanted = data.get("top", 0), data.get("left", 0)

    # ---- テーブルの一覧

    def title(self, name):
        if name == groups.LAYOUT:
            return "グループと並び順"
        table = self.session.catalog.tables.get(name)
        return table.title if table else name

    def fill_tree(self):
        self.catalog = self.session and self.session.catalog
        self.tree.fill(self.catalog, self.session and self.session.count)
        self.narrow(self.search.text())
        self.mark_tabs()

    def mark_tabs(self):
        """タブに、一覧と同じ、種類の印を付ける。"""
        for number, tab in enumerate(self.pages()):
            if self.catalog and (table := self.catalog.tables.get(tab.name)):
                self.tabs.setTabIcon(number, self.tree.icons[kind_of(table)])

    def narrow(self, text):
        def visit(item):
            children = [visit(item.child(n)) for n in range(item.childCount())]
            # 空のグループは、絞り込んでいない間だけ示す
            words = [item.data(0, TITLE) or "", item.data(0, NAME) or ""]
            seen = any(children) or not text if item.data(0, NAME) is None else any(text.casefold() in word.casefold() for word in words)
            item.setHidden(not seen)
            return seen
        for n in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(n))

    def pick(self, item, _=0):
        name = item.data(0, NAME)
        if name:
            self.guard(lambda: self.open_table(name))

    # ---- タブ

    def pages(self):
        return [self.tabs.widget(n) for n in range(self.tabs.count())]

    @property
    def tab(self):
        return self.tabs.currentWidget()

    @property
    def sheet(self):
        return self.tab.sheet if self.tab else None

    def add_tab(self, name):
        tab = Tab(name)
        place = self.tabs.addTab(tab, self.title(name))
        self.mark_tabs()
        for side in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
            # 閉じるボタンは Qt が作る
            if button := self.tabs.tabBar().tabButton(place, side):
                button.setToolTip("このタブを閉じます")
                watch(button)
        return tab

    def open_table(self, name):
        """テーブルのタブを前面に出す。なければ開く。"""
        if not self.flush():
            return None
        self.session.table(name)
        tab = next((tab for tab in self.pages() if tab.name == name), None) or self.add_tab(name)
        self.tabs.setCurrentWidget(tab)
        self.show_tab(self.tabs.currentIndex())
        if tab.sheet:
            tab.sheet.setFocus()
        return tab

    def show_tab(self, index):
        """前面に出たタブの表を作るか、変更に合わせる。"""
        # 入力の途中でほかのタブに移ったら、先に確定する。型に合わない入力は捨てる
        for other in self.pages():
            if other is not self.tab and other.sheet and other.sheet.editor.active and not other.sheet.commit():
                other.sheet.editor.idle()
                self.notify("型に合わない入力を取り消しました")
        tab = self.tab
        if tab and not tab.sheet:
            self.guard(lambda: self.build_tab(tab))
        self.refresh()
        if self.tab:
            self.tree.point(self.tab.name)

    def build_tab(self, tab):
        tab.doc = doc = Document(self.session, tab.name)
        sheet = (Single if doc.table.single else Grid)(doc, lambda items, label: self.perform(items, label, tab))
        tab.bar = Bar(doc.table.single)
        # 置く前に見せると、別の窓として開いてしまう
        tab.box.addWidget(tab.bar)
        self.show_scale(tab)
        tab.box.addWidget(sheet, 1)
        tab.sheet = sheet
        self.restore(tab)
        sheet.moved.connect(self.update_status)
        sheet.entered.connect(lambda: self.tree.settle(tab.name))
        sheet.system_asked.connect(lambda item, cell, rect: self.guard(lambda: self.open_system(item, cell, rect)))
        sheet.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        sheet.customContextMenuRequested.connect(lambda point: self.open_menu(sheet.mapToGlobal(point)))
        if isinstance(sheet, Grid):
            sheet.menu_asked.connect(lambda cell, point: self.arrange(cell, point))
        tab.bar.hide_changed.connect(self.hide_disabled)
        tab.bar.fold_changed.connect(lambda: self.guard(self.fold))
        tab.bar.stripe_changed.connect(self.change_stripes)
        tab.bar.scale_changed.connect(self.change_scale)
        sheet.scale_asked.connect(self.step_scale)
        tab.bar.fixed.connect(lambda: self.guard(self.fix_order))
        tab.bar.cleared.connect(lambda: self.guard(self.clear_view))
        attach(tab.bar)
        sheet.setFocus()
        if hasattr(sheet, "wanted"):
            # スクロールできる範囲は、置いた後の寸法で決まる
            tab.box.activate()
            sheet.ranges()
            for bar, value in zip((sheet.verticalScrollBar(), sheet.horizontalScrollBar()), sheet.wanted):
                bar.setValue(value)

    def close_tab(self, index):
        self.guard(lambda: self.close_tabs([self.tabs.widget(index)]))

    def close_tabs(self, tabs):
        """タブを順に閉じる。未保存の変更があれば、テーブルごとに扱いを尋ねる。取り消されたら、残りを閉じずに偽を返す。"""
        if not self.flush():
            return False
        front = self.tab
        try:
            for tab in tabs:
                # 前のタブで変更を捨てたときに、テーブルがなくなった場合がある
                if tab in self.pages() and tab.name in self.session.dirty and not self.part_with(tab):
                    return False
                if tab in self.pages():
                    if tab.sheet:
                        self.view["tables"][tab.name] = self.state_of(tab)
                    # 閉じる途中で前面に出るタブの表を、いちいち作らない
                    self.tabs.blockSignals(True)
                    self.tabs.removeTab(self.tabs.indexOf(tab))
                    self.tabs.blockSignals(False)
                    tab.deleteLater()
            return True
        finally:
            if self.tab is front:
                self.refresh()
            else:
                self.show_tab(self.tabs.currentIndex())

    def part_with(self, tab):
        """閉じるテーブルの、未保存の変更を保存するか捨てる。閉じてよければ真。"""
        self.tabs.setCurrentWidget(tab)
        names = self.session.linked(tab.name)
        others = "、".join(self.title(name) for name in sorted(names - {tab.name}))
        choice = self.ask("テーブルを閉じる", f"「{self.title(tab.name)}」に未保存の変更があります。保存しますか？", ["保存", "保存しない", "キャンセル"],
                          f"関係する次の変更も、一緒に保存するか捨てます。\n{others}" if others else "")
        if choice == 0:
            return self.store(names)
        if choice == 1:
            try:
                self.session.revert(names, tab.sheet and (tab.name, tab.sheet.current, tab.sheet.extent))
            except Problem as exc:
                if exc.code != "EXTERNAL_MODIFICATION":
                    raise
                self.changed_outside(exc)
                return False
            self.rebuild()
            self.notify("変更を捨てました。「元に戻す」で取り消せます")
            return True
        return False

    def tab_menu(self, tab):
        """タブの右クリックのメニュー。"""
        menu, pages = QMenu(self), self.pages()
        for text, tip, chosen in (("すべてのテーブルを閉じる", "開いているタブを、すべて閉じます。未保存の変更があれば、テーブルごとに確認します", pages),
                                  ("このテーブル以外を閉じる", "ほかのタブを、すべて閉じます。未保存の変更があれば、テーブルごとに確認します", [p for p in pages if p is not tab])):
            action = menu.addAction(text)
            action.setToolTip(tip)
            action.setEnabled(bool(chosen))
            action.triggered.connect(lambda _=False, chosen=chosen: self.guard(lambda: self.close_tabs(chosen)))
        attach(menu)
        return menu

    def open_tab_menu(self, point):
        index = self.tabs.tabBar().tabAt(point)
        if index < 0 or not self.session or not self.flush():
            return
        menu = self.tab_menu(self.tabs.widget(index))
        menu.exec(self.tabs.tabBar().mapToGlobal(point))
        menu.deleteLater()

    def members(self, group):
        """グループと、その中のグループに属するテーブルの名前を、示す順に並べる。"""
        return groups.inside(self.session.catalog, group)

    def open_group(self, group):
        """グループのテーブルを、すべてタブで開く。表は、前面に出すときに作る。"""
        if not self.flush():
            return
        names = [name for name in self.members(group) if self.session.catalog.usable(name)]
        opened = {tab.name for tab in self.pages()}
        self.tabs.blockSignals(True)
        for name in names:
            if name not in opened:
                self.add_tab(name)
        self.tabs.blockSignals(False)
        if names and (not self.tab or self.tab.name not in names or not self.tab.sheet):
            self.open_table(names[0])
        else:
            self.refresh()
        if broken := len(self.members(group)) - len(names):
            self.notify(f"定義に誤りがあるテーブルを、{broken} 個開けませんでした")

    def close_group(self, group):
        names = self.members(group)
        return self.close_tabs([tab for tab in self.pages() if tab.name in names])

    def open_menu(self, point):
        if self.sheet and self.sheet.picked:
            self.show_menu(("add_column", "take_column", "insert_column", "copy_column", "delete_column", "column_left", "column_right", None, f"system{self.sheet.picked[0]}"), point)
        elif self.sheet and self.sheet.rows():
            self.update_status()
            menu = QMenu(self)
            if self.actions_["target"].isEnabled() or self.actions_["uses"].isEnabled():
                menu.addActions([self.actions_["target"], self.actions_["uses"]])
                menu.addSeparator()
            menu.addActions([self.actions_[key] for key in ("cut", "copy", "paste", "clear", "fill_down", "sequence")])
            if isinstance(self.sheet, Grid):
                menu.addSeparator()
                menu.addActions([self.actions_[key] for key in ("insert_rows", "insert_copied", "duplicate_rows", "delete_rows", "enabled")])
                menu.addSeparator()
                menu.addActions([self.actions_[key] for key in ("insert_label", "fold_label")])
                menu.addSeparator()
                menu.addAction(self.actions_["freeze"])
            attach(menu)
            menu.exec(point)
            menu.deleteLater()

    def show_menu(self, keys, point):
        self.update_status()
        menu = QMenu(self)
        for key in keys:
            menu.addAction(self.actions_[key]) if key else menu.addSeparator()
        attach(menu)
        menu.exec(point)
        menu.deleteLater()

    # ---- 編集

    def settled(self):
        """開いているポップアップを確定する。誤りがあれば偽。"""
        return not self.popup or self.popup.finish()

    def flush(self):
        """入力中の値を確定する。型に合わなければ偽。"""
        return self.settled() and (not self.sheet or self.sheet.commit())

    def act(self, name):
        """表への操作。入力中のコピーと貼り付けは、入力欄の文字を対象とする。"""
        sheet = self.sheet
        if not sheet:
            return
        if sheet.editor.active and name in ("cut", "copy", "paste"):
            getattr(sheet.editor, name)()
        elif sheet.editor.active and name == "clear":
            sheet.editor.textCursor().removeSelectedText()
        elif sheet.commit() and hasattr(sheet, name):
            getattr(sheet, name)()

    def perform(self, items, label, tab):
        """操作列を適用する。変化があれば真。"""
        return bool(items and self.apply(items, label, tab))

    def submit(self, items, label, tab, fail):
        """設定の画面の内容を適用し、画面を閉じてよければ真。誤りは fail に渡して、直せるようにする。"""
        return self.apply(items, label, tab, fail) is not None

    def apply(self, items, label, tab=None, fail=None):
        """変化があったかを返す。適用しなかった場合は None を返す。確認が必要なら尋ねる。"""
        if self.asking:
            return None
        place, confirm = tab and (tab.name, tab.sheet.current, tab.sheet.extent), False
        while True:
            try:
                changed = self.session.perform(items, label, confirm, place)
                break
            except (Problem, Problems) as exc:
                found = exc.items if isinstance(exc, Problems) else [exc]
                codes = {item.code for item in found}
                if codes == {"CONFIRMATION_REQUIRED"} and not confirm:
                    if self.ask("確認", "\n".join(dict.fromkeys(item.message for item in found)), ["続ける", "キャンセル"]):
                        return None
                    confirm = True
                elif codes == {"SESSION_LOCKED"}:
                    if self.ask("編集できません", found[0].message, ["再試行", "キャンセル"]):
                        return None
                elif codes == {"EXTERNAL_MODIFICATION"}:
                    self.changed_outside(exc)
                    return None
                else:
                    if fail:
                        fail("\n".join(dict.fromkeys(str(item) for item in found[:SHOWN])))
                    else:
                        self.report(exc)
                    return None
        if changed:
            self.follow(self.session.undo_stack[-1].renamed)
        self.changed()
        return changed

    def follow(self, renamed):
        """テーブルの改名に、タブと記憶を合わせる。"""
        for tab in self.pages():
            if tab.name in renamed:
                tab.name = renamed[tab.name]
                if tab.doc:
                    tab.doc.name = tab.name
        self.view["tables"] = {renamed.get(name, name): data for name, data in self.view["tables"].items()}
        if self.taken:
            self.taken = renamed.get(self.taken[0], self.taken[0]), self.taken[1]

    def changed_outside(self, exc):
        """ほかの処理がファイルを変えていた場合。未保存の変更がなければ、そのまま読み直す。上書きで保存したら真。"""
        if self.session.dirty:
            choice = self.ask("外部での変更", f"{exc}\nほかの処理が、ファイルを変えています。どうしますか？", ["読み直す", "上書き保存", "キャンセル"],
                              "「読み直す」では、未保存の変更を退避してから、保存済みの内容に戻します。退避した内容は「自動復旧」から開けます。\n"
                              "「上書き保存」では、画面で変えたテーブルを、画面の内容で置き換えます。ほかのテーブルの外部の変更は残ります。")
            if choice == 2:
                return False
            if choice == 1:
                warnings = self.session.overwrite()
                self.rebuild()
                self.notify("上書き保存しました" + (f"。警告が {len(warnings)} 件あります" if warnings else ""))
                return True
            self.session.stash(True)
        dirty = self.session.dirty
        self.session.open()
        self.rebuild()
        self.notify("読み直しました。未保存だった変更は、「自動復旧」から開けます" if dirty else
                    "ほかの処理がファイルを変えていたため、読み直しました。もう一度操作してください")
        return False

    def changed(self):
        """変更を、見えているタブに反映する。ほかのタブは、前面に出すときに反映する。"""
        for tab in self.pages():
            tab.stale = True
        if self.catalog is not self.session.catalog:
            self.fill_tree()
            if self.tab and not self.tree.currentItem():
                # ID を変えると、選んでいた項目が別のものになる
                self.tree.point(self.tab.name)
        else:
            self.tree.recount(self.session.count)
        self.refresh()

    def step(self, redo):
        if self.sheet and self.sheet.editor.active:
            self.sheet.editor.redo() if redo else self.sheet.editor.undo()
            return
        try:
            delta = self.session.redo() if redo else self.session.undo()
        except Problem as exc:
            if exc.code != "EXTERNAL_MODIFICATION":
                raise
            self.changed_outside(exc)
            return
        if not delta:
            return
        self.follow(delta.renamed if redo else {new: old for old, new in delta.renamed.items()})
        self.changed()
        name, first, last = delta.place or (None, None, None)
        if name and self.session.catalog.usable(name):
            tab = self.open_table(name)
            tab.sheet.select_range(first, last)
            tab.sheet.reveal()
        self.notify(f"{'やり直しました' if redo else '元に戻しました'}: {delta.label}")

    def save(self):
        """保存できたら真。"""
        if not self.session or not self.flush():
            return False
        if not self.session.dirty:
            self.notify("未保存の変更はありません")
            return True
        return self.store()

    def save_table(self):
        """前面のテーブルだけを保存する。保存できたら真。"""
        if not self.session or not self.tab or not self.flush():
            return False
        name = self.tab.name
        if name not in self.session.dirty:
            self.notify("このテーブルに、未保存の変更はありません")
            return True
        return self.store(self.session.linked(name), name)

    def store(self, names=None, name=None):
        """names の変更を保存する。省くと、すべての変更とする。name は、対象として選んだテーブル。保存できたら真。"""
        try:
            warnings = self.session.save(names)
        except Problem as exc:
            if exc.code != "EXTERNAL_MODIFICATION":
                raise
            return self.changed_outside(exc)
        self.refresh()
        others = "、".join(self.title(other) for other in sorted((names or set()) - {name})) if name else ""
        done = f"「{self.title(name)}」を保存しました" + (f"。関係する変更も保存しました: {others}" if others else "") if name else "保存しました"
        self.notify(done + (f"。警告が {len(warnings)} 件あります。最初は「{warnings[0].message}」です" if warnings else ""))
        return True

    def sequence(self):
        sheet = self.sheet
        if not sheet or not sheet.commit():
            return
        places = sheet.places()
        columns = {sheet.doc.cells[sheet.at(*place)[1]][0].name for place in places}
        column = sheet.doc.table.column[columns.pop()] if len(columns) == 1 else None
        if not column or column.type not in types.NUMBERS or not sheet.doc.table.single and len({c for _, c in places}) > 1:
            raise Problem("INVALID_ARGUMENT", "連番を入れる、数値のカラムの範囲を 1 列だけ選んでください。")
        first = sheet.doc.value(*sheet.record(*places[0]))
        dialog = Sequence(self, column, len(places), 1 if first is None else first)
        if dialog.exec():
            sheet.write(dict(zip(places, dialog.values)), "連番の入力")
        dialog.deleteLater()

    # ---- AI への引き渡し

    def idle(self):
        """確認の画面を出したり、内容を入れ替えたりしてよい状態か。"""
        return not (self.asking or QApplication.activeModalWidget() or QApplication.activePopupWidget()
                    or QApplication.mouseButtons() != Qt.MouseButton.NoButton)

    def check_request(self):
        """AI が作業か書き込みを始めようとして待っていれば、未保存の変更の扱いを尋ねる。"""
        if not self.session:
            return
        root = self.session.root
        try:
            if self.request:
                if not self.request() and self.box:
                    self.box.done(0)  # AI が待つのをやめた
                return
            if current := self.work_lock.check():
                waits, run = lambda: self.work_lock.waits(current), lambda: self.start_work(current)
            elif self.session.holding and (request := handover.waiting(root)):
                if request["state"] == handover.REQUESTED:
                    handover.answer(root, request, handover.SEEN)
                waits, run = lambda: self.still_waiting(root, request), lambda: self.hand_over(root, request)
            else:
                return
        except (OSError, Problem):
            return  # 書き換えの途中で読めなかった場合と、AI の書き込み中は、次の機会に確かめる
        if self.idle():
            self.request = waits
            # 同じタイマーは処理を終えるまで次の回を知らせないので、確認の表示は切り離す
            QTimer.singleShot(0, lambda: self.answer_request(run))

    def answer_request(self, run):
        try:
            self.guard(run)
        finally:
            self.request = None

    @staticmethod
    def still_waiting(root, request):
        found = handover.waiting(root)
        return found is not None and found["token"] == request["token"]

    def hand_over(self, root, request):
        """作業を宣言しない書き込み 1 回のために、編集権を手放す。"""
        reason = UNSAVED
        try:
            reason = self.make_way(request["command"])
        finally:
            if reason:
                handover.answer(root, request, handover.REFUSED, reason)

    def start_work(self, current):
        """AI の作業が終わるまで、画面の操作を止める。"""
        reason = UNSAVED
        try:
            reason = self.make_way(current.text)
        finally:
            if reason:
                self.work_lock.refuse(current, reason)
        if reason == "":
            self.work_lock.give(current)

    def make_way(self, text):
        """未保存の変更をなくして、編集権を手放す。できなければ理由を返す。AI が待つのをやめていれば None。"""
        if not self.flush():
            if self.popup:
                self.popup.dismiss()
            if self.sheet:
                self.sheet.editor.idle()
        if self.session.dirty:
            names = "、".join(self.title(name) for name in sorted(self.session.dirty))
            choice = self.ask("AI の作業の開始", "AI が作業を始めようとしていますが、保存していない変更があります。\n保存しますか？",
                              ["保存して始める", "保存せずに始める", "始めさせない"],
                              f"AI の作業: {text}\n保存していない変更: {names}\n\n「保存せずに始める」を選ぶと、"
                              "保存していない変更は画面から消え、AI は最後に保存した内容から作業します。")
            if not self.request():
                self.notify("AI が待つのをやめたため、作業は始まっていません")
                return None
            if choice == 2:
                self.notify("AI の作業を始めさせませんでした")
                return "画面で、作業の開始が取り消されました。利用者に確かめてから再実行してください。"
            if choice == 1:
                self.session.discard()
                self.rebuild()
            elif not self.save():
                return UNSAVED
        self.session.settle()
        return UNSAVED if self.session.holding else ""

    def resumed(self, title):
        """AI の作業が終わり、操作できるようになった。"""
        self.statusBar().clearMessage()
        self.check_outside()
        self.update_status()
        self.notify("　".join(filter(None, (title, self.statusBar().currentMessage()))))
        if self.sheet:
            self.sheet.setFocus()

    # ---- 外部の変更

    def check_outside(self):
        """ほかの処理が保存していたら、読み直す。入力の途中なら、終わるまで待つ。"""
        session = self.session
        if not session:
            return
        if session.failure:
            failure, session.failure = session.failure, None
            self.notify(f"自動退避に失敗しました。{failure}")
        if session.dirty or self.work_lock.suspended or self.popup or self.sheet and self.sheet.editor.active or not self.idle():
            return
        try:
            if not session.moved():
                return
            session.open()
        except (Problem, Problems, OSError) as exc:
            if getattr(exc, "code", "") not in WAITING and not isinstance(exc, OSError):
                session.known = session.stamp()  # 同じ理由を、何度も示さない
                self.report(exc)
            return
        changed = [self.title(tab.name) for tab in self.pages() if tab.doc and tab.name not in session.kept]
        self.rebuild()
        self.notify("外部の変更を読み直しました" + (f"。{'、'.join(changed)}" if changed else ""))

    # ---- 自動復旧と保存履歴

    def change_backup(self, minutes):
        self.saver.stop()
        if minutes:
            self.saver.start(minutes * 60000)

    def set_backup(self, minutes):
        settings.save(autosaveMinutes=minutes)
        self.change_backup(minutes)

    def autosave(self):
        if not self.session or self.work_lock.suspended:
            return
        try:
            self.session.stash()
        except (Problem, Problems, OSError) as exc:
            self.notify(f"自動退避に失敗しました。{exc}")

    def offer_recovery(self):
        """開いたときに、最後の保存より新しい退避があれば知らせる。ほかが編集中なら、その退避かもしれないので触れない。"""
        if not self.session or self.work_lock.suspended or self.session.dirty or not settings.backup() or not self.session.autosaves(True):
            return
        try:
            self.session.acquire()
        except Problem:
            return
        self.session.release()
        self.run_dialog(Recovery(self, True))

    def show_recovery(self):
        if self.saved("自動復旧"):
            self.run_dialog(Recovery(self))

    def restore_autosave(self, token):
        names = self.session.restore(token)
        self.changed()
        name = next((name for name in names if self.session.catalog.usable(name)), None)
        if name and (not self.tab or self.tab.name not in names):
            self.open_table(name)
        self.notify("復元しました。まだ保存していません" if names else "退避した内容は、保存済みの内容と同じです")

    def show_history(self):
        if self.saved("保存履歴"):
            self.run_dialog(History(self))

    def travel(self, undo):
        self.session.travel(undo)
        self.rebuild()
        self.notify("保存を 1 世代戻しました" if undo else "保存を 1 世代やり直しました")

    # ---- 出力

    def open_export(self):
        if self.saved("エクスポート"):
            self.run_dialog(Export(self))

    def export(self, targets, values, fail):
        """設定を変えてから出力する。画面を閉じてよければ真。"""
        warnings = []
        try:
            if values:
                self.session.configure(dict(export=values))
                self.rebuild()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                result = exporting.export(self.session.root, warnings, targets)
            finally:
                QApplication.restoreOverrideCursor()
        except Problem as exc:
            fail(str(exc))
            return False
        except Problems as exc:
            if exc.data is None:
                fail("\n".join(dict.fromkeys(str(item) for item in exc.items[:SHOWN])))
                return False
            # 検査のエラー。何も書き込んでいない
            self.check_outside()
            self.inspection.fold.setChecked(True)
            self.inspection.whole.setChecked(True)
            self.ask("エクスポートできません", f"検査のエラーが {len(exc.items)} 件あるため、何も出力していません。", ["閉じる"], "下の「検査の結果」の一覧から、該当するセルへ移れます。")
            return True
        lines = [f"{TITLES[item['target']]}用　{item['tableCount']} テーブル、{item['rowCount']} 行、{item['size']:,} バイト\n{item['folder']}" for item in result["targets"]]
        note = "" if result["changedFiles"] or not lines else "\n\n内容は、前回の出力と同じです。"
        more = f"警告が {len(warnings)} 件あります。\n" + "\n".join(dict.fromkeys(str(w) for w in warnings[:SHOWN])) if warnings else ""
        chosen = self.ask("エクスポート", ("出力しました。\n\n" + "\n\n".join(lines) if lines else "出力するテーブルがありません。") + note,
                          ["フォルダを開く", "閉じる"] if lines else ["閉じる"], more)
        if lines and chosen == 0:
            for item in result["targets"]:
                QDesktopServices.openUrl(QUrl.fromLocalFile(item["folder"]))
        return True

    def list_texts(self):
        if self.session and self.flush():
            self.run_dialog(Texts(self, self.session.texts()))

    # ---- 検査

    def inspect(self):
        """検査の結果を、下の欄と、見えている表に示す。"""
        if not self.session:
            return
        names = list(dict.fromkeys([*(tab.name for tab in self.pages()), *sorted(self.session.dirty)]))
        found = self.session.inspect(None if self.inspection.whole.isChecked() else names)
        self.inspection.show_(found)
        if self.sheet:
            self.tab.doc.mark(found)
            self.sheet.viewport().update()

    def show_problem(self, problem):
        place = problem.place
        if not self.session.catalog.usable(place.get("table")):
            self.notify("定義に誤りがあるため、開けません。ファイルを直すか、保存履歴から戻してください")
            return
        self.goto(place["table"], place.get("row"), place.get("column"), place.get("index"))

    def goto(self, name, row=None, column=None, index=None):
        """テーブルを開き、行（1 始まり）とカラムのセルを選ぶ。"""
        tab = self.open_table(name)
        if not tab or not tab.sheet:
            return
        sheet, doc = tab.sheet, tab.doc
        cell = next((n for n, (c, i) in enumerate(doc.cells) if c.name == column and (index is None or i == index)), None)
        if doc.table.single:
            if cell is not None:
                sheet.select(cell, 0)
        elif row is not None and row <= len(doc.table.rows):
            if not doc.show_row(row - 1):
                # 絞り込みで見えない行は、絞り込みを外して示す
                doc.sort, doc.filters, doc.hide_disabled = None, {}, False
                self.rearrange()
                doc.show_row(row - 1)
            sheet.apply()
            sheet.select(list(doc.order).index(row - 1), sheet.current[1] if cell is None else cell)
        elif cell is not None:
            sheet.pick(0 if row is None else 5, cell)
        sheet.setFocus()

    # ---- 参照

    def record(self):
        """選んでいる行のレコード。なければ None。"""
        sheet = self.sheet
        if not sheet or not sheet.doc.cells or sheet.picked:
            return None
        place = sheet.at(*sheet.current)[0]
        if sheet.heading(sheet.current[0]) is not None:
            return None
        return sheet.doc.table.rows[sheet.doc.order[place]] if place < len(sheet.doc.order) else None

    def open_target(self):
        sheet = self.sheet
        if not sheet or not sheet.commit() or sheet.info() is None:
            return
        cell = sheet.picked[1] if sheet.picked else sheet.at(*sheet.current)[1]
        reference = sheet.doc.cells[cell][0].reference
        if not reference:
            return
        row, record = None, self.record()
        value = None if record is None else sheet.doc.effective(record, cell)
        if value is not None:
            table = self.session.load(reference["table"])
            key = table.column[reference["column"]]
            row = next((n for n, r in enumerate(table.rows, 1) if DUPLICATE not in r and records.effective(key, r) == value), None)
            if row is None:
                self.notify(f"{table.name} の {key.name} に {value} はありません")
        self.goto(reference["table"], row, reference["column"] if row else None)

    def list_uses(self):
        if not self.flush():
            return
        record, name = self.record(), self.tab.name
        if record is None:
            return
        found = self.session.uses(name, record)
        places = [(u["table"], u["column"], r["row"], r.get("key")) for u in found for r in u["rows"]]
        self.show_places(f"{self.title(name)} の {self.sheet.row_label(self.sheet.current[0])}の参照元", places)

    def list_table_uses(self, name=None):
        name = name or self.tab.name
        self.show_places(f"{self.title(name)} の参照元", [(t.name, c.name, None, None) for t, c in self.session.catalog.referrers(name)])

    def show_places(self, title, places):
        self.run_dialog(tables.Places(self, title, places))

    @staticmethod
    def run_dialog(dialog):
        done = dialog.exec()
        dialog.deleteLater()
        return done

    # ---- 定義

    def open_system(self, item, cell, rect):
        if self.flush():
            self.popup = open_popup(self, self.tab, item, cell, rect)
            self.update_status()

    def set_system(self, item):
        sheet = self.sheet
        if self.flush() and sheet.info() is not None:
            sheet.pick(item, sheet.info())
            sheet.ask_system()

    def column(self):
        """選んでいるカラム。"""
        sheet = self.sheet
        return sheet.doc.cells[sheet.info()][0] if sheet and sheet.info() is not None else None

    def add_column(self):
        if not self.flush():
            return
        tab, column = self.tab, self.column()
        dialog = tables.NewColumn(self, tab.doc.table, column and column.name)
        if self.run_dialog(dialog):
            self.goto(tab.name, None, dialog.made)

    def copy_column(self):
        if not self.flush():
            return
        tab = self.tab
        dialog = tables.CopyColumn(self, tab.doc.table, self.column())
        if self.run_dialog(dialog):
            self.goto(tab.name, None, dialog.made)

    def take_column(self):
        """選んでいるカラムを、挿入の元にする。"""
        if self.flush():
            self.taken = self.tab.name, self.column().name
            self.update_status()
            self.notify(f"カラム「{self.column().name}」をコピーしました。「カラムを挿入」で、好きな場所に加えられます")

    def taken_column(self):
        """前面のテーブルでコピーしたカラム。なければ None。"""
        table, name = self.taken or (None, None)
        return self.tab.doc.table.column.get(name) if self.tab and self.tab.doc and self.tab.name == table else None

    def follow_column(self, table, old, new):
        """カラムの改名に、挿入の元を合わせる。"""
        if self.taken == (table, old):
            self.taken = table, new

    def insert_column(self):
        if not self.flush():
            return
        tab = self.tab
        dialog = tables.InsertColumn(self, tab.doc.table, self.taken_column(), self.column().name)
        if self.run_dialog(dialog):
            self.goto(tab.name, None, dialog.made)

    def move_column(self, step):
        if not self.flush():
            return
        tab, name = self.tab, self.column().name
        names = [c.name for c in tab.doc.table.columns]
        place = names.index(name) + step
        if not 0 <= place < len(names):
            return
        names.remove(name)
        before = names[place] if place < len(names) else None
        if self.perform([dict(op="MoveColumn", table=tab.name, name=name, before=before)], "カラムの移動", tab):
            self.goto(tab.name, None, name)

    def delete_column(self):
        if self.flush():
            self.perform([dict(op="DeleteColumn", table=self.tab.name, name=self.column().name)], "カラムの削除", self.tab)

    def new_table(self, folder=""):
        if not self.flush():
            return
        dialog = tables.NewTable(self, folder)
        if self.run_dialog(dialog):
            self.open_table(dialog.made)

    def set_table(self, name=None):
        if self.flush():
            self.run_dialog(tables.TableSettings(self, self.session.catalog.require(name or self.tab.name)))

    def copy_table(self, name=None):
        if not self.flush():
            return
        dialog = tables.CopyTable(self, self.session.catalog.require(name or self.tab.name))
        if self.run_dialog(dialog):
            self.open_table(dialog.made)

    def delete_table(self, name=None):
        if self.flush():
            self.apply([dict(op="DeleteTable", table=name or self.tab.name)], "テーブルの削除")

    def move_table(self, name, group, before):
        """一覧でのドラッグ。"""
        if self.session and self.flush() and self.apply([dict(op="MoveTable", table=name, folder=group, before=before)], "テーブルの移動"):
            self.tree.setCurrentItem(self.tree.find(name))

    def chosen_group(self):
        """一覧で選んでいるグループか、選んでいるテーブルが属するグループ。なければ空。"""
        return self.tree.group_of(self.tree.currentItem())

    def chosen_table(self):
        """一覧で選んでいるテーブル。グループを選んでいれば None、何も選んでいなければ、開いているテーブル。"""
        item = self.tree.currentItem()
        return item.data(0, NAME) if item else self.tab and self.tab.name

    def update_targets(self):
        """「テーブル」と「グループ」のメニューを、一覧で選んでいる項目に合わせる。"""
        if "set_group" not in getattr(self, "actions_", {}):
            return
        table = self.chosen_table() if self.session else None
        usable = bool(table) and self.session.catalog.usable(table)
        for key in ("set_table", "copy_table", "table_uses"):
            self.actions_[key].setEnabled(usable)
        # 読めないテーブルも、消すことはできる
        self.actions_["delete_table"].setEnabled(bool(table))
        group = self.chosen_group() if self.session else ""
        name = f"「{groups.title(self.session.catalog, group)}」" if group else ""
        for key, text in (("set_group", "グループの設定…"), ("delete_group", "グループを削除")):
            self.actions_[key].setText(text.replace("グループ", f"グループ{name}", 1))
            self.actions_[key].setEnabled(bool(group))
        for key in ("open_groups", "fold_groups"):
            self.actions_[key].setEnabled(self.tree.has_groups())

    def move_group(self, group, outer, before):
        """一覧でのドラッグ。"""
        opened = (item := self.tree.find(group=group)) and item.isExpanded()
        if self.session and self.flush() and self.apply([dict(op="MoveGroup", group=group, parent=outer, before=before)], "グループの移動"):
            item = self.tree.find(group=groups.join(outer, groups.leaf(group)))
            self.tree.setCurrentItem(item)
            item.setExpanded(opened)

    def rename_item(self, name, group, text):
        """一覧での、表示名の変更。空なら表示名を消す。"""
        if self.session and self.flush():
            change = dict(op="SetGroup", group=group) if name is None else dict(op="SetTable", table=name)
            self.apply([change | dict(values=dict(name=text or None))], "表示名の変更")

    def new_group(self, outer=""):
        if self.flush():
            self.run_dialog(tables.NewGroup(self, outer=outer))

    def set_group(self, group):
        if self.flush():
            self.run_dialog(tables.GroupSettings(self, group))

    def delete_group(self, group):
        if self.flush():
            self.apply([dict(op="DeleteGroup", group=group)], "グループの削除")

    def tree_menu(self, item):
        """一覧の右クリックのメニュー。item がなければ、何もない所とする。"""
        name, group = (item.data(0, NAME), item.data(0, GROUP)) if item else (None, None)
        place, menu = self.tree.group_of(item), QMenu(self)

        def add(text, tip, run, on=True):
            action = menu.addAction(text)
            action.setToolTip(tip)
            action.setEnabled(on)
            action.triggered.connect(lambda: self.guard(run))
        create = lambda: add("テーブルを追加…", "このグループに、テーブルを加えます" if place else "テーブルを加えます", lambda: self.new_table(place))
        if name:
            usable = self.session.catalog.usable(name)
            add("開く", "テーブルをタブで開きます", lambda: self.open_table(name), usable)
            add("名前を変更", "表示名を、一覧の中で書き換えます", lambda: self.tree.rename(item), bool(item.flags() & Qt.ItemFlag.ItemIsEditable))
            add("テーブルの設定…", "ID、表示名、説明、グループなどを変えます", lambda: self.set_table(name), usable)
            create()
            add("テーブルを複製…", "同じ定義のテーブルを、別の名前で作ります", lambda: self.copy_table(name), usable)
            add("テーブルを削除", "確認してから、テーブルを消します", lambda: self.delete_table(name))
            menu.addSeparator()
            add("参照元を表示する", "このテーブルを参照しているカラムを示します", lambda: self.list_table_uses(name), usable)
            menu.addSeparator()
        elif group is not None:
            add("名前を変更", "表示名を、一覧の中で書き換えます", lambda: self.tree.rename(item))
            add("グループの設定…", "ID、表示名、説明を変えます", lambda: self.set_group(group))
        else:
            create()
            menu.addSeparator()
        add("グループを追加…", "このグループの中に、グループを加えます" if place else "テーブルを分けて置く、グループを加えます", lambda: self.new_group(place))
        if group is not None:
            add("グループを削除", "グループと、中のグループと、属するテーブルを消します。テーブルがあれば、先に確認します", lambda: self.delete_group(group))
            menu.addSeparator()
            create()
            names, opened = [name for name in self.members(group) if self.session.catalog.usable(name)], {tab.name for tab in self.pages()}
            add("テーブルをすべて開く", "このグループと、中のグループのテーブルを、すべてタブで開きます", lambda: self.open_group(group), bool(set(names) - opened))
            add("テーブルをすべて閉じる", "このグループと、中のグループのテーブルのタブを、すべて閉じます。未保存の変更があれば、テーブルごとに確認します",
                lambda: self.close_group(group), bool(set(names) & opened))
        menu.addSeparator()
        for text, tip, on in OPENING:
            tip = f"このグループと、中のすべてのグループを{'開きます' if on else 'たたみます'}" if group else tip
            add(text, tip, lambda on=on: self.tree.open_groups(on, group or ""), self.tree.has_groups())
        attach(menu)
        return menu

    def open_tree_menu(self, point):
        """一覧の右クリック。"""
        if not self.session or not self.flush():
            return
        menu = self.tree_menu(self.tree.itemAt(point))
        menu.exec(self.tree.viewport().mapToGlobal(point))
        menu.deleteLater()

    # ---- 見え方

    def arrange(self, cell, point):
        dialog = Arrange(self, self.tab.doc, cell)
        dialog.move(point)
        if dialog.exec():
            self.rearrange()
        dialog.deleteLater()

    def rearrange(self):
        self.tab.doc.refresh(True)
        self.tab.sheet.apply()
        self.tab.sheet.select(0, self.tab.sheet.current[1])
        self.refresh()

    def switch_rows(self, on):
        """選んでいる行を、まとめて有効か無効にする。無効な行が混ざっていれば、すべてを有効にする。"""
        if self.flush():
            self.sheet.switch(self.sheet.chosen_rows(), on)
        # 確認で取り消したときに、チェックを元に戻す
        self.update_status()

    def fold(self):
        if self.flush():
            self.sheet.fold()
        self.update_status()

    def freeze(self, on):
        if self.flush():
            self.sheet.freeze(on)
        self.update_status()

    def hide_disabled(self, on):
        if self.flush():
            self.tab.doc.hide_disabled = on
            self.rearrange()
        self.refresh()

    def clear_view(self):
        if self.flush():
            self.tab.doc.sort, self.tab.doc.filters = None, {}
            self.rearrange()

    def fix_order(self):
        doc = self.tab.doc
        if self.flush() and doc.sort:
            items, doc.sort = doc.fix_order(), None
            self.perform(items, "並べ替えの確定", self.tab)
            self.rearrange()

    # ---- 表示の更新

    def refresh(self):
        if not self.session:
            self.update_status()
            return
        for tab in self.pages():
            if not self.session.catalog.usable(tab.name):
                self.tabs.removeTab(self.tabs.indexOf(tab))
                tab.deleteLater()
        tab = self.tab
        if tab and tab.sheet:
            if tab.doc.seen is None:
                tab.doc.sort, tab.doc.filters = None, {}
            if tab.stale:
                tab.stale = False
                if tab.doc.table.single != isinstance(tab.sheet, Single):
                    self.view["tables"].pop(tab.name, None)
                    for widget in (tab.bar, tab.sheet):
                        widget.hide()
                        widget.deleteLater()
                    tab.sheet = None
                    self.build_tab(tab)
                tab.sheet.refresh()
            tab.bar.refresh(tab.doc)
        dirty = self.session.dirty
        for number, page in enumerate(self.pages()):
            self.tabs.setTabText(number, self.title(page.name) + (" *" if page.name in dirty else ""))
            self.tabs.setTabToolTip(number, page.name)
        self.mark_tabs()
        count = len(dirty - {groups.LAYOUT})
        self.unsaved.setText(f"未保存 {count} テーブル" if count else "未保存 グループと並び順" if dirty else "")
        self.setWindowTitle(f"{self.session.title}{' *' if dirty else ''}　TableMaster")
        self.inspect()
        self.update_status()

    def update_status(self):
        session, sheet = self.session, self.sheet
        grid = sheet if isinstance(sheet, Grid) else None
        filled = bool(sheet) and not sheet.valueless
        for key in ("cut", "paste", "clear", "fill_down", "sequence", "replace"):
            self.actions_[key].setEnabled(filled)
        # 値を編集できないテーブルに残っている行も、写すことと探すことはできる
        for key in ("copy", "find"):
            self.actions_[key].setEnabled(bool(sheet and (filled or sheet.rows())))
        for key in ("insert_rows", "insert_copied", "duplicate_rows", "insert_label", "delete_rows", "stripe"):
            self.actions_[key].setEnabled(bool(grid) and filled)
        for key in ("hide", "freeze"):
            self.actions_[key].setEnabled(bool(grid and (filled or grid.rows())))
        self.actions_["fold"].setEnabled(bool(grid))
        column = self.column()
        own = bool(column) and "definition" not in sheet.doc.table.data
        for key in ("add_column", "take_column", "copy_column", "column_left", "column_right", "delete_column"):
            self.actions_[key].setEnabled(own)
        self.actions_["insert_column"].setEnabled(own and self.taken_column() is not None)
        for item in range(len(LABELS)):
            self.actions_[f"system{item}"].setEnabled(bool(column) and (item != 1 or bool(grid)) and not sheet.doc.settled(item))
        for key in ("new_table", "new_group", "export", "texts", "history", "recovery", "reload"):
            self.actions_[key].setEnabled(bool(session))
        switchable = grid.switchable(grid.chosen_rows()) if grid else []
        self.actions_["enabled"].setEnabled(bool(switchable))
        self.actions_["enabled"].setChecked(bool(switchable) and all(map(grid.doc.enabled, switchable)))
        self.actions_["target"].setEnabled(bool(column and column.reference))
        self.actions_["uses"].setEnabled(self.record() is not None and any(True for _ in session.catalog.referrers(self.tab.name)))
        labels = bool(grid and grid.doc.sections)
        section = grid.doc.section(grid.current[0]) if labels else None
        self.actions_["fold_label"].setEnabled(section is not None)
        for key in ("fold_labels", "open_labels"):
            self.actions_[key].setEnabled(labels)
        for key, on in (("stripe", Grid.striped), ("fold_label", section is not None and id(grid.doc.table.rows[section]) in grid.doc.closed),
                        ("fold", bool(grid and grid.folded)), ("hide", bool(grid and grid.doc.hide_disabled)), ("freeze", bool(grid and grid.frozen))):
            self.actions_[key].setChecked(on)
        if grid and self.tab.bar:
            self.tab.bar.folding.setChecked(grid.folded)
            self.tab.bar.striping.setChecked(Grid.striped)
        self.update_targets()
        typing = bool(sheet and sheet.editor.active) or bool(self.popup)
        self.actions_["save"].setEnabled(bool(session and session.dirty) or typing)
        self.actions_["save_table"].setEnabled(bool(self.tab and session and self.tab.name in session.dirty) or bool(self.tab) and typing)
        for key in ("undo", "redo"):
            stack = getattr(session, f"{key}_stack") if session else []
            self.actions_[key].setEnabled(bool(stack) or bool(sheet and sheet.editor.active))
            self.actions_[key].setText({"undo": "元に戻す", "redo": "やり直し"}[key] + (f": {stack[-1].label}" if stack else ""))
        text = ""
        if sheet and sheet.rows() and sheet.columns():
            r0, r1, c0, c1 = sheet.region()
            row, column = sheet.current
            text = f"{sheet.row_label(row)}　{'ラベル' if sheet.heading(row) is not None else sheet.doc.label(sheet.at(row, column)[1])}"
            if (r0, c0) != (r1, c1):
                text += f"（{r1 - r0 + 1} 行 × {c1 - c0 + 1} 列）"
        self.place.setText(text)
