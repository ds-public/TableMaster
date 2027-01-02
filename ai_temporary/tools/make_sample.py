"""見本のプロジェクト Samples/Adventure を、CLI だけで作り直す。使い方: make_sample.py [作る場所]"""

import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from table_master.cli import execute


def column(name, type_=None, title=None, /, **items):
    return dict(name=name) | (dict(type=type_) if type_ else {}) | (dict(displayName=title) if title else {}) | items


def to(name, title, table, shown="name", /, **items):
    return column(name, None, title, reference=dict(table=table, column="id", display=shown), **items)


def rows(names, *lines):
    """値を並べた行から、レコードを作る。None は空欄、先頭の "×" は無効を表す。"""
    result = []
    for line in lines:
        off, line = line[0] == "×", line[1:] if line[0] == "×" else line
        assert len(line) == len(names), line
        result.append(({"#disabled": True} if off else {}) | {n: v for n, v in zip(names, line) if v is not None})
    return result


def enum(title, description, *items):
    return "Enums", dict(
        name=title, memo=description, constants=dict(name="name", value="id"),
        columns=[column("id", "int", "値"), column("name", "string", "識別名"), column("display_name", "string", "表示名", localize=True, target="client")],
        primaryKey=dict(columns=["id"]), secondaryKeys=[dict(name="by_name", columns=["name"], unique=True)],
        rows=rows(("id", "name", "display_name"), *((n, *item) for n, item in enumerate(items))))


MATERIALS = [101, None, None]
OWNED = dict(
    columns=[column("player_id", "long", "プレイヤー"), to("item_id", "アイテム", "Item"), column("count", "int", "個数", range=[0, 999], default=1)],
    primaryKey=dict(columns=["player_id", "item_id"]), secondaryKeys=[dict(name="by_item", columns=["item_id"])])

# グループは、テーブルの種類ごとに分ける
GROUPS = {"Enums": "列挙子", "GlobalData": "汎用データ", "MasterData": "読み出し専用のデータ", "MasterData/Constant": "読み出し専用のデータ（定数定義）", "PlayerData": "読み書き可能なデータ"}

TABLES = dict(
    ItemCategory=enum("アイテム種別", "アイテムの大分類", ("None", "なし"), ("Goods", "道具"), ("Equipment", "装備"), ("Material", "素材")),
    Element=enum("属性", "攻撃と防御の属性", ("None", "無"), ("Fire", "火"), ("Water", "水"), ("Wind", "風")),
    Item=("MasterData", dict(
        name="アイテム", memo="道具、装備、素材の基本情報",
        columns=[
            column("id", "int", "識別子"),
            column("name", "string", "名称", localize=True, target="client", maxLength=16),
            to("category", "種別", "ItemCategory", "display_name"),
            column("rank", "char", "ランク", default="C", description="A～C の 1 文字"),
            column("price_buy", "int", "購入価格", range=[0, 999999], default=0, description="店で買うときの価格"),
            column("price_sell", "int", "売却価格", nullable=True, obsolete="購入価格から計算するため、使用しない"),
            column("weight", "float", "重さ", range=[0, 100], default=0.5),
            column("sellable", "bool", "売却できる", default=True),
            to("material_ids", "合成の素材", "Item", length=3, nullable=True, description="合成に使うアイテム。空欄は素材なし"),
            column("description", "string", "説明文", localize=True, target="client", nullable=True),
            column("memo", "string", "メモ", target="none", nullable=True)],
        primaryKey=dict(columns=["id"]), secondaryKeys=[dict(name="by_category", columns=["category"])],
        rows=rows(
            ("id", "name", "category", "rank", "price_buy", "price_sell", "weight", "sellable", "material_ids", "description", "memo"),
            (101, "薬草", 1, None, 10, None, 0.1, None, None, "体力を 20 回復する。", None),
            (102, "回復薬", 1, "B", 50, 20, 0.3, None, [101, 101, None], "体力を 100 回復する。", "序盤の主力"),
            (103, "万能薬", 1, "A", 400, None, 0.3, None, [101, 102, 303], "すべての状態異常を治す。", None),
            (104, "古びた鍵", 1, None, None, None, None, False, None, "どこかの扉を開ける。", "イベントで使う"),
            ("×", 105, "没アイテム", 1, None, None, None, None, None, None, None, "調整のため保留"),
            (201, "銅の剣", 2, None, 120, None, 3.5, None, [301, None, None], None, None),
            (202, "炎の剣", 2, "A", 2400, None, 4.25, None, [201, 302, None], "火の属性を持つ剣。", None),
            (203, "水晶の盾", 2, "B", 1800, None, 6.0, None, [301, 303, None], None, None),
            (301, "銅の鉱石", 3, None, 30, None, 2.0, None, None, None, None),
            (302, "火の結晶", 3, "B", 300, None, None, None, None, None, None),
            (303, "水晶のかけら", 3, "B", 250, None, None, None, None, None, None)))),
    Weapon=("MasterData", dict(
        name="武器の性能", memo="アイテムのうち、武器だけが持つ情報",
        columns=[to("item_id", "アイテム", "Item"), column("attack", "short", "攻撃力", range=[0, 9999]), to("element", "属性", "Element", "display_name", default=0),
                 column("critical_rate", "double", "会心率", range=[0, 1], default=0.05)],
        primaryKey=dict(columns=["item_id"]), rows=rows(("item_id", "attack", "element", "critical_rate"), (201, 12, None, None), (202, 58, 1, 0.125)))),
    Enemy=("MasterData", dict(
        name="敵", columns=[
            column("id", "int", "識別子"), column("name", "string", "名称", localize=True, target="client"), column("hp", "int", "体力", range=[1, 999999]),
            to("weakness", "弱点の属性", "Element", "display_name", nullable=True), column("experience", "int", "経験値", default=0)],
        primaryKey=dict(columns=["id"]),
        rows=rows(("id", "name", "hp", "weakness", "experience"), (1, "スライム", 30, 1, 3), (2, "こうもり", 24, 3, 4), (3, "岩の番人", 480, 2, 120)))),
    EnemyDrop=("MasterData", dict(
        name="敵が落とすアイテム", memo="確率をプレイヤーに知られないよう、サーバーだけに出力する", target="server",
        columns=[to("enemy_id", "敵", "Enemy"), to("item_id", "アイテム", "Item"), column("rate", "int", "確率", range=[0, 10000], description="10000 で 100%")],
        primaryKey=dict(columns=["enemy_id", "item_id"]),
        rows=rows(("enemy_id", "item_id", "rate"), (1, 101, 5000), (2, 101, 2500), (2, 302, 100), (3, 301, 10000), (3, 303, 1500)))),
    InitialPlayer=("PlayerData", dict(
        name="プレイヤーの初期値", kind="readWrite", rowMode="single",
        columns=[column("money", "int", "所持金"), column("ticket", "int", "チケット", default=0), to("item_ids", "最初に持つアイテム", "Item", length=4, nullable=True)],
        rows=[dict(money=500, item_ids=[101, 101, 201, None])])),
    InventoryItem=("PlayerData", dict(name="持ち物", memo="レコードはゲームが作る", kind="readWrite", **OWNED, rows=[])),
    StorageItem=("PlayerData", dict(name="倉庫", memo="持ち物と同じ形を使う", kind="readWrite", definition="InventoryItem", rows=[])),
    Reward=("GlobalData", dict(name="報酬", memo="アイテムと個数を受け渡すための型", kind="type", columns=[to("item_id", "アイテム", "Item"), column("count", "int", "個数")], rows=[])),
    GameRule=("MasterData/Constant", dict(
        name="ゲームの定数", memo="ゲーム全体で使う、変わらない値", rowMode="single",
        columns=[column("max_level", "int", "最大レベル"), column("max_money", "int", "所持金の上限"), column("escape_rate", "float", "逃げられる確率", range=[0, 1])],
        rows=[dict(max_level=99, max_money=9999999, escape_rate=0.5)])))


def make(folder):
    def run(*args):
        result = execute([*map(str, args), "--project", str(folder)] if args[0] != "create-project" else [*map(str, args)])
        if not result["success"] or result["warnings"]:
            raise SystemExit(json.dumps(result["errors"] + result["warnings"], ensure_ascii=False, indent=1))
        return result["data"]

    run("create-project", folder, "--display-name", "冒険の見本", "--description", "アイテム、武器、敵、プレイヤーの初期値を持つ、小さな RPG のデータ")
    operations = folder / "Operations.json"
    operations.write_text(json.dumps(dict(type="Operations", formatVersion=1, operations=[
        *(dict(op="CreateGroup", group=group, memo=memo) for group, memo in GROUPS.items()), *(dict(op="CreateTable", table=name, folder=place, data=data) for name, (place, data) in TABLES.items())]), ensure_ascii=False), "utf-8")
    try:
        run("apply", "--input", operations, "--message", "最初の版")
    finally:
        operations.unlink()
    return run("validate", "--export")


if __name__ == "__main__":
    place = (Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "Samples/Adventure").resolve()
    print(json.dumps(make(place), ensure_ascii=False))
    # 見本には、保存履歴を含めない
    shutil.rmtree(place / ".TableMaster")
