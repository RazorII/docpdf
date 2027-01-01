"""End-to-end tests through the CLI. Converting tests need LibreOffice and skip without it."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import warnings

import pytest

import wordxml
from conftest import make_docx, make_rtf
from docpdf import cli
from docpdf.engines import EngineError, LibreOffice


def run(args, capsys):
    code = cli.main([str(a) for a in args])
    out = capsys.readouterr()
    return code, out.out, out.err


def run_json(args, capsys):
    code, out, _ = run(["--json", *args], capsys)
    return code, json.loads(out)


def test_missing_file_fails(tmp_path, capsys, libreoffice):
    code, data = run_json([tmp_path / "nope.docx"], capsys)
    assert code == cli.EXIT_FAILED
    assert data["results"][0]["error"] == "file not found."


def test_a_star_stands_for_files_on_windows(tmp_path, monkeypatch):
    for name in ("b.docx", "a.docx", "[1] c.docx", "~$a.docx", ".d.docx", "e.txt"):
        (tmp_path / name).touch()
    star, one, none = tmp_path / "*.docx", tmp_path / "[1] ?.docx", tmp_path / "*.odt"
    monkeypatch.setattr(cli.platform, "system", lambda: "Windows")
    assert [p.name for p in cli._filled_in([star])] == ["[1] c.docx", "a.docx", "b.docx"]
    assert [p.name for p in cli._filled_in([one])] == ["[1] c.docx"]
    assert cli._filled_in([none, tmp_path / "b.docx"]) == [none, tmp_path / "b.docx"]
    monkeypatch.setattr(cli.platform, "system", lambda: "Linux")
    assert cli._filled_in([star]) == [star]  # a shell there leaves a star only where nothing fits


@pytest.mark.skipif(os.name != "nt", reason="the shells on other systems fill in the names")
def test_a_star_from_powershell(tmp_path, libreoffice):
    for name in ("a.docx", "b.docx"):
        make_docx(tmp_path / name, ["Some words"], stored_pages=1)
    line = f"& '{sys.executable}' -m docpdf *.docx -o pdfs"
    done = subprocess.run(["powershell", "-NoProfile", "-Command", line], cwd=tmp_path, capture_output=True, text=True)
    assert sorted(p.name for p in (tmp_path / "pdfs").glob("*")) == ["a.pdf", "b.pdf"], done.stdout + done.stderr


def test_unsupported_type_fails(tmp_path, capsys, libreoffice):
    f = tmp_path / "notes.txt"
    f.write_text("hi")
    code, data = run_json([f], capsys)
    assert code == cli.EXIT_FAILED
    assert "not a supported document type" in data["results"][0]["error"]


def test_converts_docx_and_page_count_matches(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "three pages é.docx", ["one", "two", "three"], stored_pages=3)
    code, data = run_json([doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK, r
    assert r["ok"] and r["pages"] == 3 and r["expected_pages"] == 3
    assert r["warnings"] == []
    assert (tmp_path / "three pages é.pdf").exists()


def test_page_count_mismatch_warns_and_strict_fails(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one", "two"], stored_pages=5)
    code, data = run_json(["--strict", doc], capsys)
    assert code == cli.EXIT_CHECK
    assert "counted 5 pages" in data["results"][0]["warnings"][0]


def test_a_page_count_that_cannot_be_right_is_a_note(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one", "two", "three"], stored_pages=1)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK and r["pages"] == 3 and r["expected_pages"] is None
    assert r["warnings"] == r["problems"] == []
    assert "The page count wasn't checked: the file says 1 page, but has 2 page breaks." in " ".join(r["notes"])


def test_a_page_count_that_was_not_checked_is_said(tmp_path, capsys, libreoffice):
    for doc, said in (
        (make_docx(tmp_path / "a.docx", ["one"]), "found no saved page count"),
        (make_rtf(tmp_path / "b.rtf", "one"), "can't do that for .rtf files"),
    ):
        code, data = run_json(["--strict", doc], capsys)
        r = data["results"][0]
        assert code == cli.EXIT_OK and r["expected_pages"] is None and r["warnings"] == []
        assert [said in n for n in r["notes"] if "page count" in n] == [True], r["notes"]


def test_a_doubtful_page_count_that_fits_needs_no_note(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one"], stored_pages=1, stored_words=5000)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK and r["expected_pages"] == r["pages"] == 1
    assert "page count" not in " ".join(r["notes"])


def test_missing_font_is_flagged(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["hello"], font="Docpdf Nonexistent Sans", stored_pages=1)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_CHECK, r
    assert r["unexpected_fonts"], r
    assert "Docpdf Nonexistent Sans" in r["fonts_not_in_pdf"]


@pytest.mark.skipif(platform.system() == "Linux", reason="Georgia ships with macOS and Windows, not Linux runners")
def test_system_font_is_used_not_substituted(tmp_path, capsys, libreoffice):
    # Guards the macOS headless font trap: without the macOS renderer,
    # LibreOffice can't see /System/Library/Fonts and swaps Georgia out.
    doc = make_docx(tmp_path / "g.docx", ["Georgia text"], font="Georgia", stored_pages=1)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK, r
    assert r["unexpected_fonts"] == []


def test_a_symbol_from_another_font_is_a_note_not_a_swap(tmp_path, capsys, libreoffice):
    # The box and the star are in few text fonts, so LibreOffice takes them from another one. Which one differs from
    # computer to computer, and now and then from run to run.
    doc = make_docx(tmp_path / "box.docx", ["\u2610 Yes \u2605"], font="Liberation Serif", stored_pages=1)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK, r
    assert r["unexpected_fonts"] == [] and r["warnings"] == []
    drawn = "".join(f["characters"] for f in r["symbol_fonts"])
    assert {"\u2610", "\u2605"} <= set(drawn) and not any(c.isalnum() for c in drawn), r["symbol_fonts"]
    assert len([n for n in r["notes"] if "stands in for" in n]) == len(r["symbol_fonts"])


@pytest.mark.parametrize("words", ["Lantern", "_" * 40, " " * 40 + "900", "\u00a7"])
def test_a_little_text_in_a_missing_font_is_still_a_swap(tmp_path, capsys, libreoffice, words):
    # A line to sign on and a gap have another width in another font, and a sign can be another picture.
    missing = '<w:rFonts w:ascii="Docpdf Nonexistent Sans" w:hAnsi="Docpdf Nonexistent Sans"/>'
    body = wordxml.para(wordxml.run("The gate stays open. "), wordxml.run(words, missing))
    doc = wordxml.docx(tmp_path / "word.docx", body)
    wordxml.change_parts(doc, lambda name, xml: xml.replace("Liberation Serif", "Liberation Mono"))
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_CHECK, r
    assert r["unexpected_fonts"] and r["symbol_fonts"] == []


def test_a_character_the_terminal_lacks_stops_nothing(tmp_path, libreoffice):
    # Windows gives a pipe an encoding without the check box that the note names.
    docs = [make_docx(tmp_path / f"{n}.docx", ["\u2610 Yes"], font="Liberation Serif") for n in ("one", "two")]
    done = subprocess.run([sys.executable, "-m", "docpdf", *map(str, docs)], capture_output=True, text=True,
                          env={**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert done.returncode == cli.EXIT_OK, done.stderr
    assert "\\u2610" in done.stdout and "two.pdf" in done.stdout


def test_calibri_stand_in_is_a_note_not_a_warning(tmp_path, capsys, libreoffice):
    # Without Calibri, LibreOffice uses Carlito, which has Calibri's letter
    # widths. That keeps the layout, so it's a note and --strict still passes.
    # (Windows ships Calibri, so there the original is simply used.)
    doc = make_docx(tmp_path / "c.docx", ["Calibri text"], font="Calibri", stored_pages=1)
    code, data = run_json(["--strict", doc], capsys)
    r = data["results"][0]
    assert code == cli.EXIT_OK, r
    assert r["unexpected_fonts"] == []
    assert r["stand_ins"] in ([], [{"requested": "Calibri", "used": "Carlito"}])
    assert bool(r["stand_ins"]) == bool(r["notes"])


def test_refuses_to_overwrite_then_overwrites(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one"], stored_pages=1)
    existing = tmp_path / "a.pdf"
    existing.write_bytes(b"keep me")
    code, data = run_json([doc], capsys)
    assert code == cli.EXIT_FAILED and "already exists" in data["results"][0]["error"]
    assert existing.read_bytes() == b"keep me"
    code, data = run_json(["--overwrite", doc], capsys)
    assert code == cli.EXIT_OK
    assert existing.read_bytes().startswith(b"%PDF")


def test_outdir(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one"], stored_pages=1)
    out = tmp_path / "pdfs" / "nested"
    code, _ = run_json(["-o", out, doc], capsys)
    assert code == cli.EXIT_OK
    assert (out / "a.pdf").exists() and not (tmp_path / "a.pdf").exists()


def test_rtf_odt_and_doc(tmp_path, capsys, libreoffice):
    rtf = make_rtf(tmp_path / "r.rtf", "hello")
    made = []
    for fmt in ("odt", "doc"):
        src = make_docx(tmp_path / f"as-{fmt}.docx", ["one", "two"], stored_pages=2)
        profile = tmp_path / f"profile-{fmt}"
        subprocess.run(
            libreoffice._command(profile, ["--convert-to", fmt, "--outdir", str(tmp_path / fmt), str(src)]),
            check=True,
            capture_output=True,
            timeout=180,
        )
        made.append(tmp_path / fmt / f"as-{fmt}.{fmt}")
    code, data = run_json(["-o", tmp_path / "out", rtf, *made], capsys)
    assert code == cli.EXIT_OK, data
    pages = {r["source"].rsplit(".", 1)[1]: r["pages"] for r in data["results"]}
    assert pages == {"rtf": 1, "odt": 2, "doc": 2}
    doc = next(r for r in data["results"] if r["source"].endswith(".doc"))
    assert not doc["fonts_checked"]
    assert any("can't read which fonts a binary .doc asks for" in n for n in doc["notes"]), doc["notes"]


def test_times_and_courier_are_stand_ins_not_swaps(tmp_path, capsys, libreoffice):
    # Pages and TextEdit ask for "Times"; LibreOffice's macOS renderer can't use the Mac's own Times or Courier
    # (tdf#151883) and draws Liberation Serif and Liberation Mono, which have the same letter widths. On a Mac that's
    # never a swap, and the note doesn't claim they're missing.
    rtf = tmp_path / "tc.rtf"
    rtf.write_text(
        "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\froman Times;}{\\f1\\fmodern Courier;}}"
        "\\f0\\fs24 Times text\\par \\f1 Courier text\\par}",
        encoding="ascii",
    )
    code, data = run_json(["--strict", rtf], capsys)
    r = data["results"][0]
    assert r["ok"], r
    assert {s["requested"] for s in r["stand_ins"]} <= {"Times", "Courier"}, r["stand_ins"]
    if sys.platform == "darwin":
        # Ubuntu's runner picks other fonts for Times and Courier (a swap warning there, as before 0.1.8), so the
        # no-swap promise is the Mac's, where LibreOffice's choice is known: Liberation Serif and Liberation Mono.
        assert code == cli.EXIT_OK and r["unexpected_fonts"] == [], (r["unexpected_fonts"], r["warnings"])
        notes = [n for n in r["notes"] if "stood in" in n]
        assert len(notes) == len(r["stand_ins"]), r["notes"]
        assert all(" is on this Mac, but LibreOffice can't use it" in n for n in notes), notes
    else:
        # Not a failure: it tells the next CI run's warnings summary which fonts this LibreOffice used for Times and
        # Courier, so the no-swap promise can be extended to it once that's known.
        warnings.warn(f"Times and Courier on {sys.platform}: unexpected_fonts={r['unexpected_fonts']!r}, "
                      f"stand_ins={r['stand_ins']!r}, warnings={r['warnings']!r}", UserWarning, stacklevel=1)


def test_several_files_one_bad(tmp_path, capsys, libreoffice):
    good = make_docx(tmp_path / "good.docx", ["one"], stored_pages=1)
    code, data = run_json([good, tmp_path / "missing.docx"], capsys)
    assert code == cli.EXIT_FAILED
    assert [r["ok"] for r in data["results"]] == [True, False]


def test_human_output(tmp_path, capsys, libreoffice):
    doc = make_docx(tmp_path / "a.docx", ["one", "two"], stored_pages=4)
    code, out, _ = run([doc], capsys)
    assert code == cli.EXIT_OK
    assert out.startswith("WARN  a.docx") and "counted 4 pages" in out


def test_engines_listing(capsys, libreoffice):
    code, out, _ = run(["--engines"], capsys)
    assert code == cli.EXIT_OK and "LibreOffice" in out


def test_no_engine(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "_pick_engine", lambda name: None)
    code, data = run_json([tmp_path / "a.docx"], capsys)
    assert code == cli.EXIT_NO_ENGINE and "No converter found" in data["error"]


def test_macos_falls_back_when_renderer_cannot_start(monkeypatch, tmp_path):
    monkeypatch.setattr("docpdf.engines.platform.system", lambda: "Darwin")
    engine = LibreOffice()
    engine._soffice = "soffice"
    calls = []

    def fake_convert(src, workdir, timeout, env):
        calls.append(env.get("SAL_USE_VCLPLUGIN"))
        if len(calls) == 1:
            raise EngineError("LibreOffice didn't produce a PDF (exit code 134).")
        return workdir / "document.pdf"

    monkeypatch.setattr(engine, "_convert", fake_convert)
    engine.convert(tmp_path / "document.docx", tmp_path, 10)
    assert calls == ["osx", "svp"]
    assert "plain headless renderer" in engine.note


def test_module_entry_point():
    out = subprocess.run([sys.executable, "-m", "docpdf", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.startswith("docpdf ")
