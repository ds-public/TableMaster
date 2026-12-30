"""アプリのアイコンの PNG から、同じ場所にショートカット用の .ico を作る。PNG を変えたら実行する。"""

from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

SOURCE = Path(__file__).resolve().parents[2] / "table_master/gui/table_master.png"
SIZES = (16, 24, 32, 48, 64, 96, 128, 256)


def scaled(image, size):
    """整数倍はぼかさずに拡大する。割り切れない寸法は、整数倍に拡大してから平均して縮める。"""
    side = image.width()
    if size % side:
        large = next(n for n in range(side, side * size + 1, side) if n >= size and n % size == 0)
        image = image.scaled(large, large, mode=Qt.TransformationMode.FastTransformation)
        return image.scaled(size, size, mode=Qt.TransformationMode.SmoothTransformation)
    return image.scaled(size, size, mode=Qt.TransformationMode.FastTransformation)


def png(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.convertToFormat(QImage.Format.Format_ARGB32).save(buffer, "PNG")
    return bytes(buffer.data())


def make(source):
    image = QImage(str(source))
    assert not image.isNull() and image.width() == image.height()
    parts = [png(scaled(image, size)) for size in SIZES]
    head, place = struct.pack("<3H", 0, 1, len(parts)), 6 + 16 * len(parts)
    for size, part in zip(SIZES, parts):
        # 256 は 0 と書く決まり
        head += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(part), place)
        place += len(part)
    return head + b"".join(parts)


if __name__ == "__main__":
    SOURCE.with_suffix(".ico").write_bytes(make(SOURCE))
