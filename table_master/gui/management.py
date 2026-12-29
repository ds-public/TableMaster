"""自動復旧と保存履歴のダイアログ。"""

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .tips import Dialog

TOKEN = Qt.ItemDataRole.UserRole
COMMANDS = dict(save="保存", apply="操作列", put="レコードの書き込み", set="値の変更", create="テーブルの作成", duplicate="テーブルの複製",
                rename="テーブルの改名", delete="テーブルの削除", disable="無効化", enable="有効化", recover="復元")
COMMANDS |= {"delete-rows": "レコードの削除", "change-key": "キーの変更", "set-project": "プロジェクトの設定"}
OWNERS = dict(GUI="画面", CLI="AI（CLI）")


def local(text):
    return datetime.fromisoformat(text).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def names(files, count=5):
    """ファイルの一覧を、短い文字にする。"""
    titles = [file.rpartition("/")[2].removesuffix(".json") for file in files]
    return "、".join(titles[:count]) + (f" ほか {len(titles) - count} 件" if len(titles) > count else "")


class Listing(Dialog):
    """一覧と、その下に並べたボタン。"""

    def __init__(self, window, title, text, columns, widths):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle(title)
        self.resize(720, 400)
        layout = QVBoxLayout(self)
        self.head = QLabel(text, wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        layout.addWidget(self.head)
        self.list = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self.list.setHeaderLabels(columns)
        for number, width in enumerate(widths):
            self.list.setColumnWidth(number, width)
        layout.addWidget(self.list, 1)
        self.line = QHBoxLayout()
        self.line.addStretch()
        layout.addLayout(self.line)

    def button(self, text, run, tip=""):
        made = QPushButton(text, autoDefault=False, toolTip=tip)
        made.clicked.connect(lambda: self.window_.guard(run))
        self.line.addWidget(made)
        return made

    def add(self, texts, token=None):
        item = QTreeWidgetItem(texts)
        item.setData(0, TOKEN, token)
        for column, text in enumerate(texts):
            item.setToolTip(column, text)
        self.list.addTopLevelItem(item)
        return item


class Recovery(Listing):
    """退避した内容の一覧。復元、破棄、後で決める、から選ぶ。"""

    def __init__(self, window, recent=False):
        super().__init__(window, "自動復旧", "保存していない変更が残っています。復元すると、未保存の変更として開きます。", ["退避した日時", "テーブル", "備考"], (170, 300))
        self.recent = recent
        self.restore_button = self.button("復元", self.restore, "選んだ内容を、未保存の変更として開きます。元に戻すこともできます")
        self.discard_button = self.button("破棄…", self.discard, "選んだ退避を消します。元に戻せません")
        self.later_button = self.button("後で決める", self.reject, "退避を残します。「ファイル」の「自動復旧…」から、いつでも開けます")
        self.list.currentItemChanged.connect(lambda *_: self.sync())
        self.fill()

    def fill(self):
        self.list.clear()
        self.items = self.window_.session.autosaves(self.recent)
        for item in self.items:
            note = "退避した後に、ほかの保存があります。同じテーブルの、その変更は、復元した内容で置き換わります" if item["baseChanged"] else ""
            self.add([local(item["createdAt"]), names(item["files"] + item["deletedFiles"]), note], item["id"])
        self.list.setCurrentItem(self.list.topLevelItem(0))
        if not self.items:
            self.head.setText("自動復旧用のデータはありません。")
        self.sync()

    def sync(self):
        for button in (self.restore_button, self.discard_button):
            button.setEnabled(self.list.currentItem() is not None)
        self.later_button.setText("後で決める" if self.items else "閉じる")

    def restore(self):
        self.window_.restore_autosave(self.list.currentItem().data(0, TOKEN))
        self.accept()

    def discard(self):
        item = self.list.currentItem()
        if self.window_.ask("退避の破棄", f"{item.text(0)} の退避を消します。元に戻せません。", ["破棄", "キャンセル"]) == 0:
            self.window_.session.discard_autosave(item.data(0, TOKEN))
            self.fill()


class History(Listing):
    """保存履歴。1 世代ずつ、戻すか、やり直す。"""

    def __init__(self, window):
        super().__init__(window, "保存履歴", "", ["状態", "保存した日時", "保存した側", "内容", "ファイル", "説明"], (90, 150, 80, 140, 70))
        self.undo_button = self.button("1 世代戻す", lambda: self.step(True), "最後の保存を取り消し、その前の内容に戻します")
        self.redo_button = self.button("1 世代やり直す", lambda: self.step(False), "戻した保存を、もう一度行います")
        self.button("閉じる", self.accept)
        self.fill()

    def fill(self):
        self.list.clear()
        found = self.window_.session.history()
        for item in found["generations"]:
            self.add(["保存済み" if item["applied"] else "戻した分", local(item["createdAt"]), OWNERS.get(item["owner"], item["owner"]),
                      COMMANDS.get(item["command"], item["command"]), str(item["fileCount"]), item["message"]])
        self.head.setText(f"戻せる保存は {found['undoCount']} 世代、やり直せる保存は {found['redoCount']} 世代です。新しい順に示します。")
        self.undo_button.setEnabled(found["undoCount"] > 0)
        self.redo_button.setEnabled(found["redoCount"] > 0)

    def step(self, undo):
        try:
            self.window_.travel(undo)
        finally:
            self.fill()
