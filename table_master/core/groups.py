"""テーブルのグループと並び順。documents/02-DataFormat.md 第 3 章に従う。

グループは Tables/ の中のフォルダと同じもので、id は Tables/ からの相対パスとする。グループの中にも、グループを置ける。
設定は、管理ファイルの groups と tableOrder の形のまま、Catalog の layout に置く。どちらにも書かれていないフォルダと
テーブルも、そのまま使える。
"""

import re

# フォルダの名前。Windows で使えない文字と、先頭と末尾の空白とピリオドを除く
FOLDER = re.compile(r"(?![. ])[^\\/:*?\"<>|\x00-\x1f]+(?<![. ])")
# 未保存の変更を数えるときの、グループと並び順の名前。テーブルの名前とは重ならない
LAYOUT = ""


def layout(data):
    """管理ファイルの内容から、グループと並び順だけを取り出す。"""
    return dict(groups=list(data.get("groups", ())), tableOrder=list(data.get("tableOrder", ())))


def valid(group):
    """読み込める id か。新しく使う id は、FOLDER に従うものに限る。"""
    return all(FOLDER.fullmatch(part) for part in group.split("/"))


def of(file):
    """ファイルが属するグループの id。直下なら空。"""
    return "/".join(file.split("/")[1:-1])


def files(catalog):
    """テーブルの名前から、ファイルの一覧を得る辞書。定義を読めないものも含める。"""
    result = {name: {p.place["file"] for p in problems if "file" in p.place} for name, problems in catalog.broken.items()}
    for name, table in catalog.tables.items():
        result.setdefault(name, set()).add(table.file)
    return {name: sorted(found) for name, found in result.items()}


def known(catalog):
    """すべてのグループの id を、示す順に並べる。設定に書かれていないものは、id の順で後ろに置く。"""
    written = [g["id"] for g in catalog.layout["groups"]]
    return nest(written + sorted({of(file) for each in files(catalog).values() for file in each} - {"", *written}, key=str.lower))


def parent(group):
    """1 つ外側のグループの id。最も外側なら空。"""
    return group.rpartition("/")[0]


def leaf(group):
    """グループ自身のフォルダ名。"""
    return group.rpartition("/")[2]


def join(outer, name):
    return f"{outer}/{name}" if outer else name


def under(group, outer):
    """group が、outer と同じか、その中にあるか。"""
    return not outer or group == outer or group.startswith(outer + "/")


def nest(ids):
    """外側のグループのすぐ後ろに、中のグループを並べる。同じ場所の中での前後は変えない。書かれていない外側のグループも加える。"""
    children, seen = {}, set()

    def add(group):
        if group and group not in seen:
            seen.add(group)
            add(parent(group))
            children.setdefault(parent(group), []).append(group)
    for group in ids:
        add(group)
    result, waiting = [], children.get("", [])[::-1]
    while waiting:
        group = waiting.pop()
        result.append(group)
        waiting += children.get(group, [])[::-1]
    return result


def info(catalog, group):
    """グループの設定。書かれていなければ、id だけを返す。"""
    return next((g for g in catalog.layout["groups"] if g["id"] == group), dict(id=group))


def listed(catalog):
    """すべてのグループの設定を、示す順に並べる。"""
    return [info(catalog, group) for group in known(catalog)]


def title(catalog, group):
    """画面に示す名前。"""
    return info(catalog, group).get("name") or leaf(group)


def path(catalog, group):
    """外側のグループから順に並べた、画面に示す名前。"""
    names = []
    while group:
        names.insert(0, title(catalog, group))
        group = parent(group)
    return " / ".join(names)


def tables(catalog):
    """グループの id から、属するテーブルの名前を、示す順に並べた一覧を得る辞書。並び順の指定がないものは、名前の順で後ろに置く。"""
    place = {name: number for number, name in enumerate(catalog.layout["tableOrder"])}
    result = {}
    for name, found in sorted(files(catalog).items(), key=lambda item: (place.get(item[0], len(place)), item[0].lower())):
        result.setdefault(of(found[0]) if found else "", []).append(name)
    return result


def inside(catalog, group):
    """グループと、その中のグループに属するテーブルの名前。一覧に示す順に並べる。"""
    members, inner = tables(catalog), {}
    for each in known(catalog):
        inner.setdefault(parent(each), []).append(each)

    def visit(group):
        for each in inner.get(group, ()):
            yield from visit(each)
        yield from members.get(group, ())
    return list(visit(group))
