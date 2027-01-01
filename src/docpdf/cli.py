"""docpdf: convert Word documents to PDF, then check the PDF matches."""

from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import shutil
import signal
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import __version__, addon, foffice, folders, left_out, second
from .checks import (
    SourceInfo,
    fonts_not_in_pdf,
    fonts_unchecked_note,
    is_only_symbols,
    is_same_width,
    pages_unchecked_note,
    read_pdf,
    read_source,
    stand_in_note,
    stand_ins,
    symbols_note,
    unexpected_fonts,
    why_doubted,
)
from .content import VISUAL_TRIGGERS, ContentInfo, has_bar, read_content, read_pdf_content
from .engines import Engine, EngineError, all_engines, get_engine
from .evidence import Said, missing_paragraphs, normalise, snippet
from .reread import reread
from .tracked import Changes
from .visible import hidden_paragraphs

SUPPORTED = (".docx", ".doc", ".rtf", ".odt", ".docm", ".dotx", ".dotm", ".dot", ".ott")
READABLE = (".docx", ".docm", ".dotx", ".dotm", ".odt", ".ott")  # the ones whose text docpdf can compare with the PDF

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_ENGINE = 3
EXIT_CHECK = 4
EXIT_STOPPED = 130

NO_CONVERTER = "No converter found. Install LibreOffice (https://www.libreoffice.org/download/) and run docpdf again."


@dataclass
class Result:
    source: str
    pdf: Optional[str] = None
    engine: Optional[str] = None  # the converter that made the PDF
    tried: List[dict] = field(default_factory=list)  # the other one, if docpdf tried two, and why it isn't its PDF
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
    hidden_text: List[str] = field(default_factory=list)  # in the PDF, but off the page or under a picture
    hidden_text_checked: bool = False
    images_expected: Optional[int] = None
    images_in_pdf: Optional[int] = None
    image_pages: List[int] = field(default_factory=list)
    layout: List[str] = field(default_factory=list)
    tracked_changes: Optional[dict] = None  # counts, and whether the PDF shows them; None when docpdf can't look
    comments: Optional[int] = None  # how many the document has. The PDF never shows them. None when docpdf can't look
    visual_check: dict = field(default_factory=lambda: {"suggested": False, "reasons": []})
    problems: List[str] = field(default_factory=list)  # one short name per warning, e.g. "fonts were swapped"
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: Optional[str] = None
    seconds: float = 0.0


def main(argv: Optional[List[str]] = None) -> int:
    """Run docpdf. Ctrl-C and a request to end stop the converter too, and clean up."""

    def end(number, frame):
        raise KeyboardInterrupt

    try:
        before = signal.signal(signal.SIGTERM, end)
    except ValueError:  # only the main thread may do that
        before = None
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("docpdf: stopped.", file=sys.stderr)
        return EXIT_STOPPED
    finally:
        if before is not None:
            signal.signal(signal.SIGTERM, before)


def _main(argv: Optional[List[str]]) -> int:
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == ["pages"]:
        from . import pages

        return pages.main(given[1:])
    if given[:1] == ["mcp"]:
        from . import mcp

        return mcp.main(given[1:])
    parser = argparse.ArgumentParser(
        prog="docpdf",
        epilog="docpdf pages FILE draws the pages of a document as pictures, and docpdf mcp lets apps use docpdf "
        "(docpdf pages --help, docpdf mcp --help).",
        description="Convert Word documents (.docx, .doc, .rtf, .odt, and Word's macro and template files) to PDF "
        "with the most faithful converter installed, then check the PDF's page count, fonts, text and pictures against the document.",
    )
    parser.add_argument("files", nargs="*", type=Path, help="documents to convert, or folders with documents in them")
    parser.add_argument(
        "-o", "--outdir", type=Path,
        help="write PDFs here, a folder's subfolders included (default: next to each document)",
    )
    parser.add_argument(
        "-e", "--engine", default="auto", choices=["auto"] + [e.name for e in all_engines()],
        help="converter to use (default: LibreOffice, and f-office too where LibreOffice gets the page count wrong)",
    )
    parser.add_argument("--overwrite", action="store_true", help="replace a PDF that already exists")
    parser.add_argument("--strict", action="store_true", help="fail (exit 4) when a document gets a warning")
    parser.add_argument("--timeout", type=float, default=180, help="seconds a converter may take for a document (default 180)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("--engines", action="store_true", help="list the converters found on this computer")
    parser.add_argument(
        "--add-foffice", action="store_true",
        help=f"download f-office {addon.VERSION}, the optional second converter, for docpdf's own use",
    )
    parser.add_argument("--remove-foffice", action="store_true", help="delete docpdf's own copy of f-office")
    parser.add_argument("--version", action="version", version=f"docpdf {__version__}")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        # Windows gives a pipe or a file an old encoding without most characters. One of them mustn't stop the run.
        sys.stdout.reconfigure(errors="backslashreplace")

    if args.add_foffice or args.remove_foffice:
        # On their own only, so a rule that lets "docpdf --json ..." run unasked never lets a download through.
        if len(given) != 1:
            parser.error("--add-foffice and --remove-foffice can't be combined with anything else")
        return addon.add() if args.add_foffice else addon.remove()
    if args.engines:
        return _list_engines(args.json)
    if not args.files:
        parser.error("give at least one document to convert")

    engine = _pick_engine(args.engine)
    if engine is None:
        msg = (
            "f-office isn't installed. See https://github.com/RazorII/docpdf#a-second-converter."
            if args.engine == "foffice"
            else NO_CONVERTER
        )
        if args.json:
            print(json.dumps({"error": msg, "results": []}, indent=2))
        else:
            print(f"docpdf: {msg}", file=sys.stderr)
        return EXIT_NO_ENGINE

    if args.outdir:
        try:
            args.outdir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            parser.error(f"can't make the output folder: {exc}")

    written: Dict[Path, Path] = {}
    other = _Other() if args.engine == "auto" else None
    jobs, looked_in, results = _jobs(_filled_in(args.files), args.outdir)
    if not args.json:
        for folder in looked_in:
            print(folders.summary(folder), flush=True)
        for result in results:
            _print_human(result)
    for path, outdir in jobs:
        result = convert_one(path, engine, outdir, args.overwrite, args.timeout, written, other)
        results.append(result)
        if not args.json:
            _print_human(result)

    if args.json:
        found = [{"folder": str(f.path), "documents": len(f.documents), "other_files": f.others} for f in looked_in]
        print(json.dumps({"engine": engine.name, "folders": found, "results": [asdict(r) for r in results]}, indent=2))

    if any(not r.ok for r in results):
        return EXIT_FAILED
    if args.strict and any(r.warnings for r in results):
        return EXIT_CHECK
    return EXIT_OK


Job = Tuple[Path, Optional[Path]]  # a document, and the folder its PDF goes into. None: next to the document


def _filled_in(paths: List[Path]) -> List[Path]:
    """The files that a name with * or ? stands for, on Windows. On other systems the shell has done this already."""
    if platform.system() != "Windows":
        return paths
    filled: List[Path] = []
    for path in paths:
        found: List[str] = []
        if "*" in path.name or "?" in path.name:
            # [ is an ordinary letter in a file's name on Windows. Word keeps a "~$" file beside an open document.
            found = sorted(glob.glob(str(path).replace("[", "[[]")))
            found = [name for name in found if not os.path.basename(name).startswith("~$")]
        filled += map(Path, found) if found else [path]
    return filled


def _jobs(paths: List[Path], outdir: Optional[Path]) -> Tuple[List[Job], List[folders.Folder], List[Result]]:
    """What to convert, the folders looked into, and a failed result for each folder that gave nothing."""
    jobs: List[Job] = []
    looked_in, failed = [], []
    for path in paths:
        if not path.is_dir():
            jobs.append((path, outdir))
            continue
        folder = folders.look_in(path, SUPPORTED)
        looked_in.append(folder)
        jobs += [(document, folders.outdir_for(document, path, outdir)) for document in folder.documents]
        for inside, why in folder.unread:
            failed.append(Result(source=str(inside), error=f"couldn't open this folder ({why})."))
        if not folder.documents and not folder.unread:
            failed.append(Result(source=str(path), error="there's no Word document in this folder."))
    return _without_repeats(jobs), looked_in, failed


def _target(src: Path, outdir: Optional[Path]) -> Path:
    return (outdir or src.parent) / (src.stem + ".pdf")


def _same_file(a: Path, b: Path) -> bool:
    """Also true for two spellings of one file, like Report.pdf and report.pdf on most Macs."""
    try:
        return os.path.samefile(a, b)
    except OSError:  # one of them doesn't exist
        return os.path.abspath(a) == os.path.abspath(b)


def _without_repeats(jobs: List[Job]) -> List[Job]:
    """The documents without those given twice. A link to one under another name makes its own PDF, so it stays."""
    kept: List[Job] = []
    by_file: Dict[object, List[Job]] = {}  # so that a folder with thousands of documents takes no time here
    for job in jobs:
        try:
            there = os.stat(job[0])
            file: object = (there.st_dev, there.st_ino)
        except OSError:
            file = os.path.abspath(job[0])
        same = by_file.setdefault(file, [])
        if not any(_same_target(other, job) for other in same):
            same.append(job)
            kept.append(job)
    return kept


def _spelling(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _same_entry(a: Path, b: Path) -> bool:
    """Whether two paths name one entry in a folder. A link and the file it points to are two."""
    try:
        return os.path.samestat(os.lstat(a), os.lstat(b))
    except OSError:
        return False


def _same_target(first: Job, second: Job) -> bool:
    (a, _), (b, _) = first, second
    one, other = _target(*first), _target(*second)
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
    other: Optional[_Other] = None,
) -> Result:
    """Convert and check one document. written maps each PDF this run already made to its document.

    With other, the second converter gets a try when the first one's PDF has the wrong page count.
    """
    started = time.monotonic()
    result = Result(source=str(src), engine=engine.name)
    try:
        if not src.is_file():
            raise EngineError("file not found.")
        if src.suffix.lower() not in SUPPORTED:
            raise EngineError(f"not a supported document type (use {', '.join(SUPPORTED)}).")
        if src.suffix.lower() not in engine.suffixes:
            raise EngineError(f"{engine.label} can't read {src.suffix.lower()} files. Leave out --engine for this one.")
        if left_out.is_locked(src):
            raise EngineError(left_out.LOCKED)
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
            (tmp / "out2").mkdir()
            staged = tmp / "in" / ("document" + src.suffix.lower())
            shutil.copyfile(src, staged)
            if engine.name == "foffice":
                _refuse_tracked_changes(src)
            produced = engine.convert(staged, tmp / "out", timeout)
            if engine.note:
                result.warnings.append(engine.note)
                result.problems.append("the plain renderer was used")
            content = _check(result, src, produced, engine)
            if other is not None and second.PAGES in result.problems:
                result, produced = _try_other(result, produced, src, staged, tmp / "out2", timeout, other, content)
            result.comments = left_out.count_comments(src)
            if result.comments:
                result.notes.append(left_out.comments_note(result.comments))
            dest.parent.mkdir(parents=True, exist_ok=True)
            partial = dest.with_name(dest.name + ".docpdf-partial")
            try:
                shutil.copyfile(produced, partial)
                if dest.exists() and not overwrite:  # somebody else made one while the converter ran
                    raise EngineError(f"{dest.name} appeared while docpdf was converting, so it was left alone.")
                os.replace(partial, dest)
            finally:
                partial.unlink(missing_ok=True)
            if written is not None:
                written[dest] = src
        result.ok = True
    except (EngineError, OSError) as exc:  # OSError: a folder that can't be written, a full disk
        result.error = str(exc)
        if result.pdf and not Path(result.pdf).exists():
            result.pdf = None
    result.seconds = round(time.monotonic() - started, 2)
    return result


class _Other:
    """The second converter in a run over many documents: looked for once, and mentioned once if it's missing."""

    def __init__(self) -> None:
        self.engine = get_engine("foffice")
        self.mentioned = False

    def advice(self) -> Optional[str]:
        """What the user could do to have it, or None when it's there, switched off, or this has been said."""
        if self.engine.tested() or self.mentioned:
            return None
        self.mentioned = True
        build = addon.build_for_this_computer()
        how = (
            f" docpdf --add-foffice downloads it ({build.size / 1_000_000:.0f} MB) for docpdf's own use."
            if build and not os.environ.get("DOCPDF_FOFFICE")
            else ""
        )
        if self.engine.available():
            found = self.engine.version() or "in an unknown version"
            return (
                f"f-office is installed ({found}), but this docpdf was tested with {' and '.join(foffice.TESTED)} "
                f"only, so it wasn't tried.{how}"
            )
        return (
            "f-office, an optional second converter, gets some documents' pages right that LibreOffice doesn't, "
            f"perhaps this one's too.{how}"
            if how
            else None
        )


def _try_other(
    first: Result, first_pdf: Path, src: Path, staged: Path, workdir: Path, timeout: float, other: _Other, content
) -> Tuple[Result, Path]:
    """Convert with the second converter too, and return the better result with its PDF."""
    if second.why_unsuited(src.suffix, first, content):
        return first, first_pdf
    advice = other.advice()
    if advice:
        first.notes.append(advice)
    engine = other.engine
    if not engine.available() or not engine.tested():
        return first, first_pdf
    result = Result(source=first.source, pdf=first.pdf, engine=engine.name)
    try:
        pdf = engine.convert(staged, workdir, min(timeout, second.LONGEST))
        _check(result, src, pdf, engine)
        why = second.why_refused(first, result, first_pdf, pdf)
    except EngineError as exc:
        first.tried = [{"engine": engine.name, "pages": None, "problems": [], "reason": str(exc)}]
        first.notes.append(f"docpdf also tried {engine.label}, but it failed: {exc} This is LibreOffice's PDF.")
        return first, first_pdf
    if why:
        first.tried = [{"engine": engine.name, "pages": result.pages, "problems": result.problems, "reason": why}]
        first.notes.append(f"docpdf also tried {engine.label}, but kept LibreOffice's PDF: {why}.")
        return first, first_pdf
    result.tried = [
        {"engine": first.engine, "pages": first.pages, "problems": first.problems, "reason": second.PAGES}
    ]
    result.notes.insert(
        0,
        f"{engine.label} made this PDF, because LibreOffice's had {first.pages} "
        f"page{'s' if first.pages != 1 else ''} instead of {first.expected_pages}. {_UNTAGGED}",
    )
    return result, pdf


_UNTAGGED = (
    "f-office's PDFs lack accessibility tags and the document's language, which matters for screen readers. "
    "For a PDF that has them, use --engine libreoffice."
)


def _refuse_tracked_changes(src: Path) -> None:
    if read_content(src).changes:
        raise EngineError(
            "this document has tracked changes, and f-office would print it as if they were accepted, without a sign "
            "of what was deleted. Leave out --engine for this one, or accept or reject the changes first."
        )


def _check(result: Result, src: Path, pdf: Path, engine: Engine) -> ContentInfo:
    """Fill in the result. Returns what docpdf read in the document."""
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
    elif not source.pages:
        result.notes.append(pages_unchecked_note(src.suffix))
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

    result.fonts_checked = source.fonts_checked or engine.report is not None
    if engine.report is not None:
        _check_reported(result, source, engine)
    elif not source.fonts_checked:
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

    return _check_content(result, src, pdf)


def _check_reported(result: Result, source: SourceInfo, engine: Engine) -> None:
    """The fonts f-office says it replaced, and what else it says went wrong."""
    swapped = []
    for font in engine.report.fonts:
        if font.same_layout or is_same_width(font.asked, font.used):
            result.stand_ins.append({"requested": font.asked, "used": font.used})
            result.notes.append(
                f"{font.asked} isn't on this computer, so {font.used} stood in. It has the same letter widths, so "
                "lines and pages break as they would in the original; only the letter shapes differ slightly."
            )
        elif source.word_fonts is not None and font.asked not in source.word_fonts:
            result.notes.append(f"{font.used} stands in for {font.asked}, which the document uses for no words.")
        else:
            swapped.append(font)
    result.fonts_not_in_pdf = [font.asked for font in engine.report.fonts]
    if swapped:
        result.unexpected_fonts = list(dict.fromkeys(font.used for font in swapped))
        pairs = "; ".join(f"{font.used} instead of {font.asked}" for font in swapped[:4])
        more = len(swapped) - 4
        result.warnings.append(
            f"Fonts were swapped: the PDF uses {pairs}{f' and {more} more' if more > 0 else ''}. Install the missing "
            f"font{'s' if len(swapped) != 1 else ''} and convert again."
        )
        result.problems.append("fonts were swapped")
    if engine.report.trouble:
        said = engine.report.trouble
        more = len(said) - 2
        result.warnings.append(
            f"{engine.label} couldn't draw everything as the document has it. It said: {'; '.join(said[:2])}"
            + (f" and {more} more message{'s' if more != 1 else ''}" if more > 0 else "")
            + "."
        )
        result.problems.append(REPORTED)


REPORTED = "the converter reported a problem"


def _check_content(result: Result, src: Path, pdf: Path) -> ContentInfo:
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
            _check_hidden(result, content, in_pdf.text, pdf)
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
    elif result.engine == "foffice":
        result.notes.append(
            "docpdf can't tell whether this document has tracked changes. f-office prints a document as if they were "
            "accepted, without saying so."
        )

    reasons = list(result.problems)
    if result.engine == "foffice":
        # Seen in tests: page numbers that were gone, which the text check leaves out because a converter counts anew.
        reasons.append("f-office made it, a young converter")
    reasons += [f for f in content.features if f in VISUAL_TRIGGERS]
    if not content.text_checked:
        suffix = src.suffix.lower()
        reasons.append(
            "docpdf couldn't check this document's text"
            if content.notes or suffix in READABLE
            else f"docpdf can't look inside {suffix} files"
        )
    result.visual_check = {"suggested": bool(reasons), "reasons": reasons}
    return content


def _check_hidden(result: Result, content: ContentInfo, pdf_text: str, pdf: Path) -> None:
    try:
        hidden = hidden_paragraphs(content.paragraphs, pdf_text, pdf, content.said)
    except Exception:  # odd files make pypdf raise many types. The other checks don't depend on this one
        result.notes.append("docpdf couldn't check whether some of the text is off the page or covered.")
        return
    result.hidden_text_checked = True
    result.hidden_text = [snippet(segments) for segments in hidden]
    if hidden:
        more = len(hidden) - 2
        result.warnings.append(
            "Some of the document's text is in the PDF, but can't be seen there: "
            + "; ".join(f'"{s}"' for s in result.hidden_text[:2])
            + (f" and {more} more passage{'s' if more != 1 else ''}" if more > 0 else "")
            + ". It's off the page, or under a picture or a filled area."
        )
        result.problems.append("some text can't be seen")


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
    first = all_engines()[0]  # the other one only helps out, so it can't take the first one's place
    return first if first.available() else None


def _list_engines(as_json: bool) -> int:
    rows = []
    for engine in all_engines():
        row = {
            "name": engine.name,
            "label": engine.label,
            "available": engine.available(),
            "location": engine.location(),
            "version": engine.version() if engine.available() else None,
        }
        if engine.name == "foffice":
            row["tested"] = engine.tested()  # auto uses it only then
        rows.append(row)
    if as_json:
        print(json.dumps({"engines": rows}, indent=2))
    else:
        print("Converters (docpdf uses LibreOffice, and tries f-office where the page count comes out wrong):")
        for row in rows:
            if row["available"]:
                version = f" {row['version']}" if row["version"] else ""
                unused = "" if row.get("tested", True) else " (not a version docpdf was tested with, so not used)"
                print(f"  {row['label']}{version}: {row['location']}{unused}")
            else:
                print(f"  {row['label']}: not installed" + (" (optional)" if "tested" in row else ""))
    return EXIT_OK if rows[0]["available"] else EXIT_NO_ENGINE


def _print_human(r: Result) -> None:
    name = Path(r.source).name
    if not r.ok:
        print(f"FAIL  {name}: {r.error}", file=sys.stderr, flush=True)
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
    sys.stdout.flush()  # so a long run shows each document when it's done


if __name__ == "__main__":
    sys.exit(main())
