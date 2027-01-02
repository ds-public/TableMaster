"""表の共通部分。選択、入力欄、コピーと貼り付けを受け持つ。見え方は grid.py と single.py が決める。"""

from functools import lru_cache

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QContextMenuEvent, QFont, QFontMetrics, QPen, QPolygon, QRegion, QTextCursor, QTextOption
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QPlainTextEdit, QToolTip

from ..core.problem import Problem, Problems
from ..core.tables import TYPE
from . import clipboard, document, theme
from .choices import LINES, Choices
from .tips import HIDING, Tips

Key = Qt.Key
MOVES = {Key.Key_Left: (0, -1), Key.Key_Right: (0, 1), Key.Key_Up: (-1, 0), Key.Key_Down: (1, 0)}
CONTROL, SHIFT, ALT = (getattr(Qt.KeyboardModifier, f"{n}Modifier") for n in ("Control", "Shift", "Alt"))
STEPS = {Key.Key_Up: -1, Key.Key_Down: 1, Key.Key_PageUp: -LINES, Key.Key_PageDown: LINES}
LEFT, RIGHT, MIDDLE = (getattr(Qt.AlignmentFlag, f"Align{n}") for n in ("Left", "Right", "VCenter"))
ROW, SYSTEM = 20, 16  # データの行とシステム行の、100% のときの高さ
EDITOR_LINES = 8


@lru_cache(20000)
def short(font, text, width):
    """幅に収めた文字。改行は 1 行に収めて示す。"""
    text = text[:2000].replace("\r\n", "↵").replace("\n", "↵").replace("\t", "→")
    return QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, width)


class Editor(QPlainTextEdit):
    """選んでいるセルに常に重ね、入力が始まるまでは見せない。

    日本語入力は、変換を始めた時点の入力欄で続ける必要がある。入力が始まってから欄を作ると最初の文字を失うため、
    先に置いておく。
    """

    def __init__(self, sheet):
        super().__init__(sheet.viewport())
        self.sheet = sheet
        self.active = self.typed = False
        self.initial = None  # 続きの編集で、はじめに示した文字
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setCursorWidth(1)
        self.document().setDocumentMargin(1)
        self.textChanged.connect(self.fit)
        self.idle()

    def idle(self):
        self.active = self.typed = False
        self.initial = None
        if getattr(self.sheet, "choices", None):
            self.sheet.choices.hide()
        self.clear()
        for widget in (self, self.viewport()):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.sheet.place_editor()
        self.sheet.moved.emit()

    def begin(self, text=None):
        """text を省くと、上書きの入力を始める。"""
        self.sheet.reveal()
        self.active, self.typed, self.initial = True, text is None, text
        for widget in (self, self.viewport()):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setPlainText(text or "")
        self.moveCursor(QTextCursor.MoveOperation.End)
        self.fit()
        self.sheet.moved.emit()

    def text(self):
        # toPlainText は、改行しない空白を普通の空白に変えるため、使わない
        return self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")

    def fit(self):
        if self.active:
            self.sheet.place_editor()
            self.sheet.suggest()

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            self.sheet.hide_tips()
        if kind == QEvent.Type.ShortcutOverride and not self.active:
            # 入力していない間は、コピーや元に戻す操作を、表への操作として扱う
            event.ignore()
            return True
        if kind == QEvent.Type.KeyPress and event.key() in (Key.Key_Tab, Key.Key_Backtab):
            self.sheet.finish(0, -1 if event.key() == Key.Key_Backtab else 1)
            return True
        return super().event(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        # メニューを閉じたときや、窓を切り替えたときは含めない
        if event.reason() in (Qt.FocusReason.MouseFocusReason, Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self.sheet.entered.emit()

    def wheelEvent(self, event):
        if event.modifiers() & CONTROL:
            self.sheet.wheelEvent(event)
        else:
            super().wheelEvent(event)

    def inputMethodEvent(self, event):
        if not self.active and (event.preeditString() or event.commitString()):
            if not self.sheet.ready():
                return
            self.begin()
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        key, held, sheet = event.key(), event.modifiers(), self.sheet
        shift = bool(held & SHIFT)
        if key in (Key.Key_Return, Key.Key_Enter):
            if self.active and held & ALT:
                self.insertPlainText("\n")
            else:
                sheet.finish(-1 if shift else 1, 0)
        elif self.active and key == Key.Key_Escape:
            self.idle()
        elif key == Key.Key_Down and held & ALT:
            sheet.drop_down()
        elif self.active and sheet.choices.isVisible() and key in STEPS and not held & (CONTROL | SHIFT):
            sheet.choices.move_(STEPS[key])
        elif self.active and self.typed and key in MOVES and not held & (CONTROL | SHIFT):
            sheet.finish(*MOVES[key], turn=False)
        elif self.active:
            super().keyPressEvent(event)
        elif key == Key.Key_F2:
            sheet.edit()
        elif key == Key.Key_Space and not held and sheet.toggle():
            pass
        elif not sheet.navigate(key, held) and event.text().isprintable() and event.text() and not held & (CONTROL | ALT):
            if sheet.ready():
                self.begin()
                super().keyPressEvent(event)


class Sheet(QAbstractScrollArea):
    """行と列は、見えている位置で表す。at が、レコードの位置とセルの列に直す。"""

    moved = Signal()
    entered = Signal()  # マウスか Tab で、表を操作し始めた
    scale_asked = Signal(int)  # Ctrl とホイールで求めた、行の縦幅の段階の増減
    # 行の縦幅の倍率（%）と、それで決まる高さ。すべての表に共通
    scale, row_height, system_height = 100, ROW, SYSTEM
    system_asked = Signal(int, int, QRect)  # 編集するシステム行の番号と、カラムの最初の列と、セルの位置

    def __init__(self, doc, perform):
        """perform は、操作列と名前を受け取り、変化があれば真を返す関数。"""
        super().__init__()
        self.doc, self.perform = doc, perform
        self.current = self.extent = (0, 0)  # 入力するセルと、範囲の反対の角
        self.fixed = None  # Enter と Tab で中を回っている間の範囲
        self.returning = None  # Tab で移り始めた列
        self.picked = None  # 選んでいるシステム行のセル（行、カラムの最初の列）
        self.drag = None
        self.hand = None  # 右ボタンを押した位置と、そのときの縦横のスクロール量
        self.panned = False  # 右ドラッグを始めたか。始めたら、右クリックとして扱わない
        self.again = False  # 選んであるセルを押し、離したら入力を始めるか
        self.pointed = None  # 最後に TIPS を出した説明と範囲
        self.wheel = self.turn = 0
        self.top = self.left = 0
        self.viewport().setMouseTracking(True)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.small, self.bold, self.normal = QFont(self.font()), QFont(self.font()), QFont(self.font())
        self.small.setPixelSize(11)
        self.bold.setPixelSize(11)
        self.bold.setBold(True)
        self.normal.setPixelSize(12)
        self.heavy = QFont(self.normal)
        self.heavy.setBold(True)
        self.editor = Editor(self)
        self.setFocusProxy(self.editor)
        self.choices = Choices(self)
        self.puller = QTimer(self, interval=40)
        self.puller.timeout.connect(self.pull)
        self.paint_editor()

    @staticmethod
    def set_scale(percent):
        """行の縦幅を変える。開いている表には、rescale で反映する。"""
        Sheet.scale = percent
        Sheet.row_height, Sheet.system_height = ((size * percent + 50) // 100 for size in (ROW, SYSTEM))

    def rescale(self):
        self.paint_editor()
        self.apply()
        if self.editor.active:
            self.reveal()

    def paint_editor(self):
        self.editor.setFont(self.normal)
        self.editor.setStyleSheet(f"QPlainTextEdit {{ background:{theme.code('field')}; color:{theme.code('text')};"
                                  f" border:2px solid {theme.code('accent')}; border-radius:0;"
                                  # 行を高くしても、入力中の文字を、示しているときと同じ高さに置く
                                  f" padding:{(self.row_height - ROW) // 2}px 0; font-size:12px; }}")
        self.choices.recolor()

    # ---- 見え方が決めること

    def rows(self):
        raise NotImplementedError

    def columns(self):
        raise NotImplementedError

    def at(self, row, column):
        """（レコードの位置、セルの列）。"""
        raise NotImplementedError

    def rect(self, row, column):
        raise NotImplementedError

    def system_rect(self, item, cell):
        """システム行のセルの位置。"""
        raise NotImplementedError

    def row_at(self, y):
        raise NotImplementedError

    def column_at(self, x):
        raise NotImplementedError

    def row_label(self, row):
        return f"{row + 1} 行"

    def body(self):
        size = self.viewport().size()
        return QRect(self.left, self.top, size.width() - self.left, size.height() - self.top)

    def pane(self, row, column):
        """セルが見える範囲。"""
        return self.body()

    def line(self, row):
        """縦のスクロール量で表した、行の位置。スクロールで動かない行なら None。"""
        return row

    def holds_column(self, column):
        """スクロールで動かない列か。"""
        return False

    def ranges(self):
        raise NotImplementedError

    def resizeEvent(self, event):
        self.ranges()

    def scrollContentsBy(self, dx, dy):
        self.place_editor()
        self.viewport().update()

    # ---- 値

    def record(self, row, column):
        """（レコード、セルの列）。まだないレコードは、空の辞書とする。"""
        place, cell = self.at(row, column)
        order = self.doc.order
        return (self.doc.table.rows[order[place]] if place < len(order) else {}), cell

    def heading(self, row):
        """ラベルの行なら、その文字。"""
        return None

    def set_heading(self, row, text):
        raise NotImplementedError

    def text(self, row, column):
        """入力欄に示す文字。"""
        label = self.heading(row)
        if label is not None:
            return label
        return self.doc.text(*self.record(row, column)) if self.doc.cells else ""

    def writable(self):
        return bool(self.doc.cells) and self.picked is None and not self.valueless

    @property
    def valueless(self):
        """型だけを定義し、値を編集できないテーブルか。"""
        return self.doc.table.kind == TYPE

    def ready(self):
        """入力を始められるか。入力できないセルでは、理由を示す。"""
        if self.valueless and self.doc.cells and self.picked is None:
            self.complain(document.VALUELESS)
            return False
        if self.writable() and self.heading(self.current[0]) is None and (reason := self.doc.locked(*self.at(*self.current))):
            self.complain(reason)
            return False
        return self.writable()

    def info(self):
        """選んでいるセルの、カラムの最初の列。"""
        if not self.doc.cells:
            return None
        cell = self.picked[1] if self.picked else self.at(*self.current)[1]
        return cell - (self.doc.cells[cell][1] or 0)

    def draw_problems(self, p, box, found, c):
        """左上の印。エクスポートを止める問題は塗りつぶし、ほかは枠だけとする。"""
        stops = any(s for _, s in found)
        x, y = box.left() + 1, box.top() + 1
        p.setPen(QPen(c["error_mark" if stops else "caution_mark"], 1))
        p.setBrush(c["error_mark"] if stops else c["field"])
        p.drawPolygon(QPolygon([QPoint(x, y), QPoint(x + 6, y), QPoint(x, y + 6)]))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def arrow(self):
        """選んでいる参照のセルの、候補を開く印の位置。参照でなければ None。"""
        if not self.writable() or not self.rows() or not self.doc.cells[self.at(*self.current)[1]][0].reference \
                or self.heading(self.current[0]) is not None or self.doc.locked(*self.at(*self.current)):
            return None
        box = self.rect(*self.current)
        return QRect(box.right() - 15, box.top() + 2, 14, box.height() - 5)

    def draw_arrow(self, p, c):
        if box := self.arrow():
            p.fillRect(box, c["field"])
            p.setPen(c["accent"])
            p.setFont(self.small)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "▾")

    def draw_value(self, p, box, row, cell, faint, c):
        """データのセルの内容を描く。"""
        column = self.doc.cells[cell][0]
        value = self.doc.value(row, cell)
        if column.type == "bool":
            self.tick(p, box, value, c)
            return
        weak = value is None or value == ""
        if value is None:
            value = column.default
            if value is None:
                return
        p.setPen(c["off_text"] if faint or weak else c["text"])
        align = LEFT if column.type in ("string", "char") or column.reference else RIGHT
        p.drawText(box.adjusted(5, 0, -5, 0), align | MIDDLE, short(self.normal, self.doc.present(column, value), box.width() - 10))

    def tick(self, p, box, on, c):
        """チェックボックス。None は、中間の状態とする。値を編集できないテーブルでは、目立たない色にする。"""
        mark = QRect(0, 0, 11, 11)
        mark.moveCenter(box.center())
        p.setPen(QPen(c["weak"], 1))
        p.setBrush(c["disabled" if self.valueless and not on else "off_text" if self.valueless else "accent" if on else "field"])
        p.drawRect(mark)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if on is None:
            p.fillRect(mark.adjusted(3, 5, -2, -4), c["weak"])
        elif on:
            p.setPen(QPen(c["field"], 2))
            p.drawPolyline([mark.topLeft() + QPoint(*d) for d in ((3, 6), (5, 8), (9, 3))])

    @staticmethod
    def colors():
        return {name: theme.color(name) for name in theme.COLORS}

    # ---- 選択

    def region(self):
        """選んでいる範囲の、最初と最後の行、最初と最後の列。"""
        return self.fixed or (*sorted((self.current[0], self.extent[0])), *sorted((self.current[1], self.extent[1])))

    def clamp(self, row, column):
        return min(max(row, 0), max(0, self.rows() - 1)), min(max(column, 0), max(0, self.columns() - 1))

    def select(self, row, column, extend=False, show=True):
        """extend なら、入力するセルを変えずに、範囲の反対の角を移す。"""
        self.extent = self.clamp(row, column)
        if not extend:
            self.current = self.extent
        self.fixed = self.returning = None
        if show:
            self.reveal(self.extent)
        self.place_editor()
        self.moved.emit()
        self.viewport().update()

    def select_range(self, first, last):
        self.current, self.extent = self.clamp(*first), self.clamp(*last)
        self.picked = None
        self.fixed = self.returning = None
        self.place_editor()
        self.moved.emit()
        self.viewport().update()

    def reveal(self, place=None):
        row, column = place or self.current
        if not self.rows() or not self.columns():
            return
        box, body, line = self.rect(row, column), self.pane(row, column), self.line(row)
        bar = self.verticalScrollBar()
        page = max(1, body.height() // self.row_height)
        if line is not None and line < bar.value():
            bar.setValue(line)
        elif line is not None and line >= bar.value() + page:
            bar.setValue(line - page + 1)
        bar = self.horizontalScrollBar()
        if self.holds_column(column) or self.heading(row) is not None:
            pass
        elif box.left() < body.left() or box.width() > body.width():
            bar.setValue(bar.value() + box.left() - body.left())
        elif box.right() > body.right():
            bar.setValue(bar.value() + box.right() - body.right())
        self.place_editor()

    def place_editor(self):
        self.place_input()
        choices = getattr(self, "choices", None)
        if choices and choices.isVisible():
            choices.place()

    def place_input(self):
        editor = getattr(self, "editor", None)
        if editor is None:
            return
        if not self.rows() or not self.columns():
            editor.move(-5000, -5000)
            return
        box, body = self.rect(*self.current).adjusted(-1, -1, 0, 0), self.pane(*self.current)
        if editor.active:
            # 長い文字と改行は、セルの外へ広げて示す
            metrics, lines = QFontMetrics(self.normal), editor.text().split("\n")
            width = max(metrics.horizontalAdvance(line) for line in lines[:200]) + 30
            box.setWidth(max(box.width(), min(width, body.right() - box.left() + 1, 700)))
            box.setHeight(box.height() + (min(len(lines), EDITOR_LINES) - 1) * metrics.lineSpacing())
        seen = box.intersected(body)
        if seen.isEmpty():
            editor.move(-5000, -5000)
            return
        editor.setGeometry(box)
        # 入力していない間は、枠と重なる 1 点だけを残して見せない。隠すと、入力を受け取れなくなる
        editor.setMask(QRegion(seen.translated(-box.topLeft())) if editor.active else QRegion(1, 1, 1, 1))

    def jump(self, row, column, down, right):
        """Ctrl と矢印での移り先。値の続く範囲の端か、次に値のある位置とする。"""
        filled = lambda r, c: self.heading(r) is None and self.text(r, c) != ""
        inside = lambda r, c: 0 <= r < self.rows() and 0 <= c < self.columns()
        if not inside(row + down, column + right):
            return row, column
        run = filled(row, column) and filled(row + down, column + right)
        while inside(row + down, column + right):
            if run and not filled(row + down, column + right):
                break
            row, column = row + down, column + right
            if not run and filled(row, column):
                break
        return row, column

    def navigate(self, key, held):
        control, shift = bool(held & CONTROL), bool(held & SHIFT)
        row, column = self.extent if shift else self.current
        page = self.verticalScrollBar().pageStep()
        if held & ALT:
            return False
        if key in MOVES:
            down, right = MOVES[key]
            self.select(*(self.jump(row, column, down, right) if control else (row + down, column + right)), shift)
        elif key in (Key.Key_PageUp, Key.Key_PageDown):
            self.select(row + (page if key == Key.Key_PageDown else -page), column, shift)
        elif key == Key.Key_Home:
            self.select(0 if control else row, 0, shift)
        elif key == Key.Key_End:
            self.select(self.rows() - 1 if control else row, self.columns() - 1, shift)
        elif key == Key.Key_Space and (control or shift):
            r0, r1, c0, c1 = self.region()
            self.select_range((0, c0) if control else (r0, 0), (self.rows() - 1, c1) if control else (r1, self.columns() - 1))
        elif key == Key.Key_Backspace:
            if self.ready():
                self.editor.begin()
        else:
            return False
        return True

    # ---- 入力

    def edit(self):
        if self.picked:
            self.ask_system()
        elif self.ready():
            self.editor.begin(self.text(*self.current))

    def ask_system(self):
        if reason := self.doc.settled(self.picked[0]):
            self.complain(reason, box=self.system_rect(*self.picked))
            return
        self.system_asked.emit(*self.picked, self.system_rect(*self.picked))

    def drop_down(self):
        """参照の候補を、すべて示す。"""
        if self.arrow():
            if not self.editor.active:
                self.edit()
            self.suggest(True)

    def suggest(self, every=False):
        """入力中の文字に合う候補を示す。入力を変えていない間は、すべて示して、今の値を選んでおく。"""
        editor, cell = self.editor, self.at(*self.current)[1]
        if self.heading(self.current[0]) is not None or not self.doc.cells[cell][0].reference:
            return
        try:
            items = self.doc.candidates(cell)
        except (Problem, Problems) as exc:
            self.choices.hide()
            self.complain(str(exc))
            return
        text = editor.text()
        every = every or text == editor.initial
        self.choices.open(items, "" if every else text)
        if every:
            self.choices.highlight(self.doc.value(*self.record(*self.current)))

    def toggle(self):
        """選んでいるのが bool のセルなら、値を切り替える。"""
        if not self.writable() or self.heading(self.current[0]) is not None:
            return False
        row, cell = self.record(*self.current)
        if self.doc.cells[cell][0].type != "bool":
            return False
        value = not self.doc.effective(row, cell)
        self.write({place: value for place in self.places() if self.doc.cells[self.at(*place)[1]][0].type == "bool"}, "値の切り替え")
        return True

    def places(self):
        """選んでいる範囲のセル。ラベルの行は除く。範囲が 2 つ以上のときは、まだない行と、入力できないセルも除く。"""
        if not self.writable():
            return []
        r0, r1, c0, c1 = self.region()
        wide = (r0, c0) != (r1, c1)
        return [(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)
                if self.heading(r) is None and (not wide or self.doc.table.single or self.at(r, c)[0] < len(self.doc.order)
                                                and self.doc.locked(*self.at(r, c)) != document.REPEATED)]

    def write(self, values, label):
        """{（行、列）: 値} を書き込む。"""
        lines = {}
        for (row, column), value in values.items():
            place, cell = self.at(row, column)
            if reason := self.doc.locked(place, cell):
                self.complain(reason, min(row, self.rows() - 1), column)
                return False
            lines.setdefault(place, {})[cell] = value
        return self.perform(self.doc.put(lines), label) if lines else False

    def complain(self, text, row=None, column=None, box=None):
        """理由を、セルのそばに示す。"""
        box = box or self.rect(*((row, column) if row is not None else self.current))
        QToolTip.showText(self.viewport().mapToGlobal(box.bottomLeft()), text, self, QRect(), 6000)

    def commit(self):
        """入力中の値を確定する。型に合わなければ、理由を示して偽を返し、入力を続けさせる。"""
        editor = self.editor
        if not editor.active:
            return True
        QApplication.inputMethod().commit()
        text, chosen, cell = editor.text(), self.choices.chosen, self.at(*self.current)[1]
        if text == editor.initial and not chosen:
            editor.idle()
            return True
        if self.heading(self.current[0]) is not None:
            place = self.current[0]
            editor.idle()
            self.set_heading(place, text)
            return True
        try:
            value = chosen[0] if chosen else self.doc.parse(cell, text)
        except ValueError as exc:
            # 表示の文字で絞り込み、候補が 1 つに決まっていれば、それを入れる
            found = self.choices.list.items if self.choices.isVisible() else ()
            if len(found) != 1:
                self.complain("候補から選んでください。" if found else f"{exc}。")
                return False
            value = found[0][0]
        QToolTip.hideText()
        place = self.current
        editor.idle()
        self.write({place: value}, "入力")
        return True

    def finish(self, down, right, turn=True):
        """確定して次のセルへ移る。範囲を選んでいれば、その中を順に回る。"""
        if self.picked:
            if right:
                self.navigate(Key.Key_Right if right > 0 else Key.Key_Left, Qt.KeyboardModifier.NoModifier)
            else:
                self.ask_system()
            return
        if not self.commit():
            return
        r0, r1, c0, c1 = self.region()
        row, column = self.current
        if turn and (r0, c0) != (r1, c1):
            height, width = r1 - r0 + 1, c1 - c0 + 1
            number = (row - r0) * width + column - c0 + right if right else (column - c0) * height + row - r0 + down
            number %= height * width
            self.current = (r0 + number // width, c0 + number % width) if right else (r0 + number % height, c0 + number // height)
            self.fixed = r0, r1, c0, c1
            self.reveal()
            self.moved.emit()
            self.viewport().update()
            return
        returning = self.returning if self.returning is not None else column
        if right:
            self.select(row, column + right)
            self.returning = returning
        else:
            self.select(row + down, returning if down > 0 and turn else column)

    # ---- コピーと貼り付け

    def copy(self):
        r0, r1, c0, c1 = self.region()
        if not self.doc.table.single:
            r1 = min(r1, len(self.doc.order) - 1)
        if not self.doc.cells or self.picked is not None or r1 < r0:
            return False
        # ラベルの行は、値の並びを崩さないように除く。ラベルだけを選んでいれば、その文字を写す
        rows = [r for r in range(r0, r1 + 1) if self.heading(r) is None]
        if not rows:
            lines = [[self.heading(r)] for r in range(r0, r1 + 1)]
            clipboard.store(lines, lines)
            return True
        exact = [[self.text(r, c) for c in range(c0, c1 + 1)] for r in rows]
        kinds = lambda r, c: self.doc.cells[self.at(r, c)[1]][0].type
        plain = [[text.upper() if kinds(rows[n], c0 + m) == "bool" else "" if text == '""' and kinds(rows[n], c0 + m) == "string" else text
                  for m, text in enumerate(line)] for n, line in enumerate(exact)]
        clipboard.store(plain, exact)
        return True

    def cut(self):
        if self.writable() and self.copy():
            self.clear("切り取り")

    def clear(self, label="値の削除"):
        r0, r1, _, _ = self.region()
        if r0 == r1 and self.writable() and self.heading(r0) is not None:
            self.set_heading(r0, "")
            return
        self.write(dict.fromkeys(self.places()), label)

    def paste(self):
        lines = clipboard.fetch()
        if not lines or not self.writable():
            return
        r0, r1, c0, c1 = self.region()
        height, width = len(lines), len(lines[0])
        if r0 == r1 and self.heading(r0) is not None:
            if (height, width) == (1, 1):
                self.set_heading(r0, lines[0][0])
            else:
                self.complain("ラベルの行には、1 つの文字だけを貼り付けられます。")
            return
        # 選んだ範囲が、コピーした範囲の整数倍なら、繰り返して埋める
        # ラベルの行は飛ばす
        targets = [r for r in range(r0, max(r1 + 1, self.rows())) if self.heading(r) is None]
        tall, wide = sum(r <= r1 for r in targets), c1 - c0 + 1
        if tall % height == 0 and wide % width == 0:
            if not self.doc.table.single:
                tall = max(height, min(tall, sum(r < len(self.doc.order) for r in targets)))
        else:
            tall, wide = height, width
        limit = self.rows() if self.doc.table.single else None
        if c0 + wide > self.columns() or limit is not None and r0 + tall > limit:
            self.complain(f"貼り付ける範囲が、表の外に出ます。{tall} 行 × {wide} 列を貼り付けようとしています。", r0, c0)
            return
        targets += range(targets[-1] + 1, targets[-1] + 1 + tall)
        values, wrong = {}, []
        for r in range(tall):
            for c in range(wide):
                place = targets[r], c0 + c
                try:
                    values[place] = self.doc.parse(self.at(*place)[1], lines[r % height][c % width])
                except ValueError as exc:
                    wrong.append((place, exc))
        if wrong:
            (row, column), exc = wrong[0]
            title = document.system(self.doc.table, self.doc.cells[self.at(row, column)[1]][0], 5)[0]
            if row < self.rows():
                self.select(row, column)
            self.complain(f"貼り付けていません。型に合わない値が {len(wrong)} 個あります。\n最初は、{self.row_label(row)}の「{title}」です。{exc}。",
                          min(row, self.rows() - 1), column)
            return
        if self.write(values, "貼り付け"):
            self.select_range((r0, c0), (targets[tall - 1], c0 + wide - 1))

    def fill_down(self):
        """範囲の最初の行の値を、下の行へ写す。1 行だけなら、上の行から写す。"""
        r0, r1, c0, c1 = self.region()
        first = r0 if r1 > r0 else r0 - 1
        if first < 0 or self.picked or self.doc.table.single or self.heading(first) is not None:
            return
        values = {c: self.doc.value(*self.record(first, c)) for c in range(c0, c1 + 1)}
        self.write({(r, c): values[c] for r, c in self.places() if r > first}, "下へコピー")

    # ---- マウス

    def pull(self):
        """範囲を選んだまま外に出たら、その向きへ動かし続ける。"""
        point, body = self.viewport().mapFromGlobal(self.cursor().pos()), self.body()
        if self.drag and not body.contains(point):
            self.dragged(point.x(), point.y())

    def dragged(self, x, y):
        body = self.body()
        row = self.row_at(y) + (-1 if y < body.top() else 1 if y > body.bottom() else 0)
        column = self.column_at(x)
        if x < body.left() or x > body.right():
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() + (-30 if x < body.left() else 30))
        if self.drag == "rows":
            column = self.columns() - 1
        elif self.drag == "columns":
            row = self.rows() - 1
        self.extent, self.fixed = self.clamp(row, column), None
        if self.drag != "columns" and not body.contains(x, y):
            self.reveal((self.extent[0], self.column_at(body.left() + 1) if self.drag == "rows" else self.extent[1]))
        self.place_editor()
        self.moved.emit()
        self.viewport().update()

    # ---- 右ドラッグでのスクロール

    def press_right(self, x, y):
        """右クリックした場所を選ぶ。"""
        raise NotImplementedError

    def begin_hand(self, event):
        """右ボタンの処理を始める。ほかの処理が要らなければ真。データの行では、離すまで、クリックかドラッグかを決めない。"""
        if self.hand:
            if event.buttons() & Qt.MouseButton.RightButton and event.button() != Qt.MouseButton.RightButton:
                return True
            self.drop_hand()
        # 前のドラッグで始めた、メニューの抑止が残っていれば外す
        QApplication.instance().removeEventFilter(self)
        if event.button() != Qt.MouseButton.RightButton:
            return False
        x, y = event.position().toPoint().toTuple()
        # 左ボタンのドラッグの途中なら、右ボタンは受け付けない
        self.panned = False
        if self.drag is not None:
            self.start_pan()
        if y < self.top and not self.panned:
            self.press_right(x, y)
        elif not self.panned:
            self.hand = x, y, self.verticalScrollBar().value(), self.horizontalScrollBar().value()
        return True

    def move_hand(self, event):
        """右ドラッグの分だけスクロールする。右ボタンを押していなければ偽。"""
        if self.hand and not event.buttons() & Qt.MouseButton.RightButton:
            # 離したことを受け取れなかった
            self.drop_hand()
            QApplication.instance().removeEventFilter(self)
        if not self.hand:
            return False
        x, y = event.position().toPoint().toTuple()
        left, top, line, place = self.hand
        if not self.panned and abs(x - left) + abs(y - top) >= QApplication.startDragDistance():
            self.start_pan()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        if self.panned:
            self.verticalScrollBar().setValue(line - round((y - top) / self.row_height))
            self.horizontalScrollBar().setValue(place - x + left)
        return True

    def end_hand(self, event):
        """離したボタンを、右ボタンの処理として扱ったら真。"""
        if event.button() != Qt.MouseButton.RightButton:
            return self.hand is not None
        hand = self.hand
        self.drop_hand()
        if self.panned:
            # この離した操作で届くメニューの要求を、止め終えてから外す
            QTimer.singleShot(0, self, lambda: QApplication.instance().removeEventFilter(self))
        elif hand:
            self.press_right(*hand[:2])
        return True

    def start_pan(self):
        """右ボタンを、クリックとして扱わないようにする。メニューの要求は、離した場所の部品に届くため、アプリ全体で止める。"""
        self.panned = True
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, target, event):
        if event.type() == QEvent.Type.ContextMenu and event.reason() == QContextMenuEvent.Reason.Mouse:
            return True
        return super().eventFilter(target, event)

    def drop_hand(self):
        if self.hand:
            self.hand = None
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def start_drag(self, kind):
        self.drag = kind
        self.puller.start()

    def direct(self, cell):
        """文字で入力するセルか。真偽値はクリックで切り替え、参照は候補から選ぶ。"""
        column = self.doc.cells[cell][0]
        return column.type != "bool" and not column.reference

    def mouseReleaseEvent(self, event):
        if self.end_hand(event):
            return
        again, self.again = self.again, False
        self.drag = None
        self.puller.stop()
        self.place_editor()
        # 押したまま範囲を選んだ場合は、入力を始めない
        if again and event.button() == Qt.MouseButton.LeftButton and self.extent == self.current and not self.editor.active:
            self.edit()

    def wheelEvent(self, event):
        delta, pixels = event.angleDelta(), event.pixelDelta()
        if event.modifiers() & CONTROL:
            self.turn += delta.y()
            steps = int(self.turn / 120)
            self.turn -= steps * 120
            if steps:
                self.scale_asked.emit(steps)
            return
        if event.modifiers() & SHIFT or abs(delta.x()) > abs(delta.y()):
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - (pixels.x() or delta.x() or delta.y()))
            return
        # 細かく動かせるマウスでは、1 行分たまってから動かす
        self.wheel += delta.y()
        steps = int(self.wheel / 40)
        self.wheel -= steps * 40
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - steps)

    def viewportEvent(self, event):
        kind = event.type()
        if kind == QEvent.Type.ToolTip:
            # 標準の表示は使わない
            return True
        if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
            self.show_tips(*event.position().toPoint().toTuple())
        elif kind in HIDING:
            self.hide_tips()
            if kind == QEvent.Type.Leave:
                self.pointed = None
        return super().viewportEvent(event)

    def show_tips(self, x, y):
        """マウスのあるセルの説明を、セルの下に出す。押すなどして消した後は、ほかのセルへ移るまで出さない。"""
        found = self.describe(x, y), self.spot(x, y)
        if found != self.pointed:
            self.pointed, (text, rect) = found, found
            rect = rect.intersected(self.viewport().rect())
            Tips.shared().show(self.viewport(), text, QRect(self.viewport().mapToGlobal(rect.topLeft()), rect.size()))

    def hide_tips(self):
        if Tips.shared().target is self.viewport():
            Tips.shared().hide()

    def describe(self, x, y):
        return ""

    def spot(self, x, y):
        """describe の説明が当てはまる範囲。"""
        return QRect()

    def describe_value(self, row, column):
        """問題の説明と、省いた文字。"""
        if not self.rows() or not self.columns():
            return ""
        place, cell = self.at(row, column)
        locked = self.doc.locked(place, cell)
        found = [locked] if locked else []
        found += [("エラー: " if stops else "警告: ") + str(problem) for problem, stops in self.doc.problems(place, cell)]
        return "\n".join(filter(None, (*found, self.describe_text(row, column))))

    def describe_text(self, row, column):
        record, cell = self.record(row, column)
        info, value = self.doc.cells[cell][0], self.doc.value(record, cell)
        if value is None:
            return f"空欄。既定値の {document.write_value(info.default)} を使います" if info.default is not None else ""
        text = self.doc.present(info, value)
        wide = QFontMetrics(self.normal).horizontalAdvance(text.split("\n")[0]) > self.rect(row, column).width() - 10
        return text[:1000] if wide or "\n" in text else ""

    def rename(self, old, new):
        """カラムの改名の後も、列幅を保つ。"""

    def refresh(self):
        """変更を反映する。"""
        self.doc.refresh()
        self.apply()

    def apply(self):
        self.current, self.extent, self.fixed = self.clamp(*self.current), self.clamp(*self.extent), None
        if self.picked:
            # カラムの増減で位置が変わったら、カラムの最初の列に合わせる
            item, cell = self.picked
            cell = min(cell, len(self.doc.cells) - 1)
            self.picked = (item, cell - (self.doc.cells[cell][1] or 0)) if cell >= 0 else None
        self.ranges()
        self.place_editor()
        self.moved.emit()
        self.viewport().update()

    def recolor(self):
        self.paint_editor()
        self.viewport().update()
