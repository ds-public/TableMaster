"""制作プロジェクトの探索と読み込み。documents/02-DataFormat.md に従う。

開いた時点では全テーブルの定義だけを読み、レコードは load を呼んだテーブルだけを読む。
"""

from datetime import datetime
import gc
import os
from pathlib import Path
import re

from ..core import groups, records
from ..core.forms import encode
from ..core.problem import Problem, Problems
from ..core.tables import NAME, Catalog
from . import json_io
from .files import digest, is_link

SUFFIX = ".tm.json"
VARIABLE = "TABLEMASTER_PROJECT"
TABLES = "Tables"
NAMES = r"[A-Za-z0-9_-]+"
# 正式な書式では、レコードは必ずこの行から始まる
MARK = b'\n\t"rows": ['
# レコードの後ろに、ほかの項目がないときの末尾
ENDS = (b'"rows": []\n}\n', b"\n\t]\n}\n")
CHUNK = 65536


def project_files(root):
    try:
        return sorted(p for p in Path(root).glob("*" + SUFFIX) if p.is_file())
    except OSError:
        return []


def summary(root):
    """プロジェクトの一覧に示す、管理ファイルの内容と、最後に保存した日時。"""
    files = project_files(root)
    if len(files) != 1:
        raise Problem("INVALID_DEFINITION", f"管理ファイル（*{SUFFIX}）を 1 つだけ置いてください。{len(files)} 個あります。")
    problems = []
    data = json_io.load(read_bytes(files[0], files[0].name), "TableProject", "INVALID_DEFINITION", problems.append)
    if problems:
        raise Problems(problems)
    state = Path(root) / ".TableMaster/State.json"
    return data, datetime.fromtimestamp((state if state.is_file() else files[0]).stat().st_mtime).astimezone()


def find_project(explicit=None):
    """明示した場所、環境変数、現在のフォルダから上への順で探す。"""
    named = explicit or os.environ.get(VARIABLE)
    if named:
        root = Path(named).resolve()
        if not project_files(root):
            raise Problem("INVALID_ARGUMENT", f"{named} はプロジェクトではありません。", value=str(named))
        return root
    here = Path.cwd()
    for folder in (here, *here.parents):
        if project_files(folder):
            return folder
    raise Problem("INVALID_ARGUMENT", "プロジェクトが見つかりません。--project で指定してください。")


def read_bytes(path, file):
    try:
        return path.read_bytes()
    except OSError as exc:
        raise Problem("READ_FAILED", f"{file} を読み込めません。{exc.strerror}", file=file) from exc


def read_head(path, file):
    """レコードの手前までを読み、レコードを空にした内容を返す。正式な書式でなければ全体を返す。"""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - max(map(len, ENDS))))
            if not stream.read().endswith(ENDS):
                stream.seek(0)
                return stream.read()
            stream.seek(0)
            data = b""
            while chunk := stream.read(CHUNK):
                start = max(0, len(data) - len(MARK))
                data += chunk
                if (place := data.find(MARK, start)) >= 0:
                    head = data[:place] + MARK + b"]\n}\n"
                    try:
                        json_io.parse(head)
                    except (ValueError, RecursionError):
                        return data + stream.read()
                    return head
            return data
    except OSError as exc:
        raise Problem("READ_FAILED", f"{file} を読み込めません。{exc.strerror}", file=file) from exc


def revision(data):
    """ファイルの照合値。"""
    return "sha256:" + digest(data)


def encode_settings(data):
    """管理ファイルの内容。"""
    problems = []
    json_io.check("TableProject", data, "INVALID_VALUE", problems.append)
    if problems:
        raise Problems(problems)
    return encode(json_io.canonical("TableProject", data), ("export",))


class Project:
    def __init__(self, root, overlay=None):
        """overlay は、保存済みの内容の代わりに使う、ファイルの内容。削除されたものとみなすファイルは None とする。"""
        self.root = Path(root)
        self.overlay = overlay or {}
        files = project_files(self.root)
        if len(files) != 1:
            raise Problem("INVALID_DEFINITION", f"管理ファイル（*{SUFFIX}）を 1 つだけ置いてください。{len(files)} 個あります。")
        self.file, self.name = files[0].name, files[0].name.removesuffix(SUFFIX)
        self.warnings = []
        self.revisions = {}  # 全体を読んだファイルの照合値
        problems = []
        if not re.fullmatch(NAMES, self.name):
            problems.append(Problem("INVALID_DEFINITION", "プロジェクト名には、半角英数字、_、- だけを使えます。", file=self.file))
        raw = self._read(self.file)
        self.digest = digest(raw)
        self.data = data = json_io.load(raw, "TableProject", "INVALID_DEFINITION", self._place(problems, self.file))
        if not problems:
            self._check_groups(data, self._place(problems, self.file))
        if problems:
            raise Problems(problems)
        self.settings = json_io.filled("TableProject", data)
        self.check_folders(self.settings)
        self.catalog = self._open()

    def _read(self, file):
        data = self.overlay.get(file)
        return read_bytes(self.root / file, file) if data is None else data

    @staticmethod
    def _check_groups(data, report):
        seen = set()
        for group in (g["id"] for g in data.get("groups", ())):
            if not groups.valid(group):
                report(Problem("INVALID_DEFINITION", f"グループの id は、{TABLES}/ の中のフォルダ名にしてください。{group}", value=group))
            if group.lower() in seen:
                report(Problem("INVALID_DEFINITION", f"グループの id が重複しています。{group}", value=group))
            seen.add(group.lower())

    def check_folders(self, settings):
        folders = [os.path.normpath(settings["export"][k]).lower() for k in ("client", "server")]
        if folders[0] == folders[1]:
            raise Problem("INVALID_DEFINITION", "クライアントとサーバーのエクスポート先は、別のフォルダにしてください。", file=self.file)

    @staticmethod
    def _place(problems, file, **place):
        """見つかった問題に、ファイルとテーブルの名前を補って加える。"""
        def report(problem):
            problem.place = dict(file=file, **place) | problem.place
            problems.append(problem)
        return report

    def _files(self):
        """Tables/ 以下のテーブルのファイルを、名前の順に並べる。"""
        found, folders, warnings = [], [self.root / TABLES], []
        while folders:
            folder = folders.pop()
            try:
                items = list(folder.iterdir())
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                file = folder.relative_to(self.root).as_posix()
                raise Problem("READ_FAILED", f"{file} を読み込めません。{exc.strerror}", file=file) from exc
            for path in items:
                file = path.relative_to(self.root).as_posix()
                if path.name.startswith("."):
                    continue
                if is_link(path):
                    warnings.append(Problem("UNEXPECTED_FILE", "リンクは読み込みません。", file=file))
                elif path.is_dir():
                    folders.append(path)
                elif path.suffix == ".json":
                    found.append((path.stem, file, path))
                else:
                    warnings.append(Problem("UNEXPECTED_FILE", "テーブルではないファイルです。", file=file))
        # 何度呼んでも、同じ警告を重ねない
        self.warnings = sorted(warnings, key=lambda p: p.place["file"])
        if self.overlay:
            found = [item for item in found if item[1] not in self.overlay]
            found += [(Path(file).stem, file, self.root / file) for file, data in self.overlay.items() if data is not None and file != self.file]
        return sorted(found, key=lambda item: (item[0].lower(), item[1]))

    @staticmethod
    def _parse(raw, report):
        data = json_io.load(raw, "Table", "INVALID_DEFINITION", report)
        if data is not None and next(reversed(data)) != "rows":
            # 後ろに項目があると、定義だけを読むときに見落とす
            report(Problem("INVALID_DEFINITION", "rows は、最後の項目にしてください。"))
        return data

    def _open(self):
        heads, broken, seen = {}, {}, {}
        for name, file, path in self._files():
            problems = []
            report = self._place(problems, file, table=name)
            if not NAME.fullmatch(name):
                report(Problem("INVALID_DEFINITION", "テーブル名は、英字で始まる半角英数字と _ の 64 文字以内にしてください。"))
            if first := seen.get(name.lower()):
                report(Problem("INVALID_DEFINITION", f"テーブル名が {first} と重複しています。"))
            seen.setdefault(name.lower(), file)
            data = self._parse(self.overlay.get(file) or read_head(path, file), report)
            if problems:
                broken.setdefault(name, []).extend(problems)
            else:
                heads[name] = file, self.clean(data)
        return Catalog(heads, broken, groups.layout(self.data))

    @staticmethod
    def clean(data):
        """正式な書式の定義。定義を共有するテーブルに余分な項目があれば、検査で見つけられるように残す。"""
        extra = {k: v for k, v in data.items() if k != "rows"} if "definition" in data else {}
        head = extra | json_io.canonical("Table", data)
        del head["rows"]
        return head

    def load(self, *names):
        """レコードを読む。すでに読んだテーブルは読み直さない。"""
        # 多数の辞書を作る間は、効果のない循環参照の回収を止める
        collecting = gc.isenabled()
        gc.disable()
        try:
            for name in names:
                table = self.catalog.require(name)
                if table.rows is None:
                    self._load(table)
        finally:
            if collecting:
                gc.enable()

    def count(self, table):
        """有効なレコードの数。読み込んでいなければ、正式な書式のファイルを、解析せずに数える。"""
        if table.rows is not None:
            return sum(map(records.enabled, table.rows))
        raw = self._read(table.file)
        body = raw[raw.find(MARK) + len(MARK):] if MARK in raw and raw.endswith(ENDS) else b""
        # 正式な書式では、1 レコードを 1 行に書く。文字列の中の " は \" と書くため、項目の名前と取り違えない
        total = body.count(b"\n\t\t{")
        if total and body.count(b"\n") == total + 3:
            # 出力に含めない行の印は、必ず行の先頭に書く
            return total - body.count(b'\n\t\t{ "#')
        return sum(map(records.enabled, json_io.parse(raw).get("rows", ())))

    def raw_rows(self, table):
        """型を確かめられないテーブルの、書かれたままのレコード。"""
        problems, raw = [], self._read(table.file)
        data = self._parse(raw, self._place(problems, table.file, table=table.name))
        if problems:
            raise Problems(problems)
        self.revisions[table.file] = revision(raw)
        return data["rows"]

    def note(self, file):
        """レコードを読まないファイルの照合値を控える。"""
        self.revisions.setdefault(file, revision(self._read(file)))

    def _load(self, table):
        raw, problems = self._read(table.file), []
        report = self._place(problems, table.file, table=table.name)
        data = self._parse(raw, report)
        if not problems and self.clean(data) != table.data:
            raise Problem("EXTERNAL_MODIFICATION", "読み込んでいる間に、ほかの処理がファイルを変えました。", file=table.file, table=table.name)
        rows = records.read(table, data["rows"], report) if not problems else []
        if problems:
            raise Problems(problems)
        table.rows = rows
        self.revisions[table.file] = revision(raw)

    @staticmethod
    def revision_of(data):
        return revision(data)

    def revision(self, changes=None):
        """プロジェクト全体の照合値。changes は、これから書き込む内容。削除するファイルは None とする。"""
        changes = changes or {}
        files = {self.file, *(file for _, file, _ in self._files()), *changes} - {f for f, data in changes.items() if data is None}
        listing = "".join(f"{file}\0{revision(changes.get(file) or read_bytes(self.root / file, file))}\n" for file in sorted(files))
        return revision(listing.encode())
