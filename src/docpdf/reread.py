"""A second reading of a PDF's text, for the words the first one doesn't find.

LibreOffice writes Thai vowels and tone marks, Hindi and other joined-up scripts as glyphs with the real characters
beside them (/ActualText). pypdf 7.4 reads the glyphs and passes over those characters, so words that are in the PDF
look as if they're missing. This reading takes /ActualText where there is one, and each font's own character list
(/ToUnicode) everywhere else. It returns the characters in the order they're drawn, without layout or spacing: enough
for docpdf's checks, which compare letters and digits only.

When no font has a character, LibreOffice draws an empty box and still writes the real character beside it. Nobody can
read that box, so it counts as nothing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Tuple

Characters = Tuple[Dict[int, str], int]  # what each code of a font stands for, and the bytes in a code

_NOTHING: Characters = ({}, 1)
_CODES = re.compile(r"begincodespacerange\s*<([0-9A-Fa-f]+)>")
_LISTED = re.compile(r"beginbfchar(.*?)endbfchar", re.S)
_RANGES = re.compile(r"beginbfrange(.*?)endbfrange", re.S)
_PAIR = re.compile(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>")
_RANGE = re.compile(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[(.*?)\])", re.S)
_MOST = 20_000_000  # characters. A drawing made of copies of itself can hold more than a computer does


def reread(path: Path) -> str:
    """All of the PDF's text. Raises what pypdf raises when a page can't be read this way either."""
    from pypdf import PdfReader

    reading = _Reading(PdfReader(str(path)))
    return " ".join(reading.page(page) for page in reading.reader.pages)


def reread_page(page, reader) -> str:
    return _Reading(reader).page(page)


class _Reading:
    def __init__(self, reader) -> None:
        self.reader = reader
        self.forms: Dict[Tuple[int, int], tuple] = {}  # the text of each drawing inside the pages, read once
        self.room = _MOST

    def page(self, page) -> str:
        contents = page.get_contents()
        return "" if contents is None else self._drawn(contents, page.get("/Resources"))

    def _drawn(self, contents, resources) -> str:
        from pypdf.generic import ContentStream

        resources = resources.get_object() if resources is not None else {}
        named = {kind: (resources[kind].get_object() if kind in resources else {}) for kind in ("/Font", "/XObject")}
        known: Dict[str, Characters] = {}
        font, saved = _NOTHING, []
        marked = 0  # how many marked passages are open
        replaced = None  # ... and at which of them /ActualText took the place of what's drawn
        actual = None  # those characters, until something is drawn for them
        found = []
        for operands, operator in ContentStream(contents, self.reader).operations:
            if operator in (b"BDC", b"BMC"):
                if operator == b"BDC" and replaced is None:
                    actual = _actual_text(operands, resources)
                    replaced = marked if actual is not None else None
                marked += 1
            elif operator == b"EMC":
                marked = max(0, marked - 1)
                if replaced == marked:
                    replaced = actual = None
            elif operator == b"q":
                saved.append(font)
            elif operator == b"Q":
                font = saved.pop() if saved else font
            elif operator == b"Tf":
                name = operands[0]
                if name not in known:
                    known[name] = _characters(named["/Font"][name].get_object()) if name in named["/Font"] else _NOTHING
                font = known[name]
            else:
                text, drawn = "", False
                if operator == b"Do" and operands[0] in named["/XObject"]:
                    text = self._form(named["/XObject"][operands[0]].get_object(), resources)
                    drawn = bool(text)
                elif operands and operator in (b"Tj", b"'", b'"', b"TJ"):
                    shown = operands[-1] if operator == b"TJ" else [operands[-1]]
                    codes = b"".join(_codes(each) for each in shown if isinstance(each, (str, bytes)))
                    text, drawn = _decoded(codes, font), any(codes)
                if replaced is not None:
                    text, actual = (actual, "") if drawn and actual else ("", actual)
                self.room -= len(text)
                if self.room < 0:
                    raise ValueError("more text than a document can have")
                found.append(text)
        return "".join(found)

    def _form(self, form, resources) -> str:
        """The text of a drawing. One that draws itself again adds nothing by that."""
        if form.get("/Subtype") != "/Form":
            return ""
        own = form.get("/Resources")
        key = (id(form), id(resources) if own is None else 0)
        if key not in self.forms:
            self.forms[key] = ("", form, resources)  # the two stay alive with their id
            self.forms[key] = (self._drawn(form, own if own is not None else resources), form, resources)
        return self.forms[key][0]


def _actual_text(operands, resources):
    """The real characters of a marked passage, or None when it doesn't name any."""
    properties = operands[1] if len(operands) > 1 else None
    if isinstance(properties, str):  # a name, listed among the page's resources
        listed = resources.get("/Properties")
        properties = listed.get_object().get(properties) if listed is not None else None
    properties = properties.get_object() if hasattr(properties, "get_object") else properties
    actual = properties.get("/ActualText") if hasattr(properties, "get") else None
    return None if actual is None else str(actual.get_object() if hasattr(actual, "get_object") else actual)


def _codes(shown) -> bytes:
    if isinstance(shown, bytes):
        return shown
    codes = getattr(shown, "original_bytes", None)
    return shown.encode("latin-1", "replace") if codes is None else codes


def _decoded(codes: bytes, font: Characters) -> str:
    characters, width = font
    return "".join(characters.get(int.from_bytes(codes[i : i + width], "big"), "") for i in range(0, len(codes), width))


def _characters(font) -> Characters:
    """A font's own list of the characters it draws. A font without one draws nothing docpdf can read."""
    if "/ToUnicode" not in font:
        return _NOTHING
    table = font["/ToUnicode"].get_object().get_data().decode("latin-1")
    space = _CODES.search(table)
    found: Dict[int, str] = {}
    for part in _LISTED.findall(table):
        for code, characters in _PAIR.findall(part):
            found[int(code, 16)] = _text(characters)
    for part in _RANGES.findall(table):
        for first, last, start, each in _RANGE.findall(part):
            codes = range(int(first, 16), min(int(last, 16), int(first, 16) + 0xFFFF) + 1)
            if start:
                found.update((code, _text(f"{int(start, 16) + n:0{len(start)}X}")) for n, code in enumerate(codes))
            else:
                found.update(zip(codes, map(_text, re.findall(r"<([0-9A-Fa-f]*)>", each))))
    found.pop(0, None)  # the empty box a font draws for a character it doesn't have
    return found, max(1, len(space.group(1)) // 2) if space else 1


def _text(digits: str) -> str:
    return bytes.fromhex(digits.zfill(len(digits) + len(digits) % 2)).decode("utf-16-be", "replace")
