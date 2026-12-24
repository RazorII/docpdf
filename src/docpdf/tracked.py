"""Tracked changes: which ones a document holds, and what LibreOffice prints of them.

LibreOffice prints a document the way its own setting shows it. Word's "No Markup" is stored in the file, and
then the PDF reads as if every change were accepted. Otherwise the deleted words are in the PDF, struck through
beside the new ones, and a contract shows both prices.

settle_docx() and settle_odt() rewrite a part's XML so that it reads the way LibreOffice prints it. What that is
comes from converting documents, not from a specification, and the tests convert one of each kind again:

* Hidden: deleted and moved-away words are gone, with their pictures, text boxes and footnotes. Not always, so each
  one leaves a GONE element with its words where it was, and evidence.py looks for those in the PDF.
* Hidden, but still printed as ordinary words: a deletion that also carries a tracked change of its formatting.
  Its pictures are gone. Newer versions of LibreOffice do that (26.2 and 26.8), 24.2 leaves the words out. So both
  readings are possible, reformatted_prints says which one to make, and content.py takes the one that fits the PDF.
* Never marked, shown or hidden: words that the same person inserted and then deleted or moved away again (.docx),
  and the unmarked words of a deleted table row or cell. They print as ordinary words.
* A field prints without a stored result when LibreOffice works it out itself, such as a page number.
* Shown, but nothing to see: changes to sections, tables, rows, cells and numbering, and to the formatting of a
  paragraph mark. In an .odt also changes to paragraph settings.
* Shown, but nothing to read: changes to spaces, line breaks and paragraph marks, and to hidden text that has something
  else beside it (_changes_hidden_text has the rule). The page has the bar in the margin then, and now and then a
  coloured underline. A page or column break gets the bar only when its paragraph holds nothing else. A picture or shape
  has only the bar too, unless it's a deleted picture in the line: that one is crossed out.
* Neither shown nor left out: charts, and pictures, shapes and embedded objects in Word's older format (w:pict and
  w:object), such as an equation from the old editor. A deleted one prints as if nothing had happened to it, whatever
  the setting. So does a floating picture or shape that one person inserted and deleted.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterator, List, Optional

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
CONFIG = "{urn:oasis:names:tc:opendocument:xmlns:config:1.0}"
LOEXT = "{urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0}"
XML = "{http://www.w3.org/XML/1998/namespace}"

GONE = "{docpdf}gone"  # words that were deleted, left out of the text; "printed" once the PDF turns out to have them

_OFF = ("0", "false", "off")
_ADDED = (f"{W}ins", f"{W}moveTo")
_REMOVED = (f"{W}del", f"{W}moveFrom")
_PROPERTIES = tuple(f"{W}{n}" for n in ("rPr", "tblPr", "tblPrEx", "tblGrid", "trPr", "tcPr", "sectPr"))
_UNPRINTED = tuple(f"{W}{n}" for n in ("rPr", "fldChar", "instrText", "delInstrText", "lastRenderedPageBreak"))
_BLANKS = tuple(f"{W}{n}" for n in ("tab", "ptab", "br", "cr"))
_OLD_OBJECTS = (f"{W}pict", f"{W}object")
_OBJECTS = (f"{W}drawing", f"{MC}AlternateContent", *_OLD_OBJECTS)
_PICTURE = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
# The fields that print, and are marked when they're deleted or inserted, though the file stores no result for them
_WORKED_OUT = (
    "PAGE NUMPAGES PAGEREF REF STYLEREF AUTONUM IF MACROBUTTON DATE TIME CREATEDATE SAVEDATE PRINTDATE EDITTIME "
    "AUTHOR LASTSAVEDBY TITLE SUBJECT KEYWORDS COMMENTS FILENAME NUMWORDS NUMCHARS REVNUM"
).split()
_PRINTS = "{docpdf}prints"  # put on the start of such a field
_NOTE_REFS = (f"{W}footnoteReference", f"{W}endnoteReference")


@dataclass
class Changes:
    """The tracked changes in a document or in one part of it."""

    inserted: int = 0
    deleted: int = 0
    moved: int = 0
    formatting: int = 0
    hidden: bool = False  # the document's own setting
    marked: bool = False  # the PDF shows some of them as changes
    readable: bool = False  # ... in colour, which only words and deleted pictures get
    unsure: bool = False  # they're in a header or footer that may be in the PDF
    struck: str = ""  # a deleted passage the PDF shows struck through
    kept: bool = False  # deleted words the PDF shows as ordinary text
    kept_text: str = ""  # ... and an example
    kept_object: bool = False  # a deleted picture, shape or object the PDF shows as if it were still there
    either: bool = False  # hidden deletions with changed formatting: not every LibreOffice prints them
    perhaps_bar: bool = False  # changed hidden text beside which only LibreOffice 24.2 puts a bar

    def __bool__(self) -> bool:
        return bool(self.inserted or self.deleted or self.moved or self.formatting)

    def add(self, other: "Changes", printed: Optional[bool]) -> None:
        """Add another part's changes. An unprinted part is counted, but nothing of it is in the PDF. None: not known."""
        self.inserted += other.inserted
        self.deleted += other.deleted
        self.moved += other.moved
        self.formatting += other.formatting
        self.either = self.either or other.either
        if printed is None:
            self.unsure = self.unsure or other.marked or other.kept or other.kept_object
        elif printed:
            self.marked = self.marked or other.marked
            self.readable = self.readable or other.readable
            self.struck = self.struck or other.struck
            self.kept = self.kept or other.kept
            self.kept_text = self.kept_text or other.kept_text
            self.kept_object = self.kept_object or other.kept_object
            self.perhaps_bar = self.perhaps_bar or other.perhaps_bar

    def mark(self, readable: bool) -> None:
        self.marked = True
        self.readable = self.readable or readable

    def _strike(self, words: str) -> None:
        self.struck = self.struck or _example(words)

    def keep(self, words: str) -> None:
        self.kept = True
        self.kept_text = self.kept_text or _example(words)


def _example(words: str) -> str:
    words = re.sub(r"\s+", " ", words).strip()
    if not any(ch.isalnum() for ch in words):
        return ""
    return words if len(words) <= 60 else words[:57].rstrip() + "..."


# --- .docx


def docx_hides_changes(settings: Optional[ET.Element]) -> bool:
    """Either switch hides every change. The one for formatting alone hides nothing, and tracking may be on or off."""
    view = settings.find(f"{W}revisionView") if settings is not None else None
    return view is not None and any(view.get(f"{W}{name}", "1") in _OFF for name in ("markup", "insDel"))


def settle_docx(root: ET.Element, hidden: bool, reformatted_prints: bool = True) -> Changes:
    """Count a part's tracked changes and leave in it only what LibreOffice prints."""
    found = Changes(hidden=hidden)
    _mark_fields(root)
    moved_away = _count(root, None, found, hidden)
    found.moved = max(found.moved, moved_away)
    if hidden:
        _drop_deleted(root, None, found, reformatted_prints)
    return found


def _mark_fields(root: ET.Element) -> None:
    """Mark the starts of the fields LibreOffice works out. The code can be spread over several runs and changes."""
    fields = []  # the ones open here, a field inside another last
    for el in root.iter():
        if el.tag == f"{W}fldChar":
            kind = el.get(f"{W}fldCharType")
            if kind == "begin":
                fields.append((el, []))
            elif kind == "end" and fields:
                start, code = fields.pop()
                if any(name in _WORKED_OUT for name in "".join(code).upper().split()[:1]):
                    start.set(_PRINTS, "1")
        elif el.tag in (f"{W}instrText", f"{W}delInstrText") and fields:
            fields[-1][1].append(el.text or "")


def _count(parent: ET.Element, author: Optional[str], found: Changes, hidden: bool) -> int:
    """Count the changes below parent; author is who inserted the text around it. Returns the moves' starting ends."""
    moved_away = 0
    for el in parent:
        tag = el.tag
        if tag == f"{MC}Fallback":
            continue
        if tag == f"{W}pPr" or tag in _PROPERTIES:
            _count_properties(parent, el, found, hidden)
            continue
        inside = author
        if tag == f"{W}p":
            before = (found.inserted, found.deleted)
            moved_away += _count(el, None, found, hidden)
            _count_paragraph_mark(el, before, found, hidden)
            bar = None if hidden else _changes_hidden_text(el)
            if bar or (not hidden and (_changes_lone_break(el) or _formats_lone_picture(el))):
                found.mark(readable=False)
            found.perhaps_bar = found.perhaps_bar or bar is False
            continue
        if tag in (f"{W}tr", f"{W}tc") and _is_deleted(el):
            runs = [r for r in _runs(el, unmarked=True) if _prints(r) or _has_field(r)]
            words = "".join(_words(r, boxes=True) for r in runs)
            if words.strip() or any(_has_field(r) for r in runs):
                found.keep(words)
        if tag in _ADDED:
            inside = _author(el)
            if tag == f"{W}ins":
                found.inserted += 1
            else:
                found.moved += 1
            runs = [] if hidden else [r for r in _runs(el, skip_removed_by=inside) if _prints(r) or _has_field(r)]
            if runs:
                found.mark(any(not _is_blank(r) for r in runs))
        elif tag in _REMOVED:
            if tag == f"{W}del":
                found.deleted += 1
            else:
                moved_away += 1
            own = author is not None and author == _author(el)
            objects = [child for r in _runs(el) for child in r if child.tag in _OBJECTS]
            if any(_is_unmarkable(obj) or (own and _floats(obj) and _is_wordless(obj)) for obj in objects):
                found.kept_object = True
            runs = [] if hidden else list(_runs(el))
            if own:
                runs = [r for r in runs if not _vanishes(r)]
                words = "".join(_words(r, boxes=True) for r in runs)
                if words.strip() or any(_has_note(r) or _has_field(r) for r in runs):
                    found.keep(words)
                for obj in objects if runs else ():  # what stands in the line is marked even then
                    if _has_picture(obj) or (_is_wordless(obj) and not _floats(obj) and not _is_unmarkable(obj)):
                        found.mark(readable=_has_picture(obj))
            else:
                printed = [r for r in runs if _prints(r, removed=True) or _has_field(r, removed=True)]
                if printed:
                    found.mark(any(not _is_blank(r) or any(map(_has_picture, r)) for r in printed))
                    if tag == f"{W}del":
                        found._strike("".join(_words(r, boxes=True) for r in runs))
        moved_away += _count(el, inside, found, hidden)
    return moved_away


def _count_properties(owner: ET.Element, props: ET.Element, found: Changes, hidden: bool) -> None:
    for el in props.iter():
        name = el.tag[len(W):] if el.tag.startswith(W) else ""
        if name == "ins" or name == "cellIns":
            found.inserted += props.tag != f"{W}pPr" or el in props.iterfind(f"{W}numPr/{W}ins")
        elif name in ("del", "cellDel"):
            found.deleted += props.tag != f"{W}pPr"
        elif name.endswith("Change") or name == "cellMerge":
            found.formatting += 1
            on_words = name == "rPrChange" and owner.tag == f"{W}r" and _prints(owner, objects=False)
            if not hidden and (on_words or name == "pPrChange"):
                found.mark(readable=name == "pPrChange" or not _is_blank(owner))


def _count_paragraph_mark(p: ET.Element, before: tuple, found: Changes, hidden: bool) -> None:
    """A deleted or inserted paragraph end. Together with the paragraph's own words it's one change."""
    for name, earlier in (("ins", before[0]), ("del", before[1])):
        if p.find(f"{W}pPr/{W}rPr/{W}{name}") is None:
            continue
        if name == "ins":
            found.inserted += found.inserted == earlier
        else:
            found.deleted += found.deleted == earlier
        found.marked = found.marked or not hidden


def _changes_hidden_text(p: ET.Element) -> Optional[bool]:
    """Whether hidden text was inserted, moved here or reformatted where LibreOffice puts the bar beside it. None: no
    hidden text was. False: it was, somewhere a current LibreOffice puts no bar, though 24.2 may.

    The text takes no room. A line has the bar when it holds such text and something to see, or when the next line
    starts with such text and this one is empty or has something to see. Hidden text that nobody changed counts as the
    start of a line too. A page or column break counts as the end of the paragraph.
    """
    changed = {r for added in _additions(p) for r in _runs(added, skip_removed_by=_author(added))}
    changed |= {r for r in _runs(p) if _format_changed(r)}
    if not any(_vanishes(r) for r in changed):
        return None
    for stretch in "".join(_outline(r, r in changed) for r in _runs(p)).split("|"):
        lines = stretch.split("n")
        for line, following in zip(lines, [*lines[1:], ""]):
            if ("s" in line and "h" in line) or (following.startswith("h") and ("s" in line or not line)):
                return True
    return False


def _outline(run: ET.Element, changed: bool) -> str:
    """A letter for each thing in a run: s(een), n(ew line), h(idden and changed), u(nchanged and hidden), or | for a
    page or column break."""
    hidden = ("h" if changed else "u") if _vanishes(run) else ""
    outline = ""
    if _has_field(run, removed=True):
        outline = hidden or "s"
    elif run.tag == f"{M}r":
        return "s"
    for child in run:
        if _is_page_break(child):
            outline += "|"
        elif child.tag in _UNPRINTED or (child.tag in (f"{W}t", f"{W}delText") and not child.text):
            continue
        else:
            outline += hidden or ("n" if child.tag in (f"{W}br", f"{W}cr") else "s")
    return outline


def _is_page_break(el: ET.Element) -> bool:
    return el.tag == f"{W}br" and el.get(f"{W}type") in ("page", "column")


def _changes_lone_break(p: ET.Element) -> bool:
    """Whether a page or column break was inserted or deleted in a paragraph that holds nothing else."""
    inside = [child for run in _runs(p) for child in run if child.tag not in _UNPRINTED]
    return (
        bool(inside)
        and all(map(_is_page_break, inside))
        and any(el.tag in (*_ADDED, *_REMOVED) and next(_runs(el), None) is not None for el in p.iter())
    )


def _formats_lone_picture(p: ET.Element) -> bool:
    """Whether the formatting of a picture's run was changed, and the paragraph holds nothing else."""
    runs = [r for r in _runs(p) if _outline(r, False)]
    return len(runs) == 1 and _format_changed(runs[0]) and any(_has_picture(c) and _is_wordless(c) for c in runs[0])


def _additions(el: ET.Element) -> Iterator[ET.Element]:
    """What was inserted or moved to somewhere below el, but not in a text box inside a run."""
    for child in el:
        if child.tag not in (f"{W}r", f"{M}r", f"{MC}Fallback"):
            if child.tag in _ADDED:
                yield child
            yield from _additions(child)


def _author(el: ET.Element) -> Optional[str]:
    """Who made a change. Without a date LibreOffice doesn't take two changes as the same person's."""
    return el.get(f"{W}author", "") if el.get(f"{W}date") else None


def _is_deleted(row_or_cell: ET.Element) -> bool:
    marks = (f"{W}trPr/{W}del", f"{W}tcPr/{W}cellDel")
    return any(row_or_cell.find(mark) is not None for mark in marks)


def _gone(words: str, reformatted: bool = False) -> List[ET.Element]:
    if not words.strip():
        return []
    mark = ET.Element(GONE, {"reformatted": "1"} if reformatted else {})
    mark.text = words
    return [mark]


def _drop_deleted(parent: ET.Element, author: Optional[str], found: Changes, reformatted_prints: bool) -> None:
    """Take out what LibreOffice leaves out, and put a GONE element with the words in its place."""
    children = []
    for el in parent:
        tag = el.tag
        if tag not in _REMOVED:
            if tag != f"{W}pPr" and tag not in _PROPERTIES:
                inside = None if tag == f"{W}p" else _author(el) if tag in _ADDED else author
                _drop_deleted(el, inside, found, reformatted_prints)
            children.append(el)
            continue
        same = author is not None and author == _author(el)
        left = []
        for run in list(_runs(el)):
            if not same and any(_format_changed(r) for r in run.iter(f"{W}r")):
                found.either = True
            if _keep_run(run, same, tag == f"{W}moveFrom", reformatted_prints):
                left.append(run)
                _drop_deleted(run, None, found, reformatted_prints)
                children.append(run)
            else:
                children += [child for child in run if child.tag == GONE]
        words = "".join(_words(r, boxes=True) for r in left)
        if words.strip() or any(_has_note(r) or _has_field(r) for r in left):
            found.keep(words)
    parent[:] = children


def _keep_run(run: ET.Element, same: bool, moved: bool, reformatted_prints: bool) -> bool:
    """Reduce a hidden deleted run to what still prints. False when nothing does."""
    reformatted = not moved and _format_changed(run)
    whole = not _vanishes(run) if same else reformatted and reformatted_prints
    children = []
    for child in run:
        if child.tag in _OBJECTS:
            boxes = list(child.iter(f"{W}txbxContent"))
            if boxes and not same:
                for parent in list(child.iter()):
                    if any(r.tag == f"{W}r" for r in parent):
                        parent[:] = [
                            kept
                            for r in parent
                            for kept in (
                                [r]
                                if r.tag != f"{W}r" or (reformatted_prints and _format_changed(r))
                                else _gone(_words(r, boxes=True), _format_changed(r))
                            )
                        ]
                printed = any(b.find(f".//{W}r") is not None for b in boxes)
            else:
                printed = bool(boxes)
            if printed:
                children.append(child)
            else:
                again = any(mark.get("reformatted") for mark in child.iter(GONE))
                children += _gone(_words(child, boxes=True) or _gone_words(child), again)
        elif whole or child.tag == f"{W}rPr":
            children.append(child)
        else:
            children += _gone(child.text or "", reformatted) if child.tag in (f"{W}t", f"{W}delText") else []
    run[:] = children
    return any(child.tag not in (f"{W}rPr", GONE) for child in run)


def _gone_words(el: ET.Element) -> str:
    return "".join(mark.text or "" for mark in el.iter(GONE))


def _runs(el: ET.Element, skip_removed_by: Optional[str] = None, unmarked: bool = False) -> Iterator[ET.Element]:
    """The runs below el, but not those of a text box inside a run. unmarked: only those not marked as deleted."""
    for child in el:
        if child.tag == f"{W}r" or child.tag == f"{M}r":
            yield child
        elif child.tag != f"{MC}Fallback" and not (
            child.tag in _REMOVED
            and (unmarked or (skip_removed_by is not None and _author(child) == skip_removed_by))
        ):
            yield from _runs(child, skip_removed_by, unmarked)


def _is_blank(run: ET.Element) -> bool:
    """Whether a run holds nothing to read: only spaces, tabs, line breaks, and pictures or shapes without words."""
    if run.tag == f"{M}r" or _has_field(run, removed=True):
        return False
    return all(
        not (c.text or "").strip() if c.tag in (f"{W}t", f"{W}delText")
        else all(map(_is_blank, _runs(c))) if c.tag in _OBJECTS
        else c.tag in _BLANKS or c.tag in _UNPRINTED
        for c in run
    )


def _format_changed(run: ET.Element) -> bool:
    return run.find(f"{W}rPr/{W}rPrChange") is not None


def _has_note(run: ET.Element) -> bool:
    return any(child.tag in _NOTE_REFS for child in run)


def _has_field(run: ET.Element, removed: bool = False) -> bool:
    """Whether a field starts here that LibreOffice works out. Hidden ones follow the same rule as hidden text."""
    return any(child.get(_PRINTS) for child in run) and (removed or not _vanishes(run))


def _has_picture(obj: ET.Element) -> bool:
    """Whether an object is a picture in the line, or a text box with one. In a group of shapes it counts as a shape."""
    return any(data.get("uri") == _PICTURE for line in obj.iter(f"{WP}inline")
               for data in line.iterfind(f"{A}graphic/{A}graphicData"))


def _floats(obj: ET.Element) -> bool:
    return next(obj.iter(f"{WP}anchor"), None) is not None


def _is_wordless(obj: ET.Element) -> bool:
    """Whether an object isn't a text box, or is an empty one."""
    return not any(map(_prints, _runs(obj)))


def _is_unmarkable(el: ET.Element) -> bool:
    """Whether this is a chart or something in the older format. LibreOffice doesn't mark those as a change."""
    old = el.tag in _OLD_OBJECTS or any(data.get("uri") == _CHART for data in el.iter(f"{A}graphicData"))
    return el.tag in _OBJECTS and old and _is_wordless(el)


def _words(el: ET.Element, boxes: bool = False) -> str:
    """A run's words. With boxes, also those in its text boxes, except the ones deleted there."""
    words = ""
    for child in el:
        if child.tag in (f"{W}t", f"{W}delText"):
            words += child.text or ""
        elif boxes and child.tag not in (f"{MC}Fallback", *_REMOVED):
            words += _words(child, boxes)
    return words


def _vanishes(run: ET.Element) -> bool:
    vanish = run.find(f"{W}rPr/{W}vanish")
    return vanish is not None and vanish.get(f"{W}val", "true") not in _OFF


def _prints(run: ET.Element, removed: bool = False, objects: bool = True) -> bool:
    """Whether a run can be seen, and so its change. Hidden text can, once it's deleted or moved away: LibreOffice
    strikes it through. A page break can't, nor can a picture in the older format. objects=False leaves
    pictures, shapes and text boxes out."""
    if run.tag == f"{M}r":
        return True
    if _vanishes(run) and not removed:
        return False
    return any(
        c.tag not in _UNPRINTED
        and not _is_page_break(c)
        and not (c.tag in _OBJECTS and (not objects or _is_unmarkable(c)))
        and (c.tag not in (f"{W}t", f"{W}delText") or c.text)
        for c in run
    )


# --- .odt


def odt_hides_changes(settings: Optional[ET.Element]) -> bool:
    if settings is None:
        return False
    return any(
        item.get(f"{CONFIG}name") == "ShowRedlineChanges" and (item.text or "").strip() == "false"
        for item in settings.iter(f"{CONFIG}config-item")
    )


def settle_odt(root: ET.Element, hidden: bool, reformatted_prints: bool = True) -> Changes:
    """The same for one part of an .odt.

    Deleted passages are stored apart from the text, with an empty mark where they were. Those that print go back
    to their mark, and a GONE element takes the place of the rest.
    """
    found = Changes(hidden=hidden)
    parents = {child: parent for parent in root.iter() for child in parent}
    deletions = {}
    for tracked in list(root.iter(f"{TEXT_NS}tracked-changes")):
        for region in tracked.iter(f"{TEXT_NS}changed-region"):
            deletion = region.find(f"{TEXT_NS}deletion")
            formatted = region.find(f"{TEXT_NS}format-change") is not None
            _count_region(region, deletion, formatted, found, hidden, reformatted_prints)
            if deletion is not None:
                key = region.get(f"{TEXT_NS}id") or region.get(f"{XML}id") or ""
                prints = not hidden or (formatted and reformatted_prints)
                found.either = found.either or (hidden and formatted)
                deletions[key] = (
                    _inline(deletion, without_frames=hidden) if prints else _gone(_all_words(deletion), formatted)
                )
        parents[tracked].remove(tracked)
    for mark in list(root.iter(f"{TEXT_NS}change")):
        mark.extend(deletions.pop(mark.get(f"{TEXT_NS}change-id") or "", []))
    return found


def _count_region(region, deletion, formatted: bool, found: Changes, hidden: bool, reformatted_prints: bool) -> None:
    insertion = region.find(f"{TEXT_NS}insertion")
    found.formatting += formatted or region.find(f"{TEXT_NS}UnknownChange") is not None
    if deletion is not None:
        words = " ".join(_line(p) for p in deletion if p.tag in (f"{TEXT_NS}p", f"{TEXT_NS}h"))
        if next(deletion.iter(f"{LOEXT}move-id"), None) is not None:
            found.moved += 1
        else:
            found.deleted += 1
            if not hidden:
                found._strike(words)
        noted = next(deletion.iter(f"{TEXT_NS}note"), None) is not None
        if hidden and formatted and reformatted_prints and (words.strip() or noted):
            found.keep(words)
    if insertion is not None and next(insertion.iter(f"{LOEXT}move-id"), None) is None:
        found.inserted += 1
    if not hidden and (formatted or deletion is not None or insertion is not None):
        found.mark(readable=True)


def _all_words(el: ET.Element) -> str:
    """Everything in a deletion but who made it and when."""
    inner = "" if el.tag.endswith("}change-info") else (el.text or "") + "".join(map(_all_words, el))
    return inner + (el.tail or "")


def _line(el: ET.Element) -> str:
    """The words in the line itself, without those of notes and frames."""
    inner = "" if el.tag == f"{TEXT_NS}note" or el.tag.startswith(DRAW) else (el.text or "") + "".join(map(_line, el))
    return inner + (el.tail or "")


def _inline(deletion: ET.Element, without_frames: bool) -> List[ET.Element]:
    """A deletion's content as part of the line it was in. Paragraphs of notes, frames and tables stay their own."""

    def settle(el: ET.Element) -> None:
        for child in list(el):
            if child.tag.startswith(DRAW):
                if without_frames:
                    el.remove(child)
            elif child.tag != f"{TEXT_NS}note" and not child.tag.endswith("}table"):
                settle(child)
                if child.tag in (f"{TEXT_NS}p", f"{TEXT_NS}h"):
                    child.tag, child.tail = f"{TEXT_NS}span", " "

    settle(deletion)
    return [child for child in deletion if not child.tag.endswith("}change-info")]
