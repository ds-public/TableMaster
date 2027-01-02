"""テーブルの定義。定義の共有と参照をたどり、カラムの実際の型を決める。

documents/01-Specification.md 第 4～8 章に従う。ここで見つける問題は、すべて INVALID_DEFINITION とする。
"""

import re

from . import groups, types
from .problem import Problem, Problems

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
OUTPUTS = ("client", "server")
# テーブルの種類。ENUM は、constants があることで決まり、kind には書かない
ENUM, TYPE, READ_ONLY, READ_WRITE = "enum", "type", "readOnly", "readWrite"
# システム行の「検査」で設定する項目
CHECK_ITEMS = ("range", "maxLength", "default", "localize")
# Windows が、拡張子を付けても特別に扱う場合があるファイル名
RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}
# 定義を共有するテーブルに書けない項目
SHARED = ("rowMode", "constants", "columns", "primaryKey", "secondaryKeys")


def outputs(target):
    """出力先の設定から、実際に出力する先の組を得る。"""
    return dict(shared=OUTPUTS, none=()).get(target, (target,))


class Column:
    def __init__(self, data):
        self.data = data
        self.name = data["name"]
        self.reference = data.get("reference")
        # 失った参照先。これがある間は型を「不明」とし、値を変えられない。type は、残した値を読み書きするために使う
        self.lost = data.get("lostReference")
        self.length = data.get("length", 0)
        self.nullable = data.get("nullable", False)
        self.default = data.get("default")
        self.range = data.get("range")
        self.maximum_length = data.get("maxLength")
        self.type = None  # 参照をたどって決まった型。決まらなければ None

    def canonical(self):
        """数値の書き方を型に合わせた定義。"""
        data = dict(self.data)
        for key, value in (("range", self.range), ("default", self.default)):
            if key in data:
                data[key] = value
        return data


class Key:
    def __init__(self, data, primary):
        self.name = "" if primary else data["name"]
        self.primary = primary
        self.columns = tuple(data["columns"])
        self.unique = data.get("unique", primary)

    @property
    def title(self):
        return "プライマリーキー" if self.primary else f"セカンダリーキー {self.name}"


class Table:
    def __init__(self, name, file, data, source=None):
        self.name, self.file, self.data = name, file, data
        self.source = source  # 定義の共有元のテーブル
        base = source.data if source else data
        self.columns = source.columns if source else [Column(c) for c in base.get("columns", ())]
        self.column = {c.name: c for c in self.columns}
        self.keys = [Key(base["primaryKey"], True)] if "primaryKey" in base else []
        self.keys += [Key(k, False) for k in base.get("secondaryKeys", ())]
        self.single = base.get("rowMode") == "single"
        self.constants = base.get("constants")
        self.kind = ENUM if self.constants else data.get("kind", READ_ONLY)
        self.target = data.get("target", "shared")
        self.obsolete = data.get("obsolete")
        self.problems = []
        self.rows = None  # 読み込むまでは None

    @property
    def title(self):
        """画面に示す名前。"""
        return self.data.get("name") or self.name

    @property
    def primary(self):
        return self.keys[0] if self.keys and self.keys[0].primary else None

    def outputs(self, column=None):
        """テーブル、またはカラムの、実際の出力先。"""
        table = outputs(self.target)
        if column is None:
            return table
        return tuple(o for o in table if o in outputs(column.data.get("target", "shared")))

    def key_outputs(self, key):
        """キーを構成するカラムがそろう出力先。"""
        return tuple(o for o in self.outputs() if all(o in self.outputs(self.column[c]) for c in key.columns))

    def unique_alone(self, name):
        """1 つのカラムだけで、ユニークなキーになっているか。"""
        return any(k.unique and k.columns == (name,) for k in self.keys)

    def head(self):
        """レコードを除いた、正式な書式の定義。"""
        return self.data | ({} if self.source else dict(columns=[c.canonical() for c in self.columns]))


class Catalog:
    """全テーブルの定義。

    heads は、名前から（ファイル、Schema の検査と正式な書式への変換を済ませた定義）を得る辞書。
    broken は、定義を読めなかったテーブルの、名前から問題の一覧を得る辞書。
    layout は、グループと並び順の設定。
    """

    def __init__(self, heads, broken=(), layout=None):
        self.layout = layout or groups.layout({})
        self.broken = dict(broken)
        self.tables = {}
        for name, (file, data) in heads.items():
            source = heads.get(data.get("definition"))
            usable = source and "definition" not in source[1]
            if not usable:
                self.tables[name] = Table(name, file, data)
        for name, (file, data) in heads.items():
            if name not in self.tables:
                self.tables[name] = Table(name, file, data, self.tables[data["definition"]])
        self.tables = {name: self.tables[name] for name in heads}
        for table in self.tables.values():
            self._shape(table)
        for table in self.tables.values():
            for column in table.columns if not table.source else ():
                self._decide(table, column)
        for table in self.tables.values():
            if not table.source:
                for column in table.columns:
                    self._column(table, column)
                self._keys(table)
                self._constants(table)

    def usable(self, name):
        """定義に問題がないか。"""
        table = self.tables.get(name)
        return bool(table) and not (self.broken.get(name) or table.problems or table.source and table.source.problems)

    def require(self, name):
        """使えるテーブルを返す。"""
        problems = self.broken.get(name)
        if name in self.tables:
            table = self.tables[name]
            problems = [*(problems or ()), *table.problems, *(table.source.problems if table.source else ())]
            if not problems:
                return table
        if not problems:
            raise Problem("UNKNOWN_TABLE", f"{name} というテーブルはありません。", value=name)
        raise Problems(problems)

    def referrers(self, name):
        """参照元の（テーブル、カラム）を並べる。"""
        for table in self.tables.values():
            for column in table.columns:
                if column.reference and column.reference["table"] == name:
                    yield table, column

    def targets(self, table):
        """直接参照するテーブルの名前。"""
        return list(dict.fromkeys(c.reference["table"] for c in table.columns if c.reference))

    # ---- 定義の検査

    @staticmethod
    def _report(table, message, column=None):
        place = dict(column=column) if column else {}
        table.problems.append(Problem("INVALID_DEFINITION", message, file=table.file, table=table.name, **place))

    def _shape(self, table):
        data, report = table.data, lambda text, column=None: self._report(table, text, column)
        if table.constants and "kind" in data:
            report("定数（列挙子）のテーブルには、kind を書けません。")
        if "definition" in data:
            name = data["definition"]
            if extra := [key for key in SHARED if key in data]:
                report(f"定義を共有するテーブルには書けない項目です。{'、'.join(extra)}")
            if table.source:
                return
            if name not in self.tables:
                report(f"定義の共有元 {name} がありません。")
            elif name == table.name:
                report("自分自身の定義は共有できません。")
            else:
                report(f"共有元の {name} が、別のテーブルの定義を共有しています。")
            return
        if table.name.lower() in RESERVED:
            report(f"{table.name} は、Windows が特別に扱う名前のため、使えません。")
        if "columns" not in data:
            report("columns がありません。")
        for title, names in (("カラム", [c.name for c in table.columns]), ("キー", [k.name for k in table.keys if not k.primary])):
            seen = {}
            for name in names:
                if name.lower() in seen:
                    report(f"{title}の名前が重複しています。{seen[name.lower()]} と {name}")
                seen.setdefault(name.lower(), name)
        if table.single and table.keys:
            report("1 行だけのテーブルには、キーを設定できません。")

    def _decide(self, table, column, trail=()):
        """参照をたどって型を決める。"""
        if column.type or id(column) in trail:
            return column.type
        if not column.reference:
            column.type = column.data.get("type")
            return column.type
        other = self.tables.get(column.reference["table"])
        target = other and other.column.get(column.reference["column"])
        if target:
            column.type = self._decide(other, target, (*trail, id(column)))
        return column.type

    def _column(self, table, column):
        def report(text):
            self._report(table, f"{column.name}: {text}", column.name)
        data = column.data
        if ("type" in data) == bool(column.reference):
            report("type と reference のどちらか一方だけを書いてください。")
            return
        if column.lost and column.reference:
            report("reference と lostReference の両方は書けません。")
            return
        if column.reference and not self._reference(column, report):
            return
        kind, check = column.type, types.CHECKS[column.type]
        if column.range:
            if kind not in types.NUMBERS:
                report("値の範囲は、数値の型だけに設定できます。")
            elif column.range == [None, None]:
                report("値の範囲には、最小と最大の少なくとも一方が必要です。")
            else:
                try:
                    column.range = [None if v is None else check(v) for v in column.range]
                    if None not in column.range and column.range[0] > column.range[1]:
                        report("値の範囲の最小が、最大より大きくなっています。")
                except ValueError as exc:
                    report(f"値の範囲が型に合いません。{exc}。")
        for key, title in (("maxLength", "文字数の上限"), ("localize", "ローカライズ対象")):
            if data.get(key) and kind != "string":
                report(f"{title}は、string だけに設定できます。")
        if "default" in data:
            if column.nullable:
                report("null を許すカラムには、既定値を設定できません。")
            try:
                column.default = check(column.default)
            except ValueError as exc:
                report(f"既定値が型に合いません。{exc}。")
                return
            if text := beyond(column, column.default):
                report(f"既定値が検査の条件に合いません。{text}")

    def _reference(self, column, report):
        name, target, display = (column.reference.get(k) for k in ("table", "column", "display"))
        other = self.tables.get(name)
        if other is None:
            report(f"参照先のテーブル {name} {'の定義に誤りがあります' if name in self.broken else 'がありません'}。")
        elif other.kind == TYPE:
            report(f"参照先の {name} は、型だけを定義するテーブルです。値を持たないため、参照できません。")
        elif target not in other.column:
            report(f"参照先のカラム {name}.{target} がありません。")
        elif not other.unique_alone(target):
            report(f"参照先の {name}.{target} が、1 つのカラムだけのユニークなキーではありません。")
        elif column.type is None:
            report("参照をたどっても、型が決まりません。")
        else:
            if display is not None and display not in other.column:
                report(f"表示に使うカラム {name}.{display} がありません。")
            elif display is not None and other.column[display].length:
                report(f"表示に使うカラム {name}.{display} は、配列にできません。")
            return True
        return False

    def _keys(self, table):
        for key in table.keys:
            if len(set(key.columns)) != len(key.columns):
                self._report(table, f"{key.title}に、同じカラムが 2 回あります。")
            for name in key.columns:
                column = table.column.get(name)
                if column is None:
                    self._report(table, f"{key.title}のカラム {name} がありません。")
                elif column.nullable or column.length:
                    self._report(table, f"{key.title}に、null を許すカラムと配列は使えません。{name}", name)
                elif column.type and column.type not in types.KEY_TYPES:
                    self._report(table, f"{key.title}に、{column.type} は使えません。{name}", name)
                elif column.type in ("bool", "char") and len(key.columns) == 1:
                    self._report(table, f"{column.type} だけのキーは作れません。{name}", name)

    def _constants(self, table):
        if not table.constants:
            return
        for role, title, kinds in (("name", "名前", ("string",)), ("value", "値", tuple(types.INTEGERS))):
            name = table.constants[role]
            column = table.column.get(name)
            if column is None:
                self._report(table, f"定数の{title}のカラム {name} がありません。")
            elif column.type and (column.type not in kinds or column.nullable or column.length or not table.unique_alone(name)):
                need = "string" if role == "name" else "整数"
                self._report(table, f"定数の{title}のカラムは、null を許さない{need}で、1 つのカラムだけのユニークなキーにしてください。{name}", name)


def beyond(column, value):
    """値の範囲か文字数の上限を超えていれば、その説明を返す。"""
    if column.range:
        low, high = column.range
        if low is not None and value < low:
            return f"{low} 以上にしてください。"
        if high is not None and value > high:
            return f"{high} 以下にしてください。"
    if column.maximum_length is not None and len(value) > column.maximum_length:
        return f"{column.maximum_length} 文字以内にしてください。"
    return ""
