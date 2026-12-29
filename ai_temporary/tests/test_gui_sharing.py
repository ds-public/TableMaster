"""画面と AI の共同作業、自動復旧、保存履歴、エクスポート。CLI は、別のスレッドか別のプロセスで動かす。"""

import json
import subprocess
import sys
import threading
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from conftest import ROOT
from table_master.adapters import autosaves, handover, settings, work, working
from table_master.gui import clipboard
from table_master.gui.exporting import Export
from table_master.gui.management import History, Recovery
from table_master.gui.texts import Texts
from table_master.gui.window import Window
from test_gui import K, LEFT, app, drive  # noqa: F401
from test_work import age

SET = ("set", "Item", "--key", "100102", "price_buy=77")


def until(d, ready, seconds=15):
    limit = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < limit, "時間内に終わらない"
        d.app.processEvents()
        time.sleep(0.005)


def cli(d, *args):
    """画面を動かし続けながら、CLI のコマンドを実行する。"""
    result = []
    thread = threading.Thread(target=lambda: result.append(d.box.run(*args)), daemon=True)
    thread.start()
    until(d, lambda: not thread.is_alive())
    return result[0]


def change(d, text="250", row=0, column="price_buy", name="Item"):
    d.open(name)
    d.sheet.select(row, d.column(column))
    d.type(text)
    d.key(K.Key_Return)
    assert d.window.session.dirty


def saved(box, row, name="Item"):
    return json.loads((box.root / f"Tables/{name}.json").read_text("utf-8"))["rows"][row]


def blocked(d):
    return d.window.work_lock.suspended and d.window.work_lock.curtain.isVisible()


@pytest.fixture
def dialogs(monkeypatch):
    """ダイアログを、順に決めた操作で済ませる。"""
    steps = []

    def run(dialog):
        assert steps, f"予定にないダイアログです。{dialog.windowTitle()}"
        steps.pop(0)(dialog)
        dialog.deleteLater()
        return dialog.result()
    monkeypatch.setattr(Window, "run_dialog", staticmethod(run))
    yield steps
    assert not steps


# ---- CLI への引き渡し


@pytest.mark.parametrize("choice", [0, 1, 2])
def test_three_choices_for_a_command(drive, sandbox, choice):
    """未保存の変更がある間に CLI が書き込むと、選んだとおりになる。"""
    d = drive(sandbox)
    before = saved(sandbox, 0).get("price_buy")
    change(d)
    d.answers = [choice]
    result = cli(d, *SET)
    assert [title for title, _ in d.asked] == ["AI の作業の開始"]
    if choice == 2:
        assert result["errors"][0]["code"] == "SESSION_LOCKED" and "取り消されました" in result["errors"][0]["message"]
        assert d.window.session.dirty == {"Item"} and d.values()[0]["price_buy"] == 250 and saved(sandbox, 1).get("price_buy") != 77
        d.do("save")
        assert saved(sandbox, 0)["price_buy"] == 250
        return
    assert result["success"], result["errors"]
    until(d, lambda: d.values()[1].get("price_buy") == 77)  # 画面にも反映される
    assert saved(sandbox, 1)["price_buy"] == 77
    assert saved(sandbox, 0).get("price_buy") == d.values()[0].get("price_buy") == (250 if choice == 0 else before)
    assert not d.window.session.dirty and not d.window.session.holding


@pytest.mark.parametrize("choice", [0, 1, 2])
def test_three_choices_for_a_work(drive, sandbox, choice):
    d = drive(sandbox)
    change(d)
    d.answers = [choice]
    result = cli(d, "work", "begin", "道具を追加")
    if choice == 2:
        assert result["errors"][0]["code"] == "SESSION_LOCKED" and not blocked(d) and d.window.session.dirty
        return
    assert result["success"] and blocked(d) and not d.window.session.dirty
    assert (saved(sandbox, 0).get("price_buy") == 250) is (choice == 0)
    assert cli(d, "work", "end")["success"]
    until(d, lambda: not blocked(d))


def test_unfinished_input_is_saved_or_dropped(drive, sandbox):
    d = drive(sandbox)
    d.open("Item")
    d.sheet.select(0, d.column("price_buy"))
    d.type("31")  # 確定していない入力
    d.answers = [0]
    assert cli(d, "work", "begin", "作業")["success"] and saved(sandbox, 0)["price_buy"] == 31
    cli(d, "work", "end")
    until(d, lambda: not blocked(d))
    d.type("x")  # 型に合わない入力は、残せない
    assert cli(d, "work", "begin", "作業")["success"]
    assert blocked(d) and not d.sheet.editor.active and saved(sandbox, 0)["price_buy"] == 31
    cli(d, "work", "end")
    until(d, lambda: not blocked(d))
    d.window.set_system(2)
    d.window.popup.name.setText("?")
    assert cli(d, "work", "begin", "作業")["success"] and d.window.popup is None


def test_command_stops_waiting(drive, sandbox, monkeypatch):
    """答えがなければ CLI は何も書かずに終わり、出していた確認は閉じる。"""
    monkeypatch.setattr(handover, "WAIT", 0.8)
    monkeypatch.setattr(work, "WAIT", 0.8)
    d = drive(sandbox)
    change(d)
    closed = []

    class Box:
        done = closed.append

    def ask(title, text, buttons, detail=""):
        d.window.box = Box
        until(d, lambda: closed)
        d.window.box = None
        return len(buttons) - 1
    d.window.ask = ask
    for args in (SET, ("work", "begin", "作業")):
        closed.clear()
        result = cli(d, *args)
        assert result["errors"][0]["code"] == "SESSION_LOCKED"
        until(d, lambda: closed and not d.window.request)
        assert d.window.session.dirty == {"Item"} and not blocked(d)


def test_screen_that_cannot_answer(drive, sandbox, monkeypatch):
    monkeypatch.setattr(handover, "NOTICE", 0.3)
    d = drive(sandbox)
    change(d)
    d.window.door.stop()
    started = time.monotonic()
    assert cli(d, *SET)["errors"][0]["code"] == "SESSION_LOCKED" and time.monotonic() - started < 5


# ---- AI の作業中


def test_work_blocks_the_screen(drive, sandbox):
    d = drive(sandbox)
    d.open("InventoryItem")
    s = d.open("Item")
    kept = d.window.session.table("InventoryItem").rows
    assert cli(d, "work", "begin", "道具を <b>追加</b>")["data"]["screenOpen"]
    assert blocked(d) and d.window.work_lock.curtain.text.text() == "道具を <b>追加</b>"
    place = s.current
    d.key(K.Key_Down)
    d.type("5")
    d.cell(1, 1)
    QTest.keyClick(d.window, K.Key_N, Qt.KeyboardModifier.ControlModifier)
    assert s.current == place and not s.editor.active and not d.window.session.dirty
    assert cli(d, *SET)["success"] and cli(d, "disable", "Item", "--key", "100101", "--confirm")["success"]
    for _ in range(20):
        d.app.processEvents()
    assert d.values()[1].get("price_buy") != 77  # 途中の状態は示さない
    cli(d, "work", "end")
    until(d, lambda: not blocked(d))
    assert d.values()[1]["price_buy"] == 77 and not s.doc.enabled(0)
    assert d.window.session.table("InventoryItem").rows is kept  # 変わっていないテーブルは読み直さない
    d.key(K.Key_Down)
    assert s.current != place


def end_by_hook(d):
    done = []
    threading.Thread(target=lambda: done.append(subprocess.run(
        [str(ROOT / "tools/end_work.bat"), "claude", "Stop"], input=b"{}", capture_output=True, timeout=30)), daemon=True).start()
    until(d, lambda: done, 30)
    assert done[0].returncode == 0, done[0].stderr


def release(d):
    curtain = d.window.work_lock.curtain
    for button in (curtain.ask, curtain.cancel, curtain.ask, curtain.accept):
        assert button.isVisible()
        QTest.mouseClick(button, LEFT)


@pytest.mark.parametrize("way", [lambda d: cli(d, "work", "end"), end_by_hook, lambda d: age(d.box.root, work.TIMEOUT + 1), release],
                         ids=["end", "hook", "expired", "released"])
def test_every_way_back(drive, sandbox, way):
    d = drive(sandbox)
    d.open("Item")
    assert cli(d, "work", "begin", "作業")["success"] and blocked(d)
    way(d)
    until(d, lambda: not blocked(d))
    result = cli(d, *SET)
    if way is release:
        # 強制解除の後は、作業を始め直すまで書き込めない
        assert "強制解除" in result["errors"][0]["message"]
        assert cli(d, "work", "begin", "再開")["success"] and cli(d, *SET)["success"] and cli(d, "work", "end")["success"]
        until(d, lambda: not blocked(d))
    else:
        assert result["success"] and working.roots() == []
    until(d, lambda: d.values()[1].get("price_buy") == 77)
    change(d)
    d.do("save")
    assert saved(sandbox, 0)["price_buy"] == 250


def test_quiet_work_is_reported(drive, sandbox):
    d = drive(sandbox)
    cli(d, "work", "begin", "作業")
    age(sandbox.root, 150)
    until(d, lambda: "最後の操作から" in d.window.work_lock.curtain.detail.text())
    d.window.close()  # 作業中でも閉じられる
    assert not d.window.isVisible() and work.read(sandbox.root).state == work.ACTIVE
    again = drive(sandbox)
    assert blocked(again)  # 作業中に開くと、止めた状態で始まる
    assert not again.box.run("work", "end")["errors"]
    until(again, lambda: not blocked(again))


# ---- 外部の変更


def test_saved_by_another_process_is_read(drive, sandbox):
    d = drive(sandbox)
    d.open("InventoryItem")
    s = d.open("Item")
    s.select(1, 2)
    d.compose("入力の途中")
    assert sandbox.run(*SET)["success"]
    d.window.check_outside()
    assert s.editor.active and d.values()[1].get("price_buy") != 77  # 入力の途中では読み直さない
    d.key(K.Key_Escape)
    d.window.check_outside()
    assert d.values()[1]["price_buy"] == 77 and s.current == (1, 2) and "アイテム" in d.window.statusBar().currentMessage()
    assert sandbox.run("rename", "InventoryItem", "--to", "Bag")["success"]
    d.window.check_outside()
    assert [t.name for t in d.window.pages()] == ["Item"] and d.window.session.catalog.usable("Bag")


def outside(box):
    """Git などによる、保存の通し番号が変わらない変更。"""
    for name, old, new in (("Item", '"price_buy": 10', '"price_buy": 11'), ("InventoryItem", '"item_id": 100101', '"item_id": 100102')):
        path = box.root / f"Tables/{name}.json"
        text = path.read_text("utf-8")
        assert old in text
        path.write_bytes(text.replace(old, new).encode())


@pytest.fixture
def plain_box(sandbox):
    """正式な書式で保存したプロジェクト。"""
    assert sandbox.run("set", "Item", "--key", "100101", "price_buy=10")["success"]
    assert sandbox.run("set", "InventoryItem", "--rows", "1", "count=3", "--expect-revision",
                       sandbox.run("info", "InventoryItem")["data"]["revision"])["success"]
    return sandbox


@pytest.mark.parametrize("choice", [0, 1, 2])
def test_outside_change_with_unsaved_changes(drive, plain_box, dialogs, choice):
    d = drive(plain_box)
    change(d, row=1)
    outside(plain_box)
    d.answers = [choice]
    d.do("save")
    assert d.asked[-1][0] == "外部での変更"
    if choice == 2:
        assert d.window.session.dirty and saved(plain_box, 0)["price_buy"] == 11
        return
    assert not d.window.session.dirty and not d.window.session.holding
    # 画面で変えていないテーブルの、外部の変更は残る
    assert saved(plain_box, 0, "InventoryItem")["item_id"] == 100102 == d.values("InventoryItem" if d.open("InventoryItem") else None)[0]["item_id"]
    if choice == 1:
        assert saved(plain_box, 0)["price_buy"] == 10 and saved(plain_box, 1)["price_buy"] == 250 and not d.window.session.autosaves()
        assert plain_box.run("undo")["success"] and saved(plain_box, 0)["price_buy"] == 11
        return
    assert d.values("Item")[0]["price_buy"] == 11
    # 捨てた変更は、退避から戻せる
    found = d.window.session.autosaves()
    assert len(found) == 1 and found[0]["baseChanged"]
    dialogs.append(lambda form: form.restore())
    d.do("recovery")
    assert d.window.session.dirty == {"Item"} and d.values("Item")[1]["price_buy"] == 250


def test_broken_project_is_reported_once(drive, sandbox):
    d = drive(sandbox)
    file = sandbox.root / "Demo.tm.json"
    text = file.read_bytes()
    assert sandbox.run(*SET)["success"]
    file.write_bytes(b"{")
    d.window.check_outside()
    d.window.check_outside()
    assert [title for title, _ in d.asked] == ["実行できません"]
    file.write_bytes(text)
    assert sandbox.run("set", "Item", "--key", "100102", "price_buy=78")["success"]
    d.window.check_outside()
    assert d.window.session.table("Item").rows[1]["price_buy"] == 78


# ---- 自動復旧


CRASH = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/ai_temporary/tests"]
from PySide6.QtWidgets import QApplication
from table_master.gui.window import Window
app = QApplication([])
window = Window()
window.show()
window.open_project(sys.argv[2])
window.open_table("Item")
sheet = window.sheet
sheet.write({(1, 1): "強制終了の前"}, "入力")
window.apply([dict(op="RenameTable", table="Storage", to="Chest")], "改名")
window.saver.setInterval(10)
from pathlib import Path
import time
limit = time.monotonic() + 15
while not list(Path(sys.argv[2]).glob(".TableMaster/Autosave/*.zip")) and time.monotonic() < limit:
    app.processEvents()
print("ready", flush=True)
time.sleep(60)
"""


def test_restored_after_a_kill(drive, sandbox, dialogs):
    before = {p.name: p.read_bytes() for p in (sandbox.root / "Tables").rglob("*.json")}
    process = subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", CRASH, str(ROOT), str(sandbox.root)], stdout=subprocess.PIPE)
    try:
        assert process.stdout.readline().strip() == b"ready"
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
    seen = []

    def restore(form):
        seen.append([form.list.topLevelItem(n).text(1) for n in range(form.list.topLevelItemCount())])
        form.restore()
    dialogs.append(restore)
    d = drive(sandbox)
    until(d, lambda: seen)
    assert "Item" in seen[0][0] and "Chest" in seen[0][0]
    assert d.window.session.dirty == {"Item", "Chest", "Storage"} and d.values("Item")[1]["name"] == "強制終了の前"
    assert before == {p.name: p.read_bytes() for p in (sandbox.root / "Tables").rglob("*.json")}  # まだ保存していない
    d.do("undo")
    assert not d.window.session.dirty and d.window.session.catalog.usable("Storage") and d.values("Item")[1]["name"] != "強制終了の前"
    d.do("redo")
    d.do("save")
    assert saved(sandbox, 1)["name"] == "強制終了の前" and "Chest.json" in d.files() and "Storage.json" not in d.files()
    assert not autosaves.listing(sandbox.root) and not sandbox.check()[0]


def test_life_of_stashes(drive, sandbox, dialogs):
    d = drive(sandbox)
    session = d.window.session
    count = lambda: len(autosaves.listing(sandbox.root))
    d.window.autosave()
    assert count() == 0
    for n in range(5):
        change(d, str(n + 1))
        d.window.autosave()
        d.window.autosave()  # 変わっていなければ、増やさない
        session._join()
        assert count() == min(n + 1, autosaves.KEEP)
    for _ in range(5):
        d.do("undo")
    d.window.autosave()
    assert not session.dirty and count() == 0  # 未保存の変更がなくなった
    change(d)
    d.window.autosave()
    d.do("save")
    assert count() == 0
    change(d, "8")
    d.window.autosave()
    d.answers = [1]
    d.window.close()  # 保存しない
    assert count() == 0
    again = drive(sandbox)
    change(again, "9")
    again.window.autosave()
    session = again.window.session
    session._join()
    token = autosaves.listing(sandbox.root)[0]["id"]
    # CLI でも、同じ内容を復元できる
    again.answers = [1]
    session.stashes = []  # 強制終了と同じように、残したまま捨てる
    session.discard()
    again.window.rebuild()
    assert sandbox.run("recover", "--id", token)["success"] and saved(sandbox, 0)["price_buy"] == 9


def test_recovery_can_wait_or_be_dropped(drive, sandbox, dialogs):
    d = drive(sandbox)
    change(d)
    d.window.session.stash(True)
    d.window.session.stashes = []
    d.answers = [1]
    d.window.close()
    seen = []
    dialogs.append(lambda form: (seen.append(1), form.reject()))
    again = drive(sandbox)
    until(again, lambda: seen)
    assert not again.window.session.dirty and len(autosaves.listing(sandbox.root)) == 1

    def drop(form):
        assert isinstance(form, Recovery) and form.discard_button.isEnabled()
        again.answers = [1, 0]
        form.discard()
        assert len(form.items) == 1
        form.discard()
        assert form.items == [] and not form.restore_button.isEnabled()
    dialogs.append(drop)
    again.do("recovery")
    assert autosaves.listing(sandbox.root) == []


def test_interval_is_kept(drive, sandbox):
    d = drive(sandbox)
    assert settings.backup() == 10 and d.window.saver.isActive() and d.window.saver.interval() == 600000
    d.do("backup_0")
    assert settings.backup() == 0 and not d.window.saver.isActive()
    d.do("backup_5")
    assert drive(sandbox).window.saver.interval() == 300000


def test_failed_stash_is_reported(drive, sandbox, monkeypatch):
    d = drive(sandbox)
    change(d)

    def fail(*args):
        raise OSError("書けません")
    monkeypatch.setattr(autosaves, "write", fail)
    d.window.autosave()
    d.window.session._join()
    d.window.check_outside()
    assert "自動退避に失敗" in d.window.statusBar().currentMessage()
    monkeypatch.undo()


# ---- 保存履歴


def test_history(drive, sandbox, dialogs):
    d = drive(sandbox)
    before = d.files()
    change(d)
    d.do("save")
    sandbox.run(*SET, "--message", "調整")
    d.window.check_outside()
    change(d, "5", name="InventoryItem", column="count")
    after = None

    def walk(form):
        nonlocal after
        assert isinstance(form, History)
        rows = [[form.list.topLevelItem(n).text(c) for c in (0, 2, 3, 5)] for n in range(form.list.topLevelItemCount())]
        assert rows == [["保存済み", "画面", "保存", ""], ["保存済み", "AI（CLI）", "値の変更", "調整"], ["保存済み", "画面", "保存", ""]]
        after = d.files()
        for _ in range(3):
            form.undo_button.click()
        assert d.files() == before and not form.undo_button.isEnabled() and d.values("Item")[1].get("price_buy") != 77
        for _ in range(3):
            form.redo_button.click()
        assert d.files() == after and not form.redo_button.isEnabled() and d.values("Item")[1]["price_buy"] == 77
    dialogs.append(walk)
    d.answers = [0]
    d.do("history")
    assert after and d.asked[-1][0] == "保存履歴"


# ---- エクスポート


def test_export_matches_the_command(drive, sandbox, dialogs):
    d = drive(sandbox)
    change(d)
    d.answers = [1]
    d.do("export")  # 保存を取り消したら、進まない
    assert not (sandbox.root / "Output").exists()

    def run(form):
        assert isinstance(form, Export)
        form.folders["server"].setText("")
        form.finish()
        assert "指定してください" in form.notice.text() and not form.result()
        form.folders["server"].setText(form.folders["client"].text())
        form.finish()
        assert "別のフォルダ" in form.notice.text()
        form.folders["server"].setText("../Server")
        form.compress.click()
        d.answers = [1]
        form.finish()
        assert form.result()
    dialogs.append(run)
    d.answers = [0]
    d.do("export")
    assert not d.window.session.dirty and d.asked[-1][0] == "エクスポート" and "出力しました" in d.asked[-1][1]
    options = json.loads((sandbox.root / "Demo.tm.json").read_text("utf-8"))["export"]
    assert options["server"] == "../Server" and options["compress"] is False
    names = {"Demo.tmb", "Schema.json", "Format.md", "Expected.json"}
    folders = [sandbox.root / "Output/Client", sandbox.root.parent / "Server"]
    made = [{p.name: p.read_bytes() for p in folder.iterdir()} for folder in folders]
    assert all(set(files) == names for files in made)
    result = sandbox.run("export")
    assert result["success"] and result["data"]["changedFiles"] == []
    # 設定を変えなければ、保存履歴は増えない
    count = d.window.session.history()["undoCount"]
    dialogs.append(lambda form: (form.targets["client"].click(), d.answers.append(1), form.finish()))
    d.do("export")
    assert d.window.session.history()["undoCount"] == count and "クライアント" not in d.asked[-1][1]


def test_export_errors_are_listed(drive, sandbox, dialogs):
    d = drive(sandbox)
    d.window.inspection.fold.setChecked(False)
    change(d, "999", name="InventoryItem", column="item_id")
    dialogs.append(lambda form: form.finish())
    d.answers = [0]
    d.do("export")
    assert d.asked[-1][0] == "エクスポートできません" and not (sandbox.root / "Output").exists()
    panel = d.window.inspection
    assert panel.fold.isChecked() and panel.whole.isChecked() and panel.model.items[0][0].code == "BROKEN_REFERENCE"


# ---- ローカライズ対象の一覧


def test_texts(drive, sandbox, dialogs):
    d = drive(sandbox)
    d.open("Item")
    d.sheet.select(0, d.column("name"))
    d.compose("上薬草")
    d.key(K.Key_Return)
    d.open("InventoryItem")

    def look(form):
        assert isinstance(form, Texts)
        rows = [item[0] for item in form.model.items]
        assert ("Item", "100101", "name", "上薬草") in rows and all(row[0] == "Item" for row in rows if row[2] == "name")
        assert not any("100103" in row[1] for row in rows)  # 無効なレコードは、出力しないので示さない
        form.search.setText("上ヤ")
        assert form.model.rowCount() == 0
        form.search.setText("上薬")
        assert form.model.rowCount() == 1
        form.copy()
        assert clipboard.fetch() == [["Item", "100101", "name", "上薬草"]]
        form.list.selectRow(0)
        form.go()
    dialogs.append(look)
    d.do("texts")
    assert d.window.tab.name == "Item" and d.sheet.current == (0, d.column("name"))
