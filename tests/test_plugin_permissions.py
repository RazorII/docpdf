"""The plugin's permission rules: only the docpdf commands the skill runs on its own, in both forms it writes them.

The skill runs ``docpdf`` when it's on PATH and ``~/.local/bin/docpdf`` when it isn't (right after an
install); a Bash rule matches the command as written, so each form needs its own rule. Every docpdf command the
skill names is decided here, with its reason: RUNS_ALONE are the commands Claude may run without asking, which the
plugin README's ``## Permissions`` allows in both forms; STAYS_ON_ASK are the ones no rule in the plugin allows. No
file in the plugin folder gives a blanket rule (``docpdf:*``), a rule for anything else, or a bare ``Bash``.
Ported from gdocout's tests/test_plugin_folder.py.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "claude-plugin"
SKILL = PLUGIN / "skills" / "docpdf" / "SKILL.md"
IMAGE_SUFFIXES = {".png"}

FORMS = ("docpdf", "~/.local/bin/docpdf")
RUNS_ALONE = {
    "--version": "finds the command and its version, every conversation",
    "--engines": "reports which converters are installed; writes nothing",
    "--json": "the job itself: writes a PDF next to each document, or into the folder given with -o, and never "
              "replaces one without --overwrite",
}
# The commands the skill names that stay on ask, so no rule in the plugin allows them.
STAYS_ON_ASK: dict[str, str] = {
    "pages": "writes a picture of every page into a folder; the README names it as the command that asks",
}
RULE = re.compile(r"Bash\(([^()\n]*)\)")
BARE_BASH = re.compile(r"[\"'`]Bash[\"'`]")
# The first word after the program, an option or a subcommand, is what a rule names.
CMD = re.compile(r"(?:^|(?<=[\s(]))(%s) (-{1,2}[a-z][a-z-]*|[a-z][a-z-]*)" % "|".join(re.escape(f) for f in FORMS),
                 re.M)


def code_bits(text: str) -> list[str]:
    """The text's fenced blocks and inline code spans: where the skill writes the commands it runs."""
    fenced = re.findall(r"```.*?```", text, flags=re.S)
    return fenced + re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", " ", text, flags=re.S))


def skill_commands(text: str) -> set[str]:
    return {m.group(2) for b in code_bits(text) for m in CMD.finditer(b)}


def narrow_rules(cmds) -> set[str]:
    return {f"{form} {c}:*" for form in FORMS for c in cmds}


def classify_problems(skill_text: str, alone=RUNS_ALONE, ask=STAYS_ON_ASK) -> list[str]:
    problems = [f"the skill names `docpdf {c}`: decide whether Claude may run it on its own (RUNS_ALONE) or "
                f"must ask first (STAYS_ON_ASK)" for c in sorted(skill_commands(skill_text)) if c not in alone and c not in ask]
    return problems + [f"`docpdf {c}` is in both RUNS_ALONE and STAYS_ON_ASK" for c in sorted(set(alone) & set(ask))]


def blanket(body: str) -> bool:
    """A rule naming no command before its first `*` (`docpdf:*`, `docpdf *`, `*`): it matches them all."""
    b = body[:-2] + " *" if body.endswith(":*") else body
    return "*" in b and len(b.split("*", 1)[0].split()) < 2


def rule_problems(plugin: Path, cmds) -> list[str]:
    """No file in the plugin folder gives a Bash rule but one for a command the skill runs on its own, in one of the
    two forms: no blanket rule, no rule for a command that stays on ask, and no bare Bash; and the README gives
    every rule the skill needs."""
    allowed, problems, given = narrow_rules(cmds), [], set()
    for p in sorted(x for x in plugin.rglob("*") if x.is_file() and x.suffix.lower() not in IMAGE_SUFFIXES):
        rel, text = p.relative_to(plugin).as_posix(), p.read_text(encoding="utf-8", errors="replace")
        if BARE_BASH.search(text):
            problems.append(f"{rel}: a bare Bash rule lets Claude run any command without asking")
        bodies = RULE.findall(text)
        if text.count("Bash(") > len(bodies):
            problems.append(f"{rel}: a Bash rule these checks can't read (a bracket inside it, or no closing one)")
        for body in bodies:
            if body in allowed:
                if rel == "README.md":
                    given.add(body)
            elif blanket(body):
                problems.append(f"{rel}: `Bash({body})` is a blanket rule: it lets Claude run every docpdf "
                                "command without asking")
            else:
                problems.append(f"{rel}: `Bash({body})` isn't a rule for one command the skill runs on its own")
    return problems + [f"README.md doesn't allow `{r}`, which the skill runs" for r in sorted(allowed - given)]


# --- the real plugin folder

def test_every_command_the_skill_names_is_decided():
    skill = SKILL.read_text(encoding="utf-8")
    assert classify_problems(skill) == []
    assert "`docpdf --version`" in skill and "`~/.local/bin/docpdf --version`" in skill


def test_the_plugin_allows_only_what_the_skill_runs_on_its_own():
    runs = skill_commands(SKILL.read_text(encoding="utf-8")) & set(RUNS_ALONE)
    assert runs == set(RUNS_ALONE), "a command in RUNS_ALONE the skill no longer runs: take it out"
    assert rule_problems(PLUGIN, runs) == []


def test_the_permissions_section_says_what_the_rules_allow():
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    section = re.search(r"^## Permissions\n(.*?)(?=^## |\Z)", readme, flags=re.S | re.M)
    assert section, "the plugin README has no ## Permissions section"
    body = section.group(1)
    assert set(RULE.findall(body)) == narrow_rules(RUNS_ALONE), "the rules are in the Permissions section"
    assert "`--overwrite`" in body and "`-o`" in body
    assert "stays on ask" in body and "Every other command stays on ask" in body


# --- the rules catch what they're for

def _rules_plugin(tmp_path: Path, readme_rules: list[str]) -> Path:
    p = tmp_path / "claude-plugin"
    (p / "skills" / "example").mkdir(parents=True)
    (p / "README.md").write_text("Allow these:\n\n" + "\n".join(f'"Bash({r})"' for r in readme_rules) + "\n",
                                 encoding="utf-8")
    (p / "skills" / "example" / "SKILL.md").write_text("---\nname: example\ndescription: x\n---\n", encoding="utf-8")
    return p


def test_rule_checks_pass_the_narrow_rules_and_catch_the_rest(tmp_path: Path):
    cmds = {"--version", "--json"}
    good = sorted(narrow_rules(cmds))
    assert rule_problems(_rules_plugin(tmp_path / "a", good), cmds) == []
    found = rule_problems(_rules_plugin(tmp_path / "b", good + ["docpdf:*"]), cmds)
    assert found == ["README.md: `Bash(docpdf:*)` is a blanket rule: it lets Claude run every docpdf "
                     "command without asking"]
    found = rule_problems(_rules_plugin(tmp_path / "c", good + ["~/.local/bin/docpdf *"]), cmds)
    assert len(found) == 1 and "blanket rule" in found[0]
    found = rule_problems(_rules_plugin(tmp_path / "d", good + ["docpdf --overwrite:*"]), cmds)
    assert found == ["README.md: `Bash(docpdf --overwrite:*)` isn't a rule for one command the skill runs on "
                     "its own"]
    found = rule_problems(_rules_plugin(tmp_path / "e", [r for r in good if not r.startswith("~/")]), cmds)
    assert found == [f"README.md doesn't allow `{r}`, which the skill runs" for r in sorted(narrow_rules(cmds))
                     if r.startswith("~/")]
    p = _rules_plugin(tmp_path / "f", good)
    (p / "skills" / "example" / "notes.md").write_text('Add "Bash" to allow.\n', encoding="utf-8")
    assert rule_problems(p, cmds) == ["skills/example/notes.md: a bare Bash rule lets Claude run any command "
                                      "without asking"]


def test_a_command_the_skill_names_must_be_decided():
    assert classify_problems("Run `docpdf --json x.docx -o out`, then `~/.local/bin/docpdf --version`.") == []
    assert classify_problems("Then `docpdf --purge x`.") == [
        "the skill names `docpdf --purge`: decide whether Claude may run it on its own (RUNS_ALONE) or must ask "
        "first (STAYS_ON_ASK)"]
    assert classify_problems("x", alone={"--json": "a"}, ask={"--json": "b"}) == [
        "`docpdf --json` is in both RUNS_ALONE and STAYS_ON_ASK"]
    # prose that merely starts with the program's name isn't a command, and neither is a wheel's file name
    assert skill_commands("docpdf converts files; `\"$(uv tool dir --bin)/docpdf\" --version`; "
                          "`~/.local/bin/docpdf-0.1.9-py3-none-any.whl`; `echo \"docpdf wasn't installed\"`") == set()
