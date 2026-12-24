"""Unit tests for the checks: no converter needed."""

from __future__ import annotations

import zipfile

from conftest import make_docx, make_rtf
from wordxml import change_parts, para, row, table
from docpdf.checks import (
    font_was_requested,
    fonts_not_in_pdf,
    fonts_unchecked_note,
    is_only_symbols,
    read_pdf,
    read_source,
    stand_in_note,
    stand_ins,
    symbols_note,
    unexpected_fonts,
    why_doubted,
)


def test_reads_word_page_count_and_fonts(tmp_path):
    doc = make_docx(tmp_path / "a.docx", ["one", "two"], font="Tahoma", stored_pages=2)
    info = read_source(doc)
    assert info.pages == 2
    assert info.application == "Microsoft Office Word"
    assert "Tahoma" in info.fonts
    assert info.fonts_checked


def test_missing_page_count_is_none(tmp_path):
    doc = make_docx(tmp_path / "a.docx", ["one"], stored_pages=None)
    assert read_source(doc).pages is None


def test_theme_fonts_resolve(tmp_path):
    doc = tmp_path / "theme.docx"
    make_docx(doc, ["x"])
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    with zipfile.ZipFile(doc, "a") as z:
        z.writestr(
            "word/theme/theme1.xml",
            f'<a:theme xmlns:a="{a}"><a:themeElements><a:fontScheme>'
            '<a:majorFont><a:latin typeface="Calibri Light"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
            '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface="Angsana New"/></a:minorFont>'
            "</a:fontScheme></a:themeElements></a:theme>",
        )
        z.writestr(
            "word/styles.xml",
            f'<w:styles xmlns:w="{w}"><w:docDefaults><w:rPrDefault><w:rPr>'
            '<w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi" w:cstheme="minorBidi"/>'
            "</w:rPr></w:rPrDefault></w:docDefaults></w:styles>",
        )
    fonts = read_source(doc).fonts
    assert {"Calibri", "Angsana New"} <= fonts


def test_rtf_font_table(tmp_path):
    rtf = make_rtf(tmp_path / "a.rtf", "hello", font="Georgia")
    info = read_source(rtf)
    assert "Georgia" in info.fonts
    assert info.pages is None


def test_binary_doc_is_not_font_checked(tmp_path):
    doc = tmp_path / "old.doc"
    doc.write_bytes(b"\xd0\xcf\x11\xe0not really a doc")
    info = read_source(doc)
    assert not info.fonts_checked and info.pages is None


def test_pdf_font_names_match_requested_families():
    keys = {"timesnewroman", "arial", "tahoma", "calibrilight", "wingdings", "symbol"}
    for embedded in [
        "TimesNewRomanPSMT",
        "TimesNewRomanPS-BoldMT",
        "ArialMT",
        "Arial,Bold",
        "Tahoma-Bold",
        "Calibri-Light",
        "Wingdings-Regular",
        "SymbolMT",
    ]:
        assert font_was_requested(embedded, keys), embedded


def test_substitutes_are_reported():
    requested = {"Tahoma", "Arial", "Calibri"}
    pdf = {"LinuxLibertineG", "LiberationSans", "Tahoma-Bold"}
    assert unexpected_fonts(pdf, requested) == ["LiberationSans", "LinuxLibertineG"]
    assert unexpected_fonts({"Tahoma", "ArialMT"}, requested) == []


def test_missing_fonts_ranked_by_use():
    missing = fonts_not_in_pdf({"LinuxLibertineG"}, {"Calibri", "Tahoma", "Arial"}, {"Tahoma": 900, "Arial": 3})
    assert missing == ["Tahoma", "Arial", "Calibri"]


def test_metric_compatible_stand_ins_are_split_from_real_swaps():
    from docpdf.checks import stand_ins

    pdf = {"Carlito", "Carlito-Bold", "LinuxLibertineG"}
    requested = {"Calibri", "Tahoma"}
    pairs, swaps = stand_ins(unexpected_fonts(pdf, requested), requested, pdf)
    assert pairs == [("Calibri", "Carlito")]
    assert swaps == ["LinuxLibertineG"]


def test_stand_in_only_counts_when_the_original_is_missing():
    from docpdf.checks import stand_ins

    # Arial made it into the PDF, so Liberation Sans replaced something else.
    pdf = {"ArialMT", "LiberationSans"}
    requested = {"Arial", "Tahoma"}
    pairs, swaps = stand_ins(unexpected_fonts(pdf, requested), requested, pdf)
    assert pairs == [] and swaps == ["LiberationSans"]


def pdf_with_fonts(path, *fonts):
    """A one-page PDF that lists these fonts: (name, the body of its /ToUnicode table or None)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(100, 100)
    listed = DictionaryObject()
    for i, (name, table) in enumerate(fonts):
        font = DictionaryObject({NameObject("/BaseFont"): NameObject("/" + name)})
        if table is not None:
            stream = DecodedStreamObject()
            stream.set_data(table.encode("latin-1"))
            font[NameObject("/ToUnicode")] = writer._add_object(stream)
        listed[NameObject(f"/F{i}")] = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): listed})
    writer.write(path)
    return path


def bfchar(*characters):
    lines = "\n".join(f"<{i:02X}> <{c.encode('utf-16-be').hex().upper()}>" for i, c in enumerate(characters, 1))
    return f"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n{len(characters)} beginbfchar\n{lines}\nendbfchar"


def test_the_characters_each_font_draws(tmp_path):
    info = read_pdf(pdf_with_fonts(
        tmp_path / "a.pdf",
        ("BAAAAA+Georgia", bfchar("The", " ", "g")),
        ("CAAAAA+AppleSymbols", bfchar("\u2610", " ")),
        ("DAAAAA+AppleSymbols", bfchar("\u2605", "\u2610", "\U0001f600")),
        ("EAAAAA+NoTable", None),
        ("FAAAAA+Ranges", "1 beginbfrange\n<01> <05> <0041>\nendbfrange"),
        ("GAAAAA+Broken", "1 beginbfchar\n<01> <D800>\nendbfchar"),
        ("HAAAAA+Half", bfchar("\u2610")), ("IAAAAA+Half", None),
        ("JAAAAA+Both", bfchar("\u2610") + "\n1 beginbfrange\n<02> <05> <0041>\nendbfrange"),
    ))
    assert info.fonts == {"Georgia", "AppleSymbols", "NoTable", "Ranges", "Broken", "Half", "Both"}
    assert info.drawn == {"Georgia": "The g", "AppleSymbols": "\u2610 \u2605\U0001f600", "NoTable": None,
                          "Ranges": None, "Broken": None, "Half": None, "Both": None}


def test_symbols_and_nothing_else():
    for characters in ("\u2610", "\u2605\u2192", "\u2200", "\u2460", "\U0001f600", "\u2714\ufe0f\u2764"):
        assert is_only_symbols(characters), characters
    # Words, digits, and the icons of a font like Wingdings, which are other icons in another font
    for characters in ("a", "\u2610a", "7", "\u5c71", "\u0e1b", "\uf0a8", "\u2610\uf0a8", "", None, "\ufe0f"):
        assert not is_only_symbols(characters), characters
    # What every text font has: another font draws it only when the document's own is missing. And the lines and dots
    # whose width counts.
    for characters in (" ", "\u2610 ", "_", ".", "\u00a7\"", "*!$", "\u2022", "\u2013", "\u00bd",
                       "\u3002", "\u2500", "\u2588", "\u2801"):
        assert not is_only_symbols(characters), characters


def test_spaces_of_a_fixed_width_are_no_swapped_font():
    for characters in ("\u2002", "\u2003\u2009", "\u3000", "\u2610\u2002"):
        assert is_only_symbols(characters), characters
    # Every font has these two, and a font that also draws words was swapped in
    for characters in ("\u2002 ", "\u00a0", "\u2002a"):
        assert not is_only_symbols(characters), characters
    assert symbols_note("X", "\u2002").startswith("X stands in for a fixed-width space, because")
    assert symbols_note("X", "\u2002\u2610").startswith("X stands in for \u2610 and a fixed-width space, because")


def test_the_note_about_symbols_names_them():
    assert symbols_note("AppleSymbols", "\u2610\ufe0f").startswith("AppleSymbols stands in for \u2610, because")
    six = "\u2605\u2606\u2660\u2663\u2665\u2666"
    assert "\u2605 \u2606 \u2660 \u2663 \u2665 and 1 more, because" in symbols_note("X", six)


def _add_part(path, name, xml):
    with zipfile.ZipFile(path, "a") as z:
        z.writestr(name, xml)


def test_python_docx_template_page_count_is_ignored(tmp_path):
    doc = make_docx(tmp_path / "gen.docx", ["one", "two"], stored_pages=1, application="Microsoft Macintosh Word")
    _add_part(doc, "docProps/core.xml",
              '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>python-docx</dc:creator>'
              "<dc:description>generated by python-docx</dc:description></cp:coreProperties>")
    info = read_source(doc)
    assert info.pages is None and "python-docx" in info.pages_note


def test_a_stored_page_count_that_cannot_be_right_is_doubted(tmp_path):
    three = ["one", "two", "three"]
    doc = make_docx(tmp_path / "a.docx", three, stored_pages=1)
    assert why_doubted(doc, 1, 3) == "has 2 page breaks"
    assert why_doubted(doc, 3, 4) is None
    assert why_doubted(make_docx(tmp_path / "b.docx", ["one", "two"]), 1, 2) == "has 1 page break"
    assert why_doubted(make_rtf(tmp_path / "c.rtf", "one"), 1, 2) is None  # nothing docpdf can look into


def test_many_words_speak_against_a_page_count_only_with_two_pages_more(tmp_path):
    """A page of small print can hold more than 700 words. When it runs over in the PDF, that's a real difference."""
    doc = make_docx(tmp_path / "a.docx", ["one"], stored_words=1401, stored_letters=8000)
    assert why_doubted(doc, 2, 4) == "has 1,401 words"
    assert why_doubted(doc, 2, 3) is None and why_doubted(doc, 2, 1) is None
    assert why_doubted(make_docx(tmp_path / "b.docx", ["one"], stored_words=1400), 2, 4) is None
    assert why_doubted(make_docx(tmp_path / "c.docx", ["one"], stored_words=1401), 2, 4) == "has 1,401 words"
    # As many words as characters: Chinese or Japanese, and a page holds far more of those
    assert why_doubted(make_docx(tmp_path / "d.docx", ["one"], stored_words=1401, stored_letters=1500), 2, 4) is None


def test_only_breaks_that_start_a_page_speak_against_the_page_count(tmp_path):
    starts = "<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>Plums</w:t></w:r></w:p>"
    quiet = (
        starts  # the first paragraph is on a new page anyway
        + starts.replace("Before/>", 'Before w:val="0"/>')
        + '<w:p><w:r><w:br w:type="column"/><w:br/></w:r></w:p>'
        + '<w:p><w:del w:id="1" w:author="Ann"><w:r><w:br w:type="page"/></w:r></w:del></w:p>'
        + '<w:p><w:pPr><w:pPrChange w:id="2" w:author="Ann"><w:pPr><w:pageBreakBefore/></w:pPr></w:pPrChange></w:pPr>'
        "</w:p>"
        + table(row(para('<w:r><w:br w:type="page"/></w:r>')))  # Word and LibreOffice pass over this one
        + "<w:p><w:r><w:pict><w:txbxContent>" + para('<w:r><w:br w:type="page"/></w:r>')
        + "</w:txbxContent></w:pict></w:r></w:p>"
    )
    for name, body, doubt in (("quiet", quiet, None), ("again", quiet + starts, "has 1 page break")):
        doc = make_docx(tmp_path / "plain.docx", ["one"], stored_pages=1)
        change_parts(doc, lambda part, xml: xml.replace("<w:body>", "<w:body>" + body)
                     if part == "word/document.xml" else xml, to=tmp_path / f"{name}.docx")
        assert why_doubted(tmp_path / f"{name}.docx", 1, 2) == doubt, name


def test_page_count_trusted_once_word_saved_it(tmp_path):
    doc = make_docx(tmp_path / "saved.docx", ["one", "two"], stored_pages=2)
    _add_part(doc, "docProps/core.xml",
              '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description>generated by python-docx</dc:description>'
              "<cp:lastModifiedBy>Tester</cp:lastModifiedBy></cp:coreProperties>")
    assert read_source(doc).pages == 2


def test_style_only_fonts_rank_after_fonts_on_text(tmp_path):
    doc = make_docx(tmp_path / "styles.docx", ["text"], font="Tahoma")
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    _add_part(doc, "word/styles.xml", f'<w:styles xmlns:w="{w}">' + '<w:style><w:rPr><w:rFonts w:ascii="Calibri"/></w:rPr></w:style>' * 20 + "</w:styles>")
    info = read_source(doc)
    assert info.uses["Tahoma"] > 0 and info.uses["Calibri"] == 0
    assert fonts_not_in_pdf({"DejaVuSans"}, info.fonts, info.uses)[0] == "Tahoma"


def test_courier_gets_liberation_mono_as_a_stand_in():
    pairs, swaps = stand_ins(["LiberationMono"], {"Courier"}, {"LiberationMono"})
    assert pairs == [("Courier", "Liberation Mono")] and swaps == []


def test_times_gets_liberation_serif_as_a_stand_in():
    pairs, swaps = stand_ins(["LiberationSerif"], {"Times"}, {"LiberationSerif"})
    assert pairs == [("Times", "Liberation Serif")] and swaps == []


def test_mac_note_for_times_and_courier_says_they_are_there():
    for font, used in (("Times", "Liberation Serif"), ("Courier", "Liberation Mono")):
        note = stand_in_note(font, used, platform="darwin")
        assert note.startswith(f"{font} is on this Mac, but LibreOffice can't use it") and "tdf#151883" in note
        assert "isn't on this computer" in stand_in_note(font, used, platform="linux")
    assert "isn't on this computer" in stand_in_note("Calibri", "Carlito", platform="darwin")


def test_unchecked_fonts_note_names_the_doc_case():
    assert "binary .doc" in fonts_unchecked_note(".DOC")
    assert "found no font names" in fonts_unchecked_note(".rtf")
