"""複数の行を持つテーブルの表。1 枚の画面に、固定した部分と動く部分を描き分ける。

すべての部分を同じスクロール量から 1 回で描くため、固定した部分と動く部分がずれない。
"""

from bisect import bisect_left, bisect_right

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPen

from ..core.forms import DUPLICATE, LABEL
from . import clipboard, document
from .document import LABELS
from .sheet import CONTROL, LEFT, MIDDLE, MOVES, RIGHT, SHIFT, Sheet, short
from .tips import mark

NUMBER, CHECK, MARK = 46, 24, 16
SIDE = NUMBER + CHECK
FOLD = 18  # ラベルの行の、折り畳みの印の幅
EMPTY = "（ラベル）"
# システム行の見出しの説明
HEADS = tuple(f"{text}\nセルをダブルクリックすると、設定を開きます" for text in (
    "出力先: クライアント用、サーバー用、共用のどれに出力するか", "キー: レコードを区別し、検索するためのカラム",
    "名前: コードで使う、カラムの名前", "型: 値の種類。→ は、ほかのテーブルの参照を示します",
    "検査: 入力できる値の範囲と、空欄のときに使う既定値", "表示名: 画面に示す、カラムの名前"))
SAMPLES = 200
# 選んでいるシステム行から、データへ移るキー
LEAVING = {*MOVES, *(getattr(Qt.Key, f"Key_{n}") for n in ("PageUp", "PageDown", "Home", "End"))}


class Grid(Sheet):
    striped = True  # 有効な行の色を、1 行ごとに変えるか。すべての表に共通
    menu_asked = Signal(int, object)  # 並べ替えと絞り込みの印を押した列と、画面での位置

    def __init__(self, doc, perform):
        super().__init__(doc, perform)
        self.left = SIDE
        self.folded = False
        self.sizes = {}  # セルの名前から、列幅を得る辞書
        self.drop = None  # ドラッグ中の行を差し込む位置
        self.frozen = None  # 固定した行の最初と、最後の次、同じく列
        self.apply()

    # ---- 寸法

    def apply(self):
        """高さ、列幅、レコードの変更を反映する。"""
        self.shown = [5] if self.folded else list(range(6))
        self.top = len(self.shown) * self.system_height + 1
        self.lefts = [0]
        for cell in range(len(self.doc.cells)):
            name = self.doc.label(cell)
            if name not in self.sizes:
                self.sizes[name] = self.suitable(cell)
            self.lefts.append(self.lefts[-1] + self.sizes[name])
        if not self.rows():
            self.frozen = None
        if self.frozen:
            # 固定していない行と列を、少なくとも 1 つは残す
            r0, r1, c0, c1 = self.frozen
            r1, c1 = min(r1, self.rows() - 1), min(c1, self.columns() - 1)
            r0, c0 = min(r0, r1), min(c0, c1)
            self.frozen = (r0, r1, c0, c1) if self.rows() and (r1 > r0 or c1 > c0) else None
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
        # 最後に、新しいレコードを入力するための行を置く。値を編集できないテーブルには置かない
        if self.valueless:
            return len(self.doc.order)
        return len(self.doc.order) + 1 if self.doc.cells else 0

    def columns(self):
        return len(self.doc.cells)

    def at(self, row, column):
        return row, column

    def row_label(self, row):
        return f"{self.doc.number(row)} 行" if row < len(self.doc.order) else "新しい行"

    # ---- ラベルの行

    def heading(self, row):
        return self.doc.heading(row)

    def set_heading(self, row, text):
        if text != self.heading(row):
            self.perform([dict(op="SetLabel", table=self.doc.name, rows=[self.doc.number(row)], label=text)], "ラベルの変更")

    def close_labels(self, numbers, on):
        """行の番号で指定したラベルを折り畳むか、開く。固定した行と選んでいる行は、同じ行のままにする。"""
        order = self.doc.order
        real = lambda place: order[place] if place < len(order) else len(self.doc.table.rows)
        edges = [real(n) for n in self.frozen[:2]] if self.frozen else None
        chosen = real(self.current[0])
        self.doc.close(numbers, on)
        order, sort = self.doc.order, self.doc.sort
        if chosen in self.doc.owner and chosen not in order:
            chosen = self.doc.owner[chosen]
        row = order.index(chosen) if chosen in order else len(order)
        if edges and not sort:
            self.frozen = (*(bisect_left(order, n) for n in edges), *self.frozen[2:])
        self.apply()
        self.select(row, self.current[1], show=False)

    def fold_label(self, row=None):
        """選んでいる行が属するラベルを、折り畳むか、開く。"""
        number = self.doc.section(self.current[0] if row is None else row)
        if number is not None and self.commit():
            self.close_labels([number], id(self.doc.table.rows[number]) not in self.doc.closed)

    def fold_labels(self, on):
        if self.commit():
            self.close_labels(list(self.doc.sections), on)

    # 固定した行と列は、表の左上に置いたままにする。残りは、固定した分を詰めて並べ、スクロールで動かす。
    # 固定した行より前の行も、スクロールで見られる。

    def held(self):
        """（固定した行の数、固定した列の幅）。"""
        if not self.frozen:
            return 0, 0
        r0, r1, c0, c1 = self.frozen
        return r1 - r0, self.lefts[c1] - self.lefts[c0]

    def holds_row(self, row):
        return bool(self.frozen) and self.frozen[0] <= row < self.frozen[1]

    def holds_column(self, column):
        return bool(self.frozen) and self.frozen[2] <= column < self.frozen[3]

    def pane(self, row, column):
        """セルが見える範囲。固定した部分と重なる所を除く。"""
        height, width = self.held()
        body = self.body()
        return body.adjusted(0 if self.holds_column(column) or self.heading(row) is not None else width, 0 if self.holds_row(row) else height * self.row_height, 0, 0)

    def line(self, row):
        """縦のスクロール量で表した、行の位置。固定した行なら None。"""
        if self.holds_row(row):
            return None
        return row - self.held()[0] if self.frozen and row >= self.frozen[1] else row

    def first_row(self):
        """見えている最初の行。"""
        return self.row_at(self.top)

    def freeze(self, on=True):
        """選んでいるセルの、上に見えている行と、左に見えている列を固定する。"""
        if on and self.doc.cells:
            self.frozen = None
            self.ranges()
            self.reveal()
            row, column = self.current
            top, left = self.first_row(), self.column_at(SIDE)
            self.frozen = (min(top, row), row, min(left, column), column)
            if self.frozen[0] == row and self.frozen[2] == column:
                self.frozen = None
                self.complain("上にも左にも、固定する行と列がありません。固定する行の下、列の右のセルを選んでください。")
            self.apply()
            if self.frozen:
                self.verticalScrollBar().setValue(self.frozen[0])
                self.horizontalScrollBar().setValue(self.lefts[self.frozen[2]])
        else:
            self.frozen = None
            self.apply()

    def ranges(self):
        area, (height, held) = self.viewport().size(), self.held()
        page = max(1, (area.height() - self.top) // self.row_height - height)
        self.verticalScrollBar().setPageStep(page)
        self.verticalScrollBar().setRange(0, max(0, self.rows() - height - page))
        width = max(1, area.width() - SIDE - held)
        self.horizontalScrollBar().setPageStep(width)
        self.horizontalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setRange(0, max(0, self.lefts[-1] - held + 40 - width))
        self.place_editor()

    def x(self, column):
        """列の左端。列の数を渡すと、表の右端。"""
        if self.holds_column(column):
            return SIDE + self.lefts[column] - self.lefts[self.frozen[2]]
        width = self.held()[1]
        before = 0 if self.frozen and column >= self.frozen[3] else width
        return SIDE + before + self.lefts[column] - self.horizontalScrollBar().value()

    def right(self, column):
        """列の右端の次。固定した列の境目では、次の列の左端と違う。"""
        return self.x(column) + self.lefts[column + 1] - self.lefts[column]

    def y(self, row):
        line = self.line(row)
        if line is None:
            return self.top + (row - self.frozen[0]) * self.row_height
        return self.top + (self.held()[0] + line - self.verticalScrollBar().value()) * self.row_height

    def rect(self, row, column):
        if self.heading(row) is not None:
            # ラベルは、横にスクロールしても左端に示す
            return QRect(SIDE, self.y(row), max(120, min(self.viewport().width(), self.x(self.columns())) - SIDE), self.row_height)
        return QRect(self.x(column), self.y(row), self.lefts[column + 1] - self.lefts[column], self.row_height)

    def column_at(self, x):
        place, width = x - SIDE, self.held()[1]
        if width and place < width:
            place = max(0, place) + self.lefts[self.frozen[2]]
        else:
            place += self.horizontalScrollBar().value() - width
            if width and place >= self.lefts[self.frozen[2]]:
                place += width
        return min(max(0, bisect_right(self.lefts, place) - 1), max(0, self.columns() - 1))

    def row_at(self, y):
        place, height = (y - self.top) // self.row_height, self.held()[0]
        if height and place < height:
            place = max(0, place) + self.frozen[0]
        else:
            place += self.verticalScrollBar().value() - height
            if height and place >= self.frozen[0]:
                place += height
        return min(max(0, place), max(0, self.rows() - 1))

    def part(self, column):
        """列が属するカラムのうち、固定した部分との境目で切れずに続く範囲。"""
        start, end = self.span(column)
        for edge in self.frozen[2:] if self.frozen else ():
            if edge <= column:
                start = max(start, edge)
            else:
                end = min(end, edge)
        return start, end

    def system_rect(self, item, cell):
        start, end = self.part(cell)
        row, left = self.shown.index(item) if item in self.shown else len(self.shown) - 1, self.pane(0, start).left()
        return QRect(self.x(start), row * self.system_height, self.right(end - 1) - self.x(start), self.system_height).intersected(QRect(left, 0, self.viewport().width() - left, self.top))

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
        order, (height, width) = doc.order, self.held()
        # 固定した部分と動く部分の、（行、上端、高さ）と（列、左端、幅）
        top, left = self.top + height * self.row_height, SIDE + width
        count = (area.height() - top) // self.row_height + 2
        row_parts = [(range(*self.frozen[:2]) if height else [], self.top, height * self.row_height),
                     (self.moving_rows(count), top, area.height() - top)]
        first, last = self.column_at(left), self.column_at(max(left, area.width()))
        column_parts = [(range(*self.frozen[2:]) if width else [], SIDE, width),
                        ([n for n in range(first, last + 1) if not self.holds_column(n)], left, area.width() - left)]
        line = QPen(c["line"], 0)
        right, bottom = min(area.width(), max(left, self.x(self.columns()))), min(area.height(), max(top, self.y(self.rows())))
        for rows, y, tall in row_parts:
            lines = [(row, doc.table.rows[order[row]] if row < len(order) else {}) for row in rows]
            for columns, x, wide in column_parts:
                if rows and columns:
                    p.setClipRect(QRect(x, y, wide, tall).intersected(body))
                    self.draw_cells(p, lines, columns, right, bottom, c, line)
            if rows:
                p.setClipRect(QRect(SIDE, y, area.width() - SIDE, tall).intersected(body))
                self.draw_labels(p, lines, right, c, line)
            p.setClipRect(QRect(0, y, SIDE, tall).intersected(QRect(0, self.top, SIDE, body.height())))
            self.draw_numbers(p, lines, bottom, c, line)
        _, _, c0, c1 = self.region()
        for columns, x, wide in column_parts:
            p.setClipRect(QRect(x, 0, wide, self.top))
            place = 0
            while place < len(columns):
                start, end = self.part(columns[place])
                self.draw_system(p, start, end, c0 <= end - 1 and start <= c1, c, line)
                while place < len(columns) and columns[place] < end:
                    place += 1
        p.setClipping(False)
        p.setPen(QPen(c["edge"], 0))
        if height:
            p.drawLine(0, top - 1, right - 1, top - 1)
        if width:
            p.drawLine(left - 1, 0, left - 1, bottom - 1)
        p.setClipRect(QRect(0, 0, SIDE, self.top))
        for index, item in enumerate(self.shown):
            y = index * self.system_height
            if item == 5:
                p.fillRect(QRect(0, y, SIDE, self.system_height), c["heading"])
            p.setFont(self.bold if item == 5 else self.small)
            p.setPen(c["text"] if item == 5 else c["weak"])
            text = ("▸ " if self.folded else "▾ ") + LABELS[item] if item == 5 else LABELS[item]
            p.drawText(QRect(6, y, SIDE - 8, self.system_height), LEFT | MIDDLE, text)
            p.setPen(line)
            p.drawLine(0, y + self.system_height - 1, SIDE, y + self.system_height - 1)
        p.setClipping(False)
        if self.valueless and not self.rows():
            p.setFont(self.normal)
            p.setPen(c["weak"])
            p.drawText(QRect(SIDE + 8, self.top + 8, max(0, area.width() - SIDE - 16), 24), LEFT | MIDDLE, document.VALUELESS)
        p.setPen(QPen(c["edge"], 0))
        p.drawLine(SIDE - 1, 0, SIDE - 1, self.top)
        p.fillRect(QRect(0, self.top - 2, right, 2), c["edge"])

    def moving_rows(self, count):
        """スクロールで動く部分に見えている行。"""
        height, start = self.held()[0], self.verticalScrollBar().value()
        lines = range(start, min(self.rows() - height, start + count))
        return [n + height if height and n >= self.frozen[0] else n for n in lines]

    def draw_cells(self, p, lines, columns, right, bottom, c, line):
        """1 つの部分の、データのセルを描く。"""
        doc, table, order = self.doc, self.doc.table, self.doc.order
        r0, r1, c0, c1 = self.region()
        p.fillRect(QRect(SIDE, self.top, right - SIDE, bottom - self.top), c["field"])
        p.setFont(self.normal)
        for column in columns:
            info = doc.cells[column][0]
            x, width = self.x(column), self.lefts[column + 1] - self.lefts[column]
            unused = not table.outputs(info) or bool(info.lost) or self.valueless
            if unused:
                p.fillRect(QRect(x, self.top, width, bottom - self.top), c["disabled"])
            for row, record in lines:
                if self.heading(row) is not None:
                    continue
                # キーが重なっている行は、直す必要があるキーだけを、ふつうの見え方にする
                fixing = bool(doc.repeated) and row < len(order) and order[row] in doc.repeated
                box, off = QRect(x, self.y(row), width, self.row_height), not doc.enabled(row) and (not fixing or doc.locked(row, column) is not None)
                if row >= len(order):
                    # 新しいレコードを入力する行
                    p.fillRect(box, c["append"])
                elif off and not unused:
                    p.fillRect(box, c["disabled"])
                elif self.striped and not unused and row < len(order) and doc.striped[row]:
                    p.fillRect(box, c["stripe"])
                found = doc.problems(row, column)
                if found and not (fixing and not any(stops for _, stops in found)):
                    p.fillRect(box, c["error" if any(stops for _, stops in found) else "caution"])
                if r0 <= row <= r1 and c0 <= column <= c1 and self.picked is None:
                    p.fillRect(box, c["select"])
                if row < len(order):
                    self.draw_value(p, box, record, column, off or unused, c)
                if found:
                    self.draw_problems(p, box, found, c)
        p.setPen(line)
        for column in columns:
            x = self.right(column) - 1
            p.drawLine(x, self.top, x, bottom - 1)
        for row, _ in lines:
            y = self.y(row) + self.row_height - 1
            p.drawLine(SIDE, y, right - 1, y)
        # 選んでいるセルの枠は、そのセルがある部分にだけ描く
        row, column = self.current
        if self.picked is None and self.heading(row) is None and self.holds_row(row) == self.holds_row(lines[0][0]) and self.holds_column(column) == self.holds_column(columns[0]):
            self.draw_arrow(p, c)
            p.setPen(QPen(c["accent"], 2))
            p.drawRect(self.rect(row, column).adjusted(0, 0, -1, -1))
        if self.drop is not None and (self.holds_row(self.drop) == self.holds_row(lines[0][0])):
            p.fillRect(QRect(SIDE, self.y(self.drop) - 2, right - SIDE, 3), c["accent"])

    def draw_labels(self, p, lines, right, c, line):
        """1 つの部分の、ラベルの行を描く。文字の左端は、どのラベルでも同じにする。"""
        r0, r1, _, _ = self.region()
        for row, _ in lines:
            text = self.heading(row)
            if text is None:
                continue
            box, chosen = self.rect(row, 0), self.picked is None and r0 <= row <= r1
            p.fillRect(QRect(SIDE, box.top(), right - SIDE, self.row_height), c["select" if chosen else "label"])
            p.setFont(self.heavy)
            p.setPen(c["label_text"] if text else c["weak"])
            p.drawText(box.adjusted(6, 0, -5, 0), LEFT | MIDDLE, short(self.heavy, text or EMPTY, box.width() - 12))
            p.setPen(line)
            p.drawLine(SIDE, box.bottom(), right - 1, box.bottom())
            if self.picked is None and row == self.current[0]:
                p.setPen(QPen(c["accent"], 2))
                p.drawRect(box.adjusted(0, 0, -1, -1))
            if self.drop == row:
                p.fillRect(QRect(SIDE, box.top() - 2, right - SIDE, 3), c["accent"])

    def draw_numbers(self, p, lines, bottom, c, line):
        """1 つの部分の、行番号と有効の印を描く。"""
        order, (r0, r1, _, _) = self.doc.order, self.region()
        for row, _ in lines:
            y, real = self.y(row), row < len(order)
            if self.heading(row) is not None:
                p.fillRect(QRect(0, y, SIDE, self.row_height), c["select" if r0 <= row <= r1 and self.picked is None else "label"])
                p.setPen(c["label_text"])
                p.setFont(self.bold)
                p.drawText(QRect(4, y, FOLD, self.row_height), LEFT | MIDDLE, "▶" if self.doc.is_closed(row) else "▼")
                p.drawText(QRect(FOLD, y, SIDE - FOLD - 4, self.row_height), LEFT | MIDDLE, str(self.doc.amount(row)))
                p.setPen(line)
                p.drawLine(0, y + self.row_height - 1, SIDE, y + self.row_height - 1)
                continue
            if not real:
                p.fillRect(QRect(0, y, SIDE, self.row_height), c["append"])
            elif self.valueless:
                p.fillRect(QRect(0, y, SIDE, self.row_height), c["disabled"])
            if r0 <= row <= r1 and self.picked is None:
                p.fillRect(QRect(0, y, NUMBER, self.row_height), c["select"])
            p.setPen(c["text"] if r0 <= row <= r1 else c["weak"])
            p.setFont(self.small)
            p.drawText(QRect(0, y, NUMBER - 6, self.row_height), RIGHT | MIDDLE, str(order[row] + 1) if real else "＋")
            if real:
                self.tick(p, QRect(NUMBER, y, CHECK, self.row_height), self.doc.enabled(row), c)
            p.setPen(line)
            p.drawLine(0, y + self.row_height - 1, SIDE, y + self.row_height - 1)
        p.setPen(line)
        for row, _ in lines:
            if self.heading(row) is None:
                p.drawLine(NUMBER, self.y(row), NUMBER, self.y(row) + self.row_height - 1)
        p.setPen(QPen(c["edge"], 0))
        p.drawLine(SIDE - 1, self.top, SIDE - 1, bottom - 1)
        if self.drop is not None and lines and self.holds_row(self.drop) == self.holds_row(lines[0][0]):
            p.fillRect(QRect(0, self.y(self.drop) - 2, SIDE, 3), c["accent"])

    def draw_system(self, p, start, end, chosen, c, line):
        info, whole = self.doc.cells[start][0], self.span(start)[0]
        x, right = self.x(start), self.right(end - 1)
        if not self.doc.table.outputs(info):
            p.fillRect(QRect(x, 0, right - x, self.top), c["disabled"])
        # 横につなげたセルの文字は、見えている範囲に示す
        seen = max(x, self.pane(0, start).left())
        for index, item in enumerate(self.shown):
            y, (text, weak) = index * self.system_height, document.system(self.doc.table, info, item)
            box = QRect(seen + 5, y, right - seen - 8, self.system_height)
            if self.picked == (item, whole) or item == 5 and chosen and self.picked is None:
                p.fillRect(QRect(x, y, right - x, self.system_height), c["select"])
            elif self.doc.settled(item):
                p.fillRect(QRect(x, y, right - x, self.system_height), c["disabled"])
            elif item == 5 and self.doc.table.outputs(info):
                p.fillRect(QRect(x, y, right - x, self.system_height), c["heading"])
            font = self.bold if item == 5 else self.small
            p.setFont(font)
            width = box.width()
            if item == 2 and "obsolete" in info.data:
                badge = min(42, width)
                mark = QRect(box.right() - badge + 1, y + 1, badge, self.system_height - 3)
                p.fillRect(mark, c["badge"])
                p.setPen(c["badge_text"])
                p.drawText(mark, Qt.AlignmentFlag.AlignCenter, "非推奨")
                width -= badge + 4
            if item == 5:
                # 並べ替えと絞り込みの印は、要素ごとに置く
                for cell in range(start, end):
                    self.draw_mark(p, self.mark_box(cell, y), cell, c)
                width = min(width, self.right(start) - MARK - seen - 5) if end - start > 1 else width - MARK + 3
            p.setFont(font)
            p.setPen(c["error_mark" if item == 3 and info.lost else "obsolete" if item == 2 and "obsolete" in info.data else "weak" if weak else "text"])
            if text and width > 4:
                p.drawText(box, LEFT | MIDDLE, short(font, text, width))
            p.setPen(line)
            p.drawLine(x, y + self.system_height - 1, right - 1, y + self.system_height - 1)
            if found := self.doc.system_marks.get((item, info.name)):
                self.draw_problems(p, QRect(x, y, 10, self.system_height), found, c)
            if self.picked == (item, whole):
                p.setPen(QPen(c["accent"], 2))
                p.drawRect(QRect(x + 1, y + 1, right - x - 3, self.system_height - 2))
        p.setPen(line)
        p.drawLine(right - 1, 0, right - 1, self.top)

    def mark_box(self, cell, y=None):
        return QRect(self.right(cell) - MARK - 1, (len(self.shown) - 1) * self.system_height if y is None else y, MARK, self.system_height - 2)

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
                if row >= len(self.shown) and not self.rows():
                    return True
                if row >= len(self.shown):
                    self.select(self.first_row(), start)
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
        self.reveal((self.first_row(), start))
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
        self.add_rows([{}] * (r1 - r0 + 1), self.doc.before(r0), "行の挿入")

    def add_rows(self, rows, before, label):
        """before の行の前に加え、加えた行を選ぶ。変化があれば真。"""
        if not self.perform([self.doc.add(rows, before)], label):
            return False
        self.show_rows(before, len(rows))
        return True

    def show_rows(self, first, count):
        """1 始まりの行番号の行を選んで見せる。"""
        self.doc.show_row(first - 1)
        self.apply()
        places = [place for place, number in enumerate(self.doc.order) if first - 1 <= number < first - 1 + count]
        if places:
            self.select_range((places[0], 0), (places[-1], self.columns() - 1))
            self.reveal()

    def insert_label(self):
        """選んでいる行の前にラベルを加え、文字の入力を始める。"""
        if self.picked or not self.add_rows([{LABEL: ""}], self.doc.before(self.region()[0]), "ラベルの挿入"):
            return
        self.select(self.current[0], 0)
        # 絞り込みで見えない場合は、入力を始めない
        if self.heading(self.current[0]) == "":
            self.edit()

    def duplicate_rows(self):
        """選んでいる行の写しを、その次に加える。"""
        numbers, rows = self.doc.whole_rows(self.chosen_rows()), self.doc.table.rows
        if numbers:
            self.add_rows([{k: v for k, v in rows[n - 1].items() if k != DUPLICATE} for n in numbers], max(numbers) + 1, "行の複製")

    def insert_copied(self):
        """コピーした値を持つ行を、選んでいる行の前に加える。"""
        lines, (r0, _, c0, _) = clipboard.fetch(), self.region()
        if not lines or self.picked:
            return
        # 行全体を選んでいるときや、行全体を写したときは、最初の列から入れる
        start = 0 if len(lines[0]) == self.columns() else c0
        if start + len(lines[0]) > self.columns():
            self.complain(f"貼り付ける範囲が、表の外に出ます。{len(lines[0])} 列を挿入しようとしています。")
            return
        rows = []
        for line in lines:
            row = {}
            for cell, text in enumerate(line, start):
                column, index = self.doc.cells[cell]
                try:
                    value = self.doc.parse(cell, text)
                except ValueError as exc:
                    self.complain(f"挿入していません。「{document.system(self.doc.table, column, 5)[0]}」の型に合わない値があります。{exc}。")
                    return
                if value is None:
                    continue
                if column.lost:
                    self.complain(document.LOST)
                    return
                if index is None:
                    row[column.name] = value
                else:
                    row.setdefault(column.name, [None] * column.length)[index] = value
            rows.append(row)
        self.add_rows(rows, self.doc.before(r0), "コピーした行の挿入")

    def delete_rows(self):
        rows = self.chosen_rows()
        if rows and self.perform(self.doc.rows_op("DeleteRows", rows), "行の削除"):
            self.select(rows[0], self.current[1])

    def switchable(self, rows):
        """有効か無効かを変えられる行。ラベルの行と、キーを直すまで有効にできない行を除く。"""
        if self.valueless:
            return []
        return [row for row in rows if self.heading(row) is None and self.doc.order[row] not in self.doc.repeated]

    def switch(self, rows, enabled):
        if self.valueless:
            self.complain(document.VALUELESS, rows[0], 0)
            return
        repeated = [row for row in rows if self.doc.order[row] in self.doc.repeated]
        if repeated and len(repeated) == len(rows):
            self.complain(document.REPEATED, repeated[0], 0)
        rows = [row for row in self.switchable(rows) if self.doc.enabled(row) != enabled]
        if rows:
            self.perform(self.doc.rows_op("EnableRows" if enabled else "DisableRows", rows), "有効にする" if enabled else "無効にする")

    def move_rows(self, rows, place):
        """選んでいる行を、place の行の前へ移す。"""
        if rows[0] <= place <= rows[-1] + 1:
            return
        before, numbers = self.doc.before(place), self.doc.whole_rows(rows)
        if self.perform([dict(op="MoveRows", table=self.doc.name, rows=numbers, before=before)], "行の移動"):
            self.show_rows(before - sum(n < before for n in numbers), len(numbers))

    # ---- マウス

    def border(self, x, y):
        """列の境目の上なら、その列。"""
        if y < self.top and x > SIDE and self.columns():
            for column in (self.column_at(x - 4), self.column_at(x + 4)):
                if abs(self.right(column) - x) <= 3:
                    return column
        return None

    def mousePressEvent(self, event):
        if self.begin_hand(event):
            return
        x, y = event.position().toPoint().toTuple()
        # 入力の確定で行が増えても、押した場所が変わらないように、先に調べる
        adding = x < SIDE and self.adds(y) and not event.modifiers() & SHIFT
        if event.button() != Qt.MouseButton.LeftButton or not self.doc.cells or not self.commit():
            return
        if adding:
            self.append_row()
            return
        border, extend = self.border(x, y), bool(event.modifiers() & SHIFT)
        outside = y >= self.y(self.rows()) or x >= self.x(self.columns())
        if border is not None:
            self.drag = ("width", border, x - self.lefts[border + 1] + self.lefts[border])
        elif y < self.top:
            self.press_head(x, y, extend, outside)
        elif y >= self.y(self.rows()):
            pass
        elif x < FOLD and self.heading(self.row_at(y)) is not None:
            self.fold_label(self.row_at(y))
        elif x < NUMBER or x < SIDE and self.heading(self.row_at(y)) is not None:
            self.press_number(self.row_at(y), extend)
        elif x < SIDE:
            row, rows = self.row_at(y), self.chosen_rows()
            if row < len(self.doc.order):
                self.switch(rows if row in rows and self.picked is None else [row], not self.doc.enabled(row))
        elif not outside:
            self.press_cell(self.row_at(y), self.column_at(x), x, y, extend)
        self.place_editor()
        self.viewport().update()

    def adds(self, y):
        """新しいレコードのための、最後の行の範囲か。"""
        return bool(self.doc.cells) and self.top <= y < self.y(self.rows()) and self.row_at(y) == len(self.doc.order)

    def append_row(self):
        """既定値だけの行を、最後に加える。"""
        if self.add_rows([self.doc.following()], len(self.doc.table.rows) + 1, "行の追加") and self.y(self.rows()) > self.viewport().height():
            # 続けて押せるように、最後の行を見せる
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 1)

    def press_right(self, x, y):
        """範囲の外を右クリックしたときは、先にそこを選ぶ。"""
        if not self.doc.cells or not self.commit() or y >= self.y(self.rows()):
            return
        row, column = self.row_at(y), self.column_at(x)
        if y < self.top:
            if SIDE <= x < self.x(self.columns()):
                self.pick(self.shown[min(y // self.system_height, len(self.shown) - 1)], self.span(column)[0])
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
        item = self.shown[min(y // self.system_height, len(self.shown) - 1)]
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
        if not extend and self.whole_rows() and row in rows and len(self.doc.order) > 1 and not self.doc.viewing and not self.valueless:
            self.drag = ("move", rows, row)
            return
        self.select_range((self.current[0] if extend else row, 0), (row, self.columns() - 1))
        self.start_drag("rows")

    def press_cell(self, row, column, x, y, extend):
        if self.heading(row) is not None:
            # ラベルは、選んでいなくても、1 回のクリックで入力を始める
            self.again = not extend
            self.select(row, column, extend)
            self.start_drag("cells")
            return
        record, cell = self.record(row, column)
        same = (row, column) == self.current and self.picked is None
        self.again = same and self.extent == self.current and not extend and self.direct(cell)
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
        if self.move_hand(event):
            return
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
                row = self.row_at(y)
                self.drop = min(len(self.doc.order), row + (y - self.y(row) >= self.row_height // 2))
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
        if self.end_hand(event):
            return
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
        if event.button() == Qt.MouseButton.RightButton:
            self.mousePressEvent(event)
            return
        x, y = event.position().toPoint().toTuple()
        border = self.border(x, y)
        if border is not None:
            self.sizes[self.doc.label(border)] = self.suitable(border)
            self.resize_columns()
        elif self.body().contains(x, y) and y < self.y(self.rows()) and x < self.x(self.columns()):
            if not self.editor.active and (self.heading(self.current[0]) is not None or self.doc.cells[self.current[1]][0].type != "bool"):
                self.edit()
        elif y < self.top and SIDE <= x < self.x(self.columns()) and not self.mark_box(self.column_at(x)).contains(x, y):
            self.pick(self.shown[min(y // self.system_height, len(self.shown) - 1)], self.span(self.column_at(x))[0])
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
                fold = "ここをクリックすると、システム行をたたむか、開きます" if y >= self.top - self.system_height - 1 else ""
                return "\n".join(filter(None, (HEADS[self.item_at(y)], fold)))
            row = self.row_at(y)
            if self.heading(row) is not None:
                return "ここをクリックすると、次のラベルまでの行をたたむか、開きます" if x < FOLD else f"{self.row_label(row)}。次のラベルまでに、有効な行が {self.doc.amount(row)} 行あります"
            if row >= len(self.doc.order):
                return "ここをクリックすると、既定値の行を最後に加えます\nプライマリーキーが 1 ずつ増える連番なら、次の値を入れます"
            if self.valueless:
                return document.VALUELESS
            if x >= NUMBER and self.doc.order[row] in self.doc.repeated:
                return document.REPEATED
            return "有効なレコードだけを出力します" if x >= NUMBER else "選んだ行をドラッグすると、順番を変えます" if not self.doc.viewing else ""
        column = self.column_at(x)
        if y >= self.top:
            if (label := self.heading(self.row_at(y))) is not None:
                wide = QFontMetrics(self.heavy).horizontalAdvance(label.split("\n")[0]) > self.rect(self.row_at(y), 0).width() - 12
                return label[:1000] if wide or "\n" in label else ""
            return self.describe_value(self.row_at(y), column)
        info, index = self.doc.cells[column]
        item = self.item_at(y)
        if item == 5 and self.mark_box(column).contains(x, y):
            return "並べ替えと絞り込みを設定します"
        return describe_system(self.doc, info, item) + (f"\n要素 {index}" if item == 5 and index is not None else "")

    def item_at(self, y):
        """その高さに示している、システム行の番号。"""
        return self.shown[min(y // self.system_height, len(self.shown) - 1)]

    def spot(self, x, y):
        if not self.doc.cells or y >= self.y(self.rows()) or x >= self.x(self.columns()):
            return QRect()
        if x < SIDE:
            if y < self.top:
                return QRect(0, min(y // self.system_height, len(self.shown) - 1) * self.system_height, SIDE, self.system_height)
            if self.heading(self.row_at(y)) is not None:
                return QRect(0, self.y(self.row_at(y)), FOLD, self.row_height) if x < FOLD else QRect(FOLD, self.y(self.row_at(y)), SIDE - FOLD, self.row_height)
            return QRect(NUMBER, self.y(self.row_at(y)), CHECK, self.row_height) if x >= NUMBER else QRect(0, self.y(self.row_at(y)), NUMBER, self.row_height)
        column = self.column_at(x)
        if y >= self.top:
            return self.rect(self.row_at(y), column)
        item, mark = self.item_at(y), self.mark_box(column)
        return mark if item == 5 and mark.contains(x, y) else self.system_rect(item, column)


def describe_system(doc, info, item):
    text, _ = document.system(doc.table, info, item)
    if reason := doc.settled(item):
        text = "\n".join(filter(None, (text, reason)))
    if item == 2 and "obsolete" in info.data:
        text = mark(text, "obsolete")
    lines = [text, *(("エラー: " if stops else "警告: ") + str(problem) for problem, stops in doc.system_marks.get((item, info.name), ()))]
    if item == 0 and "target" not in info.data:
        lines.append("テーブルの設定に従います")
    if item == 2 and "obsolete" in info.data:
        lines.append(mark(f"非推奨: {info.data['obsolete']}"))
    if item == 3 and info.reference:
        lines.append(f"型: {document.actual_type(info)}")
    if item == 3 and info.lost:
        lines.append("前の値は残っています。元に戻す操作でも、参照先と型が戻ります")
    if item == 5:
        lines.append(info.data.get("description", ""))
    return "\n".join(filter(None, lines))
