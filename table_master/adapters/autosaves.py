"""自動復旧用データ。1 世代を 1 個の ZIP にまとめ、Autosave/{識別子}.zip に置く。

コピー元: TileMapMaster tile_map_master/adapters/autosaves.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: プロジェクト全体を単位とし、未保存の変更があるファイルだけを入れる。

ZIP には、変更したファイルの内容を Files/ に、退避日時、元の照合値、ファイルの一覧を Autosave.json に入れる。
"""

from datetime import datetime, timezone
from io import BytesIO
import json
import re
import uuid
import zipfile

from ..core.forms import encode
from ..core.problem import Problem
from .files import replace, retry, safe
from .locking import FOLDER as PRIVATE

FOLDER = f"{PRIVATE}/Autosave"
RECORD = "Autosave.json"
KEEP = 3


def path_of(token):
    return f"{FOLDER}/{token}.zip"


def _open(root, token):
    if not re.fullmatch("[0-9a-f]{32}", token):
        raise Problem("INVALID_ARGUMENT", f"--id には autosaves で表示される ID を指定してください。{token}", value=token)
    path = safe(root, path_of(token))
    if not path.is_file():
        raise Problem("UNKNOWN_AUTOSAVE", f"自動復旧用データ {token} はありません。", value=token)
    return path


def read(root, token, contents=True):
    """退避の記録と、ファイルの内容。削除したファイルの内容は None とする。"""
    path = _open(root, token)
    try:
        with zipfile.ZipFile(path) as archive:
            record = json.loads(archive.read(RECORD))
            if record["type"] != "Autosave" or record["formatVersion"] != 1:
                raise ValueError("対応していない形式です")
            result = dict(id=token, createdAt=str(record["createdAt"]), baseRevision=str(record["baseRevision"]),
                          files=[str(f) for f in record["files"]], deletedFiles=[str(f) for f in record["deletedFiles"]])
            files = {f: archive.read(f"Files/{f}") for f in result["files"]} | dict.fromkeys(result["deletedFiles"]) if contents else None
            return result, files
    except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
        raise Problem("READ_FAILED", f"自動復旧用データ {token} を読み込めません。{exc}", file=path_of(token)) from exc


def _paths(root):
    parent = safe(root, FOLDER)
    return list(parent.glob("*.zip")) if parent.is_dir() else []


def listing(root, warn=lambda problem: None):
    """記録を新しい順に返す。読めないものは warn に渡す。"""
    result = []
    for path in _paths(root):
        try:
            result.append(read(root, path.stem, False)[0])
        except Problem as exc:
            warn(exc)
    return sorted(result, key=lambda item: item["createdAt"], reverse=True)


def write(root, files, base_revision):
    """新しい世代を加え、古い世代を除く。編集権を取得してから呼ぶ。files の None は、削除したファイルを表す。"""
    buffer, kept = BytesIO(), {f: data for f, data in sorted(files.items()) if data is not None}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr(RECORD, encode(dict(
            type="Autosave", formatVersion=1, createdAt=datetime.now(timezone.utc).isoformat(), baseRevision=base_revision,
            files=list(kept), deletedFiles=sorted(files.keys() - kept.keys()))))
        for file, data in kept.items():
            archive.writestr(f"Files/{file}", data)
    token = uuid.uuid4().hex
    path = safe(root, path_of(token))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 強制終了で残った一時ファイルを片付ける
        for old in path.parent.glob(".*.tmp"):
            old.unlink(missing_ok=True)
        replace(path, buffer.getvalue())
    except OSError as exc:
        raise Problem("WRITE_FAILED", f"自動復旧用データを書き込めません。{exc.strerror}") from exc
    for item in listing(root)[KEEP:]:
        discard(root, item["id"])
    return token


def discard(root, token):
    path = _open(root, token)
    try:
        retry(lambda: path.unlink(missing_ok=True))
    except OSError as exc:
        raise Problem("WRITE_FAILED", f"自動復旧用データ {token} を削除できません。{exc.strerror}") from exc


def clear(root):
    """すべての世代を消す。消せないものは残す。"""
    for path in _paths(root):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
