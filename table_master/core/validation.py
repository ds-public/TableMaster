"""検査。documents/01-Specification.md 第 9 章に従う。

問題は（診断、出力に関わるか）の組で返し、保存とエクスポートのどちらの基準で扱うかは judge で決める。
"""

from . import records, types
from .forms import DUPLICATE, LABEL
from .problem import Problem
from .tables import NAME, TYPE, beyond

# 保存もできない問題
ALWAYS = {"INVALID_DEFINITION", "INVALID_VALUE", "INVALID_JSON", "UNSUPPORTED_VERSION"}
# どちらの場合も警告に留める問題
NEVER = {"SECONDARY_KEY_OMITTED", "NEVER_EXPORTED", "OBSOLETE_REFERENCE", "LARGE_ULONG", "SCALE_EXCEEDED", "UNEXPECTED_FILE"}
MAXIMUM_TABLES, MAXIMUM_ROWS = 100, 10000
TITLES = dict(client="クライアント", server="サーバー")


def judge(findings, export=False):
    """エラーと警告に分ける。"""
    errors, warnings = [], []
    for problem, exported in findings:
        stop = problem.code in ALWAYS or export and exported and problem.code not in NEVER
        (errors if stop else warnings).append(problem)
    return errors, warnings


def check_scale(catalog):
    if (count := len(catalog.tables)) > MAXIMUM_TABLES:
        yield Problem("SCALE_EXCEEDED", f"テーブルが {count} 個あります。{MAXIMUM_TABLES} 個以下を想定しています。", value=count), False


def check_definition(catalog, table):
    """レコードがなくても分かる、定義の問題。"""
    return list(_check_definition(catalog, table))


def _check_definition(catalog, table):
    def found(code, text, column=None, exported=True):
        return Problem(code, text, table=table.name, **(dict(column=column) if column else {})), exported

    for problem in table.problems:
        yield problem, True
    if table.problems or table.source and table.source.problems:
        return
    names = lambda places: "、".join(TITLES[o] for o in places)
    for column in table.columns:
        places = table.outputs(column)
        if table.outputs() and not places and column.data.get("target") != "none":
            yield found("NEVER_EXPORTED", f"{column.name} は、テーブルとカラムの出力先が重ならないため、出力されません。", column.name)
        if column.lost:
            yield found("UNRESOLVED_TYPE", f"{column.name} の参照先 {column.lost['table']}.{column.lost['column']} がなくなり、型が不明です。型か参照先を選んでください。",
                        column.name, bool(places))
        if column.reference:
            other = catalog.tables[column.reference["table"]]
            target = other.column[column.reference["column"]]
            if missing := [o for o in places if o not in other.outputs(target)]:
                yield found("TARGET_MISMATCH", f"{column.name} の参照先 {other.name}.{target.name} が、{names(missing)}に出力されません。", column.name)
            if other.obsolete or target.data.get("obsolete"):
                yield found("OBSOLETE_REFERENCE", f"{column.name} が、非推奨の {other.name}.{target.name} を参照しています。", column.name)
        if column.type == "ulong" and column.default is not None and column.default > types.LONG_MAXIMUM:
            yield found("LARGE_ULONG", f"{column.name} の既定値が、long の最大値を超えています。", column.name)
    for key in table.keys:
        if missing := [o for o in table.outputs() if o not in table.key_outputs(key)]:
            if key.primary:
                yield found("KEY_NOT_EXPORTED", f"プライマリーキーの一部のカラムが、{names(missing)}に出力されません。")
            else:
                yield found("SECONDARY_KEY_OMITTED", f"{key.title}は、一部のカラムが出力されないため、{names(missing)}では省きます。")


def key_index(table, name):
    """ユニークなキーの値から、有効なレコードがあるかを得る辞書。"""
    column, result = table.column[name], {}
    rows = records.data(table.rows)
    values = [row.get(name) for row in rows]
    if None not in values and len(found := dict(zip(values, map(records.enabled, rows)))) == len(values):
        return found
    for row in rows:
        value = records.effective(column, row)
        if value is not None:
            result[value] = result.get(value, False) or records.enabled(row)
    return result


def sound(column, rows, index, exact):
    """カラム全体をまとめて見て、1 件ずつ調べなくても問題がないと分かれば True。大半を占める、正しいデータを速く済ませる。

    exact は、1 件ずつ調べなければ分からない条件があることを表す。
    """
    if exact:
        return False
    values = [row.get(column.name) for row in rows]
    if column.length:
        if None in values:
            return False
        values = [v for each in values for v in each]
    if None in values:
        if not column.nullable or column.default is not None:
            return False
        values = [v for v in values if v is not None]
    if not values:
        return True
    if column.range:
        low, high = column.range
        if low is not None and min(values) < low or high is not None and max(values) > high:
            return False
    if column.maximum_length is not None and max(map(len, values)) > column.maximum_length:
        return False
    return index is None or all(map(index.get, values))


def check_records(catalog, table, only=None):
    """レコードの問題を、行とカラムの順に並べて返す。自身と、直接参照するテーブルの読み込みが済んでいること。

    only に名前を挙げると、そのカラムだけを調べ、キーと件数は調べない。
    """
    found, common, exported_table = [], [], bool(table.outputs())
    active = [records.enabled(row) for row in table.rows]
    lines = [(number, row) for number, row in enumerate(table.rows) if LABEL not in row]
    rows = [row for _, row in lines]

    def add(code, text, number, exported, **place):
        key = records.identity(table, table.rows[number])
        if key:
            place["key"] = list(key)
        found.append((number, Problem(code, text, table=table.name, row=number + 1, **place), exported and active[number]))

    if only is None and len(rows) > MAXIMUM_ROWS:
        common.append((Problem("SCALE_EXCEEDED", f"レコードが {len(rows)} 件あります。{MAXIMUM_ROWS} 件以下を想定しています。",
                               table=table.name, value=len(rows)), False))
    if only is None and table.kind == TYPE:
        if lines:
            common.append((Problem("TYPE_WITH_ROWS", f"型だけを定義するテーブルに、{len(lines)} 行あります。行を削除するか、種類を変えてください。",
                                   table=table.name, value=len(lines)), exported_table))
    elif only is None and table.single and sum(active) != 1:
        common.append((Problem("SINGLE_ROW_COUNT", f"有効なレコードが {sum(active)} 件あります。1 件だけにしてください。",
                               table=table.name, value=sum(active)), exported_table))
    for column in table.columns:
        if only is not None and column.name not in only:
            continue
        name, exported = column.name, bool(table.outputs(column))
        limited = column.range is not None or column.maximum_length is not None
        constant = table.constants and table.constants["name"] == name
        large = column.type == "ulong"
        index = target = None
        if column.reference:
            target = f"{column.reference['table']} の {column.reference['column']}"
            index = key_index(catalog.tables[column.reference["table"]], column.reference["column"])
        if sound(column, rows, index, constant or large):
            continue
        filled = False  # 既定値を使う有効なレコードがあるか
        for number, row in lines:
            for element, value in records.cells(column, row):
                place = dict(column=name) if element is None else dict(column=name, index=element)
                label = name if element is None else f"{name}[{element}]"
                if value is None:
                    if column.default is not None:
                        filled = filled or active[number]
                    elif not column.nullable:
                        add("REQUIRED_VALUE", f"{label} が空欄です。", number, exported, **place)
                    continue
                if limited and (text := beyond(column, value)):
                    add("OUT_OF_RANGE", f"{label}: {text}", number, exported, **place, value=value)
                if large and value > types.LONG_MAXIMUM:
                    add("LARGE_ULONG", f"{label} が、long の最大値を超えています。", number, exported, **place, value=value)
                if constant and not NAME.fullmatch(value):
                    add("INVALID_CONSTANT", f"{label}: 定数の名前は、英字で始まる半角英数字と _ の 64 文字以内にしてください。",
                        number, exported_table, **place, value=value)
                if index is not None and not index.get(value):
                    reason = "は無効なレコードです" if value in index else "はありません"
                    add("BROKEN_REFERENCE", f"{target} に {value} {reason}。" if value not in index else f"{target} の {value} {reason}。",
                        number, exported, **place, value=value)
        if filled and index is not None and not index.get(column.default):
            common.append((Problem("BROKEN_REFERENCE", f"既定値の {column.default} は、{target} にないか、無効なレコードです。",
                                   table=table.name, column=name, value=column.default), exported))
    settled = {number for number, row in lines if DUPLICATE in row} if only is None else set()
    for key in table.keys:
        if not key.unique or only is not None:
            continue
        if len(key.columns) == 1:
            values = [row.get(key.columns[0]) for row in rows]
            if None not in values and len(set(values)) == len(values):
                continue
        seen, exported = {}, bool(table.key_outputs(key))
        # 先に、有効なレコードの値を調べ、重なっている印のあるレコードを、その写しとして扱う
        for number, row in sorted(lines, key=lambda item: DUPLICATE in item[1]):
            values = records.key_values(table, key, row)
            if values is None:
                continue
            first = seen.setdefault(values, number)
            if first != number and DUPLICATE in row:
                settled.discard(number)
                add("DUPLICATE_KEY", f"{key.title}の値 {'、'.join(map(str, values))} が、{first + 1} 行目と重複しています。直すまで、無効なレコードとして扱います。",
                    number, False, column=key.columns[0], value=list(values))
            elif first != number:
                add("DUPLICATE_KEY", f"{key.title}の値 {'、'.join(map(str, values))} が、{first + 1} 行目と重複しています。", number, exported,
                    column=key.columns[0], value=list(values))
                # 無効なレコードとの重複も、出力を止める
                found[-1] = (*found[-1][:2], exported)
    for number in settled:
        add("DUPLICATE_KEY", f"{DUPLICATE} の印が残っているため、無効なレコードとして扱います。このテーブルを次に変更すると、印を外します。", number, False)
    found.sort(key=lambda item: item[0])
    return common + [item[1:] for item in found]
