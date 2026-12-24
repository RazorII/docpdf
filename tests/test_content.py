"""The text, picture and layout checks."""

from __future__ import annotations

from conftest import make_docx, make_rich_docx
from docpdf import cli
from docpdf.content import PdfContent, Said, has_bar, missing_text, normalise, read_content
from wordxml import change_parts, docx, para, ref, row, run, section, table, text


def test_reads_visible_text_pictures_and_layout(tmp_path):
    info = read_content(make_rich_docx(tmp_path / "rich.docx"))
    flat = [" ".join(p) for p in info.paragraphs]
    assert any("Visible body text" in p for p in flat)
    assert any("inside a text box" in p for p in flat)
    assert any("Letterhead" in p for p in flat)
    assert not any("secret hidden" in p for p in flat)  # hidden text is left out
    assert not any("99" in p for p in flat)  # a field's stored result is left out
    footer = next(p for p in info.paragraphs if any("Page" in s for s in p))
    assert footer == ["Page ", " of this example document"]  # split at the field
    assert info.images == 1
    assert {"images", "text boxes", "columns"} <= set(info.features)


def test_missing_text_finds_dropped_paragraphs():
    paragraphs = [["Visible body text that every converter must keep."], ["Words that live inside a text box"]]
    pdf_text = normalise("Visible body text that every con- verter must keep.")  # hyphenation survives
    assert missing_text(paragraphs, pdf_text) == ["Words that live inside a text box"]


def test_a_passage_broken_once_is_not_missing():
    passage = [["Collections on Tuesdays and Fridays"]]
    said = Said(normalise("Collections on Tuesdays and Fridays"))
    broken = normalise("Collections on Tuesdays Lanterns 12 and Fridays 14")
    assert missing_text(passage, broken, said) == []
    # Its words, but not all of them, or in three places
    for text_in_pdf in ("Collections on Tuesdays Lanterns 12 and", "Collections 12 on Tuesdays 14 and Fridays"):
        assert missing_text(passage, normalise(text_in_pdf), said) == passage[0]
    # A half that's too short to be told from a coincidence, such as the page number in a table of contents
    for words in ("No plums", "Collections 14"):
        first, second = words.split()
        assert missing_text([[words]], normalise(f"{first} Lanterns {second}"), Said(normalise(words))) == [words]


def test_the_halves_of_a_lost_passage_elsewhere_do_not_count():
    """A lost title made of ordinary words: both are in the PDF, but only where other sentences say them."""
    others = ["The annual fee is due in May.", "A review follows in June."]
    said = Said("\0".join(normalise(s) for s in ["Annual Review", *others]))
    lost = normalise(" ".join(others))
    assert missing_text([["Annual Review"]], lost, said) == ["Annual Review"]
    assert missing_text([["Annual Review"]], lost + normalise("Annual 12 Review"), said) == []


def test_a_lost_title_made_of_header_and_footer_words_is_missing(tmp_path):
    """The PDF has a header, a footer and a table heading on every page, so they prove nothing about a lost title."""
    title = "Harbour Trust Annual Report 2026"
    heading = row(para(run("Berth number")), props="<w:tblHeader/>") + row(para(run("Twelve")))
    doc = docx(
        tmp_path / "a.docx", text(title) + text("Berth number Walnuts") + table(heading) + text("Walnuts"),
        sections=section(ref("h1") + ref("f1", kind="footer")),
        headers={"h1": "Harbour Trust"}, footers={"f1": "Annual Report 2026"},
    )
    page = "Harbour Trust Berth number Twelve Walnuts Annual Report 2026 "
    for pages in (1, 3):
        lost = PdfContent(text=normalise(page * pages), images=0, image_pages=[], pages=pages)
        info = read_content(doc, lost)
        assert missing_text(info.paragraphs, lost.text, info.said) == [title, "Berth number Walnuts"], pages
        broken = lost.text + normalise("Harbour Trust 7 Annual Report 2026 Berth number 8 Walnuts")
        assert missing_text(info.paragraphs, broken, info.said) == [], pages


def test_text_hidden_by_its_style_is_not_expected(tmp_path):
    styles = (
        '<w:style w:type="paragraph" w:styleId="Guide"><w:rPr><w:vanish/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Below"><w:basedOn w:val="Guide"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Back"><w:basedOn w:val="Guide"/><w:rPr><w:vanish w:val="0"/></w:rPr>'
        '</w:style><w:style w:type="character" w:styleId="Aside"><w:rPr><w:vanish/></w:rPr></w:style>'
        '<w:style w:type="character" w:styleId="Clear"><w:rPr><w:vanish w:val="0"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Ring"><w:basedOn w:val="Ring"/></w:style>'
    )
    body = "".join(
        para(run(words, props), props=f'<w:pStyle w:val="{style}"/>' if style else "")
        for words, style, props in (
            ("Guidance for authors", "Guide", ""), ("Guidance below that", "Below", ""), ("Lanterns", "Back", ""),
            ("Plums", "Guide", '<w:vanish w:val="0"/>'), ("An aside", "", '<w:rStyle w:val="Aside"/>'),
            ("Orchard", "Ring", ""), ("Walnut", "Unheard", ""),
            # Hidden twice is shown again, and so is what a character style shows: LibreOffice prints both
            ("Harbour", "Guide", '<w:rStyle w:val="Aside"/>'), ("Quay", "Guide", '<w:rStyle w:val="Clear"/>'),
            ("More guidance", "Guide", '<w:rStyle w:val="Unheard"/>'),
        )
    )
    doc = docx(tmp_path / "a.docx", body)
    change_parts(doc, lambda name, xml: xml.replace("</w:styles>", styles + "</w:styles>"))
    shown = ["Lanterns", "Plums", "Orchard", "Walnut", "Harbour", "Quay"]
    assert read_content(doc).paragraphs == [[words] for words in shown]


def test_what_a_form_field_says_is_expected(tmp_path):
    """Word and LibreOffice print "Click or tap here to enter text.", and the mark for it can sit on real words."""
    words = "Payment is due within thirty days."
    control = f"<w:sdt><w:sdtPr><w:showingPlcHdr/><w:text/></w:sdtPr><w:sdtContent>{text(words)}</w:sdtContent></w:sdt>"
    assert read_content(docx(tmp_path / "a.docx", control)).paragraphs == [[words]]


def test_a_page_that_cannot_be_read_says_so(tmp_path, capsys, monkeypatch, libreoffice):
    """The PDF has text, docpdf just can't read it. That isn't "no readable text", and nothing is called missing."""
    import json

    from pypdf import PageObject

    doc = make_docx(tmp_path / "a.docx", ["one lantern", "two lanterns"], stored_pages=2)

    def fails(*args, **kwargs):
        raise TypeError("a font pypdf can't read")

    monkeypatch.setattr(PageObject, "extract_text", fails)
    code = cli.main(["--json", "--strict", str(doc)])
    r = json.loads(capsys.readouterr().out)["results"][0]
    assert code == cli.EXIT_OK and r["text_checked"] and r["missing_text"] == []  # docpdf's own reading steps in

    monkeypatch.setattr("docpdf.content.reread_page", fails)
    code = cli.main(["--json", "--strict", "--overwrite", str(doc)])
    r = json.loads(capsys.readouterr().out)["results"][0]
    unread = "docpdf couldn't read the text on pages 1, 2 of the PDF, so it can't tell whether text is missing."
    assert code == cli.EXIT_CHECK and r["warnings"] == [unread] and r["text_checked"] is False
    assert r["problems"] == ["part of the PDF can't be read"] and r["visual_check"]["suggested"]


def test_a_pdf_that_cannot_be_read_has_no_bar(tmp_path):
    odd = tmp_path / "odd.pdf"
    odd.write_bytes(b"%PDF-1.7 and nothing more")
    assert has_bar(odd) is False


def test_rich_document_passes_every_check(tmp_path, capsys, libreoffice):
    code = cli.main(["--json", "--strict", str(make_rich_docx(tmp_path / "rich.docx"))])
    import json

    r = json.loads(capsys.readouterr().out)["results"][0]
    assert code == cli.EXIT_OK, r
    assert r["text_checked"] and r["missing_text"] == []
    assert r["images_expected"] == 1 and r["images_in_pdf"] >= 1 and r["image_pages"] == [1]
    assert r["visual_check"]["suggested"] is True
    assert {"images", "text boxes", "columns"} <= set(r["visual_check"]["reasons"])


def test_plain_document_needs_no_look(tmp_path, capsys, libreoffice):
    code = cli.main(["--json", str(make_docx(tmp_path / "plain.docx", ["one", "two"], stored_pages=2))])
    import json

    r = json.loads(capsys.readouterr().out)["results"][0]
    assert code == cli.EXIT_OK
    assert r["visual_check"] == {"suggested": False, "reasons": []}
    assert r["images_expected"] == 0 and r["missing_text"] == []


def test_problems_are_named(tmp_path, capsys, libreoffice):
    import json

    code = cli.main(["--json", str(make_docx(tmp_path / "p.docx", ["one", "two"], stored_pages=5))])
    r = json.loads(capsys.readouterr().out)["results"][0]
    assert r["problems"] == ["the page count differs"]
    assert r["visual_check"]["reasons"][0] == "the page count differs"


def test_failed_result_keeps_the_visual_check_shape(tmp_path, capsys, libreoffice):
    import json

    cli.main(["--json", str(tmp_path / "missing.docx")])
    r = json.loads(capsys.readouterr().out)["results"][0]
    assert r["visual_check"] == {"suggested": False, "reasons": []}
