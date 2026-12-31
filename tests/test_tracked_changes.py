"""Tracked changes: docpdf says when they're in the PDF, and never takes them for missing text.

Every case is a real document that LibreOffice converts here, because what it prints of a change is the
question. Each is converted twice, once as Word stores it and once with "No Markup" stored in it.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import namedtuple

import pytest

from conftest import make_docx, make_rtf
from docpdf import cli
from docpdf.content import PdfContent, read_content
from docpdf.engines import LibreOffice
from docpdf.evidence import normalise
from docpdf.tracked import W, Changes, settle_docx
from wordxml import (HIDE, add_chart, as_odt, as_pdfs, bars, chart, checked, colours, deleted, docx, field, formatted,
                     inserted, mark, moved, note_ref, old_picture, para, picture, png, row, run, section, shape, table,
                     text, text_box)

NAMESPACE = f'xmlns:w="{W[1:-1]}"'
SHOWN, KEPT, STAYS, NOTHING, ACCEPTED = "shown", "kept", "stays", "nothing", "accepted"

# counts is inserted, deleted, moved, formatting. gone lists words that only the shown PDF has.
Case = namedtuple("Case", "document counts shown hidden gone example", defaults=(ACCEPTED, "", ""))

LOGO, OLD_LOGO = png(200, 30, 30), png(30, 30, 200)
OLD, NEW = "1,200 dollars", "950 dollars"
VANISH, VANISH_OFF = "<w:vanish/>", '<w:vanish w:val="0"/>'
QUIET = f"<w:ins {mark()}>{run('Rebate', VANISH)}</w:ins>"
PAGE, LINE = '<w:r><w:br w:type="page"/></w:r>', "<w:r><w:br/></w:r>"
FROM, TO = moved("The gate stays shut at night.")
FEE = para(run("The fee is "), deleted(OLD), inserted(NEW), run(" per month."))


def deletion(content: str, author: str = "Ann") -> str:
    return f"<w:del {mark(author)}>{content}</w:del>"


CASES = {
    # Words
    "a new price": Case(dict(body=FEE), (1, 1, 0, 0), SHOWN, gone="1,200 dollars", example="1,200 dollars"),
    "the new price first": Case(
        dict(body=para(run("The fee is "), inserted("950 dollars"), deleted("1,200 dollars"), run("."))),
        (1, 1, 0, 0), SHOWN, gone="1,200 dollars", example="1,200 dollars"),
    "only inserted words": Case(dict(body=para(run("Open"), inserted(" every day"), run("."))), (1, 0, 0, 0), SHOWN),
    "only a comma deleted": Case(dict(body=para(run("Two"), deleted(","), run(" three."))), (0, 1, 0, 0), SHOWN),
    "one letter in a word": Case(
        dict(body=para(run("The kettle lic"), deleted("e"), inserted("en"), run("ce stays."))), (1, 1, 0, 0), SHOWN,
        example="e"),
    "a deleted paragraph": Case(
        dict(body=text("Before.") + para(deleted("The whole clause about lanterns is gone."),
                                         props=f"<w:rPr><w:del {mark()}/></w:rPr>") + text("After.")),
        (0, 1, 0, 0), SHOWN, gone="lanterns", example="The whole clause about lanterns is gone."),
    "a split paragraph": Case(
        dict(body=para(run("First half."), props=f"<w:rPr><w:ins {mark()}/></w:rPr>") + text("Second half.")),
        (1, 0, 0, 0), SHOWN),
    "an inserted space": Case(dict(body=para(run("Two"), inserted(" "), run("three."))), (1, 0, 0, 0), SHOWN),
    "an inserted space at the end of a boxed line": Case(
        dict(body=para(run("Beside the box."), text_box(para(run("Pool"), inserted(" "))))), (1, 0, 0, 0), SHOWN),
    "an inserted tab": Case(
        dict(body=para(run("Two"), f"<w:ins {mark()}><w:r><w:tab/></w:r></w:ins>", run("three."))),
        (1, 0, 0, 0), SHOWN),
    "a deleted space": Case(dict(body=para(run("Two "), deleted(" "), run("three."))), (0, 1, 0, 0), SHOWN),
    "a space and a word": Case(
        dict(body=para(run("Two"), inserted(" "), run("three"), inserted(" four"), run("."))), (2, 0, 0, 0), SHOWN),
    "a moved sentence": Case(dict(body=para(FROM) + text("In between.") + para(TO)), (0, 0, 1, 0), SHOWN),
    "deleted in another person's insertion": Case(
        dict(body=para(run("The fee is "), f'<w:ins {mark("Ann")}>{deleted("two hundred pearls", "Bob")}</w:ins>',
                       run("."))), (1, 1, 0, 0), SHOWN, gone="pearls", example="two hundred pearls"),
    # Places
    "in a table": Case(
        dict(body=table(row(run("Gate code ") + deleted("north lantern") + inserted("south lantern")))),
        (1, 1, 0, 0), SHOWN, gone="north", example="north lantern"),
    "a deleted table row": Case(
        dict(body=table(row(run("Kept row.")), row(deleted("Striped row."), props=f"<w:del {mark()}/>"))),
        (0, 2, 0, 0), SHOWN, gone="Striped", example="Striped row."),
    "in a text box": Case(
        dict(body=para(run("Beside the box."), text_box(para(run("Pool "), deleted("closed"), inserted("open"))))),
        (1, 1, 0, 0), SHOWN, gone="closed", example="closed"),
    "a deleted text box": Case(
        dict(body=para(run("Kept line."), deletion(text_box(text("Orchard notice in a box."))))),
        (0, 1, 0, 0), SHOWN, gone="Orchard", example="Orchard notice in a box."),
    "in a footnote": Case(
        dict(body=para(run("See below."), note_ref(1)),
             footnotes={1: run("Walnut ") + deleted("trees") + inserted("shrubs")}),
        (1, 1, 0, 0), SHOWN, gone="trees", example="trees"),
    "a deleted footnote": Case(
        dict(body=para(run("See below."), deletion(note_ref(1))), footnotes={1: run("Walnut trees near the wall.")}),
        (0, 1, 0, 0), SHOWN, gone="Walnut"),
    "a deleted endnote": Case(
        dict(body=para(run("See below."), deletion(note_ref(1, kind="endnote"))),
             endnotes={1: run("Walnut trees near the wall.")}),
        (0, 1, 0, 0), SHOWN, gone="Walnut"),
    "in the header": Case(
        dict(body=text("Body."), sections=section('<w:headerReference w:type="default" r:id="rIdTop"/>'),
             headers={"rIdTop": para(run("Harbour "), deleted("draft"), inserted("final"))}),
        (1, 1, 0, 0), SHOWN, gone="draft", example="draft"),
    "a deleted picture": Case(
        dict(body=para(run("Logos "), picture("rIdNew"), deletion(picture("rIdOld"))),
             pictures={"rIdNew": LOGO, "rIdOld": OLD_LOGO}), (0, 1, 0, 0), SHOWN),
    # Pictures and shapes. Only a deleted picture that stands in the line gets colour.
    "an inserted picture": Case(
        dict(body=para(run("Logos "), f'<w:ins {mark()}>{picture("rIdNew")}</w:ins>'), pictures={"rIdNew": LOGO}),
        (1, 0, 0, 0), SHOWN),
    "an inserted shape": Case(
        dict(body=para(run("Beside."), f"<w:ins {mark()}>{shape()}</w:ins>")), (1, 0, 0, 0), SHOWN),
    "a deleted shape": Case(dict(body=para(run("Beside."), deletion(shape()))), (0, 1, 0, 0), SHOWN),
    "a shape inserted and deleted by one person": Case(
        dict(body=para(run("Beside."), f"<w:ins {mark()}>{deletion(shape(floating=False))}</w:ins>")),
        (1, 1, 0, 0), SHOWN),
    "a floating shape inserted and deleted by one person": Case(
        dict(body=para(run("Beside."), f"<w:ins {mark()}>{deletion(shape())}</w:ins>")), (1, 1, 0, 0), STAYS, STAYS),
    "an inserted picture in the older format": Case(
        dict(body=para(run("Logos "), f'<w:ins {mark()}>{old_picture("rIdNew")}</w:ins>'), pictures={"rIdNew": LOGO}),
        (1, 0, 0, 0), NOTHING),
    "a deleted picture in the older format": Case(
        dict(body=para(run("Logos "), deletion(old_picture("rIdOld"))), pictures={"rIdOld": OLD_LOGO}),
        (0, 1, 0, 0), STAYS, STAYS),
    "an inserted text box without words": Case(
        dict(body=para(run("Beside."), f"<w:ins {mark()}>{text_box(text(''))}</w:ins>")), (1, 0, 0, 0), NOTHING),
    "a text box with only a space, inserted and deleted by one person": Case(
        dict(body=para(run("Beside."), f"<w:ins {mark()}>{deletion(text_box(text(' ')))}</w:ins>")),
        (1, 1, 0, 0), NOTHING),
    "a reformatted picture": Case(
        dict(body=para(run("Logos "), picture("rIdNew", formatted())), pictures={"rIdNew": LOGO}),
        (0, 0, 0, 1), NOTHING),
    "a reformatted picture in a paragraph of its own": Case(
        dict(body=para(picture("rIdNew", formatted())) + text("Below."), pictures={"rIdNew": LOGO}),
        (0, 0, 0, 1), SHOWN),
    # Formatting
    "bold words": Case(dict(body=para(run("Plain, "), run("bold.", formatted()))), (0, 0, 0, 1), SHOWN),
    "a centred paragraph": Case(
        dict(body=para(run("Centred."), props=f'<w:jc w:val="center"/><w:pPrChange {mark()}><w:pPr/></w:pPrChange>')),
        (0, 0, 0, 1), SHOWN),
    # Fields without a stored result. LibreOffice works some of them out, and those print.
    "a deleted page number": Case(
        dict(body=para(run("Page "), deletion(field("PAGE", tag="delInstrText")), run(" of the lease."))),
        (0, 1, 0, 0), SHOWN, gone="Page 1"),
    "a page number deleted piece by piece": Case(
        dict(body=para(run("Page "), re.sub("<w:r>.*?</w:r>", lambda m: deletion(m.group()), field("PAGE", tag="delInstrText")),
                       run(" of the lease."))), (0, 4, 0, 0), SHOWN, gone="Page 1"),
    "a page number moved away": Case(
        dict(body=para(run("Page "), f'<w:moveFrom {mark()}>{field("PAGE")}</w:moveFrom>', run(" of the lease."))),
        (0, 0, 1, 0), SHOWN, gone="Page 1"),
    "an inserted page number": Case(
        dict(body=para(run("Page "), f'<w:ins {mark()}>{field("PAGE")}</w:ins>')), (1, 0, 0, 0), SHOWN),
    "an inserted page number in hidden text": Case(
        dict(body=para(run("Page "), f'<w:ins {mark()}>{field("PAGE")}</w:ins>'.replace(
            "<w:r>", f"<w:r><w:rPr>{VANISH}</w:rPr>"))), (1, 0, 0, 0), SHOWN),
    "a page number inserted and deleted by one person": Case(
        dict(body=para(run("Page "), f'<w:ins {mark()}>{deletion(field("PAGE", tag="delInstrText"))}</w:ins>')),
        (1, 1, 0, 0), KEPT, KEPT),
    "a page number in a deleted row": Case(
        dict(body=table(row(run("Kept.")), row(field("PAGE"), props=f"<w:del {mark()}/>"))), None, KEPT, KEPT),
    "a deleted index entry": Case(
        dict(body=para(run("Kettles"), deletion(field('XE "kettle"', tag="delInstrText")))), (0, 1, 0, 0), NOTHING),
    "another code in a field that stays": Case(
        dict(body=para(run("Page "), field("PAGE", "1").replace(
            run(" PAGE ", tag="instrText"), deletion(run(" PAGE ", tag="delInstrText"))
            + f'<w:ins {mark()}>{run(" NUMPAGES ", tag="instrText")}</w:ins>'))), (1, 1, 0, 0), NOTHING),
    "a page number in bold": Case(
        dict(body=para(run("Page "), field("PAGE").replace("<w:r>", f"<w:r><w:rPr>{formatted()}</w:rPr>"))),
        None, NOTHING),
    # Changes that leave no mark on the page
    "a section change": Case(
        dict(body=text("Body."), sections=section(old='<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')),
        (0, 0, 0, 1), NOTHING),
    "a table's width": Case(
        dict(body=table(row(run("Cell.")), props=f"<w:tblPrChange {mark()}><w:tblPr/></w:tblPrChange>")),
        (0, 0, 0, 1), NOTHING),
    "an inserted row with old words": Case(
        dict(body=table(row(run("Old row.")), row(run("New row."), props=f"<w:ins {mark()}/>"))),
        (1, 0, 0, 0), NOTHING),
    "a paragraph mark's font": Case(
        dict(body=para(run("Body."), props=f"<w:rPr><w:b/><w:rPrChange {mark()}><w:rPr/></w:rPrChange></w:rPr>")),
        (0, 0, 0, 1), NOTHING),
    "an inserted page break": Case(
        dict(body=para(run("Open."), f"<w:ins {mark()}>{PAGE}</w:ins>", run("Shut."))), (1, 0, 0, 0), NOTHING),
    "a deleted page break": Case(
        dict(body=para(run("Open."), deletion(PAGE), run("Shut."))), (0, 1, 0, 0), NOTHING),
    "a page break inserted in a paragraph of its own": Case(
        dict(body=text("Open.") + para(f"<w:ins {mark()}>{PAGE}</w:ins>") + text("Shut.")), (1, 0, 0, 0), SHOWN),
    "a line break inserted": Case(
        dict(body=para(run("Open."), f"<w:ins {mark()}>{LINE}</w:ins>", run("Shut."))), (1, 0, 0, 0), SHOWN),
    "a space in bold": Case(
        dict(body=para(run("Two"), run(" ", formatted()), run("three."))), (0, 0, 0, 1), SHOWN),
    "an empty insertion": Case(dict(body=para(run("Body."), f"<w:ins {mark()}/>")), (1, 0, 0, 0), NOTHING),
    # Deleted words that print as ordinary words
    "deleted and reformatted": Case(
        dict(body=para(run("The fee is "), deleted("1,200 dollars", "Bob", formatted()), run(" per month."))),
        (0, 1, 0, 1), SHOWN, KEPT, example="1,200 dollars"),
    "inserted and deleted by one person": Case(
        dict(body=para(run("The fee is "), f'<w:ins {mark()}>{deleted("1,200 dollars")}</w:ins>', run(" per month."))),
        (1, 1, 0, 0), KEPT, KEPT, example="1,200 dollars"),
    "moved and deleted by one person": Case(
        dict(body=para(run("The fee is "), f'<w:moveTo {mark()}>{deleted("1,200 dollars")}</w:moveTo>', run("."))),
        (0, 1, 1, 0), KEPT, KEPT, example="1,200 dollars"),
    "inserted and moved away by one person": Case(
        dict(body=para(run("The fee is "), f'<w:ins {mark()}><w:moveFrom {mark()}>{run(OLD)}</w:moveFrom></w:ins>',
                       run(" per month."))), (1, 0, 1, 0), KEPT, KEPT, example=OLD),
    "an insertion inside another person's deletion": Case(
        dict(body=para(run("The fee is "), deletion(f'<w:ins {mark("Ann")}>{run(OLD, tag="delText")}</w:ins>', "Bob"),
                       run(" per month."))), (1, 1, 0, 0), SHOWN, KEPT, example=OLD),
    "a deleted row with unmarked words": Case(
        dict(body=table(row(run("Kept row.")), row(run("Striped row."), props=f"<w:del {mark()}/>"))),
        (0, 1, 0, 0), KEPT, KEPT, example="Striped row."),
    "a deleted cell with unmarked words": Case(
        dict(body=table(row(run("Kept cell.")), row(run("Striped cell."), cell=f"<w:cellDel {mark()}/>"))),
        (0, 1, 0, 0), KEPT, KEPT, example="Striped cell."),
    "a deleted, reformatted text box": Case(
        dict(body=para(run("Kept line."), deletion(text_box(para(run("Orchard notice.", formatted()))), "Bob"))),
        (0, 1, 0, 1), SHOWN, KEPT, example="Orchard notice."),
    "a deleted, reformatted footnote": Case(
        dict(body=para(run("See below."), deletion(note_ref(1, formatted()), "Bob")),
             footnotes={1: run("Walnut trees near the wall.")}), (0, 1, 0, 1), SHOWN, KEPT),
    # The two halves of the same rule: another date is fine, a missing one isn't
    "inserted and deleted by one person, undated": Case(
        dict(body=para(run("The fee is "), f"<w:ins {mark(dated=False)}><w:del {mark(dated=False)}>"
                       f'{run(OLD, tag="delText")}</w:del></w:ins>', run(" per month."))),
        (1, 1, 0, 0), SHOWN, gone=OLD, example=OLD),
    "moved away and reformatted": Case(
        dict(body=para(run("The fee is "), f'<w:moveFrom {mark("Bob")}>{run(OLD, formatted())}</w:moveFrom>',
                       run(" per month."))), (0, 0, 1, 1), SHOWN, gone=OLD),
    # Hidden text ("vanish")
    "a deletion in hidden text": Case(
        dict(body=para(run("The fee is "), deleted(OLD, props=VANISH), run(" per month."))),
        (0, 1, 0, 0), SHOWN, gone=OLD, example=OLD),
    "hidden text moved away": Case(
        dict(body=para(run("The fee is "), f"<w:moveFrom {mark()}>{run(OLD, VANISH)}</w:moveFrom>", run(" per month."))),
        (0, 0, 1, 0), SHOWN, gone=OLD),
    "hidden text inserted": Case(
        dict(body=para(run("Open."), f"<w:ins {mark()}>{run('Rebate', VANISH)}</w:ins>")), (1, 0, 0, 0), SHOWN),
    "hidden text inserted on its own": Case(
        dict(body=text("Open.") + para(f"<w:ins {mark()}>{run('Rebate', VANISH)}</w:ins>")), (1, 0, 0, 0), NOTHING),
    "hidden text inserted beside a page number": Case(
        dict(body=text("Open.") + para(field("PAGE"), f"<w:ins {mark()}>{run('Rebate', VANISH)}</w:ins>")),
        (1, 0, 0, 0), SHOWN),
    "hidden text inserted beside other hidden text": Case(
        dict(body=para(run("Open.", VANISH), f"<w:ins {mark()}>{run('Rebate', VANISH)}</w:ins>") + text("Shut.")),
        (1, 0, 0, 0), NOTHING),
    **{f"hidden text inserted, {name}": Case(dict(body=para(*parts) + text("Shut.")), (1, 0, 0, 0), shown)
       for name, parts, shown in [
           ("then a page break", (run("Open."), QUIET, PAGE), SHOWN),
           ("after a page break", (run("Open."), PAGE, QUIET), NOTHING),
           ("after a page break and before words", (run("Open."), PAGE, QUIET, run("Daily.")), SHOWN),
           ("after a column break", (run("Open."), PAGE.replace("page", "column"), QUIET), NOTHING),
           ("after a line break", (LINE, QUIET), SHOWN),
           ("before a line break", (QUIET, LINE, run("Open.")), NOTHING),
           ("after words and a line break", (run("Open."), LINE, QUIET), SHOWN),
           ("after a line break and other hidden text", (LINE, run("Daily.", VANISH), QUIET), NOTHING)]},
    "hidden text inserted before and after a line break": Case(
        dict(body=para(QUIET, LINE, QUIET) + text("Shut.")), (2, 0, 0, 0), NOTHING),
    "hidden text moved here": Case(
        dict(body=para(run("Open."), TO.replace("<w:r>", f"<w:r><w:rPr>{VANISH}</w:rPr>"))), (0, 0, 1, 0), SHOWN),
    "hidden text in bold": Case(
        dict(body=para(run("Open."), run("Rebate", VANISH + formatted()))), (0, 0, 0, 1), SHOWN),
    "text made hidden": Case(
        dict(body=para(run("Open."), run("Rebate", f"{VANISH}<w:rPrChange {mark()}><w:rPr/></w:rPrChange>"))),
        (0, 0, 0, 1), SHOWN),
    "inserted text that isn't hidden after all": Case(
        dict(body=para(run("Open."), f"<w:ins {mark()}>{run('Rebate', VANISH_OFF)}</w:ins>")), (1, 0, 0, 0), SHOWN),
    "hidden text inserted and deleted by one person": Case(
        dict(body=para(run("Open."), f"<w:ins {mark()}>{deleted(OLD, props=VANISH)}</w:ins>")), (1, 1, 0, 0), NOTHING),
    "a deleted, reformatted picture": Case(
        dict(body=para(run("Logos "), picture("rIdNew"), deletion(picture("rIdOld", formatted()), "Bob")),
             pictures={"rIdNew": LOGO, "rIdOld": OLD_LOGO}), (0, 1, 0, 1), SHOWN),
}

# What the page shows of these is a bar in the margin or an underlined space, and docpdf says so.
NO_WORDS = {
    "a split paragraph", "an inserted space", "an inserted space at the end of a boxed line", "an inserted tab",
    "a deleted space", "an inserted page number in hidden text", "hidden text inserted",
    "hidden text inserted beside a page number", "hidden text inserted, then a page break",
    "hidden text inserted, after a page break and before words", "hidden text inserted, after a line break",
    "hidden text inserted, after words and a line break", "hidden text moved here", "hidden text in bold",
    "an inserted picture", "an inserted shape", "a deleted shape", "a shape inserted and deleted by one person",
    "a reformatted picture in a paragraph of its own", "text made hidden",
    "a page break inserted in a paragraph of its own", "a line break inserted", "a space in bold",
}

# LibreOffice 24.2 also puts a bar beside these, 26 doesn't. docpdf has to say what this PDF shows.
BAR_IN_24_2 = {"hidden text inserted, before a line break", "hidden text inserted before and after a line break"}

# Hidden deletions whose formatting was changed too, with a word of each. LibreOffice 26 prints them as ordinary words,
# 24.2 leaves them out. docpdf has to say what this PDF shows.
REFORMATTED = {
    "deleted and reformatted": "1,200",
    "a deleted, reformatted text box": "Orchard",
    "a deleted, reformatted footnote": "Walnut",
}

# What differs once LibreOffice has saved the document as .odt. It drops changes that have no place there, joins or
# splits others, and prints a changed paragraph setting without any mark.
ODT_COUNTS = {
    "a new price": (1, 1, 0, 0),
    "a deleted paragraph": (0, 1, 0, 0),
    "a deleted table row": (0, 1, 0, 0),
    "a deleted picture": (0, 1, 0, 0),
    "a deleted footnote": (0, 1, 0, 0),
    "in the header": (1, 1, 0, 0),
    "a moved sentence": None,
    "bold words": (0, 0, 0, 1),
    "deleted and reformatted": (0, 1, 0, 1),
    "a deleted, reformatted text box": (0, 1, 0, 1),
}


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    """{(case, hidden, suffix): (docpdf's result, the PDF)}"""
    engine = LibreOffice()
    if not engine.available():
        pytest.skip("LibreOffice isn't installed")
    folder = tmp_path_factory.mktemp("changes")
    names, documents = {}, []
    for i, (name, case) in enumerate(CASES.items()):
        for hidden in (False, True):
            document = docx(folder / f"case{i}{'h' if hidden else 's'}.docx", settings=HIDE if hidden else "",
                            **case.document)
            names[document.stem] = (name, hidden)
            documents.append(document)
    as_odt(engine, folder / "profile", folder, [d for d in documents if names[d.stem][0] in ODT_COUNTS])
    documents = sorted(p for p in folder.iterdir() if p.suffix in (".docx", ".odt"))
    pdfs = as_pdfs(engine, folder / "profile", folder / "pdf", documents)
    return {(*names[d.stem], d.suffix): (checked(d, pdf), pdf) for d, pdf in pdfs.items()}


def pdf_text(pdf) -> str:
    from pypdf import PdfReader

    return " ".join(" ".join((page.extract_text() or "").split()) for page in PdfReader(str(pdf)).pages)


def verdict(result) -> str:
    """Which of the five things docpdf said. Three of them are warnings, two are notes."""
    said = [n for n in result.notes if "tracked changes" in n]
    if result.warnings:
        assert not said
        assert result.visual_check["suggested"]
        assert set(result.problems) <= set(result.visual_check["reasons"])
    if result.problems == ["tracked changes are shown"]:
        assert len(result.warnings) == 1 and re.search("and the PDF shows (them|those)", result.warnings[0])
        return SHOWN
    if result.problems == ["deleted text is shown as normal text"]:
        assert len(result.warnings) == 1 and "some deleted text as normal text" in result.warnings[0]
        return KEPT
    if result.problems == ["a deleted picture or object is shown"]:
        assert len(result.warnings) == 1 and "as if it were still there" in result.warnings[0]
        return STAYS
    assert result.problems == [] and result.warnings == [] and len(said) == 1
    return NOTHING if "nothing in the PDF shows them" in said[0] else ACCEPTED


def hidden_verdict(name, pdf) -> str:
    if name in REFORMATTED and REFORMATTED[name] not in pdf_text(pdf):
        return ACCEPTED
    return CASES[name].hidden


def check(case, result, pdf, expected, counts, hidden):
    assert result.missing_text == []
    assert result.text_checked
    assert verdict(result) == expected
    if counts:
        assert tuple(result.tracked_changes[k] for k in ("inserted", "deleted", "moved", "formatting")) == counts
    assert result.tracked_changes["shown"] is (expected == SHOWN)
    if case.gone:
        assert (case.gone in pdf_text(pdf)) is not hidden
    if expected == KEPT and case.example:
        assert case.example in pdf_text(pdf)
        assert f'(for example "{case.example}")' in result.warnings[0]
    if expected == SHOWN:
        assert f'(for example "{case.example}")' in result.warnings[0] if case.example else "bars" in result.warnings[0]


@pytest.mark.parametrize("name", CASES)
def test_word_document_shows_its_changes(converted, name):
    from pypdf import PdfReader

    result, pdf = converted[name, False, ".docx"]
    case = CASES[name]
    shown = SHOWN if name in BAR_IN_24_2 and LibreOffice().version().startswith("24.2") else case.shown
    check(case, result, pdf, shown, case.counts, False)
    # LibreOffice puts a bar in the margin beside every change it marks, and marks changed words in colour, so the
    # page itself says whether anything is marked. In LibreOffice 24.2 a centred paragraph gets only the bar.
    pages = range(len(PdfReader(str(pdf)).pages))
    assert any(bars(pdf, n) or colours(pdf, n) for n in pages) is (shown == SHOWN)
    if shown == SHOWN:
        without_words = name in NO_WORDS or name in BAR_IN_24_2
        assert ("the PDF shows those to pictures, spaces" in result.warnings[0]) is without_words
        assert colours(pdf) or without_words or name == "a centred paragraph"
    else:
        assert not colours(pdf)


@pytest.mark.parametrize("name", sorted(BAR_IN_24_2))
def test_the_page_decides_about_a_bar_not_every_libreoffice_draws(converted, tmp_path, name):
    """Beside hidden text before a line break only LibreOffice 24.2 puts a bar. Any PDF with a bar stands in for its."""
    from docpdf.content import has_bar

    document = docx(tmp_path / "a.docx", **CASES[name].document)
    with_a_bar = converted["hidden text inserted", False, ".docx"][1]
    without = converted["hidden text inserted on its own", False, ".docx"][1]
    assert has_bar(with_a_bar) and not has_bar(without)
    assert "tracked changes are shown" in checked(document, with_a_bar).problems
    assert "tracked changes are shown" not in checked(document, without).problems
    # Nothing was changed where a bar could come from, so an upright line in the PDF is just a line
    other = docx(tmp_path / "b.docx", **CASES["hidden text inserted and deleted by one person"].document)
    assert "tracked changes are shown" not in checked(other, with_a_bar).problems


@pytest.mark.parametrize("name", CASES)
def test_word_document_hides_its_changes(converted, name):
    result, pdf = converted[name, True, ".docx"]
    case = CASES[name]
    check(case, result, pdf, hidden_verdict(name, pdf), case.counts, True)
    # The number in front of a footnote keeps the colour of its reformatting.
    assert not colours(pdf) or name == "a deleted, reformatted footnote"
    assert not bars(pdf)


SPACE = para(run("Two"), inserted(" "), run("three."))


@pytest.mark.parametrize("body, problem", [
    (SPACE + para(run("The fee is "), f'<w:ins {mark()}>{deleted(OLD)}</w:ins>'),
     "deleted text is shown as normal text"),
    (SPACE + table(row(run("Old row.")), row(run("New row."), props=f"<w:ins {mark()}/>")), None),
])
def test_a_marked_space_denies_no_other_change(tmp_path, libreoffice, body, problem):
    document = docx(tmp_path / "a.docx", body)
    pdf = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document]
    result = checked(document, pdf)
    assert result.problems == ["tracked changes are shown"] + [problem] * bool(problem)
    assert "the PDF shows those to pictures, spaces" in result.warnings[0] and " not " not in result.warnings[0]


@pytest.mark.parametrize("settings", ["", HIDE])
def test_a_deleted_chart_stays(tmp_path, libreoffice, settings):
    """LibreOffice prints it as if nobody had deleted it, whatever the document's setting."""
    paths = [docx(tmp_path / f"{name}.docx", para(run("Sales."), content), settings=settings)
             for name, content in (("without", ""), ("with", chart()), ("deleted", deletion(chart())))]
    paths[1:] = map(add_chart, paths[1:])
    made = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", paths)
    without, whole, deleted_one = (pdf_text(made[p]) for p in paths)
    assert "oat" not in without and "oat" in whole and deleted_one == whole
    assert not bars(made[paths[2]]) and not colours(made[paths[2]])
    result = checked(paths[2], made[paths[2]])
    assert verdict(result) == STAYS and result.tracked_changes["shown"] is False


@pytest.mark.parametrize("in_header", [deleted("a") + inserted("b"), deletion("<w:r><w:pict/></w:r>")])
@pytest.mark.parametrize("change, problems", [
    (inserted(" "), ["tracked changes are shown", "tracked changes may be shown"]),
    (inserted(" green"), ["tracked changes are shown"]),
    ("", ["tracked changes may be shown"]),
])
def test_a_header_docpdf_cannot_be_sure_of(change, problems, in_header):
    # What the body shows is known, what the header shows isn't. Words in colour already say to look at the changes.
    body, header = (settle_docx(ET.fromstring(f"<w:p {NAMESPACE}>{run('Two')}{x}</w:p>"), hidden=False)
                    for x in (change, in_header))
    found = Changes()
    found.add(body, True)
    found.add(header, None)
    result = cli.Result(source="a.docx", engine="libreoffice")
    cli._report_changes(result, found)
    assert result.problems == problems and len(result.warnings) == len(problems)


def saved_reformatting(result) -> int:
    """How many changes of formatting an .odt holds. LibreOffice 24.2 doesn't save those of deleted words."""
    with zipfile.ZipFile(result.source) as z:
        return sum(z.read(part).count(b"<text:format-change") for part in ("content.xml", "styles.xml"))


@pytest.mark.parametrize("hidden", [False, True])
@pytest.mark.parametrize("name", ODT_COUNTS)
def test_opendocument_changes(converted, name, hidden):
    result, pdf = converted[name, hidden, ".odt"]
    case, counts = CASES[name], ODT_COUNTS[name]
    if name in REFORMATTED:
        counts = counts[:3] + (saved_reformatting(result),)
    check(case, result, pdf, hidden_verdict(name, pdf) if hidden else case.shown, counts, hidden)


def struck(words: str, props: str = formatted()) -> str:
    return deleted(words, "Bob", props)


LONG = "The kettle on the lower shelf belongs to the harbour office and goes back there every Friday evening. "

# A document with a hidden, reformatted deletion (None in the text) and the words in it
EITHER = {
    "in a sentence": (lambda x: dict(body=para(run("The fee is "), x, run(" per month."))), "1,200 dollars"),
    "a short number": (lambda x: dict(body=para(run("The fee is "), x, run(" pearls per month."))), "30"),
    "in a long paragraph": (lambda x: dict(body=para(run(LONG), x, run(LONG))), "Not in winter. "),
    "a whole paragraph": (lambda x: dict(body=text("Before.") + para(x) + text("After.")), LONG),
    "in a table": (lambda x: dict(body=table(row(run("Gate code ") + x))), "north lantern"),
    "in a text box": (lambda x: dict(body=para(run("Beside."), text_box(para(run("Pool "), x)))), "closed for repairs"),
    "in the header": (
        lambda x: dict(body=text("Body."), sections=section('<w:headerReference w:type="default" r:id="rIdTop"/>'),
                       headers={"rIdTop": para(run("Harbour "), x)}), "draft of the lease"),
    "a footnote": (
        lambda x: dict(body=para(run("See below."), x), footnotes={1: run("Walnut trees near the wall.")}), None),
}


@pytest.fixture(scope="module")
def either(tmp_path_factory):
    """{(case, printed, suffix): docpdf's result on a PDF that does or doesn't have the deleted words}"""
    engine = LibreOffice()
    if not engine.available():
        pytest.skip("LibreOffice isn't installed")
    folder = tmp_path_factory.mktemp("either")
    documents, plain = {}, {}
    for i, (name, (build, words)) in enumerate(EITHER.items()):
        gone = struck(words) if words else deletion(note_ref(1, formatted()), "Bob")
        kept = run(words) if words else note_ref(1)
        documents[name] = docx(folder / f"either{i}.docx", settings=HIDE, **build(gone))
        for printed in (True, False):
            plain[name, printed] = docx(folder / f"plain{i}{printed}.docx", **build(kept if printed else ""))
    as_odt(engine, folder / "profile", folder, list(documents.values()))
    pdfs = as_pdfs(engine, folder / "profile", folder / "pdf", list(plain.values()))
    return {
        (name, printed, suffix): checked(documents[name].with_suffix(suffix), pdfs[document])
        for (name, printed), document in plain.items()
        for suffix in (".docx", ".odt")
    }


@pytest.mark.parametrize("suffix", [".docx", ".odt"])
@pytest.mark.parametrize("printed", [True, False])
@pytest.mark.parametrize("name", EITHER)
def test_reformatted_deletions_in_every_libreoffice(either, name, printed, suffix):
    """The PDFs are made from documents without changes, so both kinds of LibreOffice are tested on any."""
    result = either[name, printed, suffix]
    if suffix == ".odt" and not saved_reformatting(result):
        pytest.skip("this LibreOffice didn't save the changed formatting, so no version would print the words")
    assert result.missing_text == []
    assert verdict(result) == (KEPT if printed else ACCEPTED)


@pytest.mark.parametrize("words, kept", [
    ("Harbour rules. The fee is 1,200 dollars per month.", True),
    ("Harbour rules. The fee is per month.", False),
    ("Harbour rules. The f per mo", True),  # pypdf couldn't read that paragraph: say it, rather than nothing
])
def test_reformatted_deletions_are_only_gone_when_the_pdf_proves_it(tmp_path, words, kept):
    document = docx(tmp_path / "a.docx", text("Harbour rules.") + EITHER["in a sentence"][0](struck(OLD))["body"],
                    settings=HIDE)
    content = read_content(document, PdfContent(text=normalise(words), images=0, image_pages=[], pages=1))
    assert content.changes.kept is kept


@pytest.mark.parametrize("suffix", [".docx", ".odt"])
def test_a_hidden_deleted_picture_is_not_missing(converted, suffix):
    shown, hidden = (converted["a deleted picture", h, suffix][0] for h in (False, True))
    assert (shown.images_expected, shown.images_in_pdf) == (2, 2)
    assert (hidden.images_expected, hidden.images_in_pdf) == (1, 1)


def test_the_setting_that_decides(tmp_path, libreoffice):
    """Either switch hides the changes. The one for formatting doesn't, and nor does tracking being on."""
    settings = {
        "": True,
        '<w:revisionView w:markup="1"/>': True,
        '<w:revisionView w:formatting="0"/>': True,
        "<w:trackRevisions/>": True,
        '<w:revisionView w:markup="0"/>': False,
        '<w:revisionView w:markup="false"/>': False,
        '<w:revisionView w:markup="off"/>': False,
        '<w:revisionView w:insDel="0"/>': False,
        '<w:revisionView w:markup="1" w:insDel="0"/>': False,
        '<w:revisionView w:markup="0"/><w:trackRevisions/>': False,
    }
    documents = {docx(tmp_path / f"s{i}.docx", FEE, settings=s): shown for i, (s, shown) in enumerate(settings.items())}
    for document, pdf in as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", list(documents)).items():
        result = checked(document, pdf)
        assert ("1,200" in pdf_text(pdf)) is documents[document]
        assert verdict(result) == (SHOWN if documents[document] else ACCEPTED)


@pytest.mark.parametrize("settings", ["", HIDE])
def test_a_dropped_paragraph_full_of_edits_is_still_reported(tmp_path, libreoffice, settings):
    edited = para(run("Tenants return "), deleted("both"), inserted("all three"), run(" garage keys before "),
                  deleted("noon"), inserted("ten"), run(" on the last day."))
    whole = docx(tmp_path / "whole.docx", FEE + edited, settings=settings)
    dropped = docx(tmp_path / "dropped.docx", FEE, settings=settings)
    pdf = as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [dropped])[dropped]
    result = checked(whole, pdf)
    assert len(result.missing_text) == 1 and result.missing_text[0].startswith("Tenants return")
    assert "text is missing" in result.problems


@pytest.mark.parametrize("settings", ["", HIDE])
def test_changes_in_a_header_that_is_not_printed(tmp_path, libreoffice, settings):
    """A first-page header is stored but not used while "different first page" is off."""
    document = docx(
        tmp_path / "unused.docx", text("Body."), settings=settings,
        sections=section('<w:headerReference w:type="first" r:id="rIdFirst"/>'),
        headers={"rIdFirst": para(run("Harbour "), deleted("draft"), inserted("final"))},
    )
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document])
    assert result.tracked_changes == {"inserted": 1, "deleted": 1, "moved": 0, "formatting": 0, "shown": False}
    assert not any("tracked changes" in w for w in result.warnings)


def run_docpdf(capsys, *args):
    code = cli.main(["--json", "--engine", "libreoffice", *map(str, args)])
    return code, json.loads(capsys.readouterr().out)["results"]


def test_strict_stops_on_changes_the_pdf_shows(tmp_path, libreoffice, capsys):
    shown, hidden = docx(tmp_path / "shown.docx", FEE), docx(tmp_path / "hidden.docx", FEE, settings=HIDE)
    code, results = run_docpdf(capsys, "--strict", shown)
    assert code == cli.EXIT_CHECK
    assert results[0]["warnings"] == [
        "This document has tracked changes, and the PDF shows them: deleted text is struck through beside the new "
        'text (for example "1,200 dollars"). For a clean copy, accept or reject the changes in the document, then '
        "convert again."
    ]
    code, results = run_docpdf(capsys, "--strict", hidden)
    assert code == cli.EXIT_OK
    assert [note for note in results[0]["notes"] if "page count" not in note] == [
        "This document has tracked changes, and its settings hide them: the PDF should read as if they were accepted."
    ]


def test_a_document_without_changes_says_nothing(tmp_path, libreoffice, capsys):
    code, results = run_docpdf(capsys, "--strict", make_docx(tmp_path / "plain.docx", ["No edits here."], stored_pages=1),
                               make_rtf(tmp_path / "rich.rtf", "No edits here."))
    assert code == cli.EXIT_OK
    assert results[0]["tracked_changes"] == {"inserted": 0, "deleted": 0, "moved": 0, "formatting": 0, "shown": False}
    assert results[0]["notes"] == []
    assert results[1]["tracked_changes"] is None  # docpdf can't look inside .rtf and .doc


def test_a_broken_settings_part_does_not_stop_the_checks(tmp_path):
    from docpdf.content import read_content

    info = read_content(docx(tmp_path / "broken.docx", FEE, settings="<w:open>"))
    assert info.text_checked and info.changes.deleted == 1 and not info.changes.hidden


def test_a_long_deleted_passage_is_cut_in_the_message(tmp_path, libreoffice):
    document = docx(tmp_path / "long.docx", para(run("Kept. "), deleted("The tenant waters the garden " * 5)))
    result = checked(document, as_pdfs(libreoffice, tmp_path / "profile", tmp_path / "pdf", [document])[document])
    assert '(for example "The tenant waters the garden The tenant waters the garden...")' in result.warnings[0]
