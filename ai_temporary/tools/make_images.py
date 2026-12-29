"""マニュアルの画像を、見本のプロジェクトの写しから作り直す。画面は出さない。"""

import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
IMAGES = ROOT / "Manual/images"

(ROOT / "ai_temporary/work").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / "ai_temporary/work", ignore_cleanup_errors=True) as folder:
    os.environ["TABLEMASTER_SYSTEM"] = str(Path(folder) / "System")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from table_master.adapters import settings
    from table_master.gui import theme
    from table_master.gui.exporting import Export
    from table_master.gui.window import Window

    root = Path(folder) / "Adventure"
    shutil.copytree(ROOT / "Samples/Adventure", root, ignore=shutil.ignore_patterns(".TableMaster", "Output"))
    app = QApplication([])
    app.setStyle("Fusion")
    window = Window()
    window.ask = lambda title, text, buttons, detail="": 1
    window.change_theme("light")
    window.resize(1240, 640)
    # 文字は Windows の描画で描き、窓だけを画面に出さない
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    window.open_project(root)

    def shot(name, widget=None):
        for _ in range(5):
            app.processEvents()
        (widget or window).grab().save(str(IMAGES / name))

    window.open_table("Weapon")
    window.open_table("Item")
    names = [c.name for c, _ in window.sheet.doc.cells]
    window.sheet.select(6, names.index("material_ids"))
    shot("window.png")
    window.set_system(3)
    shot("type.png")
    window.popup.close()
    window.sheet.select(9, names.index("material_ids"))
    QTest.keyClicks(window.sheet.editor, "30")
    shot("choices.png")
    window.sheet.editor.idle()
    dialog = Export(window)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    shot("export.png", dialog)
    dialog.close()
    window.open_table("InitialPlayer")
    shot("single.png")
    window.close()
