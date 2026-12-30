"""What a document contains, and whether the PDF still has it.

Four things the page-count and font checks can't see:

* Text. Every paragraph of visible text should be findable in the PDF's text.
  A converter that drops a text box, a header or a footer passes the other
  checks and loses words. Headers and footers the document stores but doesn't
  print, like the one for other pages in a one-page letter, aren't expected.
  Where docpdf can't tell, it says so instead of staying silent.
* Images. The PDF should hold at least as many pictures as the document
  places. A missing logo or signature image doesn't change the page count.
* Tracked changes. The PDF may show both the deleted and the new words
  (tracked.py). The text is checked as LibreOffice prints it, and deleted
  words that shouldn't be there are looked for in the PDF (evidence.py).
* Layout. Images, text boxes, shapes, floating objects, columns and charts are
  where a converter is most likely to draw something in the wrong place. Their
  presence decides whether the pages are worth looking at.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .evidence import CUT, END, OTHER_SCRIPTS, Printed, Said, missing_text, normalise, shows
from .reread import reread_page
from .tracked import (
    DRAW,
    GONE,
    MC,
    TEXT_NS,
    W,
    Changes,
    docx_hides_changes,
    odt_hides_changes,
    settle_docx,
    settle_odt,
)

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
V = "{urn:schemas-microsoft-com:vml}"
ASVG = "{http://schemas.microsoft.com/office/drawing/2016/SVG/main}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CHART_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"

STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
XLINK = "{http://www.w3.org/1999/xlink}"

_TEXT_PARTS = re.compile(r"^word/(header|footer|footnotes|endnotes)\d*\.xml$")
_MARGINS = ("header", "footer")
_NOTES = ("footnotes", "endnotes")
_NOTE_REFERENCES = (f"{W}footnoteReference", f"{W}endnoteReference")
_PAINTED = re.compile(r"^word/(charts|diagrams)/[^/]+\.xml$")
_DOCX_CHANGES = tuple(f"{W}{n}" for n in ("ins", "del", "moveFrom", "moveTo", "cellMerge"))
RASTER = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
_VML_SHAPES = {f"{V}{t}" for t in ("shape", "rect", "roundrect", "oval", "line", "polyline", "arc", "curve")}

# Features that make a look at the pages worthwhile. Tables are reported but
# don't count: converters render them reliably.
VISUAL_TRIGGERS = ("images", "text boxes", "drawn shapes", "floating objects", "columns", "charts")


@dataclass
class ContentInfo:
    paragraphs: List[List[str]] = field(default_factory=list)  # visible text, split at fields
    images: int = 0  # distinct raster pictures the document places
    features: List[str] = field(default_factory=list)  # layout features found
    text_checked: bool = False
    images_checked: bool = False
    unsure_paragraphs: List[List[str]] = field(default_factory=list)  # in headers and footers that may not print
    unsure_images: int = 0  # pictures in headers and footers that may not print
    notes: List[str] = field(default_factory=list)  # what couldn't be checked, and why
    changes: Optional[Changes] = None  # tracked changes, or None when docpdf can't look
    reformatted_printed: Optional[bool] = None  # deleted words with changed formatting. None: can't be told
    said: Said = Said()
    other_scripts: Optional[bool] = None  # letters beyond Latin, Greek and Cyrillic. None when docpdf can't look
    shares_numbering: bool = False  # one numbered list runs through the body and a text box


@dataclass
class PdfContent:
    text: str  # normalised: letters and digits only
    images: int  # distinct image objects drawn
    image_pages: List[int]  # 1-based pages that draw an image
    pages: int
    unreadable: List[int] = field(default_factory=list)  # 1-based pages whose text docpdf couldn't read


def read_content(path: Path, pdf: Optional[PdfContent] = None) -> ContentInfo:
    """What the document contains. Which headers and footers to expect depends on how many pages the PDF has."""
    suffix = path.suffix.lower()
    try:
        if suffix in (".docx", ".docm", ".dotx", ".dotm"):
            return _fitting(_read_docx, path, pdf)
        if suffix in (".odt", ".ott"):
            return _fitting(_read_odt, path, pdf)
    except Exception:  # a document docpdf can't read is a gap in the checks, not a reason to stop
        return ContentInfo(notes=[UNREADABLE])
    return ContentInfo()


def _fitting(read, path: Path, pdf: Optional[PdfContent]) -> ContentInfo:
    """Read the document the way this PDF shows it.

    Whether hidden deletions with changed formatting print depends on the version of LibreOffice (tracked.py). The
    better reading leaves fewer paragraphs missing. When both leave the same, the deleted words decide: they're in the
    PDF, or the words around them are and they aren't. When that can't be told, a current LibreOffice prints them.
    """
    prints = read(path, pdf, True)
    if pdf is None or not pdf.text or prints.changes is None or not prints.changes.either:
        return prints
    left_out = read(path, pdf, False)
    missing = [len(missing_text(reading.paragraphs, pdf.text, reading.said)) for reading in (prints, left_out)]
    if missing[0] != missing[1]:
        return prints if missing[0] < missing[1] else left_out
    return left_out if left_out.reformatted_printed is False else prints


UNREADABLE = "The text, pictures and tracked changes weren't checked: docpdf couldn't read this document."
STRICT = (
    "The text, pictures and tracked changes weren't checked: docpdf can't read this kind of .docx (Strict Open XML). "
    "Saved as a normal Word document, it gets every check."
)
NO_MAIN_PART = (
    "docpdf couldn't find this document's main text, so it only checked the headers, footers and notes, "
    "and expected every one of them."
)


def _read_docx(path: Path, pdf: Optional[PdfContent], reformatted_prints: bool) -> ContentInfo:
    info = ContentInfo(text_checked=True, images_checked=True)
    features = set()
    pictures: Dict[Optional[bool], set] = {True: set(), None: set()}  # surely in the PDF, and perhaps
    seen = set()
    printed = Printed()
    with zipfile.ZipFile(path) as z:
        main_part, kinds, settings = _parts(z)
        roots = {part: ET.fromstring(z.read(part)) for part in kinds}
        main = roots.get(main_part)
        if main is None:
            info.notes.append(NO_MAIN_PART)
        elif main.tag != f"{W}document":
            return ContentInfo(notes=[STRICT])
        painted = _painted(z)
        everything = [words for root in [*roots.values(), *painted] for words in root.itertext()]
        labels, counts = _list_labels(z, main_part)
        everything += labels + [_symbol(s) for root in roots.values() for s in root.iter(f"{W}sym")]
        counts |= {el.get(f"{W}fmt") for root in roots.values() for el in root.iter(f"{W}pgNumType")} - {None}
        counts |= {el.get(f"{W}val") for root in roots.values() for el in root.iter(f"{W}numFmt")}
        info.other_scripts = not counts <= _LATIN_COUNTS or any(map(OTHER_SCRIPTS.search, everything))
        info.shares_numbering = main is not None and _shares_numbering(z, main_part, main)
        hidden = docx_hides_changes(settings)
        noted = _note_references(main)
        hiding = _hiding_styles(z, main_part)
        for root in roots.values():
            _mark_hidden(root, hiding)
        changes = {part: settle_docx(root, hidden, reformatted_prints) for part, root in roots.items()}
        _drop_notes([root for part, root in roots.items() if kinds[part] in _NOTES], noted - _note_references(main))
        info.changes = Changes(hidden=hidden) if main is not None else None
        for part, root in roots.items():
            _docx_words(root, part, printed, margin=kinds[part] in _MARGINS)
        printed.painted += [normalise(" ".join(root.itertext())) for root in painted]
        info.reformatted_printed = _find_printed_anyway(printed, pdf, info.changes)
        sure, unsure = _printed_margins(main, settings, _rels(z, main_part), pdf.pages if pdf else 1)
        for part, root in roots.items():
            rels = _rels(z, part)
            margin = kinds[part] in _MARGINS
            expected = not margin or main is None or part in sure
            found = _paragraphs(root)
            paragraphs = [segments for _, segments in found if segments]
            in_pdf: Optional[bool] = expected
            if not expected and part in unsure:
                in_pdf = shows(paragraphs, pdf.text, printed.body()) if pdf else None
                info.unsure_paragraphs += paragraphs
            for segments in paragraphs if expected else []:
                if tuple(segments) not in seen:
                    seen.add(tuple(segments))
                    info.paragraphs.append(segments)
            for el in _walk(root):
                tag = el.tag
                if tag == f"{A}blip" or tag == f"{V}imagedata":
                    rid = el.get(f"{R}embed") if tag == f"{A}blip" else el.get(f"{R}id")
                    target = rels.get(rid or "")
                    if not target:
                        continue
                    features.add("images")
                    svg = tag == f"{A}blip" and el.find(f".//{ASVG}svgBlip") is not None
                    # SVG, EMF and WMF pictures become vector drawing, not image objects.
                    if in_pdf is not False and not svg and posixpath.splitext(target)[1].lower() in RASTER:
                        pictures[in_pdf].add(target)
                elif tag == f"{W}txbxContent":
                    features.add("text boxes")
                elif tag == f"{WPS}wsp" and el.find(f".//{W}txbxContent") is None:
                    features.add("drawn shapes")
                elif tag in _VML_SHAPES and el.find(f".//{V}imagedata") is None and el.find(f".//{W}txbxContent") is None:
                    features.add("drawn shapes")
                elif tag == f"{WP}anchor":
                    features.add("floating objects")
                elif tag == f"{A}graphicData" and el.get("uri") == CHART_URI:
                    features.add("charts")
                elif tag == f"{W}cols":
                    num = el.get(f"{W}num") or "1"
                    if num.isdigit() and int(num) > 1:
                        features.add("columns")
                elif tag == f"{W}tbl":
                    features.add("tables")
            if info.changes is not None and changes[part]:
                seen_in_pdf: Optional[bool] = True
                if margin and (expected or part in unsure):
                    changed = [segments for p, segments in found if _is_changed(p)]
                    seen_in_pdf = _changes_show(changed, paragraphs, pdf, printed.body(), expected)
                elif margin:
                    seen_in_pdf = False
                info.changes.add(changes[part], seen_in_pdf)
    info.said = printed.said(pdf.pages if pdf else 1)
    info.images = len(pictures[True])
    info.unsure_images = len(pictures[None] - pictures[True])
    info.features = sorted(features)
    return info


def _parts(z: zipfile.ZipFile) -> Tuple[str, Dict[str, str], Optional[ET.Element]]:
    """The main part's name, the parts that hold text with their kind, and the settings.

    They're found the way Word finds them, through the relationships. The usual names are only a convention.
    """
    names = set(z.namelist())
    main_part = next((part for kind, part in _related(z, "") if kind == "officeDocument" and part in names), "")
    if not main_part and "word/document.xml" in names:
        main_part = "word/document.xml"
    if not main_part:
        found = {part: _TEXT_PARTS.match(part) for part in sorted(names)}
        return "", {part: match.group(1) for part, match in found.items() if match}, None
    kinds = {main_part: "document"}
    settings = None
    for kind, part in _related(z, main_part):
        if part in names and kind in _MARGINS + _NOTES:
            kinds[part] = kind
        elif part in names and kind == "settings":
            settings = _parse(z, part)
    return main_part, kinds, settings


# Word's names for the ways to count that need no other letters than Latin ones.
_LATIN_COUNTS = {
    "bullet", "none", "decimal", "decimalZero", "upperRoman", "lowerRoman", "upperLetter", "lowerLetter", "ordinal",
    "cardinalText", "ordinalText", "numberInDash", "hex", "chicago", "custom",
}


def _list_labels(z: zipfile.ZipFile, main_part: str) -> Tuple[List[str], set]:
    """The words that stand in front of list items, which aren't in the text, and the ways the lists count."""
    part = dict(_related(z, main_part)).get("numbering") if main_part else None
    root = _parse(z, part) if part else None
    if root is None:
        return [], set()
    counts = {el.get(f"{W}val") for el in root.iter(f"{W}numFmt")}
    return [text.get(f"{W}val") or "" for text in root.iter(f"{W}lvlText")], counts


def _symbol(el: ET.Element) -> str:
    try:
        return chr(int(el.get(f"{W}char") or "", 16))
    except (ValueError, OverflowError):
        return ""


def _shares_numbering(z: zipfile.ZipFile, main_part: str, main: ET.Element) -> bool:
    """Whether paragraphs in the body and in a text box belong to one numbered list.

    Word counts them apart. f-office 0.14.0 goes on counting, so the text box starts with the wrong number.
    """
    related = dict(_related(z, main_part))
    numbering, styles = (_parse(z, related[kind]) if kind in related else None for kind in ("numbering", "styles"))
    if numbering is None:
        return False
    counting = {
        kind.get(f"{W}abstractNumId")
        for kind in numbering.iter(f"{W}abstractNum")
        if any(form.get(f"{W}val") not in ("bullet", "none") for form in kind.iter(f"{W}numFmt"))
    }
    numbered = {
        num.get(f"{W}numId")
        for num in numbering.iter(f"{W}num")
        if (kind := num.find(f"{W}abstractNumId")) is not None and kind.get(f"{W}val") in counting
    }
    by_name = {s.get(f"{W}styleId"): s for s in styles.iter(f"{W}style")} if styles is not None else {}

    def value(el: Optional[ET.Element]) -> Optional[str]:
        return el.get(f"{W}val") if el is not None else None

    def list_of(p: ET.Element) -> Optional[str]:
        own = value(p.find(f"{W}pPr/{W}numPr/{W}numId"))
        name, seen = value(p.find(f"{W}pPr/{W}pStyle")), set()
        while own is None and name in by_name and name not in seen:
            seen.add(name)
            own = value(by_name[name].find(f"{W}pPr/{W}numPr/{W}numId"))
            name = value(by_name[name].find(f"{W}basedOn"))
        return own

    boxed = {id(p) for box in _walk(main) if box.tag == f"{W}txbxContent" for p in _walk(box) if p.tag == f"{W}p"}
    lists: Tuple[set, set] = (set(), set())
    for p in _walk(main):
        if p.tag == f"{W}p":
            lists[id(p) in boxed].add(list_of(p))
    return bool(lists[0] & lists[1] & numbered)


def _hiding_styles(z: zipfile.ZipFile, main_part: str) -> Dict[str, bool]:
    """The styles that say whether their text is hidden, directly or through the style they're based on."""
    part = next((part for kind, part in _related(z, main_part) if kind == "styles"), "") if main_part else ""
    root = _parse(z, part) if part in z.namelist() else None
    styles = {style.get(f"{W}styleId"): style for style in root.iter(f"{W}style")} if root is not None else {}

    def hides(name: Optional[str], seen: Tuple[str, ...] = ()) -> Optional[bool]:
        style = styles.get(name)
        if style is None or name in seen:
            return None
        own = style.find(f"{W}rPr/{W}vanish")
        if own is not None:
            return _on(own)
        based = style.find(f"{W}basedOn")
        return hides(based.get(f"{W}val"), (*seen, name)) if based is not None else None

    found = {name: hides(name) for name in styles if name}
    return {name: hidden for name, hidden in found.items() if hidden is not None}


def _mark_hidden(root: ET.Element, hiding: Dict[str, bool]) -> None:
    """Mark the text a style hides as hidden, the way LibreOffice prints it.

    A character style that hides its text shows it again in a paragraph whose style hides it too.
    """

    def walk(el: ET.Element, hidden: bool) -> None:
        if el.tag == f"{W}p":
            style = el.find(f"{W}pPr/{W}pStyle")
            hidden = style is not None and hiding.get(style.get(f"{W}val"), False)
        elif el.tag == f"{W}r":
            props = el.find(f"{W}rPr")
            style = props.find(f"{W}rStyle") if props is not None else None
            own = hiding.get(style.get(f"{W}val")) if style is not None else None
            if (hidden if own is None else own and not hidden) and (props is None or props.find(f"{W}vanish") is None):
                if props is None:
                    props = ET.Element(f"{W}rPr")
                    el.insert(0, props)
                ET.SubElement(props, f"{W}vanish")
        for child in el:
            walk(child, hidden)

    walk(root, False)


def _painted(z: zipfile.ZipFile) -> List[ET.Element]:
    """Charts and diagrams: their words are drawn into the page, and docpdf doesn't check them."""
    roots = [_parse(z, part) for part in z.namelist() if _PAINTED.match(part)]
    return [root for root in roots if root is not None]


def _find_printed_anyway(
    printed: Printed, pdf: Optional[PdfContent], changes: Optional[Changes]
) -> Optional[bool]:
    """Deleted words that are in the PDF although the document hides them: warn, and expect them there.

    Returns whether any with changed formatting are there, or None when that can't be told.
    """
    for mark in printed.shown_anyway(pdf.text) if pdf and pdf.text and changes is not None else []:
        mark.set("printed", "1")
        changes.keep(mark.text or "")
    reformatted = [g.mark for g in printed.gone if g.mark.get("reformatted")]
    if any(mark.get("printed") for mark in reformatted):
        return True
    return False if any(mark.get("closed") for mark in reformatted) else None


def _is_changed(p: ET.Element) -> bool:
    return any(el.tag in _DOCX_CHANGES or el.tag.endswith("Change") for el in p.iter())


def _changes_show(changed, paragraphs, pdf: Optional[PdfContent], body: str, expected: bool) -> Optional[bool]:
    """Whether the changes in a header or footer are in the PDF: by the words of the paragraphs that hold them.

    Those can be too short to tell, a page number or one letter. Then the other paragraphs show whether the header is
    there. None when neither settles it.
    """
    if pdf is None:
        return True if expected else None
    for group in (changed, paragraphs):
        answer = shows(group, pdf.text, "" if expected else body)
        if answer is not None:
            return answer
    return True if expected else None


def _drop_comments(root: ET.Element) -> None:
    """Take the comments out, which stand in the middle of the text and never print. The text after each one stays."""
    for parent in list(root.iter()):
        before = None
        for child in list(parent):
            if child.tag != f"{OFFICE}annotation":
                before = child
                continue
            if before is None:
                parent.text = (parent.text or "") + (child.tail or "")
            else:
                before.tail = (before.tail or "") + (child.tail or "")
            parent.remove(child)


def _read_odt(path: Path, pdf: Optional[PdfContent], reformatted_prints: bool) -> ContentInfo:
    info = ContentInfo(text_checked=True, images_checked=True)
    features = set()
    targets = set()
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("content.xml"))
        styles = _parse(z, "styles.xml")
        hidden = odt_hides_changes(_parse(z, "settings.xml"))
    for part in (root, styles):
        if part is not None:
            _drop_comments(part)
    info.changes = settle_odt(root, hidden, reformatted_prints)
    # Headers and footers are in styles.xml. They're looked at for tracked changes only, not for missing text.
    margins = [(margin, settle_odt(margin, hidden, reformatted_prints)) for margin in _odt_margins(styles)]
    printed = Printed()
    _odt_words(root, "content.xml", printed)
    printed.full.append(printed.unbroken("content.xml"))
    for number, (margin, _) in enumerate(margins):
        _odt_words(margin, f"margin {number}", printed)
        printed.margins.append(printed.unbroken(f"margin {number}"))
    for rows in (el for el in root.iter() if el.tag.endswith("}table-header-rows")):
        printed.headings.append(normalise("".join(_odt_text(rows))))
    info.reformatted_printed = _find_printed_anyway(printed, pdf, info.changes)
    for margin, found in margins:
        if found:
            every = _odt_paragraphs(margin)
            changed = [[text] for el, text in _odt_lines(margin) if any(c.tag in _ODT_MARKS for c in el.iter())]
            info.changes.add(found, _changes_show(changed, every, pdf, printed.body(), expected=False))
    info.paragraphs = _odt_paragraphs(root)
    for el in root.iter():
        if el.tag == f"{DRAW}image":
            href = el.get(f"{XLINK}href") or ""
            features.add("images")
            if posixpath.splitext(href)[1].lower() in RASTER:
                targets.add(href)
        elif el.tag == f"{DRAW}text-box":
            features.add("text boxes")
        elif el.tag == f"{TEXT_NS}table" or el.tag.endswith("}table"):
            features.add("tables")
    info.said = printed.said(pdf.pages if pdf else 1)
    info.images = len(targets)
    info.features = sorted(features)
    return info


_ODT_MARKS = tuple(f"{TEXT_NS}{n}" for n in ("change", "change-start", "change-end"))


def _odt_margins(styles):
    kinds = [f"{STYLE}{kind}{use}" for kind in ("header", "footer") for use in ("", "-left", "-first")]
    return [] if styles is None else [el for el in styles.iter() if el.tag in kinds]


def _odt_lines(root) -> List[tuple]:
    return [(el, "".join(_odt_text(el))) for el in root.iter() if el.tag in (f"{TEXT_NS}p", f"{TEXT_NS}h")]


def _odt_paragraphs(root) -> List[List[str]]:
    return [[text] for _, text in _odt_lines(root) if text.strip()]


def _odt_text(el):
    if el.text and (el.tag != GONE or el.get("printed")):
        yield el.text
    for child in el:
        # The paragraphs of a frame, a footnote and a deleted table are listed on their own.
        if child.tag not in (f"{DRAW}frame", f"{TEXT_NS}note") and not child.tag.endswith("}table"):
            yield from _odt_text(child)
        if child.tail:
            yield child.tail


def _odt_words(el, part: str, printed: Printed) -> None:
    """The document's words in order, for evidence.py."""
    if el.tag == GONE:
        printed.drop(part, el)
        return
    apart = el.tag in (f"{DRAW}frame", f"{TEXT_NS}note")
    printed.add(part, CUT if apart else "")
    printed.add(part, normalise(el.text or ""))
    for child in el:
        _odt_words(child, part, printed)
        printed.add(part, normalise(child.tail or ""))
    printed.add(part, CUT if apart else END if el.tag in (f"{TEXT_NS}p", f"{TEXT_NS}h") else "")


def _walk(el):
    """Every element below el, skipping mc:Fallback (a duplicate of mc:Choice)."""
    for child in el:
        if child.tag == f"{MC}Fallback":
            continue
        yield child
        yield from _walk(child)


def _parse(z: zipfile.ZipFile, part: str) -> Optional[ET.Element]:
    """A part that only adds detail: a missing or broken one doesn't stop the checks."""
    try:
        return ET.fromstring(z.read(part))
    except (KeyError, ET.ParseError):
        return None


def _note_references(root) -> set:
    if root is None:
        return set()
    return {(el.tag, el.get(f"{W}id")) for el in root.iter() if el.tag in _NOTE_REFERENCES}


def _drop_notes(roots: List[ET.Element], unreferenced: set) -> None:
    """A note goes with its reference, when that sits in a deletion that isn't printed."""
    for root in roots if unreferenced else []:
        for note in root:
            if (f"{note.tag}Reference", note.get(f"{W}id")) in unreferenced:
                words = " ".join(el.text or "" for el in note.iter(f"{W}t"))
                note[:] = []
                ET.SubElement(note, GONE).text = words


def _printed_margins(main, settings, rels: Dict[str, str], pages: int) -> Tuple[set, set]:
    """The header and footer parts that LibreOffice surely prints, and those it may print.

    A document can store three of each per section: for the first page, for even pages and for the rest. Which of
    them print depends on switches, on the page count and on where each section starts, and a PDF doesn't say where
    that is. The ones in neither set surely don't print: no page is left that would use them.
    """
    sure: set = set()
    unsure: set = set()
    if main is None:
        return sure, unsure
    replaced = {id(s) for old in main.iter(f"{W}sectPrChange") for s in old.iter(f"{W}sectPr")}
    sections = [s for s in main.iter(f"{W}sectPr") if id(s) not in replaced]
    odd_even = settings is not None and _on(settings.find(f"{W}evenAndOddHeaders"))
    for kind in _MARGINS:
        used: Dict[str, str] = {}
        stored = []  # per section, with what it takes over from the one before
        for section in sections:
            for ref in section.findall(f"{W}{kind}Reference"):
                target = rels.get(ref.get(f"{R}id") or "")
                if target:
                    used = {**used, ref.get(f"{W}type", "default"): target}
            stored.append(used)
        prints, may_print = _printed_of_one_kind(sections, stored, odd_even, pages)
        sure |= prints
        unsure |= may_print
    return sure - {None}, unsure - sure - {None}


def _printed_of_one_kind(sections, stored: List[Dict[str, str]], odd_even: bool, pages: int) -> Tuple[set, set]:
    sure = set()
    unsure = set()
    kinds = [s.find(f"{W}type") for s in sections]
    # A section that goes on in the same page or column takes its header from the page after that, if there is one.
    starts = [
        i == 0 or kind is None or kind.get(f"{W}val") not in ("continuous", "nextColumn")
        for i, kind in enumerate(kinds)
    ]
    renumbered = []
    first_differs = [_on(s.find(f"{W}titlePg")) for s in sections]
    # More pages than sections that start one: some section goes on to a page that isn't its first.
    goes_on = pages > sum(starts)
    for i, (section, used) in enumerate(zip(sections, stored)):
        numbering = section.find(f"{W}pgNumType")
        start = numbering.get(f"{W}start") if numbering is not None else None
        renumbered.append(start not in (None, "1") if i == 0 else start is not None)
        if not starts[i]:
            if goes_on:
                unsure |= {used.get("default"), used.get("first") if first_differs[i] else None}
                unsure.add(used.get("even") if odd_even else None)
            continue
        if first_differs[i]:
            sure.add(used.get("first"))
        elif not odd_even or (i == 0 and not renumbered[0]):
            sure.add(used.get("default"))
        if goes_on or not first_differs[i]:
            unsure.add(used.get("default"))
            if odd_even and (goes_on or i or renumbered[0]):
                unsure.add(used.get("even"))
    default = {used.get("default") for used in stored}
    if not odd_even and goes_on and len(default) == 1:
        sure |= default
    if odd_even and pages >= 3 and len(sections) == 1 and not any(renumbered):
        sure |= default  # page 3 is odd and isn't the first
    even = {used.get("even") for used in stored}
    if odd_even and pages >= 2 and len(even) == 1 and not any(renumbered) and not any(first_differs[1:]):
        sure |= even
    return sure, unsure


def _relationships(z: zipfile.ZipFile, part: str) -> List[Tuple[ET.Element, str]]:
    """What a part points to inside the file, with the names the zip uses. "" is the package itself."""
    folder, name = posixpath.split(part)
    rels = _parse(z, posixpath.join(folder, "_rels", name + ".rels"))
    found = [] if rels is None else [r for r in rels.iter(f"{PKG_REL}Relationship") if r.get("TargetMode") != "External"]
    # A target starts at the part's own folder, or with a "/" at the top of the package.
    return [(r, posixpath.normpath(posixpath.join("/", folder, r.get("Target", ""))).lstrip("/")) for r in found]


def _related(z: zipfile.ZipFile, part: str) -> List[Tuple[str, str]]:
    return [((rel.get("Type") or "").rpartition("/")[2], target) for rel, target in _relationships(z, part)]


def _rels(z: zipfile.ZipFile, part: str) -> Dict[str, str]:
    return {rel.get("Id") or "": target for rel, target in _relationships(z, part)}


def _on(el) -> bool:
    return el is not None and el.get(f"{W}val", "true") not in ("0", "false", "off")


def _paragraphs(root) -> List[Tuple[ET.Element, List[str]]]:
    return [(el, _paragraph_segments(el)) for el in _walk(root) if el.tag == f"{W}p"]


def _docx_words(root: ET.Element, part: str, printed: Printed, margin: bool) -> None:
    """The document's words in order, for evidence.py."""
    fields: List[str] = []
    full: List[str] = []

    def walk(el: ET.Element, hidden: bool = False) -> None:
        for child in el:
            tag = child.tag
            if tag in (f"{MC}Fallback", f"{W}pPr"):
                continue
            if tag == GONE:
                printed.drop(part, child)
            elif tag == f"{W}fldChar":
                printed.add(part, CUT)
                kind = child.get(f"{W}fldCharType")
                if kind == "begin":
                    fields.append("code")
                elif kind == "separate" and fields:
                    fields[-1] = "result"
                elif kind == "end" and fields:
                    fields.pop()
            elif tag in (f"{W}t", f"{W}delText"):
                words = normalise(child.text or "")
                full.append(words)
                printed.add(part, CUT if fields or (hidden and tag == f"{W}t") else words)
            elif tag == f"{W}r":
                rpr = child.find(f"{W}rPr")
                walk(child, rpr is not None and _on(rpr.find(f"{W}vanish")))
            elif tag == f"{W}tr" and child.find(f"{W}trPr/{W}tblHeader") is not None:
                printed.headings.append(normalise(" ".join(t.text or "" for t in child.iter(f"{W}t"))))
                walk(child)
            elif tag == f"{W}fldSimple":
                full.append(normalise(" ".join(t.text or "" for t in child.iter(f"{W}t"))))
                printed.add(part, CUT)
            else:
                apart = tag in (f"{W}drawing", f"{W}pict", f"{W}object", *_NOTE_REFERENCES)
                printed.add(part, CUT if apart else "")
                walk(child)
                printed.add(part, CUT if apart else END if tag == f"{W}p" else "")

    walk(root)
    (printed.margins if margin else printed.full).append("".join(full))


def _paragraph_segments(p) -> List[str]:
    """Visible text of one paragraph, split wherever a field or hidden text sits.

    Field results (page numbers, dates) are left out because the converter
    recomputes them, and splitting there keeps "Page 1 of 2" checkable as
    "Page" and "of". Text boxes inside the paragraph are their own paragraphs.
    Deleted words still here are ones LibreOffice prints (tracked.py).
    """
    segments: List[str] = []
    current: List[str] = []
    fields: List[str] = []

    def flush() -> None:
        if current:
            segments.append("".join(current))
            current.clear()

    def walk(el) -> None:
        for child in el:
            tag = child.tag
            if tag in (f"{W}p", f"{MC}Fallback", f"{W}drawing", f"{W}pict"):
                continue
            if tag == f"{W}fldSimple":
                flush()
                continue
            if tag == GONE and child.get("printed") and not fields:
                current.append(child.text or "")
            if tag == f"{W}r":
                rpr = child.find(f"{W}rPr")
                hidden = rpr is not None and (_on(rpr.find(f"{W}vanish")) or _on(rpr.find(f"{W}webHidden")))
                for rc in child:
                    if rc.tag == f"{W}fldChar":
                        kind = rc.get(f"{W}fldCharType")
                        if kind == "begin":
                            flush()
                            fields.append("code")
                        elif kind == "separate" and fields:
                            fields[-1] = "result"
                        elif kind == "end" and fields:
                            fields.pop()
                            flush()
                    elif rc.tag == GONE and rc.get("printed") and not fields:
                        current.append(rc.text or "")
                    elif rc.tag in (f"{W}t", f"{W}delText"):
                        if hidden or fields:
                            flush()
                        else:
                            current.append(rc.text or "")
                    elif rc.tag in (f"{W}tab", f"{W}br", f"{W}cr"):
                        current.append(" ")
                continue
            walk(child)

    walk(p)
    flush()
    return [s for s in segments if len(normalise(s)) >= 3]


def read_pdf_content(path: Path) -> PdfContent:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    texts: List[str] = []
    images = set()
    image_pages: List[int] = []
    unreadable: List[int] = []

    def walk(resources, seen) -> bool:
        if resources is None:
            return False
        resources = resources.get_object()
        drew = False
        xobjects = resources.get("/XObject")
        if xobjects is None:
            return False
        for ref in xobjects.get_object().values():
            key = getattr(ref, "idnum", None) or id(ref)
            xobj = ref.get_object()
            subtype = xobj.get("/Subtype")
            if subtype == "/Image":
                images.add(key)
                drew = True
            elif subtype == "/Form" and key not in seen:
                seen.add(key)
                drew = walk(xobj.get("/Resources"), seen) or drew
        return drew

    for number, page in enumerate(reader.pages, start=1):
        try:
            texts.append(page.extract_text() or "")
        except Exception:  # pypdf stops at some pages, such as those with Kohinoor Devanagari
            try:
                texts.append(reread_page(page, reader))
            except Exception:  # a page docpdf can't read shouldn't stop the other checks
                unreadable.append(number)
                texts.append("")
        if walk(page.get("/Resources"), set()):
            image_pages.append(number)
    text = normalise(" ".join(texts))
    return PdfContent(
        text=text, images=len(images), image_pages=image_pages, pages=len(texts), unreadable=unreadable
    )


_BAR = re.compile(rb"^([\d.]+) [\d.]+ m \1 [\d.]+ l S\s*$", re.M)  # a thin upright line


def has_bar(path: Path) -> bool:
    """Whether LibreOffice drew a bar in the margin beside a tracked change."""
    from pypdf import PdfReader

    try:
        contents = (page.get_contents() for page in PdfReader(str(path)).pages)
        return any(_BAR.search(drawn.get_data()) for drawn in contents if drawn is not None)
    except Exception:  # pypdf raises many types for odd files, and then docpdf has seen no bar
        return False
