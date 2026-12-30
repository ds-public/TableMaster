# TableMaster

ゲームのアイテムや敵、設定値などの表を、人と AI が共同で作るツールです。テーブルの間のつながりを設定し、入力の誤りを検査して、ゲームで読み込める小さなデータに出力します。

![見本のアイテムのテーブル](Manual/images/window.png)

ゲームの中でデータを読み込むプログラムは含みません。出力に付く形式の説明を基に、使うゲームエンジンに合わせて、AI などで用意してください。

## 導入

必要なものは、Windows 11、Python 3.15 以上、インターネット接続です。

1. [Python](https://www.python.org/) を導入し、PATH に登録します。
2. このフォルダの `setup.bat` をダブルクリックします。このフォルダの中だけに、必要なライブラリを導入します。

Python を更新した場合と、フォルダを移した場合は、`setup.bat` をもう一度実行してください。

## 試す

1. `Samples` の中の `Adventure` フォルダを、別の場所へコピーします。
2. `tm-gui.bat` をダブルクリックし、「リストに無い既存のプロジェクトフォルダを選ぶ」で、コピーの中の `Adventure.tm.json` を選びます。
3. 左の一覧から「アイテム」を開きます。

図のある[マニュアル](https://ds-public.github.io/TableMaster/Manual/)と[更新履歴](https://ds-public.github.io/TableMaster/ReleaseNote/)は、ブラウザで読めます。導入した後は、画面の「ヘルプ」からも開けます。

## AI に作ってもらう

コマンドを実行できる AI に、次のように頼みます。AI の作業中は、画面の操作が止まります。

> 「（このフォルダの場所）\tm.bat」を使って、プロジェクトフォルダ「（プロジェクトフォルダの場所）」に、序盤の武器を 10 件加えてください。最初に「（このフォルダの場所）\documents\08-AiGuide.md」を読んでください。変更する作業は `work begin` と `work end` で囲んでください。

## ライセンス

このソフトウェアは [MIT ライセンス](LICENSE.txt)（[日本語の参考訳](LICENSE.ja.txt)）で公開しています。

Copyright (c) 2026 DS-Works

## 開発する人へ

要件と開発の規則は [AGENTS.md](AGENTS.md)、仕様書の一覧は [documents/README.md](documents/README.md) にあります。

```powershell
.\setup.bat --dev
```

```powershell
.\.venv\Scripts\python.exe ai_temporary\tools\run_tests.py
```

コマンドだけを使う場合は `.\setup.bat --cli` で、画面用のライブラリを省けます。
