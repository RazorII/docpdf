"""Ctrl-C, a request to end, and folders docpdf can't write to."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest

from conftest import make_docx
from docpdf import cli
from standins import libreoffice_makes, line, pdf

WAITS = """
import os, signal, sys
from pathlib import Path
from docpdf import cli, engines
signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell's background job starts with Ctrl-C ignored
class Slow(engines.LibreOffice):
    def available(self): return True
    def convert(self, src, workdir, timeout):
        code = "import os,sys,time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
        engines.run_apart([sys.executable, "-c", code, sys.argv[1]], dict(os.environ), 60)
cli._pick_engine = lambda name: Slow()
sys.exit(cli.main([sys.argv[2]]))
"""


def gone(pid):
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.skipif(os.name != "posix", reason="signals")
@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_the_converter_stops_too(tmp_path, number):
    doc = make_docx(tmp_path / "a.docx", ["Some words"])
    (tmp_path / "tmp").mkdir()
    note = tmp_path / "pid"
    env = dict(os.environ, TMPDIR=str(tmp_path / "tmp"))
    run = subprocess.Popen([sys.executable, "-c", WAITS, str(note), str(doc)], env=env, stderr=subprocess.PIPE, text=True)
    for _ in range(400):
        if note.exists() and note.read_text():
            break
        time.sleep(0.05)
    run.send_signal(number)
    said = run.communicate(timeout=20)[1]
    assert run.returncode == cli.EXIT_STOPPED and said == "docpdf: stopped.\n"
    assert gone(int(note.read_text())) and list((tmp_path / "tmp").iterdir()) == []


def test_a_pdf_that_cannot_be_written_is_a_message(tmp_path, monkeypatch, capsys):
    doc = make_docx(tmp_path / "a.docx", ["Some words"])
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("Some words")]))

    def full(source, target):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cli.os, "replace", full)
    assert cli.main([str(doc)]) == cli.EXIT_FAILED
    out = capsys.readouterr()
    assert "No space left" in out.out + out.err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.docx", "lo.pdf"]


def test_an_output_folder_that_cannot_be_made(tmp_path, capsys):
    (tmp_path / "file").write_text("")
    with pytest.raises(SystemExit):
        cli.main(["-o", str(tmp_path / "file" / "sub"), str(tmp_path / "a.docx")])
    assert "can't make the output folder" in capsys.readouterr().err


def test_a_pdf_that_turns_up_during_the_conversion_is_kept(tmp_path, monkeypatch, capsys):
    doc = make_docx(tmp_path / "a.docx", ["Some words"])
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("Some words")]))
    check = cli._check

    def meanwhile(*args):
        (tmp_path / "a.pdf").write_text("mine")
        return check(*args)

    monkeypatch.setattr(cli, "_check", meanwhile)
    assert cli.main([str(doc)]) == cli.EXIT_FAILED
    assert "left alone" in capsys.readouterr().err and (tmp_path / "a.pdf").read_text() == "mine"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.docx", "a.pdf", "lo.pdf"]
    assert cli.main([str(doc), "--overwrite"]) == cli.EXIT_OK
