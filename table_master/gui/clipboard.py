"""表のコピーと貼り付け。Excel と同じ、タブ区切りの文字で受け渡す。"""

import ctypes
import json
import time

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

# 空欄と長さ 0 の文字列の区別と、改行の種類を保つための、このツールだけの形式
EXACT = "application/x-tablemaster-cells"
UNICODE_TEXT, MOVEABLE = 13, 2


def write(lines, end="\n"):
    """文字の表を、end で行を区切ったタブ区切りにする。タブか改行を含むものと、" で始まるものは、" で囲む。"""
    def cell(text):
        return '"' + text.replace('"', '""') + '"' if text[:1] == '"' or any(c in text for c in "\t\n\r") else text
    return "".join("\t".join(map(cell, line)) + end for line in lines)


def read(text):
    """タブ区切りの文字を、文字の表にする。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines, line, place = [], [], 0
    while place < len(text):
        found = _quoted(text, place) if text[place] == '"' else None
        if found:
            value, place = found
        else:
            end = min((n for n in (text.find("\t", place), text.find("\n", place)) if n >= 0), default=len(text))
            value, place = text[place:end], end
        line.append(value)
        if place < len(text) and text[place] == "\t":
            place += 1
            if place == len(text):
                line.append("")
            continue
        lines.append(line)
        line, place = [], place + 1
    if line:
        lines.append(line)
    width = max(map(len, lines), default=0)
    return [each + [""] * (width - len(each)) for each in lines]


def _quoted(text, start):
    """" で囲んだセルの（内容、次の位置）。Excel が囲まずに書いた、" で始まる文字なら None。"""
    parts, place = [], start + 1
    while (end := text.find('"', place)) >= 0:
        parts.append(text[place:end])
        if text[end + 1:end + 2] == '"':
            parts.append('"')
            place = end + 2
            continue
        if text[end + 1:end + 2] not in ("", "\t", "\n"):
            return None
        value = "".join(parts)
        return (value, end + 1) if any(c in value for c in '"\t\n') else None
    return None


def store(lines, exact):
    """lines は Excel に渡す文字、exact はこのツールに貼り付けるときの文字の表。"""
    raw = json.dumps(exact).encode()
    if QGuiApplication.platformName() == "windows" and _store_windows(write(lines, "\r\n"), raw):
        return
    data = QMimeData()
    data.setText(write(lines))
    data.setData(EXACT, raw)
    QApplication.clipboard().setMimeData(data)


def _store_windows(text, raw):
    """Qt はセルの中の改行も CRLF に変え、Excel のセルに余分な CR が残るため、Windows の機能で直接書く。"""
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    pointer = ctypes.c_void_p
    for function, result, arguments in (
            (kernel.GlobalAlloc, pointer, (ctypes.c_uint, ctypes.c_size_t)), (kernel.GlobalLock, pointer, (pointer,)),
            (kernel.GlobalUnlock, ctypes.c_int, (pointer,)), (kernel.GlobalFree, pointer, (pointer,)),
            (user.OpenClipboard, ctypes.c_int, (pointer,)), (user.SetClipboardData, pointer, (ctypes.c_uint, pointer)),
            (user.RegisterClipboardFormatW, ctypes.c_uint, (ctypes.c_wchar_p,))):
        function.restype, function.argtypes = result, arguments
    window = QApplication.activeWindow() or next(iter(QApplication.topLevelWidgets()), None)
    for _ in range(10):
        # ほかのアプリが一時的に使っている場合がある
        if user.OpenClipboard(int(window.winId()) if window else None):
            break
        time.sleep(0.02)
    else:
        return False
    try:
        user.EmptyClipboard()
        done = True
        for kind, data in ((UNICODE_TEXT, text.encode("utf-16-le", "surrogatepass") + b"\0\0"),
                           (user.RegisterClipboardFormatW(EXACT), raw)):
            memory = kernel.GlobalAlloc(MOVEABLE, len(data))
            place = memory and kernel.GlobalLock(memory)
            if not place:
                return False
            ctypes.memmove(place, data, len(data))
            kernel.GlobalUnlock(memory)
            if not user.SetClipboardData(kind, memory):
                kernel.GlobalFree(memory)
                done = False
        return done
    finally:
        user.CloseClipboard()


def fetch():
    """クリップボードの、文字の表。なければ空。"""
    data = QApplication.clipboard().mimeData()
    if data is None:
        return []
    if data.hasFormat(EXACT):
        try:
            return json.loads(bytes(data.data(EXACT)).rstrip(b"\0"))
        except ValueError:
            pass
    return read(data.text()) if data.hasText() else []
