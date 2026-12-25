"""docpdf with the real f-office, in the copy that docpdf --add-foffice downloads.

They run only when DOCPDF_TEST_FOFFICE is set, as CI does after adding it: the suite itself never downloads anything.
"""

from __future__ import annotations

import json
import os

import pytest

import wordxml
from conftest import make_docx, make_rich_docx
from docpdf import addon, cli
from docpdf.foffice import FOffice
from standins import libreoffice_makes, line, pdf

pytestmark = pytest.mark.skipif(not os.environ.get("DOCPDF_TEST_FOFFICE"), reason="DOCPDF_TEST_FOFFICE isn't set")

ONE, TWO = "The harbour office opens at nine", "The ferry leaves from the eastern pier"


@pytest.fixture(autouse=True)
def real(monkeypatch):
    monkeypatch.delenv("DOCPDF_FOFFICE")
    assert addon.own_copies(), "run docpdf --add-foffice first"


def convert(capsys, *args):
    code = cli.main(["--json", *map(str, args)])
    return code, json.loads(capsys.readouterr().out)["results"][0]


def test_docpdfs_own_copy_is_found():
    engine = FOffice()
    assert engine.tested() and engine.version() == addon.VERSION
    assert engine.location() == str(addon.own_copies()[0])


def test_it_takes_over_where_the_page_count_is_wrong(tmp_path, capsys, monkeypatch):
    doc = make_docx(tmp_path / "a b é.docx", [ONE, TWO], font="Arial", stored_pages=2)
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line(ONE), line(TWO), ""], font="Arial"))
    code, r = convert(capsys, doc)
    assert code == cli.EXIT_OK and r["engine"] == "foffice" and r["pages"] == 2, r
    assert r["text_checked"] and r["hidden_text_checked"] and r["missing_text"] == r["hidden_text"] == []


def test_pictures_text_boxes_and_headers(tmp_path, capsys):
    code, r = convert(capsys, "-e", "foffice", make_rich_docx(tmp_path / "rich.docx"))
    assert code == cli.EXIT_OK and r["missing_text"] == r["hidden_text"] == [], r
    assert r["images_expected"] == r["images_in_pdf"] == 1 and r["hidden_text_checked"]


def test_a_missing_font_is_read_from_its_messages(tmp_path, capsys):
    doc = make_docx(tmp_path / "a.docx", [ONE], font="Docpdf Nonexistent Sans", stored_pages=1)
    code, r = convert(capsys, "-e", "foffice", doc)
    assert code == cli.EXIT_OK and r["problems"] == ["fonts were swapped"], r
    assert "Docpdf Nonexistent Sans" in r["fonts_not_in_pdf"] and r["unexpected_fonts"], r


def test_its_own_error_is_passed_on(tmp_path, capsys):
    (tmp_path / "a.docx").write_text("not a Word file")
    code, r = convert(capsys, "-e", "foffice", tmp_path / "a.docx")
    assert code == cli.EXIT_FAILED and "It said:" in r["error"] and str(tmp_path) not in r["error"], r


def test_tracked_changes_are_refused(tmp_path, capsys):
    doc = wordxml.docx(tmp_path / "a.docx", wordxml.para(wordxml.run(ONE), wordxml.deleted("not at noon")))
    code, r = convert(capsys, "-e", "foffice", doc)
    assert code == cli.EXIT_FAILED and "tracked changes" in r["error"]
