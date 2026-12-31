"""docpdf pages: the pages of a document as pictures, so that a person or an assistant can look at them.

A Word document is converted and checked as always, into a scratch folder, and the pages of that PDF are drawn. A PDF
is drawn as it is. PDFium does the drawing (pypdfium2), and the PNG files are written here, so no picture library is
needed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import tempfile
import zlib
from dataclasses import asdict
from pathlib import Path
from typing import Callable, List, Optional, Tuple

SIZE = 1200  # pixels on a page's longer side: about 100 to the inch on A4, enough to read 9-point text
SMALLEST, LARGEST = 100, 6000
_LEAST = 300  # --max-kb never makes a page smaller than this


class PagesError(Exception):
    """Why the pages couldn't be drawn, in plain words."""


def ranges(text: str) -> List[Tuple[int, Optional[int]]]:
    """What "1,3-5" or "4-" says, as first and last pages. None: up to the end."""
    found = []
    for part in text.split(","):
        match = re.fullmatch(r"\s*([0-9]{1,7})\s*(?:(-)\s*([0-9]{1,7})?\s*)?", part)
        if not match:
            raise PagesError(f'"{part.strip()}" isn\'t a page or a range of pages (write 1,3-5 or 4-).')
        first = int(match[1])
        last = int(match[3]) if match[3] else None if match[2] else first
        if first < 1 or (last is not None and last < first):
            raise PagesError(f'"{part.strip()}" isn\'t a range of pages.')
        found.append((first, last))
    return found


def chosen(text: Optional[str], count: int) -> List[int]:
    """The page numbers meant in a PDF with count pages. A range may end past the last page, but not start there."""
    pages = set()
    for first, last in ranges(text) if text is not None else [(1, None)]:
        if first > count:
            raise PagesError(f"there's no page {first}: it has {count} page{'s' if count != 1 else ''}.")
        pages.update(range(first, min(last or count, count) + 1))
    return sorted(pages)


def png(width: int, height: int, stride: int, rgb: bytes) -> bytes:
    """A PNG from rows of red, green and blue bytes. stride is a row's length with its padding."""
    line = width * 3
    pixels = rgb if stride == line else b"".join(rgb[y * stride : y * stride + line] for y in range(height))
    pixels = pixels[: line * height]
    colour, red = 2, pixels[0::3]
    if red == pixels[1::3] and red == pixels[2::3]:  # black, white and grey only: a third of the bytes
        colour, pixels, line = 0, red, width
    rows = b"".join(b"\x00" + pixels[start : start + line] for start in range(0, line * height, line))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


def _picture(page, size: int, most: Optional[int]) -> Tuple[bytes, int, int]:
    """The page as a PNG with its width and height, drawn smaller until it has at most `most` bytes."""
    longer = max(page.get_width(), page.get_height())
    if not longer > 0:
        raise PagesError("a page has no size.")
    while True:
        # A hair less, because PDFium rounds up: 1200 stays 1200.
        bitmap = page.render(scale=max(size - 0.01, 1) / longer, rev_byteorder=True)
        data = png(bitmap.width, bitmap.height, bitmap.stride, bytes(bitmap.buffer))
        if most is None or len(data) <= most or size <= _LEAST:
            return data, bitmap.width, bitmap.height
        size = max(int(size * 0.75), _LEAST)


def draw(
    pdf: Path, wanted: Optional[str], size: int, most: Optional[int], target: Callable[[int, int], Path], overwrite: bool
) -> Tuple[int, List[dict]]:
    """Draw the wanted pages. Returns the PDF's page count and what was written. target(page, count) names a file."""
    try:
        import pypdfium2
    except ImportError as exc:
        raise PagesError("pypdfium2, which draws the pages, isn't installed. Install docpdf again.") from exc

    try:
        document = pypdfium2.PdfDocument(str(pdf.absolute()))
    except pypdfium2.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PagesError("this PDF needs a password to open.") from exc
        raise PagesError("this PDF can't be read.") from exc
    try:
        try:
            document.init_forms()  # or what was typed into a form's fields doesn't show
        except Exception:  # the pages can still be drawn without them
            pass
        count = len(document)
        if not count:
            raise PagesError("this PDF has no pages.")
        files = [(number, target(number, count)) for number in chosen(wanted, count)]
        if not overwrite:
            for _, file in files:
                if os.path.lexists(file):
                    raise PagesError(
                        f"{file.name} already exists. Use --overwrite to replace it, or -o to write elsewhere."
                    )
        drawn = []
        for number, file in files:
            try:
                data, width, height = _picture(document[number - 1], size, most)
            except (pypdfium2.PdfiumError, MemoryError) as exc:
                raise PagesError(f"page {number} can't be drawn.") from exc
            file.parent.mkdir(parents=True, exist_ok=True)
            partial = file.with_name(file.name + ".docpdf-partial")
            try:
                partial.write_bytes(data)
                os.replace(partial, file)
            finally:
                partial.unlink(missing_ok=True)
            drawn.append({"page": number, "file": str(file), "width": width, "height": height})
        return count, drawn
    finally:
        document.close()


def main(argv: List[str]) -> int:
    from . import cli

    parser = argparse.ArgumentParser(
        prog="docpdf pages",
        description="Draw the pages of a Word document or a PDF as PNG pictures. A Word document is converted and "
        "checked first; its PDF isn't kept.",
        epilog="To convert a folder that is called pages, write docpdf ./pages.",
    )
    parser.add_argument("file", type=Path, help="a Word document or a PDF")
    parser.add_argument("-p", "--pages", metavar="1,3-5", help="which pages to draw (default: all)")
    parser.add_argument("-o", "--outdir", type=Path, help="write the pictures here (default: next to the file)")
    parser.add_argument(
        "--size", type=int, default=SIZE, help=f"pixels on a page's longer side, {SMALLEST} to {LARGEST} (default {SIZE})"
    )
    parser.add_argument("--max-kb", type=int, metavar="N", help="draw a page smaller when its picture has more than N KB")
    parser.add_argument("--overwrite", action="store_true", help="replace pictures that already exist")
    parser.add_argument("--timeout", type=float, default=180, help="seconds a converter may take (default 180)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if not SMALLEST <= args.size <= LARGEST:
        parser.error(f"--size must be from {SMALLEST} to {LARGEST}")
    if args.max_kb is not None and args.max_kb < 1:
        parser.error("--max-kb must be 1 or more")
    if args.pages is not None:
        try:
            ranges(args.pages)  # before a conversion, which may take a while
        except PagesError as exc:
            parser.error(str(exc))

    src: Path = args.file
    said = {"source": str(src), "pages": None, "pictures": [], "conversion": None, "error": None}

    def target(number: int, count: int) -> Path:
        return (args.outdir or src.parent) / f"{src.stem}-page-{number:0{len(str(count))}d}.png"

    code = cli.EXIT_OK
    try:
        with tempfile.TemporaryDirectory(prefix="docpdf-pages-") as tmp:
            pdf = src
            if src.suffix.lower() != ".pdf":
                engine = cli._pick_engine("auto")
                if engine is None:
                    code = cli.EXIT_NO_ENGINE
                    raise PagesError(cli.NO_CONVERTER)
                result = cli.convert_one(src, engine, Path(tmp), False, args.timeout, None, cli._Other())
                pdf, result.pdf = Path(result.pdf or tmp), None  # the PDF goes when the pictures are there
                said["conversion"] = asdict(result)
                if not result.ok:
                    raise PagesError(result.error or "the conversion failed.")
            elif not src.is_file():
                raise PagesError("file not found.")
            most = args.max_kb * 1000 if args.max_kb else None
            said["pages"], said["pictures"] = draw(pdf, args.pages, args.size, most, target, args.overwrite)
    except (PagesError, OSError) as exc:
        said["error"] = str(exc)
        code = code or cli.EXIT_FAILED
    if args.json:
        print(json.dumps(said, indent=2))
    else:
        _print_human(src.name, said)
    return code


def _print_human(name: str, said: dict) -> None:
    if said["error"]:
        print(f"FAIL  {name}: {said['error']}", file=sys.stderr, flush=True)
        return
    found = said["conversion"] or {"warnings": [], "notes": []}
    count, drawn = said["pages"], said["pictures"]
    print(f"{'WARN' if found['warnings'] else 'OK  '}  {name}: {len(drawn)} of {count} page{'s' if count != 1 else ''} drawn")
    for picture in drawn:
        print(f"      {picture['file']}")
    for warning in found["warnings"]:
        print(f"      {warning}")
    for note in found["notes"]:
        print(f"      Note: {note}")
