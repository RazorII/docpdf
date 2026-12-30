"""A folder on the command line."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from conftest import make_docx
from docpdf import cli
from docpdf.engines import Engine


@pytest.fixture
def copies(monkeypatch):
    """A converter that takes no time: every document becomes the same PDF of one page."""
    from pypdf import PdfWriter

    class Quick(Engine):
        name, label = "libreoffice", "LibreOffice"

        def convert(self, src, workdir, timeout):
            writer = PdfWriter()
            writer.add_blank_page(100, 100)
            writer.write(str(workdir / "document.pdf"))
            return workdir / "document.pdf"

    monkeypatch.setattr(cli, "_pick_engine", lambda wanted: Quick())


@pytest.fixture
def tree(tmp_path):
    folder = tmp_path / "papers"
    for name in ("b.docx", "a.docx", "sub/c.DOCX", "sub/deeper/d.docx", ".hidden/no.docx", "sub/.no.docx", "~$a.docx"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        make_docx(path, ["text"])
    (folder / "sub" / "numbers.xlsx").write_bytes(b"x")
    return folder


def run(capsys, *args):
    code = cli.main(["--json", *map(str, args)])
    return code, json.loads(capsys.readouterr().out)


def pdfs(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.pdf"))


def test_the_pdfs_keep_the_subfolders(tmp_path, tree, copies, capsys):
    code, data = run(capsys, tree, "-o", tmp_path / "out")
    assert code == cli.EXIT_OK
    assert pdfs(tmp_path / "out") == ["a.pdf", "b.pdf", "sub/c.pdf", "sub/deeper/d.pdf"]
    assert pdfs(tree) == []
    assert data["folders"] == [{"folder": str(tree), "documents": 4, "other_files": 1}]
    names = [os.path.basename(r["source"]) for r in data["results"]]
    assert names == ["a.docx", "b.docx", "c.DOCX", "d.docx"]


def test_without_an_output_folder_each_pdf_stands_by_its_document(tree, copies, capsys):
    assert run(capsys, tree)[0] == cli.EXIT_OK
    assert pdfs(tree) == ["a.pdf", "b.pdf", "sub/c.pdf", "sub/deeper/d.pdf"]


def test_no_subfolder_is_made_for_a_document_that_fails(tmp_path, tree, copies, capsys):
    (tree / "sub" / "deeper" / "d.docx").write_bytes(b"\xd0\xcf\x11\xe0")
    shutil.rmtree(tree / "sub" / "deeper")
    (tree / "new").mkdir()
    from test_left_out import compound

    (tree / "new" / "locked.docx").write_bytes(compound({"EncryptedPackage": b"y"}))
    code, data = run(capsys, tree, "-o", tmp_path / "out")
    assert code == cli.EXIT_FAILED
    assert [r["ok"] for r in data["results"]] == [True, True, False, True]
    assert not (tmp_path / "out" / "new").exists()


def test_a_folder_without_documents_fails(tmp_path, copies, capsys):
    (tmp_path / "empty").mkdir()
    code, data = run(capsys, tmp_path / "empty")
    assert code == cli.EXIT_FAILED
    assert "no Word document" in data["results"][0]["error"]


def test_a_document_given_with_its_folder_is_converted_once(tmp_path, tree, copies, capsys):
    code, data = run(capsys, tree / "a.docx", tree, tree / "sub")
    assert code == cli.EXIT_OK
    assert len(data["results"]) == 4


def test_two_documents_that_would_be_one_pdf_are_still_refused(tmp_path, tree, copies, capsys):
    shutil.copy(tree / "a.docx", tree / "a.docm")
    code, data = run(capsys, tree, "-o", tmp_path / "out")
    assert code == cli.EXIT_FAILED
    assert [r["error"] is not None and "already written in this run" in r["error"] for r in data["results"]].count(True) == 1


def test_a_folder_the_mac_shows_as_one_file_is_left_alone(tree, copies, capsys):
    note = tree / "Note.rtfd"
    note.mkdir()
    make_docx(note / "inside.docx", ["text"])
    data = run(capsys, tree)[1]
    assert data["folders"][0] == {"folder": str(tree), "documents": 4, "other_files": 2}
    assert not list(note.glob("*.pdf"))


@pytest.mark.skipif(os.name != "posix", reason="Windows needs special rights to make a link")
def test_a_link_to_another_folder_isnt_followed(tree, copies, capsys):
    (tree / "sub" / "round").symlink_to(tree, target_is_directory=True)
    assert len(run(capsys, tree)[1]["results"]) == 4


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="nothing is closed to an administrator")
def test_a_folder_that_cant_be_opened_is_named(tree, copies, capsys):
    closed = tree / "sub" / "deeper"
    closed.chmod(0)
    try:
        code, data = run(capsys, tree)
    finally:
        closed.chmod(0o755)
    assert code == cli.EXIT_FAILED
    assert [r["source"] for r in data["results"] if not r["ok"]] == [str(closed)]
    assert len(data["results"]) == 4


def test_people_see_what_was_left_alone(tree, copies, capsys):
    assert cli.main([str(tree)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith(f"{tree}: 4 Word documents, and 1 other file left alone\n")
