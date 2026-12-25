"""f-office (https://github.com/f-hq/f-office), the optional second converter.

A young program that reads Word files on its own, without LibreOffice. docpdf uses it by itself only in a version it
was tested with, and only for a document whose page count LibreOffice got wrong (second.py).

f-office reports what it couldn't do as messages of fixed kinds, one JSON line each. docpdf reads those, because the
fonts in its PDFs have names like F332 that say nothing.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .engines import Engine, EngineError, run_apart

# The versions whose PDFs were compared with Word's own on hundreds of documents, newest first.
TESTED = ("0.14.0",)

# Messages about things that don't change what the reader gets. Any other kind, also one that's new, is a problem.
HARMLESS = {
    "font-file-not-added",  # a broken font file on this computer
    "font-substituted",  # read one by one, see read_font
    "face-not-found",  # bold or italic made from the ordinary letters
    "value-not-supported",  # another kind of line, see _NUMBERS for what isn't harmless
    "bar-border-not-supported",  # a line beside a paragraph
    "drawingml-three-d-not-supported",  # a shape drawn flat
    "drawingml-picture-line-not-supported",  # a picture without its outline
}


@dataclass
class Message:
    kind: str
    text: str


@dataclass
class Replaced:
    """A font the document asks for, and the one that was drawn instead."""

    asked: str
    used: str
    same_layout: bool = False  # lines break where the original breaks them


@dataclass
class Report:
    """What f-office said about one conversion."""

    fonts: List[Replaced] = field(default_factory=list)
    trouble: List[str] = field(default_factory=list)  # in its own words


class FOffice(Engine):
    name = "foffice"
    label = "f-office"
    suffixes = (".docx", ".doc")

    def __init__(self) -> None:
        self._found: Optional[tuple] = None
        self.report: Optional[Report] = None

    def _copy(self) -> tuple:
        """Path and version of the copy to use: the first one of a tested version, else the first one there is."""
        if self._found is None:
            copies = [(path, _version(path)) for path in _candidates()]
            tested = [copy for copy in copies if copy[1] in TESTED]
            self._found = (tested + copies + [(None, None)])[0]
        return self._found

    def available(self) -> bool:
        return self._copy()[0] is not None

    def location(self) -> Optional[str]:
        return self._copy()[0]

    def version(self) -> Optional[str]:
        return self._copy()[1]

    def tested(self) -> bool:
        return self._copy()[1] in TESTED

    def convert(self, src: Path, workdir: Path, timeout: float) -> Path:
        path = self.location()
        if path is None:
            raise EngineError("f-office isn't installed.")
        self.report = None
        pdf = workdir / (src.stem + ".pdf")
        # Without --format it writes for whoever seems to be calling, which a coding agent's environment changes.
        # Without --markup-mode it would print comments and marked changes.
        command = [path, "convert", str(src), "--to", "pdf", "--out", str(pdf)]
        command += ["--markup-mode", "no-markup", "--format", "json"]
        code, _, said = run_apart(command, _env(), timeout)
        messages, error = read_messages(said)
        if code or not pdf.exists():
            detail = (error or "").replace(str(src), "the document").replace(str(pdf), "the PDF")
            raise EngineError(
                "f-office didn't produce a PDF"
                + (f" (exit code {code})" if code else "")
                + (f". It said: {detail}" if detail else ".")
            )
        self.report = read_report(messages)
        return pdf


def read_messages(said: str) -> tuple:
    """f-office's messages, and its error if it gave one. A line docpdf can't read is a message without a kind."""
    messages, error = [], None
    for line in filter(None, map(str.strip, said.splitlines())):
        try:
            entry = json.loads(line)
            text = str(entry.get("message") or "")
        except (ValueError, AttributeError):
            messages.append(Message("", line))
            continue
        if "error" in entry:
            error = text or str(entry["error"])
        else:
            messages.append(Message(str(entry.get("warning") or ""), text))
    return messages, error


# A border drawn another way is harmless, a number written another way isn't.
_NUMBERS = re.compile(r"\belement (?:numFmt|pgNumType)\b")


def read_report(messages: List[Message]) -> Report:
    report = Report()
    for message in messages:
        if message.kind not in HARMLESS or _NUMBERS.search(message.text):
            report.trouble.append(message.text or message.kind)
        elif message.kind == "font-substituted":
            font = read_font(message.text)
            if font is None or "lastresort" in font.used.replace(" ", "").lower():
                # macOS draws an empty box with its last-resort font, for a letter that no other font has.
                report.trouble.append(message.text)
            else:
                report.fonts.append(font)
    return report


_FONT = re.compile(r"font (?P<asked>.+?) is drawn with (?P<used>.+)", re.S)
_SAME = re.compile(r"(?P<used>.+) \S+, which (?:matches its metrics|has its layout)")
_OTHER = re.compile(r"(?P<used>.+) \S+(?: as a fallback|, made for .+)", re.S)


def read_font(text: str) -> Optional[Replaced]:
    """Which font replaced which. None when f-office words it in a way docpdf doesn't know."""
    found = _FONT.fullmatch(text.strip())
    if not found:
        return None
    asked, used = found["asked"], found["used"]
    same = _SAME.fullmatch(used)
    if same:
        return Replaced(asked, same["used"], same_layout=True)
    other = _OTHER.fullmatch(used)
    if not other and "," in used:
        return None
    return Replaced(asked, other["used"] if other else used)


def _candidates() -> List[str]:
    from .addon import own_copies

    override = os.environ.get("DOCPDF_FOFFICE")
    if override:  # one that points nowhere is how a user says: never
        return [override] if Path(override).is_file() else []
    found = [str(path) for path in own_copies()]
    on_path = shutil.which("foffice")
    # Windows also looks in the current folder, and a program lying beside the documents isn't an installed one.
    if on_path and Path(on_path).resolve().parent != Path.cwd():
        found.append(on_path)
    # Where f-office's own installer puts it, which isn't always on the PATH.
    if platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA")
        installed = Path(base) / "f-office" / "bin" / "foffice.exe" if base else None
    else:
        installed = Path.home() / ".local" / "bin" / "foffice"
    if installed is not None and installed.is_file():
        found.append(str(installed))
    return list(dict.fromkeys(found))


def _env() -> dict:
    return dict(os.environ, FOFFICE_NO_AUTO_UPDATE="1")


def _version(path: str) -> Optional[str]:
    try:
        code, out, _ = run_apart([path, "--version"], _env(), 20)
    except EngineError:
        return None
    parts = out.split()
    return parts[1] if code == 0 and len(parts) == 2 and parts[0] == "foffice" else None
