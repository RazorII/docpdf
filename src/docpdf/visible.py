"""Text that is in the PDF but that nobody can see: off the page, or under a picture or an opaque area.

A converter can print a text box below the page edge, or the start of a title under the logo beside it. The words are
in the file, so a search finds them and the missing-text check is satisfied, and yet they're lost to the reader. This
module follows the drawing of each page and notes where every character stands and what is drawn over it later. The
missing-text check then runs again on the characters that are left.

It only counts what surely covers: whole pictures without transparency, and filled rectangles that are fully opaque.
A character is judged by its middle. Text cut off by a clip isn't counted, because docpdf knows a clip only by its outer
box. For the same reason nothing drawn inside a clip of another shape, like a round photo, counts as a cover.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .evidence import Said, missing_paragraphs, normalise
from .reread import _characters, _codes

Matrix = Tuple[float, float, float, float, float, float]
Box = Tuple[float, float, float, float]

_SAME: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_SQUARE = ((0, 0), (1, 0), (1, 1), (0, 1))
_STRIP = 20  # points. Characters are kept in strips of this height, so a rectangle is compared with few of them
_SMALLEST = 3  # points. A rectangle narrower or lower than that is a line, not a cover
_MOST = 5_000_000  # characters and drawings in a file, before docpdf gives up on it
_PARTS = 50  # parts of one path
_DEEPEST = 20  # drawings inside drawings


def hidden_paragraphs(paragraphs: List[List[str]], pdf_text: str, path: Path, said: Said = Said()) -> List[List[str]]:
    """The paragraphs that are in the PDF's text, but not among the characters a reader can see.

    Raises what pypdf raises, or ValueError, when a page can't be followed.
    """
    every, visible = read_visible(path)
    if every == visible:
        return []
    absent = {id(p) for p in missing_paragraphs(paragraphs, pdf_text, said)}  # reported as missing already
    unseen = missing_paragraphs([p for p in paragraphs if id(p) not in absent], visible, said)
    # Some fonts don't list their characters, so this reading can lack words that are on the page for all to see.
    unread = {id(p) for p in missing_paragraphs(unseen, every, said)}
    return [p for p in unseen if id(p) not in unread]


def read_visible(path: Path) -> Tuple[str, str]:
    """All characters the PDF draws, and those a reader can see. Both as letters and digits only."""
    from pypdf import PdfReader

    walk = _Walk(PdfReader(str(path)))
    pages = [walk.page(page) for page in walk.reader.pages]
    return normalise(" ".join(every for every, _ in pages)), normalise(" ".join(seen for _, seen in pages))


def _times(a: Matrix, b: Matrix) -> Matrix:
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


def _at(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _around(points) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _shared(a: Optional[Box], b: Box) -> Box:
    return b if a is None else (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def _is_upright(points) -> bool:
    """Whether a line through these points draws one rectangle that isn't turned.

    LibreOffice starts a box in the middle of an edge, so there can be more points than corners. What counts is that
    the area inside is the whole of the box around it.
    """
    left, low, right, high = _around(points)
    area = sum(x * to_y - to_x * y for (x, y), (to_x, to_y) in zip(points, [*points[1:], points[0]])) / 2
    whole = (right - left) * (high - low)
    return whole > 0 and abs(abs(area) - whole) <= 0.1 * (right - left + high - low)


def _rectangles(path) -> List[Box]:
    """The rectangles a path is made of. None at all when one part is something else, or when two of them touch.

    A rectangle inside another can be a hole, and then what is under it shows.
    """
    parts = [part for part in path if len(part) > 1]
    if len(parts) > _PARTS or not all(None not in part and _is_upright(part) for part in parts):
        return []
    boxes = [_around(part) for part in parts]
    for i, a in enumerate(boxes):
        for b in boxes[:i]:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                return []
    return boxes


class _Font:
    """What each code of a font stands for, and how wide it is."""

    def __init__(self, font) -> None:
        self.characters, self.bytes = _characters(font)
        self.widths: Dict[int, float] = {}
        self.usual = 500.0
        self.scale = 0.001
        if font.get("/Subtype") == "/Type0":
            if not self.characters:
                self.bytes = 2
            below = font["/DescendantFonts"].get_object()[0].get_object()
            self.usual = float(below.get("/DW", 1000))
            self._listed(below["/W"].get_object() if "/W" in below else [])
        else:
            if font.get("/Subtype") == "/Type3":
                self.scale = float(font["/FontMatrix"].get_object()[0])
            first = int(font.get("/FirstChar", 0))
            for i, width in enumerate(font["/Widths"].get_object() if "/Widths" in font else []):
                self.widths[first + i] = float(width.get_object())

    def _listed(self, table) -> None:
        i = 0
        while i + 1 < len(table):
            first, second = int(table[i].get_object()), table[i + 1].get_object()
            if isinstance(second, list):
                for n, width in enumerate(second):
                    self.widths[first + n] = float(width.get_object())
                i += 2
            elif i + 2 < len(table):
                width = float(table[i + 2].get_object())
                self.widths.update((code, width) for code in range(first, min(int(second), first + 0xFFFF) + 1))
                i += 3
            else:
                break


class _Character:
    __slots__ = ("text", "x", "y", "covered")

    def __init__(self, text: str, x: float, y: float) -> None:
        self.text, self.x, self.y, self.covered = text, x, y, False


class _State:
    """The part of the drawing state that decides where characters stand and what covers them."""

    __slots__ = ("matrix", "clip", "font", "size", "apart", "word", "stretch", "leading", "rise", "mode", "alpha",
                 "masked", "blended", "patterned", "rough", "faint")

    def __init__(self, matrix: Matrix, clip: Optional[Box]) -> None:
        self.matrix, self.clip = matrix, clip
        self.font: Optional[_Font] = None
        self.size = self.apart = self.word = self.leading = self.rise = 0.0
        self.stretch = self.alpha = 1.0
        self.mode = 0
        self.masked = self.blended = self.patterned = False
        self.rough = False  # clipped to something else than an upright rectangle
        self.faint = False  # inside a drawing that is see-through as a whole

    def copy(self) -> "_State":
        new = _State.__new__(_State)
        for name in _State.__slots__:
            setattr(new, name, getattr(self, name))
        return new

    @property
    def opaque(self) -> bool:
        return self.alpha >= 0.99 and not (self.masked or self.blended or self.faint or self.rough)


class _Walk:
    def __init__(self, reader) -> None:
        self.reader = reader
        self.fonts: Dict[int, tuple] = {}
        self.room = _MOST
        self.drawn: List[_Character] = []
        self.strips: Dict[int, List[_Character]] = {}

    def page(self, page) -> Tuple[str, str]:
        """The page's characters in the order they're drawn: all of them, and those a reader can see."""
        self.drawn, self.strips = [], {}
        contents = page.get_contents()
        if contents is not None:
            self._run(contents, page.get("/Resources"), _State(_SAME, None), 0)
        media, crop = page.mediabox, page.cropbox
        left, low = max(float(media.left), float(crop.left)), max(float(media.bottom), float(crop.bottom))
        right, high = min(float(media.right), float(crop.right)), min(float(media.top), float(crop.top))
        seen = (c.text for c in self.drawn if not c.covered and left <= c.x <= right and low <= c.y <= high)
        return "".join(c.text for c in self.drawn), "".join(seen)

    def _spend(self, amount: int = 1) -> None:
        self.room -= amount
        if self.room < 0:
            raise ValueError("more drawn in it than docpdf can follow")

    def _run(self, contents, resources, state: _State, depth: int) -> None:
        from pypdf.generic import ContentStream

        resources = resources.get_object() if resources is not None else {}
        named = {
            kind: (resources[kind].get_object() if kind in resources else {})
            for kind in ("/Font", "/XObject", "/ExtGState")
        }
        saved: List[_State] = []
        text = line = _SAME
        path: list = []
        clips = False
        for operands, operator in ContentStream(contents, self.reader).operations:
            if operator == b"q":
                saved.append(state.copy())
            elif operator == b"Q":
                state = saved.pop() if saved else state
            elif operator == b"cm":
                state.matrix = _times(tuple(map(float, operands)), state.matrix)
            elif operator == b"BT":
                text = line = _SAME
            elif operator == b"Tf":
                state.font, state.size = self._font(named["/Font"], operands[0]), float(operands[1])
            elif operator == b"Tm":
                text = line = tuple(map(float, operands))
            elif operator in (b"Td", b"TD"):
                if operator == b"TD":
                    state.leading = -float(operands[1])
                text = line = _times((1, 0, 0, 1, float(operands[0]), float(operands[1])), line)
            elif operator == b"T*":
                text = line = _times((1, 0, 0, 1, 0, -state.leading), line)
            elif operator == b"Tc":
                state.apart = float(operands[0])
            elif operator == b"Tw":
                state.word = float(operands[0])
            elif operator == b"Tz":
                state.stretch = float(operands[0]) / 100
            elif operator == b"TL":
                state.leading = float(operands[0])
            elif operator == b"Ts":
                state.rise = float(operands[0])
            elif operator == b"Tr":
                state.mode = int(operands[0])
            elif operator in (b"Tj", b"TJ", b"'", b'"'):
                if operator in (b"'", b'"'):
                    text = line = _times((1, 0, 0, 1, 0, -state.leading), line)
                if operator == b'"':
                    state.word, state.apart = float(operands[0]), float(operands[1])
                text = self._show(operands[0] if operator == b"TJ" else [operands[-1]], state, text)
            elif operator == b"m" or operator == b"l":
                if operator == b"m" or not path:
                    path.append([])
                path[-1].append(_at(state.matrix, float(operands[0]), float(operands[1])))
            elif operator in (b"c", b"v", b"y"):
                if not path:
                    path.append([])
                path[-1] += [
                    _at(state.matrix, float(operands[i]), float(operands[i + 1])) for i in range(0, len(operands), 2)
                ]
                path[-1].append(None)  # a curve
            elif operator == b"re":
                x, y, width, height = map(float, operands)
                path.append([_at(state.matrix, x + i * width, y + j * height) for i, j in _SQUARE])
            elif operator in (b"W", b"W*"):
                clips = True
            elif operator in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"n", b"S", b"s"):
                if operator not in (b"n", b"S", b"s") and state.opaque and not state.patterned:
                    for box in _rectangles(path):
                        self._cover(box, state.clip)
                points = [point for part in path for point in part if point is not None]
                if clips and points:
                    state.clip = _shared(state.clip, _around(points))
                    state.rough = state.rough or len(_rectangles(path)) != 1
                path, clips = [], False
            elif operator in (b"scn", b"sc", b"g", b"rg", b"k", b"cs"):
                state.patterned = operator == b"scn" and bool(operands) and isinstance(operands[-1], str)
            elif operator == b"gs":
                self._settings(named["/ExtGState"], operands[0], state)
            elif operator == b"INLINE IMAGE":
                self._picture(operands.get("settings", {}) if hasattr(operands, "get") else {}, state)
            elif operator == b"Do" and operands[0] in named["/XObject"]:
                self._spend()
                drawing = named["/XObject"][operands[0]].get_object()
                if drawing.get("/Subtype") == "/Image":
                    self._picture(drawing, state)
                elif drawing.get("/Subtype") == "/Form":
                    self._form(drawing, resources, state, depth)

    def _font(self, fonts, name) -> Optional[_Font]:
        if name not in fonts:
            return None
        font = fonts[name].get_object()
        if id(font) not in self.fonts:
            self.fonts[id(font)] = (_Font(font), font)  # the font stays alive with its id
        return self.fonts[id(font)][0]

    @staticmethod
    def _settings(listed, name, state: _State) -> None:
        settings = listed[name].get_object() if name in listed else {}
        if "/ca" in settings:
            state.alpha = float(settings["/ca"])
        if "/SMask" in settings:
            state.masked = settings["/SMask"] != "/None"
        if "/BM" in settings:
            state.blended = settings["/BM"] not in ("/Normal", "/Compatible")

    def _form(self, form, resources, state: _State, depth: int) -> None:
        if depth >= _DEEPEST:
            raise ValueError("drawings inside drawings without an end")
        inner = state.copy()
        # What the drawing says about its own transparency can't make it more solid than the whole of it.
        inner.faint = state.faint or state.alpha < 0.99 or state.masked or state.blended
        if "/Matrix" in form:
            inner.matrix = _times(tuple(float(n) for n in form["/Matrix"].get_object()), state.matrix)
        if "/BBox" in form:
            box = [float(n) for n in form["/BBox"].get_object()]
            corners = [_at(inner.matrix, box[i], box[j]) for i in (0, 2) for j in (1, 3)]
            inner.clip = _shared(state.clip, _around(corners))
            inner.rough = state.rough or not _is_upright([corners[i] for i in (0, 1, 3, 2)])
        self._run(form, form.get("/Resources") or resources, inner, depth + 1)

    def _show(self, items, state: _State, text: Matrix) -> Matrix:
        font = state.font
        for item in items:
            if not isinstance(item, (str, bytes)):
                text = _times((1, 0, 0, 1, -float(item) / 1000 * state.size * state.stretch, 0), text)
                continue
            if font is None:
                continue
            codes = _codes(item)
            self._spend(len(codes))
            for i in range(0, len(codes), font.bytes):
                code = int.from_bytes(codes[i : i + font.bytes], "big")
                width = font.widths.get(code, font.usual) * font.scale
                character = font.characters.get(code, "")
                if character.strip() and state.mode != 3:  # 3 is invisible on purpose, as on a scanned page
                    middle = width / 2 * state.size * state.stretch, 0.25 * state.size + state.rise
                    self._place(character, *_at(_times(text, state.matrix), *middle))
                gap = state.apart + (state.word if font.bytes == 1 and code == 32 else 0)
                text = _times((1, 0, 0, 1, (width * state.size + gap) * state.stretch, 0), text)
        return text

    def _place(self, text: str, x: float, y: float) -> None:
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("a character without a place")
        character = _Character(text, x, y)
        self.drawn.append(character)
        self.strips.setdefault(int(y // _STRIP), []).append(character)

    def _picture(self, picture, state: _State) -> None:
        see_through = any(key in picture for key in ("/SMask", "/Mask")) or any(
            str(picture.get(key)).lower() == "true" for key in ("/ImageMask", "/IM")
        )
        corners = [_at(state.matrix, x, y) for x, y in _SQUARE]
        if state.opaque and not see_through and _is_upright(corners):
            self._cover(_around(corners), state.clip)

    def _cover(self, box: Box, clip: Optional[Box]) -> None:
        """Whatever was drawn inside this box before is hidden from now on."""
        left, low, right, high = _shared(clip, box)
        if right - left < _SMALLEST or high - low < _SMALLEST or not self.strips:
            return
        first, last = max(int(low // _STRIP), min(self.strips)), min(int(high // _STRIP), max(self.strips))
        for strip in range(first, last + 1):
            for character in self.strips.get(strip, ()):
                if left < character.x < right and low < character.y < high:
                    character.covered = True
