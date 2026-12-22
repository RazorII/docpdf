"""Headers and footers: only the ones LibreOffice prints are expected in the PDF.

Each document is converted for real, and the PDF says which of its headers were printed. A stored header that
isn't printed must not be called missing. The other way round, docpdf can't be sure about every printed one: a
PDF doesn't say where a section starts. The cases below name each of those, and when one of them gets lost, docpdf
says that it can't tell.
"""

from __future__ import annotations

import re
from collections import namedtuple

import pytest

from conftest import NS
from docpdf.content import PdfContent, _changes_show, normalise, read_content, read_pdf_content
from docpdf.engines import LibreOffice
from docpdf.evidence import shows
from wordxml import (HIDE, ODD_EVEN, OFFICE, PAGE_BREAK, as_pdfs, change_parts, checked, deleted, docx, ends, inserted,
                     para, picture, png, ref, run, section, text)

WORDS = {
    "main": "Harborline default", "first": "Firstpage banner", "even": "Evenside strip",
    "main2": "Second default", "first2": "Secondfirst banner", "main3": "Third default",
}
MAIN, FIRST, EVEN = ref("main"), ref("first", "first"), ref("even", "even")
MAIN2, FIRST2, MAIN3 = ref("main2"), ref("first2", "first"), ref("main3")
LETTER = MAIN + FIRST
TWO_COLUMNS = '<w:cols w:num="2" w:space="720"/>'
NUMBERS_FROM_1 = '<w:pgNumType w:start="1"/>'
ONE, TWO, THREE = text("One."), text("Two."), text("Three.")

# printed: the headers in the PDF. unsure: printed ones that docpdf can't be sure about. noted: unprinted ones that it
# can't be sure about either, so it says they aren't there.
Case = namedtuple("Case", "body last printed settings unsure noted", defaults=("", "", ""))


def more(refs: str = "", **properties) -> str:
    """A section that starts where the one before it ends."""
    return section(refs, start="continuous", **properties)


CASES = {
    "one-page letter": Case(ONE, section(LETTER, first_differs=True), "first"),
    "two-page letter": Case(ONE + PAGE_BREAK + TWO, section(LETTER, first_differs=True), "first main"),
    "first-page header switched off": Case(ONE, section(LETTER), "main"),
    "even-page header switched off": Case(ONE + PAGE_BREAK + TWO, section(MAIN + EVEN), "main"),
    # A break in the middle of a page. Word copies "different first page" to the new section.
    "break on page 1 of a letter": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO + PAGE_BREAK + THREE, more(first_differs=True),
        "first main"),
    "columns from page 1 of a letter": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO + PAGE_BREAK + THREE,
        more(first_differs=True, extra=TWO_COLUMNS), "first main"),
    "break in a one-page letter": Case(ONE + ends(section(LETTER, first_differs=True)) + TWO, more(), "first"),
    "own header after a break": Case(ONE + ends(section(MAIN)) + TWO, more(MAIN2), "main"),
    "own first-page header after a break": Case(
        ONE + ends(section(MAIN)) + TWO, more(FIRST2, first_differs=True), "main"),
    "two pages, the break ends the letter": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO + PAGE_BREAK + THREE, more(), "first main"),
    "three sections of a letter": Case(
        ONE + PAGE_BREAK + TWO + ends(section(LETTER, first_differs=True)) + THREE + ends(more(first_differs=True))
        + text("Four."), more(first_differs=True), "first main"),
    # Sections that start a page
    "cover, then its own header": Case(
        text("Cover.") + ends(section(LETTER, first_differs=True)) + ONE + PAGE_BREAK + TWO, section(MAIN2),
        "first main2", noted="main"),
    "first-page header of a section that doesn't use it": Case(
        ONE + ends(section(LETTER)) + TWO, section(FIRST2, first_differs=True), "main first2"),
    "two first pages": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO, section(first_differs=True), "first"),
    "landscape page": Case(
        ONE + ends(section(MAIN)) + TWO + ends(section(landscape=True)) + THREE, section(), "main"),
    "landscape page, own headers": Case(
        ONE + ends(section(MAIN)) + TWO + ends(section(MAIN2, landscape=True)) + THREE, section(MAIN3),
        "main main2 main3"),
    "letter with a landscape page": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO + ends(section(landscape=True)) + THREE, section(),
        "first main"),
    "section on an odd page": Case(
        ONE + ends(section(MAIN)) + TWO, section(MAIN2, start="oddPage"), "main main2"),
    # Different odd and even pages
    "odd and even, one page": Case(ONE, section(MAIN + EVEN), "main", ODD_EVEN),
    "odd and even, letter of two pages": Case(
        ONE + PAGE_BREAK + TWO, section(LETTER + EVEN, first_differs=True), "first even", ODD_EVEN,
        noted="main"),
    "odd and even, letter of three pages": Case(
        ONE + PAGE_BREAK + TWO + PAGE_BREAK + THREE, section(LETTER + EVEN, first_differs=True), "first even main",
        ODD_EVEN),
    "odd and even, letter of three pages from page 2": Case(
        ONE + PAGE_BREAK + TWO + PAGE_BREAK + THREE,
        section(LETTER + EVEN, first_differs=True, extra='<w:pgNumType w:start="2"/>'), "first even main", ODD_EVEN,
        unsure="even main"),
    "odd and even, numbering starts again": Case(
        ONE + ends(section(MAIN + EVEN)) + TWO, section(extra=NUMBERS_FROM_1), "main", ODD_EVEN,
        noted="even"),
    "odd and even, numbering from 1": Case(
        ONE + PAGE_BREAK + TWO, section(MAIN + EVEN, extra=NUMBERS_FROM_1), "main even", ODD_EVEN),
    "odd and even, landscape page": Case(
        ONE + ends(section(MAIN + EVEN)) + TWO + ends(section(landscape=True)) + THREE, section(), "main even",
        ODD_EVEN),
    "odd and even, section on an even page": Case(
        ONE + ends(section(MAIN + EVEN)) + TWO, section(start="evenPage"), "main even", ODD_EVEN),
    "header replaced as a tracked change": Case(
        ONE + PAGE_BREAK + TWO, section(MAIN, old=section(LETTER, first_differs=True)), "main"),
    "own header after a break, running text": Case(
        ONE + ends(section(MAIN)) + "".join(text(f"Line {i} about kettles.") for i in range(90)), more(MAIN2),
        "main", noted="main2"),
    "own header in the next column": Case(
        ONE + ends(section(MAIN, extra=TWO_COLUMNS)) + TWO, section(MAIN2, start="nextColumn", extra=TWO_COLUMNS),
        "main", noted="main2"),
    # Printed, but docpdf can't be sure
    "own header after a break, two pages": Case(
        ONE + ends(section(MAIN)) + TWO + PAGE_BREAK + THREE, more(MAIN2), "main main2", unsure="main2"),
    "break after a page break": Case(
        ONE + PAGE_BREAK + ends(section(MAIN)) + TWO, more(MAIN2), "main main2", unsure="main2"),
    "letter, own header after a break": Case(
        ONE + ends(section(LETTER, first_differs=True)) + TWO + PAGE_BREAK + THREE + PAGE_BREAK + text("Four."),
        more(MAIN2), "first main2", unsure="main2", noted="main"),
    "landscape page after a break in the page": Case(
        ONE + ends(section(MAIN)) + TWO + ends(more(MAIN2, landscape=True)) + THREE, section(MAIN3),
        "main main2 main3", unsure="main2"),
    "odd and even, second section's own header": Case(
        ONE + PAGE_BREAK + TWO + ends(section(MAIN + EVEN)) + THREE + PAGE_BREAK + text("Four."), section(MAIN2),
        "main even main2", ODD_EVEN, unsure="main2"),
    "chapters with a first page each": Case(
        ONE + PAGE_BREAK + TWO + ends(section(LETTER, first_differs=True)) + THREE + PAGE_BREAK + text("Four."),
        section(MAIN2 + FIRST2, first_differs=True), "first main first2 main2", unsure="main main2"),
    "first pages only, then its own header": Case(
        ONE + PAGE_BREAK + TWO + ends(section(LETTER, first_differs=True)) + THREE, section(MAIN2),
        "first main main2", unsure="main"),
    "a long section after a break": Case(
        ONE + ends(section(MAIN)) + TWO + PAGE_BREAK + THREE + ends(more(MAIN2)) + text("Four."), section(MAIN3),
        "main main2 main3", unsure="main2"),
}


def words(names: str) -> set:
    return {WORDS[n] for n in names.split()}


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    engine = LibreOffice()
    if not engine.available():
        pytest.skip("LibreOffice isn't installed")
    folder = tmp_path_factory.mktemp("headers")
    names = {}
    for i, (name, case) in enumerate(CASES.items()):
        for kind in ("header", "footer"):
            used = {n: w for n, w in WORDS.items() if f'r:id="{n}"' in case.body + case.last}
            body, last = (s.replace("w:headerReference", f"w:{kind}Reference") for s in (case.body, case.last))
            document = docx(folder / f"{kind}{i}.docx", body, sections=last, settings=case.settings,
                            **{f"{kind}s": used})
            names[document] = (name, kind)
    pdfs = as_pdfs(engine, folder / "profile", folder / "pdf", list(names))
    return {names[document]: (document, pdf) for document, pdf in pdfs.items()}


@pytest.mark.parametrize("kind", ["header", "footer"])
@pytest.mark.parametrize("name", CASES)
def test_only_printed_ones_are_expected(converted, name, kind):
    document, pdf = converted[name, kind]
    case = CASES[name]
    in_pdf = read_pdf_content(pdf)
    assert {w for w in WORDS.values() if normalise(w) in in_pdf.text} == words(case.printed)
    expected = {p[0] for p in read_content(document, in_pdf).paragraphs} & set(WORDS.values())
    assert expected == words(case.printed) - words(case.unsure)
    result = checked(document, pdf)
    assert result.warnings == []
    assert set(result.unsure_text) == words(case.noted)
    assert len([n for n in result.notes if n.startswith("docpdf can't tell")]) == bool(case.noted)


@pytest.fixture(scope="module")
def without_headers(converted, tmp_path_factory):
    """PDFs of the same documents with empty headers and footers: they stand in for a converter that loses them."""
    folder = tmp_path_factory.mktemp("bare")
    bare = {}
    for key, (document, _) in converted.items():
        bare[key] = change_parts(document, lambda name, xml: re.sub(r"<w:t[ >].*?</w:t>", "", xml)
                                 if re.match(r"word/(header|footer)\d", name) else xml, folder / document.name)
    pdfs = as_pdfs(LibreOffice(), folder / "profile", folder / "pdf", list(bare.values()))
    return {key: pdfs[path] for key, path in bare.items()}


@pytest.mark.parametrize("kind", ["header", "footer"])
@pytest.mark.parametrize("name", CASES)
def test_a_lost_one_is_never_passed_over(converted, without_headers, name, kind):
    """A warning where docpdf is sure, and a note where it isn't."""
    case = CASES[name]
    result = checked(converted[name, kind][0], without_headers[name, kind])
    assert set(result.missing_text) == words(case.printed) - words(case.unsure)
    assert ("text is missing" in result.problems) is bool(result.missing_text)
    assert set(result.unsure_text) == words(case.unsure) | words(case.noted)
    if result.unsure_text:
        (note,) = result.notes
        assert note.startswith("docpdf can't tell whether a header or footer should be in the PDF, and it isn't there: "
                               f'"{result.unsure_text[0]}"')
        assert note.endswith("Look at the pages if it matters.")


def test_a_picture_in_an_unprinted_header_is_not_missing(tmp_path, libreoffice):
    red, blue = png(200, 30, 30), png(30, 30, 200)
    documents = []
    for name, first_differs in (("letter", True), ("plain", False)):
        path = docx(tmp_path / f"{name}.docx", para(run("Logo "), picture("red")),
                    sections=section(MAIN, first_differs=first_differs), headers={"main": "Harborline default"},
                    pictures={"red": red})
        documents.append(with_header_picture(path, blue))
    pdfs = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", documents)
    letter, plain = (checked(d, pdfs[d]) for d in documents)
    assert (letter.images_expected, letter.images_in_pdf, letter.warnings) == (1, 1, [])
    assert (plain.images_expected, plain.images_in_pdf, plain.warnings) == (2, 2, [])


def with_header_picture(path, data, words="Harborline default "):
    """Put a second picture into the document's header."""
    header = f'<w:hdr {NS}>{para(run(words) if words else "", picture("blue"))}</w:hdr>'
    return change_parts(path, lambda name, xml: header if name == "word/header1.xml" else xml, add={
        "word/media/blue.png": data,
        "word/_rels/header1.xml.rels":
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="blue" Type="{OFFICE}/image" Target="media/blue.png"/></Relationships>',
    })


@pytest.mark.parametrize("header", ["Harborline default ", ""], ids=["words and a logo", "only a logo"])
def test_a_logo_in_an_unsure_header_never_stands_in_for_a_lost_picture(tmp_path, libreoffice, header):
    """The running header of two chapters prints, but docpdf can't be sure of it."""
    red, blue = png(200, 30, 30), png(30, 30, 200)
    end = ends(section(LETTER, first_differs=True)) + THREE

    def document(name, *signature):
        path = docx(tmp_path / f"{name}.docx", para(run("Signed "), *signature) + PAGE_BREAK + TWO + end,
                    sections=section(MAIN2), headers={"main": "Harborline default", "first": "Firstpage banner",
                                                      "main2": "Second default"}, pictures={"red": red})
        return with_header_picture(path, blue, header)

    whole, unsigned = document("whole", picture("red")), document("unsigned")
    pdfs = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [whole, unsigned])
    good, lost = checked(whole, pdfs[whole]), checked(whole, pdfs[unsigned])
    assert (good.warnings, good.notes, good.images_in_pdf) == ([], [], 2)
    assert lost.images_in_pdf == 1
    if header:
        assert lost.warnings == ["The document has 2 pictures but the PDF has 1. A picture may be missing."]
    else:
        assert lost.warnings == []
        assert lost.notes == ["The document has 2 pictures but the PDF has 1. One is in a header or footer that may not "
                              "belong in the PDF, so docpdf can't tell whether a picture is missing. Look at the pages "
                              "if it matters."]


@pytest.mark.parametrize("settings, said", [("", "nothing in the PDF shows them"), (HIDE, "as if they were accepted")])
def test_changes_in_an_unprinted_header_are_a_note(tmp_path, libreoffice, settings, said):
    header = para(run("Harbour "), deleted("draft"), inserted("final"), run(" banner"))
    document = docx(tmp_path / "unused.docx", ONE, sections=section(FIRST), headers={"first": header},
                    settings=settings)
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document])
    assert result.warnings == []
    assert len(result.notes) == 1 and said in result.notes[0]


# A header's changes count as shown when the PDF shows the paragraphs that hold them. The two chapters below have
# running headers that docpdf can't be sure about.
PAGE_NUMBER = '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
LONG = para(deleted("Draft for the harbour board"), inserted("Agreed with the harbour board"))
SHORT = para(PAGE_NUMBER, deleted("a"), inserted("b"))


@pytest.mark.parametrize("header, body, shown", [
    (LONG, ONE, True),
    (text("Harborline default") + LONG, ONE, True),
    (text("Harborline default") + SHORT, ONE, True),  # the change is one letter, but the header's other line is there
    (SHORT, ONE, None),
], ids=["its own line", "a line of two", "short, beside another line", "short, on its own"])
def test_changes_in_an_unsure_header_that_prints(tmp_path, libreoffice, header, body, shown):
    document = docx(tmp_path / "chapters.docx",
                    body + PAGE_BREAK + TWO + ends(section(LETTER, first_differs=True)) + THREE, sections=section(MAIN2),
                    headers={"main": header, "first": "Firstpage banner", "main2": "Second default"})
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document])
    assert result.tracked_changes["shown"] is shown
    assert result.problems == ["tracked changes are shown" if shown else "tracked changes may be shown"]
    if shown is None:
        assert result.warnings == [
            "This document has tracked changes in a header or footer, and docpdf can't tell whether the PDF shows "
            "them. Look at the pages, or accept or reject the changes in the document, then convert again."]


@pytest.mark.parametrize("header", [
    text("Marlow Partners") + LONG,
    para(run("Marlow Partners"), deleted(" Limited"), inserted(" and Sons")) + text("Lease"),
], ids=["another line", "the changed line"])
def test_words_the_body_has_too_do_not_prove_a_header(tmp_path, libreoffice, header):
    """The header for the section's other pages isn't printed: it has only one. The body has some of its words."""
    document = docx(tmp_path / "one.docx", text("Marlow Partners has the lease of the quay.") + ends(section(MAIN2))
                    + TWO + PAGE_BREAK + THREE, sections=section(LETTER, first_differs=True),
                    headers={"main": header, "first": "Firstpage banner", "main2": "Second default"})
    bare = change_parts(document, lambda name, xml: re.sub(r"<w:t[ >].*?</w:t>|<w:delText.*?</w:delText>", "", xml)
                        if name == "word/header1.xml" else xml, tmp_path / "bare.docx")
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [bare])[bare])
    assert result.tracked_changes["shown"] is False
    assert result.warnings == []


@pytest.mark.parametrize("paragraphs, body, shown", [
    ([["Marlow Partners"]], "", True),
    ([["Marlow Partners"]], "The lease of Marlow Partners", False),  # the body explains the only one there is
    ([["Not printed"], ["Marlow Partners"]], "", True),  # one of a header's lines is enough
    ([["Not printed"]], "", False),
    ([["7"]], "", None),  # too short to tell
])
def test_a_header_is_there_when_its_own_words_are(paragraphs, body, shown):
    assert shows(paragraphs, normalise("The lease of Marlow Partners, page 7"), normalise(body)) is shown


def test_the_changed_lines_words_come_before_the_other_lines():
    pdf = PdfContent(text=normalise("Marlow Partners, page 7"), images=0, image_pages=[], pages=1)
    line, other = ["agreed by both sides"], ["Marlow Partners"]
    assert _changes_show([line], [line, other], pdf, "", expected=False) is False
    assert _changes_show([["7"]], [["7"], other], pdf, "", expected=False) is True
