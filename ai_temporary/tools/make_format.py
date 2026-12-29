"""documents/05-BinaryFormat.md から、共通コードの Format.md を作る。仕様書を変えたら実行する。"""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "table_master/schema/Format.md"


def make():
    """例の章だけを除き、章の番号を詰める。"""
    parts = re.split(r"(?m)^(?=## )", (ROOT / "documents/05-BinaryFormat.md").read_text("utf-8"))
    kept = [part for part in parts if not part.startswith("## 8.")]
    return "".join(re.sub(r"^## (9|10)\.", lambda m: f"## {int(m[1]) - 1}.", part) for part in kept).encode()


if __name__ == "__main__":
    TARGET.write_bytes(make())
