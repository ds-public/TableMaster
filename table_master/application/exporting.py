"""エクスポート。バイナリと共通コードを、出力先ごとのフォルダに書く。"""

import contextlib
import os
from pathlib import Path
import uuid

from ..adapters.files import content, retry, write_synced
from ..adapters.locking import FOLDER, region
from ..adapters.project import TABLES, Project
from ..core import binary, records
from ..core.forms import inline
from ..core.problem import Problem, Problems
from ..core.tables import OUTPUTS, TYPE
from ..core.validation import TITLES
from . import queries, saving

FORMAT = Path(__file__).resolve().parents[1] / "schema" / "Format.md"
# Session.lock の中で、出力の書き込みに使うバイトの位置
LOCK = 5
MAXIMUM_INDEXES = 100


def select(table, target):
    """出力先に出力するものだけに絞ったテーブル。出力するカラムがなければ None。"""
    columns = [c for c in table.columns if target in table.outputs(c)]
    if not columns:
        return None
    rows = [row for row in table.rows if records.enabled(row)]
    place = {c.name: n for n, c in enumerate(columns)}
    result = binary.ExportTable(table.name, table.single, len(rows), [], [])
    for column in columns:
        if column.length:
            values = [records.effective(column, row) for row in rows]
        else:
            values = [row.get(column.name, column.default) for row in rows]
        result.columns.append(binary.ExportColumn(column.name, column.type, column.nullable, column.length, values))
    for key in table.keys:
        if target in table.key_outputs(key):
            result.keys.append(binary.ExportKey(key.name, key.unique, tuple(place[c] for c in key.columns)))
    binary.arrange(result)
    return result


def described(data):
    """表示名と説明。テーブルでは name が識別名を表すため、カラムと同じ名前の項目にそろえる。"""
    return {k: data[k] for k in ("displayName", "description", "obsolete") if data.get(k) is not None}


def schema(project, target, tables, digest):
    """その出力先に出力するものだけの、定義の説明。値を持たない型だけのテーブルは、本体のテーブルと分けて types に書く。"""
    result, shapes, names = [], [], {t.name for t in tables}
    for item in tables:
        table = project.catalog.tables[item.name]
        data = dict(name=item.name) | described(dict(displayName=table.data.get("name"), description=table.data.get("memo"), obsolete=table.obsolete)) | dict(kind=table.kind, rowMode="single" if item.single else "multiple")
        if table.source and table.source.name in names:
            data["definition"] = table.source.name
        data["columns"] = []
        for column in item.columns:
            source = table.column[column.name]
            entry = dict(name=column.name, type=column.type, nullable=column.nullable, length=column.length) | described(source.data)
            if source.data.get("localize"):
                entry["localize"] = True
            if source.reference:
                entry["reference"] = {k: source.reference[k] for k in ("table", "column")}
            data["columns"].append(entry)
        data["keys"] = [dict(name=k.name, primary=not k.name, unique=k.unique, columns=[item.columns[n].name for n in k.columns])
                        for k in item.keys if table.kind != TYPE]
        if table.constants:
            # 名前か値のカラムを出力しない場合は、内容が漏れないように、定数も含めない
            found = {c.name: c.values for c in item.columns}
            if table.constants["name"] in found and table.constants["value"] in found:
                data["constants"] = [dict(name=n, value=v) for n, v in zip(found[table.constants["name"]], found[table.constants["value"]])]
        (shapes if table.kind == TYPE else result).append(data)
    return dict(type="ExportSchema", formatVersion=1, project=project.name, target=target, binary=f"{project.name}.tmb",
                schemaHash=digest.hex(), tables=result, types=shapes)


def ends(count):
    """先頭、中央、末尾の番号。"""
    return sorted({0, count // 2, count - 1}) if count else []


def expected(tables, digest):
    """読み込むコードが正しいことを確かめるための値。"""
    result = []
    for table in tables:
        numbers = set(ends(table.count))
        for column in table.columns:
            compared = binary.comparable(binary.ExportColumn("", column.type, False, 0, binary.flat(column)))
            filled = [n for n, v in enumerate(compared) if v is not None]
            if filled:
                numbers |= {pick(filled, key=compared.__getitem__) // max(1, column.length) for pick in (min, max)}
            if len(filled) < len(compared):
                numbers.add(compared.index(None) // max(1, column.length))
        rows = [dict(index=n, values={c.name: _value(c, n) for c in table.columns}) for n in sorted(numbers)]
        lookups = []
        for key in table.keys:
            values, seen = list(zip(*(table.columns[n].values for n in key.columns))), []
            for number in ends(table.count):
                if values[number] not in seen:
                    seen.append(values[number])
                    found = [n for n, v in enumerate(values) if v == values[number]]
                    lookups.append(dict(key=key.name, values=list(values[number]), indexes=found[:MAXIMUM_INDEXES]))
        result.append(dict(name=table.name, rowCount=table.count, rows=rows, lookups=lookups))
    return dict(type="ExportExpected", formatVersion=1, schemaHash=digest.hex(), tables=result)


def _value(column, number):
    value = column.values[number]
    if column.type != "float" or value is None:
        return value
    return [None if v is None else binary.round_float(v) for v in value] if column.length else binary.round_float(value)


def text(value, depth=4):
    """上の階層だけを 1 行ずつに分けた JSON。"""
    def write(value, level):
        if level == depth or not value or not isinstance(value, (dict, list)):
            return inline(value)
        inner, items = "\t" * (level + 1), value.items() if isinstance(value, dict) else value
        parts = [f"{inline(k)}: {write(v, level + 1)}" for k, v in items] if isinstance(value, dict) else [write(v, level + 1) for v in items]
        left, right = "{}" if isinstance(value, dict) else "[]"
        return f"{left}\n{inner}" + f",\n{inner}".join(parts) + "\n" + "\t" * level + right
    return (write(value, 0) + "\n").encode()


def export(root, warnings, targets=OUTPUTS, output=None, strict=False):
    """すべての内容を作り終えてから、出力先のフォルダのファイルをまとめて置き換える。"""
    with saving.reading(root):
        project = Project(root)
        folders = _folders(project, targets, output)
        errors, found, data = queries.validate(project, None, True)
        warnings += found
        if errors:
            raise Problems(errors, data)
    files, results = {}, []
    for target in targets:
        tables = [t for name in sorted(project.catalog.tables, key=binary.text_order) if (t := select(project.catalog.tables[name], target))]
        if not tables:
            warnings.append(Problem("NOTHING_TO_EXPORT", f"{TITLES[target]}に出力するテーブルがないため、省きます。", value=target))
            continue
        # 型だけを定義するテーブルは、値を持たないため、Schema.json の types だけに含める
        filled = [t for t in tables if project.catalog.tables[t.name].kind != TYPE]
        digest, body = binary.definition_hash(filled), binary.build(filled)
        packed = binary.pack(body, digest, len(filled), project.settings["export"]["compress"])
        folder = folders[target]
        files |= {folder / f"{project.name}.tmb": packed, folder / "Schema.json": text(schema(project, target, tables, digest)),
                  folder / "Format.md": FORMAT.read_bytes(), folder / "Expected.json": text(expected(filled, digest))}
        results.append(dict(target=target, folder=str(folder), schemaHash=digest.hex(), tableCount=len(filled), typeCount=len(tables) - len(filled),
                            rowCount=sum(t.count for t in tables), size=len(packed), bodySize=len(body)))
    saving.check_strict(strict, warnings)
    with region(root, LOCK):
        written = _replace(files)
    return dict(committed=bool(written), targets=results, files=[str(path) for path in files], changedFiles=[str(path) for path in written])


def _folders(project, targets, output):
    """出力先のフォルダ。制作データと混ざる場所は使えない。"""
    known = {o: Path(os.path.abspath(project.root / project.settings["export"][o])) for o in OUTPUTS}
    result = {o: Path(os.path.abspath(output)) if output else known[o] for o in targets}
    for target, folder in result.items():
        for name in (TABLES, FOLDER):
            private = Path(os.path.abspath(project.root / name))
            if folder == private or private in folder.parents:
                raise Problem("INVALID_ARGUMENT", f"{name} の中には出力できません。{folder}", value=str(folder))
        for other in OUTPUTS:
            if other != target and folder == known[other]:
                raise Problem("INVALID_ARGUMENT", f"{TITLES[target]}用のデータを、{TITLES[other]}用のフォルダには出力できません。", value=str(folder))
    return result


def _replace(files):
    """内容の変わるファイルを、まとめて置き換える。途中で失敗したら元に戻す。"""
    old, ready, done = {}, {}, []
    path = None
    try:
        for path, data in files.items():
            old[path] = content(path)
            if old[path] == data:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            ready[path] = path.with_name(f".{uuid.uuid4().hex}.tmp")
            write_synced(ready[path], data)
        for path, temporary in ready.items():
            retry(lambda: os.replace(temporary, path))
            done.append(path)
        return done
    except BaseException as exc:
        for each in done:
            with contextlib.suppress(OSError):
                if old[each] is None:
                    each.unlink()
                else:
                    write_synced(each, old[each])
        if isinstance(exc, OSError):
            raise Problem("WRITE_FAILED", f"{path} を書き込めません。{exc.strerror}", file=str(path)) from exc
        raise
    finally:
        for temporary in ready.values():
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
