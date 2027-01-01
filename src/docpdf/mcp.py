"""docpdf mcp: a small server for apps that can't run commands, over the Model Context Protocol (MCP).

    docpdf mcp                            what the app starts: one JSON message per line on stdin and stdout
    docpdf mcp connect claude-desktop     prints the settings for that app, and changes nothing
    docpdf mcp connect osaurus

Two tools: `convert` makes a PDF from one Word document, and `pages` shows pages as pictures. Each call runs docpdf's
own command in a process of its own, so the answer is what the command says, a cancelled call stops the converter,
and nothing the converter prints can get between the messages. One call runs at a time; the others wait.

What it doesn't do: it never replaces a file, never downloads anything, takes full paths only, and stays out of hidden
folders in the home folder and out of ~/Library (on Windows, AppData). iCloud Drive's own folder is the one exception.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .engines import _kill_tree

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first
APPS = ("claude-desktop", "osaurus")
PROGRESS_EVERY = 10.0  # seconds. Osaurus gives up on a call after 45 s without a sign of life
MOST_WAITING = 16
MOST_PAGES = 6
SHOWN = 4  # pages a call shows when it doesn't say how many
PICTURE_KB = 450
ANSWER_BYTES = 900_000  # of pictures in one answer, as sent. An answer of over 1 MB can be refused by the app
STOPPING = 15  # seconds a stopped docpdf gets to clean up

INSTRUCTIONS = (
    "docpdf converts Word documents on this computer to PDF and checks the PDF against the document. Tell the user "
    "every warning in an answer. Use pages to see how a document will print."
)
_PATH = "The file's full path, such as " + {
    "Darwin": "/Users/me/Documents/Letter.docx.",
    "Windows": "C:\\Users\\me\\Documents\\Letter.docx.",
}.get(platform.system(), "/home/me/Documents/Letter.docx.")
# Some apps drop the pictures, and a model that never got them can make a page up. Seen with agents run from
# outside Osaurus 1.0.25; its chat passes them on.
_UNSEEN = (
    "The pages come as pictures after this text. If you can't see them, tell the user that the pictures didn't reach "
    "you, and don't describe them."
)
_ICLOUD = ("library", "mobile documents", "com~apple~clouddocs")  # iCloud Drive's own folder, as _folded gives it
_SHUT = {
    "Darwin": "Hidden folders and ~/Library can't be used, except iCloud Drive, which is "
    "~/Library/Mobile Documents/com~apple~CloudDocs.",
    "Windows": "Hidden folders and AppData can't be used, nor network paths that start with \\\\.",
}.get(platform.system(), "Hidden folders can't be used.")
TOOLS = [
    {
        "name": "convert",
        "title": "Convert a Word document to PDF",
        "description": (
            "Convert one Word document (.docx, .doc, .rtf, .odt, .docm or a template) on this computer to PDF, and "
            "check the PDF's page count, fonts, text and pictures against the document. The PDF is written next to the "
            "document unless you name another folder. A PDF that is already there is never replaced. Returns the PDF's "
            "path and what the checks found: pass every warning on to the user. " + _SHUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": _PATH},
                "folder": {
                    "type": "string",
                    "description": "The full path of an existing folder for the PDF. Leave it out to put the PDF next "
                    "to the document.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Convert a Word document to PDF",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "pages",
        "title": "Look at a document's pages",
        "description": (
            "Show the pages of a Word document or a PDF on this computer as pictures, the way they will print. Use it "
            "to check a layout: letterheads, tables, page breaks, signature lines. Nothing is saved. For a Word "
            f"document it also returns what docpdf's checks found. Shows {SHOWN} pages unless you say otherwise; the "
            "answer says how to see the rest. " + _SHUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": _PATH},
                "first": {"type": "integer", "minimum": 1, "default": 1, "description": "The first page to show."},
                "count": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MOST_PAGES,
                    "default": SHOWN,
                    "description": f"How many pages to show, 1 to {MOST_PAGES}.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Look at a document's pages",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]
_EMPTY = {"resources/list": "resources", "resources/templates/list": "resourceTemplates", "prompts/list": "prompts"}


class Refused(Exception):
    """A call that can't be done. The message is for the assistant, and says what to do instead."""


class Stopped(Exception):
    """The app cancelled the call, or went away."""


class Call:
    def __init__(self, number: Any, name: str, arguments: Any, token: Any) -> None:
        self.number, self.name, self.token = number, name, token
        self.arguments = arguments if isinstance(arguments, dict) else {}
        self.cancelled = threading.Event()
        self.started = time.monotonic()


# --- which files it may touch


def _folded(path: str) -> List[str]:
    return [unicodedata.normalize("NFC", part).casefold() for part in Path(path).parts]


def _true(path: str) -> str:
    """Where macOS says a file is. It has other names there that no link gives away, such as
    /System/Volumes/Data/Users/me for /Users/me, and /.vol with the file's number."""
    if platform.system() != "Darwin" or sys.platform != "darwin":
        return path
    import fcntl

    try:
        # Opened for events only, which doesn't fetch a file that is still in iCloud.
        handle = os.open(path, getattr(os, "O_EVTONLY", 0x8000))
    except (FileNotFoundError, NotADirectoryError):
        return path  # not there, which the caller finds out
    try:
        return os.fsdecode(fcntl.fcntl(handle, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0])
    finally:
        os.close(handle)


def _is_shut(path: str) -> bool:
    """Whether a path is in a hidden folder or the Library in the home folder, or is a hidden file there.

    iCloud Drive's own folder is in the Library too, and is open. The folders beside it belong to other apps."""
    home = os.path.expanduser("~")
    bases = {os.path.abspath(home), os.path.realpath(home)}
    with contextlib.suppress(OSError):
        bases.add(_true(home))
    for base in bases:
        parts, above = _folded(path), _folded(base)
        inside = parts[len(above) :]
        if parts[: len(above)] != above or not inside:
            continue
        system = {"Darwin": "library", "Windows": "appdata"}.get(platform.system())
        if any(part.startswith(".") for part in inside):
            return True
        if inside[0] == system and not (system == "library" and tuple(inside[: len(_ICLOUD)]) == _ICLOUD):
            return True
    return False


def _checked(value: Any, what: str) -> Path:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise Refused(f"Give the {what}'s full path as text.")
    if os.name == "nt" and value.replace("/", "\\").startswith("\\\\"):
        raise Refused(f"Network paths can't be used. Use a {what} on a drive with a letter.")
    if not os.path.isabs(value) or (os.name == "nt" and not os.path.splitdrive(value)[0]):
        raise Refused(f"Give the {what}'s full path, starting at the top of the disk, not a relative one or one with ~.")
    path = os.path.abspath(value)
    try:
        true = _true(path)
    except OSError as exc:
        raise Refused(f"docpdf can't open that {what}, so it leaves it alone. Ask the user for one elsewhere.") from exc
    # Also where a link leads, so that a link in Documents opens no way in.
    if _is_shut(path) or _is_shut(os.path.realpath(path)) or _is_shut(true):
        raise Refused(f"docpdf doesn't use {_closed()} here. Ask the user for a {what} elsewhere.")
    return Path(path)


def _closed() -> str:
    also = {"Darwin": " or ~/Library", "Windows": " or AppData"}.get(platform.system(), "")
    return "hidden folders" + also


def _document(arguments: Dict[str, Any], also: tuple = ()) -> Path:
    from .cli import SUPPORTED

    path = _checked(arguments.get("path"), "file")
    if path.suffix.lower() not in SUPPORTED + also:
        raise Refused(f"docpdf can't use this type of file here. It takes {', '.join(SUPPORTED + also)}.")
    if not path.is_file():
        raise Refused("There's no file at that path.")
    return path


def _whole(value: Any, name: str, most: int, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= most:
        raise Refused(f"{name} must be a whole number from 1 to {most}.")
    return value


# --- the tools


def _run(arguments: List[str], call: Call) -> dict:
    """What docpdf's own command says, as JSON."""
    kwargs: Dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "docpdf", *arguments],
            # This docpdf, wherever the app started the server.
            cwd=str(Path(__file__).resolve().parents[1]),
            stdin=subprocess.DEVNULL,  # never the pipe the messages come through
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )
    except OSError as exc:
        raise Refused("docpdf couldn't start. It may have been updated: restart this app and try again.") from exc
    try:
        while True:
            if call.cancelled.is_set():
                raise Stopped
            try:
                out, _ = process.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            _stop(process)
    try:
        said = json.loads(out)
    except ValueError:
        said = None
    if not isinstance(said, dict):
        raise Refused(f"docpdf failed without saying why (exit code {process.returncode}).")
    return said


def _stop(process: subprocess.Popen) -> None:
    """End docpdf and its converter. A request to end lets it clean up; Windows has none, so all of it is stopped."""
    if os.name == "nt":
        _kill_tree(process)
    else:
        process.terminate()
    try:
        process.communicate(timeout=STOPPING)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()


def _findings(result: dict) -> List[str]:
    lines = [f"Warning: {text}" for text in result["warnings"]] + [f"Note: {text}" for text in result["notes"]]
    if not result["warnings"]:
        lines.insert(0, "No warnings from docpdf's checks.")
    return lines


def _convert(call: Call) -> List[dict]:
    path = _document(call.arguments)
    arguments = ["--json", str(path)]
    if call.arguments.get("folder") is not None:
        folder = _checked(call.arguments["folder"], "folder")
        if not folder.is_dir():
            raise Refused("There's no folder at that path. docpdf doesn't make one here.")
        arguments += ["-o", str(folder)]
    said = _run(arguments, call)
    if not said.get("results"):
        raise Refused(said.get("error") or "docpdf failed without saying why.")
    result = said["results"][0]
    if not result["ok"]:
        raise Refused(_without_options(result["error"]))
    pages, expected = result["pages"], result["expected_pages"]
    counted = f" ({result['counted_by'] or 'The app that saved it'} counted {expected})" if expected else ""
    lines = [f"PDF: {result['pdf']}", f"Pages: {pages}{counted}", *_findings(result)]
    if result["visual_check"]["suggested"]:
        lines.append(f"Worth a look with the pages tool: {', '.join(result['visual_check']['reasons'])}.")
    return [_text("\n".join(lines))]


def _pages(call: Call) -> List[dict]:
    path = _document(call.arguments, also=(".pdf",))
    first = _whole(call.arguments.get("first"), "first", 9_999_999, 1)
    count = _whole(call.arguments.get("count"), "count", MOST_PAGES, SHOWN)
    with tempfile.TemporaryDirectory(prefix="docpdf-mcp-") as tmp:
        wanted = f"{first}-{first + count - 1}"
        said = _run(["pages", "--json", "-p", wanted, "-o", tmp, "--max-kb", str(PICTURE_KB), str(path)], call)
        if said.get("error"):
            raise Refused(_without_options(said["error"]))
        shown, used = [], 0
        for picture in said["pictures"]:
            data = base64.b64encode(Path(picture["file"]).read_bytes()).decode("ascii")
            if shown and used + len(data) > ANSWER_BYTES:
                break
            used += len(data)
            shown.append((picture["page"], data))
    last, total = shown[-1][0], said["pages"]
    which = f"Page {first}" if first == last else f"Pages {first} to {last}"
    lines = [f"{which} of {total}."]
    if last < total:
        lines.append(f"To see more, call pages again with first={last + 1}.")
    lines.append(_UNSEEN)
    if said["conversion"]:
        lines += _findings(said["conversion"])
    content = [_text("\n".join(lines))]
    for number, data in shown:
        content += [_text(f"Page {number}:"), {"type": "image", "data": data, "mimeType": "image/png"}]
    return content


def _without_options(error: str) -> str:
    """docpdf's message for people at a command line, for an assistant that has no options to give."""
    ways = {
        "Use --overwrite to replace it, or -o to write elsewhere.": "docpdf never replaces it here. Give another "
        "folder, or ask the user to move or rename the old PDF.",
    }
    for old, new in ways.items():
        error = error.replace(old, new)
    return error


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


HANDLERS = {"convert": _convert, "pages": _pages}


# --- the messages


class Server:
    def __init__(self, out) -> None:
        self.out = out
        self.version = VERSIONS[0]
        self.lock = threading.Lock()  # for writing
        self.calls: Dict[Any, Call] = {}  # waiting or running, by the app's number
        self.calls_lock = threading.Lock()
        self.waiting: "queue.Queue[Optional[Call]]" = queue.Queue()
        self.over = threading.Event()

    def send(self, message: dict) -> None:
        data = json.dumps({"jsonrpc": "2.0", **message}).encode("ascii") + b"\n"
        with self.lock:
            try:
                self.out.write(data)
                self.out.flush()
            except (OSError, ValueError):  # the app has gone. Its end of our input closes too
                pass

    def error(self, number: Any, code: int, text: str) -> None:
        self.send({"id": number, "error": {"code": code, "message": text}})

    def take(self, line: bytes) -> None:
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            return self.error(None, -32700, "Parse error")
        for one in message if isinstance(message, list) and message else [message]:
            self.handle(one)

    def handle(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self.error(None, -32600, "Invalid Request")
        method, params, number = message.get("method"), message.get("params"), message.get("id")
        params = params if isinstance(params, dict) else {}
        if "id" not in message:
            if method == "notifications/cancelled":
                self.cancel(params.get("requestId"))
            return
        if isinstance(number, bool) or not isinstance(number, (str, int)):
            return self.error(None, -32600, "Invalid Request")
        if not isinstance(method, str):
            if "result" not in message and "error" not in message:  # an answer: this server never asks anything
                self.error(number, -32600, "Invalid Request")
        elif method == "initialize":
            self.send({"id": number, "result": self.initialize(params)})
        elif method == "ping":
            self.send({"id": number, "result": {}})
        elif method == "tools/list":
            self.send({"id": number, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            self.accept(number, params)
        elif method in _EMPTY:
            self.send({"id": number, "result": {_EMPTY[method]: []}})
        else:
            self.error(number, -32601, "Method not found")

    def initialize(self, params: dict) -> dict:
        asked = params.get("protocolVersion")
        self.version = asked if asked in VERSIONS else VERSIONS[0]
        return {
            "protocolVersion": self.version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "docpdf", "version": __version__},
            "instructions": INSTRUCTIONS,
        }

    def accept(self, number: Any, params: dict) -> None:
        name = params.get("name")
        if not isinstance(name, str) or name not in HANDLERS:
            return self.error(number, -32602, "Unknown tool. docpdf has convert and pages.")
        meta = params.get("_meta")
        token = meta.get("progressToken") if isinstance(meta, dict) else None
        if isinstance(token, bool) or not isinstance(token, (str, int)):
            token = None
        call = Call(number, name, params.get("arguments"), token)
        with self.calls_lock:
            if number in self.calls:
                known, full = True, False
            else:
                known, full = False, len(self.calls) >= MOST_WAITING
                if not full:
                    self.calls[number] = call
        if known:
            self.error(number, -32600, "Invalid Request: this id is in use")
        elif full:
            self.answer(number, [_text("docpdf is busy with other documents. Try again in a minute.")], True)
        else:
            self.waiting.put(call)

    def cancel(self, number: Any) -> None:
        if isinstance(number, (str, int)):
            with self.calls_lock:
                call = self.calls.get(number)
            if call:
                call.cancelled.set()

    def answer(self, number: Any, content: List[dict], failed: bool = False) -> None:
        self.send({"id": number, "result": {"content": content, "isError": failed}})

    def work(self) -> None:
        """Runs in a thread of its own: one call after the other."""
        while True:
            call = self.waiting.get()
            if call is None:
                return
            content, failed = [], True
            try:
                if call.cancelled.is_set():
                    raise Stopped
                content, failed = HANDLERS[call.name](call), False
            except Stopped:
                pass
            except Refused as exc:
                content = [_text(str(exc))]
            except Exception as exc:  # a fault here mustn't end the server
                content = [_text(f"docpdf failed on this call ({type(exc).__name__}).")]
            with self.calls_lock:
                del self.calls[call.number]
            if not call.cancelled.is_set():  # a cancelled call gets no answer
                self.answer(call.number, content, failed)

    def report(self) -> None:
        """Runs in a thread of its own: tells the app that its calls are still alive."""
        while not self.over.wait(PROGRESS_EVERY):
            with self.calls_lock:
                calls = [call for call in self.calls.values() if call.token is not None]
            for call in calls:
                if not call.cancelled.is_set():
                    seconds = round(time.monotonic() - call.started, 1)
                    params = {"progressToken": call.token, "progress": seconds}
                    if self.version >= "2025-03-26":
                        params["message"] = f"docpdf is working ({seconds:.0f} s)"
                    self.send({"method": "notifications/progress", "params": params})

    def serve(self, lines) -> int:
        worker = threading.Thread(target=self.work, daemon=True)
        worker.start()
        threading.Thread(target=self.report, daemon=True).start()
        try:
            for line in iter(lines.readline, b""):
                if line.strip():
                    self.take(line)
        finally:  # the app closed the pipe, or asked this process to end: nobody waits for an answer any more
            self.over.set()
            with self.calls_lock:
                for call in self.calls.values():
                    call.cancelled.set()
            self.waiting.put(None)
            worker.join(STOPPING + 5)
        return 0


# --- the command


def _command() -> List[str]:
    """How an app starts this docpdf: apps don't have the shell's PATH, so by its full path."""
    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if Path(script).stem.lower() == "docpdf" and not os.path.isfile(script):  # Windows leaves out .exe
        script = shutil.which(script) or ""
    if Path(script).stem.lower() == "docpdf" and os.path.isfile(script) and os.access(script, os.X_OK):
        return [script]
    return [os.path.abspath(sys.executable), "-m", "docpdf"]


def settings(app: str, command: List[str]) -> str:
    program, *arguments = [*command, "mcp"]
    if app == "claude-desktop":
        block = {"mcpServers": {"docpdf": {"command": program, "args": arguments}}}
        return json.dumps(block, indent=2, ensure_ascii=False) + "\n"
    # YAML reads JSON's strings and lists as they are.
    return (
        "version: 1\n"
        "mcp_servers:\n"
        "  - name: docpdf\n"
        "    transport: stdio\n"
        f"    command: {json.dumps(program, ensure_ascii=False)}\n"
        f"    args: {json.dumps(arguments, ensure_ascii=False)}\n"
        "    execution_host: host\n"
        "    enabled: true\n"
    )


_CONFIG = {
    "Darwin": "~/Library/Application Support/Claude/claude_desktop_config.json",
    "Windows": "%APPDATA%\\Claude\\claude_desktop_config.json",
}.get(platform.system(), "~/.config/Claude/claude_desktop_config.json")
_WHERE = {
    "claude-desktop": f"Add this to Claude Desktop's settings file, {_CONFIG}, then quit the app and open it again.",
    "osaurus": "Save this as docpdf.yaml, look at it with: osaurus config plan docpdf.yaml, then: osaurus config apply docpdf.yaml --yes",
}


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="docpdf mcp",
        description="Lets an app that can't run commands use docpdf (Model Context Protocol, over stdio).",
        epilog="To convert a folder that is called mcp, write docpdf ./mcp.",
    )
    commands = parser.add_subparsers(dest="command")
    connect = commands.add_parser("connect", help="print the settings an app needs. Changes nothing")
    connect.add_argument("app", choices=APPS)
    args = parser.parse_args(argv)
    if args.command == "connect":
        print(_WHERE[args.app], file=sys.stderr, flush=True)
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(settings(args.app, _command()), end="", flush=True)
        return 0
    if sys.stdin.isatty():
        print("docpdf mcp is for apps, which start it themselves. See: docpdf mcp connect --help", file=sys.stderr)
    out = sys.stdout.buffer
    sys.stdout = sys.stderr  # nothing but messages may go to the app
    return Server(out).serve(sys.stdin.buffer)
