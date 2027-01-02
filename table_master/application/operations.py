"""操作列。documents/03-CliSpecification.md 第 4 章に従う。"""

import copy

from ..adapters import json_io
from ..adapters.project import TABLES
from ..core import groups, records, selection, types
from ..core.forms import DISABLED, DUPLICATE, LABEL
from ..core.problem import Problem, Problems
from ..core.tables import CHECK_ITEMS, NAME, RESERVED, SHARED, TYPE



def wrong(text, **place):
    return Problem("INVALID_VALUE", text, **place)


def read(raw):
    """操作列の JSON を読む。"""
    problems = []
    data = json_io.load(raw, "Operations", "INVALID_VALUE", problems.append)
    if problems:
        raise Problems(problems)
    for number, item in enumerate(data["operations"]):
        if item["op"] not in OPERATIONS:
            raise wrong(f"{item['op']} という操作はありません。", operation=number, value=item["op"])
        json_io.check_part("Operations", item["op"], item, lambda p: problems.append(at(p, number)))
    if problems:
        raise Problems(problems)
    return data["operations"]


def at(problem, number):
    problem.place = dict(operation=number) | problem.place
    return problem


def apply(edit, items):
    for number, item in enumerate(items):
        try:
            run(edit, item)
        except Problems as exc:
            raise Problems([at(p, number) for p in exc.items]) from None
        except Problem as exc:
            raise at(exc, number) from None


def run(edit, item):
    OPERATIONS[item["op"]](edit, **{k: v for k, v in item.items() if k != "op"})


# ---- テーブル


def fresh(edit, name):
    """新しく使うテーブルの名前。"""
    if not NAME.fullmatch(name):
        raise wrong("テーブル名は、英字で始まる半角英数字と _ の 64 文字以内にしてください。", value=name)
    for each in (*edit.catalog.tables, *edit.catalog.broken):
        if each.lower() == name.lower():
            raise Problem("DUPLICATE_NAME", f"{each} というテーブルがすでにあります。", table=each)
    return name


def locate(edit, name, folder):
    """テーブルを置くファイル。大文字と小文字だけが違うフォルダがあれば、その名前に合わせる。"""
    folder = settle(edit, folder) if folder else ""
    return "/".join(filter(None, (TABLES, folder, f"{name}.json")))


def settle(edit, group):
    """グループの id を、大文字と小文字だけが違うフォルダがあれば、その名前に合わせる。新しい id なら、書き方を確かめる。"""
    known = {g.lower(): g for g in groups.known(edit.catalog)}
    for file in edit.files:
        while "/" in file:
            file = file.rpartition("/")[0]
            known.setdefault(file.removeprefix(TABLES).lstrip("/").lower(), file.removeprefix(TABLES).lstrip("/"))
    if group and group.lower() in known:
        return known[group.lower()]
    name = groups.leaf(group)
    if not groups.FOLDER.fullmatch(name) or name.partition(".")[0].lower() in RESERVED:
        raise wrong(f"グループの id は、フォルダに使える名前にしてください。{group}", value=group)
    return groups.join(settle(edit, groups.parent(group)), name) if "/" in group else name


def distinct(edit, table):
    """表示名が、ほかのテーブルと重ならないことを確かめる。表示名のないテーブルは、名前を表示名とみなす。"""
    title = edit.catalog.tables[table].title
    if other := next((t for t in edit.catalog.tables.values() if t.name != table and t.title == title), None):
        raise Problem("DUPLICATE_NAME", f"表示名「{title}」は、{other.name} が使っています。", table=table, value=title)


def folder_of(table):
    return groups.of(table.file)


def create_table(edit, table, data, folder=""):
    file = locate(edit, fresh(edit, table), folder)
    if data.get("kind") == TYPE:
        if "primaryKey" in data or "secondaryKeys" in data:
            raise settled(table)
        for column in data.get("columns", ()):
            unchecked(table, column)
    # 種類、版、レコードは省略できるようにする
    rows = data.get("rows", [])
    if not isinstance(rows, list):
        raise wrong("rows は、レコードの配列にしてください。", table=table)
    edit.create(table, file, edit.checked(table, dict(type="Table", formatVersion=1) | data), rows)
    if rows:
        editable(edit.catalog.tables[table])
    distinct(edit, table)


def duplicate_table(edit, table, to, definitionOnly=False, folder=None):
    source = edit.table(table)
    file = locate(edit, fresh(edit, to), folder_of(source) if folder is None else folder)
    data, rows = copy.deepcopy(source.data), [] if definitionOnly else copy.deepcopy(source.rows)
    for column in data.get("columns", ()):
        # 自分自身への参照は、複製した側でも自分自身への参照とする
        if column.get("reference", {}).get("table") == table:
            column["reference"]["table"] = to
    # 同じ表示名は使えないため、複製した側は、表示名のない状態で始める
    data.pop("name", None)
    edit.create(to, file, data, rows)
    distinct(edit, to)


def rename_table(edit, table, to):
    source = edit.known(table)
    if to.lower() == table.lower():
        raise wrong("大文字と小文字だけが違う名前には変えられません。" if to != table else "今の名前と同じです。", table=table, value=to)
    fresh(edit, to)
    heads = edit.linked(lambda r: r | dict(table=to) if r["table"] == table else None)
    heads = {n: (file, data | dict(definition=to) if data.get("definition") == table else data) for n, (file, data) in heads.items()}
    data = heads.pop(table)[1]
    edit.redefine(heads | {to: (locate(edit, to, folder_of(source)), data)}, renamed={table: to})
    if not data.get("name"):
        distinct(edit, to)


LATER = object()  # before を指定していないことを表す


def move_table(edit, table, folder, before=LATER):
    """グループを移すか、並び順を変える。before がなければ、移した先の、順番を決めていないテーブルと同じ扱いにする。"""
    source, order, before_groups = edit.known(table), edit.catalog.layout["tableOrder"], groups.listed(edit.catalog)
    file = locate(edit, table, folder)
    if file != source.file:
        edit.redefine(edit.heads() | {table: (file, source.data)})
        edit.keep_group(before_groups)
        order = [name for name in order if name != table]
    if before is not LATER:
        now = groups.tables(edit.catalog)[groups.of(file)]
        names = [name for name in now if name != table]
        if before is not None and before not in names:
            raise wrong(f"{before} は、移す先のグループにあるほかのテーブルではありません。", table=table, value=before)
        names.insert(len(names) if before is None else names.index(before), table)
        if names != now or file != source.file:
            order = [name for name in order if name not in names] + names
    edit.arrange_layout(tableOrder=order)


def delete_table(edit, table):
    before = groups.listed(edit.catalog)
    edit.remove(table)
    edit.keep_group(before)


# ---- グループ


def existing(edit, group):
    """今あるグループの id。大文字と小文字は区別しない。"""
    found = next((g for g in groups.known(edit.catalog) if g.lower() == group.lower()), None)
    if found is None:
        raise Problem("UNKNOWN_GROUP", f"{group} というグループはありません。" if group else f"{TABLES}/ の直下は、グループとして扱えません。", value=group)
    return found


def fresh_group(edit, group):
    """新しく使うグループの id。"""
    group = settle(edit, group)
    if group in groups.known(edit.catalog):
        raise Problem("DUPLICATE_NAME", f"{group} というグループがすでにあります。", value=group)
    return group


def distinct_group(edit, group):
    """表示名が、同じ場所にあるほかのグループと重ならないことを確かめる。"""
    title = groups.title(edit.catalog, group)
    if other := next((g for g in groups.known(edit.catalog) if g != group and groups.parent(g) == groups.parent(group) and groups.title(edit.catalog, g) == title), None):
        raise Problem("DUPLICATE_NAME", f"表示名「{title}」は、グループ {other} が使っています。", value=title)


def create_group(edit, group, name=None, memo=None):
    item = {k: v for k, v in dict(id=fresh_group(edit, group), name=name, memo=memo).items() if v}
    edit.arrange_layout(groups=[*groups.listed(edit.catalog), item])
    distinct_group(edit, item["id"])


def set_group(edit, group, values):
    group = existing(edit, group)
    old, title = groups.info(edit.catalog, group), groups.title(edit.catalog, group)
    if merged(old, values) != old:
        edit.arrange_layout(groups=[merged(g, values) if g["id"] == group else g for g in groups.listed(edit.catalog)])
        if groups.title(edit.catalog, group) != title:
            distinct_group(edit, group)


def rename_group(edit, group, to):
    """グループの id を変え、中のグループと、属するテーブルも移す。"""
    group = existing(edit, group)
    if to.lower() == group.lower():
        raise wrong("大文字と小文字だけが違う id には変えられません。" if to != group else "今の id と同じです。", value=to)
    if groups.under(to.lower(), group.lower()):
        raise wrong("グループを、そのグループ自身の中には移せません。", value=to)
    to, names = fresh_group(edit, to), groups.inside(edit.catalog, group)
    if bad := next((n for n in names if n not in edit.catalog.tables), None):
        raise Problem("INVALID_DEFINITION", f"{bad} の定義を読めないため、グループを移せません。", table=bad)
    moved = lambda each: to + each[len(group):] if groups.under(each, group) else each
    items = [g | dict(id=moved(g["id"])) for g in groups.listed(edit.catalog)]
    if names:
        tables = {n: edit.catalog.tables[n] for n in names}
        edit.redefine(edit.heads() | {n: (f"{TABLES}/{moved(folder_of(t))}/{n}.json", t.data) for n, t in tables.items()})
    arrange_groups(edit, items)
    if not groups.info(edit.catalog, to).get("name") or groups.parent(to) != groups.parent(group):
        distinct_group(edit, to)


def arrange_groups(edit, items):
    """グループの設定を、外側から内側の順に並べて入れ替える。"""
    found = {g["id"]: g for g in items}
    edit.arrange_layout(groups=[found.get(each, dict(id=each)) for each in groups.nest(found)])


def move_group(edit, group, before, parent=LATER):
    """グループの順番を変える。parent があれば、そのグループの中へ移す。"""
    group = existing(edit, group)
    before = None if before is None else existing(edit, before)
    if before == group:
        raise wrong("before には、ほかのグループを指定してください。", value=before)
    outer = groups.parent(group) if parent is LATER else existing(edit, parent) if parent else ""
    if before is not None and groups.parent(before) != outer:
        raise wrong(f"{before} は、移す先にあるほかのグループではありません。", value=before)
    if outer != groups.parent(group):
        to = groups.join(outer, groups.leaf(group))
        rename_group(edit, group, to)
        group = to
    now = groups.listed(edit.catalog)
    # 中のグループも、一緒に動かす
    items = [g for g in now if not groups.under(g["id"], group)]
    place = len(items) if before is None else [g["id"] for g in items].index(before)
    items[place:place] = [g for g in now if groups.under(g["id"], group)]
    if groups.nest(g["id"] for g in items) != [g["id"] for g in now]:
        arrange_groups(edit, items)


def delete_group(edit, group):
    """グループと、中のグループと、属するテーブルを消す。"""
    group = existing(edit, group)
    names, before = groups.inside(edit.catalog, group), groups.listed(edit.catalog)
    inner = sum(groups.under(g["id"], group) for g in before) - 1
    if names:
        also = f"、中の {inner} 個のグループ" if inner else ""
        edit.confirm(f"グループ「{groups.path(edit.catalog, group)}」と{also}、属する {len(names)} 個のテーブルを削除します。", value=group)
        edit.remove(*names)
    edit.arrange_layout(groups=[g for g in edit.catalog.layout["groups"] if not groups.under(g["id"], group)])
    edit.keep_group([g for g in before if not groups.under(g["id"], group)])


def merged(data, values):
    """変える項目だけを反映した複製。null の項目は消す。"""
    return {k: v for k, v in (data | values).items() if v is not None}


def set_table(edit, table, values):
    source = edit.known(table)
    data, values = dict(source.data), dict(values)
    # 列挙子かどうかは constants で決まるため、ほかの種類とは、どちらか一方だけを持つ
    shared = edit.catalog.tables.get(values.get("definition"))
    if values.get("constants") is not None or shared and shared.constants:
        values.setdefault("kind", None)
    elif values.get("kind") is not None:
        values.setdefault("constants", None)
    if "definition" in data and "definition" in values and values["definition"] is None and source.source:
        # 共有をやめたら、共有元の定義を複製して持つ
        data |= {k: copy.deepcopy(source.source.data[k]) for k in SHARED if k in source.source.data}
    elif values.get("definition") is not None:
        data = {k: v for k, v in data.items() if k not in SHARED}
    # 型だけの定義に変えても、キー、検査、レコードは残し、ほかの種類に戻したときに使えるようにする
    edit.define(table, merged(data, values))
    if edit.catalog.tables[table].title != source.title:
        distinct(edit, table)


# ---- カラムとキー


def owned(edit, table):
    """カラムとキーを変えるテーブル。"""
    found = edit.known(table)
    if "definition" in found.data:
        raise wrong(f"{table} は {found.data['definition']} の定義を共有しているため、カラムとキーを変えられません。共有元を変えてください。", table=table)
    return found


def settled(table, column=None):
    return wrong(f"{table} は、型だけを定義するテーブルです。キーと検査は設定できません。SetTable で kind を変えると、設定できます。",
                 table=table, **(dict(column=column) if column else {}))


def unchecked(table, column):
    """型だけを定義するテーブルのカラムに、検査の設定がないことを確かめる。"""
    if isinstance(column, dict) and any(column.get(key) is not None for key in CHECK_ITEMS):
        raise settled(table, column.get("name"))


def keyed(edit, table):
    """キーを変えるテーブル。"""
    found = owned(edit, table)
    if found.kind == TYPE:
        raise settled(table)
    return found


def column_place(table, name):
    for number, column in enumerate(table.data.get("columns", ())):
        if column["name"] == name:
            return number
    raise Problem("UNKNOWN_COLUMN", f"{table.name} に {name} というカラムはありません。", table=table.name, value=name)


def fresh_column(table, name, old=None):
    for column in table.columns:
        if column.name.lower() == str(name).lower() and column.name != old:
            raise Problem("DUPLICATE_NAME", f"{table.name} に {column.name} というカラムがすでにあります。", table=table.name, column=column.name)


def redefine_columns(edit, table, columns):
    edit.define(table.name, table.data | dict(columns=columns))


def reduce(edit, table, data):
    """参照先がなくなるかもしれない定義に入れ替える。"""
    edit.cut(edit.heads() | {table.name: (table.file, edit.checked(table.name, data))}, edit.family(table.name))


def add_column(edit, table, column, before=None):
    table = owned(edit, table)
    columns = list(table.data.get("columns", ()))
    fresh_column(table, column.get("name"))
    if table.kind == TYPE:
        unchecked(table.name, column)
    columns.insert(len(columns) if before is None else column_place(table, before), column)
    redefine_columns(edit, table, columns)


def set_column(edit, table, name, values):
    table = owned(edit, table)
    place = column_place(table, name)
    if "name" in values:
        raise wrong("カラムの名前は、RenameColumn で変えてください。", table=table.name, column=name)
    columns, values = list(table.data["columns"]), dict(values)
    # 型と参照先は、どちらか一方だけを持つ
    if values.get("reference") is not None:
        values.setdefault("type", None)
    elif values.get("type") is not None:
        values.setdefault("reference", None)
    if values.get("reference") is not None or values.get("type") is not None:
        # 型を選び直したので、不明ではなくなる
        values.setdefault("lostReference", None)
    elif "reference" in values and "reference" in columns[place]:
        values["type"] = table.columns[place].type
    old, columns[place] = columns[place], merged(columns[place], values)
    if table.kind == TYPE and any(old.get(key) != columns[place].get(key) for key in CHECK_ITEMS):
        raise settled(table.name, name)
    redefine_columns(edit, table, columns)


def rename_column(edit, table, name, to):
    table = owned(edit, table)
    column_place(table, name)
    if name == to:
        raise wrong("今の名前と同じです。", table=table.name, column=name)
    fresh_column(table, to, name)
    family, renamed = edit.family(table.name), lambda n: to if n == name else n

    def change(reference):
        if reference["table"] in family and name in (reference["column"], reference.get("display")):
            return reference | {k: renamed(reference[k]) for k in ("column", "display") if k in reference}
    heads = edit.linked(change)
    file, data = heads[table.name]
    data = dict(data, columns=[c | dict(name=renamed(c["name"])) for c in data["columns"]])
    if "constants" in data:
        data["constants"] = {k: renamed(v) for k, v in data["constants"].items()}
    if "primaryKey" in data:
        data["primaryKey"] = data["primaryKey"] | dict(columns=[*map(renamed, data["primaryKey"]["columns"])])
    if "secondaryKeys" in data:
        data["secondaryKeys"] = [k | dict(columns=[*map(renamed, k["columns"])]) for k in data["secondaryKeys"]]
    edit.redefine(heads | {table.name: (file, edit.checked(table.name, data))}, columns=(family, name, to))


def move_column(edit, table, name, before):
    table = owned(edit, table)
    columns = list(table.data.get("columns", ()))
    item = columns[column_place(table, name)]
    if before is not None:
        column_place(table, before)
    if before == name:
        return
    columns.remove(item)
    columns.insert(len(columns) if before is None else [c["name"] for c in columns].index(before), item)
    redefine_columns(edit, table, columns)


def delete_column(edit, table, name):
    table = owned(edit, table)
    place = column_place(table, name)
    edit.confirm(f"{table.name}.{name} を削除します。", table=table.name, column=name)
    reduce(edit, table, table.data | dict(columns=[c for n, c in enumerate(table.data["columns"]) if n != place]))


def set_primary_key(edit, table, key):
    table = keyed(edit, table)
    reduce(edit, table, merged(table.data, dict(primaryKey=key)))


def set_secondary_key(edit, table, name, key, to=None):
    table = keyed(edit, table)
    keys = list(table.data.get("secondaryKeys", ()))
    place = next((n for n, k in enumerate(keys) if k["name"] == name), None)
    if place is None and (key is None or to is not None):
        raise wrong(f"{table.name} に {name} というセカンダリーキーはありません。", table=table.name, value=name)
    if key is None:
        if to is not None:
            raise wrong("キーを消す場合は、to を指定できません。", table=table.name, value=name)
        del keys[place]
    else:
        new = name if to is None else to
        for number, other in enumerate(keys):
            if number != place and other["name"].lower() == new.lower():
                raise Problem("DUPLICATE_NAME", f"{table.name} に {other['name']} というキーがすでにあります。", table=table.name, value=new)
        keys[len(keys) if place is None else place:len(keys) if place is None else place + 1] = [dict(name=new) | key]
    reduce(edit, table, table.data | dict(secondaryKeys=keys))


# ---- レコード


def editable(table):
    """レコードを変えられる種類のテーブル。"""
    if table.kind == TYPE:
        raise wrong(f"{table.name} は、型だけを定義するテーブルです。レコードは変えられません。SetTable で kind を変えると、編集できます。", table=table.name)
    return table


def put_rows(edit, table, rows, mode="upsert", before=None, allowDuplicates=False):
    """allowDuplicates では、キーが重なるレコードも加え、直すまで無効として扱う。"""
    table = editable(edit.table(table))
    if allowDuplicates and mode != "insert":
        raise wrong("allowDuplicates は、insert だけで使えます。")
    if mode == "replace" and before is not None:
        raise wrong("replace では、before を指定できません。")
    problems = []
    items = records.read(table, rows, problems.append)
    if problems:
        raise Problems(problems)
    if table.single and any(LABEL in item for item in items):
        raise wrong(f"{table.name} は 1 行だけのテーブルのため、ラベルを加えられません。", table=table.name)
    # 書かれていない項目と、空欄にする項目を区別する
    updates = [{name: item.get(name) for name in table.column if name in raw}
               | ({DISABLED: item.get(DISABLED)} if DISABLED in raw else {}) for raw, item in zip(rows, items)]
    place = _position(table, before)
    key = table.primary if table.primary and table.primary.unique else None
    if mode == "upsert" and not key:
        raise wrong(f"{table.name} にはユニークなプライマリーキーがないため、upsert は使えません。insert か replace を使ってください。", table=table.name)
    found = {}
    if key:
        existing = {records.key_values(table, key, row): row for row in reversed(table.rows) if DUPLICATE not in row} if mode != "replace" else {}
        seen = {}
        for number, item in enumerate(items if not allowDuplicates else ()):
            if LABEL in item:
                continue
            values = records.key_values(table, key, item)
            if values is None:
                if mode == "upsert" and not (table.constants and key.columns == (table.constants["value"],)):
                    raise wrong(f"プライマリーキー {'、'.join(key.columns)} の値がありません。", table=table.name, row=number + 1)
                continue
            if values in seen:
                raise Problem("DUPLICATE_KEY", f"入力の {seen[values]} 件目と {number + 1} 件目のキーが同じです。",
                              table=table.name, row=number + 1, key=list(values))
            seen[values] = number + 1
            if values in existing:
                if mode == "insert":
                    raise Problem("DUPLICATE_KEY", f"キーが {'、'.join(map(str, values))} のレコードは、すでにあります。",
                                  table=table.name, row=number + 1, key=list(values))
                found[number] = existing[values]
    new = [item for number, item in enumerate(items) if number not in found]
    for item in new:
        edit.refuse(table, item)
    if mode == "replace":
        old = table.rows
        if old == items:
            return
        if count := len(records.data(old)):
            edit.confirm(f"{table.name} の既存の {count} 件を、{len(records.data(items))} 件に置き換えます。", table=table.name, value=count)
        edit.arrange_rows(table, [])
        edit.mark(table, *old)
        place = 0
    if new:
        edit.arrange_rows(table, table.rows[:place] + new + table.rows[place:])
    if new:
        edit.mark(table, *new)
        edit.number(table, new)
        if mode != "replace":
            edit.fresh.update((id(row), row) for row in new)
    edit.update(table, [(row, updates[number]) for number, row in found.items()])


def _position(table, before):
    """1 始まりの行番号を、差し込む位置に直す。"""
    if before is None:
        return len(table.rows)
    if not 1 <= before <= len(table.rows) + 1:
        raise wrong(f"{before} 行目はありません。{table.name} は {len(table.rows)} 行です。", table=table.name, value=before)
    return before - 1


def select(edit, table, keys, rows):
    """キーか行番号の配列で指定されたレコードの、0 始まりの番号。"""
    if (keys is None) == (rows is None):
        raise wrong("keys と rows のどちらか一方を指定してください。", table=table.name)
    if rows is not None:
        for number in rows:
            if number > len(table.rows):
                raise wrong(f"{number} 行目はありません。{table.name} は {len(table.rows)} 行です。", table=table.name, value=number)
        return [n - 1 for n in dict.fromkeys(rows)]
    return edit.find(table, [read_key(table, item) for item in keys])


def read_key(table, item):
    """キーの値の配列を検査し、組にする。"""
    key = table.primary
    if not key or not key.unique:
        raise wrong(f"{table.name} には、ユニークなプライマリーキーがありません。rows で指定してください。", table=table.name)
    if len(item) != len(key.columns):
        raise wrong(f"キーは、{'、'.join(key.columns)} の順の配列で指定してください。", table=table.name, value=item)
    try:
        return tuple(types.CHECKS[table.column[n].type](v) for n, v in zip(key.columns, item))
    except ValueError as exc:
        raise wrong(f"キーの値が型に合いません。{exc}。", table=table.name, value=item) from None


def set_cells(edit, table, values, keys=None, rows=None):
    table = editable(edit.table(table))
    assign(edit, table, select(edit, table, keys, rows), values)


def assign(edit, table, numbers, values):
    """選んだレコードの値を変える。values の名前には、配列の要素（name[0]）も使える。"""
    editable(table)
    whole, elements = {}, {}
    for label, value in values.items():
        name, index = selection.read_label(table, label)
        if index is None:
            whole[name] = value
        else:
            elements.setdefault(name, {})[index] = value
    if both := whole.keys() & elements.keys():
        raise wrong(f"{both.pop()} の全体と要素を、同時に指定することはできません。", table=table.name)
    updates, problems = [], []
    for number in numbers:
        row, new = table.rows[number], dict(whole)
        if LABEL in row:
            raise wrong(f"{number + 1} 行目はラベルです。値は書けません。文字は SetLabel で変えてください。", table=table.name, row=number + 1)
        for name, parts in elements.items():
            column = table.column[name]
            new[name] = [parts.get(i, v) for i, v in records.cells(column, row)]
        read = records.read(table, [new], problems.append)[0]
        for problem in problems:
            problem.place["row"] = number + 1
        if problems:
            raise Problems(problems)
        updates.append((row, {name: read.get(name) for name in new}))
    edit.update(table, updates)


def move_rows(edit, table, before, keys=None, rows=None):
    """選んだレコードを、今の順番のまま、before の行の前へ移す。"""
    table = editable(edit.table(table))
    numbers, place = set(select(edit, table, keys, rows)), _position(table, before)
    moved = [row for n, row in enumerate(table.rows) if n in numbers]
    head, tail = ([row for n, row in enumerate(table.rows) if n not in numbers and (n < place) == first] for first in (True, False))
    edit.arrange_rows(table, head + moved + tail)


def sort_rows(edit, table, by):
    """既定値を補った値で並べ替える。同じ値の順番は変えず、空欄は、昇順でも降順でも末尾に置く。

    ラベルがあれば、ラベルを動かさず、ラベルで区切った範囲ごとに並べ替える。
    """
    table = editable(edit.table(table))
    keys = []
    for item in by:
        column = table.column[(table.source or table).data["columns"][column_place(table.source or table, item["column"])]["name"]]
        if column.length:
            raise wrong("配列のカラムでは並べ替えられません。", table=table.name, column=column.name)
        keys.append((column, item.get("descending", False)))
    result = []
    for first, last in records.sections(table.rows):
        rows = table.rows[first:last]
        head, rows = [row for row in rows if LABEL in row], records.data(rows)
        for column, descending in reversed(keys):
            filled = [row for row in rows if records.effective(column, row) is not None]
            blank = [row for row in rows if records.effective(column, row) is None]
            filled.sort(key=lambda row: records.effective(column, row), reverse=descending)
            rows = filled + blank
        result += head + rows
    edit.arrange_rows(table, result)


def delete_rows(edit, table, keys=None, rows=None):
    table = editable(edit.table(table))
    edit.delete_rows(table, select(edit, table, keys, rows))


def switch_rows(edit, table, numbers, enabled):
    """ラベルの行は対象にしない。"""
    editable(table)
    edit.update(table, [(row, {DISABLED: None if enabled else True}) for row in records.data(table.rows[n] for n in numbers)])


def disable_rows(edit, table, keys=None, rows=None):
    table = editable(edit.table(table))
    switch_rows(edit, table, select(edit, table, keys, rows), False)


def enable_rows(edit, table, keys=None, rows=None):
    table = editable(edit.table(table))
    switch_rows(edit, table, select(edit, table, keys, rows), True)


def set_label(edit, table, rows, label):
    table = editable(edit.table(table))
    numbers = select(edit, table, None, rows)
    if other := [n for n in numbers if LABEL not in table.rows[n]]:
        raise wrong(f"{other[0] + 1} 行目はラベルではありません。ラベルは PutRows で加えてください。", table=table.name, row=other[0] + 1)
    problems = []
    items = records.read(table, [{LABEL: label}], problems.append)
    if problems:
        raise Problems(problems)
    edit.update(table, [(table.rows[n], items[0]) for n in numbers])


def change_key(edit, table, to, **options):
    table = editable(edit.table(table))
    old, new = read_key(table, options["from"]), read_key(table, to)
    number = edit.find(table, [old])[0]
    if old == new:
        return
    if any(records.key_values(table, table.primary, row) == new for row in table.rows):
        raise Problem("DUPLICATE_KEY", f"キーが {'、'.join(map(str, new))} のレコードは、すでにあります。", table=table.name, key=list(new))
    edit.update(table, [(table.rows[number], dict(zip(table.primary.columns, new)))])


OPERATIONS = dict(
    CreateTable=create_table, DuplicateTable=duplicate_table, RenameTable=rename_table, MoveTable=move_table, DeleteTable=delete_table,
    CreateGroup=create_group, SetGroup=set_group, RenameGroup=rename_group, MoveGroup=move_group, DeleteGroup=delete_group,
    SetTable=set_table, AddColumn=add_column, SetColumn=set_column, RenameColumn=rename_column, MoveColumn=move_column,
    DeleteColumn=delete_column, SetPrimaryKey=set_primary_key, SetSecondaryKey=set_secondary_key, PutRows=put_rows, SetCells=set_cells,
    MoveRows=move_rows, SortRows=sort_rows, DeleteRows=delete_rows, DisableRows=disable_rows, EnableRows=enable_rows, SetLabel=set_label, ChangeKey=change_key)
