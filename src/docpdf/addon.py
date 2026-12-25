"""docpdf --add-foffice and --remove-foffice: docpdf's own copy of f-office, for whoever asks for it.

The download is one fixed file per system from f-office's GitHub release, compared with the size and the SHA-256
written here. Only the program and its licence texts are read out of the archive, by name; nothing is unpacked. They
go into docpdf's own folder, not on the PATH. Converting never comes here: it uses no network.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import platform
import re
import shutil
import ssl
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .foffice import TESTED, _version

VERSION = TESTED[0]
SOURCE = f"https://github.com/f-hq/f-office/releases/download/v{VERSION}/"


@dataclass(frozen=True)
class Build:
    file: str
    size: int
    sha256: str


BUILDS: Dict[tuple, Build] = {
    ("Darwin", "arm64"): Build(
        "foffice-v0.14.0-aarch64-apple-darwin.tar.gz",
        33075628,
        "2cc320ee45fb13ca232e37b45ea46107eac45e7596a384abe92674af5280ed51",
    ),
    ("Darwin", "x86_64"): Build(
        "foffice-v0.14.0-x86_64-apple-darwin.tar.gz",
        33750825,
        "4df0a7b02f58f5d8f95adc82d6ff411007f3ff7235426fa2867954c0acbde221",
    ),
    ("Linux", "arm64"): Build(
        "foffice-v0.14.0-aarch64-unknown-linux-gnu.tar.gz",
        33028031,
        "20014e5239c22d03b3d8c9e3a116c1f85603dd504a6833f87165e20ef44ce5ab",
    ),
    ("Linux", "x86_64"): Build(
        "foffice-v0.14.0-x86_64-unknown-linux-gnu.tar.gz",
        34203335,
        "5890fcc5a8d343536bd75afb39ef2561606cabfe52566db9d87f5955fa409a7a",
    ),
    ("Windows", "x86_64"): Build(
        "foffice-v0.14.0-x86_64-pc-windows-msvc.zip",
        33272968,
        "73620d89beca80c9e458b173dfc6641bbdd98ac8a85b5abc715a7b91a9388eeb",
    ),
}
_NAMES = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}
_LARGEST = 300_000_000  # bytes a file in the archive may have
_LICENCES = ("LICENSE", "NOTICE")


class AddonError(Exception):
    """Why f-office couldn't be added or removed, in plain words."""


def build_for_this_computer() -> Optional[Build]:
    """None where f-office has no build: Windows on ARM, 32-bit systems, and Linux without glibc, such as Alpine."""
    system = platform.system()
    if system == "Linux" and platform.libc_ver()[0] != "glibc":
        return None
    return BUILDS.get((system, _NAMES.get(platform.machine().lower(), "")))


def folder() -> Path:
    """Where docpdf keeps its copy, one folder per version."""
    system = platform.system()
    if system == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    elif system == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        given = os.environ.get("XDG_DATA_HOME") or ""
        base = Path(given) if os.path.isabs(given) else Path.home() / ".local" / "share"
    return base / "docpdf" / "foffice"


def _program() -> str:
    return "foffice.exe" if platform.system() == "Windows" else "foffice"


def own_copies() -> List[Path]:
    """docpdf's own copies of the tested versions, newest first."""
    paths = (folder() / version / _program() for version in TESTED)
    return [path for path in paths if path.is_file()]


def add() -> int:
    build = build_for_this_computer()
    if build is None:
        return _failed(f"f-office has no version for this computer ({platform.system()}, {platform.machine()}).")
    target = folder() / VERSION
    program = target / _program()
    if program.is_file() and _version(str(program)) == VERSION:
        print(f"f-office {VERSION} is already there: {program}")
        return 0
    print(
        f"Downloading f-office {VERSION} ({build.size / 1_000_000:.0f} MB) from\n  {SOURCE}{build.file}\n"
        "f-office is a separate, young program by other people (https://github.com/f-hq/f-office, MIT licence), not "
        "part of docpdf."
        + (" Its Mac program isn't notarized by Apple." if platform.system() == "Darwin" else "")
        + " docpdf checks that the file is the one it was tested with."
    )
    sys.stdout.flush()
    fresh: Optional[Path] = None
    try:
        folder().mkdir(parents=True, exist_ok=True)
        for old in _leftovers(older_than=3600):  # a younger one may belong to a download that is still running
            shutil.rmtree(old, ignore_errors=True)
        fresh = Path(tempfile.mkdtemp(prefix=".new-", dir=folder()))
        archive = fresh / build.file
        _download(SOURCE + build.file, archive, build)
        _take_out(archive, fresh)
        archive.unlink()
        if _version(str(fresh / _program())) != VERSION:
            raise AddonError("the program doesn't start on this computer.")
        try:
            if target.exists():
                shutil.rmtree(target)
            os.replace(fresh, target)
        except OSError:
            if _version(str(program)) != VERSION:  # else another docpdf has just added it
                raise
    except AddonError as exc:
        return _failed(str(exc))
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
        return _failed(f"{exc}.")
    except KeyboardInterrupt:
        return _failed("stopped.")
    finally:
        if fresh is not None:
            shutil.rmtree(fresh, ignore_errors=True)
        _tidy()
    for other in _versions():
        if other != target:
            shutil.rmtree(other, ignore_errors=True)
    if os.environ.get("DOCPDF_FOFFICE"):
        print(f"Added: {program}\nIt isn't used while DOCPDF_FOFFICE is set, because that names another one.")
        return 0
    print(
        f"Added: {program}\nFrom now on docpdf also tries f-office when LibreOffice's PDF doesn't have the page count "
        "Word stored. Converting still uses no network. docpdf --remove-foffice deletes it again."
    )
    return 0


def remove() -> int:
    """Delete docpdf's own copy, and nothing else: an f-office the user installed stays."""
    copies = _versions() + _leftovers()
    if not copies:
        print("docpdf has no copy of f-office, so there is nothing to remove.")
        return 0
    try:
        for copy in copies:
            shutil.rmtree(copy)
    except OSError as exc:
        print(f"docpdf: f-office wasn't removed completely: {exc}.", file=sys.stderr)
        return 1
    finally:
        _tidy()
    print(f"Removed docpdf's copy of f-office from {folder()}")
    return 0


def _failed(why: str) -> int:
    print(f"docpdf: f-office wasn't added: {why}", file=sys.stderr)
    return 1


def _versions() -> List[Path]:
    try:
        return sorted(p for p in folder().iterdir() if p.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+", p.name))
    except OSError:
        return []


def _leftovers(older_than: float = 0) -> List[Path]:
    """What a download that was killed left behind."""
    try:
        return [p for p in folder().glob(".new-*") if time.time() - p.stat().st_mtime >= older_than]
    except OSError:
        return []


def _tidy() -> None:
    """Remove docpdf's folders if they're empty."""
    for path in (folder(), folder().parent):
        try:
            path.rmdir()
        except OSError:
            return


class _OnlyHttps(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise AddonError("the download was sent on to an address without https.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_IN_THE_WAY = "Try again. If it happens again, a proxy or a network's login page may be in the way."


def _download(url: str, target: Path, build: Build) -> None:
    opener = urllib.request.build_opener(_OnlyHttps())
    request = urllib.request.Request(url, headers={"User-Agent": "docpdf"})
    digest, size = hashlib.sha256(), 0
    try:
        with opener.open(request, timeout=60) as answer, target.open("wb") as f:
            while size <= build.size:
                part = answer.read(1 << 18)
                if not part:
                    break
                f.write(part)
                digest.update(part)
                size += len(part)
    except urllib.error.HTTPError as exc:
        raise AddonError(f"GitHub answered {exc.code} ({exc.reason}).") from exc
    except OSError as exc:  # no connection, a time-out, or a certificate Python can't check
        reason = getattr(exc, "reason", exc)
        hint = ""
        if isinstance(reason, ssl.SSLCertVerificationError):
            hint = (
                " This Python can't check certificates. With Python from python.org on a Mac, run its "
                '"Install Certificates.command" once.'
            )
        raise AddonError(f"the download failed ({reason}).{hint}") from exc
    except http.client.HTTPException as exc:
        raise AddonError(f"the download was cut off or garbled ({type(exc).__name__}). {_IN_THE_WAY}") from exc
    if size < build.size:
        raise AddonError(f"only {size:,} of {build.size:,} bytes arrived. {_IN_THE_WAY}")
    if digest.hexdigest() != build.sha256:
        raise AddonError(
            "the downloaded file isn't the one docpdf was tested with, so it was deleted. The release may have been "
            "replaced since; please report it at https://github.com/RazorII/docpdf/issues."
        )


def _take_out(archive: Path, target: Path) -> None:
    """Write the program and its licence texts, found by name. Whatever else the archive holds is left alone."""
    wanted = (_program(), *_LICENCES)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for name in wanted:
                if name not in z.namelist():
                    raise AddonError(f"the archive has no {name}.")
                with z.open(name) as source:
                    _write(source, target / name)
    else:
        with tarfile.open(archive, "r:gz") as t:
            members = {member.name: member for member in t if member.isfile()}
            for name in wanted:
                member = members.get(f"./{name}") or members.get(name)
                if member is None:
                    raise AddonError(f"the archive has no {name}.")
                _write(t.extractfile(member), target / name)
    (target / _program()).chmod(0o755)


def _write(source, target: Path) -> None:
    written = 0
    with target.open("wb") as f:
        while True:
            part = source.read(1 << 20)
            if not part:
                return
            written += len(part)
            if written > _LARGEST:
                raise AddonError("the archive holds a file that is far too large.")
            f.write(part)
