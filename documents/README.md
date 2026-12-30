# TableMaster の文書

01 から読む。

| 文書 | 内容 |
| --- | --- |
| [01 基本仕様書](01-Specification.md) | 目的、テーブル、システム行、型、キー、無効化、リレーション、検査、エクスポート、動作環境 |
| [02 制作データの形式](02-DataFormat.md) | フォルダ、管理ファイル、テーブルの JSON |
| [03 CLI 仕様](03-CliSpecification.md) | `tm.bat` のコマンド、操作列、応答、終了コード |
| [04 GUI 仕様](04-GuiSpecification.md) | 画面の構成、システム行の寸法と編集、データの編集 |
| [05 バイナリと共通コードの形式](05-BinaryFormat.md) | `.tmb`、`Schema.json`、`Expected.json` |
| [06 保存と排他制御](06-ProjectPersistence.md) | ロック、AI の作業区間、保存履歴、自動復旧 |
| [07 実装計画](07-ImplementationPlan.md) | 初版の段階、完了条件、試験、人間が確認する時点 |
| [08 AI 向けの制作手順](08-AiGuide.md) | AI が CLI で調べ、変更し、出力する手順と、失敗したときの対応 |

`records/` には、本仕様を決める前の [仕様草案](records/SpecificationDraft.md) を残す。実装の根拠には使わない。各段階の結果もここに置く。

- [M0 環境、骨組み、表の試作](records/M0Results.md)
- [M1 読み取りと検査](records/M1Results.md)
- [M2 保存、排他、復旧と最小の編集](records/M2Results.md)
- [M3 CLI の全編集機能](records/M3Results.md)
- [M4 エクスポート](records/M4Results.md)
- [M5 GUI：表の表示とデータの編集](records/M5Results.md)
- [M6 GUI：システム行とリレーション](records/M6Results.md)
- [M7 GUI：保存と管理の統合](records/M7Results.md)
- [M8 性能、説明書、受け入れ試験](records/M8Results.md)
- [レジストリと利用者のフォルダの確認](records/StorageCheck.md)
