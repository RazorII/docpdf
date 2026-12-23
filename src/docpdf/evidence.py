"""Which of a document's words are in the PDF, judged by the PDF's own text.

Text is compared as letters and digits only, so spacing, line breaks and hyphens don't matter. Three questions are
answered here: which paragraphs are missing, whether a header or footer is there at all, and whether words that
should be gone are printed anyway.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set

CUT = "\0"  # something sits here whose printed form docpdf doesn't know: a field, a note number, a picture
END = "\n"  # a paragraph ends

_ALONE = 12  # letters a passage needs to be recognised without the words around it
_AROUND = 12  # letters taken from the words on either side
_LONGEST = 40
_SHORTEST = 8


def normalise(text: str) -> str:
    """Letters and digits only, case-folded: survives hyphenation, ligatures, quotes and spacing."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def _chunks(norm: str, size: int = 30) -> List[str]:
    if len(norm) <= size:
        return [norm]
    parts = [norm[i : i + size] for i in range(0, len(norm), size)]
    if len(parts[-1]) < 10:
        last = parts.pop()
        parts[-1] += last
    return parts


def missing_text(paragraphs: List[List[str]], pdf_text: str) -> List[str]:
    """Paragraphs whose text is mostly absent from the PDF, as short snippets.

    Each paragraph is cut into 30-character pieces; it counts as missing when
    fewer than half of them are found. That tolerates a stray extraction glitch
    and still catches a dropped text box, header or footer.
    """
    missing = []
    for segments in paragraphs:
        chunks = [c for s in segments for c in _chunks(normalise(s))]
        if not chunks:
            continue
        found = sum(1 for c in chunks if c in pdf_text)
        if found * 2 < len(chunks):
            snippet = re.sub(r"\s+", " ", " … ".join(segments)).strip()
            missing.append(snippet if len(snippet) <= 60 else snippet[:57].rstrip() + "...")
    return missing


def shows(paragraphs: List[List[str]], pdf_text: str, body_text: str) -> Optional[bool]:
    """Whether the PDF shows any of a header's or footer's paragraphs. None when their words can't settle it.

    Words that are also in the body prove nothing, so they have to be in the PDF more often than there.
    """
    judged = [[c for s in segments for c in _chunks(normalise(s)) if len(c) >= 3] for segments in paragraphs]
    judged = [chunks for chunks in judged if chunks]
    if not pdf_text or not judged:
        return None
    return any(2 * sum(pdf_text.count(c) > body_text.count(c) for c in chunks) >= len(chunks) for chunks in judged)


@dataclass
class Gone:
    """A deleted passage left out of the text, and where it was."""

    mark: ET.Element
    words: str
    part: str
    at: int


@dataclass
class Printed:
    """The words docpdf expects in the PDF, in order, and the deleted passages it doesn't expect."""

    parts: Dict[str, List[str]] = field(default_factory=dict)  # per part, with CUT and END between the words
    full: List[str] = field(default_factory=list)  # the same with the stored results of fields and hidden words
    repeated: List[str] = field(default_factory=list)  # headers, footers and table headings: any number of times
    gone: List[Gone] = field(default_factory=list)
    _length: Dict[str, int] = field(default_factory=dict)

    def add(self, part: str, words: str) -> None:
        self.parts.setdefault(part, []).append(words)
        self._length[part] = self._length.get(part, 0) + len(words)

    def drop(self, part: str, mark: ET.Element) -> None:
        self.gone.append(Gone(mark, normalise(mark.text or ""), part, self._length.get(part, 0)))

    def unbroken(self, part: str) -> str:
        return "".join(self.parts.get(part, [])).replace(CUT, "").replace(END, "")

    def body(self) -> str:
        return CUT.join(self.full)

    def shown_anyway(self, pdf_text: str) -> List[ET.Element]:
        """The marks of deleted passages that are in the PDF after all.

        The proof is a passage that the PDF has more often than the document should print it: with the words next to
        it, or on its own when it's long enough to be told from a coincidence.
        """
        texts = {part: "".join(words) for part, words in self.parts.items()}
        found = {}  # the letters to look for, per passage
        repeated = CUT.join(self.repeated)
        for passage in self._passages():
            first = passage[0]
            words = "".join(g.words for g in passage)
            found[id(first), len(passage)] = (passage, _signs(words, texts.get(first.part, ""), first.at, repeated))
        for passage, group in found.values():
            if group and _closed_up(texts.get(passage[0].part, ""), passage[0].at, pdf_text):
                for g in passage:
                    g.mark.set("closed", "1")
        signs = {s for _, group in found.values() for s in group}
        if not signs:
            return []
        in_pdf = _counts(pdf_text, signs)
        stored = _counts(self.body(), signs)
        marks: Dict[int, ET.Element] = {}
        for passage, group in found.values():
            if any(in_pdf[s] > stored[s] for s in group):
                marks.update({id(g.mark): g.mark for g in passage})
        return list(marks.values())

    def _passages(self) -> Iterable[List[Gone]]:
        """Each deleted passage, and those that touch each other together."""
        together: List[Gone] = []
        for g in [g for g in self.gone if g.words] + [None]:
            if g is not None:
                yield [g]
            if together and (g is None or (g.part, g.at) != (together[0].part, together[0].at)):
                if len(together) > 1:
                    yield together
                together = []
            if g is not None:
                together.append(g)


def _closed_up(text: str, at: int, pdf_text: str) -> bool:
    """Whether the words on either side of a deleted passage are in the PDF, next to each other.

    Without that, a passage that isn't found proves nothing: pypdf may not be able to read the text there.
    """
    before = text[max(0, at - 2 * _AROUND) : at].rpartition(CUT)[2].replace(END, "")[-_AROUND:]
    after = text[at : at + 2 * _AROUND].partition(CUT)[0].replace(END, "")[:_AROUND]
    return len(before + after) >= 4 and before + after in pdf_text


def _signs(words: str, text: str, at: int, repeated: str) -> Set[str]:
    before = text[max(0, at - 2 * _AROUND) : at].rpartition(CUT)[2]
    after = text[at : at + 2 * _AROUND].partition(CUT)[0]
    signs = set()
    if len(words) <= _LONGEST - 2 * _AROUND:
        left, right = before.rpartition(END)[2][-_AROUND:], after.partition(END)[0][:_AROUND]
        if min(len(left), len(right)) >= 3:
            signs.add(left + words + right)
    ends = {words[:_LONGEST], words[-_LONGEST:]}
    if any(e in repeated for e in ends):
        return {s for s in signs if len(s) >= _SHORTEST and s not in repeated}
    if len(words) >= _ALONE:
        signs |= ends
    if len(words) >= 4 and not words.isdigit():
        left, right = before.replace(END, "")[-_AROUND:], after.replace(END, "")[:_AROUND]
        size = _LONGEST - _AROUND
        signs |= {left + words[:size]} if len(left) >= 4 else set()
        signs |= {words[-size:] + right} if len(right) >= 4 else set()
    return {s for s in signs if len(s) >= _SHORTEST and s not in repeated}


def _counts(text: str, signs: Set[str]) -> Counter:
    """How often each sign is in the text, in one pass: a long contract can hold thousands of deletions."""
    lengths: Dict[str, Set[int]] = {}
    for s in signs:
        lengths.setdefault(s[:_SHORTEST], set()).add(len(s))
    found: Counter = Counter()
    for i in range(len(text) - _SHORTEST + 1):
        for length in lengths.get(text[i : i + _SHORTEST], ()):
            if i + length <= len(text) and text[i : i + length] in signs:
                found[text[i : i + length]] += 1
    return found
