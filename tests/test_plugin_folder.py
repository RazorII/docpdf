"""The plugin folder holds only what the Claude plugin directory accepts.

* No file shows a download-and-run command: no install or download command (``curl``, ``pip install``,
  ``uv tool install``, ``winget install`` and the like), no ``releases/download/`` URL and no SHA-256. The directory
  refuses a plugin that shows one and asks it to point to the tool's own install instructions instead, so the plugin
  installs neither docpdf nor LibreOffice.
* No ``bin/``, no package-manager config, no hooks and no ``.mcp.json``: the plugin is one skill that runs the docpdf
  command, nothing that runs on its own.
* Only Markdown, JSON, YAML, plain text and image files, each text file under 256 KiB, and none that starts with ``#!``.
* plugin.json has no ``network`` field: the directory refuses it from a publisher it hasn't verified. PRIVACY.md says
  what is contacted. The local ``claude plugin validate --strict`` doesn't show this one.
* SKILL.md's frontmatter keys are a subset of the directory's list, and no file names a ``${CLAUDE_*}`` variable.
* The plugin README has at least 40 words outside code blocks and at least three example prompts.

Each rule is a function that returns problems, tested on planted folders as well as the real one.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "claude-plugin"
SKILL = "skills/docpdf/SKILL.md"

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
ALLOWED_SUFFIXES = {".md", ".json", ".txt", ".yaml", ".yml"} | IMAGES
MAX_TEXT_BYTES = 256 * 1024
FRONTMATTER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
PACKAGE_MANAGER_FILES = {
    ".npmrc", ".yarnrc", ".yarnrc.yml", "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
    "uv.toml", "uv.lock", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile", "Pipfile.lock",
    "poetry.lock", "pip.conf", "pip.ini", ".python-version", "Gemfile", "Cargo.toml", "go.mod", "Brewfile",
}
CLAUDE_VAR = re.compile(r"\$\{CLAUDE_[A-Za-z0-9_]*\}")
# Commands, not the word "install": the skill and the README say "install" in plain prose. `claude plugin install`
# is how the plugin itself gets in.
INSTALL_COMMANDS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:curl|wget|uv\s+tool\s+install|uv\s+pip\s+install|pip3?\s+install|pipx|uvx|uv\s+run|npx|"
    r"brew\s+install|winget\s+install|choco\s+install|apt(?:-get)?\s+install|dnf\s+install|git\s+clone|certutil|"
    r"Invoke-WebRequest|iwr)(?![A-Za-z0-9_-])", re.I)
RELEASE_DOWNLOAD = re.compile(r"releases/download/")
SHA256 = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")


def _files(plugin: Path) -> list[Path]:
    return sorted(p for p in plugin.rglob("*") if p.is_file() and p.name != ".DS_Store")


def structure_problems(plugin: Path) -> list[str]:
    problems = [f"{p.name}/: a plugin folder has no {p.name}/" for p in sorted(plugin.rglob("*"))
                if p.is_dir() and p.name in {"bin", "hooks"}]
    for p in _files(plugin):
        rel = p.relative_to(plugin).as_posix()
        if p.name in PACKAGE_MANAGER_FILES:
            problems.append(f"{rel}: package-manager config")
        if p.name in {".mcp.json", "hooks.json"}:
            problems.append(f"{rel}: no MCP servers or hooks")
        if p.read_bytes().startswith(b"#!"):
            problems.append(f"{rel}: starts with #!, so it's a program")
        if p.suffix.lower() not in ALLOWED_SUFFIXES:
            problems.append(f"{rel}: file type {p.suffix or '(none)'} isn't allowed")
        elif p.suffix.lower() not in IMAGES:
            if p.stat().st_size > MAX_TEXT_BYTES:
                problems.append(f"{rel}: {p.stat().st_size} bytes, over 256 KiB")
            if CLAUDE_VAR.search(p.read_text(encoding="utf-8", errors="replace")):
                problems.append(f"{rel}: names a ${{CLAUDE_*}} variable")
    manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return problems + [f"plugin.json declares {k}" for k in ("hooks", "mcpServers", "lspServers", "network")
                       if k in manifest]


def download_problems(plugin: Path) -> list[str]:
    """Every install or download command, release-download URL and SHA-256 in the plugin's text files."""
    problems = []
    for p in _files(plugin):
        if p.suffix.lower() in IMAGES:
            continue
        rel = p.relative_to(plugin).as_posix()
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            for what, rx in (("an install or download command", INSTALL_COMMANDS),
                             ("a release-download URL", RELEASE_DOWNLOAD), ("a SHA-256", SHA256)):
                problems += [f"{rel}:{n}: {what} ({m.group(0)!r})" for m in rx.finditer(line)]
    return problems


def skill_problems(text: str) -> list[str]:
    block = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not block:
        return ["SKILL.md has no frontmatter block"]
    keys = dict(re.findall(r"^([A-Za-z0-9_-]+):[ \t]*(.*)$", block.group(1), re.M))
    return [f"frontmatter key {k!r} isn't allowed" for k in sorted(set(keys) - FRONTMATTER_KEYS)] + [
        f"frontmatter has no {k}" for k in ("name", "description") if not keys.get(k, "").strip()]


def readme_problems(text: str) -> list[str]:
    words = len(re.sub(r"```.*?```", " ", text, flags=re.S).split())
    problems = [] if words >= 40 else [f"README has {words} words outside code blocks, at least 40 needed"]
    examples = re.search(r"^## Examples\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    n = len(re.findall(r"^- ", examples.group(1), flags=re.M)) if examples else 0
    return problems + ([] if n >= 3 else [f"README '## Examples' lists {n} prompts, at least 3 needed"])


# --- the real plugin folder

def test_the_plugin_shows_no_download_and_run_command():
    assert download_problems(PLUGIN) == []


def test_the_plugin_folder_holds_what_the_directory_accepts():
    assert structure_problems(PLUGIN) == []
    assert skill_problems((PLUGIN / SKILL).read_text(encoding="utf-8")) == []
    assert readme_problems((PLUGIN / "README.md").read_text(encoding="utf-8")) == []


# --- the rules catch what they're for

@pytest.fixture
def planted(tmp_path: Path) -> Path:
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin" / "plugin.json").write_text('{"name": "example"}', encoding="utf-8")
    (tmp_path / "SKILL.md").write_text("Body.\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("line, what", [
    ("curl -fsSL -o x https://example.com/x", "an install or download command ('curl')"),
    ("wget https://example.com/x", "('wget')"),
    ("uv tool install example", "('uv tool install')"),
    ("python3 -m pip install --user example", "('pip install')"),
    ("pipx install example", "('pipx')"),
    ("`uvx example`", "('uvx')"),
    ("- macOS: `brew install --cask libreoffice`", "('brew install')"),
    ("- Windows: `winget install TheDocumentFoundation.LibreOffice`", "('winget install')"),
    ("sudo apt install libreoffice-writer", "('apt install')"),
    ("sudo apt-get install -y libreoffice-writer", "('apt-get install')"),
    ("git clone https://example.com/x.git", "('git clone')"),
    ("certutil -hashfile x SHA256", "('certutil')"),
    ("https://github.com/RazorII/docpdf/releases/download/v0.1.9/x.whl", "a release-download URL"),
    ("a" * 64, "a SHA-256"),
])
def test_a_planted_install_is_found(planted: Path, line: str, what: str):
    assert download_problems(planted) == []
    (planted / "SKILL.md").write_text(f"Body.\n\n{line}\n", encoding="utf-8")
    found = download_problems(planted)
    assert len(found) == 1 and found[0].startswith("SKILL.md:3: ") and what in found[0], found


def test_plain_words_about_installing_pass(planted: Path):
    (planted / "SKILL.md").write_text(
        "This plugin doesn't install docpdf. Point them to the install instructions at "
        "https://github.com/RazorII/docpdf#install, and offer to install the font.\n"
        "`\"$(uv tool dir --bin)/docpdf\" --version`, when uv is installed\n"
        "claude plugin install docpdf@razorii\n", encoding="utf-8")
    assert download_problems(planted) == []


def test_structure_problems_are_found(planted: Path):
    assert structure_problems(planted) == []
    (planted / "bin").mkdir()
    (planted / ".mcp.json").write_text("{}", encoding="utf-8")
    (planted / "uv.lock").write_text("", encoding="utf-8")
    (planted / "long.md").write_text("x" * (MAX_TEXT_BYTES + 1), encoding="utf-8")
    (planted / "var.md").write_text("${CLAUDE_PLUGIN_ROOT}", encoding="utf-8")
    (planted / ".claude-plugin" / "plugin.json").write_text('{"hooks": {}}', encoding="utf-8")
    assert structure_problems(planted) == [
        "bin/: a plugin folder has no bin/", ".mcp.json: no MCP servers or hooks",
        f"long.md: {MAX_TEXT_BYTES + 1} bytes, over 256 KiB", "uv.lock: package-manager config",
        "uv.lock: file type .lock isn't allowed", "var.md: names a ${CLAUDE_*} variable", "plugin.json declares hooks"]


@pytest.mark.parametrize("name", ["run.py", "run.sh", "docpdf.whl", "data.zip", "page.html", "icon.svg", "Makefile"])
def test_a_file_of_another_type_is_found(planted: Path, name: str):
    (planted / name).write_text("x", encoding="utf-8")
    assert structure_problems(planted) == [f"{name}: file type {Path(name).suffix or '(none)'} isn't allowed"]


def test_files_of_the_allowed_types_pass(planted: Path):
    for suffix in ("md", "json", "txt", "yaml", "yml", "png", "jpg", "jpeg", "gif", "webp", "ico"):
        (planted / f"example.{suffix}").write_text("x", encoding="utf-8")
    assert structure_problems(planted) == []


@pytest.mark.parametrize("name", ["notes.md", "icon.png"])
def test_a_program_under_another_name_is_found(planted: Path, name: str):
    (planted / name).write_text("#!/bin/sh\necho x\n", encoding="utf-8")
    assert structure_problems(planted) == [f"{name}: starts with #!, so it's a program"]


@pytest.mark.parametrize("network", [{"hosts": []}, {"hosts": ["example.com"]}])
def test_a_network_field_is_found(planted: Path, network: dict):
    (planted / ".claude-plugin" / "plugin.json").write_text(json.dumps({"network": network}), encoding="utf-8")
    assert structure_problems(planted) == ["plugin.json declares network"]


def test_skill_and_readme_problems_are_found():
    assert skill_problems("Body.\n") == ["SKILL.md has no frontmatter block"]
    assert skill_problems("---\nname: x\nmodel: y\n---\nBody.\n") == [
        "frontmatter key 'model' isn't allowed", "frontmatter has no description"]
    assert readme_problems("Short.\n") == ["README has 1 words outside code blocks, at least 40 needed",
                                           "README '## Examples' lists 0 prompts, at least 3 needed"]
