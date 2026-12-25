"""Stand-ins for the two converters, and small PDFs for them to hand out, so the choice between them can be tested on
any computer, without LibreOffice or f-office."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from docpdf.engines import LibreOffice

FONT_TABLE = (
    "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n1 beginbfrange\n<20> <7E> <0020>\nendbfrange\n"
)

PROGRAM = '''
import json, os, shutil, sys, time
here = os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json"), encoding="utf-8"))
if sys.argv[1:] == ["--version"]:
    print("foffice " + plan["version"])
    raise SystemExit
with open(os.path.join(here, "calls.txt"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": sys.argv[1:], "update": os.environ.get("FOFFICE_NO_AUTO_UPDATE")}) + "\\n")
time.sleep(plan["sleep"])
for line in plan["says"]:
    print(line if isinstance(line, str) else json.dumps(line), file=sys.stderr)
if plan["pdf"]:
    shutil.copyfile(plan["pdf"], sys.argv[sys.argv.index("--out") + 1])
raise SystemExit(plan["exit"])
'''


def said(kind: str, message: str) -> dict:
    return {"count": 1, "message": message, "warning": kind}


class Foffice:
    """A program that answers like f-office and hands out the PDF it's given."""

    def __init__(self, folder: Path, version: str = "0.14.0") -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.plan = {"version": version, "pdf": None, "says": [], "exit": 0, "sleep": 0}
        (folder / "program.py").write_text(PROGRAM, encoding="utf-8")
        if os.name == "nt":
            self.path = folder / "foffice.cmd"
            self.path.write_text(f'@"{sys.executable}" "{folder / "program.py"}" %*\n', encoding="utf-8")
        else:
            self.path = folder / "foffice"
            self.path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{folder / "program.py"}" "$@"\n')
            self.path.chmod(0o755)
        self.set()

    def set(self, **plan) -> "Foffice":
        self.plan.update({k: str(v) if isinstance(v, Path) else v for k, v in plan.items()})
        (self.folder / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        return self

    @property
    def calls(self) -> list:
        log = self.folder / "calls.txt"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def libreoffice_makes(monkeypatch, pdf: Path) -> None:
    def convert(self, src, workdir, timeout):
        made = workdir / (src.stem + ".pdf")
        made.write_bytes(pdf.read_bytes())
        return made

    monkeypatch.setattr(LibreOffice, "__init__", lambda self: setattr(self, "_soffice", "stand-in"))
    monkeypatch.setattr(LibreOffice, "convert", convert)
    monkeypatch.setattr(LibreOffice, "version", lambda self: "0")


def line(text: str, x: float = 72, y: float = 700) -> str:
    return f"BT /F1 12 Tf 1 0 0 1 {x} {y} Tm ({text}) Tj ET\n"


def pdf(path: Path, pages, font: str = "LiberationSerif", web=(), inside=(), bookmarks=(), pictures: int = 0,
        forms=(), states=None, transparent: bool = False) -> Path:
    """A PDF whose pages have these content streams.

    web and inside are links: (page, address) and (page, page it leads to). /P0 and on are pictures, /X0 and on the
    drawings in forms, which are (content stream, more entries).
    """
    from pypdf import PdfWriter
    from pypdf.annotations import Link
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

    writer = PdfWriter()

    def stream(data, **more):
        made = DecodedStreamObject()
        made.set_data(data if isinstance(data, bytes) else data.encode("latin-1"))
        made.update({NameObject("/" + key): value for key, value in more.items()})
        return writer._add_object(made)

    fonts = DictionaryObject({NameObject("/F1"): writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/TrueType"),
        NameObject("/BaseFont"): NameObject("/" + font),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        NameObject("/FirstChar"): NumberObject(32),
        NameObject("/Widths"): ArrayObject([NumberObject(500)] * 95),
        NameObject("/ToUnicode"): stream(FONT_TABLE),
    }))})
    drawings = DictionaryObject()
    for number in range(pictures):
        more = {"SMask": NumberObject(0)} if transparent else {}
        drawings[NameObject(f"/P{number}")] = stream(
            bytes([number]), Subtype=NameObject("/Image"), Width=NumberObject(1), Height=NumberObject(1),
            ColorSpace=NameObject("/DeviceGray"), BitsPerComponent=NumberObject(8), **more,
        )
    resources = DictionaryObject({NameObject("/Font"): fonts, NameObject("/XObject"): drawings})
    for number, (content, more) in enumerate(forms):
        entries = {key: ArrayObject(map(FloatObject, value)) for key, value in more.items()}
        drawings[NameObject(f"/X{number}")] = stream(
            content, Subtype=NameObject("/Form"), Resources=DictionaryObject({NameObject("/Font"): fonts}), **entries
        )
    if states:
        resources[NameObject("/ExtGState")] = DictionaryObject({
            NameObject("/" + name): DictionaryObject({NameObject("/" + k): v for k, v in values.items()})
            for name, values in states.items()
        })
    for content in pages:
        page = writer.add_blank_page(595, 842)
        page[NameObject("/Resources")] = resources
        page[NameObject("/Contents")] = stream(content)
    for number, address in web:
        writer.add_annotation(number, Link(rect=(10, 10, 50, 20), url=address))
    for number, goal in inside:
        link = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject(map(NumberObject, (10, 30, 50, 40))),
            NameObject("/Dest"): ArrayObject([writer.pages[goal].indirect_reference, NameObject("/Fit")]),
        })
        writer.add_annotation(number, link)
    for title in bookmarks:
        writer.add_outline_item(title=title, page_number=0)
    writer.write(path)
    return path
