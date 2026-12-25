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

# Letters of any script but Latin, Greek and Cyrillic. Listed the other way round, as what is not one: accents,
# punctuation, symbols, private characters (which symbol fonts use), maths letters and emoji belong to no script.
OTHER_SCRIPTS = re.compile(
    "[^\u0000-\u052f\u1c80-\u1c8f\u1d00-\u2bff\u2c60-\u2c7f\u2de0-\u2e7f\ua640-\ua69f\ua700-\ua7ff\uab30-\uab6f"
    "\ue000-\uf8ff\ufb00-\ufb06\ufe00-\ufe0f\ufe20-\ufe2f\ufeff\ufff9-\ufffd\U0001d400-\U0001d7ff\U0001f000-\U0001faff]"
)

_ALONE = 12  # letters a passage needs to be recognised without the words around it
_AROUND = 12  # letters taken from the words on either side
_LONGEST = 40
_SHORTEST = 8
_HALF = 4  # letters each half of a broken passage needs: a page number on its own proves nothing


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


@dataclass(frozen=True)
class Said:
    """Everything the document says, to count how often it says something."""

    once: str = ""
    margins: str = ""  # headers and footers, which can be on every page
    headings: str = ""  # of tables: in the text above too, and again on every further page
    pages: int = 1

    def count(self, words: str) -> int:
        again = self.margins.count(words) * self.pages + self.headings.count(words) * (self.pages - 1)
        return self.once.count(words) + again


def missing_text(paragraphs: List[List[str]], pdf_text: str, said: Said = Said()) -> List[str]:
    """The missing paragraphs as short snippets."""
    return [snippet(segments) for segments in missing_paragraphs(paragraphs, pdf_text, said)]


def snippet(segments: List[str]) -> str:
    text = re.sub(r"\s+", " ", " … ".join(segments)).strip()
    return text if len(text) <= 60 else text[:57].rstrip() + "..."


def missing_paragraphs(paragraphs: List[List[str]], pdf_text: str, said: Said = Said()) -> List[List[str]]:
    """Paragraphs whose text is mostly absent from the PDF.

    Each paragraph is cut into 30-character pieces; it counts as missing when
    fewer than half of them are found. That tolerates a stray extraction glitch
    and still catches a dropped text box, header or footer. A paragraph that is
    all there, broken once, isn't missing: see is_only_broken.
    """
    missing = []
    for segments in paragraphs:
        chunks = [c for s in segments for c in _chunks(normalise(s))]
        if not chunks:
            continue
        found = sum(1 for c in chunks if c in pdf_text)
        if found * 2 < len(chunks) and not is_only_broken(normalise("".join(segments)), pdf_text, said):
            missing.append(segments)
    return missing


def is_only_broken(passage: str, pdf_text: str, said: Said) -> bool:
    """Whether the whole passage is in the PDF, but in two places.

    A table cell that runs over a page has the rest of its row between its two halves, and a short one has too few
    30-character pieces to survive that. The two halves of a lost passage can also stand elsewhere by coincidence, as
    ordinary words. So each has to be in the PDF at least as often as the document has it, and for words of a header, a
    footer or a table heading that means once more on every page.
    """
    low, high = 0, len(passage)  # the longest start of the passage that is in the PDF
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if passage[:middle] in pdf_text else (low, middle - 1)
    halves = passage[:low], passage[low:]
    return all(len(half) >= _HALF and pdf_text.count(half) >= max(1, said.count(half)) for half in halves)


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
    margins: List[str] = field(default_factory=list)  # headers and footers: any number of times
    headings: List[str] = field(default_factory=list)  # of tables, the same
    painted: List[str] = field(default_factory=list)  # charts and diagrams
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

    def said(self, pages: int) -> Said:
        return Said(CUT.join(self.full + self.painted), CUT.join(self.margins), CUT.join(self.headings), pages)

    def shown_anyway(self, pdf_text: str) -> List[ET.Element]:
        """The marks of deleted passages that are in the PDF after all.

        The proof is a passage that the PDF has more often than the document should print it: with the words next to
        it, or on its own when it's long enough to be told from a coincidence.
        """
        texts = {part: "".join(words) for part, words in self.parts.items()}
        found = {}  # the letters to look for, per passage
        repeated = CUT.join(self.margins + self.headings + self.painted)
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
