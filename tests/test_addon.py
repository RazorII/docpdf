"""docpdf --add-foffice and --remove-foffice, with a made-up release instead of the real one."""

from __future__ import annotations

import hashlib
import http.client
import io
import os
import ssl
import tarfile
import time
import urllib.error
import urllib.request
import zipfile

import pytest

from docpdf import addon, cli

REAL_BUILDS = dict(addon.BUILDS)
FILES = {"LICENSE": b"MIT", "NOTICE": b"notice", "README.md": b"read me"}


def tar(files, kind=tarfile.REGTYPE):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as t:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size, member.type = (len(content), kind) if kind == tarfile.REGTYPE else (0, kind)
            member.linkname = "/etc/passwd" if kind != tarfile.REGTYPE else ""
            t.addfile(member, io.BytesIO(content))
    return data.getvalue()


class Release:
    """The archive GitHub would send, and what docpdf expects of it."""

    def __init__(self, monkeypatch, tmp_path):
        self.patch, self.tmp_path = monkeypatch, tmp_path
        self.asked = []
        self.error = None
        monkeypatch.setattr(addon, "folder", lambda: tmp_path / "data" / "docpdf" / "foffice")
        monkeypatch.setattr(addon.platform, "system", lambda: "Darwin")
        monkeypatch.setattr(addon.platform, "machine", lambda: "arm64")
        # A made-up program can't run on every system. Its content stands for the version it would report.
        monkeypatch.setattr(addon, "_version", self.version)
        monkeypatch.setattr(addon.urllib.request, "build_opener", lambda *handlers: self)
        self.sends(tar({f"./{n}": c for n, c in {**FILES, "foffice": b"0.14.0"}.items()}))

    @staticmethod
    def version(path):
        with open(path, "rb") as f:
            return f.read().decode()

    def sends(self, data, expected=None):
        expected = data if expected is None else expected
        self.data = data
        build = addon.Build("foffice.tar.gz", len(expected), hashlib.sha256(expected).hexdigest())
        self.patch.setattr(addon, "BUILDS", {("Darwin", "arm64"): build})

    def open(self, request, timeout):
        self.asked.append(request)
        if self.error:
            raise self.error
        return io.BytesIO(self.data)

    @property
    def program(self):
        return addon.folder() / "0.14.0" / "foffice"

    def nothing_left(self):
        return not (self.tmp_path / "data" / "docpdf").exists()


@pytest.fixture
def release(monkeypatch, tmp_path):
    return Release(monkeypatch, tmp_path)


def test_adding(release, capsys):
    assert cli.main(["--add-foffice"]) == 0
    out = capsys.readouterr().out
    assert "github.com/f-hq/f-office/releases/download/v0.14.0/" in out and "isn't notarized" in out
    assert sorted(p.name for p in release.program.parent.iterdir()) == ["LICENSE", "NOTICE", "foffice"]
    assert os.name == "nt" or release.program.stat().st_mode & 0o100, "Windows has no such flag"
    assert [p.name for p in addon.folder().iterdir()] == ["0.14.0"]
    assert addon.own_copies() == [release.program]
    (request,) = release.asked
    assert request.full_url.startswith("https://") and request.get_header("User-agent") == "docpdf"


def test_adding_again_downloads_nothing(release, capsys):
    assert addon.add() == addon.add() == 0
    assert len(release.asked) == 1 and "already there" in capsys.readouterr().out


def test_a_copy_that_does_not_start_is_replaced(release):
    assert addon.add() == 0
    release.program.write_bytes(b"broken")
    assert addon.add() == 0 and release.program.read_bytes() == b"0.14.0"


def test_an_older_copy_goes_and_other_files_stay(release):
    (addon.folder() / "0.13.0").mkdir(parents=True)
    (addon.folder() / "my notes").mkdir()
    assert addon.add() == 0
    assert sorted(p.name for p in addon.folder().iterdir()) == ["0.14.0", "my notes"]


@pytest.mark.parametrize("change, words", [
    (lambda d: d[:-1] + bytes([d[-1] ^ 1]), "isn't the one docpdf was tested with"),
    (lambda d: d + b"more", "isn't the one docpdf was tested with"),
    (lambda d: d[:-20], "bytes arrived"),
])
def test_another_file_than_expected(release, capsys, change, words):
    release.sends(change(release.data), expected=release.data)
    assert addon.add() == 1
    assert words in capsys.readouterr().err and release.nothing_left()


@pytest.mark.parametrize("error, words", [
    (urllib.error.URLError("no route to host"), "no route to host"),
    (urllib.error.HTTPError("https://example.org", 404, "Not Found", {}, None), "GitHub answered 404"),
    (urllib.error.URLError(ssl.SSLCertVerificationError("no issuer")), "Install Certificates.command"),
    (TimeoutError("timed out"), "timed out"),
])
def test_no_download(release, capsys, error, words):
    release.error = error
    assert addon.add() == 1
    assert words in capsys.readouterr().err and release.nothing_left()


def test_stopped_by_the_user(release, capsys):
    release.error = KeyboardInterrupt()
    assert addon.add() == 1 and release.nothing_left()


def test_a_failed_download_leaves_the_old_copy(release):
    (addon.folder() / "0.13.0").mkdir(parents=True)
    release.error = urllib.error.URLError("no route to host")
    assert addon.add() == 1
    assert [p.name for p in addon.folder().iterdir()] == ["0.13.0"]


def test_files_outside_the_folder_are_never_written(release, tmp_path):
    files = {"../../../outside": b"x", "/outside": b"x", "./foffice": b"0.14.0", "./LICENSE": b"", "./NOTICE": b""}
    release.sends(tar(files))
    assert addon.add() == 0
    assert not list(tmp_path.rglob("outside"))
    assert sorted(p.name for p in release.program.parent.iterdir()) == ["LICENSE", "NOTICE", "foffice"]


def test_a_link_is_not_a_program(release, capsys):
    release.sends(tar({"./foffice": b"", "./LICENSE": b"", "./NOTICE": b""}, kind=tarfile.SYMTYPE))
    assert addon.add() == 1 and "has no foffice" in capsys.readouterr().err and release.nothing_left()


def test_not_an_archive(release, capsys):
    release.sends(b"<html>an error page</html>")
    assert addon.add() == 1 and release.nothing_left()


def test_a_program_that_does_not_start(release, capsys):
    release.sends(tar({"./foffice": b"nothing", "./LICENSE": b"", "./NOTICE": b""}))
    assert addon.add() == 1
    assert "doesn't start" in capsys.readouterr().err and release.nothing_left()


def test_a_huge_file(release, monkeypatch, capsys):
    monkeypatch.setattr(addon, "_LARGEST", 3)
    assert addon.add() == 1 and "far too large" in capsys.readouterr().err and release.nothing_left()


def test_the_windows_archive(release, monkeypatch, tmp_path):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in {**FILES, "foffice.exe": b"0.14.0", "../outside": b"x"}.items():
            z.writestr(name, content)
    monkeypatch.setattr(addon.platform, "system", lambda: "Windows")
    monkeypatch.setattr(addon.platform, "machine", lambda: "AMD64")
    release.sends(data.getvalue())
    build = addon.BUILDS["Darwin", "arm64"]
    monkeypatch.setattr(addon, "BUILDS", {("Windows", "x86_64"): addon.Build("f.zip", build.size, build.sha256)})
    assert addon.add() == 0
    assert (addon.folder() / "0.14.0" / "foffice.exe").read_bytes() == b"0.14.0"


def test_removing_only_its_own_copy(release, capsys, tmp_path):
    users = tmp_path / "home" / ".local" / "bin" / "foffice"
    users.parent.mkdir(parents=True)
    users.write_bytes(b"theirs")
    assert addon.add() == 0 and cli.main(["--remove-foffice"]) == 0
    assert release.nothing_left() and users.exists()
    assert cli.main(["--remove-foffice"]) == 0 and "nothing to remove" in capsys.readouterr().out


@pytest.mark.parametrize("args", [
    ["--add-foffice", "a.docx"], ["--json", "--add-foffice"], ["--add-foffice", "--remove-foffice"],
    ["--json", "--remove-foffice"], ["--add-foffice", "--overwrite"],
])
def test_only_on_their_own(release, args):
    # A permission rule for "docpdf --json ..." must never let a download through.
    with pytest.raises(SystemExit) as stop:
        cli.main(args)
    assert stop.value.code == cli.EXIT_USAGE and release.asked == []


@pytest.mark.parametrize("system, machine, libc, file", [
    ("Darwin", "arm64", "", "aarch64-apple-darwin.tar.gz"), ("Darwin", "x86_64", "", "x86_64-apple-darwin.tar.gz"),
    ("Linux", "aarch64", "glibc", "aarch64-unknown-linux-gnu.tar.gz"),
    ("Linux", "x86_64", "glibc", "x86_64-unknown-linux-gnu.tar.gz"),
    ("Windows", "AMD64", "", "x86_64-pc-windows-msvc.zip"),
    ("Linux", "x86_64", "", None), ("Linux", "armv7l", "glibc", None), ("Windows", "ARM64", "", None),
    ("FreeBSD", "amd64", "", None),
])
def test_the_build_for_a_computer(monkeypatch, capsys, system, machine, libc, file):
    monkeypatch.setattr(addon.platform, "system", lambda: system)
    monkeypatch.setattr(addon.platform, "machine", lambda: machine)
    monkeypatch.setattr(addon.platform, "libc_ver", lambda: (libc, ""))
    build = addon.build_for_this_computer()
    assert (build and build.file) == (file and f"foffice-v{addon.VERSION}-{file}")
    if file is None:
        assert addon.add() == 1 and "no version for this computer" in capsys.readouterr().err


def test_a_redirect_without_https_is_refused():
    handler = addon._OnlyHttps()
    request = urllib.request.Request("https://github.com/a")
    with pytest.raises(addon.AddonError):
        handler.redirect_request(request, None, 302, "Found", {}, "http://example.org/a")
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://example.org/a") is not None


def test_the_pinned_files_belong_to_the_tested_version():
    assert all(f"-v{addon.VERSION}-" in build.file and len(build.sha256) == 64 for build in REAL_BUILDS.values())


def test_converting_never_reaches_for_the_network(tmp_path, monkeypatch, capsys):
    from conftest import make_docx
    from standins import Foffice, libreoffice_makes, line, pdf

    def fails(*args, **more):
        raise AssertionError("network")

    monkeypatch.setattr("socket.socket.connect", fails)
    monkeypatch.setattr(addon, "_download", fails)
    other = Foffice(tmp_path / "f").set(pdf=pdf(tmp_path / "fo.pdf", [line("The harbour office")]))
    monkeypatch.setenv("DOCPDF_FOFFICE", str(other.path))
    libreoffice_makes(monkeypatch, pdf(tmp_path / "lo.pdf", [line("The harbour office"), ""]))
    assert cli.main([str(make_docx(tmp_path / "a.docx", ["The harbour office"], stored_pages=1))]) == 0
    assert other.calls


def test_a_garbled_answer_is_a_message(release, capsys):
    release.error = http.client.BadStatusLine("<html>")
    assert cli.main(["--add-foffice"]) == 1
    assert "login page" in capsys.readouterr().err and release.nothing_left()


def leftover(age):
    old = addon.folder() / ".new-abcd"
    old.mkdir(parents=True)
    (old / "foffice.tar.gz").write_bytes(b"half")
    os.utime(old, (time.time() - age,) * 2)
    return old


def test_leftovers_of_a_killed_download_go(release):
    old = leftover(7200)
    assert cli.main(["--add-foffice"]) == 0 and not old.exists()


def test_a_running_download_is_left_alone(release):
    young = leftover(60)
    assert cli.main(["--add-foffice"]) == 0 and young.exists()


def test_removing_takes_leftovers_too(release):
    leftover(0)
    assert cli.main(["--remove-foffice"]) == 0 and release.nothing_left()


@pytest.mark.parametrize("other_was_faster", [True, False])
def test_two_at_once(release, monkeypatch, capsys, other_was_faster):
    def taken(source, target):
        if other_was_faster:
            release.program.parent.mkdir(parents=True)
            release.program.write_bytes(b"0.14.0")
        raise OSError(66, "Directory not empty")

    monkeypatch.setattr(addon.os, "replace", taken)
    monkeypatch.setattr(addon, "_version", lambda path: release.version(path) if os.path.exists(path) else None)
    assert cli.main(["--add-foffice"]) == (0 if other_was_faster else 1)


def test_it_says_when_the_copy_is_not_used(release, monkeypatch, capsys):
    monkeypatch.setenv("DOCPDF_FOFFICE", "/somewhere/else")
    assert cli.main(["--add-foffice"]) == 0
    out = capsys.readouterr().out
    assert "It isn't used while DOCPDF_FOFFICE is set" in out and "From now on" not in out
