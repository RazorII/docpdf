"""docpdf pages: the pages of a document as pictures."""

from __future__ import annotations

import json
import struct
import zlib

import pytest

from conftest import make_docx
from docpdf import cli, pages
from standins import libreoffice_makes, line, pdf

RED = "1 0 0 rg 0 0 595 421 re f\n"  # the lower half of the page


def decoded(file):
    """Width, height, bytes a pixel, and the pixels of a PNG docpdf wrote."""
    data = file.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, at = [], 8
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + size]
        assert struct.unpack(">I", data[at + 8 + size : at + 12 + size])[0] == zlib.crc32(kind + body)
        chunks.append((kind, body))
        at += 12 + size
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    width, height, depth, colour = struct.unpack(">IIBB", chunks[0][1][:10])
    each = {0: 1, 2: 3}[colour]
    rows = zlib.decompress(chunks[1][1])
    assert depth == 8 and len(rows) == height * (width * each + 1)
    lines = [rows[y * (width * each + 1) :][: width * each + 1] for y in range(height)]
    assert all(row[0] == 0 for row in lines)
    return width, height, each, [row[1:] for row in lines]


def run(capsys, *args):
    code = cli.main(["pages", "--json", *map(str, args)])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture
def three(tmp_path):
    return pdf(tmp_path / "three.pdf", [line("One"), RED, line("Three")])


def test_a_pdf_is_drawn_page_by_page(tmp_path, three, capsys):
    code, said = run(capsys, three, "-o", tmp_path / "out")
    assert code == cli.EXIT_OK and said["pages"] == 3 and said["conversion"] is None and said["error"] is None
    assert [p["page"] for p in said["pictures"]] == [1, 2, 3]
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [f"three-page-{n}.png" for n in (1, 2, 3)]


def test_what_is_on_the_page_is_in_the_picture(tmp_path, three, capsys):
    _, said = run(capsys, three, "-o", tmp_path / "out", "--size", 400)
    width, height, each, rows = decoded(tmp_path / "out" / "three-page-2.png")
    assert (width, height) == (said["pictures"][1]["width"], said["pictures"][1]["height"])
    assert height == 400 and width in (282, 283) and each == 3
    assert rows[20][:3] == b"\xff\xff\xff" and rows[380][:3] == b"\xff\x00\x00"  # not blue: red comes first


def test_a_page_without_colour_makes_a_grey_picture(tmp_path, three, capsys):
    run(capsys, three, "-o", tmp_path / "out", "-p", 1)
    _, _, each, rows = decoded(tmp_path / "out" / "three-page-1.png")
    assert each == 1 and any(min(row) < 100 for row in rows), "the word is there"


def test_padded_rows_are_read_right():
    rows = b"\x01\x02\x03\x04\x05\x06\xee\xee" + b"\x07\x08\x09\x0a\x0b\x0c\xee\xee"
    made = pages.png(2, 2, 8, rows)
    body = made[made.index(b"IDAT") + 4 : made.index(b"IEND") - 8]
    assert zlib.decompress(body) == b"\x00\x01\x02\x03\x04\x05\x06\x00\x07\x08\x09\x0a\x0b\x0c"


@pytest.mark.parametrize(
    "text, meant",
    [(None, [1, 2, 3, 4, 5]), ("2", [2]), ("1,3-4", [1, 3, 4]), ("4-", [4, 5]), ("4-99", [4, 5]), (" 5 , 1 ", [1, 5]),
     ("2-3,3", [2, 3])],
)
def test_which_pages(text, meant):
    assert pages.chosen(text, 5) == meant


@pytest.mark.parametrize("text", ["", "x", "0", "3-1", "1,,2", "-2", "1-2-3", "6", "6-9"])
def test_pages_that_make_no_sense(text):
    with pytest.raises(pages.PagesError):
        pages.chosen(text, 5)


def test_a_wrong_range_is_refused_before_anything_runs(tmp_path, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["pages", str(tmp_path / "a.docx"), "-p", "two"])
    assert stopped.value.code == cli.EXIT_USAGE and "write 1,3-5" in capsys.readouterr().err


def test_a_word_document_brings_the_findings_and_leaves_no_pdf(tmp_path, monkeypatch, capsys):
    doc = make_docx(tmp_path / "a.docx", ["Some words"], stored_pages=1)
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("Some words"), line("More")]))
    code, said = run(capsys, doc)
    assert code == cli.EXIT_OK and [p["page"] for p in said["pictures"]] == [1, 2]
    assert said["conversion"]["problems"] == ["the page count differs"] and said["conversion"]["pdf"] is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a-page-1.png", "a-page-2.png", "a.docx", "lo.pdf"]


def test_the_findings_are_printed_too(tmp_path, monkeypatch, capsys):
    doc = make_docx(tmp_path / "a.docx", ["Some words"], stored_pages=1)
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("Some words"), line("More")]))
    assert cli.main(["pages", str(doc)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith("WARN  a.docx: 2 of 2 pages drawn\n") and "counted 1 page" in out and "a-page-2.png" in out


def test_a_picture_that_is_there_is_kept(tmp_path, three, capsys):
    (tmp_path / "three-page-3.png").write_text("mine")
    code, said = run(capsys, three)
    assert code == cli.EXIT_FAILED and "three-page-3.png already exists" in said["error"]
    assert (tmp_path / "three-page-3.png").read_text() == "mine" and not (tmp_path / "three-page-1.png").exists()
    assert run(capsys, three, "--overwrite")[0] == cli.EXIT_OK
    assert decoded(tmp_path / "three-page-3.png")


def test_a_picture_that_is_too_big_is_drawn_smaller(tmp_path, three, capsys):
    _, full = run(capsys, three, "-p", 1, "-o", tmp_path / "full")
    _, small = run(capsys, three, "-p", 1, "-o", tmp_path / "small", "--max-kb", 1)
    assert full["pictures"][0]["height"] == 1200 and 300 <= small["pictures"][0]["height"] < 1200


def test_page_numbers_line_up_in_a_long_document(tmp_path, capsys):
    long = pdf(tmp_path / "long.pdf", [line("x")] * 11)
    _, said = run(capsys, long, "-p", "2,11", "-o", tmp_path / "out", "--size", 100)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["long-page-02.png", "long-page-11.png"]


def test_files_that_cannot_be_drawn(tmp_path, capsys):
    from pypdf import PdfWriter

    locked = PdfWriter()
    locked.add_blank_page(100, 100)
    locked.encrypt("secret", algorithm="RC4-128")
    locked.write(str(tmp_path / "locked.pdf"))
    (tmp_path / "broken.pdf").write_bytes(b"not a PDF")
    for name, why in [("locked.pdf", "needs a password"), ("broken.pdf", "can't be read"), ("no.pdf", "not found")]:
        code, said = run(capsys, tmp_path / name)
        assert code == cli.EXIT_FAILED and why in said["error"] and said["pictures"] == [], name


def test_without_a_converter(tmp_path, monkeypatch, capsys, three):
    monkeypatch.setattr(cli, "_pick_engine", lambda name: None)
    code, said = run(capsys, make_docx(tmp_path / "a.docx", ["x"]))
    assert code == cli.EXIT_NO_ENGINE and "LibreOffice" in said["error"]
    assert run(capsys, three)[0] == cli.EXIT_OK, "a PDF needs none"


def test_a_real_document(tmp_path, libreoffice, capsys):
    code, said = run(capsys, make_docx(tmp_path / "a.docx", ["First page", "Second page"], stored_pages=2))
    assert code == cli.EXIT_OK and said["pages"] == 2 and said["conversion"]["warnings"] == []
    assert any(min(row) < 100 for row in decoded(tmp_path / "a-page-2.png")[3])
