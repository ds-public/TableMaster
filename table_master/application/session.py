"""画面での編集の状態。未保存の変更、元に戻す履歴、編集権、保存を受け持つ。

考え方の参考: TileMapMaster tile_map_master/application/session.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: 履歴と保存を、プロジェクト全体で 1 つとする。変更は CLI と同じ操作列で行い、変わったレコードだけを控える。
"""

from datetime import datetime
from itertools import count
import json
from pathlib import Path
from threading import Thread

from ..adapters import autosaves, json_io, settings, transactions
from ..adapters.files import content, digest, safe
from ..adapters.locking import access
from ..adapters.project import TABLES, Project
from ..core import groups, records, validation
from ..core.forms import DUPLICATE
from ..core.problem import Problem, Problems
from ..core.tables import TYPE
from . import operations, queries
from .editing import Edit
from . import saving
from .saving import STATE, reading, store, writing


class State:
    """ある時点の、全テーブルの定義とレコードの並び。レコードの内容は含めない。"""

    def __init__(self, catalog, rows):
        self.catalog = catalog
        self.rows = rows  # 読み込んであるテーブルの名前から、レコードの一覧を得る辞書


class Delta:
    """1 操作の前後の差。0 が変更前、1 が変更後に対応する。"""

    def __init__(self, label, place, states, changed, tokens, renamed, findings):
        self.label, self.place = label, place
        self.renamed = renamed  # 変更前の名前から、変更後のテーブル名を得る辞書
        self.findings = findings  # 影響したテーブルの、前後の検査の結果の控え
        self.states = states
        self.rows = changed  # （レコード、変更前の内容、変更後の内容）の一覧
        self.tokens = tokens  # テーブルの名前から、前後の版を得る辞書
        self.kept = set()  # この操作の後の内容を保存した、テーブルの名前
        self.reverts = False  # 保存済みの内容に戻す操作か


class Session:
    def __init__(self, root, owner="GUI"):
        self.root, self.owner = Path(root), owner
        self._lock = None
        self._job = None  # 退避を書き込んでいるスレッド
        self.project, self.kept = None, set()
        self.versions, self.saved = {}, {}
        self.order = count(1)
        # 最初の変更で待たせない
        json_io.prepare("Operations")
        self.open()

    # ---- 読み込み

    def open(self):
        """保存済みの内容を読み込む。未保存の変更と履歴は捨てる。

        ファイルが変わっていないテーブルのレコードは、読み直さずに引き継ぎ、その名前を kept に置く。
        """
        old = self.project
        ready = {name: t for name, t in old.catalog.tables.items() if t.rows is not None and name not in self.dirty} if old else {}
        self._join()
        if transactions.leftover(self.root) and not self._lock:
            with writing(self.root, self.owner):
                pass
        with reading(self.root):
            project = Project(self.root)
            signature, known = self._signature(project), self.stamp()
        self.kept, shape = set(), lambda t: [(c.name, c.type, c.nullable, c.length) for c in t.columns]
        for name, table in ready.items():
            new = project.catalog.tables.get(name)
            if new and project.catalog.usable(name) and new.file == table.file and signature[new.file] == self.signature.get(new.file) \
                    and new.data == table.data and shape(new) == shape(table) and new.file in old.revisions:
                new.rows, project.revisions[new.file] = table.rows, old.revisions[new.file]
                self.kept.add(name)
        self.project, self.signature, self.known = project, signature, known
        self.stashes, self.stashed, self.failure = [], None, None
        self.undo_stack, self.redo_stack = [], []
        self.links = []  # 上限を超えて履歴から除いた操作が、一緒に変えたテーブルの名前の集まり
        self.origin = {}
        self._remember(project.catalog.tables.keys() | project.catalog.broken.keys())
        self.versions, self.saved = {}, {}
        self.labels, self.lists, self.findings, self.counts = {}, {}, {}, {}
        self.files = {t.file for t in project.catalog.tables.values()} | {
            p.place["file"] for problems in project.catalog.broken.values() for p in problems}
        self.release()

    @property
    def catalog(self):
        return self.project.catalog

    def table(self, name):
        """表示するテーブル。表示に使う参照先も読み込む。"""
        table = self.catalog.require(name)
        needed = [name, *(c.reference["table"] for c in table.columns if c.reference and "display" in c.reference)]
        if any(self.catalog.tables[n].rows is None for n in needed):
            with reading(self.root):
                self.project.load(*needed)
        return table

    def display(self, column):
        """参照先のキーの値から、表示用の値を得る辞書。"""
        reference = column.reference
        if not reference or "display" not in reference:
            return {}
        key = reference["table"], reference["column"], reference["display"]
        if key not in self.labels:
            other = self.catalog.tables[key[0]]
            if other.rows is None:
                with reading(self.root):
                    self.project.load(key[0])
            one, two = other.column[key[1]], other.column[key[2]]
            self.labels[key] = {records.effective(one, row): records.effective(two, row) for row in reversed(other.rows) if DUPLICATE not in row}
        return self.labels[key]

    def candidates(self, column):
        """参照先の有効なレコードの、（キーの値、表示用の値）の一覧。表示に使うカラムがなければ、後者は None とする。"""
        name, key, display = (column.reference.get(k) for k in ("table", "column", "display"))
        if (name, key, display) not in self.lists:
            other = self.load(name)
            one, two = other.column[key], other.column.get(display)
            found = {}
            for row in other.rows:
                value = records.effective(one, row)
                if value is not None and records.enabled(row):
                    found.setdefault(value, two and records.effective(two, row))
            self.lists[name, key, display] = list(found.items())
        return self.lists[name, key, display]

    def load(self, name):
        """レコードを読み込んだテーブル。"""
        table = self.catalog.require(name)
        if table.rows is None:
            with reading(self.root):
                self.project.load(name)
        return table

    def count(self, name):
        """有効なレコードの数。数えられなければ None。レコードは読み込まない。"""
        table = self.catalog.tables.get(name)
        if not table:
            return None
        try:
            if table.rows is None:
                state = (self.root / table.file).stat()
                mark = table.file, state.st_mtime_ns, state.st_size
            else:
                mark = self.versions.get(name), id(table.rows)
            if self.counts.get(name, (None,))[0] != mark:
                self.counts[name] = mark, self.project.count(table)
            return self.counts[name][1]
        except (OSError, ValueError, AttributeError, TypeError, Problem):
            return None

    def uses(self, name, row):
        """レコードを参照しているレコード。"""
        for other, _ in self.catalog.referrers(name):
            if self.catalog.usable(other.name):
                self.load(other.name)
        return queries.uses(self.catalog, self.load(name), row)

    def texts(self):
        """ローカライズ対象の文字列の一覧。未保存の変更も含める。"""
        return list(queries.texts(self.catalog, self.load))

    # ---- 検査

    def inspect(self, names=None):
        """（問題、エクスポートを止めるか）の一覧。names を省くと、全テーブルを読み込んで調べる。

        レコードの検査の結果は控えておき、変更したテーブルと、その参照元だけを調べ直す。
        """
        catalog, found = self.catalog, []
        if names is None:
            found += [(p, False) for p in self.project.warnings] + list(validation.check_scale(catalog))
            names = sorted(catalog.tables, key=str.lower)
        found += [(p, True) for name in sorted(catalog.broken, key=str.lower) for p in catalog.broken[name]]
        for name in names:
            table = catalog.tables.get(name)
            if not table:
                continue
            found += validation.check_definition(catalog, table)
            if catalog.usable(name):
                found += self._records(name)
        stops = lambda problem, exported: problem.code in validation.ALWAYS or exported and problem.code not in validation.NEVER
        return [(problem, stops(problem, exported)) for problem, exported in found]

    def _records(self, name):
        if name not in self.findings:
            try:
                table = self.load(name)
                for other in self.catalog.targets(table):
                    self.load(other)
            except (Problem, Problems) as exc:
                # 読めない間は控えず、次の機会に調べ直す
                return [(p, True) for p in (exc.items if isinstance(exc, Problems) else [exc])]
            self.findings[name] = validation.check_records(self.catalog, table)
        return self.findings[name]

    def _renew(self, results, affected):
        """操作で調べた結果を、控えに反映する。"""
        for name in affected:
            columns, found = results.get(name, (None, None))
            if name not in results:
                self.findings.pop(name, None)
            elif columns is None:
                self.findings[name] = found
            elif name in self.findings:
                # 参照元では、参照のカラムだけを調べている。キーの重複は、参照先の変更では変わらない
                kept = [f for f in self.findings[name] if f[0].place.get("column") not in columns or f[0].code == "DUPLICATE_KEY"]
                self.findings[name] = sorted(kept + found, key=lambda f: f[0].place.get("row", 0))

    def _affected(self, names):
        """names のテーブルと、変更の前後の、その参照元。"""
        return set(names) | {t.name for name in names for t, _ in self.catalog.referrers(name)}

    # ---- 編集権と外部の変更

    @staticmethod
    def _signature(project):
        """外部の変更に気付くための、全ファイルの更新日時と寸法。"""
        result = {}
        for path in (project.root / project.file, *(path for _, _, path in project._files())):
            status = path.stat()
            result[path.relative_to(project.root).as_posix()] = status.st_mtime_ns, status.st_size
        return result

    def verify(self):
        """読み込んだ後に、制作データが外部で変わっていないことを確かめる。"""
        project = self.project
        with access(self.root):
            try:
                now = self._signature(project)
            except OSError:
                now = {}
            changed = {file for file, _ in now.items() ^ self.signature.items()}
            for file, value in {**project.revisions, project.file: "sha256:" + project.digest}.items():
                if file in self.signature:
                    data = content(self.root / file)
                    if data is None or "sha256:" + digest(data) != value:
                        changed.add(file)
                    elif file in now:
                        # 内容が同じなら、日時だけの違いは問わない
                        changed.discard(file)
        if changed:
            file = min(changed)
            raise Problem("EXTERNAL_MODIFICATION", f"{file} が外部で変更されています。", file=file)

    def acquire(self):
        """最初の変更の直前に編集権を取り、外部の変更がないことを確かめる。"""
        if self._lock:
            return
        lock = writing(self.root, self.owner)
        lock.__enter__()
        self._lock = lock
        try:
            self.verify()
        except BaseException:
            self.release()
            raise

    @property
    def holding(self):
        """編集権を持っているか。"""
        return self._lock is not None

    def release(self):
        self._join()
        if self._lock:
            lock, self._lock = self._lock, None
            lock.__exit__(None, None, None)

    def settle(self):
        """未保存の変更がなければ、編集権を手放す。"""
        if not self.dirty:
            self.release()

    @property
    def dirty(self):
        """未保存の変更があるテーブルの名前。消したテーブルも含む。グループと並び順の変更は、LAYOUT で表す。"""
        return {name for name in self.versions.keys() | self.saved.keys() if self.versions.get(name) != self.saved.get(name)}

    # ---- 編集

    def perform(self, items, label="", confirm=False, place=None):
        """CLI と同じ操作列を適用する。変化があれば True。確認が必要なら、何も変えずに CONFIRMATION_REQUIRED を出す。

        place は、元に戻したときに示す場所で、内容は呼び出し側が決める。
        """
        # CLI と同じ入口を通し、値の扱いの違いで保存する内容が変わらないようにする
        items = operations.read(json.dumps(dict(type="Operations", formatVersion=1, operations=items)).encode())
        self.acquire()
        project, before = self.project, self.catalog
        rows = {name: table.rows for name, table in before.tables.items()}
        findings, edit = dict(self.findings), Edit(project)
        try:
            with access(self.root):
                operations.apply(edit, items)
                edit.finish(True)
            # 消すことだけの確認は、画面では元に戻せるため省く。参照元への影響と、種類の変更で全レコードが消えることは、必ず確かめる
            needed = [p for p in edit.needed if "column" in p.place or p.place.get("value") == TYPE or p.place.get("table") not in self.catalog.tables]
            if needed and not confirm:
                raise Problems(needed)
        except BaseException:
            project.catalog = before
            for table, order in edit.orders.values():
                table.rows = order
            self._write((row, content) for row, content in edit.originals.values())
            self.settle()
            raise
        for table, order in edit.orders.values():
            if before.tables.get(table.name) is table:
                rows[table.name] = order
        for name, table in before.tables.items():
            if rows[name] is None:
                rows[name] = table.rows
        after = {name: table.rows for name, table in self.catalog.tables.items()}
        moved = any(rows.get(name) is not order and (rows.get(name) is None or list(map(id, rows[name])) != list(map(id, order or ())))
                    for name, order in after.items())
        if before is self.catalog and not moved and not any(edit.touched.values()):
            self.settle()
            return False
        names = edit.touched.keys() | (before.tables.keys() - self.catalog.tables.keys()) | (before.broken.keys() - self.catalog.broken.keys())
        tokens = {name: (self.versions.get(name), next(self.order) if name in self.catalog.tables else -1) for name in names}
        tokens |= self._arranged(before, self.catalog)
        if not tokens:
            project.catalog = before
            self.settle()
            return False
        renamed = {}
        for item in items:
            if item["op"] == "RenameTable":
                first = next((a for a, b in renamed.items() if b == item["table"]), item["table"])
                renamed[first] = item["to"]
        affected = self._affected(names) | {t.name for name in names for t, _ in before.referrers(name)}
        affected -= edit.steady
        self._renew(edit.results, affected)
        self.undo_stack.append(Delta(label, place, (State(before, rows), State(self.catalog, after)),
                                     [(row, content, dict(row)) for row, content in edit.originals.values()], tokens, renamed,
                                     (affected, findings, dict(self.findings))))
        self._trim()
        self.redo_stack.clear()
        self.versions |= {name: new for name, (_, new) in tokens.items()}
        self.labels.clear()
        self.lists.clear()
        return True

    def _trim(self):
        """上限を超えた履歴を除く。一緒に変えたテーブルは覚えておく。"""
        extra = self.undo_stack[:-settings.number("undoLimit")]
        self.links += [set(delta.tokens) - delta.kept for delta in extra]
        del self.undo_stack[:len(extra)]

    def _arranged(self, before, after):
        """グループと並び順が変わった場合の、前後の版。"""
        return {} if before.layout == after.layout else {groups.LAYOUT: (self.versions.get(groups.LAYOUT), next(self.order))}

    @staticmethod
    def _write(items):
        for row, new in items:
            row.clear()
            row.update(new)

    def undo(self):
        return self._step(self.undo_stack, self.redo_stack, 0)

    def redo(self):
        return self._step(self.redo_stack, self.undo_stack, 1)

    def _step(self, source, target, side):
        """1 操作を戻す、またはやり直し、その操作を返す。なければ None。"""
        if not source:
            return None
        self.acquire()
        delta, now = source.pop(), self.catalog
        target.append(delta)
        state = delta.states[side]
        for name, table in state.catalog.tables.items():
            rows = state.rows.get(name)
            if rows is None and name in now.tables and state.catalog.usable(name):
                # 操作の後で読み込んだテーブルは、この操作とは関わらない
                rows = now.tables[name].rows
            table.rows = rows
        self._write((item[0], item[1 + side]) for item in delta.rows)
        self.project.catalog = state.catalog
        for name, pair in delta.tokens.items():
            self.versions[name] = pair[side]
        affected = delta.findings[0]
        for name in affected:
            self.findings.pop(name, None)
        self.findings |= {name: found for name, found in delta.findings[1 + side].items() if name in affected}
        self.labels.clear()
        self.lists.clear()
        self.settle()
        return delta

    # ---- 一部のテーブルの保存と破棄

    def _remember(self, names):
        """保存済みの内容の、テーブルのファイルと、定義の形を控える。"""
        files, tables = groups.files(self.catalog), self.catalog.tables
        for name in names:
            self.origin.pop(name, None)
            if name in files:
                self.origin[name] = files[name], self._shape(tables[name]) if name in tables else None

    @staticmethod
    def _shape(table):
        """ほかのテーブルとの関わりに影響する定義。表示名や説明は含めない。"""
        return ([(c.name, c.type, c.nullable, c.length, c.reference) for c in table.columns],
                [table.data.get(key) for key in ("definition", "kind", "rowMode", "primaryKey", "secondaryKeys")])

    def _files_of(self, names):
        """names の変更に関わるファイル。保存済みの場所と、今の場所の両方を含める。"""
        now = groups.files(self.catalog)
        found = {file for name in names for file in (*self.origin.get(name, ((),))[0], *now.get(name, ()))}
        return found | ({self.project.file} if groups.LAYOUT in names else set())

    def linked(self, name):
        """name と一緒に保存するか捨てる必要がある、未保存の変更の名前。name を含む。

        片方だけを保存すると食い違うため、同じ操作で変えたものと、定義が互いに関わるものをまとめる。
        """
        dirty, now, links, past = self.dirty, groups.files(self.catalog), list(self.links), set()
        for delta in reversed(self.undo_stack):
            names = delta.tokens.keys() - delta.kept - past
            if delta.reverts:
                past |= names
            else:
                links.append(names)
        links += [delta.tokens.keys() & delta.kept for delta in self.redo_stack]
        tables = self.catalog.tables
        # 定義の形か場所が、保存済みの内容と違うテーブル
        changed = {n for n in dirty & tables.keys() if self.origin.get(n) != (now[n], self._shape(tables[n]))}
        for one in changed:
            table = tables[one]
            links += [{one, other} for other in ({*self.catalog.targets(table), table.data.get("definition")} & changed)]
            if self.origin.get(one, (None,))[0] != now[one]:
                links.append({one, groups.LAYOUT})
        found, size = {name}, 0
        while size != len(found):
            size = len(found)
            for link in links:
                if found & (link := link & dirty):
                    found |= link
        return found

    def _part(self, names):
        """names の未保存の変更だけを、ファイルの内容で返す。"""
        files = self._files_of(names)
        return {file: data for file, data in self._pending(names).changes().items() if file in files}

    def revert(self, names, place=None):
        """names の未保存の変更だけを捨て、保存済みの内容に戻す。元に戻す操作の対象とする。names は linked で得たものとする。"""
        self.acquire()
        self.verify()
        self._join()
        project, before, others = self.project, self.catalog, self.dirty - names
        with access(self.root):
            edit = saving.merge(Project(self.root), self._part(others), [])
            after = edit.catalog
            # 保存済みの内容と、残す変更は、画面の側の読み込みでは得られないため、ここで読む
            edit.project.load(*(n for n in names | others if after.usable(n)))
            for name in names & after.tables.keys():
                project.note(after.tables[name].file)
        rows = {name: table.rows for name, table in before.tables.items()}
        self.kept = set()
        for name, table in after.tables.items():
            old = before.tables.get(name)
            if name not in names and old and old.rows is not None and old.data == table.data and self._shape(old) == self._shape(table):
                table.rows = old.rows
                self.kept.add(name)
            elif old and old.rows is not None and after.usable(name):
                # 共有元の定義が戻ると、レコードの形も変わる
                edit.project.load(name)
        tokens = {name: (self.versions.get(name), self.saved.get(name)) for name in names}
        findings, affected = dict(self.findings), self._affected(names)
        project.catalog = after
        affected |= self._affected(names)
        for name in affected:
            self.findings.pop(name, None)
        delta = Delta("変更の破棄", place, (State(before, rows), State(after, {n: t.rows for n, t in after.tables.items()})),
                      [], tokens, {}, (affected, findings, dict(self.findings)))
        delta.reverts = True
        self.undo_stack.append(delta)
        self._trim()
        self.redo_stack.clear()
        self.versions |= {name: new for name, (_, new) in tokens.items()}
        self.labels.clear()
        self.lists.clear()
        self._restash()
        self.settle()

    def _restash(self):
        """一部だけを保存するか捨てた後に、退避を、残っている変更だけの内容に改める。"""
        had = bool(self.stashes)
        self.forget()
        if had:
            self.stash()

    # ---- 保存

    def save(self, names=None):
        """変更のあるテーブルを、1 つの保存単位として書き込み、警告を返す。names は linked で得たもので、省くと全テーブルとする。"""
        names = self.dirty if names is None else self.dirty & names
        if not names:
            return []
        self.acquire()
        self._join()
        project, whole = self.project, names == self.dirty
        with access(self.root):
            if whole:
                edit = self._pending()
                warnings = edit.finish()
                changes = edit.changes()
            else:
                warnings, changes = [], self._part(names)
                # 残す変更を除いた、保存した後の内容で検査する
                saving.merge(Project(self.root), changes, warnings)
        if changes:
            store(project, changes, "save", "", warnings, owner=self.owner)
            for file, data in changes.items():
                if file == project.file:
                    project.data, project.digest = json_io.parse(data), digest(data)
                elif data is None:
                    project.revisions.pop(file, None)
                    self.files.discard(file)
                else:
                    project.revisions[file] = project.revision_of(data)
                    self.files.add(file)
            with access(self.root):
                self.signature, self.known = self._signature(project), self.stamp()
        self._remember(names)
        for delta in self.undo_stack:
            delta.kept |= names & delta.tokens.keys()
        for delta in self.redo_stack:
            delta.kept -= names
        self.links = [link - names for link in self.links]
        self.saved |= {name: self.versions.get(name) for name in names}
        if whole:
            self._cleared()
        else:
            self._restash()
        self.settle()
        return warnings

    def _pending(self, names=None):
        """未保存の変更があるテーブルを対象とした編集。names があれば、それだけを対象とする。"""
        names = self.dirty if names is None else names
        edit = Edit(self.project)
        edit.files = set(self.files)
        edit.touched = {name: {} for name in names if name in self.catalog.tables}
        return edit

    def overwrite(self):
        """外部の変更があっても、未保存の変更があるファイルを、画面の内容で置き換える。ほかのファイルの外部の変更は残す。"""
        self.acquire()
        self._join()
        warnings = []
        with access(self.root):
            files, disk = self._pending().changes(), Project(self.root)
            saving.merge(disk, files, warnings)
            changes, _ = saving.differences(disk, files)
        if changes:
            store(disk, changes, "save", "", warnings, owner=self.owner)
        self._cleared()
        self.open()
        return warnings

    def discard(self):
        """未保存の変更を捨て、保存済みの内容に戻す。"""
        self.forget()
        self.open()

    def _clean(self):
        if self.dirty:
            raise Problem("INVALID_ARGUMENT", "未保存の変更があります。保存してから実行してください。")

    def configure(self, values):
        """プロジェクトの設定を変える。値が None の項目は消す。"""
        self._clean()
        try:
            self.verify()
            same = True
        except Problem:
            same = False
        saving.set_project(self.root, values, [], owner=self.owner)
        if not same:
            self.open()
            return
        with reading(self.root):
            new = Project(self.root)
            self.project.data, self.project.settings, self.project.digest = new.data, new.settings, new.digest
            self.signature, self.known = self._signature(self.project), self.stamp()
        self.kept = set(self.catalog.tables)

    # ---- 保存履歴

    def history(self):
        with reading(self.root):
            return saving.list_history(self.root)

    def travel(self, undo):
        """保存履歴を 1 世代戻すか、やり直して、読み直す。"""
        self._clean()
        result = saving.step(self.root, undo, owner=self.owner)
        self.open()
        return result

    # ---- 自動復旧

    def _join(self):
        """書き込み中の退避が終わるのを待つ。保存や破棄の後に、古い退避が残らないようにする。"""
        if self._job:
            self._job.join()
            self._job = None

    def stash(self, wait=False):
        """未保存の変更を、前の退避から変わっていれば退避する。内容はすぐに作り、書き込みは別のスレッドで行う。

        書き込みに失敗すると、failure に理由を置く。wait なら、終わるまで待ち、失敗を例外にする。
        """
        self._join()
        if not self.dirty:
            if self.stashes:
                self.forget()  # 元に戻して、未保存の変更がなくなった
            return
        now = dict(self.versions)
        if now == self.stashed:
            return
        with access(self.root):
            files = self._pending().changes()
        if not files:
            return
        try:
            self.verify()
            same = True
        except Problem:
            same = False
        project, self.stashed = self.project, now

        def write():
            try:
                # 外部で変わっている場合は、どの内容とも一致しない値とし、復元するときに分かるようにする
                self.stashes.append(autosaves.write(self.root, files, project.revision() if same else ""))
            except (Problem, OSError) as exc:
                self.failure, self.stashed = exc, None
        self._job = Thread(target=write)
        self._job.start()
        if wait:
            self._join()
            if self.failure:
                failure, self.failure = self.failure, None
                raise failure

    def forget(self):
        """この画面で書いた退避を消す。"""
        self._join()
        for token in self.stashes:
            try:
                autosaves.discard(self.root, token)
            except Problem:
                pass  # 新しい退避に押し出されたか、消せないもの。残っていても、後で破棄できる
        self.stashes, self.stashed = [], None

    def _cleared(self):
        """正式に保存したため、すべての退避を消す。"""
        autosaves.clear(self.root)
        self.stashes, self.stashed = [], None

    def autosaves(self, recent=False):
        """退避の一覧。recent なら、最後の保存より新しいものだけとする。"""
        with reading(self.root):
            if not autosaves.listing(self.root):
                return []
            found = saving.list_autosaves(self.root, [])["autosaves"]
            state = self.root / STATE
            saved = state.stat().st_mtime if state.is_file() else 0
        return [item for item in found if not recent or datetime.fromisoformat(item["createdAt"]).timestamp() > saved]

    def discard_autosave(self, token):
        if self.holding:
            self._join()
            autosaves.discard(self.root, token)
        else:
            saving.discard_autosave(self.root, token, owner=self.owner)

    def restore(self, token):
        """退避した内容を、未保存の変更として開く。変わったテーブルの名前を返す。保存済みの内容と同じなら空。"""
        self._clean()
        self.acquire()
        try:
            project, before = self.project, self.catalog
            with access(self.root):
                files = {f: data for f, data in autosaves.read(self.root, token)[1].items() if content(safe(self.root, f)) != data}
                if not files:
                    return []
                edit = saving.merge(project, files, [])
                after = edit.catalog
                names = {t.name for t in after.tables.values() if t.file in files}
                gone = before.tables.keys() - after.tables.keys()
                # 元に戻すと、退避する前のレコードを示せるようにする
                project.load(*(name for name in names | gone if before.usable(name)))
                for file in files.keys() & self.files:
                    project.note(file)
            rows = {name: table.rows for name, table in before.tables.items()}
            tokens = {name: (self.versions.get(name), next(self.order) if name in after.tables else -1) for name in names | gone}
            tokens |= self._arranged(before, after)
            if not tokens:
                return []
            findings, affected = dict(self.findings), self._affected(names | gone)
            project.catalog = after
            affected |= self._affected(names)
            for name in affected:
                self.findings.pop(name, None)
            self.undo_stack.append(Delta("復元", None, (State(before, rows), State(after, {n: t.rows for n, t in after.tables.items()})),
                                         [], tokens, {}, (affected, findings, dict(self.findings))))
            self.redo_stack.clear()
            self.versions |= {name: new for name, (_, new) in tokens.items()}
            self.labels.clear()
            self.lists.clear()
            self.stashes.append(token)
            return sorted(names | (tokens.keys() & {groups.LAYOUT}), key=str.lower)
        finally:
            self.settle()

    @property
    def title(self):
        return self.project.data.get("displayName") or self.project.name

    def folder(self, table):
        """一覧で示す、Tables/ の中のフォルダの名前の組。"""
        return Path(table.file).relative_to(TABLES).parent.parts

    def stamp(self):
        """保存すると変わる値。"""
        return content(self.root / STATE)

    def moved(self):
        """読み込んだ後に、ほかの処理が保存したか。"""
        return self.stamp() != self.known
