"""読み込んだプロジェクトへの変更。

変更はメモリの中だけで行い、finish で検査し、changes で書き込む内容を得る。
途中の状態では、参照切れや、まだ作っていないテーブルへの参照を許す。
"""

import copy

from ..adapters import json_io
from ..adapters.project import encode_settings
from ..core import groups, records, selection, types, validation
from ..core.forms import DISABLED, DUPLICATE, LABEL, MARKS
from ..core.problem import Problem, Problems
from ..core.tables import Catalog


def shape(table):
    """レコードの値の形を決める、カラムの型と配列の長さ。"""
    return {c.name: (c.type, c.length) for c in table.columns}


class Edit:
    def __init__(self, project):
        self.project = project
        self.files = self._files()  # 変更前からあるファイル
        self.usable = {name for name in project.catalog.tables if project.catalog.usable(name)}
        self.touched = {}  # テーブルの名前から、変えたレコードを得る辞書。識別子が使い回されないよう、実体も持つ
        self.fresh = {}  # 加えたか、ユニークなキーを変えたレコード。値が重なったら、こちらを直すまで無効とする
        self.created = set()
        self.pending = {}  # 型が決まるまで読めないテーブルの、書かれたままのレコード
        self.shapes = {}  # 読み込んだレコードが従っている形。定義が不完全な間も覚えておく
        self.places = {}  # プライマリーキーの値から、行の番号を得る辞書の控え
        self.removed = 0  # テーブルごと消したレコードの件数
        self.needed = []  # 確認が必要な影響
        # 画面で元に戻すための控え。変える前の、レコードの内容と、テーブルのレコードの並び
        self.originals, self.orders = {}, {}
        # finish で調べたレコードの検査の結果。テーブルの名前から、（調べたカラム。全体なら None、結果）を得る辞書
        self.results = {}
        self.started = project.catalog
        self.steady = set()  # finish で、参照しているキーが変わらないため調べなかった参照元

    @property
    def catalog(self):
        return self.project.catalog

    def _files(self):
        broken = {p.place["file"] for problems in self.catalog.broken.values() for p in problems}
        return broken | {table.file for table in self.catalog.tables.values()}

    def table(self, name):
        """レコードを読み込んだテーブル。"""
        self.catalog.require(name)
        self.project.load(name)
        return self.catalog.tables[name]

    def mark(self, table, *rows):
        self.touched.setdefault(table.name, {}).update((id(row), row) for row in rows)

    def keep(self, row):
        """レコードを書き換える前の内容を控える。"""
        self.originals.setdefault(id(row), (row, dict(row)))

    def confirm(self, message, **place):
        self.needed.append(Problem("CONFIRMATION_REQUIRED", message, **place))

    # ---- 定義

    def redefine(self, heads, renamed=None, columns=(), broken=None):
        """テーブルの定義を入れ替え、レコードを新しい定義に合わせる。

        heads は、名前から（ファイル、定義）を得る辞書、renamed は、変えるテーブル名の新旧の辞書とする。
        columns は（テーブル名の集まり、変えるカラム名、新しいカラム名）とする。
        """
        old, renamed = self.catalog, renamed or {}
        new, back = Catalog(heads, old.broken if broken is None else broken, old.layout), {b: a for a, b in renamed.items()}
        # 消したテーブルを、並び順から除く。はじめからない名前には触れない
        order = [renamed.get(n, n) for n in old.layout["tableOrder"] if renamed.get(n, n) in new.tables or n not in old.tables]
        if order != old.layout["tableOrder"]:
            new.layout = old.layout | dict(tableOrder=order)
        changed = {name for name, table in new.tables.items()
                   if (previous := old.tables.get(back.get(name, name))) and (table.file, table.data) != (previous.file, previous.data)}
        for name, table in new.tables.items():
            source = back.get(name, name)
            previous = old.tables.get(source)
            if previous is None:
                continue
            if old.usable(source):
                # 入れ替えた後の定義では、保存済みのレコードを読めない
                if previous.rows is None and (name in changed or not new.usable(name) or shape(table) != shape(previous)):
                    self.project.load(source)
                if previous.rows is not None:
                    self.shapes[source] = shape(previous)
            elif name in changed and previous.rows is None and source not in self.pending:
                self.pending[source] = self.project.raw_rows(previous)
            table.rows = previous.rows
        if columns:
            family, name, to = columns
            for each in family:
                rows = self.pending.get(each) if each in self.pending else old.tables[each].rows
                for row in rows or ():
                    if isinstance(row, dict) and name in row:
                        self.keep(row)
                        row[to] = row.pop(name)
                if each in self.shapes:
                    self.shapes[each] = {to if k == name else k: v for k, v in self.shapes[each].items()}
        for attribute in ("touched", "shapes", "pending"):
            items = {renamed.get(n, n): v for n, v in getattr(self, attribute).items()}
            setattr(self, attribute, {n: v for n, v in items.items() if n in new.tables})
        for attribute in ("usable", "created"):
            setattr(self, attribute, {renamed.get(n, n) for n in getattr(self, attribute)} & new.tables.keys())
        self.project.catalog = new
        self.places.clear()
        # 定義を共有するテーブルは、自身の定義が変わらなくても、レコードの項目名が変わる
        for name in changed | set(columns[0] if columns else ()):
            self.touched.setdefault(name, {})
        for name, table in new.tables.items():
            if not new.usable(name):
                continue
            if name in self.pending:
                self._fill(table, self.pending.pop(name))
            elif table.rows is not None and self.shapes.get(name, shape(table)) != shape(table):
                self._convert(table, self.shapes[name])
            if table.rows is not None:
                self.shapes[name] = shape(table)

    def heads(self):
        return {name: (table.file, table.data) for name, table in self.catalog.tables.items()}

    def _fill(self, table, items):
        problems = []
        table.rows = records.read(table, items, problems.append)
        if problems:
            raise Problems(problems)
        if table.name in self.created:
            self.number(table, table.rows)
            self.mark(table, *table.rows)

    def _convert(self, table, before):
        """レコードの値を、新しい型と配列の長さに合わせる。失われる値があれば、確認の対象に加える。"""
        after, lost, changed = shape(table), {}, []
        for row in table.rows:
            self.keep(row)
            new = {}
            for name, value in row.items():
                if name in MARKS or name in after and before.get(name) == after[name]:
                    new[name] = value
                    continue
                kind, length = after.get(name, (None, 0))
                values = value if before.get(name, (None, 0))[1] else [value]
                result = []
                for number, element in enumerate(values):
                    if element is None:
                        result.append(None)
                        continue
                    try:
                        if kind is None or number >= max(1, length):
                            raise ValueError
                        result.append(types.convert(kind, element))
                    except ValueError:
                        lost[name] = lost.get(name, 0) + 1
                        result.append(None)
                result = result[:max(1, length)]
                result += [None] * (length - len(result))
                if any(v is not None for v in result):
                    new[name] = result if length else result[0]
            if new.keys() != row.keys() or any(new[k] != v or type(new[k]) is not type(v) for k, v in row.items()):
                row.clear()
                row.update(new)
                changed.append(row)
            self.arrange(table, row)
        if changed:
            self.mark(table, *changed)
        for name, count in lost.items():
            self.confirm(f"{table.name}.{name} の {count} 個の値が、新しい定義に合わないため失われます。", table=table.name, column=name, value=count)

    def create(self, name, file, data, items):
        """新しいテーブルを加える。data は、レコードを除いた定義。"""
        self.pending[name] = items
        self.touched[name] = {}
        self.created.add(name)
        heads = self.heads() | {name: (file, data)}
        self.redefine(heads)

    def define(self, name, data, **options):
        """1 つのテーブルの定義を入れ替える。"""
        self.redefine(self.heads() | {name: (self.catalog.tables[name].file, self.checked(name, data))}, **options)

    def checked(self, name, data):
        """Schema で検査し、正式な書式に直した定義。"""
        data, problems = {k: v for k, v in data.items() if k != "rows"} | dict(rows=[]), []
        json_io.check("Table", data, "INVALID_DEFINITION", problems.append)
        if problems:
            for problem in problems:
                problem.place = dict(table=name) | problem.place
            raise Problems(problems)
        return self.project.clean(data)

    def known(self, name):
        """定義を変えるテーブル。ほかの操作で直せるように、定義の誤りは許す。"""
        table = self.catalog.tables.get(name)
        return table or self.catalog.require(name)

    def family(self, name):
        """同じ定義を使うテーブルの名前。name は共有元とする。"""
        return {name} | {n for n, t in self.catalog.tables.items() if t.data.get("definition") == name}

    def linked(self, change):
        """定義の中の参照を change で書き換えた、全テーブルの定義。change は、変えないときに None を返す。"""
        heads = self.heads()
        for name, (file, data) in heads.items():
            if any(change(c["reference"]) for c in data.get("columns", ()) if "reference" in c):
                data = copy.deepcopy(data)
                for column in data["columns"]:
                    if "reference" in column:
                        column["reference"] = change(column["reference"]) or column["reference"]
                heads[name] = file, data
        return heads

    def cut(self, heads, family, broken=None):
        """family のテーブルから参照先がなくなる定義に入れ替え、参照元の型を「不明」にする。

        値を失わないように、今の型と、失った参照先を残す。
        """
        new = Catalog(heads, self.catalog.broken if broken is None else broken)
        for name, (file, data) in list(heads.items()):
            columns = list(data.get("columns", ()))
            for number, item in enumerate(columns):
                reference = item.get("reference")
                if not reference or reference["table"] not in family:
                    continue
                before, column = self.catalog.tables[reference["table"]], self.catalog.tables[name].column.get(item["name"])
                if column is None or column.type is None or not before.unique_alone(reference["column"]):
                    continue
                after = new.tables.get(reference["table"])
                if not after or not after.unique_alone(reference["column"]) or reference["column"] not in after.column:
                    columns[number] = {k: v for k, v in item.items() if k != "reference"} | dict(type=column.type, lostReference=reference)
                    self.confirm(f"{name}.{column.name} の参照先がなくなり、型が「不明」になります。値は残りますが、型を選び直すまで入力できません。", table=name, column=column.name)
                elif "display" in reference and reference["display"] not in after.column:
                    columns[number] = item | dict(reference={k: v for k, v in reference.items() if k != "display"})
                    self.confirm(f"{name}.{column.name} の、表示に使うカラムの設定を外します。", table=name, column=column.name)
            if columns != list(data.get("columns", ())):
                heads[name] = file, self.checked(name, data | dict(columns=columns))
        self.redefine(heads, broken=broken)

    def arrange_layout(self, **values):
        """グループか並び順の設定を入れ替える。"""
        layout = self.catalog.layout | values
        if layout != self.catalog.layout:
            # 定義は変わらないため、作り直さずに、設定だけが違う複製にする
            self.project.catalog = copy.copy(self.catalog)
            self.catalog.layout = layout

    def keep_group(self, before):
        """テーブルがなくなっても、グループを、順番も変えずに残す。before は、変更前の全グループの設定。"""
        known = groups.known(self.catalog)
        if any(g["id"] not in known for g in before):
            self.arrange_layout(groups=before)

    def remove(self, *names):
        """テーブルを消す。読めないファイルも消せる。"""
        broken = dict(self.catalog.broken)
        for name in names:
            self._remove(name, broken)
        self.cut({n: head for n, head in self.heads().items() if n not in names}, {n for n in names if n in self.catalog.tables}, broken)

    def _remove(self, name, broken):
        table = self.catalog.tables.get(name)
        files = {p.place["file"] for p in broken.pop(name, ())}
        if not table and not files:
            self.catalog.require(name)
        if len(files | ({table.file} if table else set())) > 1:
            raise Problem("INVALID_DEFINITION", f"{name} というテーブルのファイルが複数あるため、どれを消すか決められません。", table=name)
        count = None
        if table and self.catalog.usable(name):
            count = len(records.data(self.table(name).rows))
            if name not in self.created:
                self.removed += count
        self.confirm(f"{name} を削除します。" + (f"レコードは {count} 件あります。" if count else ""), table=name, **({"value": count} if count else {}))

    # ---- レコード

    def number(self, table, rows):
        """値が空欄の定数に、最大値の次の値を割り当てる。"""
        if not table.constants:
            return
        column = table.column[table.constants["value"]]
        blank = [row for row in rows if LABEL not in row and records.effective(column, row) is None]
        if not blank:
            return
        used = [v for row in table.rows if (v := records.effective(column, row)) is not None]
        value = max(used, default=-1)
        for row in blank:
            value += 1
            self.keep(row)
            try:
                row[column.name] = types.CHECKS[column.type](value)
            except ValueError:
                raise Problem("INVALID_VALUE", f"{column.name} に割り当てられる値が残っていません。", table=table.name, column=column.name) from None
            self.arrange(table, row)

    @staticmethod
    def arrange(table, row):
        """項目の順番を、カラムの順に揃える。"""
        items = dict(row)
        row.clear()
        for name in (*MARKS, *table.column):
            if name in items:
                row[name] = items[name]

    def update(self, table, updates):
        """（レコード、変える項目）の一覧を反映する。空欄にする項目は None とする。

        参照されている値が変わる場合は、参照元の値も合わせて変える。
        """
        watched = {c.reference["column"] for _, c in self.catalog.referrers(table.name)}
        before, explicit, changed, disabled = {}, set(), [], []
        unique = {name for key in table.keys if key.unique for name in key.columns}
        for row, values in updates:
            new = {k: v for k, v in values.items() if row.get(k) != v or type(row.get(k)) is not type(v)}
            self.refuse(table, new)
            if LABEL in row and new.keys() != {LABEL} and new:
                raise Problem("INVALID_VALUE", "ラベルの行には、値を書けません。", table=table.name)
            explicit.update((id(row), name) for name in values)
            if not new:
                continue
            if new.get(DISABLED):
                disabled.append(row)
            if not unique.isdisjoint(new):
                self.fresh[id(row)] = row
            # キーが重なっているレコードは、まだ参照されていないため、参照元を変えない
            for name in watched & new.keys() if DUPLICATE not in row else ():
                before.setdefault(name, []).append((row, records.effective(table.column[name], row)))
            self.keep(row)
            for name, value in new.items():
                if value is None:
                    row.pop(name, None)
                else:
                    row[name] = value
            self.arrange(table, row)
            self._moved(table, new.keys())
            changed.append(row)
        if changed:
            self.mark(table, *changed)
        for name, items in before.items():
            self._follow(table, name, items, explicit)
        if disabled:
            self._orphans(table, disabled, "無効にする")

    @staticmethod
    def refuse(table, values):
        """型が不明なカラムの値を変えさせない。"""
        for column in table.columns:
            if column.lost and column.name in values:
                raise Problem("UNRESOLVED_TYPE", f"{table.name}.{column.name} は、参照先がなくなり、型が不明です。SetColumn で、型か参照先を設定してから変えてください。",
                              table=table.name, column=column.name)

    def _orphans(self, table, rows, title):
        """参照できなくなるレコードについて、参照元の件数を数えて、確認の対象に加える。値は変えない。"""
        for name in {c.reference["column"] for _, c in self.catalog.referrers(table.name)}:
            gone, column = {id(row) for row in rows}, table.column[name]
            # 重なっていたレコードは、残っていれば有効になる
            kept = {records.effective(column, row) for row in table.rows if id(row) not in gone and DISABLED not in row}
            lost = {records.effective(column, row): None for row in rows if DUPLICATE not in row}
            lost = {value: None for value in lost if value not in kept}
            if count := self._spread(table, name, lost, set()):
                self.confirm(f"{table.name} の {len(rows)} 件を{title}と、参照元の {count} 件が参照切れになります。",
                             table=table.name, column=name, value=count)

    def arrange_rows(self, table, rows):
        """レコードの並びを入れ替える。加えるものと除くものがあってもよい。"""
        self.orders.setdefault(id(table), (table, table.rows))
        table.rows = rows
        self.touched.setdefault(table.name, {})
        self.places.pop(table.name, None)

    def delete_rows(self, table, numbers):
        numbers = set(numbers)
        if not numbers:
            return
        gone = [row for n, row in enumerate(table.rows) if n in numbers]
        self.arrange_rows(table, [row for n, row in enumerate(table.rows) if n not in numbers])
        self.mark(table, *gone)
        if gone := records.data(gone):
            self.confirm(f"{table.name} の {len(gone)} 件を削除します。", table=table.name, value=len(gone))
            self._orphans(table, gone, "削除する")

    def find(self, table, keys):
        """プライマリーキーの値の組から、行の番号を得る。"""
        if table.name not in self.places:
            self.places[table.name] = selection.key_places(table)
        return selection.by_keys(table, keys, self.places[table.name])

    def _moved(self, table, names):
        """キーの値が変わったら、行の番号の控えを捨てる。"""
        if table.primary and not names.isdisjoint(table.primary.columns):
            self.places.pop(table.name, None)

    def _follow(self, table, name, items, explicit):
        """参照されている値の変更を、参照元に波及させる。items は、レコードと、変更前の値の組。"""
        column, moved = table.column[name], {id(row) for row, _ in items}
        kept = {records.effective(column, row) for row in table.rows if id(row) not in moved and DUPLICATE not in row}
        mapping = {}
        for row, old in items:
            new = records.effective(column, row)
            # 重複していた値は、ほかのレコードに残っていれば、参照先を変えない
            if old is not None and old != new and old not in kept:
                mapping[old] = None if old in mapping else new
        if mapping and (count := self._spread(table, name, mapping, explicit)):
            self.confirm(f"{table.name}.{name} の値が変わるため、参照元の {count} 件に影響します。", table=table.name, column=name, value=count)

    def _spread(self, table, name, mapping, explicit):
        """参照元の値を mapping に従って変え、件数を返す。変更後が None の参照は、そのまま残して数える。"""
        count = 0
        for other, column in list(self.catalog.referrers(table.name)):
            if column.reference["column"] != name:
                continue
            other, used = self.table(other.name), {}
            for row in other.rows:
                value = row.get(column.name)
                if value is None or (id(row), column.name) in explicit:
                    continue
                values = value if column.length else [value]
                if not any(v in mapping for v in values if v is not None):
                    continue
                count += 1
                new = [v if v is None or mapping.get(v) is None else mapping[v] for v in values]
                if new != values:
                    used.update((a, b) for a, b in zip(values, new) if a != b)
                    self.keep(row)
                    row[column.name] = new if column.length else new[0]
                    self.mark(other, row)
                    self._moved(other, {column.name})
            if used and other.unique_alone(column.name):
                count += self._spread(other, column.name, used, explicit)
        return count

    def settle(self, table):
        """ユニークなキーの値が重なるレコードに印を付け、重ならなくなったレコードの印を外す。

        この変更で加えたか、キーを変えた側に付ける。前からある重複は、どちらを直すべきか決められないため、印を付けない。
        """
        keys, rows = [key for key in table.keys if key.unique], records.data(table.rows)
        marked = {id(row) for row in rows if DUPLICATE in row}
        if not marked and not any(id(row) in self.fresh for row in rows):
            return
        wrong = set()
        for key in keys:
            groups_ = {}
            for row in rows:
                if (values := records.key_values(table, key, row)) is not None:
                    groups_.setdefault(values, []).append(row)
            for found in groups_.values():
                if len(found) > 1:
                    later = lambda row: (id(row) in self.fresh, id(row) in marked)
                    owner = min(found, key=later)
                    wrong |= {id(row) for row in found if row is not owner and any(later(row))}
        for row in rows:
            if (id(row) in wrong) == (id(row) in marked):
                continue
            self.keep(row)
            if id(row) in wrong:
                row[DUPLICATE] = True
                self.arrange(table, row)
            else:
                del row[DUPLICATE]
            self.mark(table, row)

    # ---- 結果

    def _rekeyed(self, name, column):
        """参照元から見て、キーのカラムが変わったか。値、無効化、レコードの増減のどれかがあれば True。"""
        if self.catalog is not self.started or any(table.name == name for table, _ in self.orders.values()):
            return True
        for key, row in self.touched[name].items():
            before = self.originals.get(key)
            if before is None or records.enabled(before[1]) != records.enabled(row) or before[1].get(column) != row.get(column):
                return True
        return False

    def finish(self, brief=False):
        """最後の状態を検査し、警告を返す。

        brief では、参照しているキーが変わらない参照元を、読み込みも検査もせずに steady に入れる。
        """
        catalog, errors, findings = self.catalog, [], []
        for name, table in catalog.tables.items():
            # 変更前からある、関係のないテーブルの誤りでは止めない
            if not catalog.usable(name) and (name in self.touched or name in self.usable):
                errors += table.problems or table.source.problems
        if errors:
            raise Problems(list(dict.fromkeys(errors)))
        checked = {}
        for name in self.touched:
            self.settle(self.table(name))
        for name in self.touched:
            table = self.table(name)
            self.project.load(*catalog.targets(table))
            self.results[name] = None, validation.check_records(catalog, table)
            findings += validation.check_definition(catalog, table) + self.results[name][1]
            for other, column in catalog.referrers(name):
                if other.name in self.touched or not catalog.usable(other.name):
                    continue
                if brief and not self._rekeyed(name, column.reference["column"]):
                    self.steady.add(other.name)
                else:
                    checked.setdefault(other.name, set()).add(column.name)
        self.steady -= checked.keys()
        for name, columns in checked.items():
            self.results[name] = columns, validation.check_records(catalog, self.table(name), columns)
            findings += self.results[name][1]
        errors, warnings = validation.judge(findings)
        if errors:
            raise Problems(errors)
        return warnings

    def changes(self):
        """変更するファイルの内容。削除するファイルは None とする。"""
        project = self.project
        result = {file: None for file in self.files - self._files()}
        for name in self.touched:
            table = self.table(name)
            data = records.write(table)
            if table.file not in self.files or project.revisions.get(table.file) != project.revision_of(data):
                result[table.file] = data
        layout = json_io.canonical("TableProject", project.data | self.catalog.layout)
        if layout != json_io.canonical("TableProject", project.data | groups.layout(project.data)):
            result[project.file] = encode_settings(layout)
        written = {file.lower(): file for file, data in result.items() if data is not None}
        for file, data in result.items():
            if data is None and file.lower() in written:
                raise Problem("INVALID_VALUE", f"大文字と小文字だけが違う名前には、直接変えられません。別の名前に変えてから、もう一度変えてください。{file}",
                              file=file)
            if file in self.files:
                project.note(file)
        return result

    def changed_rows(self):
        return self.removed + sum(map(len, self.touched.values()))
