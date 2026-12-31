"""Documents that are put together in another way than Word's own, and ones docpdf can't read.

A .docx is a zip, and its parts may have any name: the relationships say what each one is, with a target relative to
the part or from the top of the package. Whatever docpdf can't read, it says so, and the other checks go on.
"""

from __future__ import annotations

import json

import pytest

from conftest import make_docx
from docpdf import cli, content
from docpdf.content import NO_MAIN_PART, STRICT, UNREADABLE, PdfContent, normalise, read_content
from wordxml import (HIDE, as_pdfs, change_parts, checked, deleted, docx, inserted, note_ref, para, picture, png, ref,
                     run, section, text)

FEE = para(run("The fee is "), deleted("1,200 dollars"), inserted("950 dollars"), run(" per month."))
WORDS = "Harborline default"


def letter(path, settings="", **more):
    """A letter with a header, a logo and a tracked change."""
    parts = dict(body=FEE + para(run("Signed "), picture("logo")), sections=section(ref("top")),
                 headers={"top": WORDS}, pictures={"logo": png(200, 30, 30)})
    return docx(path, settings=settings, **{**parts, **more})


def absolute(path):
    """The same document, with every target from the top of the package."""
    return change_parts(path, lambda name, xml: xml if name != "word/_rels/document.xml.rels" else xml.replace(
        'Target="', 'Target="/word/'))


def renamed(path):
    """The same document, with its main part under another name, as some programs write it."""
    return change_parts(path, lambda name, xml: xml.replace("word/document.xml", "word/document2.xml"),
                        rename=lambda name: name.replace("document.xml", "document2.xml"))


def both(path):
    return renamed(absolute(path))


@pytest.mark.parametrize("change", [absolute, renamed, both])
def test_other_targets_and_names_get_every_check(tmp_path, libreoffice, change):
    whole = change(letter(tmp_path / "whole.docx"))
    hidden = change(letter(tmp_path / "hidden.docx", settings=HIDE))
    bare = letter(tmp_path / "bare.docx", body=text("The fee is 950 dollars per month.") + text("Signed"),
                  headers={"top": " "}, pictures={})
    pdfs = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [whole, hidden, bare])
    good = checked(whole, pdfs[whole])
    assert good.problems == ["tracked changes are shown"]
    assert good.tracked_changes == {"inserted": 1, "deleted": 1, "moved": 0, "formatting": 0, "shown": True}
    assert (good.images_expected, good.images_in_pdf) == (1, 1)
    lost = checked(whole, pdfs[bare])
    assert WORDS in lost.missing_text
    assert {"text is missing", "a picture is missing"} <= set(lost.problems)
    assert checked(hidden, pdfs[hidden]).warnings == []


def test_without_a_main_part_every_header_is_expected(tmp_path):
    document = docx(tmp_path / "lost.docx", text("Body."), headers={"unused": WORDS, "also": "Second default"})
    change_parts(document, lambda name, xml: xml.replace("word/document.xml", "word/elsewhere.xml") if name == "_rels/.rels"
                 else xml, rename=lambda name: name.replace("word/document.xml", "word/other.xml"))
    info = read_content(document, PdfContent(normalise("Body."), 0, [], 1))
    assert info.paragraphs == [[WORDS], ["Second default"]]
    assert info.notes == [NO_MAIN_PART]
    assert info.changes is None


def strict(path):
    """A Strict Open XML document has the same elements in other namespaces."""
    return change_parts(path, lambda name, xml: xml.replace(
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main", "http://purl.oclc.org/ooxml/wordprocessingml/main"
    ).replace("http://schemas.openxmlformats.org/officeDocument/2006/relationships",
              "http://purl.oclc.org/ooxml/officeDocument/relationships"))


def test_strict_open_xml_is_not_called_checked(tmp_path, libreoffice):
    document = strict(letter(tmp_path / "strict.docx"))
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document])
    assert result.text_checked is False
    assert STRICT in result.notes
    assert result.tracked_changes is None
    assert result.visual_check == {"suggested": True, "reasons": ["docpdf couldn't check this document's text"]}


@pytest.mark.parametrize("number", ["1'", '1"', "1]", ""])
@pytest.mark.parametrize("settings", ["", HIDE])
def test_any_footnote_id_is_read(tmp_path, number, settings):
    """Quotes and brackets are odd in an id, but a file can have them."""
    document = docx(tmp_path / "note.docx", para(f'<w:del w:id="5" w:author="Ann">{note_ref("ID")}</w:del>') + text("After."),
                    footnotes={"ID": run("Walnut trees near the wall.")}, settings=settings)
    odd = number.replace('"', "&quot;")
    change_parts(document, lambda name, xml: xml.replace('w:id="ID"', f'w:id="{odd}"'))
    paragraphs = [p[0] for p in read_content(document, PdfContent(normalise("After."), 0, [], 1)).paragraphs]
    assert ("Walnut trees near the wall." in paragraphs) is not settings


def nested(path):
    """Tables in tables, deeper than Python follows."""
    deep = "<w:tbl><w:tr><w:tc>" * 1500 + text("Core.") + "</w:tc></w:tr></w:tbl>" * 1500
    make_docx(path, ["Kettle."])
    return change_parts(path, lambda name, xml: xml.replace("<w:body>", "<w:body>" + deep) if name == "word/document.xml"
                        else xml)


def cut_short(path):
    make_docx(path, ["Kettle."])
    return change_parts(path, lambda name, xml: xml[:-20] if name == "word/document.xml" else xml)


def not_a_zip(path):
    path.write_bytes(b"Kettle.")
    return path


@pytest.mark.parametrize("make", [nested, cut_short, not_a_zip])
def test_a_document_docpdf_cannot_read_is_a_note(tmp_path, make):
    info = read_content(make(tmp_path / "odd.docx"), PdfContent("kettle", 0, [], 1))
    assert info.notes == [UNREADABLE]
    assert not info.text_checked and not info.images_checked and info.changes is None


def test_the_other_documents_of_a_run_go_on(tmp_path, libreoffice, capsys, monkeypatch):
    first, second = make_docx(tmp_path / "a.docx", ["Kettle."], stored_pages=1), make_docx(tmp_path / "b.docx", ["Lantern."])
    read = content._read_docx

    def fails_once(path, *args):
        if path.name == "a.docx":
            raise SyntaxError("invalid predicate")
        return read(path, *args)

    monkeypatch.setattr(content, "_read_docx", fails_once)
    code = cli.main(["--json", str(first), str(second)])
    results = json.loads(capsys.readouterr().out)["results"]
    assert code == cli.EXIT_OK
    assert [(r["ok"], r["text_checked"]) for r in results] == [(True, False), (True, True)]
    assert results[0]["notes"] == [UNREADABLE]
