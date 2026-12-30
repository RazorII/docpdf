"""The workflows: install-smoke.yml installs a release the way the README says, and safely; test.yml runs the
suite on every system; provenance.yml rebuilds a published release's wheel and attests it.

* install-smoke is started by hand only, with a read-only token, no stored secrets and no checkout.
* Every action in every workflow is pinned to a 40-hex commit SHA, with its tag in a comment.
* No run script in install-smoke holds a ``${{ ... }}`` expression: the tag reaches the shell only through an
  environment variable.
* install-smoke checks the wheel against the SHA-256 the release lists, installs it by its address and checks the
  version, on all three systems. The tests run those two steps with stand-in commands.
* test.yml also builds the wheel on macOS. Its ci-ok job says the wheel's SHA-256, which scripts/release.sh compares
  with its own. On macOS a LibreOffice install that fails or hangs gets a second try.
* provenance runs only when a release is published. Its rebuild job, on macOS like the release build (whose zlib
  compresses the wheel) and with a read-only token, builds the wheel the way scripts/release.sh does with Python
  3.12, logs that Python and its zlib, and fails unless it is the released wheel byte for byte; only then does the
  attest job, the one job that may sign (id-token) and store an attestation, run GitHub's attest action and
  nothing else.
* pypi-publish uploads a published release's own wheel to PyPI, checked before and after, without a stored token.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SMOKE = WORKFLOWS / "install-smoke.yml"
TEST = WORKFLOWS / "test.yml"
PROVENANCE = WORKFLOWS / "provenance.yml"
PYPI = WORKFLOWS / "pypi-publish.yml"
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
    assert "actions/checkout" not in text, "it installs what the release ships, nothing from the repository"


@pytest.mark.parametrize("workflow", [SMOKE, TEST, PROVENANCE, PYPI], ids=["install-smoke", "test", "provenance", "pypi"])
def test_every_action_is_pinned_to_a_commit_with_its_tag(workflow: Path):
    uses = USES.findall(workflow.read_text(encoding="utf-8"))
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r"\s+#\s*v\d+(\.\d+){0,2}\s*", rest), (ref, rest)


@pytest.mark.parametrize("workflow", [SMOKE, PROVENANCE, PYPI], ids=["install-smoke", "provenance", "pypi"])
def test_no_run_script_holds_an_expression(workflow: Path):
    scripts = run_scripts(workflow.read_text(encoding="utf-8"))
    assert len(scripts) >= 2
    for s in scripts:
        assert "${{" not in s, s


def test_install_smoke_installs_the_checked_release_wheel_everywhere():
    text = SMOKE.read_text(encoding="utf-8")
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in text and "shell: bash" in text
    order = [text.index(s) for s in ('^v[0-9]+\\.[0-9]+\\.[0-9]+$', "releases/tags/$TAG", "| .digest", "curl -fsSL",
                                     "sha256sum -c -", 'uv tool install "$WHEEL_URL"', "docpdf ${TAG#v}")]
    assert order == sorted(order), "the tag, the release's digest, the download, its check, the install, the version"


def test_one_check_waits_for_every_test_job():
    ci = TEST.read_text(encoding="utf-8")
    jobs = re.findall(r"^  (\w[\w-]*):\n", ci.split("\njobs:\n", 1)[1], re.M)
    assert jobs == ["test", "wheel", "ci-ok"]
    ok = _job(ci, "ci-ok")
    assert "if: always()" in ok and "needs: [test, wheel]" in ok
    for name, job in (("TESTS", "test"), ("WHEEL", "wheel")):
        assert f"          {name}: ${{{{ needs.{job}.result }}}}\n" in ok
        assert f'          [ "${name}" = success ]\n' in ok


def test_a_failed_or_hung_libreoffice_install_on_a_mac_gets_a_second_try():
    job = _job(TEST.read_text(encoding="utf-8"), "test")
    first, second = re.findall(r"^      - name: Install LibreOffice \(macOS\).*?(?=^      - )", job, re.M | re.S)
    assert "        id: mac-office\n" in first and "        continue-on-error: true\n" in first
    assert "        if: runner.os == 'macOS' && steps.mac-office.outcome == 'failure'\n" in second
    assert "continue-on-error" not in second, "the job fails when the second try does"
    for step in (first, second):
        assert re.search(r"^        timeout-minutes: \d+$", step, re.M)
    assert second.index('rm -rf "$(brew --cache)/downloads"') < second.index("brew install --cask --force libreoffice")


def test_ci_builds_the_wheel_as_provenance_does():
    """scripts/release.sh compares this job's SHA-256 with its own before it tags."""
    wheel, rebuild = _job(TEST.read_text(encoding="utf-8"), "wheel"), _job(PROVENANCE.read_text(encoding="utf-8"), "rebuild")
    for line in ("    runs-on: macos-15\n", '      UV_PYTHON: "3.12"\n', '          version: "0.13.5"\n',
                 "          enable-cache: false\n", "          persist-credentials: false\n",
                 '        run: python3 tools/build_wheel.py --out "$RUNNER_TEMP/rebuilt"\n'):
        assert line in wheel and line in rebuild, line
    assert USES.findall(wheel) == USES.findall(rebuild)


posix = pytest.mark.skipif(sys.platform == "win32", reason="the workflow's shell steps are run with stand-in commands")


def _step(workflow: Path, holds: str) -> str:
    (script,) = [s for s in run_scripts(workflow.read_text(encoding="utf-8")) if holds in s]
    return script


def _run_step(tmp_path: Path, script: str, env_: dict[str, str] | None = None,
              **commands: str) -> subprocess.CompletedProcess:
    """Run a step as GitHub does, bash -eo pipefail, with stand-ins for the commands that reach the network."""
    stand_ins = tmp_path / "bin"
    stand_ins.mkdir()
    for name, body in commands.items():
        (stand_ins / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (stand_ins / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{stand_ins}{os.pathsep}{os.environ['PATH']}", RUNNER_TEMP=str(tmp_path),
               GITHUB_ENV=str(tmp_path / "env"), GITHUB_OUTPUT=str(tmp_path / "output"), GITHUB_REPOSITORY="RazorII/docpdf", GITHUB_WORKSPACE=str(tmp_path),
               **{"TAG": "v0.2.0", "WHEEL_URL": "https://example.com/a.whl", **(env_ or {})})
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", textwrap.dedent(script)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)


@posix
@pytest.mark.parametrize("shipped, passes", [("the wheel", True), ("another file", False)])
def test_install_smoke_stops_at_a_download_with_another_sha256(tmp_path: Path, shipped: str, passes: bool):
    listed = hashlib.sha256(b"the wheel").hexdigest()
    done = _run_step(tmp_path, _step(SMOKE, "curl -fsSL"), gh=f"echo sha256:{listed}",
                     curl=f'while [ "$1" != -o ]; do shift; done; printf %s "{shipped}" > "$2"')
    assert (done.returncode == 0) is passes, done.stderr
    assert (tmp_path / "env").exists() is passes, "nothing is installed after a mismatch"


@posix
@pytest.mark.parametrize("says, passes", [("docpdf 0.2.0", True), ("docpdf 0.1.9", False), ("", False)])
def test_install_smoke_stops_at_another_version(tmp_path: Path, says: str, passes: bool):
    done = _run_step(tmp_path, _step(SMOKE, "uv tool install"), docpdf=f"echo {says}",
                     uv=f'[ "$2" = dir ] && echo "{tmp_path / "bin"}" || true')
    assert (done.returncode == 0) is passes, done.stderr


@posix
def test_the_wheel_job_says_what_it_built(tmp_path: Path):
    (tmp_path / "rebuilt").mkdir()
    (tmp_path / "rebuilt" / "docpdf-0.2.0-py3-none-any.whl").write_bytes(b"the wheel")
    done = _run_step(tmp_path, _step(TEST, "rev-parse HEAD"), git="echo c0ffee",
                     shasum='exec python3 -c "import hashlib, sys; '
                            "print(hashlib.sha256(open(sys.argv[-1], 'rb').read()).hexdigest() + '  x')\" \"$@\"")
    assert done.returncode == 0, done.stderr
    sha = hashlib.sha256(b"the wheel").hexdigest()
    said = f"commit c0ffee builds docpdf-0.2.0-py3-none-any.whl sha256:{sha}\n"
    assert done.stdout == said
    assert (tmp_path / "output").read_text(encoding="utf-8") == "built=" + said


@posix
@pytest.mark.parametrize("tests, wheel, built, passes", [
    ("success", "success", "commit c0ffee builds a.whl sha256:0", True),
    ("failure", "success", "commit c0ffee builds a.whl sha256:0", False),
    ("success", "cancelled", "", False),
    ("success", "success", "", False),
])
def test_ci_ok_passes_the_wheels_sha256_on(tmp_path: Path, tests: str, wheel: str, built: str, passes: bool):
    """ci-ok runs again in every rerun. The wheel job doesn't, and its new check run has no annotations then."""
    job = _job(TEST.read_text(encoding="utf-8"), "ci-ok")
    assert "          BUILT: ${{ needs.wheel.outputs.built }}\n" in job
    assert "      built: ${{ steps.said.outputs.built }}\n" in _job(TEST.read_text(encoding="utf-8"), "wheel")
    done = _run_step(tmp_path, _step(TEST, "::notice"), {"TESTS": tests, "WHEEL": wheel, "BUILT": built})
    assert (done.returncode == 0) is passes, done.stderr
    assert (f"::notice title=wheel::{built}\n" in done.stdout) is passes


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
    assert 'tools/build_wheel.py --commit "$head_sha" --out ' in release, "release.sh builds the wheel with build_wheel.py"
    assert 'python3 tools/build_wheel.py --out "$RUNNER_TEMP/rebuilt"' in rebuild, "the same build"
    assert 'releases/download/$TAG/$wheel"' in rebuild
    assert '[ "$rebuilt" = "$released" ] ||' in rebuild, "a mismatch fails the job"
    assert rebuild.index("zlib.ZLIB_RUNTIME_VERSION") < rebuild.index('[ "$rebuilt" = "$released" ]'), \
        "the log shows the Python and zlib before the digests are compared"
    assert "needs: rebuild" in attest and "run:" not in attest, "the attest job only attests"
    assert [ref.split("@")[0] for ref, _ in USES.findall(attest)] == ["actions/attest-build-provenance"]
    assert "subject-digest: sha256:${{ needs.rebuild.outputs.sha256 }}" in attest


def test_the_pypi_upload_has_least_privilege_and_no_token():
    text = PYPI.read_text(encoding="utf-8")
    assert re.search(r"^on:\n  release:\n    types: \[published\]\n  workflow_dispatch:\n    inputs:\n      tag:\n", text, re.M)
    assert "pull_request_target" not in text and "secrets." not in text and "actions/checkout" not in text
    assert re.search(r"^permissions:\n  contents: read\n\n", text, re.M)
    assert re.findall(r"^  (\w[\w-]*):\n", text.split("\njobs:\n", 1)[1], re.M) == ["publish"]
    job = _job(text, "publish")
    assert "    runs-on: ubuntu-24.04\n" in job and "    environment: pypi\n" in job
    assert re.search(r"^    permissions:\n      contents: read\n      id-token: write\n    \S", job, re.M)
    assert [ref.split("@")[0] for ref, _ in USES.findall(job)] == ["pypa/gh-action-pypi-publish"]
    assert not re.search(r"^\s+(repository-url|user|password):", job, re.M), "PyPI itself, by trusted publishing"
    order = [job.index(s) for s in ("- name: The tag", "- name: The release's wheel", "- uses: pypa/", "- name: PyPI's copy")]
    assert order == sorted(order)


def _release(**changes) -> str:
    sha = hashlib.sha256(b"the wheel").hexdigest()
    asset = {"name": "docpdf-0.3.0-py3-none-any.whl", "state": "uploaded", "digest": f"sha256:{sha}"}
    asset.update(changes.pop("asset", {}))
    release = {"tag_name": "v0.3.0", "draft": False, "prerelease": False, "immutable": True, "assets": [asset]}
    release.update(changes)
    return json.dumps(release)


GIVE = 'while [ "$1" != -o ]; do shift; done; '


@posix
@pytest.mark.parametrize("tag, passes", [("v0.3.0", True), ("0.3.0", False), ("v0.3.0; ls", False), ("v0.3.0rc1", False)])
def test_the_pypi_upload_takes_a_release_tag_only(tmp_path: Path, tag: str, passes: bool):
    done = _run_step(tmp_path, _step(PYPI, "the release's tag isn't vX.Y.Z"), {"TAG": tag})
    assert (done.returncode == 0) is passes


@posix
@pytest.mark.parametrize("release, shipped, passes", [
    (_release(), "the wheel", True),
    (_release(), "another file", False),
    (_release(tag_name="v0.2.0"), "the wheel", False),
    (_release(draft=True), "the wheel", False),
    (_release(prerelease=True), "the wheel", False),
    (_release(immutable=False), "the wheel", False),
    (_release(assets=[]), "the wheel", False),
    (_release(asset={"name": "other-0.3.0-py3-none-any.whl"}), "the wheel", False),
    (_release(asset={"digest": None}), "the wheel", False),
])
def test_only_the_releases_own_wheel_goes_to_pypi(tmp_path: Path, release: str, shipped: str, passes: bool):
    (tmp_path / "answer.json").write_text(release, encoding="utf-8")
    done = _run_step(tmp_path, _step(PYPI, "mkdir dist"), {"TAG": "v0.3.0"}, gh=f'cat "{tmp_path}/answer.json"',
                     curl=f'{GIVE}printf %s "{shipped}" > "$2"')
    assert (done.returncode == 0) is passes, done.stderr


@posix
@pytest.mark.parametrize("change, copy, passes", [
    ({}, "the wheel", True),
    ({}, "another file", False),
    ({"digests": {"sha256": "0" * 64}}, "the wheel", False),
    ({"filename": "docpdf-0.3.0.tar.gz"}, "the wheel", False),
    ({"yanked": True}, "the wheel", False),
    ({"url": "https://example.com/docpdf-0.3.0-py3-none-any.whl"}, "the wheel", False),
])
def test_pypis_copy_has_to_be_the_releases_wheel(tmp_path: Path, change: dict, copy: str, passes: bool):
    name = "docpdf-0.3.0-py3-none-any.whl"
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / name).write_bytes(b"the wheel")
    listed = {"filename": name, "digests": {"sha256": hashlib.sha256(b"the wheel").hexdigest()}, "yanked": False,
              "url": f"https://files.pythonhosted.org/packages/ab/{name}", **change}
    (tmp_path / "answer.json").write_text(json.dumps({"urls": [listed]}), encoding="utf-8")
    done = _run_step(tmp_path, _step(PYPI, 'mkdir "$RUNNER_TEMP/pypi"'), {"TAG": "v0.3.0"},
                     curl=f'{GIVE}case "$2" in *.json) cat "{tmp_path}/answer.json" > "$2";; *) printf %s "{copy}" > "$2";; esac')
    assert (done.returncode == 0) is passes, done.stderr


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
