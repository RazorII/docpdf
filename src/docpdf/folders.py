"""Folders on the command line: which documents are in them, and where their PDFs go."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


_ONE_THING = (".app", ".rtfd")  # folders that the Mac shows as a single file, so nothing is written into them


@dataclass
class Folder:
    path: Path
    documents: List[Path] = field(default_factory=list)
    others: int = 0  # files docpdf doesn't convert
    unread: List[Tuple[Path, str]] = field(default_factory=list)  # folders inside that couldn't be opened, and why


def look_in(path: Path, suffixes) -> Folder:
    """Every document in a folder and the folders inside it, in the order of their names.

    Hidden files and folders are passed over, and so are the "~$" files Word keeps beside an open document. A link to
    another folder isn't followed, because it can lead out of this one or in a circle.
    """
    found = Folder(path)

    def unreadable(error: OSError) -> None:
        found.unread.append((Path(error.filename or path), error.strerror or str(error)))

    for here, folders, files in os.walk(path, onerror=unreadable):
        shown = [name for name in folders if not name.startswith(".")]
        folders[:] = sorted(name for name in shown if not name.lower().endswith(_ONE_THING))
        found.others += len(shown) - len(folders)
        for name in sorted(files):
            if name.startswith((".", "~$")):
                continue
            document = Path(here) / name
            if document.suffix.lower() in suffixes:
                found.documents.append(document)
            else:
                found.others += 1
    return found


def outdir_for(document: Path, folder: Path, outdir: Optional[Path]) -> Optional[Path]:
    """Where the PDF goes with -o: the same place in the output folder that the document has in its own."""
    return outdir / document.parent.relative_to(folder) if outdir else None


def summary(folder: Folder) -> str:
    number, others = len(folder.documents), folder.others
    return f"{folder.path}: {number} Word document{'s' if number != 1 else ''}" + (
        f", and {others} other file{'s' if others != 1 else ''} left alone" if others else ""
    )
