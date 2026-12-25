"""Whether one PDF of a document has lost links or bookmarks that another PDF of it has.

The numbers of link areas can't be compared: LibreOffice often makes two areas for one link, f-office does so for
others. So this counts what a reader can use: which web addresses are reachable, which places inside the document each
page links to, and how many bookmarks have a title.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Set
from urllib.parse import unquote


@dataclass
class Links:
    addresses: Set[str] = field(default_factory=set)
    inside: Set[tuple] = field(default_factory=set)  # (page, where it leads)
    bookmarks: int = 0


def lost_links(before: Links, after: Links) -> List[str]:
    """What the second PDF lacks, in words for a sentence. Empty when it has everything."""
    lost = []
    if before.addresses - after.addresses:
        lost.append("web links")
    if len(before.inside) > len(after.inside):
        lost.append("links inside the document")
    if before.bookmarks > after.bookmarks:
        lost.append("bookmarks")
    return lost


def read_links(path: Path) -> Links:
    """Raises what pypdf raises for an odd file."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    found = Links()
    numbers = {page.indirect_reference.idnum: n for n, page in enumerate(reader.pages)}
    for number, page in enumerate(reader.pages):
        notes = page.get("/Annots")
        for note in notes.get_object() if notes is not None else []:
            note = note.get_object()
            if note.get("/Subtype") != "/Link":
                continue
            action = note["/A"].get_object() if "/A" in note else {}
            if "/URI" in action:
                # One converter ends an address with "/", or writes %20 for a space, where another doesn't.
                found.addresses.add(unquote(str(action["/URI"])).rstrip("/").casefold())
            else:
                goal = action["/D"] if "/D" in action else note.get("/Dest")
                found.inside.add((number, _place(goal, numbers)))
    found.bookmarks = _titled(reader.outline)
    return found


def _place(goal, numbers) -> tuple:
    goal = goal.get_object() if hasattr(goal, "get_object") else goal
    if not isinstance(goal, list) or not goal:
        return (str(goal),)
    page = goal.raw_get(0) if hasattr(goal, "raw_get") else goal[0]
    return (numbers.get(getattr(page, "idnum", None)), *(str(part) for part in goal[1:]))


def _titled(outline) -> int:
    """Bookmarks with a word in them. LibreOffice also makes some for empty headings, at most with their number."""
    return sum(
        _titled(entry) if isinstance(entry, list) else any(c.isalpha() for c in str(entry.title)) for entry in outline
    )
