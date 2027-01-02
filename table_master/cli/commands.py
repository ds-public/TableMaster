"""実装済みコマンドの定義。help と capabilities はこの一覧から作る。"""

import argparse
from dataclasses import dataclass
from functools import partial
from pathlib import Path
import sys
from typing import Callable

from .. import VERSION
from ..adapters import csv_io, json_io, work
from ..adapters.project import Project, find_project
from ..application import exporting, operations, queries, saving
from ..core import selection
from ..core.forms import LABEL
from ..core.problem import Problem, Problems

COMMON = {
    "--json": "結果を JSON 1 個で標準出力へ書く",
    "--pretty": "JSON を整形する（--json と併用）",
    "--strict": "警告をエラーとして扱う",
}


@dataclass(frozen=True)
class Command:
    summary: str
    run: Callable
    usage: str = ""
    examples: tuple = ()
    # argparse の add_argument に渡す (名前, 設定) の組。
    arguments: tuple = ()


def option(name, help, **config):
    return name, dict(help=help, **config)


def switch(name, help):
    return name, dict(help=help, action="store_true")


def natural(minimum):
    def read(text):
        if not (text.isascii() and text.isdigit() and len(text) < 10 and int(text) >= minimum):
            raise argparse.ArgumentTypeError(f"{minimum} 以上の整数を指定してください: {text}")
        return int(text)
    return read


def names(text):
    return [part.strip() for part in text.split(",")]


PROJECT = option("--project", "プロジェクトのフォルダ", metavar="PATH")
TABLE = ("target", dict(metavar="T"))


CONFIRM = switch("--confirm", "確認が必要な影響を承認する")
EXPECT = option("--expect-revision", "照合値が一致する場合だけ変更する", metavar="HASH")
DRY_RUN = switch("--dry-run", "検証と結果の計算だけを行い、書き込まない")
MESSAGE = option("--message", "保存履歴に付ける説明", default="", metavar="TEXT")
WRITING = (PROJECT, DRY_RUN, CONFIRM, EXPECT, MESSAGE)
TO = option("--to", "新しい名前", required=True, metavar="名前")
TOKEN = option("--id", "autosaves で表示される ID", required=True, metavar="ID")
INPUT = option("--input", "入力するファイル。- は標準入力", required=True, metavar="FILE")
KEYS = option("--key", "キーの値。複合キーは , で区切る。繰り返せる", action="append", metavar="値")
ROWS = option("--rows", "1 から始まる行番号", metavar="3,5-8")
WHERE = option("--where", "条件。繰り返すと、すべてを満たすものに絞る", action="append", default=[], metavar="条件")


def located(args):
    """対象のプロジェクトのフォルダ。AI の作業中なら、AI が動いていることを記録する。"""
    root = find_project(args.project)
    args.working = root if work.touch(root) else None
    return root


def reads(run):
    """保存済みデータを読むコマンド。読み終えるまで、ほかの処理による保存の反映を待たせる。"""
    def wrapped(args, warnings):
        root = located(args)
        with saving.reading(root):
            return run(Project(root), args, warnings)
    return wrapped


def read_input(name):
    """入力の内容。Windows のツールが付けることがある BOM は取り除く。"""
    try:
        data = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
    except OSError as exc:
        raise Problem("READ_FAILED", f"{name} を読み込めません。{exc.strerror}", file=name) from exc
    return data.removeprefix(b"\xef\xbb\xbf")


def read_json(name, kind, title):
    try:
        data = json_io.parse(read_input(name))
    except (ValueError, RecursionError) as exc:
        raise Problem("INVALID_JSON", f"JSON を読み取れません。{exc}", file=name) from None
    if not isinstance(data, kind):
        raise Problem("INVALID_VALUE", f"入力は、{title}で書いてください。", file=name)
    return data


def change(args, warnings, action, result=None):
    return saving.change(located(args), action, warnings, args.command_name, args.target, result, args.message, args.dry_run,
                         args.confirm, args.strict, args.expect_revision)


def create(args, warnings):
    data = read_json(args.input, dict, "テーブルのオブジェクト")
    return change(args, warnings, lambda edit: operations.create_table(edit, args.target, data, args.folder))


def put(args, warnings):
    kind = args.format or ("csv" if args.input.lower().endswith(".csv") else "json")
    data = read_input(args.input) if kind == "csv" else read_json(args.input, list, "レコードの配列")

    def action(edit):
        rows = csv_io.read(data, edit.table(args.target)) if kind == "csv" else data
        operations.put_rows(edit, args.target, rows, args.mode, allowDuplicates=args.allow_duplicates)
    return change(args, warnings, action)


def chosen(args, table):
    """書き込みの対象とするレコード。"""
    if args.key and args.rows:
        raise Problem("INVALID_ARGUMENT", "--key と --rows は、どちらか一方だけを指定してください。")
    if not (args.key or args.rows or args.where):
        raise Problem("INVALID_ARGUMENT", "--key、--rows、--where のどれかで、レコードを指定してください。")
    if args.rows and args.expect_revision is None:
        raise Problem("INVALID_ARGUMENT", "行番号で指定して書き込む場合は、--expect-revision も指定してください。")
    return queries.select(table, args.key, args.rows, args.where)


def set_values(args, warnings):
    def action(edit):
        table = edit.table(args.target)
        operations.assign(edit, table, chosen(args, table), selection.read_assignments(table, args.values))
    return change(args, warnings, action)


def on_rows(act):
    """選んだレコードに act を行うコマンド。"""
    def run(args, warnings):
        def action(edit):
            table = edit.table(args.target)
            act(edit, operations.editable(table), chosen(args, table))
        return change(args, warnings, action)
    return run


def label(args, warnings):
    """ラベルの行を加える。--rows があれば、そのラベルの文字を変える。"""
    if args.rows and args.before:
        raise Problem("INVALID_ARGUMENT", "--rows と --before は、どちらか一方だけを指定してください。")
    if (args.rows or args.before) and args.expect_revision is None:
        raise Problem("INVALID_ARGUMENT", "行番号で指定して書き込む場合は、--expect-revision も指定してください。")

    def action(edit):
        if args.rows:
            numbers = selection.by_rows(edit.table(args.target), args.rows)
            operations.set_label(edit, args.target, [n + 1 for n in numbers], args.text)
        else:
            operations.put_rows(edit, args.target, [{LABEL: args.text}], "insert", args.before)
    return change(args, warnings, action)


def duplicate(args, warnings):
    return change(args, warnings, lambda edit: operations.duplicate_table(edit, args.target, args.to, args.definition_only), args.to)


def rename(args, warnings):
    return change(args, warnings, lambda edit: operations.rename_table(edit, args.target, args.to), args.to)


def delete(args, warnings):
    return change(args, warnings, lambda edit: operations.delete_table(edit, args.target))


def change_key(args, warnings):
    def action(edit):
        table = edit.table(args.target)
        old, new = (list(selection.read_key(table, text)) for text in (args.old, args.new))
        operations.change_key(edit, args.target, new, **{"from": old})
    return change(args, warnings, action)


def export(args, warnings):
    if args.output and not args.export_target:
        raise Problem("INVALID_ARGUMENT", "--output は、--target と一緒に指定してください。")
    targets = (args.export_target,) if args.export_target else exporting.OUTPUTS
    return exporting.export(located(args), warnings, targets, args.output, args.strict)


def declare_work(args, warnings):
    """画面に、AI の作業の開始と終了を伝える。"""
    if (args.action == "begin") != (args.text is not None):
        raise Problem("INVALID_ARGUMENT", "作業の内容は、work begin のときだけ、必ず指定してください。")
    root = located(args)
    if args.action == "begin":
        work.begin(root, args.text)
    ended = dict(ended=work.end(root)) if args.action == "end" else {}
    return work.status(root) | ended


def apply(args, warnings):
    return saving.apply(located(args), read_input(args.input), warnings, message=args.message, dry_run=args.dry_run,
                        confirm=args.confirm, strict=args.strict, expected=args.expect_revision)


def step(undo, args, warnings):
    return saving.step(located(args), undo, args.dry_run, args.expect_revision)


def set_project(args, warnings):
    values = {key: value or None for key, value in (("displayName", args.display_name), ("description", args.description)) if value is not None}
    export = {key: value for key, value in (("client", args.client_output), ("server", args.server_output),
                                            ("compress", args.compress and args.compress == "on")) if value is not None}
    if not values and not export:
        raise Problem("INVALID_ARGUMENT", "変える項目を指定してください。")
    return saving.set_project(located(args), values | dict(export=export), warnings, args.message, args.dry_run,
                              args.strict, args.expect_revision)


def version(args, warnings):
    return dict(version=VERSION, formatVersions={kind: 1 for kind in json_io.KINDS})


def capabilities(args, warnings):
    return dict(version=VERSION, commands=sorted(COMMANDS), operations=sorted(operations.OPERATIONS))


def schema(args, warnings):
    if args.kind not in json_io.KINDS:
        raise Problem("INVALID_ARGUMENT", f"種別は {'、'.join(json_io.KINDS)} から選んでください。", value=args.kind)
    return dict(schema=json_io.schema(args.kind))


@reads
def get(project, args, warnings):
    if args.key and args.rows:
        raise Problem("INVALID_ARGUMENT", "--key と --rows は、どちらか一方だけを指定してください。")
    return queries.get(project, args.target, args.key, args.rows, args.where, args.columns, args.limit, args.offset, args.resolve)


@reads
def validate(project, args, warnings):
    errors, found, data = queries.validate(project, args.target, args.export)
    warnings += found
    if errors:
        raise Problems(errors, data)
    return data


def help_text(args, warnings):
    if args.topic is None:
        return dict(usage="tm.bat <コマンド> [対象] [オプション]",
                    commands={name: COMMANDS[name].summary for name in sorted(COMMANDS)}, options=dict(COMMON))
    if args.topic not in COMMANDS:
        raise Problem("INVALID_ARGUMENT", f"{args.topic} というコマンドはありません。", value=args.topic)
    command = COMMANDS[args.topic]
    options = {name: config["help"] for name, config in command.arguments if name.startswith("--")}
    return dict(usage=" ".join(filter(None, ("tm.bat", args.topic, command.usage, "[オプション]"))),
                summary=command.summary, options=options | COMMON,
                examples=[f"tm.bat {example}" for example in command.examples])


COMMANDS = {
    "version": Command("ツールと対応形式の版を表示する", version, examples=("version --json",)),
    "capabilities": Command("使用できるコマンドと操作の一覧を表示する", capabilities, examples=("capabilities --json",)),
    "help": Command("使い方を表示する", help_text, "[コマンド]", ("help version",), (("topic", dict(nargs="?")),)),
    "schema": Command("JSON Schema 本体を取得する", schema, "種別", ("schema Table --json --pretty",), (("kind", {}),)),
    "list": Command("テーブルの一覧を取得する", reads(lambda project, args, warnings: queries.list_tables(project, warnings)),
                    examples=("list --json",), arguments=(PROJECT,)),
    "info": Command("テーブルの定義と照合値を取得する", reads(lambda project, args, warnings: queries.info(project, args.target)),
                    "T", ("info Item --json",), (TABLE, PROJECT)),
    "get": Command("レコードを取得する", get, "T",
                   ("get Item --key 100101 --resolve --json", 'get Item --where "price_buy >= 100" --columns id,name --json',
                    "get Item --rows 1-20 --json"),
                   (TABLE, PROJECT, KEYS, ROWS, WHERE,
                    option("--columns", "取得するカラム", type=names, metavar="名前,名前"),
                    option("--limit", "最大の件数。既定は 100", type=natural(1), default=100, metavar="N"),
                    option("--offset", "先頭から省く件数", type=natural(0), default=0, metavar="N"),
                    switch("--resolve", "既定値を補った値と、参照先の表示用の値も返す"))),
    "refs": Command("参照元のカラムとレコードを取得する", reads(lambda project, args, warnings: queries.refs(project, args.target, args.key)),
                    "T", ("refs Item --json", "refs Item --key 100101 --json"),
                    (TABLE, PROJECT, option("--key", "調べるレコードのキーの値", metavar="値"))),
    "validate": Command("テーブルを検査する。省略すると全テーブルを対象とする", validate, "[T]",
                        ("validate --json", "validate Item --export --json"),
                        (("target", dict(nargs="?", metavar="T")), PROJECT,
                         switch("--export", "エクスポートできるかの基準で判定する"))),
    "create-project": Command("制作プロジェクトを作る", lambda args, warnings: saving.create_project(
                                  args.target, args.display_name, args.description, args.dry_run), "PATH",
                              ('create-project D:/Data/Sample --display-name 見本 --json',),
                              (("target", dict(metavar="PATH")), option("--display-name", "表示名。省略するとフォルダの名前", metavar="TEXT"),
                               option("--description", "説明", metavar="TEXT"), DRY_RUN)),
    "set-project": Command("プロジェクトの設定を変える", set_project, "", ("set-project --compress off --json",),
                           (PROJECT, option("--display-name", "表示名", metavar="TEXT"),
                            option("--description", '説明。"" で消す', metavar="TEXT"),
                            option("--client-output", "クライアント用のエクスポート先", metavar="PATH"),
                            option("--server-output", "サーバー用のエクスポート先", metavar="PATH"),
                            option("--compress", "圧縮するか", choices=("on", "off")), DRY_RUN, EXPECT, MESSAGE)),
    "create": Command("テーブルを作る", create, "T", ("create Item --input Item.json --json",),
                      (TABLE, INPUT, option("--folder", "Tables/ からの相対パス", default="", metavar="PATH"), *WRITING)),
    "put": Command("レコードをまとめて書く", put, "T",
                   ("put Item --input Rows.json --json", "put Item --input Rows.csv --json", "put Item --input - --mode replace --confirm --json"),
                   (TABLE, INPUT, option("--mode", "同じキーのレコードの扱い", choices=("upsert", "insert", "replace"), default="upsert"),
                    option("--format", "入力の形式。省略すると拡張子で決める", choices=("json", "csv")),
                    switch("--allow-duplicates", "キーが重なるレコードも加え、キーを直すまで無効として扱う。--mode insert で使う"), *WRITING)),
    "label": Command("区切りのラベルの行を加えるか、その文字を変える", label, "T 文字",
                     ("label Item 武器 --json", "label Item 武器 --before 12 --expect-revision sha256:... --json",
                      "label Item 防具 --rows 12 --expect-revision sha256:... --json"),
                     (TABLE, ("text", dict(metavar="文字")), option("--rows", "文字を変えるラベルの行番号。省略すると、新しく加える", metavar="3,5-8"),
                      option("--before", "加える位置の行番号。省略すると末尾", type=natural(1), metavar="N"), *WRITING)),
    "set": Command("指定したレコードの値を変える", set_values, "T [レコードの指定] 名前=値 ...",
                   ("set Item --key 100101 price_buy=20 name=上薬草 --json", 'set Item --where "category = 1" price_sell= --json',
                    "set Item --key 100102 material_ids[0]=100101 --json"),
                   (TABLE, ("values", dict(nargs="+", metavar="名前=値")), KEYS, ROWS, WHERE, *WRITING)),
    "duplicate": Command("テーブルを複製する", duplicate, "T", ("duplicate Item --to ItemCopy --json",),
                         (TABLE, TO, switch("--definition-only", "定義だけを複製し、レコードを含めない"), *WRITING)),
    "rename": Command("テーブル名と、その参照を変える", rename, "T", ("rename Item --to Goods --json",), (TABLE, TO, *WRITING)),
    "delete": Command("テーブルを消す。確認が必要", delete, "T", ("delete Item --confirm --json",), (TABLE, *WRITING)),
    "disable": Command("指定したレコードを無効にする", on_rows(partial(operations.switch_rows, enabled=False)), "T [レコードの指定]",
                       ("disable Item --key 100102 --json",), (TABLE, KEYS, ROWS, WHERE, *WRITING)),
    "enable": Command("指定したレコードを有効にする", on_rows(partial(operations.switch_rows, enabled=True)), "T [レコードの指定]",
                      ("enable Item --key 100102 --json",), (TABLE, KEYS, ROWS, WHERE, *WRITING)),
    "delete-rows": Command("指定したレコードを消す。確認が必要", on_rows(lambda edit, table, numbers: edit.delete_rows(table, numbers)),
                           "T [レコードの指定]", ("delete-rows Item --key 100102 --confirm --json",), (TABLE, KEYS, ROWS, WHERE, *WRITING)),
    "change-key": Command("プライマリーキーの値と、その参照元を変える", change_key, "T",
                          ("change-key Item --from 100101 --to 100201 --confirm --json",),
                          (TABLE, option("--from", "今のキーの値", required=True, metavar="値", dest="old"),
                           option("--to", "新しいキーの値", required=True, metavar="値", dest="new"), *WRITING)),
    "export": Command("バイナリと共通コードを出力する。検査のエラーがあれば、何も出力しない", export, "",
                      ("export --json", "export --target client --output D:/Game/Data --json"),
                      (PROJECT, option("--target", "出力先。省略すると両方", choices=exporting.OUTPUTS, dest="export_target"),
                       option("--output", "出力するフォルダ。--target と合わせて使う", metavar="PATH"))),
    "work": Command("AI の作業の開始と終了を画面に伝え、その間の画面の操作を止める", declare_work, "begin TEXT | end | status",
                    ('work begin "道具を追加" --json', "work end --json", "work status --json"),
                    (("action", dict(choices=("begin", "end", "status"))), ("text", dict(nargs="?", metavar="TEXT")), PROJECT)),
    "autosaves": Command("自動復旧用データの一覧を取得する", reads(lambda project, args, warnings: saving.list_autosaves(project.root, warnings)),
                         examples=("autosaves --json",), arguments=(PROJECT,)),
    "recover": Command("自動復旧用データを正式に保存する", lambda args, warnings: saving.recover(
                           located(args), args.id, warnings, args.message, args.dry_run, args.confirm, args.strict, args.expect_revision),
                       examples=("recover --id ID --json",), arguments=(TOKEN, *WRITING)),
    "discard-autosave": Command("自動復旧用データを破棄する", lambda args, warnings: saving.discard_autosave(located(args), args.id, args.dry_run),
                                examples=("discard-autosave --id ID --json",), arguments=(PROJECT, TOKEN, DRY_RUN)),
    "apply": Command("操作列を、1 つの保存単位として適用する", apply, "", ("apply --input Operations.json --json", "apply --input - --dry-run --json"),
                     (INPUT, *WRITING)),
    "undo": Command("保存履歴を 1 世代戻す", partial(step, True), examples=("undo --json",), arguments=(PROJECT, DRY_RUN, EXPECT)),
    "redo": Command("戻した保存を 1 世代やり直す", partial(step, False), examples=("redo --json",), arguments=(PROJECT, DRY_RUN, EXPECT)),
    "history": Command("保存履歴を新しい順に取得する", reads(lambda project, args, warnings: saving.list_history(project.root)),
                       examples=("history --json",), arguments=(PROJECT,)),
}
