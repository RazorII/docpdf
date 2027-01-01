"""docpdf mcp, started the way an app starts it. The converter is a stand-in, so this runs on any computer."""

from __future__ import annotations

import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import make_docx
from docpdf import __version__, cli, mcp
from standins import line, pdf

SOFFICE = '''
import os, shutil, sys, time
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "started.txt"), "a") as f:
    f.write(str(os.getpid()) + "\\n")
wait = os.path.join(here, "wait.txt")
if os.path.exists(wait):
    time.sleep(float(open(wait).read()))
print("noise that must not reach the app")
out = sys.argv[sys.argv.index("--outdir") + 1]
shutil.copyfile(os.path.join(here, "made.pdf"), os.path.join(out, "document.pdf"))
'''


class App:
    """The app's side of the pipe."""

    def __init__(self, folder: Path, every: float = 10) -> None:
        self.lab = folder / "lab"
        self.lab.mkdir()
        self.home = folder / "home"
        (self.home / "Documents").mkdir(parents=True)
        self.docs = self.home / "Documents"
        pdf(self.lab / "made.pdf", [line("Some words")])
        (self.lab / "soffice.py").write_text(SOFFICE, encoding="utf-8")
        if os.name == "nt":
            soffice = self.lab / "soffice.cmd"
            soffice.write_text(f'@"{sys.executable}" "{self.lab / "soffice.py"}" %*\n', encoding="utf-8")
        else:
            soffice = self.lab / "soffice"
            soffice.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.lab / "soffice.py"}" "$@"\n')
            soffice.chmod(0o755)
        self.soffice = soffice
        env = dict(os.environ, DOCPDF_SOFFICE=str(soffice), HOME=str(self.home), USERPROFILE=str(self.home))
        code = f"import sys; from docpdf import cli, mcp; mcp.PROGRESS_EVERY = {every}; sys.exit(cli.main(['mcp']))"
        self.process = subprocess.Popen(
            [sys.executable, "-c", code], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        self.lines: "queue.Queue[bytes]" = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.last = 0

    def _read(self) -> None:
        for said in iter(self.process.stdout.readline, b""):
            self.lines.put(said)

    def write(self, message) -> None:
        data = message if isinstance(message, bytes) else json.dumps(message).encode()
        self.process.stdin.write(data + b"\n")
        self.process.stdin.flush()

    def read(self, seconds: float = 60) -> dict:
        message = json.loads(self.lines.get(timeout=seconds))
        assert message["jsonrpc"] == "2.0"
        return message

    def send(self, method: str, **params) -> int:
        self.last += 1
        self.write({"jsonrpc": "2.0", "id": self.last, "method": method, "params": params})
        return self.last

    def ask(self, method: str, **params) -> dict:
        number = self.send(method, **params)
        answer = self.read()
        assert answer["id"] == number, answer
        return answer

    def call(self, name: str, **arguments) -> dict:
        return self.ask("tools/call", name=name, arguments=arguments)["result"]

    def refused(self, name: str, **arguments) -> str:
        result = self.call(name, **arguments)
        assert result["isError"] is True and len(result["content"]) == 1, result
        return result["content"][0]["text"]

    def started(self) -> list:
        log = self.lab / "started.txt"
        return [int(number) for number in log.read_text().split()] if log.exists() else []

    def slow(self, seconds: float) -> None:
        (self.lab / "wait.txt").write_text(str(seconds))

    def until_started(self, count: int = 1) -> None:
        for _ in range(600):
            if len(self.started()) >= count:
                return
            time.sleep(0.05)
        raise AssertionError("the converter never started")

    def close(self) -> int:
        self.process.stdin.close()
        return self.process.wait(timeout=30)


@pytest.fixture
def app(tmp_path):
    made = App(tmp_path)
    yield made
    if made.process.poll() is None:
        made.process.kill()
        made.process.wait()


def test_the_first_words(app):
    said = app.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "1"})
    assert said["result"]["protocolVersion"] == "2025-06-18"
    assert said["result"]["serverInfo"] == {"name": "docpdf", "version": __version__}
    app.write({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert app.ask("ping")["result"] == {}
    assert [tool["name"] for tool in app.ask("tools/list")["result"]["tools"]] == ["convert", "pages"]
    assert app.ask("prompts/list")["result"] == {"prompts": []}
    assert app.ask("initialize", protocolVersion="1999-01-01")["result"]["protocolVersion"] == mcp.VERSIONS[0]
    assert app.close() == 0


def test_messages_that_make_no_sense(app):
    for message, code in [
        (b"{nonsense", -32700),
        (b"[]", -32600),
        (b"\xff\xfe", -32700),
        ({"jsonrpc": "2.0", "id": True, "method": "ping"}, -32600),
        ({"id": 1, "method": "ping"}, -32600),
        ({"jsonrpc": "2.0", "id": 1, "method": "shutdown"}, -32601),
        ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "delete"}}, -32602),
    ]:
        app.write(message)
        assert app.read()["error"]["code"] == code, message
    app.write({"jsonrpc": "2.0", "method": "notifications/whatever"})
    assert app.ask("ping")["result"] == {}, "it goes on"


def test_a_document_becomes_a_pdf_with_the_findings(app):
    doc = make_docx(app.docs / "Letter ü.docx", ["Some words"], stored_pages=2)
    result = app.call("convert", path=str(doc))
    text = result["content"][0]["text"]
    assert result["isError"] is False and (app.docs / "Letter ü.pdf").read_bytes()[:5] == b"%PDF-"
    assert text.startswith(f"PDF: {app.docs / 'Letter ü.pdf'}\nPages: 1 (Microsoft Office Word counted 2)\n")
    assert "Warning: Microsoft Office Word counted 2 pages" in text and "with the pages tool" in text


def test_the_findings_are_the_commands_own(app, monkeypatch, capsys):
    doc = make_docx(app.docs / "a.docx", ["Some words", "that are gone"], stored_pages=2)
    text = app.call("convert", path=str(doc))["content"][0]["text"]
    monkeypatch.setenv("DOCPDF_SOFFICE", str(app.soffice))
    cli.main(["--json", "--overwrite", str(doc)])
    result = json.loads(capsys.readouterr().out)["results"][0]
    assert len(result["warnings"]) >= 2
    for said in result["warnings"] + result["notes"]:
        assert said in text


def test_a_pdf_that_is_there_is_never_replaced(app):
    doc = make_docx(app.docs / "a.docx", ["Some words"])
    (app.docs / "a.pdf").write_text("mine")
    said = app.refused("convert", path=str(doc))
    assert "a.pdf already exists" in said and "--overwrite" not in said and (app.docs / "a.pdf").read_text() == "mine"
    (app.docs / "out").mkdir()
    assert app.call("convert", path=str(doc), folder=str(app.docs / "out"))["isError"] is False
    assert (app.docs / "out" / "a.pdf").exists()
    assert "no folder" in app.refused("convert", path=str(doc), folder=str(app.docs / "none"))


def test_files_it_stays_away_from(app):
    make_docx(app.home / "a.docx", ["x"])
    hidden = app.home / ".secret" / "sub"
    hidden.mkdir(parents=True)
    make_docx(hidden / "a.docx", ["x"])
    make_docx(app.docs / ".b.docx", ["x"])
    for path in (hidden / "a.docx", app.docs / ".b.docx", app.docs / ".." / ".secret" / "sub" / "a.docx"):
        for tool in ("convert", "pages"):
            assert "hidden folders" in app.refused(tool, path=str(path)), path
    make_docx(app.docs / "ok.docx", ["x"])
    assert "hidden folders" in app.refused("convert", path=str(app.docs / "ok.docx"), folder=str(hidden))
    if os.name != "nt":  # Windows needs a permission to make links
        (app.docs / "link").symlink_to(hidden)
        assert "hidden folders" in app.refused("convert", path=str(app.docs / "link" / "a.docx"))
    for path in ("a.docx", "~/Documents/ok.docx", "./ok.docx", "", 5, None, "--add-foffice"):
        assert "full path" in app.refused("convert", path=path), path
    assert "no file" in app.refused("convert", path=str(app.docs / "none.docx"))
    (app.docs / "a.xlsx").write_text("x")
    assert "type of file" in app.refused("convert", path=str(app.docs / "a.xlsx"))
    assert app.started() == [], "no converter ran for any of them"


@pytest.mark.parametrize("system, folder", [("Darwin", "Library"), ("Darwin", "library"), ("Windows", "AppData")])
def test_the_library_is_shut(system, folder, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(mcp.platform, "system", lambda: system)
    assert mcp._is_shut(str(tmp_path / folder / "Mail" / "a.docx"))
    assert not mcp._is_shut(str(tmp_path / "Documents" / folder / "a.docx"))
    icloud = tmp_path / folder / "Mobile Documents" / "com~apple~CloudDocs"
    assert mcp._is_shut(str(icloud / "a.docx")) == (system != "Darwin")
    assert mcp._is_shut(str(icloud / ".Trash" / "a.docx")) and mcp._is_shut(str(icloud.parent / "a.docx"))
    assert mcp._is_shut(str(icloud.parent / "iCloud~md~obsidian" / "a.docx"))
    assert mcp._is_shut(str(icloud.parent / "com~apple~CloudDocs2" / "a.docx"))
    assert not mcp._is_shut(str(tmp_path / (folder + " 2") / "a.docx")) and not mcp._is_shut(str(tmp_path))


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has these names")
def test_another_name_for_the_home_folder_opens_no_way_in(monkeypatch, tmp_path):
    home = Path(os.path.realpath(tmp_path))
    monkeypatch.setenv("HOME", str(home))
    icloud = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    for folder in (home / "Library" / "Mail", home / ".hidden", home / "Documents", icloud):
        folder.mkdir(parents=True)
        (folder / "a.docx").write_bytes(b"x")
    other = "/System/Volumes/Data" + str(home)
    assert os.path.samefile(other, home)
    for shut in ("Library/Mail/a.docx", ".hidden/a.docx", "library/mail/a.docx"):
        with pytest.raises(mcp.Refused, match="hidden folders"):
            mcp._checked(f"{other}/{shut}", "file")
    with pytest.raises(mcp.Refused, match="hidden folders"):
        mcp._checked(f"{other}/Library/Mail", "folder")
    for name in ("Library/Mail", "Library/Mail/a.docx"):
        found = (home / name).stat()
        by_number = f"/.vol/{found.st_dev}/{found.st_ino}"
        if os.path.exists(by_number):
            with pytest.raises(mcp.Refused, match="hidden folders"):
                mcp._checked(by_number, "file")
    for fine in ("Documents/a.docx", "Library/Mobile Documents/com~apple~CloudDocs/a.docx"):
        mcp._checked(f"{other}/{fine}", "file")
        mcp._checked(f"{home}/{fine}", "file")
    closed = home / "Library" / "closed"
    closed.mkdir(mode=0o300)
    with pytest.raises(mcp.Refused, match="can't open"):  # macOS doesn't say where it is
        mcp._checked(f"{other}/Library/closed", "folder")
    closed.chmod(0o700)
    monkeypatch.setenv("HOME", other)
    with pytest.raises(mcp.Refused, match="hidden folders"):
        mcp._checked(f"{home}/Library/Mail/a.docx", "file")


def test_pages_come_as_pictures(app):
    pdf(app.lab / "made.pdf", [line(f"Page {n}") for n in range(1, 8)])
    doc = make_docx(app.docs / "a.docx", ["Some words"], stored_pages=7)
    content = app.call("pages", path=str(doc))["content"]
    pictures = [part for part in content if part["type"] == "image"]
    assert len(pictures) == mcp.SHOWN and {p["mimeType"] for p in pictures} == {"image/png"}
    assert all(base64.b64decode(p["data"])[:4] == b"\x89PNG" for p in pictures)
    assert content[0]["text"].startswith("Pages 1 to 4 of 7.\nTo see more, call pages again with first=5.")
    assert "If you can't see them" in content[0]["text"]
    assert content[1]["text"] == "Page 1:" and "gone" not in content[0]["text"]
    rest = app.call("pages", path=str(doc), first=5, count=6)["content"]
    assert rest[0]["text"].startswith("Pages 5 to 7 of 7.\n") and "To see more" not in rest[0]["text"]
    assert [p.name for p in app.docs.iterdir()] == ["a.docx"], "nothing is saved"
    assert "no page 9" in app.refused("pages", path=str(doc), first=9)
    assert "from 1 to 6" in app.refused("pages", path=str(doc), count=7)


def test_an_answer_stays_small_enough(monkeypatch, tmp_path):
    for number in (1, 2, 3):
        (tmp_path / f"{number}.png").write_bytes(b"x" * 300_000)
    drawn = [{"page": n, "file": str(tmp_path / f"{n}.png")} for n in (1, 2, 3)]
    monkeypatch.setattr(mcp, "_run", lambda *_: {"error": None, "pages": 3, "pictures": drawn, "conversion": None})
    monkeypatch.setattr(mcp, "_document", lambda *_, **__: Path("a.pdf"))
    content = mcp._pages(mcp.Call(1, "pages", {}, None))
    assert sum(part["type"] == "image" for part in content) == 2
    assert content[0]["text"] == "Pages 1 to 2 of 3.\nTo see more, call pages again with first=3.\n" + mcp._UNSEEN


def test_a_pdf_is_shown_without_a_converter(app):
    content = app.call("pages", path=str(pdf(app.docs / "b.pdf", [line("x")])))["content"]
    assert content[0]["text"] == "Page 1 of 1.\n" + mcp._UNSEEN and app.started() == []
    assert "type of file" in app.refused("convert", path=str(app.docs / "b.pdf"))


def gone(pid: int) -> bool:
    for _ in range(200):
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.skipif(os.name != "posix", reason="looks for the process the POSIX way")
def test_a_cancelled_call_stops_the_converter_and_gets_no_answer(app):
    app.slow(60)
    number = app.send("tools/call", name="convert", arguments={"path": str(make_docx(app.docs / "a.docx", ["x"]))})
    app.until_started()
    app.write({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": number}})
    assert gone(app.started()[0])
    app.slow(0)
    assert app.call("convert", path=str(app.docs / "a.docx"))["isError"] is False, "the next call works"


@pytest.mark.skipif(os.name != "posix", reason="looks for the process the POSIX way")
@pytest.mark.parametrize("how", ["close", "terminate"])
def test_an_app_that_goes_away_stops_the_converter(app, how):
    app.slow(60)
    app.send("tools/call", name="convert", arguments={"path": str(make_docx(app.docs / "a.docx", ["x"]))})
    app.until_started()
    if how == "close":
        assert app.close() == 0
    else:
        app.process.terminate()
        assert app.process.wait(timeout=30) == cli.EXIT_STOPPED
    assert gone(app.started()[0]) and not (app.docs / "a.pdf").exists()


def test_a_slow_call_and_the_one_behind_it_show_that_they_are_alive(tmp_path):
    app = App(tmp_path, every=0.3)
    try:
        app.ask("initialize", protocolVersion="2025-06-18")
        app.slow(3)
        for name, token in (("a", "first"), ("b", 2)):
            path = str(make_docx(app.docs / f"{name}.docx", ["x"]))
            app.send("tools/call", name="convert", arguments={"path": path}, _meta={"progressToken": token})
        app.until_started()
        seen, answers = {"first": [], 2: []}, []
        while len(answers) < 2:
            message = app.read()
            if message.get("method") == "notifications/progress":
                seen[message["params"]["progressToken"]].append(message["params"]["progress"])
            else:
                answers.append(message["id"])
        assert answers == [2, 3]
        for progress in seen.values():
            assert len(progress) >= 3 and progress == sorted(set(progress))
    finally:
        app.process.kill()
        app.process.wait()


def test_a_ping_is_answered_while_a_document_converts(app):
    app.slow(3)
    number = app.send("tools/call", name="convert", arguments={"path": str(make_docx(app.docs / "a.docx", ["x"]))})
    app.until_started()
    assert app.ask("ping")["result"] == {}
    assert app.read()["id"] == number


@pytest.mark.parametrize("name", mcp.APPS)
def test_connect_prints_settings_and_changes_nothing(name, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    program = tmp_path / ("docpdf.exe" if os.name == "nt" else "docpdf")
    program.write_text("")
    program.chmod(0o755)
    monkeypatch.setattr(sys, "argv", [str(program), "mcp", "connect", name])
    assert cli.main() == cli.EXIT_OK
    out = capsys.readouterr().out
    if name == "claude-desktop":
        assert json.loads(out) == {"mcpServers": {"docpdf": {"command": str(program), "args": ["mcp"]}}}
    else:
        assert f"    command: {json.dumps(str(program))}\n    args: [\"mcp\"]\n" in out
    assert [p.name for p in tmp_path.iterdir()] == [program.name]


def test_connect_from_a_module_names_this_python(monkeypatch):
    monkeypatch.setattr(sys, "argv", [str(Path(mcp.__file__).with_name("__main__.py"))])
    assert mcp._command() == [os.path.abspath(sys.executable), "-m", "docpdf"]


def test_a_real_document(tmp_path, libreoffice, monkeypatch):
    if os.name == "nt":  # the temporary folder is in AppData there, which the server leaves alone
        monkeypatch.setattr(mcp, "_is_shut", lambda path: False)
    doc = make_docx(tmp_path / "a.docx", ["Some words"], stored_pages=1)
    text = mcp._convert(mcp.Call(1, "convert", {"path": str(doc)}, None))[0]["text"]
    assert (tmp_path / "a.pdf").exists() and "No warnings from docpdf's checks." in text
