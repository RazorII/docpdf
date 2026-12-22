"""The command, the plugin and the skill carry one version, and a release can only go out whole.

Claude Code only hands out a new copy of a plugin when its version changes, and the skill upgrades the command
when it's older than the version the skill names. So they move together on every release: plugin.json's
``version``, the skill's "docpdf X or newer" and "older than X", and the wheel its install lines name all equal
``docpdf.__version__``. Every install in the skill and the plugin README is the wheel attached to this version's
GitHub release, never a source archive or a git URL, and every line that installs docpdf with uv, pipx or pip
downloads the wheel, checks it, and only then installs it (a bad download is deleted and the command fails): with
``shasum -a 256 -c -`` on macOS and Linux, and with Windows' own ``certutil`` on Windows, whose Git Bash has no
shasum. The skill and the plugin README pin the wheel by one SHA-256; the root README, which the
wheel's metadata embeds, carries no hash. Whether the pin is the wheel this commit builds is scripts/release.sh's
gate (tools/pin_wheel.py --check), not a unit test's. pyproject.toml pins the build backend exactly (so one
commit builds one wheel, byte for byte) and caps every runtime dependency below a major it hasn't been tested on.

The rest checks the release machinery itself, never against GitHub: ``scripts/release.sh`` runs against a fake
``git``, ``gh``, ``tools/pin_wheel.py``, test suite and release scan in a temporary repo. Without a RELEASE_SCAN
command it can find (unset, empty, more than one line, no command, not found) it runs nothing at all; a relative
command is taken from where the script starts. It refuses to tag on every gate: a version that isn't X.Y.Z or isn't ``__version__``, a failing tests/test_release.py, a dirty tree, a checkout
that isn't on main, an unset git identity, any author, committer or config name or email other than RazorII's
noreply identity on the commits GitHub's main doesn't have yet (all commits when there is no main; a failure to
ask GitHub stops instead of counting as "no main"), a main this checkout lacks, a skipped or failed test anywhere
in the suite, immutable releases off (a 404 or ``enabled: false``), a gh failure reported as itself, a failed
``pin_wheel.py --check``, a wheel of another name, a skill or plugin README that pins anything but the built
wheel, a failed release scan (which gets the very wheel that is uploaded), a tag elsewhere or a lightweight one, and a tagger other than RazorII's noreply identity; after the tag, a
failed push, a tag that didn't reach GitHub, more than one release for the tag, a draft that holds anything but
the wheel at its pinned digest (left by an earlier run, or uploaded wrong), and a published release that isn't
immutable or doesn't hold the wheel. The release goes out in GitHub's order for immutable releases (draft,
upload, check the digest, publish, check again), and a rerun accepts its own annotated tag at HEAD and resumes
from a draft without the wheel, a draft with it, or a published release. Those runs need bash, so they skip on
Windows; releases are cut on a Mac.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from docpdf import __version__

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "claude-plugin"
SKILL = PLUGIN / "skills" / "docpdf" / "SKILL.md"
PLUGIN_README = PLUGIN / "README.md"
MANIFEST = PLUGIN / ".claude-plugin" / "plugin.json"
README = ROOT / "README.md"
SCRIPTS = ROOT / "scripts"
SLUG = "RazorII/docpdf"
NOREPLY = "1577315+RazorII@users.noreply.github.com"
WHEEL_URL = re.compile(r"https://github\.com/RazorII/docpdf/releases/download/v(\d+\.\d+\.\d+)/"
                       r"docpdf-(\d+\.\d+\.\d+)-py3-none-any\.whl")
WHEEL_SHA = re.compile(r'echo "([0-9a-f]{64})  \$HOME/\.local/bin/(docpdf-\d+\.\d+\.\d+-py3-none-any\.whl)" '
                       r'\| shasum -a 256 -c -')
# Windows: Git Bash has no shasum (gdocout's install-smoke, 2026-11-29), so the check there is Windows' own certutil.
WIN_SHA = re.compile(r'\[ "\$\(certutil -hashfile ~/\.local/bin/(docpdf-\d+\.\d+\.\d+-py3-none-any\.whl) SHA256 \| '
                     r"sed -n 2p \| tr -d ' \\r'\)\" = \"([0-9a-f]{64})\" \]")
HEX64 = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
# A source archive (GitHub's /archive/ URLs, served from codeload) or a git install: neither is the checked wheel.
NOT_THE_WHEEL = re.compile(r"github\.com/[^/\s]+/[^/\s]+/archive/|codeload\.github\.com|git\+https?://|"
                           r"github\.com/RazorII/docpdf(?:\.git)?@")
INSTALLS = re.compile(r"\b(?:uv tool install|pipx install|pip install)\b")
# The three ways the skill installs the wheel, in the order it prefers them: on macOS and Linux, then on Windows
# (where Python's command is python, not python3).
INSTALLERS = ("uv tool install --force", "pipx install --force", "python3 -m pip install --user")
WIN_INSTALLERS = ("uv tool install --force", "pipx install --force", "python -m pip install --user")


# --- one version everywhere

def test_plugin_version_matches_package():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["version"] == __version__


def test_skill_names_the_current_version():
    skill = SKILL.read_text(encoding="utf-8")
    named = set(re.findall(r"docpdf (\d+\.\d+\.\d+) or newer", skill)) | set(
        re.findall(r"older than (\d+\.\d+\.\d+)", skill)
    )
    assert named == {__version__}, named


# --- every install is this release's wheel, checked before it is installed

def _wheel() -> str:
    return f"docpdf-{__version__}-py3-none-any.whl"


def _wheel_url() -> str:
    return f"https://github.com/{SLUG}/releases/download/v{__version__}/{_wheel()}"


def _local() -> str:
    return f"~/.local/bin/{_wheel()}"             # it keeps its wheel file name, which the installers read


def _pins(text: str) -> set[str]:
    """The SHA-256s on the lines that name this version's wheel."""
    return {h for line in text.splitlines() if _wheel() in line for h in HEX64.findall(line)}


def _install_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if _wheel_url() in line]


@pytest.mark.parametrize("doc", [SKILL, PLUGIN_README], ids=["SKILL", "plugin-README"])
def test_every_install_line_is_this_releases_wheel(doc: Path):
    text = doc.read_text(encoding="utf-8")
    assert set(WHEEL_URL.findall(text)) == {(__version__, __version__)}, f"{doc.name}: {WHEEL_URL.findall(text)}"
    assert "git+" not in text, f"{doc.name}: a git+ install needs git, which a Mac without the developer tools lacks"
    assert not NOT_THE_WHEEL.search(text), f"{doc.name}: an install from a source archive or the git way"
    runs = [line for line in text.splitlines() if INSTALLS.search(line) and "docpdf" in line]
    assert runs, f"{doc.name} has no install line"
    for line in runs:
        assert _wheel_url() in line and ("shasum -a 256 -c -" in line or WIN_SHA.search(line)), \
            f"{doc.name}: an unchecked install: {line}"


def test_one_wheel_pin_in_skill_and_plugin_readme():
    skill, plugin, readme = (p.read_text(encoding="utf-8") for p in (SKILL, PLUGIN_README, README))
    pins = _pins(skill)
    assert len(pins) == 1 and _pins(plugin) == pins, (pins, _pins(plugin))
    assert {name for _sha, name in WHEEL_SHA.findall(skill)} == {_wheel()}
    assert {sha for sha, _name in WHEEL_SHA.findall(skill)} == pins
    assert {sha for sha, _name in WHEEL_SHA.findall(plugin)} == pins
    assert {name for name, _sha in WIN_SHA.findall(skill)} == {_wheel()}
    assert {sha for _name, sha in WIN_SHA.findall(skill)} == pins
    # The wheel's metadata embeds the root README, so it can never hold the wheel's own hash.
    assert not HEX64.search(readme), "the root README carries a SHA-256"


def test_the_root_readme_installs_this_releases_wheel_by_its_address():
    """The root README's install lines are this release's wheel, never git: the hash isn't there (the wheel's
    metadata embeds the README), so it points to the release page and the skill for it."""
    readme = README.read_text(encoding="utf-8")
    assert "git+" not in readme, "a git+ install needs git, which a Mac without the developer tools lacks"
    assert not NOT_THE_WHEEL.search(readme), "an install from a source archive or the git way"
    runs = [line for line in readme.splitlines() if INSTALLS.search(line) and " -e " not in line]
    assert sorted(line.strip() for line in runs) == sorted([f"uv tool install {_wheel_url()}",
                                                           f"pipx install {_wheel_url()}"]), runs
    assert set(WHEEL_URL.findall(readme)) == {(__version__, __version__)}, WHEEL_URL.findall(readme)
    assert f"[v{__version__} release](https://github.com/{SLUG}/releases/tag/v{__version__})" in readme
    assert "SHA-256 is on the release page and in the" in readme and "with `--force`" in readme
    # The build attestation (.github/workflows/provenance.yml) is checked on this release's wheel.
    assert f"`gh attestation verify {_wheel()} --repo {SLUG}`" in readme
    assert set(re.findall(r"docpdf-(\d+\.\d+\.\d+)-py3-none-any\.whl", readme)) == {__version__}
    assert "upgrade docpdf" not in readme, "an upgrade doesn't move an install to a new release's wheel"


def _check_install_line(line: str, windows: bool = False) -> str:
    """curl, then the check (shasum, or certutil on Windows), then the installer, then rm; a failure deletes the
    download and fails. Returns the installer."""
    (installer,) = [i for i in (WIN_INSTALLERS if windows else INSTALLERS) if f"{i} {_local()}" in line] or [None]
    assert installer, f"no known installer of {_local()}: {line}"
    curl = f"curl -fsSL -o {_local()} {_wheel_url()}"
    sha = next(iter(_pins(line)))
    check = (f'[ "$(certutil -hashfile {_local()} SHA256 | sed -n 2p | tr -d \' \\r\')" = "{sha}" ] && ' if windows
             else f'echo "{sha}  $HOME/.local/bin/{_wheel()}" | shasum -a 256 -c - && ')
    assert line.index(curl) < line.index(check) < line.index(f"{installer} {_local()}"), line
    ok, failed = line.split(" || ", 1)
    assert ok.rstrip().endswith(f"&& rm {_local()}"), "a good download is deleted once it's installed"
    assert f"rm -f {_local()}" in failed and failed.rstrip().endswith("false; }"), \
        "a bad download is deleted, and the command fails"
    return installer


def test_the_skill_checks_the_wheel_before_each_installer_installs_it():
    skill = SKILL.read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```\n(.*?)```", skill, flags=re.S) if _wheel() in b]
    assert [len(b.strip().splitlines()) for b in blocks] == [1] * 6, blocks
    assert [_check_install_line(b.strip()) for b in blocks[:3]] == list(INSTALLERS), "uv, then pipx, then pip"
    assert [_check_install_line(b.strip(), windows=True) for b in blocks[3:]] == list(WIN_INSTALLERS), \
        "then the same three for Windows, checked with certutil"
    assert "On Windows" in skill[skill.index(blocks[2]) + len(blocks[2]):skill.index(blocks[3])]
    assert "sha256sum" not in skill, "an unproven fallback: Windows has its own lines"
    assert _install_lines(skill) == [b.strip() for b in blocks], "every install line is in its own block"
    assert "A download that doesn't match is deleted before anything is installed" in skill


def test_the_plugin_readme_shows_the_skills_uv_command():
    skill, plugin = SKILL.read_text(encoding="utf-8"), PLUGIN_README.read_text(encoding="utf-8")
    (uv,) = [line for line in _install_lines(skill) if f"uv tool install --force {_local()}" in line
             and "shasum -a 256 -c -" in line]
    lines = [line.strip() for line in _install_lines(plugin)]
    assert lines == [uv], "the plugin README shows the skill's macOS and Linux uv command, word for word"
    _check_install_line(lines[0])


def test_no_install_in_the_plugin_or_the_code_is_a_source_archive_or_git():
    files = [*sorted(PLUGIN.rglob("*.md")), *sorted(PLUGIN.rglob("*.json")), *sorted((ROOT / "src").rglob("*.py")),
             *sorted(SCRIPTS.glob("*.sh")), *sorted((ROOT / "tools").glob("*.py"))]
    hits = [f"{p.relative_to(ROOT)}: {m.group(0)}" for p in files if p.is_file()
            for m in NOT_THE_WHEEL.finditer(p.read_text(encoding="utf-8"))]
    assert hits == []


# --- pyproject.toml: one commit builds one wheel, and a fresh install gets tested dependencies

def _pyproject() -> dict[str, Any]:
    try:
        import tomllib
    except ImportError:                                     # Python 3.10
        tomllib = pytest.importorskip("tomli")
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_the_build_backend_is_pinned_exactly():
    requires = _pyproject()["build-system"]["requires"]
    assert requires, "no build backend"
    for req in requires:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*", req), f"not an exact pin: {req}"


def test_every_doc_names_the_python_the_package_needs():
    floor = _pyproject()["project"]["requires-python"].removeprefix(">=")
    for doc in (README, PLUGIN_README, SKILL):
        named = set(re.findall(r"Python (\d+\.\d+) or newer", doc.read_text(encoding="utf-8")))
        assert named == {floor}, f"{doc.relative_to(ROOT)}: {named}, the package needs {floor}"


def test_every_runtime_dependency_has_an_upper_bound():
    deps = _pyproject()["project"]["dependencies"]
    assert deps
    for dep in deps:
        spec = dep.split(";", 1)[0]
        assert re.search(r"(?<![<>=!~])<(?!=)\s*\d", spec), f"no upper bound (<N): {dep}"


# --- release.sh, read

def test_release_sh_is_the_release_core_with_docpdfs_gates():
    text = (SCRIPTS / "release.sh").read_text(encoding="utf-8")
    for line in ('[[ "$v" =~ ^(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$ ]]',
                 'src/docpdf/__init__.py',
                 'usage: RELEASE_SCAN=\'<command> [args...]\' scripts/release.sh X.Y.Z',
                 'read -ra scan <<< "$RELEASE_SCAN"',
                 '"${scan[@]}" "$wheel"',
                 'publisher="RazorII"',
                 f'noreply="{NOREPLY}"',
                 'range=FETCH_HEAD..HEAD',
                 "git log --format='%an%n%cn' \"$range\"",
                 "git log --format='%ae%n%ce' \"$range\"",
                 'git config user.email',
                 '"$py" -m pytest -q -p no:cacheprovider tests/test_release.py',
                 '"$py" -m pytest -q -p no:cacheprovider -rs --junitxml "$work/suite.xml" tests',
                 'helper no-skips "$work/suite.xml" "$rc"',
                 'repos/$slug/immutable-releases',
                 '"$py" tools/pin_wheel.py --check --out "$work/dist"',
                 'git tag -a "$tag" -m "docpdf $v"',
                 "%(taggername)|%(taggeremail)",
                 'git push --atomic origin HEAD "refs/tags/$tag"',
                 'git ls-remote --exit-code --tags origin "refs/tags/$tag"',
                 'gh release create "$tag" --repo "$slug" --verify-tag --draft',
                 '[ -z "$(git status --porcelain)" ]',
                 'git symbolic-ref --short -q HEAD',
                 'git ls-remote --exit-code --heads origin main',
                 'repos/$slug/releases?per_page=100',
                 'gh release upload "$tag" "$wheel" --repo "$slug"',
                 'gh release edit "$tag" --repo "$slug" --draft=false'):
        assert line in text, line
    # Nothing is uploaded over an asset, and nothing goes out before the suite, the setting, the pin and the scan
    # have passed; RELEASE_SCAN is checked before anything runs.
    assert text.index('read -ra scan') < text.index('cd "$(git rev-parse --show-toplevel)"')
    assert "--clobber" not in text
    assert (text.index("helper no-skips") < text.index("immutable-releases\" >")
            < text.index('"$py" tools/pin_wheel.py --check') < text.index('"${scan[@]}" "$wheel"')
            < text.index('git tag -a "$tag"')
            < text.index("gh release create"))
    assert text.index("gh release upload") < text.index("--draft=false")
    low = text.lower()
    for word in ("pypi", "twine"):
        assert word not in low, word


# --- release.sh against fakes

FAKE_GIT = r'''
import json, os, sys
state_path = os.environ["FAKE_STATE"]
state = json.load(open(state_path, encoding="utf-8"))
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write("git " + " ".join(a) + "\n")
def save():
    json.dump(state, open(state_path, "w", encoding="utf-8"))
FIELDS = {"%an": "an", "%cn": "cn", "%ae": "ae", "%ce": "ce"}
if a == ["rev-parse", "--show-toplevel"]:
    print(state["root"])
elif a == ["status", "--porcelain"]:
    sys.stdout.write(state["porcelain"])
elif a[:3] == ["ls-remote", "--exit-code", "--heads"]:
    if state["remote_main"] == "error":
        print("fatal: unable to access 'https://github.com/RazorII/docpdf.git/': Could not resolve host",
              file=sys.stderr)
        sys.exit(128)
    sys.exit(0 if state["remote_main"] else 2)
elif a == ["symbolic-ref", "--short", "-q", "HEAD"]:
    if state["branch"] is None:
        sys.exit(1)
    print(state["branch"])
elif a[:2] == ["ls-remote", "--exit-code"] and a[2] == "--tags":
    sys.exit(0 if a[-1].rsplit("/", 1)[1] in state["remote_tags"] else 2)
elif a[0] == "fetch":
    state["fetched"] = True
    save()
elif a[:2] == ["merge-base", "--is-ancestor"]:
    sys.exit(0 if state["fast_forward"] else 1)
elif a[0] == "log":
    fmt = a[1].split("=", 1)[1].split("%n")
    commits = state["commits"] if a[2] == "HEAD" else [c for c in state["commits"] if not c["pushed"]]
    assert a[2] in ("HEAD", "FETCH_HEAD..HEAD"), a
    print("\n".join(c[FIELDS[f]] for c in commits for f in fmt))
elif a == ["config", "user.name"]:
    if state["user"] is None:
        sys.exit(1)
    print(state["user"])
elif a == ["config", "user.email"]:
    if state["email"] is None:
        sys.exit(1)
    print(state["email"])
elif a[:2] == ["cat-file", "-t"]:
    tag = a[2].rsplit("/", 1)[1]
    if tag not in state["tags"]:
        sys.exit(128)
    print(state["tags"][tag]["type"])
elif a == ["rev-parse", "HEAD"]:
    print(state["head"])
elif a[0] == "rev-parse":
    tag = a[1].split("/")[-1].split("^")[0]
    if tag not in state["tags"]:
        sys.exit(128)
    print(state["tags"][tag]["commit"])
elif a[:2] == ["tag", "-a"]:
    tag = a[2]
    assert a[3] == "-m", a
    if tag in state["tags"]:
        print(f"fatal: tag '{tag}' already exists", file=sys.stderr)
        sys.exit(128)
    state["tags"][tag] = {"type": "tag", "commit": state["head"], "message": a[4],
                          "tagger": state.get("tagger_name") or state["user"],
                          "tagger_email": state.get("tagger_email") or state["email"]}
    save()
elif a[0] == "for-each-ref":
    tag = a[-1].rsplit("/", 1)[1]
    t = state["tags"][tag]
    if t["type"] == "tag":
        print(f"{t['tagger']}|<{t['tagger_email']}>")
    else:
        print("|")
elif a[:2] == ["push", "--atomic"]:
    if not state["push_ok"]:
        print("fake git: push refused", file=sys.stderr)
        sys.exit(1)
    if state["push_lands"]:
        state["remote_tags"].append(a[4].rsplit("/", 1)[1])
    save()
else:
    print("fake git: unexpected " + " ".join(a), file=sys.stderr)
    sys.exit(99)
'''

FAKE_GH = r'''
import hashlib, json, os, sys
state_path = os.environ["FAKE_STATE"]
state = json.load(open(state_path, encoding="utf-8"))
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write("gh " + " ".join(a) + "\n")
def save():
    json.dump(state, open(state_path, "w", encoding="utf-8"))
def fail(msg):
    print("fake gh: " + msg, file=sys.stderr)
    sys.exit(1)
def not_found():
    print(json.dumps({"message": "Not Found", "status": "404"}))
    print("gh: Not Found (HTTP 404)", file=sys.stderr)
    sys.exit(1)
def by_tag(tag):
    # gh finds a draft by the tag it will get, as well as a published release by its tag.
    found = [r for r in state["releases"] if r["tag_name"] == tag]
    if not found:
        fail("release not found")
    return found[0]
slug = "repos/RazorII/docpdf"
if a[0] == "api":
    path = a[1]
    if path == f"{slug}/immutable-releases":
        kind = state.get("gh_fails")
        if kind:
            print({"network": "error connecting to api.github.com", "auth": "gh: Bad credentials (HTTP 401)"}[kind],
                  file=sys.stderr)
            sys.exit(1)
        if state["immutable"] == "disabled":
            print(json.dumps({"enabled": False, "enforced_by_owner": False}))
        elif state["immutable"]:
            print(json.dumps({"enabled": True, "enforced_by_owner": False}))
        else:
            not_found()
    elif path == f"{slug}/releases?per_page=100":
        shown = state["releases"]
        # The listing can lag a create: a release this fake made is missing from the next `lag` looks.
        if state.get("lag", 0) > 0 and any(r.get("created_here") for r in shown):
            state["lag"] -= 1
            save()
            shown = [r for r in shown if not r.get("created_here")]
        print(json.dumps(shown))
    elif path.startswith(f"{slug}/releases/") and path.rsplit("/", 1)[1].isdigit():
        found = [r for r in state["releases"] if r["id"] == int(path.rsplit("/", 1)[1])]
        if not found:
            not_found()
        shown = json.loads(json.dumps(found[0]))
        if state.get("digest_pending", 0) > 0:          # GitHub hasn't worked out the digest yet
            state["digest_pending"] -= 1
            save()
            for asset in shown["assets"]:
                asset["digest"] = None
        print(json.dumps(shown))
    else:
        sys.exit(99)
elif a[:2] == ["release", "create"]:
    tag = a[2]
    assert "--verify-tag" in a and "--draft" in a and a[a.index("--repo") + 1] == "RazorII/docpdf", a
    assert a[a.index("--title") + 1] == "docpdf " + tag[1:], a
    if tag not in state["remote_tags"]:
        fail("tag not on the remote")
    state["releases"].append({"id": 41 + len(state["releases"]), "tag_name": tag, "draft": True,
                              "immutable": False, "assets": [], "created_here": True})
    save()
elif a[:2] == ["release", "upload"]:
    tag, file = a[2], a[3]
    assert a[4:] == ["--repo", "RazorII/docpdf"], a
    rel = by_tag(tag)
    if not rel["draft"]:
        fail("an immutable release takes no new assets")
    name = os.path.basename(file)
    if any(x["name"] == name for x in rel["assets"]):
        fail(f"asset under the same filename already exists: {name}")
    with open(file, "rb") as f:
        digest = state.get("upload_digest") or "sha256:" + hashlib.sha256(f.read()).hexdigest()
    rel["assets"].append({"name": name, "digest": digest, "state": "uploaded"})
    save()
elif a[:2] == ["release", "edit"]:
    assert a[3:] == ["--repo", "RazorII/docpdf", "--draft=false"], a
    rel = by_tag(a[2])
    rel["draft"] = False
    rel["immutable"] = state["publish_immutable"]
    save()
else:
    print("fake gh: unexpected " + " ".join(a), file=sys.stderr)
    sys.exit(99)
'''

# tools/pin_wheel.py --check --out DIR: "builds" a wheel into DIR. Whether the docs pin it is the helper's own
# check in release.sh, so this stub never looks at them; FAKE_PIN_RC plays a pin_wheel.py that refused.
STUB_PIN = r'''
import hashlib, os, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write("pin_wheel " + " ".join(a) + "\n")
assert a[:2] == ["--check", "--out"] and len(a) == 3, a
if os.environ.get("FAKE_PIN_RC", "0") != "0":
    print("pin_wheel: claude-plugin/README.md pins another wheel", file=sys.stderr)
    sys.exit(int(os.environ["FAKE_PIN_RC"]))
out = Path(a[2])
out.mkdir(parents=True, exist_ok=True)
name = os.environ.get("FAKE_WHEEL_NAME", "docpdf-0.2.0-py3-none-any.whl")
data = os.environ.get("FAKE_WHEEL_BYTES", "the docpdf 0.2.0 wheel").encode()
(out / name).write_bytes(data)
print(hashlib.sha256(data).hexdigest() + "  " + name)
'''

# The release scan logs its arguments and the SHA-256 of the file it was given last, the wheel.
STUB_SCAN = '''#!/bin/sh
for w; do :; done
echo "scan $* sha256=$(shasum -a 256 "$w" | cut -d' ' -f1)" >> "$FAKE_LOG"
exit "${FAKE_SCAN_RC:-0}"
'''

# One file of the suite. It logs its name and pytest's arguments, so a test can see which run it was in.
STUB_TEST = '''
import os
import sys
import pytest


def test_gate():
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
        log.write("pytest {name} " + " ".join(sys.argv[1:]) + "\\n")
    if os.environ.get("FAKE_SKIP") == "{name}":
        pytest.skip("planted skip")
    assert os.environ.get("FAKE_FAIL") != "{name}"
'''


def _tool(bin_dir: Path, name: str, code: str) -> None:
    script = bin_dir / f"{name}_fake.py"
    script.write_text(code, encoding="utf-8")
    wrapper = bin_dir / name
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)


def _bash() -> str:
    # The release Mac's /bin/bash is 3.2: the scripts must run there.
    return "/bin/bash" if sys.platform == "darwin" and Path("/bin/bash").exists() else (shutil.which("bash") or "bash")


posix = pytest.mark.skipif(sys.platform == "win32", reason="release.sh is bash; releases are cut on a Mac")


def _commit(name: str = "RazorII", email: str = NOREPLY, *, pushed: bool = False, **over: str) -> dict[str, Any]:
    c = {"an": name, "cn": name, "ae": email, "ce": email, "pushed": pushed}
    c.update(over)
    return c


# The suite's files, as release.sh's Gate 1 sees them: test_release.py also runs on its own first.
SUITE = ("test_release", "test_checks", "test_cli", "test_content")
WHEEL = "docpdf-0.2.0-py3-none-any.whl"
WHEEL_BYTES = b"the docpdf 0.2.0 wheel"
SHA = hashlib.sha256(WHEEL_BYTES).hexdigest()
OTHER = "0" * 64


def _pinned(sha: str = SHA, name: str = WHEEL) -> str:
    """A skill or plugin README whose install command pins ``name`` at ``sha``."""
    return (f"Install:\n\n```\ncurl -fsSL -o ~/.local/bin/{name} https://example.com/{name} && "
            f'echo "{sha}  $HOME/.local/bin/{name}" | shasum -a 256 -c - && uv tool install ~/.local/bin/{name}\n```\n')


def _pinned_windows(sha: str = SHA, name: str = WHEEL) -> str:
    """The same, with the skill's Windows check (certutil)."""
    return (f"On Windows:\n\n```\ncurl -fsSL -o ~/.local/bin/{name} https://example.com/{name} && "
            f"[ \"$(certutil -hashfile ~/.local/bin/{name} SHA256 | sed -n 2p | tr -d ' \\r')\" = \"{sha}\" ] && "
            f"uv tool install ~/.local/bin/{name}\n```\n")


class FakeRelease:
    """A temporary repo with release.sh, fake git, gh, pin_wheel.py and suite, and a state file they share."""

    VERSION = "0.2.0"
    DOCS = {"skill": "claude-plugin/skills/docpdf/SKILL.md", "plugin README": "claude-plugin/README.md"}

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.root = tmp / "my répo"
        self.bin = tmp / "bin"
        self.log = tmp / "calls.log"
        self.state_path = tmp / "state.json"
        self.bin.mkdir()
        for d in ("src/docpdf", "scripts", "tests", "tools", "claude-plugin/skills/docpdf"):
            (self.root / d).mkdir(parents=True)
        (self.root / "src/docpdf/__init__.py").write_text(
            f'"""docpdf."""\n\n__version__ = "{self.VERSION}"\n', encoding="utf-8")
        shutil.copy(SCRIPTS / "release.sh", self.root / "scripts/release.sh")
        for name in SUITE:
            (self.root / "tests" / f"{name}.py").write_text(STUB_TEST.replace("{name}", name), encoding="utf-8")
        (self.root / "tools/pin_wheel.py").write_text(STUB_PIN, encoding="utf-8")
        for doc in self.DOCS.values():
            (self.root / doc).write_text(_pinned(), encoding="utf-8")
        _tool(self.bin, "git", FAKE_GIT)
        _tool(self.bin, "gh", FAKE_GH)
        # release.sh waits on GitHub with `sleep 3`; the fakes answer at once, so the waits needn't.
        (self.bin / "sleep").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (self.bin / "sleep").chmod(0o755)
        (self.bin / "scan").write_text(STUB_SCAN, encoding="utf-8")
        (self.bin / "scan").chmod(0o755)
        self.state: dict[str, Any] = {
            "root": str(self.root), "porcelain": "", "user": "RazorII", "email": NOREPLY, "branch": "main",
            "commits": [_commit(pushed=True), _commit()], "remote_main": True, "fast_forward": True,
            "tags": {}, "head": "c0ffee", "remote_tags": [], "push_ok": True, "push_lands": True,
            "immutable": True, "releases": [], "publish_immutable": True,
        }

    def run(self, version: str | None = None, **env: str | None) -> subprocess.CompletedProcess[str]:
        """Run release.sh from the temporary folder, the fakes first on PATH. RELEASE_SCAN is the stub scan unless
        given; None unsets it."""
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")
        e = {k: v for k, v in os.environ.items()
             if k not in {"VIRTUAL_ENV", "SOURCE_DATE_EPOCH", "PYTEST_ADDOPTS", "RELEASE_SCAN"}}
        scan = env.pop("RELEASE_SCAN", f"{self.bin / 'scan'} --strict")
        if scan is not None:
            e["RELEASE_SCAN"] = scan
        e.update(PATH=f"{self.bin}{os.pathsep}{e['PATH']}", FAKE_STATE=str(self.state_path), FAKE_LOG=str(self.log),
                 PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1", **env)
        proc = subprocess.run([_bash(), str(self.root / "scripts/release.sh"), version or self.VERSION],
                              cwd=self.tmp, env=e, capture_output=True, text=True, timeout=300)
        self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        return proc

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def index_of(self, prefix: str, after: int = -1) -> int:
        return next(i for i, c in enumerate(self.calls()) if i > after and c.startswith(prefix))

    def ran(self, prefix: str) -> bool:
        return any(c.startswith(prefix) for c in self.calls())

    def tagged(self) -> bool:
        return any(c.startswith(("git tag", "git push")) for c in self.calls())

    def released(self) -> bool:
        return any(c.startswith("gh release create") for c in self.calls())

    def changed_a_release(self) -> bool:
        return any(c.startswith(("gh release create", "gh release upload", "gh release edit")) for c in self.calls())

    def tagged_and_pushed_before(self) -> None:
        """An earlier run made the tag at HEAD and pushed it."""
        self.state["tags"]["v0.2.0"] = {"type": "tag", "commit": "c0ffee", "tagger": "RazorII", "tagger_email": NOREPLY}
        self.state["remote_tags"] = ["v0.2.0"]

    def release(self) -> dict[str, Any]:
        (found,) = [r for r in self.state["releases"] if r["tag_name"] == "v0.2.0"]
        return found


@pytest.fixture
def rel(tmp_path: Path) -> FakeRelease:
    return FakeRelease(tmp_path)


LISTING = "gh api repos/RazorII/docpdf/releases?per_page=100"
BY_ID = "gh api repos/RazorII/docpdf/releases/41"
# release.sh runs tests/test_release.py on its own before anything else, then (Gate 1) the whole suite.
PRECHECK = "pytest test_release -q -p no:cacheprovider tests/test_release.py"
SUITE_RUN = "-q -p no:cacheprovider -rs --junitxml "
SUITE_RUN_END = "tests"


@posix
def test_release_happy_path(rel: FakeRelease):
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert f"v0.2.0 is published as an immutable release, with {WHEEL} at sha256:{SHA}" in proc.stdout
    order = [rel.index_of(p) for p in (PRECHECK, "git status --porcelain", "git symbolic-ref --short -q HEAD",
                                       "git log --format=%an%n%cn FETCH_HEAD..HEAD",
                                       "pytest test_cli " + SUITE_RUN,
                                       "gh api repos/RazorII/docpdf/immutable-releases",
                                       "pin_wheel --check --out ", "scan --strict ",
                                       "git tag -a v0.2.0 -m docpdf 0.2.0", "git for-each-ref",
                                       "git push --atomic origin HEAD refs/tags/v0.2.0",
                                       "git ls-remote --exit-code --tags origin refs/tags/v0.2.0",
                                       LISTING, "gh release create v0.2.0 --repo RazorII/docpdf --verify-tag --draft",
                                       "gh release upload v0.2.0 ", BY_ID,
                                       "gh release edit v0.2.0 --repo RazorII/docpdf --draft=false")]
    assert order == sorted(order), rel.calls()
    assert rel.calls()[-1] == BY_ID, "the published release is checked last"
    published = rel.release()
    assert published["draft"] is False and published["immutable"] is True
    assert [(x["name"], x["digest"]) for x in published["assets"]] == [(WHEEL, f"sha256:{SHA}")]
    assert rel.state["tags"]["v0.2.0"]["tagger_email"] == NOREPLY
    # The upload is the wheel pin_wheel.py built, under its wheel name, in the folder it was told to keep it in,
    # and the release scan saw that very file.
    (pin,) = [c for c in rel.calls() if c.startswith("pin_wheel ")]
    (upload,) = [c for c in rel.calls() if c.startswith("gh release upload ")]
    (scan,) = [c for c in rel.calls() if c.startswith("scan ")]
    wheel = upload.split()[4]
    assert wheel == pin.split()[-1] + "/" + WHEEL and upload.endswith(" --repo RazorII/docpdf")
    assert scan == f"scan --strict {wheel} sha256={SHA}"


@posix
@pytest.mark.parametrize("scan, says", [
    (None, "RELEASE_SCAN is unset or empty."),
    ("", "RELEASE_SCAN is unset or empty."),
    ("   ", "RELEASE_SCAN holds no command."),
    ("scan --strict\nrm -rf /", "RELEASE_SCAN holds more than one line."),
    ("no-such-release-scan --strict", "RELEASE_SCAN's command isn't found: no-such-release-scan."),
    ("tools/scan", "RELEASE_SCAN's command isn't found: "),
], ids=["unset", "empty", "blank", "two-lines", "not-found", "relative-not-found"])
def test_without_a_release_scan_nothing_runs(rel: FakeRelease, scan: str | None, says: str):
    proc = rel.run(RELEASE_SCAN=scan)
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert "refusing to release" in proc.stderr
    assert rel.calls() == [], "nothing may run before RELEASE_SCAN is checked"


@posix
def test_a_relative_release_scan_is_taken_from_where_the_script_starts(rel: FakeRelease):
    proc = rel.run(RELEASE_SCAN="bin/scan --strict")              # the script starts in rel.tmp, then cds
    assert proc.returncode == 0, proc.stderr
    assert rel.ran("scan --strict ")


@posix
def test_a_failed_release_scan_tags_nothing(rel: FakeRelease):
    proc = rel.run(FAKE_SCAN_RC="1")
    assert proc.returncode != 0 and "the release scan stopped the release" in proc.stderr, proc.stderr
    assert rel.ran("scan --strict ") and not rel.tagged() and not rel.changed_a_release()


@posix
def test_a_failed_pin_check_tags_nothing(rel: FakeRelease):
    proc = rel.run(FAKE_PIN_RC="1")
    assert proc.returncode != 0 and "pin_wheel: claude-plugin/README.md pins another wheel" in proc.stderr
    assert not rel.ran("scan ") and not rel.tagged() and not rel.released()


@posix
@pytest.mark.parametrize("doc, text, says", [
    ("skill", _pinned(OTHER), f"pins {OTHER} for {WHEEL}; the built wheel is {SHA}"),
    ("plugin README", _pinned(OTHER), f"pins {OTHER} for {WHEEL}; the built wheel is {SHA}"),
    ("skill", _pinned() + _pinned(OTHER), f"pins {OTHER} for {WHEEL}, {SHA} for {WHEEL}; the built wheel"),
    ("skill", _pinned(SHA, "docpdf-0.1.9-py3-none-any.whl"),
     f"pins {SHA} for docpdf-0.1.9-py3-none-any.whl; the built wheel is {SHA} for {WHEEL}"),
    ("plugin README", "No install command here.\n", "pins nothing; the built wheel"),
    ("skill", _pinned() + _pinned_windows(OTHER), f"pins {OTHER} for {WHEEL}, {SHA} for {WHEEL}; the built wheel"),
], ids=["skill-other-sha", "plugin-readme-other-sha", "skill-two-shas", "skill-other-wheel", "plugin-readme-no-pin",
        "skill-windows-other-sha"])
def test_the_uploaded_wheel_is_hashed_again_against_both_pins(rel: FakeRelease, doc: str, text: str, says: str):
    # The stub pin_wheel.py passes whatever the docs say: this is release.sh's own check of the file it uploads.
    (rel.root / rel.DOCS[doc]).write_text(text, encoding="utf-8")
    proc = rel.run()
    assert proc.returncode != 0 and f"{rel.DOCS[doc]} {says}" in proc.stderr, proc.stderr
    assert "tools/pin_wheel.py --write" in proc.stderr
    assert not rel.ran("scan ") and not rel.tagged() and not rel.released()


@posix
def test_windows_pins_of_the_built_wheel_pass(rel: FakeRelease):
    (rel.root / rel.DOCS["skill"]).write_text(_pinned() + _pinned_windows(), encoding="utf-8")
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr


@posix
def test_a_wheel_of_another_name_tags_nothing(rel: FakeRelease):
    proc = rel.run(FAKE_WHEEL_NAME="docpdf-0.1.9-py3-none-any.whl")
    assert proc.returncode != 0 and "tools/pin_wheel.py built ['docpdf-0.1.9-py3-none-any.whl']" in proc.stderr
    assert not rel.tagged()


@posix
def test_gate_1_runs_the_whole_suite_after_the_release_tests_on_their_own(rel: FakeRelease):
    assert rel.run().returncode == 0
    runs = [c for c in rel.calls() if c.startswith("pytest ")]
    assert runs[0] == PRECHECK, runs
    gate = [c for c in runs[1:] if c.endswith(" " + SUITE_RUN_END) and SUITE_RUN in c]
    assert sorted(c.split()[1] for c in gate) == sorted(SUITE) and len(runs) == 1 + len(SUITE), runs


@posix
@pytest.mark.parametrize("case, says", [
    ("not-a-version", "not a version"),
    ("version", "is not at 0.3.0"),
    ("dirty", "commit everything first"),
])
def test_the_basic_gates(rel: FakeRelease, case: str, says: str):
    if case == "dirty":
        rel.state["porcelain"] = " M README.md\n"
    proc = rel.run({"not-a-version": "v0.2", "version": "0.3.0"}.get(case))
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert not rel.tagged() and not rel.released()


@posix
@pytest.mark.parametrize("who, says", [
    ({"an": "Someone Else"}, "must be by RazorII"),
    ({"cn": "Someone Else"}, "must be by RazorII"),
    ({"ae": "someone@example.com"}, f"must carry {NOREPLY}"),
    ({"ce": "someone@example.com"}, f"must carry {NOREPLY}"),
])
def test_an_unpushed_commit_by_anyone_else_stops_the_release(rel: FakeRelease, who: dict[str, str], says: str):
    rel.state["commits"].append(_commit(**who))
    proc = rel.run()
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert not rel.tagged() and not rel.ran("pytest test_cli")


@posix
@pytest.mark.parametrize("key, value, says", [("user", "Someone Else", "must be by RazorII"),
                                              ("email", "someone@example.com", f"must carry {NOREPLY}")])
def test_the_identity_the_tag_would_carry_is_checked_first(rel: FakeRelease, key: str, value: str, says: str):
    rel.state[key] = value
    proc = rel.run()
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert not rel.tagged()


@posix
def test_a_merged_contribution_on_main_keeps_its_own_names(rel: FakeRelease):
    rel.state["commits"].insert(0, _commit("Contributor", "contributor@example.com", pushed=True))
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert "git fetch --quiet origin main" in rel.calls()


@posix
def test_without_a_main_on_github_every_commit_is_checked(rel: FakeRelease):
    rel.state["remote_main"] = False
    rel.state["commits"].insert(0, _commit("Contributor", "contributor@example.com", pushed=True))
    proc = rel.run()
    assert proc.returncode != 0 and "must be by RazorII" in proc.stderr
    assert "git log --format=%an%n%cn HEAD" in rel.calls()
    assert not any(c.startswith("git fetch") for c in rel.calls())


@posix
def test_a_failure_to_ask_github_for_main_stops_instead_of_counting_as_no_main(rel: FakeRelease):
    rel.state["remote_main"] = "error"
    rel.state["commits"].insert(0, _commit("Contributor", "contributor@example.com", pushed=True))
    proc = rel.run()
    assert proc.returncode != 0 and "couldn't ask GitHub for its main branch (git ls-remote exit 128)" in proc.stderr
    assert "Could not resolve host" in proc.stderr and "must be by RazorII" not in proc.stderr
    assert not any(c.startswith("git log") for c in rel.calls()) and not rel.tagged()


@posix
@pytest.mark.parametrize("unset", ["user", "email"])
def test_an_unset_git_identity_says_so(rel: FakeRelease, unset: str):
    rel.state[unset] = None
    proc = rel.run()
    assert proc.returncode != 0 and "git config user.name and user.email must be set" in proc.stderr, proc.stderr
    assert not rel.tagged()


@posix
@pytest.mark.parametrize("branch, says", [("feature", "this checkout is on feature"),
                                          (None, "this checkout is on a detached HEAD")])
def test_a_release_is_cut_from_main_only(rel: FakeRelease, branch: str | None, says: str):
    rel.state["branch"] = branch
    proc = rel.run()
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert not rel.tagged() and not rel.ran("pytest test_cli")


@posix
def test_a_main_this_checkout_lacks_stops_the_release(rel: FakeRelease):
    rel.state["fast_forward"] = False
    proc = rel.run()
    assert proc.returncode != 0 and "git pull --ff-only origin main first" in proc.stderr
    assert not rel.tagged()


@posix
@pytest.mark.parametrize("plant", ["FAKE_SKIP", "FAKE_FAIL"])
@pytest.mark.parametrize("test", ["test_checks", "test_cli", "test_content"])
def test_gate_1_refuses_a_skipped_or_failed_test(rel: FakeRelease, plant: str, test: str):
    proc = rel.run(**{plant: test})
    assert proc.returncode != 0 and "the suite must all run and pass" in proc.stderr, proc.stderr
    assert rel.ran(f"pytest {test} ") and not rel.tagged() and not rel.ran("gh ") and not rel.ran("pin_wheel")


@posix
def test_gate_1_refuses_a_skip_in_the_release_tests_their_own_run_lets_through(rel: FakeRelease):
    proc = rel.run(FAKE_SKIP="test_release")
    assert proc.returncode != 0 and "1 skipped" in proc.stderr and "the suite must all run and pass" in proc.stderr
    assert rel.ran("pytest test_cli ") and not rel.tagged() and not rel.ran("gh ")


@posix
def test_a_failing_release_test_stops_before_anything_else(rel: FakeRelease):
    proc = rel.run(FAKE_FAIL="test_release")
    assert proc.returncode != 0
    assert [c for c in rel.calls() if c.startswith("pytest ")] == [PRECHECK]
    assert not rel.ran("git status") and not rel.ran("git log") and not rel.tagged()


@posix
def test_gate_1_refuses_a_suite_that_could_not_collect_a_file(rel: FakeRelease):
    # A file that can't even be imported is an error in the report, never a pass.
    (rel.root / "tests" / "test_checks.py").write_text("import no_such_module_for_docpdf\n", encoding="utf-8")
    proc = rel.run()
    assert proc.returncode != 0 and "the suite must all run and pass" in proc.stderr, proc.stderr
    assert not rel.tagged() and not rel.ran("gh ")


@posix
@pytest.mark.parametrize("answer", ["404", "disabled"])
def test_gate_2_refuses_while_immutable_releases_are_off(rel: FakeRelease, answer: str):
    rel.state["immutable"] = False if answer == "404" else "disabled"
    proc = rel.run()
    assert proc.returncode != 0 and "immutable releases are off" in proc.stderr, proc.stderr
    assert not rel.tagged() and not rel.released() and not rel.ran("pin_wheel")


@posix
@pytest.mark.parametrize("kind, said", [("network", "error connecting to api.github.com"),
                                        ("auth", "Bad credentials (HTTP 401)")])
def test_a_failed_settings_read_says_so_instead_of_calling_it_off(rel: FakeRelease, kind: str, said: str):
    rel.state["gh_fails"] = kind
    proc = rel.run()
    assert proc.returncode != 0 and not rel.tagged()
    assert "couldn't read the immutable-releases setting for RazorII/docpdf: " in proc.stderr
    assert said in proc.stderr and "immutable releases are off" not in proc.stderr


@posix
@pytest.mark.parametrize("tagger", [{"tagger_email": "someone@example.com"}, {"tagger_name": "Someone Else"}])
def test_a_tag_by_anyone_else_is_never_pushed(rel: FakeRelease, tagger: dict[str, str]):
    # git takes the tagger from GIT_COMMITTER_NAME/EMAIL when set, which the config check can't see.
    rel.state.update(tagger)
    proc = rel.run()
    assert proc.returncode != 0 and f"must be by RazorII <{NOREPLY}>" in proc.stderr, proc.stderr
    assert "git tag -a v0.2.0 -m docpdf 0.2.0" in rel.calls()
    assert not any(c.startswith("git push") for c in rel.calls()) and not rel.released()


@posix
def test_a_rerun_accepts_its_own_annotated_tag_at_head(rel: FakeRelease):
    rel.state["tags"]["v0.2.0"] = {"type": "tag", "commit": "c0ffee", "tagger": "RazorII", "tagger_email": NOREPLY}
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert not any(c.startswith("git tag") for c in rel.calls())
    assert "git push --atomic origin HEAD refs/tags/v0.2.0" in rel.calls()


@posix
def test_a_rerun_refuses_its_tag_at_head_by_anyone_else(rel: FakeRelease):
    rel.state["tags"]["v0.2.0"] = {"type": "tag", "commit": "c0ffee", "tagger": "RazorII",
                                   "tagger_email": "someone@example.com"}
    proc = rel.run()
    assert proc.returncode != 0 and "it is by RazorII <someone@example.com>" in proc.stderr
    assert not any(c.startswith("git push") for c in rel.calls())


@posix
@pytest.mark.parametrize("tag", [{"type": "tag", "commit": "0ld"}, {"type": "commit", "commit": "c0ffee"}],
                         ids=["elsewhere", "lightweight"])
def test_a_tag_elsewhere_or_a_lightweight_one_is_never_replaced(rel: FakeRelease, tag: dict[str, str]):
    rel.state["tags"]["v0.2.0"] = dict(tag, tagger="RazorII", tagger_email=NOREPLY)
    proc = rel.run()
    assert proc.returncode != 0 and "is never replaced" in proc.stderr
    assert not any(c.startswith(("git tag", "git push")) for c in rel.calls())


@posix
def test_a_failed_push_publishes_nothing(rel: FakeRelease):
    rel.state["push_ok"] = False
    proc = rel.run()
    assert proc.returncode != 0 and not rel.released()


@posix
def test_a_tag_that_did_not_reach_github_publishes_nothing(rel: FakeRelease):
    rel.state["push_lands"] = False
    proc = rel.run()
    assert proc.returncode != 0 and "v0.2.0 did not reach GitHub" in proc.stderr
    assert not rel.released()


@posix
def test_the_release_listing_lag_is_waited_out(rel: FakeRelease):
    rel.state["lag"] = 1
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert [c for c in rel.calls() if c.startswith("gh api repos/RazorII/docpdf/releases")] == [
        LISTING, LISTING, LISTING, BY_ID, BY_ID], rel.calls()   # before the create, lagging, found; draft, published


@posix
def test_a_digest_github_has_not_worked_out_yet_is_waited_for(rel: FakeRelease):
    rel.state["digest_pending"] = 1
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    edit = rel.index_of("gh release edit")
    assert [c for c in rel.calls()[:edit] if c == BY_ID] == [BY_ID, BY_ID], "pending once, then the digest"


@posix
def test_a_draft_that_never_appears_in_the_listing_stops_the_release(rel: FakeRelease):
    rel.state["lag"] = 99
    proc = rel.run()
    assert proc.returncode != 0 and "the v0.2.0 draft didn't appear on GitHub (state: missing)" in proc.stderr
    assert not rel.ran("gh release upload") and not rel.ran("gh release edit")


@posix
def test_a_digest_github_never_works_out_is_never_published(rel: FakeRelease):
    rel.state["digest_pending"] = 99
    proc = rel.run()
    assert proc.returncode != 0 and f"GitHub hasn't given {WHEEL} on the v0.2.0 draft a digest yet" in proc.stderr
    assert [c for c in rel.calls() if c == BY_ID] == [BY_ID] * 10, "ten looks, then it gives up"
    assert not rel.ran("gh release edit") and rel.release()["draft"] is True


@posix
def test_a_release_github_did_not_make_immutable_is_reported(rel: FakeRelease):
    rel.state["publish_immutable"] = False
    proc = rel.run()
    assert proc.returncode != 0 and "the v0.2.0 release: it isn't immutable" in proc.stderr, proc.stderr
    assert "fix it with the next patch version" in proc.stderr


def _draft(*assets: tuple[str, str | None]) -> dict[str, Any]:
    return {"id": 41, "tag_name": "v0.2.0", "draft": True, "immutable": False,
            "assets": [{"name": n, "digest": d, "state": "uploaded"} for n, d in assets]}


@posix
def test_a_rerun_after_a_published_release_only_checks_it(rel: FakeRelease):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [dict(_draft((WHEEL, f"sha256:{SHA}")), draft=False, immutable=True)]
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert not rel.ran("git tag") and not rel.changed_a_release()
    assert rel.calls()[-2:] == [LISTING, BY_ID]


@posix
def test_a_published_release_without_the_wheel_is_reported_never_changed(rel: FakeRelease):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [dict(_draft(), draft=False, immutable=True)]
    proc = rel.run()
    assert proc.returncode != 0 and f"the v0.2.0 release: {WHEEL} isn't attached" in proc.stderr, proc.stderr
    assert "A published release never changes: fix it with the next patch version" in proc.stderr
    assert not rel.changed_a_release()


@posix
def test_a_rerun_uploads_the_wheel_to_a_draft_without_it(rel: FakeRelease):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [_draft()]
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert not rel.released() and rel.ran("gh release upload v0.2.0 ") and rel.ran("gh release edit v0.2.0 ")
    assert [(x["name"], x["digest"]) for x in rel.release()["assets"]] == [(WHEEL, f"sha256:{SHA}")]
    assert rel.release()["draft"] is False


@posix
def test_a_rerun_publishes_a_draft_that_holds_the_wheel(rel: FakeRelease):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [_draft((WHEEL, f"sha256:{SHA}"))]
    proc = rel.run()
    assert proc.returncode == 0, proc.stderr
    assert not rel.released() and not rel.ran("gh release upload")
    assert rel.index_of(BY_ID) < rel.index_of("gh release edit v0.2.0 ") < rel.index_of(BY_ID, rel.index_of("gh release edit"))
    assert rel.release()["draft"] is False and rel.release()["immutable"] is True


@posix
@pytest.mark.parametrize("assets, says", [
    ([(WHEEL, f"sha256:{OTHER}")], f"{WHEEL} has digest sha256:{OTHER}, the skill pins sha256:{SHA}"),
    ([(WHEEL, f"sha256:{SHA}"), ("notes.txt", "sha256:" + "1" * 64)],
     f"notes.txt is attached, and only {WHEEL} belongs there"),
    ([("docpdf-0.2.0.tar.gz", "sha256:" + "1" * 64)], f"{WHEEL} isn't attached"),
], ids=["wrong-digest", "extra-asset", "other-asset"])
def test_a_draft_holding_anything_else_stops_until_it_is_deleted_on_github(rel: FakeRelease, assets, says: str):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [_draft(*assets)]
    proc = rel.run()
    assert proc.returncode != 0 and says in proc.stderr, proc.stderr
    assert "A draft can still change: delete those assets on GitHub, then run this again" in proc.stderr
    assert not rel.changed_a_release()


@posix
def test_an_upload_github_stored_at_another_digest_is_never_published(rel: FakeRelease):
    rel.state["upload_digest"] = f"sha256:{OTHER}"
    proc = rel.run()
    assert proc.returncode != 0 and f"the v0.2.0 draft: {WHEEL} has digest sha256:{OTHER}" in proc.stderr, proc.stderr
    assert "delete those assets on GitHub, then run this again" in proc.stderr
    assert rel.ran("gh release upload") and not rel.ran("gh release edit")
    assert rel.release()["draft"] is True


@posix
def test_more_than_one_release_for_the_tag_stops_the_release(rel: FakeRelease):
    rel.tagged_and_pushed_before()
    rel.state["releases"] = [_draft(), dict(_draft(), id=42)]
    proc = rel.run()
    assert proc.returncode != 0 and "GitHub has 2 releases for v0.2.0: delete the extra drafts" in proc.stderr
    assert not rel.changed_a_release()
