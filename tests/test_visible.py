"""Text that is in the PDF but off the page, or under a picture or a filled area."""

from __future__ import annotations

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

from conftest import make_docx
from docpdf import cli, visible
from docpdf.visible import hidden_paragraphs, read_visible
from standins import libreoffice_makes, line, pdf

WORDS = "Lantern"
COVER = "q 200 0 0 40 60 690 cm /P0 Do Q\n"
FILL = "1 g 60 690 200 40.0 re f\n"


def seen(tmp_path, content, **more):
    every, shown = read_visible(pdf(tmp_path / "a.pdf", [content], **more))
    assert "lantern" in every
    return "lantern" in shown


@pytest.mark.parametrize("x, y, shown", [
    (72, 700, True), (72, -40, False), (72, 900, False), (700, 700, False), (-200, 700, False),
])
def test_text_off_the_page(tmp_path, x, y, shown):
    assert seen(tmp_path, line(WORDS, x, y)) is shown


def test_the_visible_part_of_a_cropped_page_counts(tmp_path):
    from pypdf.generic import RectangleObject

    writer = PdfWriter(clone_from=pdf(tmp_path / "a.pdf", [line(WORDS)]))
    writer.pages[0].cropbox = RectangleObject((0, 0, 595, 600))
    writer.write(tmp_path / "cropped.pdf")
    assert read_visible(tmp_path / "cropped.pdf") == ("lantern", "")


@pytest.mark.parametrize("cover", [
    COVER, FILL, "0.5 g 60 690 m 260 690 l 260 730 l 60 730 l h f\n",
    "160 690 m 60 690 l 60 730 l 260 730 l 260 690 l 160 690 l h f*\n",  # as LibreOffice draws a box
    "60 690 200 40.0 re 300 300 50 50 re f\n",
    "q 50 600 300 200.0 re W n 60 690 200 40.0 re f Q\n",
])
def test_what_is_drawn_later_covers(tmp_path, cover):
    assert not seen(tmp_path, line(WORDS) + cover, pictures=1)
    assert seen(tmp_path, cover + line(WORDS), pictures=1), "a background doesn't"


@pytest.mark.parametrize("cover", [
    "60 690 200 40.0 re S\n",  # only an outline
    "60 690 m 160 690 l 260 730 l 160 730 l h f\n",  # a slanted shape covers less than its box
    "60 699 200 2 re f\n",  # a line through the words
    "q 0 0 10 10 re W n 60 690 200 40.0 re f Q\n",  # clipped to a corner
    "/Pattern cs /Dots scn 60 690 200 40.0 re f\n",  # may have gaps
    "40 670 240 80.0 re 60 690 200 40.0 re f*\n",  # a frame
    "60 690 m 260 730 l 260 690 l 60 730 l h f\n",  # crosses itself
    "60 690 m 260 690 l 260 730 l 60 730 60 730 60 690 c h f\n",  # a curve that leaves out a corner
    "q 160 600 m 300 710 l 160 800 l 20 710 l h W n 60 690 200 40.0 re f Q\n",  # a clip of another shape
    "q 5 600 300 200.0 re 10 610 280 180.0 re W* n 60 690 200 40.0 re f Q\n",
    "/Half gs 60 690 200 40.0 re f\n",
    "/Mixed gs 60 690 200 40.0 re f\n",
    "/Faded gs 60 690 200 40.0 re f\n",
])
def test_what_does_not_cover(tmp_path, cover):
    states = {"Half": {"ca": FloatObject(0.5)}, "Mixed": {"BM": NameObject("/Multiply")},
              "Faded": {"SMask": NameObject("/Soft")}}
    assert seen(tmp_path, line(WORDS) + cover, states=states)


def test_a_transparent_picture_does_not_cover(tmp_path):
    assert seen(tmp_path, line(WORDS) + COVER, pictures=1, transparent=True)


def test_settings_end_with_the_part_they_were_made_for(tmp_path):
    states = {"Half": {"ca": FloatObject(0.5)}}
    assert not seen(tmp_path, line(WORDS) + "q /Half gs Q " + FILL, states=states)


def test_text_in_a_drawing_stands_where_the_drawing_is(tmp_path):
    # f-office draws whole pages this way, upside down, and a reading that forgets the drawing's place is wrong.
    moved = [(line(WORDS, 72, 700), {"Matrix": (1, 0, 0, 1, 0, -800)})]
    flipped = [("BT /F1 12 Tf 1 0 0 -1 72 142 Tm (Lantern) Tj ET", {"Matrix": (1, 0, 0, -1, 0, 842)})]
    assert not seen(tmp_path, "/X0 Do\n", forms=moved)
    assert seen(tmp_path, "/X0 Do\n", forms=flipped)
    assert not seen(tmp_path, "/X0 Do\n" + FILL, forms=flipped)


def test_words_are_followed_along_the_line(tmp_path):
    # 40 letters of 6 points each: the first stand on the page, the last beyond its edge.
    every, shown = read_visible(pdf(tmp_path / "a.pdf", [line("a" * 20 + "b" * 20, 475)]))
    assert every == "a" * 20 + "b" * 20 and shown == "a" * 20


def test_a_file_that_draws_without_end_is_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(visible, "_MOST", 50)
    with pytest.raises(ValueError):
        read_visible(pdf(tmp_path / "a.pdf", [line(WORDS) * 20]))


def test_docpdf_warns(tmp_path, capsys, monkeypatch):
    words = "The harbour office opens again on Monday"
    doc = make_docx(tmp_path / "a.docx", ["A notice for the crew", words], stored_pages=2)
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("A notice for the crew"), line(words, 72, -60)]))
    code = cli.main(["--strict", str(doc)])
    out = capsys.readouterr().out
    assert code == cli.EXIT_CHECK
    assert f'can\'t be seen there: "{words}"' in out and "isn't in the PDF" not in out


def test_missing_text_is_not_reported_twice(tmp_path, monkeypatch):
    doc = make_docx(tmp_path / "a.docx", ["A notice for the crew", "The harbour office opens again"], stored_pages=2)
    made = pdf(tmp_path / "lo.pdf", [line("A notice for the crew"), line("Something else altogether", 72, -60)])
    result = cli.Result(source=str(doc))
    cli._check_content(result, doc, made)
    assert result.missing_text and result.hidden_text == [] and result.hidden_text_checked
    assert result.problems == ["text is missing"]


def test_what_the_two_readings_disagree_about(tmp_path):
    made = pdf(tmp_path / "a.pdf", [line(WORDS, 72, -60)])
    assert hidden_paragraphs([[WORDS]], "lantern", made) == [[WORDS]]
    assert hidden_paragraphs([[WORDS]], "", made) == [], "the missing-text check has reported that already"
    assert hidden_paragraphs([["Harbour bell"]], "harbourbell", made) == [], "in a font this reading can't read"


def test_a_walk_that_fails_is_not_a_clean_bill(tmp_path, monkeypatch):
    doc = make_docx(tmp_path / "a.docx", ["A notice for the crew"], stored_pages=1)
    made = pdf(tmp_path / "lo.pdf", [line("A notice for the crew")])
    monkeypatch.setattr(visible, "_MOST", 3)
    result = cli.Result(source=str(doc))
    cli._check_content(result, doc, made)
    assert result.text_checked and not result.hidden_text_checked and result.problems == []
    assert any("couldn't check whether some of the text is off the page" in note for note in result.notes)


@pytest.mark.parametrize("state, covers", [("", True), ("/Half gs ", False), ("/Faded gs ", False)])
def test_a_drawing_is_as_see_through_as_its_whole(tmp_path, state, covers):
    states = {"Half": {"ca": FloatObject(0.5)}, "Faded": {"SMask": NameObject("/Soft")}}
    path = pdf(tmp_path / "a.pdf", [line(WORDS) + state + "/Box Do\n"], states=states)
    writer = PdfWriter(clone_from=path)
    box = DecodedStreamObject()
    box.set_data(b"/Solid gs 60 690 200 40.0 re f")
    solid = DictionaryObject({NameObject("/ca"): FloatObject(1), NameObject("/SMask"): NameObject("/None")})
    box.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject(map(FloatObject, (0, 0, 595, 842))),
        NameObject("/Resources"): DictionaryObject(
            {NameObject("/ExtGState"): DictionaryObject({NameObject("/Solid"): solid})}
        ),
    })
    resources = writer.pages[0]["/Resources"].get_object()
    resources[NameObject("/XObject")] = DictionaryObject({NameObject("/Box"): writer._add_object(box)})
    writer.write(path)
    assert ("lantern" in read_visible(path)[1]) is not covers
