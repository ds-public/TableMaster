"""全試験を、ファイルごとに分けて同時に実行する。引数は pytest に渡す（-k は使えない）。

個人設定の保存先は、conftest.py が試験ごとに分ける。作業ファイルは ai_temporary/work に置き、すべて通れば消す。
"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "ai_temporary" / "tests"
WORK = ROOT / "ai_temporary" / "work"
# 時間のかかるファイルを、-k の条件で、重なりも漏れもなく分ける。先に始めて、全体を早く終える
SPLIT = {
    "test_saving.py": ("kill_at_every and apply", "kill_at_every and undo", "not kill_at_every"),
    "test_export.py": ("csharp", "not csharp"),
    "test_environment.py": ("wrapper", "not wrapper"),
    "test_gui_definitions.py": ("kept or every or popup", "not (kept or every or popup)"),
    "test_gui_sharing.py": ("choices or way_back or outside", "not (choices or way_back or outside)"),
    "test_groups.py": ("nest", "not nest and (titles or move or old or undo or save)", "not (nest or titles or move or old or undo or save)"),
    "test_gui.py": ("copy or row or same or typing", "not (copy or row or same or typing)"),
}


def main():
    start = perf_counter()
    WORK.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="tests_", dir=WORK))

    def run(part):
        file, title, chosen = part
        command = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", f"ai_temporary/tests/{file}", f"--basetemp={work / title}",
                   "-o", f"cache_dir={work / (title + '_cache')}", *chosen, *sys.argv[1:]]
        done = subprocess.run(command, cwd=ROOT, env=dict(QT_QPA_PLATFORM="offscreen") | os.environ,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return title, done.returncode, done.stdout.decode("utf-8", "replace")

    failed = 0
    parts = [(file, f"{Path(file).stem}_{n}", ["-k", chosen]) for file, group in SPLIT.items() for n, chosen in enumerate(group, 1)]
    parts += [(file.name, file.stem, []) for file in sorted(TESTS.glob("test_*.py")) if file.name not in SPLIT]
    with ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) // 3))) as pool:
        for name, code, text in pool.map(run, parts):
            # 5 は、引数で絞った結果、対象の試験がなかったもの
            failed += code not in (0, 5)
            if code not in (0, 5):
                print(text)
            print(f"{'OK' if code in (0, 5) else 'NG'}  {name}  {(text.strip().splitlines() or ['出力なし'])[-1]}", flush=True)
    print(f"所要時間 {perf_counter() - start:.0f} 秒")
    if not failed:
        shutil.rmtree(work, ignore_errors=True)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
