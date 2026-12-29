"""1 万行 × 15 カラムのテーブルで、画面の操作の時間を測る。画面は出さない。ほかの重い処理と同時に実行しないこと。"""

import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "ai_temporary/work"
WORK.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT))

with tempfile.TemporaryDirectory(dir=WORK, ignore_cleanup_errors=True) as folder:
    os.environ["TABLEMASTER_SYSTEM"] = str(Path(folder) / "System")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import benchmark
    from table_master.gui.window import Window

    root = Path(folder) / "Demo"
    root.mkdir()
    benchmark.build(root)
    app = QApplication([])
    app.setStyle("Fusion")

    def timed(action):
        start = perf_counter()
        action()
        app.processEvents()
        return (perf_counter() - start) * 1000

    def show(title, values, limit):
        worst = max(values)
        print(f"{title}: 最初 {values[0]:.0f}、中央値 {median(values):.0f}、最大 {worst:.0f} ミリ秒（目標 {limit}）{'' if worst <= limit else ' 超過'}")

    opened, cells, words = [], [], []
    for name in ("Table000", "Table003", "Table006"):
        window = Window()
        window.ask = lambda title, text, buttons, detail="": 1
        window.resize(1600, 900)
        # 文字は Windows の描画で描き、窓だけを画面に出さない
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        window.open_project(root)
        app.processEvents()
        # 前回のタブの復元は除き、まだ読み込んでいないテーブルを開く時間を測る
        while window.tabs.count():
            window.close_tab(0)
        app.processEvents()
        opened.append(timed(lambda: window.open_table(name)))
        sheet = window.sheet
        assert len(sheet.doc.table.rows) == benchmark.ROWS
        names = [c.name for c, _ in sheet.doc.cells]
        # キー、参照、範囲外の値のそれぞれを変える
        for row, column, text in ((3, "p0", "7"), (4, "p1", "123456"), (5, "id", "990001"), (6, "name", "x"), (7, "rate", "1.5"), (8, "next", "100009"), (9, "p2", "8")):
            sheet.select(row, names.index(column))
            QTest.keyClicks(sheet.editor, text)
            cells.append(timed(lambda: QTest.keyClick(sheet.editor, Qt.Key.Key_Return)))
            assert not sheet.editor.active
        sheet.select(20, names.index("next"))
        for text in "1099":
            words.append(timed(lambda: QTest.keyClicks(sheet.editor, text)))
            assert sheet.choices.isVisible()
        shown = len(sheet.choices.list.items)
        assert 0 < shown < benchmark.ROWS
        QTest.keyClick(sheet.editor, Qt.Key.Key_Escape)
        window.close()
    show("テーブルをタブで開く", opened, 500)
    show("セルの確定から、画面と検査の結果に反映するまで", cells, 100)
    show("参照先 1 万行の絞り込み", words, 100)
