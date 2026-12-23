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

# A stand-in for docpdf: what it says about a document is in the document.
FAKE = """
import json, sys, time
from pathlib import Path
args = sys.argv[1:]
if "--version" in args:
    print("docpdf 9.9.9")
elif "--engines" in args:
    print(json.dumps({"engines": [{"available": False, "version": None}, {"available": True, "version": "26.8.3"}]}))
else:
    said = json.loads(Path(args[-1]).read_text())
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
    "same.docx": (said(3, 3), 3),
    "caught.docx": (said(4, 3, warnings=["counted 3"], problems=["the page count differs"]), 3),
    "unnoticed.docx": (said(5, 5), 4),
    "false-alarm.docx": (said(2, 1, warnings=["counted 1"], problems=["the page count differs"]), 2),
    "no-word-pdf.docx": (
        said(90, 90, fonts=["A", "B"], warnings=[f'swapped "{WORDS}"'], problems=["fonts were swapped"]), None),
    "failed.docx": (dict(said(None, ok=False), error=WORDS), 1),
    "crashed.docx": ("crash", 1),
}


@pytest.fixture
def corpus(tmp_path):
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


def test_a_run_counts_against_word_and_drops_nothing(corpus, tmp_path):
    source, _, listing, command = corpus
    out = tmp_path / "run.json"
    assert bench_corpus.run(source, out, command, bench_corpus.documents(listing), jobs=2) == 0
    text = out.read_text(encoding="utf-8")
    assert WORDS not in text and str(tmp_path) not in text
    kept = json.loads(text)
    assert kept["tool"] == {"docpdf": "9.9.9", "libreoffice": "26.8.3"}
    assert [r["document"] for r in kept["documents"]] == list(DOCUMENTS)
    assert kept["figures"] == {
        "documents": 7, "failed": 2, "with_a_word_pdf": 6, "false_page_warnings": 1,
        "same_pages": 33.3,  # 2 of 6: the failed ones count as different
        "caught": 25.0,  # 1 of 4
        "no_warning": 28.6,  # 2 of 7
        "swapped_fonts": 0.4,  # 2 in 5 PDFs
        "seconds": None,  # several at once: not timed
    }
    assert not any("seconds" in r for r in kept["documents"])


def test_a_missing_document_stops_the_run(corpus, tmp_path, capsys):
    source, _, listing, command = corpus
    (source / "same.docx").unlink()
    assert bench_corpus.run(source, tmp_path / "run.json", command, bench_corpus.documents(listing)) == 2
    assert "1 of 7 documents" in capsys.readouterr().err and not (tmp_path / "run.json").exists()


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
                "machine": {"name": "MacBook Pro", "chip": "Apple M5 Pro", "memory_gb": 64},
                "start": {"time": "2026-12-23T10:11:12+00:00"}, "work": work}


@pytest.mark.parametrize("clean", [True, False])
def test_publishing_a_timed_run(corpus, tmp_path, monkeypatch, clean):
    source, _, listing, command = corpus
    monkeypatch.setattr(bench_corpus.bench_conditions, "Recorder", FakeRecorder)
    monkeypatch.setattr(FakeRecorder, "clean", clean)
    out, root = tmp_path / "run.json", tmp_path / "repo"
    assert bench_corpus.run(source, out, command, bench_corpus.documents(listing)) == 0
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
    assert published["metrics"]["caught"]["value"] == 25.0
    run_file = (root / published["run"]).read_text(encoding="utf-8")
    assert "10:11" not in run_file and WORDS not in run_file
    assert (root / "docs/benchmarks/history.svg").exists()
    text = page.read_text(encoding="utf-8")
    assert "**docpdf 9.9.9 with LibreOffice 26.8.3**" in text and "Same number of pages as Word's PDF" in text
    assert text.endswith("The end.\n")
    assert bench_corpus.conditions(root, check=True) == 0
    page.write_text(text.replace("**docpdf 9.9.9 with", "**docpdf 9.9.8 with"), encoding="utf-8")
    assert bench_corpus.conditions(root, check=True) == 1


def test_the_shared_scripts_are_there():
    for name in ("bench_conditions.py", "bench_history.py"):
        assert (REPO / "scripts" / name).is_file()
