"""docpdf: convert Word documents to PDF, then check the PDF matches."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import __version__
from .checks import (
    fonts_not_in_pdf,
    fonts_unchecked_note,
    is_only_symbols,
    read_pdf,
    read_source,
    stand_in_note,
    stand_ins,
    symbols_note,
    unexpected_fonts,
    why_doubted,
)
from .content import VISUAL_TRIGGERS, has_bar, read_content, read_pdf_content
from .engines import Engine, EngineError, all_engines, get_engine
from .evidence import Said, missing_paragraphs, normalise, snippet
from .reread import reread
from .tracked import Changes

SUPPORTED = (".docx", ".doc", ".rtf", ".odt")
READABLE = (".docx", ".odt")  # the ones whose text docpdf can compare with the PDF

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_ENGINE = 3
EXIT_CHECK = 4


@dataclass
class Result:
    source: str
    pdf: Optional[str] = None
    engine: Optional[str] = None
    ok: bool = False
    pages: Optional[int] = None
    expected_pages: Optional[int] = None
    counted_by: Optional[str] = None
    unexpected_fonts: List[str] = field(default_factory=list)
    stand_ins: List[dict] = field(default_factory=list)
    symbol_fonts: List[dict] = field(default_factory=list)  # fonts that only draw symbols the document's own font lacks
    fonts_not_in_pdf: List[str] = field(default_factory=list)
    fonts_checked: bool = False
    missing_text: List[str] = field(default_factory=list)
    unsure_text: List[str] = field(default_factory=list)  # headers and footers that may be missing, or may not belong
    text_checked: bool = False
    images_expected: Optional[int] = None
    images_in_pdf: Optional[int] = None
    image_pages: List[int] = field(default_factory=list)
    layout: List[str] = field(default_factory=list)
    tracked_changes: Optional[dict] = None  # counts, and whether the PDF shows them; None when docpdf can't look
    visual_check: dict = field(default_factory=lambda: {"suggested": False, "reasons": []})
    problems: List[str] = field(default_factory=list)  # one short name per warning, e.g. "fonts were swapped"
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: Optional[str] = None
    seconds: float = 0.0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="docpdf",
        description="Convert Word documents (.docx, .doc, .rtf, .odt) to PDF with the most faithful "
        "converter installed, then check the PDF's page count, fonts, text and pictures against the document.",
    )
    parser.add_argument("files", nargs="*", type=Path, help="documents to convert")
    parser.add_argument("-o", "--outdir", type=Path, help="write PDFs here (default: next to each document)")
    parser.add_argument(
        "-e", "--engine", default="auto", choices=["auto"] + [e.name for e in all_engines()],
        help="converter to use (default: the best one installed)",
    )
    parser.add_argument("--overwrite", action="store_true", help="replace a PDF that already exists")
    parser.add_argument("--strict", action="store_true", help="fail (exit 4) when a document gets a warning")
    parser.add_argument("--timeout", type=float, default=180, help="seconds allowed per document (default 180)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("--engines", action="store_true", help="list the converters found on this computer")
    parser.add_argument("--version", action="version", version=f"docpdf {__version__}")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        # Windows gives a pipe or a file an old encoding without most characters. One of them mustn't stop the run.
        sys.stdout.reconfigure(errors="backslashreplace")

    if args.engines:
        return _list_engines(args.json)
    if not args.files:
        parser.error("give at least one document to convert")

    engine = _pick_engine(args.engine)
    if engine is None:
        msg = (
            "No converter found. Install LibreOffice (https://www.libreoffice.org/download/) "
            "and run docpdf again."
        )
        if args.json:
            print(json.dumps({"error": msg, "results": []}, indent=2))
        else:
            print(f"docpdf: {msg}", file=sys.stderr)
        return EXIT_NO_ENGINE

    if args.outdir:
        args.outdir.mkdir(parents=True, exist_ok=True)

    written: Dict[Path, Path] = {}
    results = [
        convert_one(path, engine, args.outdir, args.overwrite, args.timeout, written)
        for path in _without_repeats(args.files, args.outdir)
    ]

    if args.json:
        print(json.dumps({"engine": engine.name, "results": [asdict(r) for r in results]}, indent=2))
    else:
        for result in results:
            _print_human(result)

    if any(not r.ok for r in results):
        return EXIT_FAILED
    if args.strict and any(r.warnings for r in results):
        return EXIT_CHECK
    return EXIT_OK


def _target(src: Path, outdir: Optional[Path]) -> Path:
    return (outdir or src.parent) / (src.stem + ".pdf")


def _same_file(a: Path, b: Path) -> bool:
    """Also true for two spellings of one file, like Report.pdf and report.pdf on most Macs."""
    try:
        return os.path.samefile(a, b)
    except OSError:  # one of them doesn't exist
        return os.path.abspath(a) == os.path.abspath(b)


def _without_repeats(files: List[Path], outdir: Optional[Path]) -> List[Path]:
    """The documents without those given twice. A link to one under another name makes its own PDF, so it stays."""
    kept: List[Path] = []
    for path in files:
        same = [k for k in kept if _same_file(k, path)]
        if not any(_same_target(k, path, outdir) for k in same):
            kept.append(path)
    return kept


def _spelling(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _same_entry(a: Path, b: Path) -> bool:
    """Whether two paths name one entry in a folder. A link and the file it points to are two."""
    try:
        return os.path.samestat(os.lstat(a), os.lstat(b))
    except OSError:
        return False


def _same_target(a: Path, b: Path, outdir: Optional[Path]) -> bool:
    one, other = _target(a, outdir), _target(b, outdir)
    # Where the disk ignores upper and lower case, Report.docx and report.docx are one document.
    spelled_alike = _spelling(one.name) == _spelling(other.name) and _same_entry(a, b)
    return (one.name == other.name or spelled_alike) and _same_file(one.parent, other.parent)


def convert_one(
    src: Path,
    engine: Engine,
    outdir: Optional[Path],
    overwrite: bool,
    timeout: float,
    written: Optional[Dict[Path, Path]] = None,
) -> Result:
    """Convert and check one document. written maps each PDF this run already made to its document."""
    started = time.monotonic()
    result = Result(source=str(src), engine=engine.name)
    try:
        if not src.is_file():
            raise EngineError("file not found.")
        if src.suffix.lower() not in SUPPORTED:
            raise EngineError(f"not a supported document type (use {', '.join(SUPPORTED)}).")
        dest = _target(src, outdir)
        for pdf, document in (written or {}).items():
            if _same_entry(pdf, dest):  # a link is replaced, not followed, so what it points to stays
                result.pdf = None
                raise EngineError(
                    f"{dest.name} was already written in this run, from {document}. "
                    "Convert this one with a different -o folder."
                )
        result.pdf = str(dest)
        if dest.exists() and not overwrite:
            raise EngineError(f"{dest.name} already exists. Use --overwrite to replace it, or -o to write elsewhere.")

        with tempfile.TemporaryDirectory(prefix="docpdf-") as tmp:
            tmp = Path(tmp)
            # Convert a copy under a plain name: odd characters in the real name
            # can't trip the converter, and no lock files land next to the original.
            (tmp / "in").mkdir()
            (tmp / "out").mkdir()
            staged = tmp / "in" / ("document" + src.suffix.lower())
            shutil.copyfile(src, staged)
            produced = engine.convert(staged, tmp / "out", timeout)
            if engine.note:
                result.warnings.append(engine.note)
                result.problems.append("the plain renderer was used")
            _check(result, src, produced)
            partial = dest.with_name(dest.name + ".docpdf-partial")
            shutil.copyfile(produced, partial)
            os.replace(partial, dest)
            if written is not None:
                written[dest] = src
        result.ok = True
    except EngineError as exc:
        result.error = str(exc)
        if result.pdf and not Path(result.pdf).exists():
            result.pdf = None
    result.seconds = round(time.monotonic() - started, 2)
    return result


def _check(result: Result, src: Path, pdf: Path) -> None:
    if pdf.stat().st_size == 0:
        raise EngineError("the converter wrote an empty PDF.")
    try:
        info = read_pdf(pdf)
    except Exception as exc:  # pypdf raises many types for a broken file
        raise EngineError(f"the converter wrote a PDF that can't be read ({exc}).") from exc
    if info.pages == 0:
        raise EngineError("the converter wrote a PDF with no pages.")
    result.pages = info.pages

    source = read_source(src)
    if source.pages_note:
        result.notes.append(source.pages_note)
    doubt = why_doubted(src, source.pages, info.pages) if source.pages and source.pages != info.pages else None
    if doubt:
        result.notes.append(
            f"The page count wasn't checked: the file says {source.pages} page{'s' if source.pages != 1 else ''}, but "
            f"{doubt}. It was probably saved before every page was laid out."
        )
    elif source.pages:
        result.expected_pages = source.pages
        result.counted_by = source.application
        if source.pages != info.pages:
            who = source.application or "The app that last saved it"
            result.warnings.append(
                f"{who} counted {source.pages} page{'s' if source.pages != 1 else ''} when it last saved "
                f"this file, but the PDF has {info.pages}. The layout has probably shifted."
            )
            result.problems.append("the page count differs")

    result.fonts_checked = source.fonts_checked
    if not source.fonts_checked:
        result.notes.append(fonts_unchecked_note(src.suffix))
    else:
        substitutes = unexpected_fonts(info.fonts, source.fonts)
        pairs, swapped = stand_ins(substitutes, source.fonts, info.fonts)
        symbols = [f for f in swapped if is_only_symbols(info.drawn.get(f))]
        result.unexpected_fonts = [f for f in swapped if f not in symbols]
        result.symbol_fonts = [{"used": f, "characters": info.drawn[f]} for f in symbols]
        result.stand_ins = [{"requested": original, "used": used} for original, used in pairs]
        result.fonts_not_in_pdf = fonts_not_in_pdf(info.fonts, source.fonts, source.uses)
        for original, used in pairs:
            result.notes.append(stand_in_note(original, used))
        for font in symbols:
            result.notes.append(symbols_note(font, info.drawn[font]))
        if result.unexpected_fonts:
            covered = {original for original, _ in pairs}
            missing = [f for f in result.fonts_not_in_pdf if f not in covered]
            likely = [f for f in missing if source.uses.get(f)][:4] or missing[:4]
            hint = (
                f" Most likely missing from this computer: {', '.join(likely)}. Install those fonts and convert again."
                if likely
                else " The document doesn't name the font it expected there, so it was probably a default font."
            )
            result.warnings.append(
                f"Fonts were swapped: the PDF uses {', '.join(result.unexpected_fonts)}, which the document "
                f"doesn't ask for.{hint}"
            )
            result.problems.append("fonts were swapped")

    _check_content(result, src, pdf)


def _check_content(result: Result, src: Path, pdf: Path) -> None:
    try:
        in_pdf = read_pdf_content(pdf)
    except Exception as exc:  # pypdf raises many types for odd files
        result.notes.append(f"The text and image checks couldn't read the PDF ({exc}).")
        in_pdf = None
    content = read_content(src, in_pdf)
    result.notes += content.notes
    if in_pdf is None:
        content.text_checked = content.images_checked = False
    result.layout = content.features

    if in_pdf is not None:
        result.image_pages = in_pdf.image_pages
    if in_pdf is not None and in_pdf.unreadable and content.text_checked:
        content.text_checked = False
        result.warnings.append(_unreadable(in_pdf.unreadable))
        result.problems.append("part of the PDF can't be read")
    if in_pdf is not None and content.text_checked:
        result.text_checked = True
        if content.paragraphs and not in_pdf.text:
            result.warnings.append("The PDF has no readable text, so it can't be searched or copied from.")
            result.problems.append("the PDF has no readable text")
        else:
            result.missing_text = _missing(content.paragraphs, content.said, in_pdf.text, pdf)
            if result.missing_text:
                more = len(result.missing_text) - 2
                shown = "; ".join(f'"{s}"' for s in result.missing_text[:2])
                result.warnings.append(
                    f"Some of the document's text isn't in the PDF: {shown}"
                    + (f" and {more} more passage{'s' if more != 1 else ''}" if more > 0 else "")
                    + ". A text box, header or footer may have been dropped."
                )
                result.problems.append("text is missing")
            unsure = _missing(content.unsure_paragraphs, content.said, in_pdf.text, pdf)
            result.unsure_text = _unsure(unsure, result.missing_text)
            if result.unsure_text:
                more = len(result.unsure_text) - 1
                result.notes.append(
                    "docpdf can't tell whether a header or footer should be in the PDF, and it isn't there: "
                    f'"{result.unsure_text[0]}"'
                    + (f" and {more} more passage{'s' if more != 1 else ''}" if more > 0 else "")
                    + ". Look at the pages if it matters."
                )
    if in_pdf is not None and content.images_checked:
        result.images_expected = content.images
        result.images_in_pdf = in_pdf.images
        if in_pdf.images < content.images:
            result.warnings.append(
                f"The document has {content.images} picture{'s' if content.images != 1 else ''} "
                f"but the PDF has {in_pdf.images}. A picture may be missing."
            )
            result.problems.append("a picture is missing")
        elif in_pdf.images < content.images + content.unsure_images:
            count, apart = content.images + content.unsure_images, content.unsure_images
            result.notes.append(
                f"The document has {count} picture{'s' if count != 1 else ''} but the PDF has {in_pdf.images}. "
                + ("It is" if count == 1 else "One is" if apart == 1 else f"{apart} are")
                + " in a header or footer that may not belong in the PDF, so docpdf can't tell whether a picture is "
                "missing. Look at the pages if it matters."
            )
    if content.changes is not None:
        if in_pdf is not None and content.changes.perhaps_bar and not content.changes.marked and has_bar(pdf):
            content.changes.mark(readable=False)
        _report_changes(result, content.changes)

    reasons = list(result.problems)
    reasons += [f for f in content.features if f in VISUAL_TRIGGERS]
    if not content.text_checked:
        suffix = src.suffix.lower()
        reasons.append(
            "docpdf couldn't check this document's text"
            if content.notes or suffix in READABLE
            else f"docpdf can't look inside {suffix} files"
        )
    result.visual_check = {"suggested": bool(reasons), "reasons": reasons}


def _missing(paragraphs: List[List[str]], said: Said, pdf_text: str, pdf: Path) -> List[str]:
    """The passages that aren't in the PDF. Only when some seem missing, the PDF's text is read a second way."""
    missing = missing_paragraphs(paragraphs, pdf_text, said)
    if missing:
        try:
            missing = missing_paragraphs(missing, normalise(reread(pdf)), said)
        except Exception:  # pypdf raises many types for odd files, and then the first reading stands
            pass
    return [snippet(segments) for segments in missing]


def _unreadable(pages: List[int]) -> str:
    shown = ", ".join(map(str, pages[:5])) + (f" and {len(pages) - 5} more" if len(pages) > 5 else "")
    return (
        f"docpdf couldn't read the text on page{'s' if len(pages) != 1 else ''} {shown} of the PDF, so it can't tell "
        "whether text is missing."
    )


def _unsure(missing: List[str], reported: List[str]) -> List[str]:
    return [text for text in dict.fromkeys(missing) if text not in reported]


def _report_changes(result: Result, changes: Changes) -> None:
    result.tracked_changes = {
        "inserted": changes.inserted,
        "deleted": changes.deleted,
        "moved": changes.moved,
        "formatting": changes.formatting,
        "shown": True if changes.marked else None if changes.unsure else False,
    }
    if not changes:
        return
    if changes.marked:
        how = (
            "the PDF shows them: deleted text is struck through beside the new text "
            f'(for example "{changes.struck}")'
            if changes.struck
            else "the PDF shows them in colour, with bars in the margin"
            if changes.readable
            else "the PDF shows those to pictures, spaces, breaks, paragraph marks or hidden text as bars in the "
            "margin or underlines"
        )
        result.warnings.append(
            f"This document has tracked changes, and {how}. For a clean copy, accept or reject the changes "
            "in the document, then convert again."
        )
        result.problems.append("tracked changes are shown")
    opening = (
        "This document hides its tracked changes, but the PDF still shows"
        if changes.hidden
        else "This document has tracked changes, and the PDF shows"
    )
    if changes.kept_object:
        result.warnings.append(
            f"{opening} a deleted or moved picture, chart or other object as if it were still there. Accept or "
            "reject the changes in the document, then convert again."
        )
        result.problems.append("a deleted picture or object is shown")
    if changes.kept:
        example = f' (for example "{changes.kept_text}")' if changes.kept_text else ""
        result.warnings.append(
            f"{opening} some deleted text as normal text{example}. Accept or reject the changes in the document, "
            "then convert again."
        )
        result.problems.append("deleted text is shown as normal text")
    kept = changes.kept or changes.kept_object
    if changes.unsure and not changes.readable and not kept:
        result.warnings.append(
            "This document has tracked changes in a header or footer, and docpdf can't tell whether the PDF shows "
            "them. Look at the pages, or accept or reject the changes in the document, then convert again."
        )
        result.problems.append("tracked changes may be shown")
    elif not changes.marked and not kept:
        result.notes.append(
            "This document has tracked changes, and its settings hide them: the PDF should read as if they were "
            "accepted."
            if changes.hidden
            else "This document has tracked changes, but nothing in the PDF shows them."
        )


def _pick_engine(name: str) -> Optional[Engine]:
    if name != "auto":
        engine = get_engine(name)
        return engine if engine.available() else None
    for engine in all_engines():
        if engine.available():
            return engine
    return None


def _list_engines(as_json: bool) -> int:
    rows = []
    for engine in all_engines():
        rows.append(
            {
                "name": engine.name,
                "label": engine.label,
                "available": engine.available(),
                "location": engine.location(),
                "version": engine.version() if engine.available() else None,
            }
        )
    if as_json:
        print(json.dumps({"engines": rows}, indent=2))
    else:
        print("Converters, best first (auto uses the first one available):")
        for row in rows:
            if row["available"]:
                version = f" {row['version']}" if row["version"] else ""
                print(f"  {row['label']}{version}: {row['location']}")
            else:
                print(f"  {row['label']}: not installed")
    return EXIT_OK if any(r["available"] for r in rows) else EXIT_NO_ENGINE


def _print_human(r: Result) -> None:
    name = Path(r.source).name
    if not r.ok:
        print(f"FAIL  {name}: {r.error}", file=sys.stderr)
        return
    status = "WARN" if r.warnings else "OK  "
    pages = f"{r.pages} page{'s' if r.pages != 1 else ''}"
    print(f"{status}  {name} -> {r.pdf}  ({pages}, {r.seconds:.1f} s)")
    for warning in r.warnings:
        print(f"      {warning}")
    for note in r.notes:
        print(f"      Note: {note}")
    if r.visual_check.get("suggested"):
        print(f"      Worth a look at the pages: {', '.join(r.visual_check['reasons'])}.")


if __name__ == "__main__":
    sys.exit(main())
