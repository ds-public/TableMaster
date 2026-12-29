"""レコードと出力先の検査。問題がある例とない例の両方を確かめる。"""

from pathlib import Path
import random
import re

import pytest

from conftest import table
from table_master.core import validation

KEY = dict(primaryKey=dict(columns=["id"]))
ID = dict(id=dict(type="int"))
OFF = {"#disabled": True}
ROOT = Path(__file__).resolve().parents[2]


def to(name, column="id", **items):
    return dict(reference=dict(table=name, column=column), **items)


def expect(sandbox, found, *, export_error):
    """保存では警告となり、エクスポートではエラーか警告になることを確かめる。"""
    assert sandbox.check() == ([], found)
    assert sandbox.check(export=True) == ((found, []) if export_error else ([], found))


def test_levels_match_the_document():
    text = (ROOT / "documents/01-Specification.md").read_text("utf-8").split("## 9.")[1].split("## 10.")[0]
    levels = {code: (save, export) for code, save, export in re.findall(r"^\| `([A-Z_]+)` \|.*\| (\S+) \| (\S+) \|$", text, re.M)}
    assert len(levels) == 16
    for code, (save, export) in levels.items():
        kind = ("エラー", "エラー") if code in validation.ALWAYS else ("警告", "警告") if code in validation.NEVER else ("警告", "エラー")
        assert (save, export) == kind, code


def test_sample_has_no_problem(sandbox):
    assert sandbox.check() == sandbox.check(export=True) == ([], [])


def test_duplicate_key(empty):
    columns = ID | dict(a=dict(type="int", default=5), b=dict(type="string"))
    rows = [dict(id=1, a=5, b="x"), dict(id=1, b="x"), dict(id=2, a=5, b="X"), dict(a=1, b="y"), dict(a=1, b="z")]
    empty.put(T=table(columns, rows, **KEY, secondaryKeys=[dict(name="u", columns=["a", "b"], unique=True), dict(name="m", columns=["a"])]))
    duplicates = [f for f in empty.check()[1] if f[0] == "DUPLICATE_KEY"]
    # 空欄は既定値で比べ、空欄が残るキーは比べない
    assert duplicates == [("DUPLICATE_KEY", "T", "id", 2), ("DUPLICATE_KEY", "T", "a", 2)]


def test_duplicate_with_a_disabled_record_stops_the_export(empty):
    empty.put(T=table(ID, [dict(id=1), dict(OFF, id=1)], **KEY))
    expect(empty, [("DUPLICATE_KEY", "T", "id", 2)], export_error=True)


def test_broken_reference(empty):
    empty.put(A=table(ID, [dict(id=1), dict(OFF, id=2)], **KEY),
              B=table(dict(a=to("A", length=3, nullable=True)), [dict(a=[1, 2, 3]), dict(OFF, a=[9, None, None])]))
    found = [("BROKEN_REFERENCE", "B", "a", 1)] * 2 + [("BROKEN_REFERENCE", "B", "a", 2)]
    assert empty.check() == ([], found)
    # 無効なレコード自身の問題は、出力を止めない
    assert empty.check(export=True) == (found[:2], found[2:])
    errors = empty.run("validate", "--export")["errors"]
    assert [(e["index"], e["value"], "無効" in e["message"]) for e in errors] == [(1, 2, True), (2, 3, False)]


def test_broken_default_reference_is_reported_once(empty):
    empty.put(A=table(ID, [dict(id=1)], **KEY), B=table(dict(a=to("A", default=9)), [{}, {}, dict(a=1)]))
    expect(empty, [("BROKEN_REFERENCE", "B", "a", None)], export_error=True)


def test_required_value(empty):
    empty.put(T=table(dict(a=dict(type="int"), b=dict(type="int", nullable=True), c=dict(type="int", default=0), d=dict(type="string", length=2)),
                      [dict(a=1, d=["", None]), OFF]))
    assert empty.check(export=True) == ([("REQUIRED_VALUE", "T", "d", 1)], [("REQUIRED_VALUE", "T", "a", 2)] + [("REQUIRED_VALUE", "T", "d", 2)] * 2)


def test_out_of_range(empty):
    empty.put(T=table(dict(a=dict(type="int", range=[0, 10]), b=dict(type="double", range=[None, 1]), c=dict(type="string", maxLength=2)),
                      [dict(a=0, b=-99, c="😀あ"), dict(a=11, b=1.01, c="abc"), dict(a=-1, b=1, c="")]))
    expect(empty, [("OUT_OF_RANGE", "T", c, r) for c, r in (("a", 2), ("b", 2), ("c", 2), ("a", 3))], export_error=True)


def test_invalid_constant(empty):
    empty.put(T=table(ID | dict(name=dict(type="string")), [dict(id=n, name=t) for n, t in enumerate(["Good_1", "1st", "名前", "a b"])], **KEY,
                      secondaryKeys=[dict(name="n", columns=["name"], unique=True)], constants=dict(name="name", value="id")))
    expect(empty, [("INVALID_CONSTANT", "T", "name", n) for n in (2, 3, 4)], export_error=True)


@pytest.mark.parametrize("rows, good", [([], False), ([dict(id=1)], True), ([dict(id=1), dict(OFF, id=2)], True), ([dict(id=1), dict(id=2)], False)])
def test_single_row(empty, rows, good):
    empty.put(T=table(ID, rows, rowMode="single"))
    expect(empty, [] if good else [("SINGLE_ROW_COUNT", "T", None, None)], export_error=True)


@pytest.mark.parametrize("own, other, target, good", [
    ("shared", "shared", None, True), ("shared", "server", None, False), ("server", "shared", None, True), ("server", "server", None, True),
    ("client", "server", None, False), ("client", "shared", "server", False), ("server", "none", None, False), ("none", "none", None, True)])
def test_target_mismatch(empty, own, other, target, good):
    column = dict(type="int") | ({"target": target} if target else {})
    extra = ID | dict(k=column)
    empty.put(A=table(extra, [dict(id=1, k=1)], **KEY, secondaryKeys=[dict(name="k", columns=["k"], unique=True)], target=other),
              B=table(dict(a=to("A", "k")), [dict(a=1)], target=own))
    errors, _ = empty.check(export=True)
    assert errors == ([] if good else [("TARGET_MISMATCH", "B", "a", None)])


def test_keys_that_are_not_exported(empty):
    columns = ID | dict(s=dict(type="int", target="server"))
    empty.put(P=table(columns, primaryKey=dict(columns=["id", "s"])), S=table(columns, **KEY, secondaryKeys=[dict(name="k", columns=["s"])]),
              Fine=table(columns, target="server", primaryKey=dict(columns=["id", "s"])))
    assert empty.check(export=True) == ([("KEY_NOT_EXPORTED", "P", None, None)], [("SECONDARY_KEY_OMITTED", "S", None, None)])


def test_never_exported(empty):
    empty.put(T=table(dict(a=dict(type="int", target="server"), b=dict(type="int", target="none"), c=dict(type="int")), target="client"))
    expect(empty, [("NEVER_EXPORTED", "T", "a", None)], export_error=False)


def test_obsolete_reference(empty):
    empty.put(A=table(dict(id=dict(type="int", obsolete="x")), **KEY), B=table(ID, **KEY, obsolete="x"), C=table(dict(a=to("A"), b=to("B"))))
    expect(empty, [("OBSOLETE_REFERENCE", "C", "a", None), ("OBSOLETE_REFERENCE", "C", "b", None)], export_error=False)


def test_large_ulong(empty):
    empty.put(T=table(dict(a=dict(type="ulong", default=2**63)), [dict(a=2**63 - 1), dict(a=2**63), {}]))
    expect(empty, [("LARGE_ULONG", "T", "a", None), ("LARGE_ULONG", "T", "a", 2)], export_error=False)


def test_scale(empty, monkeypatch):
    monkeypatch.setattr(validation, "MAXIMUM_ROWS", 2)
    monkeypatch.setattr(validation, "MAXIMUM_TABLES", 1)
    empty.put(A=table(ID, [dict(id=1), dict(id=2), dict(id=3)]))
    expect(empty, [("SCALE_EXCEEDED", "A", None, None)], export_error=False)
    empty.put(A=table(ID), B=table(ID))
    expect(empty, [("SCALE_EXCEEDED", None, None, None)], export_error=False)


def test_unexported_problems_do_not_stop_the_export(empty):
    columns = dict(a=dict(type="int"), note=dict(type="string", target="none", maxLength=1))
    empty.put(Off=table(ID, [dict(id=1), dict(id=1), {}], **KEY, target="none"), On=table(columns, [dict(a=1, note="ab"), dict(a=1)]))
    errors, warnings = empty.check(export=True)
    assert errors == [] and len(warnings) == 4


def test_quick_check_agrees_with_the_full_check(empty, monkeypatch):
    """まとめて見る検査と、1 件ずつの検査の結果が、無作為なデータで一致する。"""
    pick = random.Random(8)
    clean = broken = 0
    for number in range(300):
        bad = number % 2  # 半分は、問題のないデータにする
        keys = [pick.choice([None, *range(6)]) if bad and pick.random() < .1 else n for n in range(6)]
        maybe = lambda value: None if bad and pick.random() < pick.choice([0, .2]) else value
        columns = dict(
            id=dict(type="int"), a=dict(type="int", range=pick.choice([[0, 5], [None, 5], [0, None]]), nullable=pick.random() < .5),
            s=dict(type="string", maxLength=3, **pick.choice([{}, dict(default="x"), dict(nullable=True)])),
            r=dict(reference=dict(table="T", column="id"), **pick.choice([{}, dict(default=2), dict(nullable=True)])),
            l=dict(type="short", length=2, range=[0, 5], nullable=pick.random() < .5), big=dict(type="ulong", nullable=True),
            n=dict(type="double", **pick.choice([dict(nullable=True), dict(default=1.5)])))
        rows = []
        for key in keys:
            row = dict(id=key, a=maybe(pick.randint(0, pick.choice([5, 5 + bad]))), s=maybe("あ" * pick.choice([1, 3, 3, 3, 3 + bad])), r=maybe(pick.randint(0, pick.choice([5, 5 + bad]))),
                       l=maybe([maybe(1), 2]), big=maybe(pick.choice([1, 2 ** 64 - 1 if bad else 2])), n=maybe(.5))
            rows.append(({"#disabled": True} if bad and pick.random() < .1 else {}) | {k: v for k, v in row.items() if v is not None and v != [None, None]})
        empty.put(T=table(columns, rows, primaryKey=dict(columns=["id"])))
        project = empty.project()
        project.load("T")
        each = project.catalog.tables["T"]
        check = lambda: [(p.diagnostic(), flag) for p, flag in validation.check_records(project.catalog, each)]
        quick = check()
        with monkeypatch.context() as patch:
            patch.setattr(validation, "sound", lambda *_: False)
            assert quick == check()
        clean, broken = clean + (not quick), broken + bool(quick)
    assert clean and broken
