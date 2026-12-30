"""排他制御を含む、読み取りと保存の手順。documents/06-ProjectPersistence.md に従う。

手順のコピー元: TileMapMaster tile_map_master/application/saving.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
"""

from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid

from ..adapters import autosaves, handover, history, json_io, transactions, work
from ..adapters.files import content, digest, replace, safe
from ..adapters.locking import FOLDER, access, editing
from ..adapters.project import NAMES, SUFFIX, TABLES, Project, encode_settings, project_files, revision
from ..core import groups
from ..core.forms import encode
from ..core.problem import Problem, Problems
from . import operations
from .editing import Edit

STATE = f"{FOLDER}/State.json"


def _ignore(phase):
    """試験で中断させる位置を示すための呼び出し先。通常は何もしない。"""


@contextmanager
def reading(root):
    """制作データを読む間、保存の反映を待たせる。"""
    with access(root):
        if transactions.pending(root):
            raise Problem("RECOVERY_REQUIRED",
                          "前回の保存が途中で止まっています。書き込むコマンドを実行するか、GUI で開くと復旧します。")
        yield


@contextmanager
def writing(root, owner="CLI", checkpoint=_ignore):
    """編集権を取得し、中断された保存があれば先に復旧する。CLI は、画面に未保存の変更があれば答えを待つ。"""
    by_command = owner == "CLI"
    work.check(root, by_command)
    if by_command:
        handover.wait(root)
    with editing(root, owner):
        # 編集権を取るまでの間に、作業の開始か強制解除があったかもしれない
        work.check(root, by_command)
        _recover(root, checkpoint)
        yield


def _recover(root, checkpoint=_ignore):
    if transactions.leftover(root):
        with access(root, write=True):
            transactions.recover(root, checkpoint)


def reclaim(root, current, state):
    """画面が AI から操作を取り戻す。AI が書き込み中なら SESSION_LOCKED。state は、作業状態を変える場合の値。"""
    with editing(root, "GUI"):
        _recover(root)
        if state:
            work.answer(root, current, state)


def _serial(root):
    try:
        value = json.loads(content(root / STATE) or b"{}").get("serial", 0)
        return value if type(value) is int else 0
    except (ValueError, AttributeError):
        return 0


def _commit(root, hashes, changes, extra, checkpoint, **options):
    """制作ファイルの変更と、管理用のファイル extra を、1 つの保存単位として書き込む。

    hashes は、読み込んだ、または変更するファイルの、あるべき内容のハッシュ。ファイルがなければ None。
    """
    def verify():
        for file, value in hashes.items():
            data = content(safe(root, file))
            if (None if data is None else digest(data)) != value:
                raise Problem("EXTERNAL_MODIFICATION", f"{file} が読み込み後に変更されたため、保存を中止しました。", file=file)

    state = {STATE: encode(dict(type="ProjectState", formatVersion=1, serial=_serial(root) + 1))}
    before = _declared(root)
    with access(root, write=True):
        transactions.save(root, changes | extra | state, verify, checkpoint, **options)
    _tidy(root, before, _declared(root), [file for file, data in changes.items() if data is None])
    history.clean(root)


def _declared(root):
    """管理ファイルに書かれたグループの id。"""
    try:
        return {g["id"] for g in json.loads(content(root / project_files(root)[0].name))["groups"] if groups.valid(g["id"])}
    except (KeyError, IndexError, TypeError, ValueError):
        return set()


def _tidy(root, before, after, deleted):
    """グループとフォルダを揃える。グループのフォルダを作り、消したグループと、空になったフォルダを消す。

    フォルダがなくても、次に保存するときに作られるため、失敗しても問題にしない。
    """
    def parents(ids):
        return {"/".join(parts[:n]) for parts in (group.split("/") for group in ids if group) for n in range(1, len(parts) + 1)}
    for group in after:
        with suppress(OSError, Problem):
            safe(root, f"{TABLES}/{group}").mkdir(parents=True, exist_ok=True)
    left = parents(before | {groups.of(file) for file in deleted if file.startswith(f"{TABLES}/")}) - parents(after)
    for group in sorted(left, key=len, reverse=True):
        with suppress(OSError, Problem):
            # 中に何か残っているフォルダは、消せずに残る
            safe(root, f"{TABLES}/{group}").rmdir()


def store(project, changes, command, message, warnings, strict=False, owner="CLI", checkpoint=_ignore):
    """変更を保存し、保存履歴に加える。編集権を取得してから呼ぶ。"""
    root, token = project.root, uuid.uuid4().hex
    hashes = {file: value.removeprefix("sha256:") for file, value in project.revisions.items()}
    hashes |= {file: None for file in changes if file not in hashes and file != project.file}
    hashes[project.file] = project.digest
    size = sum(len(data) for data in changes.values() if data is not None)
    size += sum(path.stat().st_size for file in changes if (path := safe(root, file)).is_file())
    extra, kept = history.add(root, dict(
        id=token, createdAt=datetime.now(timezone.utc).isoformat(timespec="milliseconds"), owner=owner,
        command=command, message=message, size=size, fileCount=len(changes)))
    if not kept:
        warnings.append(Problem("HISTORY_NOT_KEPT", "変更量が保存履歴の容量を超えるため、この保存は元に戻せません。"
                                "以前の履歴も破棄します。", value=dict(size=size, limit=history.capacity())))
        check_strict(strict, warnings)
    _commit(root, hashes, changes, extra, checkpoint, **(dict(token=token, archive=f"{history.FOLDER}/{token}") if kept else {}))


def check_strict(strict, warnings):
    if strict and warnings:
        raise Problem("STRICT_WARNING", "警告があるため中止しました。")


def _result(committed, existing, changes, value, rows=0):
    """変更コマンドに共通の結果。existing は、変更前からあるファイル。"""
    written = {file for file, data in changes.items() if data is not None}
    return dict(committed=committed, changed=bool(changes), revision=value, createdFiles=sorted(written - existing),
                modifiedFiles=sorted(written & existing), deletedFiles=sorted(changes.keys() - written), changedRows=rows)


def _expect(expected, actual):
    if expected is not None and expected != actual:
        raise Problem("EXTERNAL_MODIFICATION", "照合値が一致しません。最新の内容を取得してからやり直してください。",
                      value=dict(expected=expected, actual=actual))


def change(root, action, warnings, command, table=None, result=None, message="", dry_run=False, confirm=False, strict=False,
           expected=None, checkpoint=_ignore):
    """action で編集した結果を検査し、1 つの保存単位として保存する。

    table は、照合値の対象とするテーブルの名前、result は、変更後の照合値を返すテーブルの名前とする。
    どちらも None なら、プロジェクト全体とする。table を消した場合、変更後の照合値は None になる。
    """
    with reading(root) if dry_run else writing(root, checkpoint=checkpoint):
        project = Project(root)
        if expected is not None:
            if table in project.catalog.tables:
                project.load(table)
            _expect(expected, project.revisions.get(project.catalog.tables[table].file) if table in project.catalog.tables
                    else project.revision() if table is None else None)
        edit = Edit(project)
        action(edit)
        warnings += edit.finish()
        if dry_run:
            warnings += edit.needed
        elif edit.needed and not confirm:
            raise Problems(edit.needed)
        check_strict(strict, warnings)
        changes = edit.changes()
        if table:
            found = project.catalog.tables.get(result or table)
            value = found and (revision(changes[found.file]) if found.file in changes else project.revisions.get(found.file))
        else:
            value = project.revision(changes)
        data = _result(bool(changes) and not dry_run, edit.files | {project.file}, changes, value, edit.changed_rows() if changes else 0)
        if changes and not dry_run:
            store(project, changes, command, message, warnings, strict, checkpoint=checkpoint)
        return data


def apply(root, raw, warnings, **options):
    """操作列を適用し、全体を 1 つの保存単位として保存する。"""
    items = operations.read(raw)
    return change(root, lambda edit: operations.apply(edit, items), warnings, "apply", **options)


def create_project(path, display_name=None, description=None, dry_run=False):
    root = Path(path).resolve()
    if not re.fullmatch(NAMES, root.name):
        raise Problem("INVALID_ARGUMENT", f"プロジェクトのフォルダの名前には、半角英数字、_、- だけを使えます。{root.name}", value=str(path))
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise Problem("INVALID_ARGUMENT", f"{path} は空のフォルダではありません。", value=str(path))
    file = root.name + SUFFIX
    data = dict(type="TableProject", formatVersion=1, displayName=display_name or root.name)
    data |= dict(description=description) if description else {}
    raw = encode_settings(data)
    if not dry_run:
        try:
            (root / FOLDER).mkdir(parents=True)
            (root / FOLDER / ".gitignore").write_bytes(b"*\n")
            (root / TABLES).mkdir()
            # 管理ファイルがあるフォルダをプロジェクトとみなすので、最後に書く。
            replace(root / file, raw)
        except OSError as exc:
            raise Problem("WRITE_FAILED", f"{path} にプロジェクトを作成できません。{exc.strerror}") from exc
    return dict(committed=not dry_run, changed=True, project=str(root), createdFiles=[file])


def set_project(root, values, warnings, message="", dry_run=False, strict=False, expected=None, owner="CLI"):
    """プロジェクトの設定を変える。values は変える項目だけとし、None は項目を消す。"""
    with reading(root) if dry_run else writing(root, owner):
        project = Project(root)
        _expect(expected, project.revision())
        data = {k: v for k, v in (project.data | values | dict(export=project.data.get("export", {}) | values.get("export", {}))).items()
                if v is not None}
        project.check_folders(json_io.filled("TableProject", data))
        raw = encode_settings(data)
        same = json_io.canonical("TableProject", data) == json_io.canonical("TableProject", project.data)
        changes = {} if same else {project.file: raw}
        result = _result(bool(changes) and not dry_run, {project.file}, changes, project.revision(changes))
        if changes and not dry_run:
            store(project, changes, "set-project", message, warnings, strict, owner)
        return result


def step(root, undo, dry_run=False, expected=None, checkpoint=_ignore, owner="CLI"):
    """保存履歴を 1 世代戻す、またはやり直す。"""
    with reading(root) if dry_run else writing(root, owner, checkpoint):
        if expected is not None:
            _expect(expected, Project(root).revision())
        book = history.read(root)
        number = book["position"] - 1 if undo else book["position"]
        if not 0 <= number < len(book["generations"]):
            raise Problem("NO_HISTORY", f"{'元に戻せる' if undo else 'やり直せる'}保存はありません。")
        item = book["generations"][number]
        files = history.step(root, item["id"], undo)
        for file, (value, _) in files.items():
            data = content(safe(root, file))
            if (None if data is None else digest(data)) != value:
                raise Problem("EXTERNAL_MODIFICATION", f"{file} が保存の後に変更されているため、中止しました。", file=file)
        changes = {file: data for file, (_, data) in files.items()}
        result = _result(not dry_run, {file for file, (value, _) in files.items() if value}, changes, None)
        del result["changedRows"]
        if not dry_run:
            book["position"] = number if undo else number + 1
            _commit(root, {file: value for file, (value, _) in files.items()}, changes, {history.INDEX: history.write(book)}, checkpoint)
            result["revision"] = Project(root).revision()
        return result | dict(generation={k: item[k] for k in ("createdAt", "command", "message")},
                             undoCount=number if undo else number + 1)


def list_history(root):
    book = history.read(root)
    items, position = book["generations"], book["position"]
    return dict(undoCount=position, redoCount=len(items) - position, generations=[
        {k: item[k] for k in ("createdAt", "owner", "command", "message", "fileCount", "size")} | dict(applied=number < position)
        for number, item in reversed(list(enumerate(items)))])


# ---- 自動復旧


def list_autosaves(root, warnings):
    current = Project(root).revision()
    items = [{k: v for k, v in item.items() if k != "baseRevision"} | dict(baseChanged=item["baseRevision"] != current)
             for item in autosaves.listing(root, warnings.append)]
    return dict(count=len(items), autosaves=items)


def merge(saved, files, warnings):
    """保存済みの内容に files を重ねて検査した、編集の状態。saved は変えない。"""
    root = saved.root
    for file, data in files.items():
        safe(root, file)
        if not re.fullmatch(rf"{TABLES}/.+\.json", file) and (file != saved.file or data is None):
            raise Problem("READ_FAILED", f"自動復旧用データに、対象ではないファイルがあります。{file}", file=file)
    edit = Edit(Project(root, files))
    # 退避した内容も、保存の前に通常の読み込みと同じ検査をする
    if broken := [p for problems in edit.catalog.broken.values() for p in problems if p.place["file"] in files]:
        raise Problems(broken)
    edit.touched = {name: {} for name, table in edit.catalog.tables.items() if table.file in files}
    edit.usable |= {name for name in saved.catalog.tables if saved.catalog.usable(name) and name in edit.catalog.tables}
    warnings += edit.finish()
    return edit


def differences(saved, files):
    """（保存済みの内容と違うファイル、保存済みのファイルの名前）。"""
    changes, existing = {}, set()
    for file, data in files.items():
        old = content(safe(saved.root, file))
        if old is not None:
            existing.add(file)
            saved.note(file)
        if old != data:
            changes[file] = data
    return changes, existing


def recover(root, token, warnings, message="", dry_run=False, confirm=False, strict=False, expected=None, checkpoint=_ignore):
    """自動復旧用データを正式に保存し、退避をすべて片付ける。"""
    with reading(root) if dry_run else writing(root, checkpoint=checkpoint):
        saved = Project(root)
        current = saved.revision()
        _expect(expected, current)
        record, files = autosaves.read(root, token)
        merge(saved, files, warnings)
        if record["baseRevision"] != current:
            problem = Problem("CONFIRMATION_REQUIRED", "退避した後に保存された変更のうち、同じファイルのものは失われます。")
            if not dry_run and not confirm:
                raise problem
            if dry_run:
                warnings.append(problem)
        check_strict(strict, warnings)
        changes, existing = differences(saved, files)
        result = _result(bool(changes) and not dry_run, existing, changes, saved.revision(changes))
        del result["changedRows"]
        if not dry_run:
            if changes:
                store(saved, changes, "recover", message, warnings, strict, checkpoint=checkpoint)
            autosaves.clear(root)
        return result


def discard_autosave(root, token, dry_run=False, owner="CLI"):
    with reading(root) if dry_run else writing(root, owner):
        autosaves.read(root, token, False) if dry_run else autosaves.discard(root, token)
    return dict(committed=not dry_run, id=token)
