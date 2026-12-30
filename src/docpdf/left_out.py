"""What a PDF can't show of a document: its comments, and everything when the document is locked.

The converters leave comments out, and none of them can open a file that needs a password. Neither is a fault of the
PDF, but whoever sent the document should hear about it.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

from . import oldword

_DOCX = (".docx", ".docm", ".dotx", ".dotm")
_COMMENTS_PART = re.compile(r"(^|/)comments\d*\.xml$")
_RTF_COMMENT = re.compile(rb"\\annotation(?![a-z0-9])")

LOCKED = (
    "this document is locked, usually with a password, and docpdf can't open it. Open it in the program it was made "
    "with, save a copy without the password, and convert that."
)


def is_locked(path: Path) -> bool:
    """Whether the document is encrypted. The file's content decides, not its name."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                # Only an OpenDocument file has this part. It names what's encrypted, and how.
                return "META-INF/manifest.xml" in z.namelist() and b"encryption-data" in z.read("META-INF/manifest.xml")
        return oldword.is_locked(path)
    except Exception:  # a damaged file is for the converter to refuse
        return False


def count_comments(path: Path) -> Optional[int]:
    """How many comments the document has, answers to them included. None when docpdf can't tell."""
    suffix = path.suffix.lower()
    try:
        if suffix in _DOCX:
            return _in_docx(path)
        if suffix in (".odt", ".ott"):
            return _in_odt(path)
        if suffix == ".rtf":
            return len(_RTF_COMMENT.findall(path.read_bytes()))
        return oldword.count_comments(path)
    except Exception:  # odd files raise many types, and this is only for a note
        return None


def _in_docx(path: Path) -> int:
    """The comments that the text refers to. A leftover that nothing refers to isn't one the reader knows."""
    with zipfile.ZipFile(path) as z:
        parts = [name for name in z.namelist() if name.endswith(".xml")]
        stored = {i for name in parts if _COMMENTS_PART.search(name) for i in _ids(z.read(name), "comment")}
        if not stored:
            return 0
        used = set()
        for name in parts:
            if not _COMMENTS_PART.search(name):
                content = z.read(name)
                if b"commentReference" in content:
                    used |= _ids(content, "commentReference")
        return len(stored & used)


def _ids(content: bytes, tag: str) -> set:
    """The ids of every element with this name, in Word's usual namespace or the one of Strict Open XML."""
    found = set()
    for el in ET.fromstring(content).iter():
        if isinstance(el.tag, str) and el.tag.rpartition("}")[2] == tag:
            found |= {value for key, value in el.attrib.items() if key.rpartition("}")[2] == "id"}
    return found


def _in_odt(path: Path) -> int:
    number = 0
    with zipfile.ZipFile(path) as z:
        for name in ("content.xml", "styles.xml"):  # styles.xml holds the headers and footers
            if name in z.namelist():
                root = ET.fromstring(z.read(name))
                number += sum(1 for _ in root.iter("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}annotation"))
    return number


def comments_note(number: int) -> str:
    return (
        "The document has a comment, and it isn't in the PDF."
        if number == 1
        else f"The document has {number} comments, and they aren't in the PDF."
    )
