"""JSON の厳密な読み取りと Schema 検査。

コピー元: TileMapMaster tile_map_master/adapters/json_io.py
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: 実数を Python の float で読む。以前の版の項目の名前を直す。Schema に合わない内容の診断のコードを、呼び出す側が決める。
"""

from functools import cache
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from ..core import forms
from ..core.problem import Problem

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
# 以前の版が書いた項目の名前。読み込むときに、今の名前へ直す
RENAMED = dict(Table=dict(displayName="name", description="memo"))
KINDS = ("CommandResult", "Operations", "Table", "TableProject")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        names = [key for key, _ in pairs]
        raise ValueError(f"プロパティが重複しています {next(n for n in names if names.count(n) > 1)}")
    return result


def _constant(token):
    raise ValueError(f"{token} は使えません")


def parse(raw):
    """UTF-8（BOM なし）だけを受け付ける。"""
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)
    if b"\\u" in raw:
        # 片方だけのサロゲートは、書き出せないため受け付けない
        json.dumps(data, ensure_ascii=False).encode()
    return data


@cache
def schema(kind):
    definition = parse((SCHEMA_DIR / f"{kind}.schema.json").read_bytes())
    Draft202012Validator.check_schema(definition)
    return definition


@cache
def _validator(kind):
    return Draft202012Validator(schema(kind))


def prepare(kind):
    """最初の 1 回だけかかるスキーマの準備を、先に済ませる。"""
    _validator(kind)


def canonical(kind, data):
    return forms.canonical(schema(kind), data)


def filled(kind, data):
    return forms.filled(schema(kind), data)


def _explain(error):
    """jsonschema の英語の説明を、利用者向けの日本語へ直す。"""
    expected = error.validator_value
    match error.validator:
        case "required":
            # 不足 1 項目ごとに 1 件の問題になる。項目名は説明文の引用符内にある。
            return f"必須項目 {error.message.split(chr(39))[1]} がありません"
        case "additionalProperties":
            extra = sorted(error.instance.keys() - error.schema["properties"].keys())
            return f"仕様にない項目です {', '.join(extra)}"
        case "type":
            names = expected if isinstance(expected, list) else [expected]
            return f"型は {' か '.join(names)} にしてください"
        case "const":
            return f"値は {expected} にしてください"
        case "enum":
            return f"値は {', '.join(map(str, expected))} から選んでください"
        case "minimum":
            return f"値は {expected} 以上にしてください"
        case "maximum":
            return f"値は {expected} 以下にしてください"
        case "minItems" | "minLength":
            return f"{expected} 以上の長さが必要です"
        case "maxItems" | "maxLength":
            return f"長さは {expected} 以下にしてください"
        case "pattern":
            return "書式が正しくありません"
    return error.message


def load(raw, kind, code, report):
    """解析と Schema の検査に通った内容を返す。問題があれば report に渡して None を返す。

    code は、Schema に合わない内容の診断のコード。レコードの中身は件数が多いため、ここでは検査しない。
    """
    try:
        data = parse(raw)
    except (ValueError, RecursionError) as exc:
        report(Problem("INVALID_JSON", f"JSON を読み取れません。{exc}"))
        return None
    if not isinstance(data, dict) or data.get("type") != kind:
        report(Problem(code, f"type が {kind} ではありません。"))
        return None
    version = data.get("formatVersion")
    if type(version) is int and version != 1:
        report(Problem("UNSUPPORTED_VERSION", f"formatVersion {version} には対応していません。", value=version))
        return None
    old = RENAMED.get(kind, {})
    data = {old[k] if k in old and old[k] not in data else k: v for k, v in data.items()}
    subject = dict(data, rows=[]) if isinstance(data.get("rows"), list) else data
    return data if check(kind, subject, code, report) else None


def check(kind, data, code, report):
    """Schema で検査し、問題がなければ True を返す。"""
    return _check(_validator(kind), data, code, report)


@cache
def _part(kind, name):
    whole = schema(kind)
    return Draft202012Validator(dict(whole["$defs"][name], **{"$defs": whole["$defs"]}))


def check_part(kind, name, data, report):
    """Schema の $defs にある定義で検査する。"""
    return _check(_part(kind, name), data, "INVALID_VALUE", report)


def _check(validator, data, code, report):
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    for error in errors:
        path = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in error.absolute_path).lstrip(".")
        report(Problem(code, f"{path + ': ' if path else ''}{_explain(error)}。"))
    return not errors
