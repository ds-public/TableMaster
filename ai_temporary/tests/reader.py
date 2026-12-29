"""試験用の読み込み処理。documents/05-BinaryFormat.md だけを基に作り、書き出しの処理は使わない。"""

import struct
import zlib

STORE = {1: "B", 2: "b", 3: "H", 4: "h", 5: "I", 6: "i", 7: "Q", 8: "q", 9: "f", 10: "d"}
BOOL, CHAR, STRING = 1, 10, 13
NONE = 0xFFFFFFFF


class Reader:
    def __init__(self, blob):
        magic, version, method, cipher, head, size, whole, crc, digest, count, _ = struct.unpack_from("<4sHBBIIII32sII", blob)
        assert magic == b"TMTB" and version == 1 and cipher == 0 and head == 64 and len(blob) == head + size
        self.method, self.hash = method, digest.hex()
        self.body = zlib.decompress(blob[head:]) if method == 1 else blob[head:]
        assert len(self.body) == whole and zlib.crc32(self.body) == crc
        self.count, self.offsets, self.texts, directory = struct.unpack_from("<4I", self.body)
        self.names, self.tables = [], {}
        for i in range(count):
            name, rows, columns, column, keys, key, *_ = struct.unpack_from("<8I", self.body, directory + i * 32)
            self.names.append(self.text(name))
            self.tables[self.names[-1]] = (rows, [struct.unpack_from("<IBBBBIIII", self.body, column + j * 24) for j in range(columns)],
                                           [struct.unpack_from("<IBBBBIIII", self.body, key + j * 24) for j in range(keys)])

    def raw_text(self, i):
        start, end = struct.unpack_from("<2I", self.body, self.offsets + i * 4)
        return self.body[self.texts + start:self.texts + end]

    def text(self, i):
        return self.raw_text(i).decode()

    def find_text(self, text):
        low, high = 0, self.count
        while low < high:
            middle = (low + high) // 2
            low, high = (middle + 1, high) if self.raw_text(middle) < text.encode() else (low, middle)
        return low if low < self.count and self.text(low) == text else None

    def number(self, form, place, i):
        kind = "<" + STORE[form]
        return struct.unpack_from(kind, self.body, place + i * struct.calcsize(kind))[0]

    def value(self, column, i):
        if column[7] != NONE and self.body[column[7] + i // 8] >> i % 8 & 1:
            return None
        value = self.number(column[2], column[6], i)
        return {BOOL: bool, CHAR: chr, STRING: self.text}.get(column[1], lambda v: v)(value)

    def row(self, name, r):
        return {self.text(c[0]): [self.value(c, r * c[5] + i) for i in range(c[5])] if c[5] else self.value(c, r) for c in self.tables[name][1]}

    def find(self, name, key, values):
        rows, columns, keys = self.tables[name]
        found = next(k for k in keys if (k[0] == NONE if key == "" else k[0] != NONE and self.text(k[0]) == key))
        parts = [columns[struct.unpack_from("<I", self.body, found[6] + i * 4)[0]] for i in range(found[5])]
        wanted = [self.find_text(v) if c[1] == STRING else ord(v) if c[1] == CHAR else int(v) for c, v in zip(parts, values)]
        if None in wanted:
            return []
        at = (lambda i: i) if found[7] == NONE else lambda i: self.number(found[2], found[7], i)
        key_at = lambda i: [self.number(c[2], c[6], at(i)) for c in parts]
        low, high = 0, rows
        while low < high:
            middle = (low + high) // 2
            low, high = (middle + 1, high) if key_at(middle) < wanted else (low, middle)
        result = []
        while low < rows and key_at(low) == wanted:
            result.append(at(low))
            low += 1
        return result
