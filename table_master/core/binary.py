"""バイナリの構成。documents/05-BinaryFormat.md に従う。

エンジンや言語に依存しない形式とする。ここでは、出力するものだけに絞った ExportTable を受け取る。
"""

from dataclasses import dataclass
import hashlib
import struct
import zlib

from . import types
from .problem import Problem

TYPES = {name: number for number, name in enumerate(types.TYPES, 1)}
# 格納の形の番号から、struct の記号を得る
FORMS = {1: "B", 2: "b", 3: "H", 4: "h", 5: "I", 6: "i", 7: "Q", 8: "q", 9: "f", 10: "d"}
NOTHING = 0xFFFFFFFF
HEADER = struct.Struct("<4sHBBIIII32sII")


@dataclass
class ExportColumn:
    name: str
    type: str
    nullable: bool
    length: int  # 配列でなければ 0
    values: list  # レコードの順の値。配列なら、値の一覧の一覧


@dataclass
class ExportKey:
    name: str  # プライマリーキーは空
    unique: bool
    columns: tuple  # カラムの番号


@dataclass
class ExportTable:
    name: str
    single: bool
    count: int
    columns: list
    keys: list


def text_order(text):
    return text.encode()


def narrow(values):
    """整数がすべて収まる、最小の格納の形。"""
    low, high = (min(values), max(values)) if values else (0, 0)
    if low >= 0:
        return next(form for form, bits in ((1, 8), (3, 16), (5, 32), (7, 64)) if high < 1 << bits)
    return next(form for form, bits in ((2, 7), (4, 15), (6, 31), (8, 63)) if -(1 << bits) <= low and high < 1 << bits)


def comparable(column):
    """キーの大小を比べるための値。文字列は、UTF-8 のバイト列で比べる。"""
    if column.type == "string":
        return [None if v is None else v.encode() for v in column.values]
    return column.values


def order(table, key):
    """キーの昇順に並べた、レコードの番号。同じ値の中では、元の順とする。"""
    parts = [comparable(table.columns[number]) for number in key.columns]
    values = parts[0] if len(parts) == 1 else list(zip(*parts))
    return sorted(range(table.count), key=values.__getitem__)


def arrange(table):
    """レコードを、プライマリーキーの昇順に並べ替える。"""
    if table.keys and not table.keys[0].name:
        numbers = order(table, table.keys[0])
        for column in table.columns:
            column.values = [column.values[n] for n in numbers]


def definition_hash(tables):
    """読み込むコードとの食い違いを見つけるための、定義のハッシュ。"""
    lines = []
    for table in tables:
        lines.append(("table", table.name, "single" if table.single else "multiple"))
        lines += [("column", c.name, c.type, str(int(c.nullable)), str(c.length)) for c in table.columns]
        lines += [("key", k.name, str(int(k.unique)), ",".join(table.columns[n].name for n in k.columns)) for k in table.keys]
    return hashlib.sha256("".join("\t".join(line) + "\n" for line in lines).encode()).digest()


class Body:
    def __init__(self):
        self.data = bytearray(16)

    def put(self, data):
        """8 の倍数の位置に加え、その位置を返す。"""
        self.data += bytes(-len(self.data) % 8)
        place = len(self.data)
        if place + len(data) >= NOTHING:
            raise Problem("SCALE_EXCEEDED", "データが大きすぎて、出力できません。4 GiB 未満にしてください。")
        self.data += data
        return place

    def numbers(self, values, form):
        return self.put(struct.pack(f"<{len(values)}{FORMS[form]}", *values))


def flat(column):
    return [v for values in column.values for v in values] if column.length else column.values


def build(tables):
    """圧縮する前の本体。tables は名前の順で、レコードはキーの順に並んでいること。"""
    texts = set()
    for table in tables:
        texts.add(table.name)
        texts.update(c.name for c in table.columns)
        texts.update(k.name for k in table.keys if k.name)
        for column in table.columns:
            if column.type == "string":
                texts.update(flat(column))
    texts.discard(None)
    raw = sorted(map(str.encode, texts))
    index, ends, body = {data.decode(): n for n, data in enumerate(raw)}, [0], Body()
    for data in raw:
        ends.append(ends[-1] + len(data))
    places = [len(raw), body.numbers(ends, 5) if ends[-1] < NOTHING else 0, body.put(b"".join(raw))]
    directory = b"".join(_table(body, index, table) for table in tables)
    struct.pack_into("<4I", body.data, 0, *places, body.put(directory))
    body.put(b"")
    return bytes(body.data)


def _table(body, index, table):
    columns, keys = b"", b""
    for column in table.columns:
        columns += _column(body, index, column)
    for key in table.keys:
        parts, form, search = body.numbers(key.columns, 5), 0, NOTHING
        if key.name:
            numbers = order(table, key)
            form = narrow(numbers)
            search = body.numbers(numbers, form)
        keys += struct.pack("<IBBHIIII", index[key.name] if key.name else NOTHING, (not key.name) | key.unique << 1, form, 0,
                            len(key.columns), parts, search, 0)
    return struct.pack("<8I", index[table.name], table.count, len(table.columns), body.put(columns), len(table.keys), body.put(keys), 0, 0)


def _column(body, index, column):
    values, missing = flat(column), NOTHING
    blank = [n for n, v in enumerate(values) if v is None]
    if column.type == "string":
        values = [0 if v is None else index[v] for v in values]
    elif column.type == "char":
        values = [0 if v is None else ord(v) for v in values]
    elif blank:
        values = [0 if v is None else v for v in values]
    form = dict(float=9, double=10).get(column.type) or narrow(values)
    place = body.numbers(values, form)
    if blank:
        bits = bytearray((len(values) + 7) // 8)
        for n in blank:
            bits[n >> 3] |= 1 << (n & 7)
        missing = body.put(bits)
    return struct.pack("<IBBBBIIII", index[column.name], TYPES[column.type], form, int(column.nullable), 0, column.length, place, missing, 0)


def pack(body, digest, count, compress=True):
    """ヘッダーを付けたファイルの内容。圧縮しても小さくならなければ、圧縮しない。"""
    stored, method = body, 0
    if compress and len(packed := zlib.compress(body, 9)) < len(body):
        stored, method = packed, 1
    return HEADER.pack(b"TMTB", 1, method, 0, HEADER.size, len(stored), len(body), zlib.crc32(body), digest, count, 0) + stored


def round_float(value):
    """float の、32 ビットに丸めた値。"""
    return struct.unpack("<f", struct.pack("<f", value))[0]
