"""The workflows: install-smoke.yml installs a release the way the skill does, and safely; test.yml tries the
skill's install lines on every system.

* install-smoke is started by hand only, with a read-only token, no stored secrets and a checkout that keeps no
  credentials.
* Every action in both workflows is pinned to a 40-hex commit SHA, with its tag in a comment.
* No run script in install-smoke holds a ``${{ ... }}`` expression: the tag reaches the shell only through an
  environment variable.
* install-smoke runs the skill's own lines as written on all three systems; test.yml runs them against an
  earlier published wheel (``--as``), with a read-only token, and ci-ok waits for that job too.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SMOKE = WORKFLOWS / "install-smoke.yml"
TEST = WORKFLOWS / "test.yml"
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


@pytest.mark.parametrize("workflow", [SMOKE, TEST], ids=["install-smoke", "test"])
def test_every_action_is_pinned_to_a_commit_with_its_tag(workflow: Path):
    uses = USES.findall(workflow.read_text(encoding="utf-8"))
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r"\s+#\s*v\d+(\.\d+){0,2}\s*", rest), (ref, rest)


def test_no_run_script_holds_an_expression():
    scripts = run_scripts(SMOKE.read_text(encoding="utf-8"))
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


def test_run_scripts_sees_blocks():
    assert run_scripts("steps:\n  - run: |\n      a\n      b\n  - run: c\n") == ["      a\n      b", "c"]
