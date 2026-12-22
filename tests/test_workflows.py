"""The workflows: install-smoke.yml installs a release the way the skill does, and safely; test.yml tries the
skill's install lines on every system; provenance.yml rebuilds a published release's wheel and attests it.

* install-smoke is started by hand only, with a read-only token, no stored secrets and a checkout that keeps no
  credentials.
* Every action in every workflow is pinned to a 40-hex commit SHA, with its tag in a comment.
* No run script in install-smoke holds a ``${{ ... }}`` expression: the tag reaches the shell only through an
  environment variable.
* install-smoke runs the skill's own lines as written on all three systems; test.yml runs them against an
  earlier published wheel (``--as``), with a read-only token, and ci-ok waits for that job too.
* provenance runs only when a release is published. Its rebuild job, on macOS like the release build (whose zlib
  compresses the wheel) and with a read-only token, builds the wheel the way scripts/release.sh does with Python
  3.12, logs that Python and its zlib, and fails unless it is the released wheel byte for byte; only then does the
  attest job, the one job that may sign (id-token) and store an attestation, run GitHub's attest action and
  nothing else.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SMOKE = WORKFLOWS / "install-smoke.yml"
TEST = WORKFLOWS / "test.yml"
PROVENANCE = WORKFLOWS / "provenance.yml"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$", re.M)


def run_scripts(text: str) -> list[str]:
    """Each ``run: |`` block's lines, by indentation."""
    blocks, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:-\s+)?run:\s*(\|)?(.*)$", lines[i])
        if m:
            if not m.group(2):
                blocks.append(m.group(3))
            else:
                ind, body = len(m.group(1)), []
                i += 1
                while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > ind):
                    body.append(lines[i])
                    i += 1
                blocks.append("\n".join(body))
                continue
        i += 1
    return blocks


def test_started_by_hand_read_only_and_no_secrets():
    text = SMOKE.read_text(encoding="utf-8")
    assert re.search(r"^on:\n  workflow_dispatch:", text, re.M)
    assert "pull_request_target" not in text and "secrets." not in text
    assert re.search(r"^permissions:\n  contents: read\n", text, re.M)
    assert "persist-credentials: false" in text


@pytest.mark.parametrize("workflow", [SMOKE, TEST, PROVENANCE], ids=["install-smoke", "test", "provenance"])
def test_every_action_is_pinned_to_a_commit_with_its_tag(workflow: Path):
    uses = USES.findall(workflow.read_text(encoding="utf-8"))
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r"\s+#\s*v\d+(\.\d+){0,2}\s*", rest), (ref, rest)


@pytest.mark.parametrize("workflow", [SMOKE, PROVENANCE], ids=["install-smoke", "provenance"])
def test_no_run_script_holds_an_expression(workflow: Path):
    scripts = run_scripts(workflow.read_text(encoding="utf-8"))
    assert len(scripts) >= 2
    for s in scripts:
        assert "${{" not in s, s


def test_it_runs_the_skills_own_lines_everywhere():
    text = SMOKE.read_text(encoding="utf-8")
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in text
    assert "shell: bash" in text
    assert "python tools/try_install_lines.py\n" in text, "install-smoke runs the skill's lines as written, no --as"
    ci = TEST.read_text(encoding="utf-8")
    assert "tools/try_install_lines.py --as " in ci and "needs: [test, install-lines]" in ci


def test_the_install_lines_job_runs_everywhere_with_a_read_only_token():
    ci = TEST.read_text(encoding="utf-8")
    job = re.search(r"^  install-lines:\n(.*?)(?=^  \S)", ci, re.M | re.S)
    assert job, "test.yml has no install-lines job"
    body = job.group(1)
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in body and "shell: bash" in body
    assert re.search(r"^    permissions:\n      contents: read\n", body, re.M)
    assert "persist-credentials: false" in body
    assert re.search(r"--as \d+\.\d+\.\d+ [0-9a-f]{64}\b", body), "--as names a published version and its SHA-256"


def _job(text: str, name: str) -> str:
    job = re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S)
    assert job, f"no {name} job"
    return job.group(1)


def test_provenance_runs_on_a_published_release_with_least_privilege():
    text = PROVENANCE.read_text(encoding="utf-8")
    assert re.search(r"^on:\n  release:\n    types: \[published\]\n\n", text, re.M), "only a published release"
    assert "pull_request_target" not in text and "secrets." not in text
    assert re.search(r"^permissions:\n  contents: read\n\n", text, re.M)
    assert re.findall(r"^  (\w[\w-]*):\n", text.split("\njobs:\n", 1)[1], re.M) == ["rebuild", "attest"]
    rebuild, attest = _job(text, "rebuild"), _job(text, "attest")
    assert re.search(r"^    runs-on: macos-15\n", rebuild, re.M), "the release wheel is built on macOS, with its zlib"
    assert re.search(r"^    runs-on: ubuntu-24.04\n", attest, re.M)
    assert re.search(r"^      UV_PYTHON: \"3\.12\"\n", rebuild, re.M), \
        "uv builds with 3.12, never the image's Python 3.9, which docpdf doesn't allow"
    assert re.search(r"^    permissions:\n      contents: read\n    \S", rebuild, re.M)
    assert re.search(r"^    permissions:\n      contents: read\n      id-token: write\n      attestations: write\n"
                     r"    \S", attest, re.M)
    assert "persist-credentials: false" in rebuild and "enable-cache: false" in rebuild


def test_provenance_attests_only_the_wheel_release_sh_builds():
    text = PROVENANCE.read_text(encoding="utf-8")
    rebuild, attest = _job(text, "rebuild"), _job(text, "attest")
    release = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert "tools/pin_wheel.py --check --out " in release, "release.sh builds the wheel with pin_wheel.py"
    assert 'python3 tools/pin_wheel.py --check --out "$RUNNER_TEMP/rebuilt"' in rebuild, "the same build"
    assert 'releases/download/$TAG/$wheel"' in rebuild
    assert '[ "$rebuilt" = "$released" ] ||' in rebuild, "a mismatch fails the job"
    assert rebuild.index("zlib.ZLIB_RUNTIME_VERSION") < rebuild.index('[ "$rebuilt" = "$released" ]'), \
        "the log shows the Python and zlib before the digests are compared"
    assert "needs: rebuild" in attest and "run:" not in attest, "the attest job only attests"
    assert [ref.split("@")[0] for ref, _ in USES.findall(attest)] == ["actions/attest-build-provenance"]
    assert "subject-digest: sha256:${{ needs.rebuild.outputs.sha256 }}" in attest


def test_the_suite_also_runs_on_the_oldest_python_and_pypdf_allowed():
    """The floors in pyproject.toml are the ones CI tests, in a row of the matrix that ci-ok waits for."""
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    python = re.search(r'^requires-python = ">=(\d+\.\d+)"$', project, re.M).group(1)
    pypdf = re.search(r'"pypdf>=([\d.]+),<\d+"', project).group(1)
    job = _job(TEST.read_text(encoding="utf-8"), "test")
    assert f'{{ os: ubuntu-24.04, python: "{python}", pypdf: "pypdf=={pypdf}" }}' in job
    assert "python-version: ${{ matrix.python }}" in job and '"${{ matrix.pypdf }}"' in job
    for system in ("ubuntu-latest", "macos-latest", "windows-latest"):
        assert f'{{ os: {system}, python: "3.12", pypdf: "pypdf" }}' in job, "the newest pypdf, on every system"


def test_run_scripts_sees_blocks():
    assert run_scripts("steps:\n  - run: |\n      a\n      b\n  - run: c\n") == ["      a\n      b", "c"]
