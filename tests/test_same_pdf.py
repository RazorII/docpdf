"""One PDF per document: a second document with the same target must not replace the first one's PDF."""

from __future__ import annotations

import json
import os
import unicodedata

import pytest

from conftest import make_docx, make_rtf
from docpdf import cli
from docpdf.content import read_pdf_content


def convert(capsys, *args):
    code = cli.main(["--json", *map(str, args)])
    return code, json.loads(capsys.readouterr().out)["results"]


def words(pdf) -> str:
    return read_pdf_content(pdf).text


@pytest.fixture
def two_reports(tmp_path):
    for folder in ("a", "b", "out"):
        (tmp_path / folder).mkdir()
    return (make_docx(tmp_path / "a" / "report.docx", ["Kettle report."]),
            make_docx(tmp_path / "b" / "report.docx", ["Lantern report."]))


@pytest.mark.parametrize("options", [[], ["--overwrite"]])
def test_two_documents_of_one_name(tmp_path, capsys, libreoffice, two_reports, options):
    first, second = two_reports
    code, results = convert(capsys, *options, "-o", tmp_path / "out", first, second)
    assert code == cli.EXIT_FAILED
    assert [r["ok"] for r in results] == [True, False]
    assert results[1]["error"] == (
        f"report.pdf was already written in this run, from {first}. Convert this one with a different -o folder."
    )
    assert results[1]["pdf"] is None  # that PDF belongs to the other document
    assert words(tmp_path / "out" / "report.pdf") == "kettlereport"


def test_without_an_outdir_both_are_converted(capsys, libreoffice, two_reports):
    code, results = convert(capsys, *two_reports)
    assert code == cli.EXIT_OK
    assert len({r["pdf"] for r in results}) == 2


def test_overwrite_still_replaces_an_older_pdf(tmp_path, capsys, libreoffice, two_reports):
    first, second = two_reports
    convert(capsys, "-o", tmp_path / "out", first)
    code, _ = convert(capsys, "--overwrite", "-o", tmp_path / "out", second)
    assert code == cli.EXIT_OK
    assert words(tmp_path / "out" / "report.pdf") == "lanternreport"


def test_two_formats_beside_each_other(tmp_path, capsys, libreoffice):
    code, results = convert(capsys, "--overwrite", make_docx(tmp_path / "x.docx", ["Kettle."]),
                            make_rtf(tmp_path / "x.rtf", "Lantern."))
    assert code == cli.EXIT_FAILED
    assert [r["ok"] for r in results] == [True, False]
    assert words(tmp_path / "x.pdf") == "kettle"


@pytest.mark.parametrize("options", [[], ["--overwrite"]])
def test_the_same_document_twice_is_converted_once(tmp_path, capsys, libreoffice, monkeypatch, options):
    document = make_docx(tmp_path / "once.docx", ["Kettle."])
    monkeypatch.chdir(tmp_path)
    code, results = convert(capsys, *options, document, "once.docx", tmp_path / "." / "once.docx")
    assert code == cli.EXIT_OK
    assert len(results) == 1 and results[0]["ok"]


def test_a_missing_document_twice_is_reported_once(tmp_path, capsys, libreoffice):
    code, results = convert(capsys, tmp_path / "nope.docx", tmp_path / "nope.docx")
    assert code == cli.EXIT_FAILED
    assert [r["error"] for r in results] == ["file not found."]


def test_a_link_with_its_own_name_gets_its_own_pdf(tmp_path, capsys, libreoffice):
    document = make_docx(tmp_path / "plain.docx", ["Kettle."])
    try:
        os.symlink(document, tmp_path / "linked.docx")
    except OSError:
        pytest.skip("this system doesn't let the test make a link")
    code, results = convert(capsys, document, tmp_path / "linked.docx")
    assert code == cli.EXIT_OK
    assert (tmp_path / "plain.pdf").exists() and (tmp_path / "linked.pdf").exists()


def test_a_pdf_that_is_a_link_is_replaced_not_followed(tmp_path, capsys, libreoffice):
    """b.pdf links to a.pdf. Each document writes its own, so neither takes the other's place."""
    a, b = make_docx(tmp_path / "a.docx", ["Kettle."]), make_docx(tmp_path / "b.docx", ["Lantern."])
    (tmp_path / "a.pdf").write_bytes(b"older")
    try:
        os.symlink(tmp_path / "a.pdf", tmp_path / "b.pdf")
    except OSError:
        pytest.skip("this system doesn't let the test make a link")
    code, results = convert(capsys, "--overwrite", a, b)
    assert code == cli.EXIT_OK, results
    assert words(tmp_path / "a.pdf") == "kettle" and words(tmp_path / "b.pdf") == "lantern"
    assert not (tmp_path / "b.pdf").is_symlink()


@pytest.mark.parametrize("names", [("Report.docx", "REPORT.docx"),
                                   tuple(unicodedata.normalize(form, "Café.docx") for form in ("NFC", "NFD"))],
                         ids=["upper and lower case", "an accent in one character or two"])
def test_one_document_spelled_two_ways_is_converted_once(tmp_path, capsys, libreoffice, names):
    """One file where the disk takes both names for the same, as a Mac's does. Elsewhere a second name stands in."""
    assert names[0] != names[1]
    document = make_docx(tmp_path / names[0], ["Kettle."])
    other = tmp_path / names[1]
    if not other.exists():
        os.link(document, other)
    code, results = convert(capsys, document, other)
    assert code == cli.EXIT_OK
    assert len(results) == 1 and results[0]["ok"]


def test_names_that_differ_only_in_case(tmp_path, capsys, libreoffice):
    """One PDF on a disk that ignores case, as most Macs and Windows do, and two on one that doesn't."""
    for folder in ("a", "b", "out"):
        (tmp_path / folder).mkdir()
    one_file = (tmp_path / "OUT").exists()
    upper = make_docx(tmp_path / "a" / "Report.docx", ["Kettle report."])
    lower = make_docx(tmp_path / "b" / "report.docx", ["Lantern report."])
    code, results = convert(capsys, "--overwrite", "-o", tmp_path / "out", upper, lower)
    assert [r["ok"] for r in results] == [True, not one_file]
    assert code == (cli.EXIT_FAILED if one_file else cli.EXIT_OK)
    assert words(tmp_path / "out" / "Report.pdf") == "kettlereport"
