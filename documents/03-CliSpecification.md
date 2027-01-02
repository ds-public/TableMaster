# CLI 仕様

## 1. 呼び出し

```text
tm.bat <コマンド> [対象] [オプション]
```

- 対話入力は求めない。確認が必要な操作は、`--confirm` を付けない限り終了コード 7 で止まる。
- 対象 `T` はテーブル名とする。
- プロジェクトは、`--project PATH`、環境変数 `TABLEMASTER_PROJECT`、現在のフォルダから上へ探した最寄りのプロジェクトの順で決める。明示した場所が無効なら、ほかを探さずエラーとする。
- 入出力ファイルの相対パスは、現在のフォルダを基準にする。`--input -` は標準入力から読む。
- 制作データのファイルを直接書き換えず、CLI を使う。続けて変更する作業は、`work begin` と `work end` で囲む。

### 1.1 共通オプション

| オプション | 内容 |
| --- | --- |
| `--json` | 結果を JSON 1 個で標準出力へ書く |
| `--pretty` | JSON を整形する |
| `--strict` | 警告をエラーとして扱う |
| `--dry-run` | 検証と結果の計算だけを行い、書き込まない |
| `--confirm` | 確認が必要な影響を承認する |
| `--expect-revision HASH` | 照合値が一致する場合だけ変更する。`T` を取るコマンドではテーブル、ほかではプロジェクトの照合値と比べる |
| `--message TEXT` | 保存履歴に説明を付ける |

`--dry-run` 以下は、書き込むコマンドだけで使える。

## 2. レコードの指定

| 指定 | 使える場合 |
| --- | --- |
| `--key 値` | ユニークなプライマリーキーがあるテーブル。複合キーは、順番に `,` で区切る。繰り返して複数を指定できる |
| `--rows 3,5-8` | すべてのテーブル。1 から始まる行番号で指定する。書き込む場合は `--expect-revision` も必須とする |
| `--where 条件` | すべてのテーブル。繰り返すと、すべての条件を満たすものに絞る |

- 条件は `カラム 演算子 値` を 1 つの引数で書く（例: `--where "price_buy >= 100"`）。演算子は `=`、`!=`、`<`、`<=`、`>`、`>=`、`contains` とする。空欄は `= null` で探す。`contains` は `string` だけで使える。
- 値は、カラムの型に合わせて読む。文字列は、そのまま書くか、`"` で囲んで JSON の文字列として書く。長さ 0 の文字列は `""` とする。
- 配列のカラムは、要素のどれか 1 つが条件を満たせば一致とする。`material_ids[0]` のように、要素も指定できる。
- 既定値のある空欄も、空欄として比べる。無効なレコードは `"#disabled = true"`、キーが重複したレコードは `"#duplicate = true"` で探せる。条件を付けると、ラベルの行は返さない。
- `,` を含む文字列のキーは、`apply` で指定する。

## 3. コマンド

### 3.1 情報の取得

| コマンド | 結果 |
| --- | --- |
| `version` | ツールと対応形式の版 |
| `capabilities` | 使用できるコマンドと操作の一覧 |
| `help [コマンド]` | 使い方 |
| `schema 種別` | JSON Schema 本体 |
| `list` | テーブルの一覧。`id`（テーブル名）、`name`（表示名）、`memo`（説明）、`kind`（種類。列挙子は `enum`）、`rowMode`、件数、出力先を返す。`groups` に、グループの `id`、`name`、`memo` と、直接属するテーブルを示す順に返す。中のグループは、外側のグループのすぐ後ろに並べる。`id` が空の項目は、グループに属さないテーブルを表す |
| `info T` | 定義、実際の型（不明なら `null`）、件数、照合値、参照先、参照元のテーブル |
| `get T [レコードの指定] [--columns 名前,名前] [--limit N] [--offset N] [--resolve]` | レコード。行番号と有効かどうかを付ける。ラベルの行は、行番号と `label` だけを返す。`--limit` の既定は 100 件とし、条件に合う全件数を `matched` に返す。`--resolve` は、参照先の表示用の値と、既定値を補った値も返す |
| `refs T [--key 値]` | 参照元のテーブル、カラム、行 |
| `validate [T] [--export]` | 検査の結果。`--export` は、エクスポートの基準で判定する |
| `history` | 保存履歴。新しい順 |
| `autosaves` | 自動復旧用データの一覧 |

### 3.2 変更

| コマンド | 内容 | 対応する操作 |
| --- | --- | --- |
| `create-project PATH [--display-name 名称] [--description 説明]` | プロジェクトを作る。空でないフォルダにはエラー | なし |
| `set-project [--display-name] [--description] [--client-output] [--server-output] [--compress on\|off]` | プロジェクトの設定を変える | なし |
| `create T --input FILE [--folder PATH]` | テーブルを作る。入力は [テーブルの形式](02-DataFormat.md#4-テーブル) とし、`type`、`formatVersion`、`rows` は省略できる | `CreateTable` |
| `duplicate T --to 名前 [--definition-only]` | テーブルを複製する | `DuplicateTable` |
| `rename T --to 名前` | テーブル名と、その参照を変える | `RenameTable` |
| `delete T` | テーブルを消す。確認が必要 | `DeleteTable` |
| `put T --input FILE [--mode upsert\|insert\|replace]` | レコードをまとめて書く。第 3.3 節 | `PutRows` |
| `label T 文字 [--before N \| --rows 行番号]` | [ラベルの行](01-Specification.md#72-ラベルの行) を加える。`--rows` では、そのラベルの文字を変える | `PutRows`、`SetLabel` |
| `set T レコードの指定 名前=値 ...` | 指定したレコードの値を変える。値は、第 3.4 節の表記で書く | `SetCells` |
| `disable T レコードの指定`、`enable T レコードの指定` | 無効、有効にする | `DisableRows`、`EnableRows` |
| `delete-rows T レコードの指定` | レコードを消す。確認が必要 | `DeleteRows` |
| `change-key T --from 値 --to 値` | プライマリーキーの値と、その参照元を変える | `ChangeKey` |
| `apply --input FILE` | 操作列を、1 回の変更として適用する。第 4 章 | |
| `undo`、`redo` | 保存履歴を 1 世代戻す、やり直す | |
| `recover --id ID`、`discard-autosave --id ID` | 自動復旧用データを正式保存する、破棄する | |
| `export [--target client\|server] [--output PATH]` | エクスポートする。`--output` は `--target` と合わせて使う | |

### 3.3 `put` の入力

拡張子が `.csv` なら CSV、ほかは JSON として読む。標準入力は JSON として読む。`--format json|csv` を付けると、どの入力でも形式を指定できる。

- JSON は、レコードの配列とする。書かなかった項目は、更新では変えず、追加では空欄にする。`null` は空欄にする。
- CSV は UTF-8 とし、1 行目にカラム名を書く。配列は `material_ids[0]` のように、0 から始まる番号を付け、全要素の見出しを書く。空のセルは空欄にする。長さ 0 の文字列は CSV では表せない。真偽値は大文字でもよい。
- どちらも、`#disabled` の項目で無効なレコードを表せる。`#label` の項目に文字を書くと、ラベルの行になる。
- `--mode insert` に `--allow-duplicates` を付けると、キーが重複するレコードも加え、[直すまで無効として扱う](01-Specification.md#71-キーが重複したレコード)。

| モード | 動作 |
| --- | --- |
| `upsert`（既定） | キーが同じレコードを更新し、なければ末尾に加える。ユニークなプライマリーキーが必要 |
| `insert` | すべて末尾に加える。同じキーがあればエラー |
| `replace` | 全レコードを置き換える。既存のレコードがあれば確認が必要 |

入力の中に同じキーが 2 回あれば、どのモードでもエラーとする。

### 3.4 `set` の値

カラムの型に合わせて読む。空欄にするには `名前=` とし、長さ 0 の文字列は `名前=""` とする。配列は JSON の配列で書くか、`material_ids[0]=100101` のように要素を指定する。

### 3.5 作業の区間

| コマンド | 内容 |
| --- | --- |
| `work begin TEXT` | 作業を始め、GUI の操作を止める。TEXT は画面に示す 1～200 文字 |
| `work end` | 作業を終え、GUI の操作を戻す。作業中でなくても成功する |
| `work status` | 作業の状態 |

## 4. 操作列

```json
{
	"type": "Operations",
	"formatVersion": 1,
	"operations": [
		{ "op": "AddColumn", "table": "Item", "column": { "name": "weight", "type": "float", "default": 1.0, "displayName": "重さ" }, "before": "memo" },
		{ "op": "PutRows", "table": "Item", "rows": [ { "id": 100101, "weight": 0.5 } ] },
		{ "op": "DisableRows", "table": "Item", "keys": [ [ 100102 ] ] }
	]
}
```

- 上から順に適用し、後の操作は前の結果を参照できる。すべて成功した場合だけ、1 つの保存単位として保存する。
- 適用の途中では、参照切れなど保存時に警告となる問題を許す。最後の状態を検査する。
- 参照先のテーブルを後の操作で作る場合など、途中では、定義が不完全な状態も許す。
- 操作は最大 100,000 件とする。

レコードは、`keys`（プライマリーキーの値の配列の配列）か、`rows`（行番号の配列）で指定する。行番号は、その操作を始める時点のものとする。

### 4.1 テーブル

| 操作 | 必須項目 | 任意項目 |
| --- | --- | --- |
| `CreateTable` | `table`、`data`（テーブルの形式） | `folder` |
| `DuplicateTable` | `table`、`to` | `definitionOnly`、`folder` |
| `RenameTable` | `table`、`to` | なし |
| `MoveTable` | `table`、`folder` | `before`（末尾は `null`） |
| `DeleteTable` | `table` | なし |
| `SetTable` | `table`、`values`（変える項目だけ） | なし |

`folder` は、グループの `id`（`Tables/` からの相対パス）とし、直下は `""` とする。まだないグループも指定でき、外側のグループもなければ加える。`MoveTable` の `before` には、同じグループで、すぐ後ろになるテーブルを指定する。省略すると、順番を指定しない。`DuplicateTable` で省略すると、元と同じフォルダに置く。自分自身を参照するカラムは、複製した側でも自分自身を参照する。大文字と小文字だけが違う名前には変えられない。`SetTable` で変えられるのは、`name`、`memo`、`obsolete`、`target`、`kind`、`definition`、`rowMode`、`constants` である。`constants` を設定すると `kind` を、`kind` を設定すると `constants` を自動で消す。`null` を指定すると、項目を消す。`definition` を消した場合は、共有元の定義を複製して持つ。設定した場合は、自身のカラムとキーを捨てて、共有元に従う。`kind` が `type` のテーブルでは、レコードの操作と、キーと検査（`range`、`maxLength`、`default`、`localize`）の設定を、`INVALID_VALUE` で断る。

### 4.2 グループ

| 操作 | 必須項目 | 任意項目 |
| --- | --- | --- |
| `CreateGroup` | `group` | `name`、`memo` |
| `SetGroup` | `group`、`values`（`name` と `memo` のうち、変える項目だけ。`null` は項目を消す） | なし |
| `RenameGroup` | `group`、`to` | なし |
| `MoveGroup` | `group`、`before`（同じ場所で、すぐ後ろになるグループ。末尾は `null`） | `parent`（移す先の外側のグループ。最も外側は `""`。省略すると、今と同じ場所） |
| `DeleteGroup` | `group` | なし |

- `group` と `to` は、グループの `id` とする。形式は [制作データの形式](02-DataFormat.md#3-管理ファイル) に従う。
- `RenameGroup`、`MoveGroup`、`DeleteGroup` は、中のグループと、属するテーブルも対象とする。自分自身の中には移せない。`RenameGroup` の `to` でも、別のグループの中へ移せる。大文字と小文字だけが違う `id` には変えられない。
- 中のグループも含めて、属するテーブルがあるグループの削除には、確認が必要である。テーブルがなければ、確認なしで消す。
- テーブルがすべてほかへ移るか消えても、グループは残る。
- テーブルの表示名がほかのテーブルと、グループの表示名が同じ場所にあるほかのグループと重なる変更は、`DUPLICATE_NAME` のエラーにする。`DuplicateTable` で作ったテーブルは、表示名のない状態で始まる。

### 4.3 カラムとキー

| 操作 | 必須項目 | 任意項目 |
| --- | --- | --- |
| `AddColumn` | `table`、`column` | `before` |
| `SetColumn` | `table`、`name`、`values`（変える項目だけ） | なし |
| `RenameColumn` | `table`、`name`、`to` | なし |
| `MoveColumn` | `table`、`name`、`before`（末尾は `null`） | なし |
| `DeleteColumn` | `table`、`name` | なし |
| `SetPrimaryKey` | `table`、`key`（消す場合は `null`） | なし |
| `SetSecondaryKey` | `table`、`name`、`key`（消す場合は `null`） | `to`（改名） |

- `SetColumn` の `values` では、`null` を指定すると項目を消す。`type` を設定すると `reference` を、`reference` を設定すると `type` を自動で消す。`reference` だけを消した場合は、参照先の型を残す。
- 参照先のカラムの型を変えると、参照元の値も新しい型に変える。
- 参照されているテーブル、カラム、キーを消すと、確認のうえ、参照元のカラムの型を「不明」にする。値は残るが、`type` か `reference` を `SetColumn` で設定するまで、`UNRESOLVED_TYPE` のエラーで値の変更を断る。
- キーを構成するカラムだけを消した場合など、最後の定義に誤りが残る操作列は、適用しない。
- 型の変更では、値を失わずに変換できるものだけを変換する。変換できない値があれば、`confirm` がない限り適用しない。承認した場合は、その値を空欄にする。文字列から整数への変換では、`007` のように、元の表記に戻せないものも変換できない値とみなす。
- 配列を短くして値が失われる場合も同じとする。

### 4.4 レコード

| 操作 | 必須項目 | 任意項目 |
| --- | --- | --- |
| `PutRows` | `table`、`rows`（レコードの配列） | `mode`、`before`（追加する位置の行番号）、`allowDuplicates`（`insert` のときだけ） |
| `SetCells` | `table`、`keys` か `rows`、`values` | なし |
| `MoveRows` | `table`、`keys` か `rows`、`before`（末尾は `null`） | なし |
| `SortRows` | `table`、`by`（`{ "column": 名前, "descending": false }` の配列） | なし |
| `DeleteRows`、`DisableRows`、`EnableRows` | `table`、`keys` か `rows` | なし |
| `SetLabel` | `table`、`rows`、`label` | なし |
| `ChangeKey` | `table`、`from`、`to`（どちらもキーの値の配列） | なし |

- `MoveRows` は、選んだレコードを、今の順番のまま移す。`SortRows` は、既定値を補った値で比べ、空欄を末尾に置く。ラベルがあれば、その範囲ごとに並べ替える。配列のカラムは使えない。
- `PutRows` の `rows` だけは、行番号ではなくレコードを表す。`{ "#label": "道具" }` と書くと、ラベルの行を加える。
- `SetCells` の `values` には、`"material_ids[0]"` のように、配列の要素も指定できる。`null` は空欄を表す。
- `SetCells` や `PutRows` で、参照されているキーの値を変えた場合も、`ChangeKey` と同じように参照元の値を変える。`ChangeKey` は、プライマリーキーを新旧の値だけで指定するための操作である。

## 5. 確認が必要な影響

`--confirm` は、コマンド全体の影響を承認する。`--dry-run` では、影響を警告として一覧で返す。

- テーブル、カラム、レコードの削除、テーブルが属するグループの削除
- 参照先がなくなり、参照元のカラムの型が不明になること
- 参照されているキーの値の変更、参照されているレコードの無効化
- 型の変更、配列の短縮で値が失われること
- `replace` による全レコードの置き換え

`--confirm` で、ロックや外部変更の検査を省くことはできない。

## 6. 応答

```json
{
	"type": "CommandResult",
	"formatVersion": 1,
	"success": false,
	"exitCode": 3,
	"command": "validate",
	"target": null,
	"data": { "target": null, "basis": "export", "errorCount": 1, "warningCount": 0 },
	"warnings": [],
	"errors": [
		{
			"code": "BROKEN_REFERENCE",
			"message": "Item の id に 100199 はありません。",
			"table": "Item",
			"row": 2,
			"key": [ 100102 ],
			"column": "material_ids",
			"index": 0,
			"value": 100199
		}
	]
}
```

- `--json` を指定すると、成功でも失敗でも、標準出力には JSON 1 個だけを書く。進行状況とログは標準エラーへ書く。
- 診断の `code` と `message` は必須とする。`operation`（0 始まり）、`file`、`table`、`row`、`key`、`column`、`index`、`value` は、該当する場合だけ付ける。
- 診断は、エラーと警告のそれぞれ 1,000 件までを返す。`validate` は、全件数を `data.errorCount` と `data.warningCount` に入れる。
- `export` の `data` には、出力先ごとの `targets`（フォルダ、定義のハッシュ、件数、寸法）と、`files`、内容が変わって書き換えた `changedFiles` を返す。
- 変更に成功した場合、`data` には、`committed`、`changed`、`revision`、`modifiedFiles`、`createdFiles`、`deletedFiles`、`changedRows` を返す。`changedRows` は、追加、変更、削除したレコードの件数で、参照元の変更を含む。カラムの改名や行の移動など、値が変わらないものは数えない。`T` を取るコマンドの `revision` は、変更後のテーブルの照合値とし、`delete` では `null` とする。変更したテーブルと、それを参照しているカラムの検査の警告も返す。

## 7. 終了コード

TileMapMaster と同じ番号体系とする。

| 番号 | 意味 | 主なエラーコード |
| --- | --- | --- |
| 0 | 成功。警告を含む場合もある | |
| 1 | 内部エラー、依存パッケージの不足 | `INTERNAL_ERROR`、`MISSING_DEPENDENCY` |
| 2 | コマンドまたは引数の誤り | `INVALID_ARGUMENT` |
| 3 | データまたは操作内容の誤り | `INVALID_JSON`、`UNSUPPORTED_VERSION`、`UNKNOWN_TABLE`、`UNKNOWN_COLUMN`、`UNKNOWN_KEY`、`UNKNOWN_GROUP`、`DUPLICATE_NAME`、`STRICT_WARNING`、`NO_HISTORY`、`UNKNOWN_AUTOSAVE`、`HISTORY_NOT_KEPT`、`NOTHING_TO_EXPORT`、[検査のコード](01-Specification.md#9-検査) |
| 4 | 入出力の失敗 | `READ_FAILED`、`WRITE_FAILED` |
| 5 | ロック中、または復旧が必要 | `SESSION_LOCKED`、`SESSION_BUSY`、`RECOVERY_REQUIRED` |
| 6 | 外部変更の検出 | `EXTERNAL_MODIFICATION` |
| 7 | 確認が必要 | `CONFIRMATION_REQUIRED` |
| 130 | Ctrl＋C による中止 | `CANCELLED` |
