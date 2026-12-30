"""複数の行を持つテーブルの表。1 枚の画面に、固定した部分と動く部分を描き分ける。

すべての部分を同じスクロール量から 1 回で描くため、固定した部分と動く部分がずれない。
"""

from bisect import bisect_right

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPen

from . import document
from .document import LABELS
from .sheet import CONTROL, LEFT, MIDDLE, MOVES, RIGHT, ROW, SHIFT, Sheet, short

SYSTEM = 16
NUMBER, CHECK, MARK = 46, 24, 16
SIDE = NUMBER + CHECK
# システム行の見出しの説明
HEADS = tuple(f"{text}\nセルをダブルクリックすると、設定を開きます" for text in (
    "出力先: クライアント用、サーバー用、共用のどれに出力するか", "キー: レコードを区別し、検索するためのカラム",
    "名前: コードで使う、カラムの名前", "型: 値の種類。→ は、ほかのテーブルの参照を示します",
    "検査: 入力できる値の範囲と、空欄のときに使う既定値", "表示名: 画面に示す、カラムの名前"))
SAMPLES = 200
# 選んでいるシステム行から、データへ移るキー
LEAVING = {*MOVES, *(getattr(Qt.Key, f"Key_{n}") for n in ("PageUp", "PageDown", "Home", "End"))}


class Grid(Sheet):
    menu_asked = Signal(int, object)  # 並べ替えと絞り込みの印を押した列と、画面での位置

    def __init__(self, doc, perform):
        super().__init__(doc, perform)
        self.left = SIDE
        self.folded = False
        self.sizes = {}  # セルの名前から、列幅を得る辞書
        self.drop = None  # ドラッグ中の行を差し込む位置
        self.apply()

    # ---- 寸法

    def apply(self):
        """高さ、列幅、レコードの変更を反映する。"""
        self.shown = [5] if self.folded else list(range(6))
        self.top = len(self.shown) * SYSTEM + 1
        self.lefts = [0]
        for cell in range(len(self.doc.cells)):
            name = self.doc.label(cell)
            if name not in self.sizes:
                self.sizes[name] = self.suitable(cell)
            self.lefts.append(self.lefts[-1] + self.sizes[name])
        super().apply()

    def suitable(self, cell):
        """見出しと、先頭のレコードの内容が収まる幅。"""
        column = self.doc.cells[cell][0]
        bold, normal = QFontMetrics(self.bold), QFontMetrics(self.normal)
        share = max(1, column.length)
        width = max(bold.horizontalAdvance(document.system(self.doc.table, column, 5)[0]) + MARK + 12,
                    *(bold.horizontalAdvance(document.system(self.doc.table, column, item)[0]) + 12
                      + (46 if item == 2 and "obsolete" in column.data else 0) for item in (2, 3, 4))) // share
        rows, values = self.doc.table.rows, set()
        for number in self.doc.order[:SAMPLES]:
            values.add(self.doc.present(column, self.doc.value(rows[number], cell))[:60].split("\n")[0])
        return min(300, max(48, width, *(normal.horizontalAdvance(text) + 14 for text in values or {""})))

    def rows(self):
        # 最後に、新しいレコードを入力するための行を置く
        return len(self.doc.order) + 1 if self.doc.cells else 0

    def columns(self):
        return len(self.doc.cells)

    def at(self, row, column):
        return row, column

    def row_label(self, row):
        return f"{self.doc.number(row)} 行" if row < len(self.doc.order) else "新しい行"

    def ranges(self):
        area = self.viewport().size()
        page = max(1, (area.height() - self.top) // ROW)
        self.verticalScrollBar().setPageStep(page)
        self.verticalScrollBar().setRange(0, max(0, self.rows() - page))
        width = max(1, area.width() - SIDE)
        self.horizontalScrollBar().setPageStep(width)
        self.horizontalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setRange(0, max(0, self.lefts[-1] + 40 - width))
        self.place_editor()

    def x(self, column):
        return SIDE + self.lefts[column] - self.horizontalScrollBar().value()

    def y(self, row):
        return self.top + (row - self.verticalScrollBar().value()) * ROW

    def rect(self, row, column):
        return QRect(self.x(column), self.y(row), self.lefts[column + 1] - self.lefts[column], ROW)

    def column_at(self, x):
        return min(max(0, bisect_right(self.lefts, x - SIDE + self.horizontalScrollBar().value()) - 1), max(0, self.columns() - 1))

    def row_at(self, y):
        return min(max(0, (y - self.top) // ROW + self.verticalScrollBar().value()), max(0, self.rows() - 1))

    def system_rect(self, item, cell):
        start, end = self.span(cell)
        row = self.shown.index(item) if item in self.shown else len(self.shown) - 1
        return QRect(self.x(start), row * SYSTEM, self.x(end) - self.x(start), SYSTEM).intersected(QRect(SIDE, 0, self.viewport().width() - SIDE, self.top))

    def rename(self, old, new):
        self.sizes |= {new + label.removeprefix(old): size for label, size in self.sizes.items() if label.partition("[")[0] == old}

    def widen(self):
        """設定を変えたカラムの見出しが収まるように、列を広げる。"""
        if self.picked:
            for cell in range(*self.span(self.picked[1])):
                name = self.doc.label(cell)
                self.sizes[name] = max(self.sizes[name], self.suitable(cell))
            self.resize_columns()

    def span(self, column):
        """列が属するカラムの、最初の列と最後の次の列。"""
        info, index = self.doc.cells[column]
        first = column - (index or 0)
        return first, first + max(1, info.length)

    # ---- 描画

    def paintEvent(self, event):
        p, c, doc = QPainter(self.viewport()), self.colors(), self.doc
        area, body = self.viewport().rect(), self.body()
        p.fillRect(area, c["head"])
        if not doc.cells:
            p.setPen(c["weak"])
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "カラムがありません")
            return
        table, order = doc.table, doc.order
        first, last = self.column_at(SIDE), self.column_at(area.width())
        top = self.verticalScrollBar().value()
        rows = range(top, min(self.rows(), top + body.height() // ROW + 2))
        r0, r1, c0, c1 = self.region()
        line = QPen(c["line"], 0)
        right, bottom = min(area.width(), self.x(self.columns())), min(area.height(), self.y(self.rows()))
        lines = [(row, table.rows[order[row]] if row < len(order) else {}) for row in rows]

        # データ
        p.setClipRect(body)
        p.fillRect(QRect(SIDE, self.top, right - SIDE, bottom - self.top), c["field"])
        p.setFont(self.normal)
        for column in range(first, last + 1):
            info = doc.cells[column][0]
            x, width = self.x(column), self.lefts[column + 1] - self.lefts[column]
            unused = not table.outputs(info) or bool(info.lost)
            if unused:
                p.fillRect(QRect(x, self.top, width, bottom - self.top), c["disabled"])
            for row, record in lines:
                box, off = QRect(x, self.y(row), width, ROW), not doc.enabled(row)
                if off and not unused:
                    p.fillRect(box, c["disabled"])
                found = doc.problems(row, column)
                if found:
                    p.fillRect(box, c["error" if any(stops for _, stops in found) else "caution"])
                if r0 <= row <= r1 and c0 <= column <= c1 and self.picked is None:
                    p.fillRect(box, c["select"])
                if row < len(order):
                    self.draw_value(p, box, record, column, off or unused, c)
                if found:
                    self.draw_problems(p, box, found, c)
        p.setPen(line)
        for column in range(first, last + 1):
            x = self.x(column + 1) - 1
            p.drawLine(x, self.top, x, bottom - 1)
        for row in rows:
            y = self.y(row + 1) - 1
            p.drawLine(SIDE, y, right - 1, y)
        if self.picked is None:
            self.draw_arrow(p, c)
            p.setPen(QPen(c["accent"], 2))
            p.drawRect(self.rect(*self.current).adjusted(0, 0, -1, -1))
        if self.drop is not None:
            p.fillRect(QRect(SIDE, self.y(self.drop) - 2, right - SIDE, 3), c["accent"])

        # 行番号と有効
        p.setClipRect(QRect(0, self.top, SIDE, body.height()))
        for row, _ in lines:
            y, real = self.y(row), row < len(order)
            if r0 <= row <= r1 and self.picked is None:
                p.fillRect(QRect(0, y, NUMBER, ROW), c["select"])
            p.setPen(c["text"] if r0 <= row <= r1 else c["weak"])
            p.setFont(self.small)
            p.drawText(QRect(0, y, NUMBER - 6, ROW), RIGHT | MIDDLE, str(order[row] + 1) if real else "＋")
            if real:
                self.tick(p, QRect(NUMBER, y, CHECK, ROW), doc.enabled(row), c)
            p.setPen(line)
            p.drawLine(0, y + ROW - 1, SIDE, y + ROW - 1)
        p.drawLine(NUMBER, self.top, NUMBER, bottom - 1)
        p.setPen(QPen(c["edge"], 0))
        p.drawLine(SIDE - 1, self.top, SIDE - 1, bottom - 1)
        if self.drop is not None:
            p.fillRect(QRect(0, self.y(self.drop) - 2, SIDE, 3), c["accent"])

        # システム行
        p.setClipRect(QRect(SIDE, 0, body.width(), self.top))
        column = self.span(first)[0]
        while column <= last:
            start, end = self.span(column)
            self.draw_system(p, start, end, c0 <= end - 1 and start <= c1, c, line)
            column = end
        p.setClipRect(QRect(0, 0, SIDE, self.top))
        for index, item in enumerate(self.shown):
            y = index * SYSTEM
            p.setFont(self.bold if item == 5 else self.small)
            p.setPen(c["text"] if item == 5 else c["weak"])
            text = ("▸ " if self.folded else "▾ ") + LABELS[item] if item == 5 else LABELS[item]
            p.drawText(QRect(6, y, SIDE - 8, SYSTEM), LEFT | MIDDLE, text)
            p.setPen(line)
            p.drawLine(0, y + SYSTEM - 1, SIDE, y + SYSTEM - 1)
        p.setClipping(False)
        p.setPen(QPen(c["edge"], 0))
        p.drawLine(SIDE - 1, 0, SIDE - 1, self.top)
        p.fillRect(QRect(0, self.top - 2, right, 2), c["edge"])

    def draw_system(self, p, start, end, chosen, c, line):
        info = self.doc.cells[start][0]
        x, right = self.x(start), self.x(end)
        if not self.doc.table.outputs(info):
            p.fillRect(QRect(x, 0, right - x, self.top), c["disabled"])
        # 横につなげたセルの文字は、見えている範囲に示す
        seen = max(x, SIDE)
        for index, item in enumerate(self.shown):
            y, (text, weak) = index * SYSTEM, document.system(self.doc.table, info, item)
            box = QRect(seen + 5, y, right - seen - 8, SYSTEM)
            if self.picked == (item, start) or item == 5 and chosen and self.picked is None:
                p.fillRect(QRect(x, y, right - x, SYSTEM), c["select"])
            font = self.bold if item == 5 else self.small
            p.setFont(font)
            width = box.width()
            if item == 2 and "obsolete" in info.data:
                badge = min(42, width)
                mark = QRect(box.right() - badge + 1, y + 1, badge, SYSTEM - 3)
                p.fillRect(mark, c["badge"])
                p.setPen(c["badge_text"])
                p.drawText(mark, Qt.AlignmentFlag.AlignCenter, "非推奨")
                width -= badge + 4
            if item == 5:
                # 並べ替えと絞り込みの印は、要素ごとに置く
                for cell in range(start, end):
                    self.draw_mark(p, self.mark_box(cell, y), cell, c)
                width = min(width, self.x(start + 1) - MARK - seen - 5) if end - start > 1 else width - MARK + 3
            p.setFont(font)
            p.setPen(c["error_mark" if item == 3 and info.lost else "weak" if weak else "text"])
            if text and width > 4:
                p.drawText(box, LEFT | MIDDLE, short(font, text, width))
            p.setPen(line)
            p.drawLine(x, y + SYSTEM - 1, right - 1, y + SYSTEM - 1)
            if found := self.doc.system_marks.get((item, info.name)):
                self.draw_problems(p, QRect(x, y, 10, SYSTEM), found, c)
            if self.picked == (item, start):
                p.setPen(QPen(c["accent"], 2))
                p.drawRect(QRect(x + 1, y + 1, right - x - 3, SYSTEM - 2))
        p.setPen(line)
        p.drawLine(right - 1, 0, right - 1, self.top)

    def mark_box(self, cell, y=None):
        return QRect(self.x(cell + 1) - MARK - 1, (len(self.shown) - 1) * SYSTEM if y is None else y, MARK, SYSTEM - 2)

    def draw_mark(self, p, box, cell, c):
        sort, filtered = self.doc.sort, cell in self.doc.filters
        sorting = sort and sort[0] == cell
        text = ("▼" if sort[1] else "▲") if sorting else "▾"
        if filtered:
            p.fillRect(box.adjusted(1, 1, -1, 0), c["accent"])
        p.setFont(self.small)
        p.setPen(c["field"] if filtered else c["accent"] if sorting else c["weak"])
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # ---- 操作

    def select(self, row, column, extend=False, show=True):
        self.picked = None
        super().select(row, column, extend, show)

    def navigate(self, key, held):
        if key == Qt.Key.Key_A and held & CONTROL:
            return self.select_all()
        plain = not held & (CONTROL | SHIFT | Qt.KeyboardModifier.AltModifier)
        if key in MOVES and plain and self.doc.cells:
            down, right = MOVES[key]
            if self.picked:
                item, start = self.picked
                row = self.shown.index(item) + down if item in self.shown else 0
                if row >= len(self.shown):
                    self.select(self.verticalScrollBar().value(), start)
                    return True
                start = self.span(self.span(start)[1] % self.columns() if right > 0 else start - 1 if start else 0)[0] if right else start
                self.pick(self.shown[max(0, row)], start)
                return True
            if down < 0 and self.current[0] == 0:
                # 表の上端から、システム行へ移る
                self.pick(5, self.span(self.current[1])[0])
                return True
        if self.picked and key not in LEAVING:
            return False
        self.picked = None
        return super().navigate(key, held)

    def pick(self, item, start):
        """システム行のセルを選ぶ。"""
        self.picked = (item, start)
        self.reveal((min(self.verticalScrollBar().value(), max(0, self.rows() - 1)), start))
        self.moved.emit()
        self.viewport().update()

    def select_all(self):
        self.picked = None
        self.select_range((0, 0), (max(0, len(self.doc.order) - 1), self.columns() - 1))
        return True

    def chosen_rows(self):
        """選んでいる範囲の、レコードがある行。"""
        r0, r1, _, _ = self.region()
        return range(r0, min(r1 + 1, len(self.doc.order))) if self.picked is None else range(0)

    def whole_rows(self):
        _, _, c0, c1 = self.region()
        return c0 == 0 and c1 == self.columns() - 1

    def insert_rows(self):
        """選んでいる行と同じ数の、空の行を加える。"""
        if self.picked:
            return
        r0, r1, _, _ = self.region()
        count = r1 - r0 + 1
        if self.perform(self.doc.insert(r0, count), "行の挿入"):
            place = r0
            if self.doc.viewing:
                # 並べ替えや絞り込みの間は、加えた行が末尾に見える
                place = len(self.doc.order) - count
            self.select_range((place, 0), (place + count - 1, self.columns() - 1))
            self.reveal()

    def delete_rows(self):
        rows = self.chosen_rows()
        if rows and self.perform(self.doc.rows_op("DeleteRows", rows), "行の削除"):
            self.select(rows[0], self.current[1])

    def switch(self, rows, enabled):
        rows = [row for row in rows if self.doc.enabled(row) != enabled]
        if rows:
            self.perform(self.doc.rows_op("EnableRows" if enabled else "DisableRows", rows), "有効にする" if enabled else "無効にする")

    def move_rows(self, rows, place):
        """選んでいる行を、place の行の前へ移す。"""
        if rows[0] <= place <= rows[-1] + 1:
            return
        before = self.doc.number(place) if place < len(self.doc.order) else len(self.doc.table.rows) + 1
        if self.perform(self.doc.rows_op("MoveRows", rows, before=before), "行の移動"):
            first = place - (len(rows) if place > rows[0] else 0)
            self.select_range((first, 0), (first + len(rows) - 1, self.columns() - 1))

    # ---- マウス

    def border(self, x, y):
        """列の境目の上なら、その列。"""
        if y < self.top and x > SIDE and self.columns():
            for column in (self.column_at(x - 4), self.column_at(x + 4)):
                if abs(self.x(column + 1) - x) <= 3:
                    return column
        return None

    def mousePressEvent(self, event):
        x, y = event.position().toPoint().toTuple()
        button = event.button()
        if button == Qt.MouseButton.RightButton:
            self.press_right(x, y)
            return
        if button != Qt.MouseButton.LeftButton or not self.doc.cells or not self.commit():
            return
        border, extend = self.border(x, y), bool(event.modifiers() & SHIFT)
        outside = y >= self.y(self.rows()) or x >= self.x(self.columns())
        if border is not None:
            self.drag = ("width", border, x - self.lefts[border + 1] + self.lefts[border])
        elif y < self.top:
            self.press_head(x, y, extend, outside)
        elif y >= self.y(self.rows()):
            pass
        elif x < NUMBER:
            self.press_number(self.row_at(y), extend)
        elif x < SIDE:
            row, rows = self.row_at(y), self.chosen_rows()
            if row < len(self.doc.order):
                self.switch(rows if row in rows and self.picked is None else [row], not self.doc.enabled(row))
        elif not outside:
            self.press_cell(self.row_at(y), self.column_at(x), x, y, extend)
        self.place_editor()
        self.viewport().update()

    def press_right(self, x, y):
        """範囲の外を右クリックしたときは、先にそこを選ぶ。"""
        if not self.doc.cells or not self.commit() or y >= self.y(self.rows()):
            return
        row, column = self.row_at(y), self.column_at(x)
        if y < self.top:
            if SIDE <= x < self.x(self.columns()):
                self.pick(self.shown[min(y // SYSTEM, len(self.shown) - 1)], self.span(column)[0])
            return
        self.picked = None
        r0, r1, c0, c1 = self.region()
        if x < SIDE:
            if not (r0 <= row <= r1 and self.whole_rows()):
                self.press_number(row, False)
                self.drag = None
        elif not (r0 <= row <= r1 and c0 <= column <= c1):
            self.select(row, column)

    def press_head(self, x, y, extend, outside):
        item = self.shown[min(y // SYSTEM, len(self.shown) - 1)]
        if x < SIDE:
            if item == 5:
                self.fold()
            return
        if outside:
            return
        column = self.column_at(x)
        start, end = self.span(column)
        if item != 5:
            self.pick(item, start)
        elif self.mark_box(column).contains(x, y):
            self.menu_asked.emit(column, self.viewport().mapToGlobal(self.mark_box(column).bottomLeft()))
        else:
            # 表示名のセルは、列の見出しを兼ねる
            self.picked = None
            last = max(0, len(self.doc.order) - 1)
            first = self.current[1] if extend else start
            self.select_range((0, first), (last, end - 1 if start >= first else start))
            self.start_drag("columns")

    def press_number(self, row, extend):
        rows = self.chosen_rows()
        self.picked = None
        if not extend and self.whole_rows() and row in rows and len(self.doc.order) > 1 and not self.doc.viewing:
            self.drag = ("move", rows, row)
            return
        self.select_range((self.current[0] if extend else row, 0), (row, self.columns() - 1))
        self.start_drag("rows")

    def press_cell(self, row, column, x, y, extend):
        record, cell = self.record(row, column)
        same = (row, column) == self.current and self.picked is None
        if same and not extend and (arrow := self.arrow()) and arrow.contains(x, y):
            self.drop_down()
            return
        self.select(row, column, extend)
        if self.doc.cells[cell][0].type == "bool" and not extend and row < len(self.doc.order):
            box = QRect(0, 0, 15, 15)
            box.moveCenter(self.rect(row, column).center())
            if same or box.contains(x, y):
                self.toggle()
                return
        self.start_drag("cells")

    def mouseMoveEvent(self, event):
        x, y = event.position().toPoint().toTuple()
        if self.drag is None:
            self.viewport().setCursor(Qt.CursorShape.SplitHCursor if self.border(x, y) is not None else Qt.CursorShape.ArrowCursor)
        elif self.drag[0] == "width":
            _, column, origin = self.drag
            self.sizes[self.doc.label(column)] = max(24, x - origin)
            self.resize_columns()
        elif self.drag[0] == "move":
            _, rows, start = self.drag
            if self.row_at(y) != start or self.drop is not None:
                self.drop = min(len(self.doc.order), max(0, (y - self.top + ROW // 2) // ROW + self.verticalScrollBar().value()))
                self.viewport().update()
        else:
            self.dragged(x, y)

    def resize_columns(self):
        self.lefts = [0]
        for cell in range(self.columns()):
            self.lefts.append(self.lefts[-1] + self.sizes[self.doc.label(cell)])
        self.ranges()
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        drag, drop = self.drag, self.drop
        self.drop = None
        super().mouseReleaseEvent(event)
        if isinstance(drag, tuple) and drag[0] == "move":
            if drop is None:
                self.select_range((drag[2], 0), (drag[2], self.columns() - 1))
            else:
                self.move_rows(drag[1], drop)
            self.viewport().update()

    def mouseDoubleClickEvent(self, event):
        x, y = event.position().toPoint().toTuple()
        border = self.border(x, y)
        if border is not None:
            self.sizes[self.doc.label(border)] = self.suitable(border)
            self.resize_columns()
        elif self.body().contains(x, y) and y < self.y(self.rows()) and x < self.x(self.columns()):
            if self.doc.cells[self.current[1]][0].type != "bool":
                self.edit()
        elif y < self.top and SIDE <= x < self.x(self.columns()) and not self.mark_box(self.column_at(x)).contains(x, y):
            self.pick(self.shown[min(y // SYSTEM, len(self.shown) - 1)], self.span(self.column_at(x))[0])
            self.ask_system()
        else:
            self.mousePressEvent(event)

    def fold(self):
        self.folded = not self.folded
        if self.folded:
            self.picked = None
        self.apply()

    def describe(self, x, y):
        """省いた文字と、画面に示していない情報。"""
        if not self.doc.cells or y >= self.y(self.rows()) or x >= self.x(self.columns()):
            return ""
        if x < SIDE:
            if y < self.top:
                fold = "ここをクリックすると、システム行をたたむか、開きます" if y >= self.top - SYSTEM - 1 else ""
                return "\n".join(filter(None, (HEADS[self.item_at(y)], fold)))
            return "有効なレコードだけを出力します" if x >= NUMBER else "選んだ行をドラッグすると、順番を変えます" if not self.doc.viewing else ""
        column = self.column_at(x)
        if y >= self.top:
            return self.describe_value(self.row_at(y), column)
        info, index = self.doc.cells[column]
        item = self.item_at(y)
        if item == 5 and self.mark_box(column).contains(x, y):
            return "並べ替えと絞り込みを設定します"
        return describe_system(self.doc, info, item) + (f"\n要素 {index}" if item == 5 and index is not None else "")

    def item_at(self, y):
        """その高さに示している、システム行の番号。"""
        return self.shown[min(y // SYSTEM, len(self.shown) - 1)]

    def spot(self, x, y):
        if not self.doc.cells or y >= self.y(self.rows()) or x >= self.x(self.columns()):
            return QRect()
        if x < SIDE:
            if y < self.top:
                return QRect(0, min(y // SYSTEM, len(self.shown) - 1) * SYSTEM, SIDE, SYSTEM)
            return QRect(NUMBER, self.y(self.row_at(y)), CHECK, ROW) if x >= NUMBER else QRect(0, self.y(self.row_at(y)), NUMBER, ROW)
        column = self.column_at(x)
        if y >= self.top:
            return self.rect(self.row_at(y), column)
        item, mark = self.item_at(y), self.mark_box(column)
        return mark if item == 5 and mark.contains(x, y) else self.system_rect(item, column)


def describe_system(doc, info, item):
    text, _ = document.system(doc.table, info, item)
    lines = [text, *(("エラー: " if stops else "警告: ") + str(problem) for problem, stops in doc.system_marks.get((item, info.name), ()))]
    if item == 0 and "target" not in info.data:
        lines.append("テーブルの設定に従います")
    if item == 2 and "obsolete" in info.data:
        lines.append(f"非推奨: {info.data['obsolete']}")
    if item == 3 and info.reference:
        lines.append(f"型: {document.actual_type(info)}")
    if item == 3 and info.lost:
        lines.append("前の値は残っています。元に戻す操作でも、参照先と型が戻ります")
    if item == 5:
        lines.append(info.data.get("description", ""))
    return "\n".join(filter(None, lines))
