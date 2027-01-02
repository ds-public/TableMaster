# AI 向けの制作手順

AI が、コマンドだけでテーブルを作り、直し、出力するための手順である。コマンドと操作の一覧は [CLI 仕様](03-CliSpecification.md)、テーブルの書き方は [制作データの形式](02-DataFormat.md#4-テーブル) にある。

## 1. 原則

- 制作データの JSON を直接書き換えない。CLI を使うと、検査、ロック、保存履歴が働く。
- 結果は `--json` で受け取り、`success`、`errors`、`warnings` を確かめる。失敗したコマンドは、何も書き込まない。
- 変更する作業は、全体を `work begin` と `work end` で囲む。失敗してやめるときと、利用者の返答を待つときも、`work end` を実行する。
- `--confirm` は、`--dry-run` で影響を確かめてから付ける。
- 変更の意図を `--message` で残す。戻すときは `undo` を使う。

以下では、プロジェクトの場所を環境変数で指定する。

```powershell
$env:TABLEMASTER_PROJECT = "D:\Game\Adventure"
```

## 2. 調べる

```powershell
.\tm.bat list --json
.\tm.bat info Item --json
.\tm.bat get Item --where "category = 2" --resolve --json
.\tm.bat refs Item --key 101 --json
```

- 編集する前に `info` で、型、検査の条件、既定値、参照先、説明を確かめる。
- `get` は既定で 100 件までを返す。全件数は `matched` で分かる。

## 3. 変更する

```powershell
.\tm.bat work begin "序盤の武器を追加" --json
.\tm.bat put Item --input weapons.json --message "序盤の武器を追加" --json
.\tm.bat validate --export --json
.\tm.bat work end --json
```

| したいこと | 使うもの |
| --- | --- |
| 数件の値を変える | `set` |
| 多数のレコードを加える、更新する | `put`。JSON か CSV を渡す |
| 複数のテーブルやカラムを、まとめて変える | `apply` に操作列を渡す。すべて成功した場合だけ保存される |
| テーブルを分ける、並べる | `apply` で `CreateGroup`、`SetGroup`、`MoveGroup`、`MoveTable` を使う |
| 参照されている ID を変える | `change-key`。参照元も変わる |
| レコードを区切って見やすくする | `label`。まとめて加える場合は、`put` の入力に `{ "#label": "文字" }` を混ぜる |
| 使わなくなったレコードを残す | `disable`。消す場合は `delete-rows` |

新しいプロジェクトは `create-project` で作り、参照し合うテーブルは、1 つの操作列の `CreateTable` でまとめて作る。見本 `Samples/Adventure` は、列挙子、参照、配列、1 行だけのテーブル、定義の共有と、4 つの種類を含む、書き方の例になる。

- テーブルの `kind` で、作られるコードが変わる。ゲーム中に変わらないデータは `readOnly`（既定）、変わるデータは `readWrite` とし、`rows` に初期値を書く。同じ形のデータを複数の場所で使うときは、`type` のテーブルで型を決め、`definition` で共有する。
- 参照されているテーブルやグループを消すと、参照元のカラムの型が不明になり、エクスポートできなくなる。同じ操作列の中で、`SetColumn` を使って型か参照先を決め直す。
- 種別などの番号は、直接の数値の範囲で縛らず、列挙子のテーブルを作って参照にする。
- サーバーだけが知るべき値は、`target` を `server` にする。制作用のメモは `none` にする。
- ID は、後から割り込めるように、種別ごとに間を空けて付ける。
- 表示名と説明を付ける。項目は、テーブルとグループでは `name` と `memo`、カラムとプロジェクトでは `displayName` と `description` とする。画面を使う人と、後で作業する AI の手がかりになる。

## 4. 出力する

```powershell
.\tm.bat export --json
```

ゲーム側の読み込みコードは、出力した `Format.md` と `Schema.json` を基に作り、`Expected.json` の `rows` と `lookups` のすべてに一致することを確かめる。`schemaHash` をコードに埋め込み、読み込むときに比べると、定義を変えた後のコードの作り直し忘れに気付ける。

## 5. 失敗したとき

| 終了コード | 対応 |
| --- | --- |
| 2 | `help コマンド` で引数を確かめる |
| 3 | `errors` の `table`、`row`、`column` が示す箇所を直す |
| 4 | ファイルの場所と、ほかのプログラムが開いていないかを確かめる |
| 5 | 利用者が画面で編集中か、作業を断っている。`message` を利用者に伝え、確かめてからやり直す。ロックを消そうとしない |
| 6 | ほかの処理が内容を変えている。取得し直し、変更を組み立て直す |
| 7 | 影響を確かめる。意図どおりなら `--confirm` を付ける |
