"""主画面の左の、テーブルの一覧。グループを木の形で示し、ドラッグでの移動と、その場での名前の変更ができる。"""

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QPushButton, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..core import groups
from ..core.tables import ENUM, READ_ONLY, READ_WRITE, TYPE
from . import theme
from .forms import KINDS

# 項目が示すテーブルの名前と、グループの id。もう一方は None とする。TITLE は設定された表示名、
# PARTS は、件数の前と後ろに示す文字
NAME, GROUP, TITLE, PARTS = (Qt.ItemDataRole.UserRole + n for n in range(4))
SHOWN = 10
# テーブルの種類と、1 行だけかの組ごとの、印の文字。色は、theme の種類と同じ名前のものを使う。文字がなければ、行を表す線を描く
MARKS = {(ENUM, False): "E"} | {(kind, single): "1" if single else "" for kind in (TYPE, READ_ONLY, READ_WRITE) for single in (False, True)}


def describe_group(catalog, group):
    info = groups.info(catalog, group)
    return "\n".join(filter(None, (f"ID: {group}", info.get("memo"))))


def kind_of(table):
    return table.kind, table.single and table.kind != ENUM


def describe_kind(kind):
    """種類の説明。"""
    return KINDS[kind[0]] + ("" if kind[0] == ENUM else "、1 行だけ" if kind[1] else "、複数の行")


def canvas():
    """印を描く、16 px 四方の画像。"""
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    return image


def fixed_icon(image):
    """選んでいる項目でも、Qt に色を変えさせない印。"""
    icon = QIcon(image)
    icon.addPixmap(image, QIcon.Mode.Selected)
    return icon


def folder_icon():
    """グループの印。フォルダの形を塗りつぶす。"""
    image = canvas()
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.color("folder"))
    p.drawPolygon(QPolygonF([QPointF(*point) for point in ((1, 13), (1, 3.5), (2, 2.5), (6, 2.5), (7.5, 4.5), (14, 4.5), (15, 5.5), (15, 13))]))
    p.drawRoundedRect(QRectF(1, 6, 14, 8), 1.2, 1.2)
    # 手前の面との境目
    p.setPen(QPen(theme.color("field"), 1))
    p.drawLine(QLineF(1.5, 6.5, 14.5, 6.5))
    p.end()
    return fixed_icon(image)


def kind_icon(kind):
    """テーブルの種類の印。枠の中に 1 文字か、行を表す線を示す。"""
    letter, colour = MARKS[kind], theme.color(kind[0])
    image = canvas()
    p, font = QPainter(image), QFont()
    font.setPixelSize(11)
    font.setBold(True)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(colour, 1.4))
    # 選んでいる項目の下地の上でも、色を見分けられるようにする
    p.setBrush(theme.color("field"))
    p.drawRoundedRect(QRect(1, 2, 13, 12), 3, 3)
    p.setFont(font)
    if letter:
        p.drawText(QRect(1, 2, 14, 12), Qt.AlignmentFlag.AlignCenter, letter)
    else:
        p.drawLines([QLineF(4, y, 11, y) for y in (5.2, 8, 10.8)])
    p.end()
    return fixed_icon(image)


class Rename(QStyledItemDelegate):
    """表示名を、一覧の中で書き換える欄。項目は変えず、操作列を適用してから一覧を作り直す。"""

    def createEditor(self, parent, option, index):
        # 行の高さに収まるように、余白を減らす
        return QLineEdit(parent, styleSheet="padding:0 2px; border-radius:0;", placeholderText=index.data(NAME) or groups.leaf(index.data(GROUP)), toolTip="表示名。空にすると、ID を示します。Esc で取り消します")

    def setEditorData(self, editor, index):
        editor.setText(index.data(TITLE) or "")
        editor.selectAll()

    def setModelData(self, editor, model, index):
        text = editor.text().strip()
        if text != (index.data(TITLE) or ""):
            self.parent().renamed.emit(index.data(NAME), index.data(GROUP), text)


class Tree(QTreeWidget):
    dropped = Signal(str, str, object)  # 動かすテーブルと、移す先のグループと、すぐ後ろになるテーブル。末尾なら None
    group_dropped = Signal(str, str, object)  # 動かすグループと、移す先の外側のグループと、すぐ後ろになるグループ。末尾なら None
    renamed = Signal(object, object, str)  # テーブルの名前か、グループの id と、新しい表示名

    def __init__(self):
        super().__init__(headerHidden=True, indentation=14)
        self.setDragEnabled(True)
        self.setAlternatingRowColors(True)
        self.setAcceptDrops(True)
        # 落とす場所の印は、グループの行と、テーブルの行の間だけに出すため、自前で描く
        self.setDropIndicatorShown(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.setItemDelegate(Rename(self))
        # ドラッグしている項目の（テーブル、グループ）と、落とす場所の（グループ、すぐ後ろの項目、印の位置）
        self.moving = self.place = None
        self.shown = lambda name: True  # そのテーブルを今開いているか
        self.pressed = None  # 選んである項目を押した場合の、その項目
        # ダブルクリックと区別するため、少し待ってから書き換えを始める
        self.waiting = QTimer(self, singleShot=True, interval=QApplication.doubleClickInterval())
        self.waiting.timeout.connect(self.rename)

    # ---- 表示

    def fill(self, catalog, count):
        """count は、テーブルの有効なレコードの数を得る関数。たたんだグループと、選んでいる項目は保つ。"""
        self.waiting.stop()
        self.pressed = None
        self.icons = {kind: kind_icon(kind) for kind in MARKS} | dict(folder=folder_icon())
        folded = {item.data(0, GROUP) for item in self.each() if item.data(0, GROUP) is not None and not item.isExpanded()}
        chosen = self.currentItem() and self.identity(self.currentItem())
        self.clear()
        self.place = None
        if not catalog:
            return
        places, members = {"": self.invisibleRootItem()}, groups.tables(catalog)
        amount = {}
        for group, names in members.items():
            # 外側のグループにも数える
            while group:
                amount[group] = amount.get(group, 0) + len(names)
                group = groups.parent(group)
        for group in groups.known(catalog):
            item = places[group] = QTreeWidgetItem(places[groups.parent(group)], [f"{groups.title(catalog, group)} ({amount.get(group, 0)})"])
            item.setData(0, GROUP, group)
            item.setIcon(0, self.icons["folder"])
            item.setData(0, TITLE, groups.info(catalog, group).get("name"))
            item.setForeground(0, theme.color("weak"))
            item.setToolTip(0, describe_group(catalog, group))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setExpanded(group not in folded)
        for group, names in members.items():
            for name in names:
                self.add(places[group], catalog, name)
        self.recount(count)
        for item in self.each():
            if chosen and self.identity(item) == chosen:
                self.setCurrentItem(item)
        # 選ぶと、Qt がグループを開くため、たたみ直す
        for item in self.each():
            if item.data(0, GROUP) in folded:
                item.setExpanded(False)

    def has_groups(self):
        return any(item.data(0, GROUP) is not None for item in self.each())

    def open_groups(self, on, group=""):
        """group と、その中のすべてのグループを、開くか、たたむ。空なら、すべてのグループとする。"""
        self.waiting.stop()
        for item in self.each():
            if item.data(0, GROUP) is not None and groups.under(item.data(0, GROUP), group):
                item.setExpanded(on)
        if on and self.currentItem() and self.reachable(self.currentItem()):
            self.scrollToItem(self.currentItem())

    @staticmethod
    def reachable(item):
        """外側のグループが、すべて開いているか。"""
        while item := item.parent():
            if not item.isExpanded():
                return False
        return True

    def point(self, name):
        """テーブルを選び、見えるようにする。たたんだグループは開く。"""
        if item := self.find(name):
            outer = item
            while outer := outer.parent():
                outer.setExpanded(True)
            self.setCurrentItem(item)
            self.scrollToItem(item)

    def settle(self, name):
        """ほかの項目を選んでいれば、テーブルを選び直す。グループは開かず、見えなければ何も選ばない。"""
        item = self.currentItem()
        if item and item.data(0, NAME) != name:
            item = self.find(name)
            if item and not self.reachable(item):
                item = None
            self.setCurrentItem(item)
            if item is None:
                self.clearSelection()

    def add(self, parent, catalog, name):
        table, marks = catalog.tables.get(name), []
        if not catalog.usable(name):
            marks.append("誤りあり")
        if table and any(c.lost for c in table.columns):
            marks.append("型が不明")
        if table and table.obsolete is not None:
            marks.append("非推奨")
        if table and not table.outputs():
            marks.append("出力しない")
        item = QTreeWidgetItem(parent, [""])
        item.setData(0, PARTS, (table.title if table else name, "".join(f"　[{mark}]" for mark in marks)))
        item.setData(0, NAME, name)
        item.setData(0, TITLE, table and table.data.get("name"))
        kind = kind_of(table) if table else None
        if kind:
            item.setIcon(0, self.icons[kind])
        lines = [f"ID: {name}", table.data.get("memo", "") if table else "", describe_kind(kind) if kind else "", f"非推奨: {table.obsolete}" if table and table.obsolete else ""]
        if not catalog.usable(name):
            problems = [*catalog.broken.get(name, ()), *(table.problems if table else ()), *(table.source.problems if table and table.source else ())]
            lines += [p.message for p in problems[:SHOWN]]
        if lost := [c.name for c in table.columns if c.lost] if table else ():
            lines.append(f"型が不明なカラム: {'、'.join(lost)}")
        if not catalog.usable(name) or lost:
            item.setForeground(0, theme.color("warning"))
        elif marks:
            item.setForeground(0, theme.color("weak"))
        item.setToolTip(0, "\n".join(filter(None, lines)))
        if table:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        else:
            # 定義を読めないファイルは、動かすことも、表示名を変えることもできない
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)

    def recount(self, count):
        """テーブルの項目に、有効なレコードの数を付ける。"""
        for item in self.each():
            if name := item.data(0, NAME):
                (title, marks), number = item.data(0, PARTS), count(name)
                text = title + (f" ({number})" if number is not None else "") + marks
                if text != item.text(0):
                    item.setText(0, text)

    @staticmethod
    def identity(item):
        return item.data(0, NAME), item.data(0, GROUP)

    def each(self, parent=None):
        parent = parent or self.invisibleRootItem()
        for number in range(parent.childCount()):
            yield parent.child(number)
            yield from self.each(parent.child(number))

    def find(self, name=None, group=None):
        return next((item for item in self.each() if self.identity(item) == (name, group)), None)

    def group_of(self, item):
        """項目が示すか、属するグループの id。"""
        if item is None or item is self.invisibleRootItem():
            return ""
        group = item.data(0, GROUP)
        return self.group_of(item.parent()) if group is None else group

    # ---- 名前の変更

    def rename(self, item=None):
        """表示名を、その場で書き換える。"""
        item = item or self.currentItem()
        if item and item.flags() & Qt.ItemFlag.ItemIsEditable:
            self.scrollToItem(item)
            self.editItem(item)

    def mousePressEvent(self, event):
        self.waiting.stop()
        item, point = self.itemAt(event.position().toPoint()), event.position().toPoint()
        plain = event.button() == Qt.MouseButton.LeftButton and event.modifiers() == Qt.KeyboardModifier.NoModifier
        # 初めのクリックは、選ぶか開くために使う。開閉の印は、名前に含めない
        again = item and item.isSelected() and self.visualItemRect(item).contains(point) and (item.data(0, NAME) is None or self.shown(item.data(0, NAME)))
        self.pressed = item if plain and again else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self.pressed = self.pressed, None
        super().mouseReleaseEvent(event)
        if pressed and self.itemAt(event.position().toPoint()) is pressed:
            self.waiting.start()

    def mouseDoubleClickEvent(self, event):
        self.waiting.stop()
        self.pressed = None
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        self.waiting.stop()
        if event.key() == Qt.Key.Key_F2 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.rename()
        else:
            super().keyPressEvent(event)

    # ---- ドラッグ

    def target(self, point):
        """落とす場所。落とせなければ None。"""
        return self.group_target(point) if self.moving and self.moving[1] is not None else self.table_target(point)

    def group_target(self, point):
        """グループの上端はその前、下端はその後ろ、中ほどはその中とする。属するテーブルの上は、そのグループの中とする。"""
        moving, item = self.moving[1], self.itemAt(point)
        group = self.group_of(item)
        if not group:
            # 最も外側の末尾。最後のグループの範囲の下に示す
            items = [each for each in self.inner(None) if not each.isHidden()]
            last = self.visualItemRect(self.bottom(items[-1])) if items else QRect()
            return "", None, QRect(0, last.bottom(), self.viewport().width(), 1)
        owner = item if item.data(0, GROUP) is not None else item.parent()
        box = self.visualItemRect(owner)
        edge = max(3, box.height() // 4)
        if owner is item and point.y() < box.top() + edge:
            place = groups.parent(group), group, QRect(box.left(), box.top(), box.width(), 1)
        elif owner is item and point.y() > box.bottom() - edge:
            inner = self.inner(owner) if owner.isExpanded() else []
            if inner:
                place = group, inner[0].data(0, GROUP), QRect(box.left() + self.indentation(), box.bottom(), box.width() - self.indentation(), 1)
            else:
                place = groups.parent(group), self.after(owner), QRect(box.left(), box.bottom(), box.width(), 1)
        else:
            place = group, None, box
        outer, before, mark = place
        if groups.under(outer, moving):
            return None
        return outer, self.after(self.find(group=moving)) if before == moving else before, mark

    def inner(self, item):
        """すぐ中にあるグループの項目。"""
        item = item or self.invisibleRootItem()
        return [child for n in range(item.childCount()) if (child := item.child(n)).data(0, GROUP) is not None]

    def after(self, item):
        """同じ場所で、すぐ後ろにあるグループの id。動かしているグループは飛ばす。"""
        items = [each.data(0, GROUP) for each in self.inner(item.parent())]
        rest = [each for each in items[items.index(item.data(0, GROUP)) + 1:] if each != self.moving[1]]
        return rest[0] if rest else None

    def bottom(self, item):
        """開いている範囲の、いちばん下の項目。"""
        while item.isExpanded() and (seen := [item.child(n) for n in range(item.childCount()) if not item.child(n).isHidden()]):
            item = seen[-1]
        return item

    def table_target(self, point):
        item = self.itemAt(point)
        if item is None:
            return "", None, QRect()
        box = self.visualItemRect(item)
        if item.data(0, GROUP) is not None:
            return item.data(0, GROUP), None, box
        after = point.y() > box.center().y()
        parent = item.parent() or self.invisibleRootItem()
        place = parent.indexOfChild(item) + after
        # すぐ後ろが動かすテーブル自身なら、その次を基準にする
        moving = self.moving and self.moving[0]
        names = [name for n in range(place, parent.childCount()) if (name := parent.child(n).data(0, NAME)) not in (None, moving)]
        return self.group_of(item), names[0] if names else None, QRect(box.left(), box.bottom() if after else box.top(), box.width(), 1)

    def startDrag(self, actions):
        item = self.currentItem()
        self.pressed = None
        self.moving = item and self.identity(item)
        try:
            super().startDrag(Qt.DropAction.MoveAction)
        finally:
            self.moving = None
            self.show_place(None)

    def show_place(self, place):
        if place != self.place:
            self.place = place
            self.viewport().update()

    def dragEnterEvent(self, event):
        super().dragEnterEvent(event)
        event.setAccepted(self.moving is not None)

    def dragMoveEvent(self, event):
        # 端での自動スクロールは、Qt に任せる
        super().dragMoveEvent(event)
        place = self.target(event.position().toPoint()) if self.moving else None
        event.setAccepted(place is not None)
        self.show_place(place)

    def dragLeaveEvent(self, event):
        super().dragLeaveEvent(event)
        self.show_place(None)

    def dropEvent(self, event):
        """項目は動かさず、操作列を適用してから一覧を作り直す。"""
        if self.moving and (place := self.target(event.position().toPoint())):
            group, before, _ = place
            if self.moving[1] is None:
                self.dropped.emit(self.moving[0], group, before)
            else:
                self.group_dropped.emit(self.moving[1], group, before)
        # Qt に、元の項目を消させない
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.show_place(None)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.place:
            p, box = QPainter(self.viewport()), self.place[2]
            p.setPen(QPen(theme.color("accent"), 2))
            if box.height() > 1:
                p.drawRect(box.adjusted(1, 1, -1, -1))
            elif box.height():
                p.drawLine(box.topLeft(), box.topRight())


class Side(QWidget):
    """主画面の左の欄。たたむと、開くボタンだけの細い帯になる。"""

    folded = Signal(bool)  # 開いているか

    WIDTH, LEAST = 240, 120

    def __init__(self, search, tree):
        super().__init__()
        self.wide = self.WIDTH  # 開いているときの幅
        self.search, self.tree = search, tree
        self.fold = QPushButton(checkable=True, checked=True, objectName="fold")
        self.fold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fold.setFixedWidth(26)
        layout, line = QVBoxLayout(self), QHBoxLayout(spacing=4)
        layout.setContentsMargins(6, 6, 0, 6)
        line.addWidget(self.fold)
        line.addWidget(search, 1)
        layout.addLayout(line)
        layout.addWidget(tree, 1)
        layout.addStretch()
        self.fold.toggled.connect(self.open_)
        self.show_state(True)

    def strip(self):
        """たたんだときの幅。"""
        return self.fold.width() + 6

    def open_(self, on):
        if not on:
            self.wide = max(self.LEAST, self.width())
        self.show_state(on)
        self.folded.emit(on)

    def show_state(self, on):
        self.fold.setText("◂" if on else "▸")
        self.fold.setToolTip("テーブルの一覧をたたみます" if on else "テーブルの一覧を開きます")
        self.search.setVisible(on)
        self.tree.setVisible(on)
        self.setMinimumWidth(self.LEAST if on else self.strip())
        self.setMaximumWidth(16777215 if on else self.strip())
