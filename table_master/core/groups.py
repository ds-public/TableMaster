"""テーブルのグループと並び順。documents/02-DataFormat.md 第 3 章に従う。

グループは Tables/ の中のフォルダと同じもので、id はフォルダ名とする。入れ子にはしない。以前の版で作られた、入れ子の
フォルダは、相対パスを id とする 1 つのグループとして扱う。設定は、管理ファイルの groups と tableOrder の形のまま、Catalog の layout に置く。どちらにも書かれていないフォルダと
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
    return written + sorted({of(file) for each in files(catalog).values() for file in each} - {"", *written}, key=str.lower)


def info(catalog, group):
    """グループの設定。書かれていなければ、id だけを返す。"""
    return next((g for g in catalog.layout["groups"] if g["id"] == group), dict(id=group))


def listed(catalog):
    """すべてのグループの設定を、示す順に並べる。"""
    return [info(catalog, group) for group in known(catalog)]


def title(catalog, group):
    """画面に示す名前。"""
    return info(catalog, group).get("name") or group


def tables(catalog):
    """グループの id から、属するテーブルの名前を、示す順に並べた一覧を得る辞書。並び順の指定がないものは、名前の順で後ろに置く。"""
    place = {name: number for number, name in enumerate(catalog.layout["tableOrder"])}
    result = {}
    for name, found in sorted(files(catalog).items(), key=lambda item: (place.get(item[0], len(place)), item[0].lower())):
        result.setdefault(of(found[0]) if found else "", []).append(name)
    return result
