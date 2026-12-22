"""A document hides its tracked changes, and deleted words print all the same.

What LibreOffice leaves out can't be promised for every way changes are nested. So docpdf also looks in the PDF for
each deleted passage, and warns when the PDF has it more often than the document should print it. The first half below
is about finding one, the second about not crying wolf when the same words belong in the PDF somewhere else.
"""

from __future__ import annotations

import time

import pytest

from docpdf.content import PdfContent, normalise, read_content
from docpdf.engines import LibreOffice
from wordxml import (HIDE, PAGE_BREAK, as_odt, as_pdfs, change_parts, checked, deleted, docx, ends, field, inserted,
                     mark, moved, note_ref, para, ref, row, run, section, table, text, text_box)

OLD, NEW = "1,200 dollars", "950 dollars"
CLAUSE = "The tenant waters the garden twice a week in summer."
FEE = para(run("The fee is "), deleted(OLD), inserted(NEW), run(" per month."))
TOP = ref("rIdTop")
DATE = field("DATE", "1 March")  # the PDF gets the day it's made


def printed_as(document, words: str):
    """docpdf's view of the document's changes, had the PDF these words."""
    return read_content(document, PdfContent(normalise(words), 0, [], 1)).changes


PRINTED = {
    "in the middle of a sentence": (dict(body=FEE), "The fee is 1,200 dollars950 dollars per month.", OLD),
    "in place of the new words": (dict(body=FEE), "The fee is 1,200 dollars per month.", OLD),
    "a paragraph": (dict(body=text("Before.") + para(deleted(CLAUSE)) + text("After.")), f"Before. {CLAUSE} After.", CLAUSE),
    "once more than it should": (
        dict(body=text(CLAUSE) + para(deleted(CLAUSE)) + text("After.")), f"{CLAUSE} {CLAUSE} After.", CLAUSE),
    "one of two that touch": (
        dict(body=para(run("Pay "), deleted("by "), deleted("sea"), run(" on Monday."))), "Pay by sea on Monday.", "by "),
    "a moved sentence, twice": (
        dict(body=para(moved(CLAUSE)[0]) + text("Between.") + para(moved(CLAUSE)[1])), f"{CLAUSE} Between. {CLAUSE}", CLAUSE),
    "in the header": (
        dict(body=text("Body."), sections=section(TOP), headers={"rIdTop": para(run("Harbour "), deleted("draft for the board"),
                                                                              inserted("final"))}),
        "Harbour draft for the board final Body.", "draft for the board"),
    "in a footnote": (
        dict(body=para(run("See below."), note_ref(1)), footnotes={1: run("Walnut ") + deleted("trees near the wall")}),
        "See below.1 1 Walnut trees near the wall", "trees near the wall"),
    "a footnote with its reference": (
        dict(body=para(run("See below."), f"<w:del {mark()}>{note_ref(1)}</w:del>"), footnotes={1: run(CLAUSE)}),
        f"See below.1 1 {CLAUSE}", CLAUSE),
    "a footnote of a few words": (
        dict(body=para(run("See below."), f"<w:del {mark()}>{note_ref(1)}</w:del>"), footnotes={1: run("Two walnut trees")}),
        "See below.1 1 Two walnut trees", "Two walnut trees"),
    "at the start of the text": (
        dict(body=para(deleted("Draft "), run("supply agreement"))), "Draft supply agreement", "Draft "),
    "in a short line": (dict(body=para(run("Fee: "), deleted("5"), run(" a day"))), "Fee: 5 a day", "5"),
    "a number": (dict(body=para(run("Invoice "), deleted("471100"), run(" is paid."))), "Invoice 471100 is paid.", "471100"),
    "after a field": (
        dict(body=para(run("Due on "), DATE, run(" at the quay "), deleted("by boat"))),
        "Due on 5 May at the quay by boat", "by boat"),
    "before a field": (
        dict(body=para(deleted("By boat "), run("to the quay on "), DATE, run(" only"))),
        "By boat to the quay on 5 May only", "By boat "),
    "after hidden words": (
        dict(body=para(run("Due"), run(" in spring", "<w:vanish/>"), run(" at the quay "), deleted("by boat"))),
        "Due at the quay by boat", "by boat"),
}


@pytest.mark.parametrize("name", PRINTED)
def test_a_deleted_passage_that_prints_is_found(tmp_path, name):
    parts, pdf, words = PRINTED[name]
    changes = printed_as(docx(tmp_path / "printed.docx", settings=HIDE, **parts), pdf)
    assert changes.kept and changes.kept_text == words.strip()
    clean = pdf.replace(words, "", 1) if name != "in the header" else "Harbour final Body."
    if name != "one of two that touch":
        assert not printed_as(tmp_path / "printed.docx", clean).kept


# The passage is gone, and what the PDF has instead isn't in the document's text: LibreOffice works it out or draws it.
WORKED_OUT = {
    "a date": (para(run("On "), deleted("5 January"), DATE), "On 5 January"),
    "a year": (para(run("Copyright "), deleted("2026"), field("DATE \\@ yyyy", "2025")), "Copyright 2026"),
    "an automatic number": (
        text("The rent") + para(deleted("1 "), run("The deposit"),
                                props='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'),
        "The rent 1 The deposit"),
    "a cross-reference": (
        para(run("The tenant pays "), deleted("rent "), run("in full on the first day.")) + para(field("REF clause", "Clause 2")),
        "The tenant pays in full on the first day. The buyer pays rent late."),
    "a chart": (text("Sales follow.") + para(deleted("Kettles sold in spring")), "Sales follow. Kettles sold in spring"),
}


@pytest.mark.parametrize("name", WORKED_OUT)
def test_words_from_somewhere_else_are_no_proof(tmp_path, name):
    body, pdf = WORKED_OUT[name]
    document = docx(tmp_path / "else.docx", body, settings=HIDE)
    if name == "a chart":
        change_parts(document, lambda _, xml: xml, add={
            "word/charts/chart1.xml": "<chart><title>Kettles sold in spring</title></chart>"})
    changes = printed_as(document, pdf)
    assert changes.deleted == 1 and not changes.kept


def test_nor_is_it_called_missing(tmp_path):
    """Once docpdf has seen it in the PDF, the paragraph is compared with it."""
    long = para(run("Keys "), deleted("are handed over at the harbour office before noon on Friday and "), run("stay there."))
    document = docx(tmp_path / "long.docx", long, settings=HIDE)
    pdf = "Keys are handed over at the harbour office before noon on Friday and stay there."
    (segments,) = read_content(document, PdfContent(normalise(pdf), 0, [], 1)).paragraphs
    assert "harbour office" in " ".join(segments)


# The passage is deleted, hidden and really gone, and its words are in the PDF all the same.
PRICES = "".join(text(f"Boat {n} costs {OLD} per month.") for n in range(3))
FIELD = f'<w:fldSimple w:instr=" HYPERLINK https://example.com ">{run(CLAUSE)}</w:fldSimple>'
GONE_CLAUSE = para(deleted(CLAUSE))
TITLE, OLD_TITLE = para(run("Master Supply "), deleted("and Service "), run("Agreement")), "Master Supply and Service Agreement"
ELSEWHERE = {
    "in the same paragraph": dict(body=para(run(f"The fee was {OLD}. The fee is "), deleted(OLD), inserted(NEW), run("."))),
    "in the same sentence elsewhere": dict(body=PRICES + para(run("Boat 4 costs "), deleted(OLD), inserted(NEW), run(" per month."))),
    "the same sentence, all of it": dict(
        body=text(f"The fee is {OLD} per month.") + FEE),
    "put back beside it": dict(body=para(run("The fee is "), deleted(OLD), inserted(OLD), run(" per month."))),
    "part of the new words": dict(body=para(run("The "), deleted("garden wall"), inserted("old garden wall and gate"), run(" stays."))),
    "moved": dict(body=para(moved(CLAUSE)[0]) + text("Between.") + para(moved(CLAUSE)[1])),
    "moved up": dict(body=para(moved(CLAUSE)[1]) + para(moved(CLAUSE)[0])),
    "in another paragraph": dict(body=text(CLAUSE) + text("Between.") + GONE_CLAUSE),
    "across a page break": dict(body=para(run("The tenant waters the garden"), '<w:r><w:br w:type="page"/></w:r>',
                                          run(" twice a week in summer.")) + GONE_CLAUSE),
    "across two paragraphs": dict(body=text("The tenant waters the garden") + text("twice a week in summer.") + GONE_CLAUSE),
    "in a text box": dict(body=para(run("Beside."), text_box(text(CLAUSE))) + GONE_CLAUSE),
    "in a footnote": dict(body=para(run("See below."), note_ref(1)) + GONE_CLAUSE, footnotes={1: run(CLAUSE)}),
    "in a table": dict(body=table(row(run(CLAUSE)), row(run("Cell."))) + GONE_CLAUSE),
    "in a heading row that repeats": dict(
        body=table(row(run(CLAUSE), props="<w:tblHeader/>"), *(row(run(f"Row {n}.")) for n in range(90))) + GONE_CLAUSE),
    "in a header that repeats": dict(
        body=text("One.") + PAGE_BREAK + text("Two.") + PAGE_BREAK + GONE_CLAUSE, sections=section(TOP),
        headers={"rIdTop": CLAUSE}),
    # A title that lost a word, and the old title on every page
    "in the old title in a header": dict(
        body=TITLE + PAGE_BREAK + text("Two.") + PAGE_BREAK + text("Three."), sections=section(TOP),
        headers={"rIdTop": OLD_TITLE}),
    "in the start of a long title in a header": dict(
        body=para(run("Supply Agreement "), deleted("between the harbour office of the north pier and its tenants"))
        + PAGE_BREAK + text("Two.") + PAGE_BREAK + text("Three."), sections=section(TOP),
        headers={"rIdTop": "Supply Agreement between the harbour office of the north"}),
    "in the old title in a footer": dict(
        body=TITLE + PAGE_BREAK + text("Two.") + PAGE_BREAK + text("Three."), sections=section(ref("rIdTop", kind="footer")),
        footers={"rIdTop": OLD_TITLE}),
    "in the old title in a heading row": dict(
        body=TITLE + table(row(run(OLD_TITLE), props="<w:tblHeader/>"), *(row(run(f"Row {n}.")) for n in range(90)))),
    "in a header docpdf isn't sure about": dict(
        body=text("One.") + PAGE_BREAK + text("Two.") + ends(section(ref("rIdTop") + ref("rIdFirst", "first"), first_differs=True))
        + text("Three.") + GONE_CLAUSE, sections=section(ref("rIdOther")),
        headers={"rIdTop": CLAUSE, "rIdFirst": "Firstpage banner", "rIdOther": "Second default"}),
    "in a field's result": dict(body=text("Kept line.") + para(FIELD) + GONE_CLAUSE),
    "one letter": dict(body=para(run("The kettle lic"), deleted("e"), inserted("en"), run("ce stays by the licence office."))),
    "a comma": dict(body=para(run("Two"), deleted(","), run(" three, four."))),
    "a page number": dict(body=para(run("Page "), deleted("1"), run(" is blue.")), sections=section(TOP), headers={
        "rIdTop": para(run("Page "), '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>')}),
    "between numbers in a table": dict(body=table(
        *(row(run(f"{n}00") + (deleted("120") if n % 2 else "") + run("5")) for n in range(1, 9)), row(run("120")))),
    "a paragraph that joins two": dict(
        body=para(run("The harbour gate"), deleted(" stays shut at night."), props=f"<w:rPr><w:del {mark()}/></w:rPr>")
        + text("The harbour gate stays shut at night.")),
}


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    libreoffice = LibreOffice()
    if not libreoffice.available():
        pytest.skip("LibreOffice isn't installed")
    folder = tmp_path_factory.mktemp("elsewhere")
    documents = {name: docx(folder / f"d{i}.docx", settings=HIDE, **parts) for i, (name, parts) in enumerate(ELSEWHERE.items())}
    as_odt(libreoffice, folder / "profile", folder, list(documents.values()))
    everything = [d.with_suffix(s) for d in documents.values() for s in (".docx", ".odt")]
    pdfs = as_pdfs(libreoffice, folder / "profile", folder / "pdf", everything)
    return {(name, s): checked(d.with_suffix(s), pdfs[d.with_suffix(s)]) for name, d in documents.items() for s in (".docx", ".odt")}


@pytest.mark.parametrize("suffix", [".docx", ".odt"])
@pytest.mark.parametrize("name", ELSEWHERE)
def test_the_same_words_elsewhere_are_no_proof(converted, name, suffix):
    result = converted[name, suffix]
    assert result.warnings == []
    assert result.tracked_changes["deleted"] + result.tracked_changes["moved"] > 0
    assert any("its settings hide them" in n for n in result.notes)


@pytest.mark.parametrize("place", ["body", "headers", "footers"])
def test_an_odt_that_prints_a_hidden_deletion(tmp_path, libreoffice, place):
    """Bob deleted Ann's insertion. LibreOffice prints the words, in the .odt it saves as well."""
    def parts(change):
        fee = para(run("The fee is "), change, run(" per month."))
        if place == "body":
            return dict(body=fee)
        return {"body": text("Body."), "sections": section(ref("rIdTop", kind=place[:-1])), place: {"rIdTop": fee}}

    nested = f'<w:del {mark("Bob")}><w:ins {mark("Ann")}>{run(OLD, tag="delText")}</w:ins></w:del>'
    source = docx(tmp_path / "nested.docx", settings=HIDE, **parts(nested))
    plain = docx(tmp_path / "plain.docx", settings=HIDE, **parts(deleted(OLD, "Bob")))
    as_odt(libreoffice, tmp_path / "profile", tmp_path, [plain])
    document = plain.with_suffix(".odt")
    pdf = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [source])[source]
    result = checked(document, pdf)
    assert result.problems == ["deleted text is shown as normal text"]
    assert f'(for example "{OLD}")' in result.warnings[0]


def test_a_long_document_full_of_changes_is_read_quickly(tmp_path):
    """The limit is generous: this takes about a second, and took minutes when each deletion was looked up again."""
    pairs = "".join(run(f"w{n} ") + deleted(f"old{n} ") + inserted(f"new{n} ") for n in range(40_000))
    document = docx(tmp_path / "long.docx", para(pairs), settings=HIDE)
    in_pdf = PdfContent(normalise("".join(f"w{n} new{n} " for n in range(40_000))), 0, [], 1)
    start = time.monotonic()
    changes = read_content(document, in_pdf).changes
    assert time.monotonic() - start < 30
    assert (changes.inserted, changes.deleted, changes.kept) == (40_000, 40_000, False)
