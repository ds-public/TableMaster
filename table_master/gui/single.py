"""1 行だけのテーブルの表。カラムを縦に並べる。"""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter, QPen

from . import document
from .grid import HEADS, describe_system
from .sheet import CONTROL, LEFT, MIDDLE, MOVES, SHIFT, Sheet, short

# 見出し、示すシステム行の番号（値は None）、はじめの幅
PARTS = (("表示名", 5, 170), ("値", None, 260), ("名前", 2, 150), ("型", 3, 150), ("検査", 4, 200), ("出力先", 0, 110))
VALUE = 1


class Single(Sheet):
    def __init__(self, doc, perform):
        super().__init__(doc, perform)
        self.sizes = {title: width for title, _, width in PARTS}
        self.folded = False
        self.apply()

    def apply(self):
        self.top = self.system_height + 1
        self.lefts = [0]
        for title, _, _ in PARTS:
            self.lefts.append(self.lefts[-1] + self.sizes[title])
        self.left = self.lefts[VALUE]
        super().apply()

    def rows(self):
        return len(self.doc.cells)

    def columns(self):
        return 1

    def at(self, row, column):
        return 0, row

    def row_label(self, row):
        return "値"

    def body(self):
        size = self.viewport().size()
        return QRect(0, self.top, size.width(), size.height() - self.top)

    def ranges(self):
        area = self.viewport().size()
        page = max(1, (area.height() - self.top) // self.row_height)
        self.verticalScrollBar().setPageStep(page)
        self.verticalScrollBar().setRange(0, max(0, self.rows() - page))
        self.horizontalScrollBar().setPageStep(area.width())
        self.horizontalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setRange(0, max(0, self.lefts[-1] - area.width()))
        self.place_editor()

    def x(self, part):
        return self.lefts[part] - self.horizontalScrollBar().value()

    def y(self, row):
        return self.top + (row - self.verticalScrollBar().value()) * self.row_height

    def rect(self, row, column):
        return QRect(self.x(VALUE), self.y(row), self.lefts[VALUE + 1] - self.lefts[VALUE], self.row_height)

    def column_at(self, x):
        return 0

    def row_at(self, y):
        return min(max(0, (y - self.top) // self.row_height + self.verticalScrollBar().value()), max(0, self.rows() - 1))

    def paintEvent(self, event):
        p, c, doc = QPainter(self.viewport()), self.colors(), self.doc
        area = self.viewport().rect()
        p.fillRect(area, c["head"])
        top = self.verticalScrollBar().value()
        rows = range(top, min(self.rows(), top + area.height() // self.row_height + 2))
        right, bottom = self.x(len(PARTS)), min(area.height(), self.y(self.rows()))
        line, (r0, r1, _, _) = QPen(c["line"], 0), self.region()
        p.setClipRect(self.body())
        for row in rows:
            record, cell = self.record(row, 0)
            info, index = doc.cells[cell]
            unused = not doc.table.outputs(info) or bool(info.lost) or self.valueless
            for part, (_, item, _) in enumerate(PARTS):
                box = QRect(self.x(part), self.y(row), self.lefts[part + 1] - self.lefts[part], self.row_height)
                if item is None:
                    found, chosen = doc.problems(0, cell), r0 <= row <= r1 and self.picked is None
                    p.fillRect(box, c["select"] if chosen else c["error" if any(s for _, s in found) else "caution"] if found
                               else c["disabled"] if unused else c["field"])
                    p.setFont(self.normal)
                    self.draw_value(p, box, record, cell, unused, c)
                    if found:
                        self.draw_problems(p, box, found, c)
                    continue
                if unused and not self.valueless or doc.settled(item):
                    p.fillRect(box, c["disabled"])
                found = doc.system_marks.get((item, info.name))
                if found:
                    self.draw_problems(p, box, found, c)
                text, weak = document.system(doc.table, info, item)
                if index is not None and item in (5, 2):
                    text += f"[{index}]"
                width = box.width() - 10
                if item == 2 and "obsolete" in info.data:
                    mark = QRect(box.right() - 45, box.y() + 3, 42, self.row_height - 7)
                    p.fillRect(mark, c["badge"])
                    p.setFont(self.small)
                    p.setPen(c["badge_text"])
                    p.drawText(mark, Qt.AlignmentFlag.AlignCenter, "非推奨")
                    width -= 46
                font = self.bold if item == 5 else self.small
                p.setFont(font)
                p.setPen(c["error_mark" if item == 3 and info.lost else "obsolete" if item == 2 and "obsolete" in info.data else "weak" if weak else "text"])
                p.drawText(box.adjusted(5, 0, -5, 0), LEFT | MIDDLE, short(font, text, width))
        p.setPen(line)
        for row in rows:
            y = self.y(row + 1) - 1
            p.drawLine(0, y, right - 1, y)
        for part in range(len(PARTS)):
            p.drawLine(self.x(part + 1) - 1, self.top, self.x(part + 1) - 1, bottom - 1)
        if self.rows():
            if self.picked is None:
                self.draw_arrow(p, c)
            p.setPen(QPen(c["accent"], 2))
            p.drawRect((self.system_rect(*self.picked) if self.picked else self.rect(*self.current)).adjusted(0, 0, -1, -1))
        p.setClipping(False)
        p.setFont(self.small)
        for part, (title, _, _) in enumerate(PARTS):
            p.setPen(c["weak"])
            p.drawText(QRect(self.x(part) + 5, 0, self.lefts[part + 1] - self.lefts[part] - 8, self.system_height), LEFT | MIDDLE, title)
            p.setPen(line)
            p.drawLine(self.x(part + 1) - 1, 0, self.x(part + 1) - 1, self.top)
        p.fillRect(QRect(0, self.top - 2, right, 2), c["edge"])

    def system_rect(self, item, cell):
        part = next(n for n, (_, i, _) in enumerate(PARTS) if i == item)
        return QRect(self.x(part), self.y(cell), self.lefts[part + 1] - self.lefts[part], self.row_height)

    def select(self, row, column, extend=False, show=True):
        self.picked = None
        super().select(row, column, extend, show)

    def pick(self, item, cell):
        self.picked = item, cell
        self.moved.emit()
        self.viewport().update()

    def navigate(self, key, held):
        if key == Qt.Key.Key_A and held & Qt.KeyboardModifier.ControlModifier:
            return self.select_all()
        if key in MOVES and self.rows() and not held & (SHIFT | CONTROL | Qt.KeyboardModifier.AltModifier):
            down, right = MOVES[key]
            row = self.picked[1] if self.picked else self.current[0]
            part = next(n for n, (_, i, _) in enumerate(PARTS) if i == self.picked[0]) if self.picked else VALUE
            if right or self.picked:
                part = min(max(part + right, 0), len(PARTS) - 1)
                if part == VALUE:
                    self.select(row + down, 0)
                else:
                    self.pick(PARTS[part][1], self.clamp(row + down, 0)[0])
                return True
        return super().navigate(key, held)

    def select_all(self):
        self.picked = None
        self.select_range((0, 0), (self.rows() - 1, 0))
        return True

    def border(self, x, y):
        if y < self.top:
            return next((part for part in range(len(PARTS)) if abs(self.x(part + 1) - x) <= 3), None)
        return None

    def press_right(self, x, y):
        """範囲の外を右クリックしたときは、先にそこを選ぶ。"""
        if not self.rows() or not self.commit() or not self.top <= y < self.y(self.rows()):
            return
        row, item = self.row_at(y), PARTS[self.part_at(x)][1]
        r0, r1, _, _ = self.region()
        if item is not None:
            self.pick(item, row)
        elif not r0 <= row <= r1 or self.picked is not None:
            self.select(row, 0, show=False)

    def mousePressEvent(self, event):
        if self.begin_hand(event):
            return
        x, y = event.position().toPoint().toTuple()
        if not self.rows() or not self.commit():
            return
        border = self.border(x, y)
        if border is not None:
            self.drag = ("width", border, x - self.sizes[PARTS[border][0]])
        elif self.top <= y < self.y(self.rows()):
            row = self.row_at(y)
            item = PARTS[self.part_at(x)][1]
            if item is not None:
                self.pick(item, row)
                return
            same = (row, 0) == self.current and self.picked is None
            if same and (arrow := self.arrow()) and arrow.contains(x, y):
                self.drop_down()
                return
            self.again = same and self.extent == self.current and not event.modifiers() & SHIFT and self.direct(row)
            self.select(row, 0, bool(event.modifiers() & SHIFT), show=False)
            if self.doc.cells[row][0].type == "bool" and self.rect(row, 0).contains(x, y):
                box = QRect(0, 0, 15, 15)
                box.moveCenter(self.rect(row, 0).center())
                if same or box.contains(x, y):
                    self.toggle()
                    return
            self.start_drag("cells")

    def part_at(self, x):
        return next((n for n in range(len(PARTS)) if x < self.x(n + 1)), len(PARTS) - 1)

    def mouseMoveEvent(self, event):
        if self.move_hand(event):
            return
        x, y = event.position().toPoint().toTuple()
        if self.drag is None:
            self.viewport().setCursor(Qt.CursorShape.SplitHCursor if self.border(x, y) is not None else Qt.CursorShape.ArrowCursor)
        elif self.drag[0] == "width":
            self.sizes[PARTS[self.drag[1]][0]] = max(40, x - self.drag[2])
            self.apply()
        else:
            self.dragged(x, y)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.mousePressEvent(event)
            return
        x, y = event.position().toPoint().toTuple()
        item = PARTS[self.part_at(x)][1]
        if self.top <= y < self.y(self.rows()) and item is not None:
            self.pick(item, self.row_at(y))
            self.ask_system()
        elif self.rows() and self.picked is None and self.rect(*self.current).contains(x, y):
            if self.doc.cells[self.current[0]][0].type != "bool":
                self.edit()

    def describe(self, x, y):
        if y >= self.y(self.rows()) or x >= self.x(len(PARTS)):
            return ""
        item = PARTS[self.part_at(x)][1]
        if y < self.top:
            return "値: ゲームで使うデータ" if item is None else HEADS[item]
        row = self.row_at(y)
        return self.describe_value(row, 0) if item is None else describe_system(self.doc, self.doc.cells[row][0], item)

    def spot(self, x, y):
        if y >= self.y(self.rows()) or x >= self.x(len(PARTS)):
            return QRect()
        part = self.part_at(x)
        top, height = (0, self.top) if y < self.top else (self.y(self.row_at(y)), self.row_height)
        return QRect(self.x(part), top, self.sizes[PARTS[part][0]], height)
