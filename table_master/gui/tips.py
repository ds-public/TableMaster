"""部品の説明（TIPS）を、マウスを重ねた瞬間に示す。

コピー元: TileMapMaster tile_map_master/gui/tips.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: ボタンの説明を、このツールのものだけにした。

説明は、部品の toolTip と、一覧の項目の ToolTipRole をそのまま使う。画面を表示するときに、中の部品へまとめて組み込む。

Qt 標準のツールチップは表示が遅れ、下の部品への操作も受け止める。そのため、マウスを妨げない専用の表示を使う。
"""

from html import escape

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDialog, QLabel, QMenu, QPushButton, QWidget)
from shiboken6 import isValid

from . import theme

SWITCH = "マウスを重ねた部品の説明を、表示するか切り替えます"
SHOW_TIME, GAP, WIDTH = 12000, 3, 640
ROLE = Qt.ItemDataRole.ToolTipRole
E = QEvent.Type
# 色を付ける範囲の、始まり（色の用途ごと）と終わり。文字としては使われない番号を選ぶ
STARTS, END = dict(marked="\ue000", obsolete="\ue002"), "\ue001"
HIDING = {E.Leave, E.Hide, E.MouseButtonPress, E.Wheel, E.KeyPress}
CHANGING = {E.ToolTipChange, E.EnabledChange}

# 文字だけで働きが決まるボタン。ダイアログにも使う。
BUTTONS = {
    "OK": "入力した内容で決めます", "キャンセル": "何もせずに閉じます", "閉じる": "この画面を閉じます", "開く": "選んだものを開きます",
    "保存": "未保存の変更を保存します", "保存しない": "未保存の変更を捨てます", "参照…": "フォルダを選ぶ画面を開きます",
    "追加": "入力した内容で加えます", "複製": "入力した名前で複製します", "挿入": "入力した名前で、選んだ位置に加えます", "設定する": "入力した内容に変えます",
    "入力する": "選んだ範囲に、連番を入れます", "エクスポート": "検査してから、選んだ用途のデータを出力します",
    "プロジェクト作成": "フォルダを作り、新しいプロジェクトを開きます", "キーを削除": "このキーを取り除きます。カラムの値は残ります",
    "強制解除": "AI の作業を待たずに、操作できるように戻します", "解除する": "AI の作業を打ち切ります", "やめる": "何もせずに戻ります",
}


class Tips(QObject):
    """すべての画面で共通の説明表示。"""

    enabled = True
    _shared = None

    def __init__(self, parent):
        super().__init__(parent)
        self.target = self.label = self.text = None
        self.timer = QTimer(self, singleShot=True, interval=SHOW_TIME)
        self.timer.timeout.connect(self.hide)
        parent.applicationStateChanged.connect(self.state_changed)

    @classmethod
    def shared(cls):
        if cls._shared is None or not isValid(cls._shared):
            cls._shared = cls(QApplication.instance())
        return cls._shared

    @classmethod
    def set_enabled(cls, on):
        cls.enabled = on
        if not on:
            cls.shared().hide()

    def state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.hide()

    def eventFilter(self, target, event):
        kind = event.type()
        if kind == E.ToolTip:
            # 標準の表示は使わない。
            return True
        if kind in HIDING:
            if target is self.target:
                self.hide()
        elif isinstance(target, QMenu):
            if kind == E.MouseMove:
                self.follow_menu(target, target.actionAt(event.position().toPoint()))
        elif kind == E.Enter:
            text = message(target)
            if text:
                self.show(target, text)
        elif kind == E.ToolTipChange and target.property("tipsLive") and target.underMouse():
            # 中の場所によって説明が変わる部品。マウスの近くに出す。
            self.show(target, message(target), QRect(QCursor.pos(), QSize(1, 16)))
        elif kind in CHANGING and target is self.target:
            self.show(target, message(target))
        return False

    def follow_menu(self, menu, action):
        """メニューの項目の説明を、メニューの横に出す。使えない項目では、その理由を示す。"""
        text = action_message(action) if action else ""
        rect = menu.actionGeometry(action) if action else QRect()
        self.show(menu, text, QRect(menu.mapToGlobal(QPoint(0, rect.y())), QSize(menu.width(), rect.height())), True)

    def show(self, target, text, rect=None, side=False):
        """rect は、説明を添える画面上の四角。side なら右に、ほかは下に出す。"""
        if target is self.target and text == self.text and rect is None:
            return
        self.hide()
        # ほかのアプリの使用中に出すと、Windows が主画面をダイアログの手前へ移してしまう。
        if not Tips.enabled or not text or not active():
            return
        rect = rect or QRect(target.mapToGlobal(QPoint(0, 0)), target.size())
        label = label_of(target.window())
        # 前に決めた大きさが残っていると、測る大きさに影響する。
        label.setMinimumSize(0, 0)
        label.setWordWrap(False)
        dress(label, text)
        size = label.sizeHint()
        if size.width() > WIDTH:
            label.setWordWrap(True)
            size = QSize(WIDTH, label.heightForWidth(WIDTH))
        label.setFixedSize(size)
        area = target.screen().availableGeometry()
        if side:
            x, y = rect.right() + GAP, rect.top()
            if x + size.width() > area.right():
                x = rect.left() - size.width() - GAP
        else:
            x, y = rect.left(), rect.bottom() + GAP
            if y + size.height() > area.bottom():
                y = rect.top() - size.height() - GAP
        label.move(max(area.left(), min(x, area.right() - size.width())),
                   max(area.top(), min(y, area.bottom() - size.height())))
        label.show()
        label.raise_()
        self.target, self.label, self.text = target, label, text
        self.timer.start()

    def hide(self):
        # ダイアログごと消えた場合は、表示も先に消えている。
        if self.label is not None and isValid(self.label):
            self.label.hide()
        self.target = self.label = self.text = None
        self.timer.stop()


def mark(text, use="marked"):
    """説明の中で、色を付ける文字にする。marked は黄色で目立たせ、obsolete は非推奨の名前の色にする。"""
    return f"{STARTS[use]}{text}{END}"


def dress(label, text):
    """説明を示す。利用者と AI が書いた文字は、どの場合も書式として解釈させない。"""
    if END in text:
        text = escape(text).replace(END, "</span>").replace("\n", "<br>")
        for use, start in STARTS.items():
            back = f" background-color:{theme.code('marked_back')};" if use == "marked" else ""
            text = text.replace(start, f'<span style="color:{theme.code(use)};{back}">')
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText(f'<div style="white-space:pre-wrap;">{text}</div>')
    else:
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)


def active():
    return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


def label_of(window):
    """画面ごとの表示。画面と一緒に消えるよう、画面の子にする。"""
    label = window.findChild(QLabel, "tips", Qt.FindChildOption.FindDirectChildrenOnly)
    if label is None:
        kind = Qt.WindowType
        label = QLabel(window, kind.ToolTip | kind.WindowTransparentForInput | kind.WindowDoesNotAcceptFocus)
        label.setObjectName("tips")
        label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    return label


def about(widget, text):
    """部品の働きの説明を付ける。使えない理由や、選択中の項目の説明は、これとは別に toolTip に入れる。"""
    widget.setProperty("tipsAbout", text)


def message(widget):
    """働きの説明に、使えない理由か、選択中の項目の説明を添える。数値の欄には、入力できる範囲も添える。"""
    base, text = widget.property("tipsAbout"), widget.toolTip()
    if base:
        text = f"{base}\n今は使えません: {text}" if text and not widget.isEnabled() else "\n".join(filter(None, (base, text)))
    if text and isinstance(widget, QAbstractSpinBox) and widget.isEnabled():
        text += f"\n入力できる範囲: {widget.minimum():.10g}～{widget.maximum():.10g}"
    return text


def action_message(action):
    """メニューの項目の説明。付けていない項目は空とする。"""
    text = action.toolTip()
    # 説明がなければ、Qt は項目名を返す。
    return "" if text.removesuffix("…") == action.text().replace("&", "").removesuffix("…") else text


def live(widget):
    """中の場所によって説明が変わる部品にする。"""
    widget.setProperty("tipsLive", True)


def watch(widget):
    """説明の表示を組み込む。何度呼んでもよい。"""
    if widget.property("tipsWatched"):
        return
    widget.setProperty("tipsWatched", True)
    tips = Tips.shared()
    if not isinstance(widget, QAbstractItemView):
        widget.installEventFilter(tips)
        if isinstance(widget, QComboBox):
            watch(widget.view())
        return
    # 一覧では、マウスのある項目の説明を示す。項目に説明がなければ、一覧そのものの説明とする。
    port = widget.viewport()
    port.installEventFilter(tips)
    widget.setMouseTracking(True)

    def enter(index):
        rect = widget.visualRect(index)
        tips.show(port, index.data(ROLE) or widget.toolTip(), QRect(port.mapToGlobal(rect.topLeft()), rect.size()))

    widget.entered.connect(enter)
    widget.viewportEntered.connect(tips.hide)


def attach(root):
    """root と、その中の部品に組み込む。部品の内側で Qt が作る部品は除く。"""
    for widget in (root, *root.findChildren(QWidget)):
        if not widget.objectName().startswith("qt_") and not isinstance(widget.parent(), (QAbstractSpinBox, QComboBox)):
            if isinstance(widget, QPushButton) and not message(widget) and widget.text() in BUTTONS:
                about(widget, BUTTONS[widget.text()])
            watch(widget)


class Dialog(QDialog):
    """表示するときに、中の部品へ説明の表示を組み込むダイアログ。"""

    def showEvent(self, event):
        super().showEvent(event)
        attach(self)
