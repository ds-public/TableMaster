"""タブで開いたテーブルの、見え方と、画面での操作から操作列への変換。Qt に依存しない。"""

import json
import re
import unicodedata

from ..core import records, types
from ..core.forms import DISABLED, DUPLICATE, LABEL
from ..core.tables import TYPE

TARGETS = dict(shared="共用", client="クライアント", server="サーバー", none="出力しない")
LABELS = ("出力先", "キー", "名前", "型", "検査", "表示名")
BLANK = "（空欄）"
UNKNOWN = "不明"
REPEATED = "ユニークなキーが重複しているため、無効な行として扱っています。キーを直すと、ほかのカラムも入力できます"
VALUELESS = "型だけを定義するテーブルのため、値は編集できません。編集するには、「テーブルの設定」で種類を変えてください"
SETTLED = "型だけを定義するテーブルのため、キーと検査は設定できません。設定するには、「テーブルの設定」で種類を変えてください"
LOST = "型が「不明」のため、入力できません。システム行の「型」で、型か参照先を選んでください"


# レコードに関わらない問題を示すシステム行。書いていないものは、型の行とする
SYSTEM_ROWS = dict(NEVER_EXPORTED=0, TARGET_MISMATCH=0, OBSOLETE_REFERENCE=3, BROKEN_REFERENCE=4, LARGE_ULONG=4)


def plain(text):
    """検索で比べる文字。大文字と小文字、全角と半角を区別しない。"""
    return (text if text.isascii() else unicodedata.normalize("NFKC", text)).casefold()


def write_value(value):
    """入力欄に示す文字。空欄は空、長さ 0 の文字列は "" とする。"""
    if value is None:
        return ""
    if type(value) is str:
        return value or '""'
    if type(value) is float:
        return repr(value).removesuffix(".0")
    return json.dumps(value)


def target(table, column):
    """（文字、薄く示すか）。"""
    own = column.data.get("target")
    return TARGETS[own or table.target], own is None


def keys(table, column):
    parts = []
    for key in table.keys:
        if column.name in key.columns:
            text = f"{'主' if key.primary else key.name} {key.columns.index(column.name) + 1}"
            parts.append(text + ("" if key.unique == key.primary else " 重複不可" if key.unique else " 重複可"))
    return "、".join(parts)


def actual_type(column):
    return f"{column.type}{'?' if column.nullable else ''}{f'[{column.length}]' if column.length else ''}"


def kind(column):
    if column.lost:
        return UNKNOWN
    if not column.reference:
        return actual_type(column)
    return f"→ {column.reference['table']}.{column.reference['column']}" + actual_type(column).removeprefix(column.type)


def checks(column):
    parts = []
    if column.range:
        low, high = map(write_value, column.range)
        parts.append(f"{low}～{high}" if low and high else f"{low} 以上" if low else f"{high} 以下")
    if column.maximum_length is not None:
        parts.append(f"{column.maximum_length} 文字以内")
    if column.default is not None:
        parts.append(f"既定 {write_value(column.default)}")
    if column.data.get("localize"):
        parts.append("ローカライズ")
    return "、".join(parts)


def system(table, column, item):
    """システム行のセルに示す（文字、薄く示すか）。"""
    if item == 0:
        return target(table, column)
    if item == 5:
        title = column.data.get("displayName")
        return title or column.name, not title
    return (None, keys(table, column), column.name, kind(column), checks(column))[item], item != 2


class Document:
    def __init__(self, session, name):
        self.session, self.name = session, name
        self.sort = None  # （セルの列、降順か）
        self.filters = {}  # セルの列から、示す値の文字の集まりを得る辞書
        self.hide_disabled = False
        self.closed = {}  # 折り畳んだラベルの行。識別子から、レコードを得る辞書
        self.closed_names = []  # 読み直しても対応が分かるように控える、折り畳んだラベルの（文字、同じ文字の中での順番）
        self.known = self.seen = None
        self.homes = {}
        self.marks, self.system_marks = {}, {}
        self.listed = {}  # 参照のセルの候補の控え
        self.refresh()

    @property
    def table(self):
        return self.session.catalog.tables[self.name]

    # ---- 見える行と列

    def refresh(self, again=False):
        """変更に合わせる。並べ替えと絞り込みは、again を指定したときだけやり直し、入力した行が急に動かないようにする。"""
        table = self.session.table(self.name)
        cells = [(c, i) for c in table.columns for i in (range(c.length) if c.length else (None,))]
        if self.seen is not None and [(c.name, i, c.type) for c, i in cells] != [(c.name, i, c.type) for c, i in self.cells]:
            self.sort, self.filters, again = None, {}, True
        self.cells = cells
        rows = table.rows
        # 読み直した後は、レコードの実体が変わっている
        reopened, before = self.seen is None, self.known
        if reopened or again:
            self.order = self._arranged()
        elif self.viewing:
            places = {id(row): number for number, row in enumerate(rows)}
            self.order = [places[id(row)] for row in self.seen if id(row) in places]
            self.order += [number for number, row in enumerate(rows) if id(row) not in self.known]
            if not self.sort:
                self.order.sort()
        else:
            self.order = range(len(rows))
        self.whole = self.order  # 折り畳みで隠れる行も含む並び
        self.seen, self.known = [rows[n] for n in self.order], {id(row): row for row in rows}
        self.divide(before if not reopened else None)
        if reopened:
            self.close_named(self.closed_names)
        else:
            self.arrange_labels()

    # ---- ラベル

    def divide(self, before=None):
        """ラベルごとの範囲と、有効なデータの行の数を調べる。before は、変更前のレコードで、加わった行や、ほかのラベルから移った行が隠れないように使う。"""
        rows, homes = self.table.rows, self.homes
        self.sections = {}  # ラベルの行の番号から、（最後の次の番号、有効な行の数）を得る辞書
        self.homes = {}  # 行の識別子から、属するラベルの行の識別子を得る辞書
        self.owner = {}  # 行の番号から、属するラベルの行の番号を得る辞書
        self.closed = {key: row for key, row in self.closed.items() if key in self.known}
        if self.table.single or not any(LABEL in row for row in rows):
            return
        for first, last in records.sections(rows):
            if first < last and LABEL in rows[first]:
                self.sections[first] = last, sum(map(records.enabled, rows[first:last]))
                self.owner |= dict.fromkeys(range(first + 1, last), first)
        self.homes = {id(rows[number]): id(rows[label]) for number, label in self.owner.items()}
        if before is not None and self.closed:
            for key, label in self.homes.items():
                if key not in before or homes.get(key) != label:
                    self.closed.pop(label, None)

    def names(self):
        """ラベルの行の番号から、（文字、同じ文字の中での順番）を得る辞書。"""
        counts, result = {}, {}
        for number in self.sections:
            text = self.table.rows[number][LABEL]
            counts[text] = counts.get(text, -1) + 1
            result[number] = text, counts[text]
        return result

    def close_named(self, names):
        """控えておいた名前のラベルを折り畳む。"""
        wanted, rows = {tuple(name) for name in names}, self.table.rows
        self.closed = {id(rows[n]): rows[n] for n, name in self.names().items() if name in wanted}
        self.arrange_labels()

    def arrange_labels(self):
        """折り畳んだ範囲を除いた並びと、行ごとの見え方を決める。"""
        rows = self.table.rows
        self.closed_names = [name for number, name in self.names().items() if id(rows[number]) in self.closed] if self.closed else []
        self.order = whole = self.whole
        if self.sections:
            filled = {self.owner.get(n) for n in whole if n not in self.sections} if self.filters else self.sections
            self.order = [n for n in whole if (n in filled if n in self.sections else
                                               n not in self.owner or id(rows[self.owner[n]]) not in self.closed)]
        # 1 行ごとの色は、有効な行だけを数え、ラベルの次から数え直す
        self.striped, count = [], 0
        for number in self.order:
            row = rows[number]
            if LABEL in row:
                count = 0
            on = records.enabled(row)
            self.striped.append(on and count % 2 == 1)
            count += on
        self.repeated = self._repeated()

    def _repeated(self):
        """キーが重なって無効になっている行の番号から、直せばよいカラムの名前を得る辞書。"""
        rows = self.table.rows
        marked = [n for n, row in enumerate(rows) if DUPLICATE in row]
        if not marked:
            return {}
        keys, result = [key for key in self.table.keys if key.unique], {n: set() for n in marked}
        for key in keys:
            counts = {}
            for row in rows:
                values = records.key_values(self.table, key, row)
                counts[values] = counts.get(values, 0) + 1
            for n in marked:
                values = records.key_values(self.table, key, rows[n])
                if values is not None and counts[values] > 1:
                    result[n] |= set(key.columns)
        return {n: names or {name for key in keys for name in key.columns} for n, names in result.items()}

    def heading(self, place):
        """見えている位置がラベルの行なら、その文字。ほかの行なら None。"""
        return self.table.rows[self.order[place]].get(LABEL) if self.sections and place < len(self.order) else None

    def amount(self, place):
        """ラベルの行が受け持つ、有効なデータの行の数。"""
        return self.sections[self.order[place]][1]

    def is_closed(self, place):
        return id(self.table.rows[self.order[place]]) in self.closed

    def section(self, place):
        """見えている位置が属する、ラベルの行の番号。なければ None。"""
        if not self.sections:
            return None
        number = self.order[place] if place < len(self.order) else len(self.table.rows) - 1
        return number if number in self.sections else self.owner.get(number)

    def close(self, numbers, on):
        """ラベルの行を折り畳むか、開く。"""
        for number in numbers:
            row = self.table.rows[number]
            if on:
                self.closed[id(row)] = row
            else:
                self.closed.pop(id(row), None)
        self.arrange_labels()

    def show_row(self, number):
        """折り畳まれている行なら、開いて見せる。絞り込みで見えなければ偽。"""
        if number in self.owner and id(self.table.rows[self.owner[number]]) in self.closed:
            self.close([self.owner[number]], False)
        return number in self.order

    def whole_rows(self, places):
        """見えている位置の、1 始まりの行番号。折り畳んだラベルでは、隠れている行も含める。"""
        result = {}
        for place in places:
            if place < len(self.order):
                number = self.order[place]
                hidden = range(number, self.sections[number][0]) if number in self.sections and self.is_closed(place) else (number,)
                result |= dict.fromkeys(n + 1 for n in hidden)
        return list(result)

    def settled(self, item):
        """設定できないシステム行なら、その理由。"""
        return SETTLED if self.table.kind == TYPE and item in (1, 4) else None

    def locked(self, place, cell):
        """入力できないセルなら、その理由。"""
        if self.table.kind == TYPE:
            return VALUELESS
        if self.cells[cell][0].lost:
            return LOST
        if place < len(self.order) and (names := self.repeated.get(self.order[place])) is not None and self.cells[cell][0].name not in names:
            return REPEATED
        return None

    @property
    def viewing(self):
        """見える行か順番が、保存する内容と違うか。"""
        return bool(self.sort or self.filters or self.hide_disabled)

    def _arranged(self):
        if self.table.single:
            rows = self.table.rows
            data = [n for n, row in enumerate(rows) if LABEL not in row]
            return [next((n for n in data if records.enabled(rows[n])), data[0])] if data else []
        rows = self.table.rows
        shown = lambda row: LABEL in row or not (self.hide_disabled and DISABLED in row) and all(
            self.shown(row, cell) in allowed for cell, allowed in self.filters.items())
        found = [n for n, row in enumerate(rows) if shown(row)]
        if self.sort:
            found, cell, descending = set(found), *self.sort
            value, result = lambda n: self.effective(rows[n], cell), []
            # ラベルは動かさず、ラベルで区切った範囲ごとに並べ替える
            for first, last in records.sections(rows):
                each = [n for n in range(first, last) if n in found]
                data = [n for n in each if LABEL not in rows[n]]
                filled = sorted((n for n in data if value(n) is not None), key=value, reverse=descending)
                result += [n for n in each if LABEL in rows[n]] + filled + [n for n in data if value(n) is None]
            found = result
        return found

    # ---- 検査の結果

    def mark(self, findings):
        """（問題、エクスポートを止めるか）の一覧から、このテーブルのセルに示すものを選ぶ。"""
        self.marks, self.system_marks = {}, {}
        places = {(column.name, index): cell for cell, (column, index) in enumerate(self.cells)}
        for problem, stops in findings:
            place = problem.place
            if place.get("table") != self.name or "column" not in place:
                continue
            if "row" in place:
                key, marks = (place["row"] - 1, places.get((place["column"], place.get("index")))), self.marks
            else:
                key, marks = (SYSTEM_ROWS.get(problem.code, 3), place["column"]), self.system_marks
            marks.setdefault(key, []).append((problem, stops))

    def problems(self, place, cell):
        """見えている位置のセルの問題。"""
        return self.marks.get((self.order[place], cell), ()) if self.marks and place < len(self.order) else ()

    # ---- 参照

    def candidates(self, cell):
        """参照先の候補の、（キーの値、示す文字、比べる文字）の一覧。"""
        column = self.cells[cell][0]
        found = self.session.candidates(column)
        kept = self.listed.get(column.name)
        if kept is None or kept[0] is not found:
            items = []
            for value, label in found:
                text = write_value(value) + ("" if label is None else f": {write_value(label)}")
                text = text.split("\n")[0][:200]
                items.append((value, text, plain(text)))
            kept = self.listed[column.name] = found, items
        return kept[1]

    # ---- 値

    def value(self, row, cell):
        column, index = self.cells[cell]
        value = row.get(column.name)
        return value if index is None or value is None else value[index]

    def effective(self, row, cell):
        value = self.value(row, cell)
        return self.cells[cell][0].default if value is None else value

    def text(self, row, cell):
        """入力欄に示す文字。"""
        return write_value(self.value(row, cell))

    def present(self, column, value):
        """参照なら、表示用の値を添えた文字。"""
        text = write_value(value)
        if column.reference and value is not None:
            label = self.session.display(column).get(value)
            if label is not None:
                return f"{text}: {label}"
        return text

    def shown(self, row, cell):
        value = self.effective(row, cell)
        return BLANK if value is None else self.present(self.cells[cell][0], value)

    def parse(self, cell, text):
        """入力か貼り付けの文字を値に直す。型に合わなければ ValueError を出す。"""
        column = self.cells[cell][0]
        if text == "":
            return None
        if column.type in ("string", "char"):
            if column.type == "string" and text == '""':
                return ""
            if column.reference:
                labels = self.session.display(column)
                key = next((text[:n] for n in (m.start() for m in re.finditer(": ", text))
                            if text[:n] in labels and f"{text[:n]}: {write_value(labels[text[:n]])}" == text
                            or text[:n] in labels and f"{text[:n]}: {labels[text[:n]]}" == text), None)
                text = text if key is None or text in labels else key
            return types.CHECKS[column.type](text)
        # 日本語入力のままの全角の数字と、Excel の桁区切りも読む
        text = unicodedata.normalize("NFKC", text).strip()
        if column.reference:
            text = text.partition(":")[0].strip()
        if re.fullmatch(r"[+-]?[0-9]{1,3}(,[0-9]{3})+(\.[0-9]*)?", text):
            text = text.replace(",", "")
        return types.read_text(column.type, text.lower() if column.type == "bool" else text)

    # ---- 操作列

    def number(self, place):
        """見えている位置から、1 始まりの行番号を得る。"""
        return self.order[place] + 1

    def label(self, cell):
        column, index = self.cells[cell]
        return column.name if index is None else f"{column.name}[{index}]"

    def put(self, values):
        """{見えている行の位置: {セルの列: 値}} を書く操作列。行の数より後ろは、新しいレコードとして末尾に加える。"""
        groups, new = {}, []
        for place in sorted(values):
            if place < len(self.order):
                items = {self.label(cell): value for cell, value in values[place].items()}
                groups.setdefault(json.dumps(items), (items, []))[1].append(self.number(place))
            else:
                item = {}
                for cell, value in values[place].items():
                    column, index = self.cells[cell]
                    if index is None:
                        item[column.name] = value
                    else:
                        item.setdefault(column.name, [None] * column.length)[index] = value
                new.append(item)
        items = [dict(op="SetCells", table=self.name, rows=rows, values=each) for each, rows in groups.values() if each]
        # 新しい行の空欄を消しただけで、空のレコードを増やさない
        new = new if any(v is not None and v != [None] * len(v if isinstance(v, list) else ()) for item in new for v in item.values()) else []
        return items + ([self.add(new)] if new else [])

    def add(self, rows, before=None):
        """レコードを加える操作。キーが重なるレコードも加え、直すまで無効として扱う。"""
        return dict(op="PutRows", table=self.name, mode="insert", rows=rows, allowDuplicates=True, **({} if before is None else dict(before=before)))

    def following(self):
        """最後に加えるレコード。プライマリーキーが 1 ずつ増える連番なら次の値を入れ、ほかは既定値を使うように空欄とする。"""
        table, result = self.table, {}
        for name in table.primary.columns if table.primary else ():
            column = table.column[name]
            if column.type not in types.INTEGERS or column.reference or column.lost:
                continue
            values = [records.effective(column, row) for row in table.rows if LABEL not in row]
            if len(values) < 2 or None in values or any(b - a != 1 for a, b in zip(values, values[1:])):
                continue
            high = column.range[1] if column.range and column.range[1] is not None else types.INTEGERS[column.type][1]
            if values[-1] < min(high, types.INTEGERS[column.type][1]):
                result[name] = values[-1] + 1
        return result

    def rows_op(self, name, places, **options):
        return [dict(op=name, table=self.name, rows=[self.number(p) for p in places if p < len(self.order)], **options)]

    def before(self, place):
        """見えている行の前に加えるときの、1 始まりの行番号。"""
        return self.number(place) if place < len(self.order) else len(self.table.rows) + 1

    def fix_order(self):
        """見えている並びを、保存する順番にする。"""
        cell, descending = self.sort
        return [dict(op="SortRows", table=self.name, by=[dict(column=self.cells[cell][0].name, descending=descending)])]

    def enabled(self, place):
        return place >= len(self.order) or records.enabled(self.table.rows[self.order[place]])
