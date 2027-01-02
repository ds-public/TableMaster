"""保存済みデータの取得と検査。結果は JSON にできる辞書で返す。"""

from ..core import groups, records, selection, validation
from ..core.forms import DUPLICATE, LABEL
from ..core.problem import Problem, Problems


def list_tables(project, warnings):
    catalog, result = project.catalog, []
    warnings += project.warnings
    for name in sorted({*catalog.tables, *catalog.broken}, key=str.lower):
        try:
            project.load(name)
        except Problems as exc:
            # 1 つのテーブルの誤りで、ほかのテーブルを調べられなくなることを防ぐ
            warnings += exc.items
            result.append(dict(id=name, broken=True))
            continue
        table = catalog.tables[name]
        result.append(dict(id=name, name=table.data.get("name"), memo=table.data.get("memo"), file=table.file, kind=table.kind, rowMode="single" if table.single else "multiple", target=table.target,
                           **counts(table), **({"obsolete": table.obsolete} if table.obsolete else {})))
        table.rows = None
    members = groups.tables(catalog)
    return dict(project=project.name, displayName=project.settings["displayName"], root=str(project.root), revision=project.revision(), tables=result,
                groups=[groups.info(catalog, group) | dict(tables=members.get(group, [])) for group in ("", *groups.known(catalog))])


def counts(table):
    return dict(rowCount=len(records.data(table.rows)), enabledCount=sum(map(records.enabled, table.rows)))


def info(project, name):
    project.load(name)
    catalog, table = project.catalog, project.catalog.tables[name]
    columns = [column.canonical() | dict(resolvedType=None if column.lost else column.type, outputs=list(table.outputs(column))) for column in table.columns]
    keys = [dict(name=k.name, primary=k.primary, unique=k.unique, columns=list(k.columns)) for k in table.keys]
    return dict(id=name, file=table.file, revision=project.revisions[table.file], kind=table.kind, **counts(table),
                definition={k: v for k, v in table.data.items() if k not in ("columns", "primaryKey", "secondaryKeys")},
                columns=columns, keys=keys, referencesTo=catalog.targets(table),
                referencedBy=list(dict.fromkeys(t.name for t, _ in catalog.referrers(name))))


def get(project, name, keys=None, rows=None, where=(), columns=None, limit=100, offset=0, resolve=False):
    table = project.catalog.require(name)
    chosen = table.columns
    if columns:
        if missing := [c for c in columns if c not in table.column]:
            raise Problem("UNKNOWN_COLUMN", f"{name} に {missing[0]} というカラムはありません。", table=name, value=missing[0])
        chosen = [table.column[c] for c in dict.fromkeys(columns)]
    tests = [selection.condition(table, text) for text in where]
    keys = keys and [selection.read_key(table, text) for text in keys]
    project.load(name)
    numbers = _numbers(table, keys, rows, tests)
    labels = {}
    if resolve:
        shown = [c for c in chosen if c.reference and "display" in c.reference]
        project.load(*dict.fromkeys(c.reference["table"] for c in shown))
        labels = {c.name: _labels(project.catalog, c) for c in shown}
    result = []
    for number in numbers[offset:offset + limit]:
        row = table.rows[number]
        if LABEL in row:
            result.append(dict(row=number + 1, label=row[LABEL]))
            continue
        item = dict(row=number + 1, enabled=records.enabled(row), **(dict(duplicate=True) if DUPLICATE in row else {}), values={c.name: row[c.name] for c in chosen if c.name in row})
        if resolve:
            values = {c.name: records.effective(c, row) for c in chosen}
            item["resolved"] = values
            item["display"] = {key: [table_.get(v) for v in values[key]] if isinstance(values[key], list) else table_.get(values[key])
                               for key, table_ in labels.items()}
        result.append(item)
    return dict(table=name, revision=project.revisions[table.file], total=len(table.rows), matched=len(numbers), offset=offset, rows=result)


def _numbers(table, keys, rows, tests):
    if keys:
        numbers = selection.by_keys(table, keys)
    else:
        numbers = selection.by_rows(table, rows) if rows else range(len(table.rows))
    return [n for n in numbers if not tests or LABEL not in table.rows[n] and all(test(table.rows[n]) for test in tests)]


def select(table, keys, rows, where):
    """文字で書かれた指定に合うレコードの、0 始まりの番号。レコードの読み込みが済んでいること。"""
    return _numbers(table, keys and [selection.read_key(table, text) for text in keys], rows,
                    [selection.condition(table, text) for text in where])


def _labels(catalog, column):
    """参照先のキーの値から、表示用の値を得る辞書。"""
    other = catalog.tables[column.reference["table"]]
    key, display = other.column[column.reference["column"]], other.column[column.reference["display"]]
    return {records.effective(key, row): records.effective(display, row) for row in reversed(other.rows) if DUPLICATE not in row}


def refs(project, name, key=None):
    """参照元の一覧。キーを指定すると、その値を使っているレコードも返す。"""
    catalog, table = project.catalog, project.catalog.require(name)
    places = list(catalog.referrers(name))
    if key is None:
        return dict(table=name, references=[dict(table=t.name, column=c.name, to=c.reference["column"]) for t, c in places])
    values = selection.read_key(table, key)
    project.load(name, *dict.fromkeys(t.name for t, _ in places))
    row = table.rows[selection.by_keys(table, [values])[0]]
    return dict(table=name, key=list(values), references=uses(catalog, table, row))


def uses(catalog, table, row):
    """レコードを参照しているレコード。参照元の読み込みが済んでいること。"""
    result = []
    for other, column in catalog.referrers(table.name):
        value = records.effective(table.column[column.reference["column"]], row)
        rows = []
        for number, item in enumerate(other.rows, 1):
            used = records.effective(column, item)
            if value is not None and (value in used if column.length else value == used):
                identity = records.identity(other, item)
                rows.append(dict(row=number, enabled=records.enabled(item)) | (dict(key=list(identity)) if identity else {}))
        if rows:
            result.append(dict(table=other.name, column=column.name, to=column.reference["column"], value=value, count=len(rows), rows=rows))
    return result


def texts(catalog, load):
    """ローカライズ対象の文字列の、（テーブル、行番号、キー、カラム、配列の番号、文字列）を並べる。

    出力に含めないものと、空欄と、長さ 0 の文字列は省く。load は、レコードを読み込んだテーブルを返す関数とする。
    """
    for name in sorted(catalog.tables, key=str.lower):
        table = catalog.tables[name]
        if not catalog.usable(name):
            continue
        columns = [c for c in table.columns if c.data.get("localize") and table.outputs(c)]
        for number, row in enumerate(load(name).rows if columns else (), 1):
            if records.enabled(row):
                key = records.identity(table, row) or ()
                for column in columns:
                    value = records.effective(column, row)
                    for index, text in enumerate(value) if column.length else ((None, value),):
                        if text:
                            yield name, number, key, column.name, index, text


def validate(project, name=None, export=False):
    """（エラー、警告、件数）を返す。"""
    catalog = project.catalog
    if name is None:
        names, findings = sorted({*catalog.tables, *catalog.broken}, key=str.lower), [(p, False) for p in project.warnings]
        findings += validation.check_scale(catalog)
    else:
        if name not in catalog.tables and name not in catalog.broken:
            catalog.require(name)
        names, findings = [name], []
    unread = set()
    for each in names:
        findings += [(problem, True) for problem in catalog.broken.get(each, ())]
        if each not in catalog.tables:
            continue
        table = catalog.tables[each]
        if name and table.source:
            findings += [(problem, True) for problem in table.source.problems]
        findings += validation.check_definition(catalog, table)
        if not catalog.usable(each):
            continue
        try:
            project.load(each)
        except Problems as exc:
            findings += [(problem, True) for problem in exc.items]
            continue
        for other in catalog.targets(table):
            try:
                project.load(other)
            except Problems:
                unread.add(each)
                if name:
                    findings.append((Problem("INVALID_DEFINITION", f"参照先の {other} を読めないため、レコードを検査できません。",
                                             table=each, value=other), True))
        if each not in unread:
            findings += validation.check_records(catalog, table)
    errors, warnings = validation.judge(findings, export)
    return errors, warnings, dict(target=name, basis="export" if export else "save", errorCount=len(errors), warningCount=len(warnings))
