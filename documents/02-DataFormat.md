# 制作データの形式

制作プロジェクトのファイルを定める。値の意味と検査の規則は、[基本仕様書](01-Specification.md) に従う。

## 1. フォルダ

```text
{プロジェクト名}/
├─ {プロジェクト名}.tm.json    管理ファイル
├─ Tables/
│  ├─ Item.json               1 テーブルに 1 ファイル
│  └─ Enums/                  サブフォルダは、テーブルのグループになる。入れ子にもできる
│     └─ ItemCategory.json
├─ Output/                     エクスポート先の既定
└─ .TableMaster/               個人用の状態と作業用のファイル
```

- プロジェクト名は、フォルダと管理ファイルの名前にする。半角英数字、`_`、`-` で構成する。
- `Tables/` 以下の `*.json` を、すべてテーブルとして読む。テーブル名は、ファイル名から `.json` を除いたものとする。サブフォルダは、テーブルを分けるグループとして使い、名前の区別には使わない。
- `.TableMaster/` には、中身をすべて除外する `.gitignore` を置き、Git の管理対象にしない。
- `Tables/` にある、`.json` 以外のファイルとリンクは、警告して無視する。`.` で始まる名前のものは、警告もしない。

## 2. 共通規則

- UTF-8（BOM なし）、LF、タブのインデントで書き、末尾に改行を置く。
- 同じ内容からは、常に同じバイト列を書く。項目は、この文書の表の順に並べる。
- 省略できる項目が既定値と同じ場合は、書かない。
- 知らない項目、重複した項目、対応していない `formatVersion` はエラーとする。

## 3. 管理ファイル

```json
{
	"type": "TableProject",
	"formatVersion": 1,
	"displayName": "見本",
	"description": "道具と装備の見本",
	"export": {
		"client": "Output/Client",
		"server": "Output/Server",
		"compress": true
	}
}
```

| 項目 | 必須 | 内容 |
| --- | --- | --- |
| `type`、`formatVersion` | ○ | `TableProject`、`1` |
| `displayName` | ○ | 表示名 |
| `description` | | 説明 |
| `export.client`、`export.server` | | エクスポート先。プロジェクトからの相対パスで書く。既定は例のとおり |
| `export.compress` | | 圧縮するか。既定は `true` |
| `groups` | | グループの設定の配列。1 つを `{ "id": "Enums", "name": "列挙子", "memo": "種別の一覧" }` の形で、一覧に示す順に書く |
| `tableOrder` | | テーブル名の配列。一覧に示す順番 |

グループは、`Tables/` の中のフォルダと同じものである。

- `id` は、`Tables/` からの相対パスとする。グループの中のグループは、`Shop/Stock` のように `/` で区切る。大文字と小文字だけが違う `id` は、重複とみなす。
- `name` は表示名、`memo` は説明とする。どちらも省略でき、`name` がなければ、そのグループ自身のフォルダ名を示す。示す名前は、同じ場所にあるほかのグループと重ねられない。
- `groups` は、外側のグループのすぐ後ろに、中のグループを並べて書く。順番は、同じ場所での前後だけに使う。
- `groups` に書かれていないフォルダも、テーブルか中のグループがあればグループとして扱い、`id` の順で後ろに置く。テーブルのないグループを残すには、`groups` に書く。
- `tableOrder` は、グループを区別せずに 1 つの配列で書き、同じグループの中での前後だけに使う。書かれていないテーブルは、名前の順で後ろに置く。ない名前は無視する。
- どちらも編集画面での整理のためのもので、エクスポートの結果には影響しない。

特定の PC の絶対パスは書かない。プロジェクトの外へ出力するときは、`../` を使った相対パスか、CLI の `--output` を使う。

## 4. テーブル

```json
{
	"type": "Table",
	"formatVersion": 1,
	"name": "アイテム",
	"memo": "道具と装備の基本情報",
	"columns": [
		{ "name": "id", "type": "long", "displayName": "識別子" },
		{ "name": "name", "type": "string", "target": "client", "localize": true, "displayName": "名称" },
		{ "name": "category", "reference": { "table": "ItemCategory", "column": "id", "display": "display_name" }, "displayName": "種別" },
		{ "name": "price_buy", "type": "int", "range": [ 0, 999999 ], "default": 0, "displayName": "購入価格", "description": "店で買うときの価格" },
		{ "name": "price_sell", "type": "int", "nullable": true, "displayName": "売却価格", "obsolete": "購入価格から計算するため、使用しない" },
		{ "name": "material_ids", "reference": { "table": "Item", "column": "id", "display": "name" }, "length": 3, "nullable": true, "displayName": "素材" },
		{ "name": "memo", "type": "string", "nullable": true, "target": "none", "displayName": "メモ" }
	],
	"primaryKey": { "columns": [ "id" ] },
	"secondaryKeys": [
		{ "name": "by_category", "columns": [ "category" ] }
	],
	"rows": [
		{ "id": 100101, "name": "薬草", "category": 1, "price_buy": 10 },
		{ "id": 100102, "name": "回復鱗粉", "category": 1, "price_buy": 50, "material_ids": [ 100101, null, null ] },
		{ "#disabled": true, "id": 100103, "name": "没アイテム", "category": 1, "memo": "調整のため保留" }
	]
}
```

### 4.1 テーブルの項目

| 項目 | 必須 | 内容 |
| --- | --- | --- |
| `type`、`formatVersion` | ○ | `Table`、`1` |
| `name`、`memo` | | 表示名、説明。`name` がなければテーブル名を示す。示す名前は、ほかのテーブルと重ねられない。以前の版が書いた `displayName` と `description` も読み、保存するときに直す |
| `obsolete` | | 非推奨の文言 |
| `target` | | `shared`（既定）、`client`、`server`、`none` |
| `kind` | | テーブルの[種類](01-Specification.md#41-テーブルの種類)。`type`（型だけを定義）、`readOnly`（読み出し専用。既定）、`readWrite`（読み書き可能）。列挙子では書かず、`constants` を書く。以前の版では、`kind` を書いたファイルを開けない |
| `definition` | | 定義を共有するテーブルの名前。指定した場合、`rowMode`、`constants`、`columns`、`primaryKey`、`secondaryKeys` は書けない |
| `rowMode` | | `multiple`（既定）、`single` |
| `constants` | | 定数（列挙子）の、名前と値のカラム。`{ "name": カラム名, "value": カラム名 }` |
| `columns` | ○ | カラムの配列。順番は画面とバイナリの列の順になる。1～256 個。`definition` があるときは書かない |
| `primaryKey` | | `{ "columns": [ カラム名 ], "unique": true }`。`unique` の既定は `true` |
| `secondaryKeys` | | `{ "name": 名前, "columns": [ カラム名 ], "unique": false }` の配列。`unique` の既定は `false` |
| `rows` | ○ | レコードの配列。必ず最後に書く。`kind` が `type` なら使わない |

`rows` を最後に置くのは、定義だけが必要なときに、ファイルの先頭部分を読めば済むようにするためである。先頭部分だけで読み取れない場合は、全体を読む。

### 4.2 カラムの項目

| 項目 | 必須 | 内容 |
| --- | --- | --- |
| `name` | ○ | 名前 |
| `type` | △ | 型の名前。`reference` がない場合は必須。ある場合は書けない |
| `reference` | △ | `{ "table": テーブル名, "column": カラム名, "display": カラム名 }`。`display` は省略できる |
| `lostReference` | | 失った参照先。`reference` と同じ形で書く。これがある間は型が「不明」となり、値を変えられない。`type` には、残した値の型を書く。[型が不明なカラム](01-Specification.md#84-型が不明なカラム) |
| `length` | | 配列の長さ。1～64。省略すると配列にしない |
| `nullable` | | null を許すか。既定は `false` |
| `target` | | 出力先。省略するとテーブルに従う |
| `range` | | `[ 最小, 最大 ]`。制限しない側は `null` |
| `maxLength` | | 文字数の上限 |
| `default` | | 既定値。配列でも 1 つの値を書き、空欄の要素に使う |
| `localize` | | ローカライズ対象か。既定は `false` |
| `displayName`、`description` | | 表示名、説明 |
| `obsolete` | | 非推奨の文言 |

カラムとキーは 1 つを 1 行に書く。

### 4.3 レコード

- 1 レコードを 1 行に書く。並び順は、編集画面の順番を表す。
- 項目名はカラムの名前とし、カラムの順に並べる。空欄の項目は書かない。
- 無効なレコードだけ、先頭に `"#disabled": true` を書く。
- ユニークなキーが重複し、直すまで無効として扱うレコードには、`"#disabled"` の次に `"#duplicate": true` を書く。ツールが付け外しする。
- ラベルの行は、`{ "#label": "道具" }` のように書き、ほかの項目を書かない。
- 配列は、長さを `length` と同じにし、空欄の要素を `null` とする。すべての要素が空欄なら、項目ごと省く。
- 整数は小数点と指数を使わずに書く。`bool` は `true` か `false`、`char` は 1 文字の文字列とする。
- `float` と `double` の値は、64 ビットの浮動小数として読み、元の値に戻る最も短い 10 進数で書く。整数と等しい値には `.0` を付ける。`float` は、エクスポートのときに 32 ビットへ丸める。

カラム名を付けて書くのは、カラムの並べ替えで値の位置がずれることと、すべての行に差分が出ることを防ぐためである。

### 4.4 列挙子の例

```json
{
	"type": "Table",
	"formatVersion": 1,
	"name": "アイテム種別",
	"constants": { "name": "name", "value": "id" },
	"columns": [
		{ "name": "id", "type": "int", "displayName": "値" },
		{ "name": "name", "type": "string", "displayName": "識別名" },
		{ "name": "display_name", "type": "string", "displayName": "表示名" }
	],
	"primaryKey": { "columns": [ "id" ] },
	"secondaryKeys": [
		{ "name": "by_name", "columns": [ "name" ], "unique": true }
	],
	"rows": [
		{ "id": 0, "name": "None", "display_name": "なし" },
		{ "id": 1, "name": "Goods", "display_name": "道具" },
		{ "id": 2, "name": "Equipment", "display_name": "装備" }
	]
}
```

### 4.5 1 行だけのテーブルと、定義の共有の例

```json
{
	"type": "Table",
	"formatVersion": 1,
	"name": "所持金の初期値",
	"rowMode": "single",
	"columns": [
		{ "name": "money", "type": "int", "displayName": "マネー" },
		{ "name": "ticket", "type": "int", "default": 0, "displayName": "チケット" }
	],
	"rows": [
		{ "money": 1500 }
	]
}
```

```json
{
	"type": "Table",
	"formatVersion": 1,
	"name": "倉庫",
	"definition": "InventoryItem",
	"rows": []
}
```
