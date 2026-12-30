"""What docpdf reads from Word's older files (.doc, .dot), and from the wrapper Word puts around a locked .docx.

Both are "compound files": a small file system inside one file, with a list of named streams. docpdf reads that list
and the start of Word's own stream, whose fixed places say whether the file is locked and how many comments it
has. [MS-CFB] and [MS-DOC] describe them.
"""

from __future__ import annotations

import struct
from itertools import islice
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENTRY = 128  # bytes per name in the list of streams
_SMALL = 64  # bytes per small block
_END = 0xFFFFFFFA  # this and above: no block

_LOCKED = 0x0100  # in the flags at 0x0A
_WORD_97 = 0x00C1  # the first version with these places
_COMMENTS = 0xBE  # the size of the list of places where comments stand
_COMMENT = 34  # bytes per comment in it, and four more at the end


class CompoundFile:
    """Its streams, each with its first block and its size. A stream under 4 KB lies in small blocks of its own."""

    def __init__(self, f) -> None:
        self._f = f
        self.streams: Dict[str, Tuple[int, int]] = {}
        f.seek(0)
        head = f.read(512)
        if len(head) < 512 or not head.startswith(MAGIC):
            return
        self._size = 1 << struct.unpack_from("<H", head, 30)[0]
        if self._size not in (512, 4096):
            return
        self._limit = struct.unpack_from("<I", head, 56)[0]
        self._small_table = struct.unpack_from("<I", head, 60)[0]
        self._tables = [t for t in struct.unpack_from("<109I", head, 76) if t < _END]
        more = struct.unpack_from("<I", head, 68)[0]  # a big file has more tables than the head has room for
        seen = set()
        while more < _END and more not in seen:
            seen.add(more)
            block = self._block(more)
            numbers = struct.unpack(f"<{len(block) // 4}I", block[: len(block) // 4 * 4])
            self._tables += [t for t in numbers[:-1] if t < _END]
            more = numbers[-1] if len(block) == self._size else _END
        names = b"".join(map(self._block, self._chain(struct.unpack_from("<I", head, 48)[0])))
        for at in range(0, len(names) - _ENTRY + 1, _ENTRY):
            length = struct.unpack_from("<H", names, at + 64)[0]
            if 2 <= length <= 64:
                name = names[at : at + length - 2].decode("utf-16-le", errors="replace")
                self.streams[name] = struct.unpack_from("<II", names, at + 116)

    def _block(self, number: int) -> bytes:
        self._f.seek((number + 1) * self._size)
        return self._f.read(self._size)

    def _next(self, number: int) -> int:
        table, place = divmod(number, self._size // 4)
        if table >= len(self._tables):
            return _END
        block = self._block(self._tables[table])
        return struct.unpack_from("<I", block, place * 4)[0] if len(block) == self._size else _END

    def _chain(self, number: int) -> Iterator[int]:
        """A stream's blocks in their order. A damaged file can point in a circle, so none comes twice."""
        seen = set()
        while number < _END and number not in seen:
            seen.add(number)
            yield number
            number = self._next(number)

    def start(self, name: str, length: int) -> bytes:
        """The first bytes of a stream."""
        number, size = self.streams.get(name, (_END, 0))
        if number >= _END:
            return b""
        if size >= self._limit:
            count = -(-length // self._size)
            return b"".join(self._block(n) for n in islice(self._chain(number), count))[:length]
        root = list(self._chain(self.streams.get("Root Entry", (_END, 0))[0]))  # which holds the small blocks
        table = b"".join(map(self._block, self._chain(self._small_table)))
        found = b""
        while number * 4 + 4 <= len(table) and len(found) < length:
            block, place = divmod(number * _SMALL, self._size)
            if block >= len(root):
                break
            found += self._block(root[block])[place : place + _SMALL]
            number = struct.unpack_from("<I", table, number * 4)[0]
        return found[:length]


def _word(path: Path) -> bytes:
    """The start of Word's own stream, or nothing when this isn't a file from Word 97 or later."""
    with path.open("rb") as f:
        start = CompoundFile(f).start("WordDocument", 512)
    if len(start) < 512 or struct.unpack_from("<H", start, 0)[0] != 0xA5EC:
        return b""
    return start if struct.unpack_from("<H", start, 2)[0] >= _WORD_97 else b""


def is_locked(path: Path) -> bool:
    with path.open("rb") as f:
        if "EncryptedPackage" in CompoundFile(f).streams:  # a .docx inside
            return True
    start = _word(path)
    return bool(start) and bool(struct.unpack_from("<H", start, 0x0A)[0] & _LOCKED)


def count_comments(path: Path) -> Optional[int]:
    """How many comments a .doc has, or None when docpdf can't tell."""
    start = _word(path)
    if not start:
        return None
    size = struct.unpack_from("<I", start, _COMMENTS)[0]
    if size == 0:
        return 0
    number, rest = divmod(size - 4, _COMMENT)
    return number if rest == 0 else None
