"""The benchmark script: what it counts, and that a run file never holds words from a document. No converter needed."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "bench"))
import bench_corpus  # noqa: E402

WORDS = "only the document says this"
BUILD = ".1"  # LibreOffice reports a fourth number, which no published file repeats

# A stand-in for docpdf: what it says about a document is in the document.
FAKE = """
import json, sys, time
from pathlib import Path
args = sys.argv[1:]
if "--version" in args:
    print("docpdf 9.9.9")
elif "--engines" in args:
    version = Path(__file__).with_name("libreoffice").read_text()
    print(json.dumps({"engines": [{"name": "foffice", "available": True, "version": "0"},
                                  {"name": "libreoffice", "available": True, "version": version}]}))
else:
    with open(Path(__file__).with_name("calls"), "a") as calls:
        print(*args, file=calls)
    said = json.loads(Path(args[-1]).read_text())
    fails = Path(__file__).with_name("fails")
    if fails.exists() and Path(args[-1]).name in fails.read_text().split():
        said = {"ok": False, "error": "a busy computer"}
    if said == "hang":
        time.sleep(30)
    if said == "update":
        Path(__file__).with_name("libreoffice").write_text("26.8.4")
        said = {"ok": False}
    if said == "crash":
        sys.exit("no JSON")
    out = Path(args[args.index("-o") + 1]) / (Path(args[-1]).stem + ".pdf")
    out.write_text("PDF")
    print(json.dumps({"results": [said]}))
"""


def said(pages, expected=None, fonts=(), warnings=(), problems=(), ok=True):
    return {"ok": ok, "pages": pages, "expected_pages": expected, "unexpected_fonts": list(fonts),
            "warnings": list(warnings), "problems": list(problems)}


# name: (docpdf's answer, pages in Word's PDF)
DOCUMENTS = {
    "same.docx": (dict(said(3, 3), symbol_fonts=[{"used": "C", "characters": "\u2610"}]), 3),
    "caught.docx": (said(4, 3, warnings=["counted 3"], problems=["the page count differs"]), 3),
    "unnoticed.docx": (said(5, 5), 4),
    "false-alarm.docx": (said(2, 1, warnings=["counted 1"], problems=["the page count differs"]), 2),
    "no-word-pdf.docx": (
        said(90, 90, fonts=["A", "B"], warnings=[f'swapped "{WORDS}"'], problems=["fonts were swapped"]), None),
    "failed.docx": (dict(said(None, ok=False), error=WORDS), 1),
    "crashed.docx": ("crash", 1),
    "odd result.docx": ({"ok": True, "pages": 1, "warnings": []}, 1),
}


MACHINE = {"name": "MacBook Pro", "chip": "Apple M5 Pro", "memory_gb": 64}


def add(corpus, name, answer):
    """One more document in the list."""
    source, _, listing, _ = corpus
    (source / name).write_text(json.dumps(answer), encoding="utf-8")
    with open(listing, "a", encoding="utf-8") as fh:
        fh.write(f"{name},{hashlib.sha256((source / name).read_bytes()).hexdigest()},1\n")


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    source, folder = tmp_path / "source", tmp_path / "docs"
    source.mkdir()
    lines = ["document,sha256,word_pages"]
    for name, (answer, pages) in DOCUMENTS.items():
        (source / name).write_text(json.dumps(answer), encoding="utf-8")
        lines.append(f"{name},{hashlib.sha256((source / name).read_bytes()).hexdigest()},{pages or ''}")
    listing = tmp_path / "documents.csv"
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE, encoding="utf-8")
    (tmp_path / "libreoffice").write_text("26.8.3" + BUILD, encoding="utf-8")
    monkeypatch.setattr(bench_corpus, "LISTING", listing)
    monkeypatch.setattr(bench_corpus.bench_conditions, "machine", lambda: dict(MACHINE, os="macOS"))
    return source, folder, listing, [sys.executable, str(fake)]


def test_fetch_keeps_only_what_the_list_names(corpus, capsys):
    source, folder, listing, _ = corpus
    rows = bench_corpus.documents(listing)
    base = source.as_uri() + "/"
    assert bench_corpus.fetch(folder, base, rows) == 0
    assert sorted(p.name for p in folder.iterdir()) == sorted(DOCUMENTS)
    (folder / "same.docx").write_text("changed", encoding="utf-8")
    assert bench_corpus.fetch(folder, base, rows) == 0  # fetched again
    (source / "same.docx").write_text("changed", encoding="utf-8")
    (folder / "same.docx").unlink()
    assert bench_corpus.fetch(folder, base, rows) == 1 and not (folder / "same.docx").exists()
    assert "another SHA-256" in capsys.readouterr().out


def test_fetch_tries_again_after_a_download_that_broke_off(corpus, monkeypatch):
    source, folder, listing, _ = corpus
    opened, tries = bench_corpus.urllib.request.urlopen, []

    def broken(url, timeout):
        tries.append(url)
        if len(tries) == 1:
            raise bench_corpus.http.client.IncompleteRead(b"half")
        return opened(url, timeout=timeout)

    monkeypatch.setattr(bench_corpus.urllib.request, "urlopen", broken)
    monkeypatch.setattr(bench_corpus.time, "sleep", lambda _seconds: None)
    row = [r for r in bench_corpus.documents(listing) if " " in r["name"]][0]
    folder.mkdir()
    assert bench_corpus.fetch_one(source.as_uri() + "/", row, folder) == "fetched"
    assert len(tries) == 2 and tries[0].endswith("odd%20result.docx")


def test_two_documents_with_one_name_are_refused(corpus):
    _, _, listing, _ = corpus
    with open(listing, "a", encoding="utf-8") as fh:
        fh.write("elsewhere/Same.docx,00,1\n")
    with pytest.raises(SystemExit, match="same file name"):
        bench_corpus.documents(listing)


def test_a_run_counts_against_word_and_drops_nothing(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    out = tmp_path / "run.json"
    assert bench_corpus.run(source, out, command, listing, jobs=2) == 0
    text = out.read_text(encoding="utf-8")
    assert WORDS not in text and str(tmp_path) not in text
    kept = json.loads(text)
    assert kept["tool"] == {"docpdf": "9.9.9", "libreoffice": "26.8.3" + BUILD}
    assert [r["document"] for r in kept["documents"]] == list(DOCUMENTS)
    assert kept["figures"] == {
        "documents": 8, "failed": 3, "with_a_word_pdf": 7, "false_page_warnings": 1,
        "same_pages": 28.6,  # 2 of 7: the failed ones count as different
        "caught": 20.0,  # 1 of 5
        "no_warning": 25.0,  # 2 of 8
        "other_fonts": 0.6,  # 3 in 5 PDFs: two swapped, one that drew a symbol
        "seconds": None,  # several at once: not timed
    }
    assert not any("seconds" in r for r in kept["documents"])
    told = capsys.readouterr().err  # why a document failed is printed, since the run file doesn't keep it
    assert WORDS in told and "crashed.docx failed" in told and "no result: no JSON" in told


def test_a_failed_document_gets_one_second_try(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    out, fails = tmp_path / "run.json", tmp_path / "fails"
    fails.write_text("same.docx failed.docx")  # same.docx fails only while this says so
    assert bench_corpus.run(source, out, command, listing, jobs=2) == 0
    before = json.loads(out.read_text(encoding="utf-8"))
    assert before["figures"]["failed"] == 4
    fails.unlink()
    (tmp_path / "calls").unlink()
    assert bench_corpus.main(["--list", str(listing), "again", str(source), str(out), "--command",
                              " ".join(command)]) == 0
    after = json.loads(out.read_text(encoding="utf-8"))
    assert [r["document"] for r in after["documents"]] == list(DOCUMENTS)
    second = {r["document"]: r for r in after["documents"] if r.get("tries") == 2}
    assert set(second) == {"same.docx", "failed.docx", "crashed.docx", "odd result.docx"}
    assert second["same.docx"]["pages"] == 3 and "failed" in second["failed.docx"]
    assert after["figures"]["failed"] == 3 and after["figures"]["same_pages"] == 28.6
    assert [r for r in after["documents"] if "tries" not in r] == [
        r for r in before["documents"] if "failed" not in r]
    assert len((tmp_path / "calls").read_text().splitlines()) == 4 and "second try" in capsys.readouterr().out
    assert bench_corpus.again(source, out, command, listing) == 0  # never a third
    assert len((tmp_path / "calls").read_text().splitlines()) == 4


def test_a_command_keeps_its_windows_path():
    assert bench_corpus.words(r'"C:\Program Files\docpdf.exe" --x', windows=True) == [r"C:\Program Files\docpdf.exe", "--x"]
    assert bench_corpus.words(r"/opt/my\ tools/docpdf --x", windows=False) == ["/opt/my tools/docpdf", "--x"]


@pytest.mark.parametrize("why", ["timed", "another LibreOffice", "another list", "a changed document"])
def test_no_second_try_that_would_mix_two_runs(corpus, tmp_path, monkeypatch, why):
    source, _, listing, command = corpus
    monkeypatch.setattr(bench_corpus.bench_conditions, "Recorder", FakeRecorder)
    out = tmp_path / "run.json"
    assert bench_corpus.run(source, out, command, listing, jobs=1 if why == "timed" else 2) == 0
    before = out.read_bytes()
    if why == "another LibreOffice":
        (tmp_path / "libreoffice").write_text("26.8.4")
    elif why == "another list":
        add(corpus, "new.docx", said(1))
    elif why == "a changed document":
        (source / "failed.docx").write_text(json.dumps(said(1)), encoding="utf-8")
    assert bench_corpus.again(source, out, command, listing) == 2
    assert out.read_bytes() == before


def test_a_missing_or_changed_document_stops_the_run(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    (source / "same.docx").unlink()
    (source / "caught.docx").write_text(json.dumps(said(3, 3)), encoding="utf-8")
    assert bench_corpus.run(source, tmp_path / "run.json", command, listing) == 2
    assert "2 of 8 documents" in capsys.readouterr().err and not (tmp_path / "run.json").exists()


def test_a_run_is_void_when_libreoffice_changes_under_it(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    add(corpus, "update.docx", "update")
    assert bench_corpus.run(source, tmp_path / "run.json", command, listing, jobs=2) == 1
    assert "26.8.4" in capsys.readouterr().err and not (tmp_path / "run.json").exists()


def test_a_docpdf_that_hangs_is_a_failure(corpus, tmp_path, monkeypatch):
    source, _, listing, command = corpus
    add(corpus, "hang.docx", "hang")
    monkeypatch.setattr(bench_corpus, "TIMEOUT", 1)
    monkeypatch.setattr(bench_corpus, "GRACE", 1)
    result = bench_corpus.convert(command, source / "hang.docx", tmp_path)
    assert result["failed"] == "docpdf hung" and 2 <= result["seconds"] < 20
    assert "--timeout 1 " in (tmp_path / "calls").read_text()
    assert all("--engine libreoffice " in call for call in (tmp_path / "calls").read_text().splitlines())


def test_seconds_come_from_all_documents_or_none():
    records = [{"word_pages": 1, "pages": 1, "warnings": 0, "page_warning": False, "other_fonts": 0, "seconds": s}
               for s in (1.0, 2.0)]
    assert bench_corpus.figures(records)["seconds"] == 1.5
    del records[0]["seconds"]
    assert bench_corpus.figures(records)["seconds"] is None


class FakeRecorder:
    """A finished recording, so the test doesn't watch this computer for minutes."""

    clean = True

    def __init__(self, **_):
        pass

    def baseline(self, _seconds):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def result(self, work):
        return {"schema": 1, "clean": self.clean, "not_clean": [] if self.clean else ["something else was running"],
                "machine": MACHINE,
                "start": {"time": "2026-12-23T10:11:12+00:00"}, "work": work}


@pytest.mark.parametrize("clean", [True, False])
def test_publishing_a_timed_run(corpus, tmp_path, monkeypatch, clean):
    source, _, listing, command = corpus
    monkeypatch.setattr(bench_corpus.bench_conditions, "Recorder", FakeRecorder)
    monkeypatch.setattr(FakeRecorder, "clean", clean)
    out, root = tmp_path / "run.json", tmp_path / "repo"
    assert bench_corpus.run(source, out, command, listing) == 0
    calls = (tmp_path / "calls").read_text().splitlines()
    assert len(calls) == len(DOCUMENTS) + 1 and calls[0] == calls[1]  # the first one only warms LibreOffice up
    assert json.loads(out.read_text(encoding="utf-8"))["figures"]["seconds"] > 0
    (root / "docs").mkdir(parents=True)
    page = root / "docs/benchmarks.md"
    page.write_text("# Benchmarks\n\n<!-- bench-history:start -->\n<!-- bench-history:end -->\n\n"
                    f"{bench_corpus.START}\n{bench_corpus.END}\n\nThe end.\n", encoding="utf-8")
    for _ in range(2):  # the same run again replaces its entry
        assert bench_corpus.publish(out, root) == 0
    history = json.loads((root / "docs/benchmarks/history.json").read_text(encoding="utf-8"))
    assert len(history["entries"]) == 1
    published = history["entries"][0]
    assert published["version"] == "9.9.9" and published["variant"] == "libreoffice-26.8.3"
    assert published["mac"] == {"id": "macbook-pro-m5-pro", "description": "MacBook Pro, Apple M5 Pro, 64 GB"}
    assert ("seconds" in published["metrics"]) is clean
    assert published["metrics"]["caught"]["value"] == 20.0
    run_file = (root / published["run"]).read_text(encoding="utf-8")
    assert "10:11" not in run_file and WORDS not in run_file
    assert (root / "docs/benchmarks/history.svg").exists()
    text = page.read_text(encoding="utf-8")
    assert "**docpdf 9.9.9 with LibreOffice 26.8.3**" in text and "Same number of pages as Word's PDF" in text
    assert text.endswith("The end.\n")
    assert bench_corpus.conditions(root, check=True) == 0
    page.write_text(text.replace("**docpdf 9.9.9 with", "**docpdf 9.9.8 with"), encoding="utf-8")
    assert bench_corpus.conditions(root, check=True) == 1


@pytest.mark.parametrize("by", ["option", "environment"])
def test_a_sensor_reader_needs_a_name_for_the_page(corpus, tmp_path, monkeypatch, capsys, by):
    """The recorder names the command itself when it gets no label, and a command has a folder in it."""
    source, _, listing, command = corpus
    reader = f"{sys.executable} -c pass"
    if by == "environment":
        monkeypatch.setenv("BENCH_CONDITIONS_SENSORS", reader)
    sensors = reader if by == "option" else None
    out = tmp_path / "run.json"
    assert bench_corpus.run(source, out, command, listing, sensors=sensors) == 2
    assert "--sensors-label" in capsys.readouterr().err and not out.exists() and not (tmp_path / "calls").exists()
    recorders = []

    class Kept(bench_corpus.bench_conditions.Recorder):
        def __init__(self, **given):
            super().__init__(**given)
            recorders.append(self)

        def baseline(self, _seconds):
            raise KeyboardInterrupt

    monkeypatch.setattr(bench_corpus.bench_conditions, "Recorder", Kept)
    with pytest.raises(KeyboardInterrupt):
        bench_corpus.run(source, out, command, listing, sensors=sensors, sensors_label="the computer's own sensors")
    assert (recorders[0].sensors, recorders[0].sensors_label) == (reader, "the computer's own sensors")


def test_each_published_run_keeps_its_own_file(corpus, tmp_path):
    source, _, listing, command = corpus
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "docs/benchmarks.md").write_text(
        f"<!-- bench-history:start -->\n<!-- bench-history:end -->\n{bench_corpus.START}\n{bench_corpus.END}\n")
    for version in ("26.8.3", "24.2.7"):
        (tmp_path / "libreoffice").write_text(version + BUILD)
        assert bench_corpus.run(source, tmp_path / "run.json", command, listing, jobs=2) == 0
        assert bench_corpus.publish(tmp_path / "run.json", root) == 0
    entries = json.loads((root / "docs/benchmarks/history.json").read_text(encoding="utf-8"))["entries"]
    linked = [json.loads((root / e["run"]).read_text(encoding="utf-8"))["tool"]["libreoffice"] for e in entries]
    assert linked == ["26.8.3", "24.2.7"]


def test_only_a_run_over_the_whole_list_is_published(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    other = tmp_path / "other.csv"
    listed = listing.read_text(encoding="utf-8")
    other.write_text(listed.replace("no-word-pdf.docx", "./no-word-pdf.docx"), encoding="utf-8")
    for some in (dict(listing=listing, limit=2), dict(listing=other)):
        assert bench_corpus.run(source, tmp_path / "run.json", command, jobs=2, **some) == 0
        assert bench_corpus.publish(tmp_path / "run.json", tmp_path / "repo") == 2
    assert "isn't a run over all of" in capsys.readouterr().err and not (tmp_path / "repo").exists()


def test_the_shared_scripts_are_there():
    for name in ("bench_conditions.py", "bench_history.py"):
        assert (REPO / "scripts" / name).is_file()
