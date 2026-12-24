"""The second reading of a PDF's text: the real characters LibreOffice writes beside joined-up scripts."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from conftest import make_docx
from docpdf import cli
from docpdf.evidence import Said, missing_text, normalise
from docpdf import reread as rereading
from docpdf.reread import reread

THAI = "\u0e01\u0e33\u0e25\u0e31\u0e07\u0e43\u0e08\u0e02\u0e2d\u0e07\u0e40\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e19\u0e35\u0e49"
HINDI = "\u0939\u093f\u0928\u094d\u0926\u0940"


def table(ranges=(), **characters):
    """A /ToUnicode table for a font with two bytes to a code."""
    pairs = "\n".join(f"<{c[1:]}> <{t.encode('utf-16-be').hex()}>" for c, t in characters.items())
    listed = f"{len(characters)} beginbfchar\n{pairs}\nendbfchar\n" if characters else ""
    spans = "".join(f"1 beginbfrange\n{r}\nendbfrange\n" for r in ranges)
    return f"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n{listed}{spans}"


def pdf(path, contents, fonts, forms=(), properties=None):
    """A one-page PDF with this content stream, these fonts and these drawings, /X0 and on, which can use each other."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, TextStringObject

    writer = PdfWriter()

    def stream(data, **more):
        made = DecodedStreamObject()
        made.set_data(data.encode("latin-1"))
        for key, value in more.items():
            made[NameObject("/" + key)] = value
        return writer._add_object(made)

    listed = DictionaryObject()
    for name, characters in fonts.items():
        font = DictionaryObject({NameObject("/BaseFont"): NameObject("/" + name)})
        if characters is not None:
            font[NameObject("/ToUnicode")] = stream(characters)
        listed[NameObject("/" + name)] = writer._add_object(font)
    resources = DictionaryObject({NameObject("/Font"): listed})
    drawings = DictionaryObject()
    for number, form in enumerate(forms):
        inner = DictionaryObject({NameObject("/Font"): listed, NameObject("/XObject"): drawings})
        drawings[NameObject(f"/X{number}")] = stream(form, Subtype=NameObject("/Form"), Resources=inner)
    resources[NameObject("/XObject")] = drawings
    for name, words in (properties or {}).items():
        passage = DictionaryObject({NameObject("/ActualText"): TextStringObject(words)})
        resources[NameObject("/Properties")] = DictionaryObject({NameObject("/" + name): writer._add_object(passage)})
    page = writer.add_blank_page(100, 100)
    page[NameObject("/Resources")] = resources
    page[NameObject("/Contents")] = stream(contents)
    writer.write(path)
    return path


def actual(words):
    return f"/Span<</ActualText<FEFF{words.encode('utf-16-be').hex()}>>>BDC"


F1 = table(_0001="L", _0002="an", _0003="tern", _0004="?")


def test_the_real_characters_take_the_place_of_what_is_drawn(tmp_path):
    contents = (
        f"BT /F1 12 Tf <0001>Tj {actual(HINDI)} /P BMC <0004>Tj {actual('no')} [<0004>3<0004>]TJ EMC EMC <0004>Tj EMC "
        "[<0002>-20<0003>]TJ ET"
    )
    assert reread(pdf(tmp_path / "a.pdf", contents, {"F1": F1})) == f"L{HINDI}antern"


def test_an_empty_box_is_not_the_character_beside_it(tmp_path):
    """Without a font that has it, LibreOffice draws code 0, an empty box, and still names the real character."""
    contents = f"BT /F1 12 Tf <0001>Tj <0000>Tj {actual(HINDI)} [<0000>2<0000>]TJ EMC {actual('no')} EMC <0002>Tj ET"
    assert reread(pdf(tmp_path / "a.pdf", contents, {"F1": table(_0000=THAI, _0001="L", _0002="an")})) == "Lan"


def test_the_font_goes_back_with_the_rest_of_the_settings(tmp_path):
    fonts = {"F1": F1, "F2": table(_0001="x")}
    contents = "Q BT /F1 12 Tf q /F2 12 Tf <0001>Tj Q <0001>Tj ET"
    assert reread(pdf(tmp_path / "a.pdf", contents, fonts)) == "xL"


def test_a_drawing_that_draws_itself_ends(tmp_path, monkeypatch):
    word = "BT /F1 12 Tf <0001>Tj ET"
    loop = pdf(tmp_path / "a.pdf", "/X0 Do", {"F1": F1}, forms=[f"/X1 Do {word} /X1 Do", "/X0 Do /X0 Do /X1 Do"])
    assert reread(loop) == "L"
    # Each drawing holds the next one twice, 40 deep: far more text than there is memory
    deep = [f"/X{n + 1} Do /X{n + 1} Do" for n in range(40)] + [word]
    monkeypatch.setattr(rereading, "_MOST", 5000)
    with pytest.raises(ValueError):
        reread(pdf(tmp_path / "b.pdf", "/X0 Do", {"F1": F1}, forms=deep))
    empty = [*deep[:-1], "0 0 m"]
    assert reread(pdf(tmp_path / "c.pdf", "/X0 Do", {"F1": F1}, forms=empty)) == ""


def test_drawings_named_passages_and_every_way_to_show_text(tmp_path):
    contents = (
        "BT /F1 12 Tf <0001>' 1 2 <0002>\" /Span /MC0 BDC <0004>Tj EMC <0003>Tj ET /X0 Do "
        f"{actual('.')} /X0 Do /X0 Do EMC EMC BT <0001>Tj /F9 1 Tf <0001>Tj ET"
    )
    form = "BT /F2 12 Tf <00410042>Tj <0010>Tj ET"
    fonts = {"F1": F1, "F2": table(ranges=("<0041> <0043> <0061>", "<0010> <0011> [<0078> <0079>]"))}
    made = pdf(tmp_path / "a.pdf", contents, fonts, forms=[form], properties={"MC0": "!"})
    assert reread(made) == "Lan!ternabx.L"  # /F9 isn't among the page's fonts


def test_a_font_without_a_list_and_a_page_without_contents(tmp_path):
    from pypdf import PdfWriter

    assert reread(pdf(tmp_path / "a.pdf", "BT /F1 12 Tf <41>Tj ET", {"F1": None})) == ""
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.write(tmp_path / "blank.pdf")
    assert reread(tmp_path / "blank.pdf") == ""


def thai_font() -> bool:
    if sys.platform != "linux":
        return True  # Thonburi on a Mac, Leelawadee on Windows
    listed = shutil.which("fc-list") and subprocess.run(["fc-list", ":lang=th"], capture_output=True, text=True).stdout
    return bool(listed)


@pytest.mark.skipif(not thai_font(), reason="no Thai font on this computer")
def test_thai_in_the_pdf_is_not_called_missing(tmp_path, capsys, libreoffice):
    import json

    font = {"darwin": "Thonburi", "win32": "Leelawadee UI"}.get(sys.platform, "Liberation Serif")
    document = make_docx(tmp_path / "thai.docx", [THAI, "Lanterns"], font=font, stored_pages=2)
    code = cli.main(["--json", str(document)])
    r = json.loads(capsys.readouterr().out)["results"][0]
    assert code == cli.EXIT_OK and r["text_checked"] and r["missing_text"] == [], r
    text = normalise(reread(r["pdf"]))
    assert normalise(THAI) in text and missing_text([[HINDI + " " + HINDI]], text) != []


def test_the_second_reading_only_takes_warnings_back(tmp_path, monkeypatch):
    seen = []

    def again(words):
        def reading(path):
            seen.append(path)
            if words is None:
                raise ValueError("an odd file")
            return words
        return reading

    paragraphs = [["Lanterns on the quay"], ["Plums in the orchard"]]
    first = normalise("Plums in the orchard")
    lost = ["Lanterns on the quay"]
    for words, missing in (("Lanterns on the quay", []), ("Walnuts", lost), (None, lost)):
        monkeypatch.setattr(cli, "reread", again(words))
        assert cli._missing(paragraphs, Said(), first, tmp_path) == missing
    del seen[:]
    assert cli._missing(paragraphs[1:], Said(), first, tmp_path) == [] and seen == []  # nothing missing, no second look
