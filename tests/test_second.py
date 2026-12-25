"""When docpdf tries f-office as well, and when it keeps its PDF."""

from __future__ import annotations

import json
import zipfile

import pytest

import wordxml
from conftest import APP, make_docx, make_rtf
from docpdf import addon, cli, foffice, second
from docpdf.content import ContentInfo, read_content
from docpdf.links import read_links
from standins import Foffice, libreoffice_makes, line, pdf, said

ONE, TWO = "The harbour office opens at nine", "The ferry leaves from the eastern pier"


@pytest.fixture
def other(tmp_path, monkeypatch):
    program = Foffice(tmp_path / "foffice folder")
    monkeypatch.setenv("DOCPDF_FOFFICE", str(program.path))
    return program


class Case:
    """A two-page document that LibreOffice puts on three pages and f-office on two."""

    def __init__(self, tmp_path, monkeypatch, other, capsys):
        self.folder, self.patch, self.other, self.capsys = tmp_path, monkeypatch, other, capsys
        self.doc = make_docx(tmp_path / "a.docx", [ONE, TWO], stored_pages=2)
        self.libreoffice([line(ONE), line(TWO), ""])
        self.foffice([line(ONE), line(TWO)])

    def libreoffice(self, pages, **more):
        libreoffice_makes(self.patch, pdf(self.folder / "lo.pdf", pages, **more))

    def foffice(self, pages, **more):
        self.other.set(pdf=pdf(self.folder / "fo.pdf", pages, font="F332", **more))

    def run(self, *args):
        code = cli.main(["--json", "--overwrite", *map(str, args or [self.doc])])
        self.data = json.loads(self.capsys.readouterr().out)
        assert code in (cli.EXIT_OK, cli.EXIT_FAILED)
        return self.data["results"][0]

    def kept_libreoffice(self, why):
        r = self.run()
        assert r["ok"] and r["engine"] == "libreoffice" and r["pages"] == 3, r
        assert [t["engine"] for t in r["tried"]] == ["foffice"] and why in r["tried"][0]["reason"], r["tried"]
        assert (self.folder / "a.pdf").read_bytes() == (self.folder / "lo.pdf").read_bytes()
        assert any("kept LibreOffice's PDF" in n or "it failed" in n for n in r["notes"])
        return r

    def not_tried(self, *args):
        r = self.run(*args)
        assert r["engine"] == "libreoffice" and r["tried"] == [] and self.other.calls == [], r
        return r


@pytest.fixture
def case(tmp_path, monkeypatch, other, capsys):
    return Case(tmp_path, monkeypatch, other, capsys)


def test_the_right_page_count_wins(case, tmp_path):
    r = case.run()
    assert r["engine"] == "foffice" and r["pages"] == r["expected_pages"] == 2 and r["warnings"] == []
    assert r["tried"] == [{"engine": "libreoffice", "pages": 3, "problems": ["the page count differs"],
                           "reason": "the page count differs"}]
    assert (tmp_path / "a.pdf").read_bytes() == (tmp_path / "fo.pdf").read_bytes()
    assert "f-office made this PDF, because LibreOffice's had 3 pages instead of 2." in r["notes"][0]
    assert "accessibility tags" in r["notes"][0]
    assert r["visual_check"]["suggested"], "f-office's PDFs are always worth a look"
    assert case.data["engine"] == "libreoffice", "the converter that goes first"
    assert (tmp_path / "a.docx").exists() and r["pdf"] == str(tmp_path / "a.pdf")


def test_how_foffice_is_called(case):
    case.run()
    (call,) = case.other.calls
    assert call["update"] == "1"
    args = call["args"]
    assert args[0] == "convert" and args[args.index("--markup-mode") + 1] == "no-markup"
    assert args[args.index("--format") + 1] == "json" and "report" not in args


def test_a_right_page_count_needs_no_second_try(case):
    case.libreoffice([line(ONE), line(TWO)])
    case.not_tried()


def test_no_stored_page_count_means_no_second_try(case):
    make_docx(case.doc, [ONE, TWO])
    case.not_tried()


def test_engine_libreoffice_is_alone(case):
    assert "f-office" not in " ".join(case.not_tried("-e", "libreoffice", case.doc)["notes"])


# Which documents it doesn't get

@pytest.mark.parametrize("word", [
    "\u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35", "\u0928\u092e\u0938\u094d\u0924\u0947", "\u05e9\u05dc\u05d5\u05dd",
    "\u0645\u0631\u062d\u0628\u0627", "\u4f60\u597d", "\u3053\u3093", "\uc548\ub155", "\u10d2\u10d0", "\u0561\u0562",
])
def test_scripts_foffice_does_not_get(case, word):
    make_docx(case.doc, [ONE + " " + word, TWO], stored_pages=2)
    case.not_tried()


@pytest.mark.parametrize("word", [
    "\u03b1\u03b2\u03b3", "\u043f\u0440\u0438\u0432\u0435\u0442", "\u0151\u017f\u1ea5", "e\u0301", "\u2610 \u2192 \u00a7",
    "\uf0b7", "\ufb01", "\U0001f600",
])
def test_scripts_it_does_get(case, word):
    make_docx(case.doc, [ONE + " " + word, TWO], stored_pages=2)
    case.run()
    assert case.other.calls


def test_a_script_in_a_chart_counts(case):
    xml = '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:v>\u4f60\u597d</c:v></c:chart>'
    with zipfile.ZipFile(case.doc, "a") as z:
        z.writestr("word/charts/chart1.xml", '<?xml version="1.0" encoding="UTF-8"?>' + xml)
    case.not_tried()


@pytest.mark.parametrize("change", [
    wordxml.inserted(" at noon"), wordxml.deleted(" at noon"), "".join(wordxml.moved(" at noon")),
    wordxml.run(" at noon", wordxml.formatted()),
])
def test_tracked_changes_stay_with_libreoffice(case, change):
    body = wordxml.para(wordxml.run(ONE), change) + wordxml.PAGE_BREAK + wordxml.text(TWO)
    wordxml.docx(case.doc, body)
    make_stored(case.doc, 2)
    r = case.not_tried()
    assert "the page count differs" in r["problems"]


def make_stored(doc, pages):
    app = APP.format(app="Microsoft Office Word", pages=f"<Pages>{pages}</Pages>")
    wordxml.change_parts(doc, lambda name, xml: xml, add={"docProps/app.xml": app})


def test_other_file_types_stay_with_libreoffice(case, tmp_path):
    r = case.not_tried(make_rtf(tmp_path / "b.rtf", "hello"))
    assert r["ok"]
    readable = ContentInfo(other_scripts=False)
    checked = cli.Result(source="", text_checked=True, images_expected=0,
                         tracked_changes={"inserted": 0, "deleted": 0, "moved": 0, "formatting": 0})
    assert second.why_unsuited(".docx", checked, readable) is None
    for suffix in (".doc", ".odt", ".rtf"):
        assert suffix in second.why_unsuited(suffix, checked, readable)
    checked.text_checked = False
    assert "couldn't check" in second.why_unsuited(".docx", checked, readable)
    checked.text_checked, checked.tracked_changes = True, None
    assert second.why_unsuited(".docx", checked, readable)
    checked.tracked_changes = {"inserted": 0, "deleted": 0, "moved": 0, "formatting": 0}
    assert second.why_unsuited(".docx", checked, ContentInfo()), "a document docpdf couldn't look into"


def numbered(doc, styled=False, form="decimal", box_list="1"):
    """A list of two in the body and a list of two in a text box, of the same numbering unless box_list differs."""
    def item(words, number):
        inside = '<w:pStyle w:val="Child"/>' if styled else f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{number}"/></w:numPr>'
        return f"<w:p><w:pPr>{inside}</w:pPr>{wordxml.run(words)}</w:p>"

    body = item(ONE, "1") + item(TWO, "1")
    box = wordxml.text_box(item("Bring a warm coat", box_list) + item("Bring a ticket", box_list))
    wordxml.docx(doc, body + wordxml.PAGE_BREAK + wordxml.para(box))
    level = f'<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="{form}"/><w:lvlText w:val="%1."/></w:lvl>'
    kinds = "".join(f'<w:abstractNum w:abstractNumId="{n}">{level}</w:abstractNum>' for n in "12")
    nums = "".join(f'<w:num w:numId="{n}"><w:abstractNumId w:val="{n}"/></w:num>' for n in "12")
    styles = ('<w:style w:type="paragraph" w:styleId="Parent"><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
              '<w:style w:type="paragraph" w:styleId="Child"><w:basedOn w:val="Parent"/></w:style>')
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    wml = "application/vnd.openxmlformats-officedocument.wordprocessingml"

    def change(name, xml):
        if name == "word/_rels/document.xml.rels" and 'relationships/numbering"' not in xml:
            return xml.replace("</Relationships>", "".join(
                f'<Relationship Id="rIdX{part}" Type="{office}/{part}" Target="{part}.xml"/>'
                for part in ("numbering", "styles")) + "</Relationships>")
        if name == "[Content_Types].xml":
            return xml.replace("</Types>", "".join(
                f'<Override PartName="/word/{part}.xml" ContentType="{wml}.{part}+xml"/>'
                for part in ("numbering", "styles")) + "</Types>")
        return xml

    wordxml.change_parts(doc, change, add={
        "word/numbering.xml": f"<w:numbering {wordxml.NS}>{kinds}{nums}</w:numbering>",
        "word/styles.xml": f"<w:styles {wordxml.NS}>{styles}</w:styles>",
    })
    make_stored(doc, 2)
    return doc


@pytest.mark.parametrize("styled", [False, True])
def test_one_numbered_list_in_the_body_and_a_text_box(case, styled):
    # f-office numbers the text box 3 and 4, where Word starts again with 1.
    numbered(case.doc, styled)
    case.foffice([line(ONE) + line(TWO, y=600), line("Bring a warm coat") + line("Bring a ticket", y=600)])
    case.not_tried()


@pytest.mark.parametrize("more", [{"form": "bullet"}, {"box_list": "2"}])
def test_lists_that_cannot_run_on(case, more):
    assert not read_content(numbered(case.doc, **more)).shares_numbering


def test_scripts_in_list_labels_and_symbols(case):
    numbered(case.doc, box_list="2")
    wordxml.change_parts(case.doc, lambda name, xml: xml.replace("%1.", "\u05e1 %1."))
    assert read_content(case.doc).other_scripts
    case.not_tried()
    assert read_content(numbered(case.doc, form="hebrew1")).other_scripts
    assert read_content(numbered(case.doc, form="upperRoman")).other_scripts is False
    wordxml.docx(case.doc, wordxml.para('<w:r><w:sym w:font="David" w:char="05D0"/></w:r>'))
    assert read_content(case.doc).other_scripts
    wordxml.docx(case.doc, wordxml.para('<w:r><w:sym w:font="Wingdings" w:char="F0FC"/></w:r>'))
    assert read_content(case.doc).other_scripts is False


# Which of its PDFs are refused

def test_another_wrong_page_count(case):
    case.foffice([line(ONE), line(TWO), "", ""])
    case.kept_libreoffice("its PDF has 4 pages")


def test_missing_text(case):
    case.foffice([line(ONE), line("Something else")])
    case.kept_libreoffice("text is missing")


def test_as_much_missing_text_but_other_text(case):
    case.libreoffice([line(ONE), line("Something else"), ""])
    case.foffice([line("Something else"), line(TWO)])
    case.kept_libreoffice("text is missing")


def test_text_missing_from_both_does_not_count_against_it(case):
    case.libreoffice([line(ONE), line("Something else"), ""])
    case.foffice([line(ONE), line("Something else")])
    r = case.run()
    assert r["engine"] == "foffice" and "text is missing" in r["problems"], "but the warning stays"


@pytest.mark.parametrize("page", [line(TWO, 72, -50), line(TWO) + "60 690 400 40.0 re f\n"])
def test_text_nobody_can_see(case, page):
    case.foffice([line(ONE), page])
    case.kept_libreoffice("some text can't be seen")


def test_other_text_nobody_can_see(case):
    # Both PDFs have the same problem, and yet f-office's hides something that LibreOffice's shows.
    case.libreoffice([line(ONE, 72, -50), line(TWO), ""])
    case.foffice([line(ONE), line(TWO, 72, -50)])
    case.kept_libreoffice("some text can't be seen")


def test_a_pdf_whose_drawing_cannot_be_followed(case, monkeypatch):
    def fails(*args):
        raise ValueError("odd")

    monkeypatch.setattr(cli, "hidden_paragraphs", fails)
    case.kept_libreoffice("couldn't check its PDF")


def test_a_picture_less(case):
    def result(pictures):
        return cli.Result(source="", pages=2, expected_pages=2, text_checked=True, hidden_text_checked=True,
                          images_expected=2, images_in_pdf=pictures)

    lo, fo = case.folder / "lo.pdf", case.folder / "fo.pdf"
    assert "fewer pictures" in second.why_refused(result(2), result(1), lo, fo)
    assert second.why_refused(result(5), result(2), lo, fo) is None, "LibreOffice makes pictures of drawn shapes too"
    assert second.why_refused(result(1), result(1), lo, fo) is None, "missing from both"


@pytest.mark.parametrize("message", [
    said("text-not-drawn", "a line of text is not drawn"),
    said("picture-skipped", "a picture is skipped"),
    said("a-kind-from-the-future", "something new"),
    said("font-substituted", "font Mangal is drawn with .LastResort 18.0d1e1 as a fallback"),
    said("font-substituted", "font Arial has gone, a new sentence"),
    "not JSON at all",
])
def test_trouble_foffice_reports(case, message):
    case.other.set(says=[message])
    case.kept_libreoffice("the converter reported a problem")


@pytest.mark.parametrize("kind", sorted(foffice.HARMLESS - {"font-substituted"}))
def test_messages_that_do_not_matter(case, kind):
    case.other.set(says=[said(kind, "a small thing")])
    r = case.run()
    assert r["engine"] == "foffice" and r["warnings"] == []


LINKED = {"web": [(0, "https://example.org/a%20b/")], "inside": [(0, 1), (1, 0)], "bookmarks": ["1 Harbour", "2 Ferry"]}


@pytest.mark.parametrize("lost, words", [
    ({"web": []}, "web links"), ({"web": [(0, "https://example.org/other")]}, "web links"),
    ({"inside": [(0, 1), (0, 1)]}, "links inside the document"), ({"bookmarks": ["Harbour"]}, "bookmarks"),
])
def test_fewer_links_or_bookmarks(case, lost, words):
    case.libreoffice([line(ONE), line(TWO), ""], **LINKED)
    case.foffice([line(ONE), line(TWO)], **{**LINKED, **lost})
    case.kept_libreoffice(f"fewer {words}")


def test_the_same_links_counted_another_way(case):
    # LibreOffice makes two areas of one link, and a bookmark for a heading that is only a number.
    twice = {"web": LINKED["web"] * 2, "inside": LINKED["inside"] * 2, "bookmarks": [*LINKED["bookmarks"], "3 ", ""]}
    case.libreoffice([line(ONE), line(TWO), ""], **twice)
    case.foffice([line(ONE), line(TWO)], web=[(0, "https://example.org/a b")], inside=LINKED["inside"],
                 bookmarks=["Harbour", "Ferry"])
    assert case.run()["engine"] == "foffice"


def test_what_the_link_reader_finds(tmp_path):
    found = read_links(pdf(tmp_path / "a.pdf", ["", ""], **LINKED))
    assert found.addresses == {"https://example.org/a b"} and len(found.inside) == 2 and found.bookmarks == 2


def test_links_that_cannot_be_read(case, monkeypatch):
    def fails(path):
        raise KeyError("/Annots")

    monkeypatch.setattr("docpdf.second.read_links", fails)
    case.kept_libreoffice("couldn't compare the links")


# When it fails

def test_a_failure_keeps_libreoffices_pdf(case):
    case.other.set(pdf=None, exit=4, says=[{"code": 4, "error": "not-docx", "message": "it could not be read"}])
    r = case.kept_libreoffice("it could not be read")
    assert r["error"] is None


def test_a_broken_pdf_keeps_libreoffices(case, tmp_path):
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.7 nothing")
    case.other.set(pdf=tmp_path / "broken.pdf")
    case.kept_libreoffice("can't be read")


def test_a_slow_one_is_stopped(case, monkeypatch):
    monkeypatch.setattr("docpdf.second.LONGEST", 1)
    case.other.set(sleep=30)
    case.kept_libreoffice("took longer than 1 s")


# Versions, and what the user is told

@pytest.fixture
def nowhere(monkeypatch, tmp_path):
    """No f-office anywhere on this computer, whatever is installed."""
    monkeypatch.delenv("DOCPDF_FOFFICE", raising=False)
    monkeypatch.setattr(addon, "folder", lambda: tmp_path / "own")
    monkeypatch.setattr(foffice.shutil, "which", lambda name: None)
    monkeypatch.setattr(foffice.Path, "home", staticmethod(lambda: tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(addon, "build_for_this_computer", lambda: addon.BUILDS["Darwin", "arm64"])


def test_an_untested_version_is_left_alone(case):
    case.other.set(version="0.99.0")
    r = case.not_tried()
    assert any("f-office is installed (0.99.0), but this docpdf was tested with 0.14.0 only" in n for n in r["notes"])


def test_the_hint_comes_once_in_a_run(case, nowhere, tmp_path):
    another = make_docx(tmp_path / "b.docx", [ONE, TWO], stored_pages=2)
    case.run(case.doc, another)
    notes = [" ".join(r["notes"]) for r in case.data["results"]]
    assert "docpdf --add-foffice downloads it (33 MB)" in notes[0] and "--add-foffice" not in notes[1]


def test_no_hint_when_it_would_not_help(case, nowhere, monkeypatch):
    case.libreoffice([line(ONE), line(TWO)])
    assert "f-office" not in " ".join(case.run()["notes"]), "the page count is right"
    case.libreoffice([line(ONE), line(TWO), ""])
    make_docx(case.doc, [ONE + " \u4f60\u597d", TWO], stored_pages=2)
    assert "f-office" not in " ".join(case.run()["notes"]), "it doesn't suit the document"
    make_docx(case.doc, [ONE, TWO], stored_pages=2)
    monkeypatch.setattr(addon, "build_for_this_computer", lambda: None)
    assert "f-office" not in " ".join(case.run()["notes"]), "there's no build for this computer"


def test_switched_off(case, monkeypatch, tmp_path):
    monkeypatch.setenv("DOCPDF_FOFFICE", str(tmp_path / "nowhere"))
    assert "f-office" not in " ".join(case.not_tried()["notes"])


def test_which_copy_is_used(tmp_path, monkeypatch, nowhere):
    old, new = Foffice(tmp_path / "old", "0.9.0"), Foffice(tmp_path / "home" / ".local" / "bin")
    monkeypatch.setattr(foffice.platform, "system", lambda: "Linux")
    monkeypatch.setattr(foffice.shutil, "which", lambda name: str(old.path))
    if new.path.name == "foffice":  # the stand-in has another name on Windows
        engine = foffice.FOffice()
        assert engine.location() == str(new.path) and engine.tested(), "a tested copy goes before the PATH"
    monkeypatch.setattr(foffice.Path, "home", staticmethod(lambda: tmp_path / "empty"))
    engine = foffice.FOffice()
    assert engine.location() == str(old.path) and engine.version() == "0.9.0" and not engine.tested()


def test_engines_lists_both(case, capsys, monkeypatch):
    assert cli.main(["--engines", "--json"]) == cli.EXIT_OK
    rows = json.loads(capsys.readouterr().out)["engines"]
    assert [(r["name"], r["available"]) for r in rows] == [("libreoffice", True), ("foffice", True)]
    assert rows[1]["tested"] and rows[1]["version"] == "0.14.0"
    monkeypatch.setattr("docpdf.engines.LibreOffice.available", lambda self: False)
    assert cli.main(["--engines"]) == cli.EXIT_NO_ENGINE, "f-office alone doesn't count"
    assert cli.main([str(case.doc)]) == cli.EXIT_NO_ENGINE


# --engine foffice

def test_on_request_it_is_the_only_one(case):
    case.other.set(version="0.99.0")
    case.foffice([line(ONE), line(TWO), ""])
    r = case.run("-e", "foffice", case.doc)
    assert r["ok"] and r["engine"] == "foffice" and r["tried"] == [] and r["problems"] == ["the page count differs"]
    assert case.data["engine"] == "foffice"


def test_on_request_with_tracked_changes(case):
    wordxml.docx(case.doc, wordxml.para(wordxml.run(ONE), wordxml.deleted("not at noon")))
    r = case.run("-e", "foffice", case.doc)
    assert not r["ok"] and "tracked changes" in r["error"] and case.other.calls == []


def test_on_request_with_a_file_it_cannot_read(case, tmp_path):
    r = case.run("-e", "foffice", make_rtf(tmp_path / "b.rtf", "hello"))
    assert not r["ok"] and "f-office can't read .rtf files" in r["error"] and case.other.calls == []


def test_on_request_with_a_doc(case, tmp_path):
    (tmp_path / "b.doc").write_bytes(b"\xd0\xcf\x11\xe0 not a real one")
    r = case.run("-e", "foffice", tmp_path / "b.doc")
    assert r["ok"] and any("can't tell whether this document has tracked changes" in n for n in r["notes"])


def test_on_request_but_not_installed(case, nowhere, capsys):
    assert cli.main(["-e", "foffice", str(case.doc)]) == cli.EXIT_NO_ENGINE
    assert "f-office isn't installed" in capsys.readouterr().err


# Fonts: the names in its PDFs say nothing, its messages do

@pytest.mark.parametrize("text, asked, used, same", [
    ("font Calibri is drawn with Celeborn CF 6.27.1, which matches its metrics", "Calibri", "Celeborn CF", True),
    ("font Aptos is drawn with Open Aptos 1.0, which has its layout", "Aptos", "Open Aptos", True),
    ("font Gill Sans MT is drawn with Gill Sans 13.0d1e8 as a fallback", "Gill Sans MT", "Gill Sans", False),
    ("font Arial is drawn with Liberation Sans", "Arial", "Liberation Sans", False),
    ("font Arial is drawn with another font", "Arial", "another font", False),
    ("font Arial is drawn with Open A 7.06, made for Arial 7.06; this target has Arial 5.01, so lines can break in "
     "other places", "Arial", "Open A", False),
])
def test_reading_a_font_message(text, asked, used, same):
    assert foffice.read_font(text) == foffice.Replaced(asked, used, same)


@pytest.mark.parametrize("text", ["font Arial is gone", "font Arial is drawn with X 1.0, which is new to docpdf"])
def test_a_font_message_in_other_words(text):
    assert foffice.read_font(text) is None


def font_message(asked, how):
    return said("font-substituted", f"font {asked} is drawn with {how}")


def test_the_names_in_its_pdf_are_no_swap(case):
    r = case.run()
    assert r["fonts_checked"] and r["unexpected_fonts"] == r["stand_ins"] == r["fonts_not_in_pdf"] == []


def test_a_swap_is_a_warning_but_the_pdf_is_kept(case):
    case.libreoffice([line(ONE), line(TWO), ""], font="Gentium")
    case.other.set(says=[font_message("Liberation Serif", "Gill Sans 13.0 as a fallback")])
    r = case.run()
    assert r["engine"] == "foffice" and r["problems"] == ["fonts were swapped"]
    assert r["unexpected_fonts"] == ["Gill Sans"] and r["fonts_not_in_pdf"] == ["Liberation Serif"]
    assert "Gill Sans instead of Liberation Serif" in r["warnings"][0]


def test_a_swap_loses_to_the_right_font(case):
    case.other.set(says=[font_message("Liberation Serif", "Gill Sans 13.0 as a fallback")])
    case.kept_libreoffice("has the right font, Liberation Serif")


def test_the_font_with_the_same_widths_does_not_lose(case):
    # LibreOffice has the real one here. f-office's stand-in keeps the lines, and the other font is in neither PDF.
    says = [font_message("Liberation Serif", "Celeborn CF 6.27.1, which matches its metrics")]
    body = wordxml.para(wordxml.run(ONE)) + wordxml.PAGE_BREAK
    faraway = '<w:rFonts w:ascii="Faraway" w:hAnsi="Faraway"/>'
    wordxml.docx(case.doc, body + wordxml.para(wordxml.run(TWO, faraway)))
    make_stored(case.doc, 2)
    case.other.set(says=[*says, font_message("Faraway", "Gill Sans 13.0 as a fallback")])
    r = case.run()
    assert r["engine"] == "foffice" and r["unexpected_fonts"] == ["Gill Sans"], r


@pytest.mark.parametrize("element, kept", [("numFmt", False), ("pgNumType", False), ("bottom", True)])
def test_a_number_written_another_way(case, element, kept):
    said = f"the value custom of attribute val of element {element} in part word/numbering.xml is drawn as another value"
    case.other.set(says=[{"warning": "value-not-supported", "message": said}])
    if kept:
        assert case.run()["engine"] == "foffice"
    else:
        case.kept_libreoffice("reported a problem")


@pytest.mark.parametrize("asked, how", [
    ("Liberation Serif", "Celeborn CF 6.27.1, which matches its metrics"), ("Arial", "Liberation Sans"),
    ("Helvetica", "Arial"), ("ArialMT", "Arial"), ("Arial Unicode MS", "Arial 7.0 as a fallback"),
])
def test_a_font_with_the_same_widths_is_a_note(case, asked, how):
    case.other.set(says=[font_message(asked, how)])
    r = case.run()
    assert r["warnings"] == [] and r["stand_ins"][0]["requested"] == asked and r["unexpected_fonts"] == []


def test_a_font_no_words_are_set_in_is_a_note(case):
    box = '<w:rFonts w:ascii="Boxes" w:hAnsi="Boxes" w:eastAsia="Boxes"/>'
    far = '<w:rFonts w:eastAsia="Faraway"/>'
    used = '<w:rFonts w:ascii="Words" w:hAnsi="Words"/>'
    body = wordxml.para(wordxml.run("\u2610", box), wordxml.run(ONE, far)) + wordxml.PAGE_BREAK
    wordxml.docx(case.doc, body + wordxml.para(wordxml.run(TWO, used)))
    make_stored(case.doc, 2)
    case.other.set(says=[font_message(n, "Gill Sans 13.0 as a fallback") for n in ("Boxes", "Faraway")])
    r = case.run()
    assert r["engine"] == "foffice" and r["warnings"] == [], r
    assert sum("uses for no words" in n for n in r["notes"]) == 2
    case.other.set(says=[font_message("Words", "Gill Sans 13.0 as a fallback")])
    assert case.run()["problems"] == ["fonts were swapped"]


@pytest.mark.parametrize("here", [True, False])
def test_a_program_beside_the_documents_is_not_an_installed_one(tmp_path, monkeypatch, here):
    from docpdf import addon, foffice

    program = tmp_path / "foffice"
    program.write_text("")
    monkeypatch.delenv("DOCPDF_FOFFICE", raising=False)
    monkeypatch.setattr(addon, "own_copies", lambda: [])
    monkeypatch.setattr(foffice.shutil, "which", lambda name: str(program))
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path if here else tmp_path / "elsewhere")
    assert (str(program) in foffice._candidates()) is not here
