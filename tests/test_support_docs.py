"""SUPPORT.md and the issue forms: the filter they give prints nothing private, and what they link to exists."""
from __future__ import annotations

import re
from dataclasses import fields
from pathlib import Path

from docpdf.cli import Result

ROOT = Path(__file__).resolve().parents[1]
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"
# What can hold a path, a file name or words from the document.
PRIVATE = {"source", "pdf", "missing_text", "unsure_text", "warnings", "notes", "error"}


def _anchors(doc: str) -> set[str]:
    heads = re.findall(r"^#+ (.+)$", (ROOT / doc).read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", h).strip().lower().replace(" ", "-") for h in heads}


def test_the_filter_for_issues_names_real_fields_and_none_that_quote_the_document():
    named = re.search(r"\| jq '\.results\[\] \| \{([^}]*)\}'", (ROOT / "SUPPORT.md").read_text(encoding="utf-8"))
    kept = set(re.split(r",\s*", named.group(1)))
    assert kept <= {f.name for f in fields(Result)} and not kept & PRIVATE


def test_links_between_the_documents_and_the_forms_point_to_real_headings():
    texts = {p: p.read_text(encoding="utf-8") for p in [ROOT / "README.md", ROOT / "SUPPORT.md", *FORMS.glob("*.yml")]}
    found = [(p.name, doc, anchor) for p, text in texts.items()
             for doc, anchor in re.findall(r"(?:\(|/blob/main/)([A-Z]+\.md)#([\w-]+)", text)]
    assert {name for name, _, _ in found} == {"README.md", "SUPPORT.md", "1-bug.yml", "2-wrong-pdf.yml", "config.yml"}
    assert [f for f in found if f[2] not in _anchors(f[1])] == []


def test_every_form_asks_to_confirm_that_nothing_private_is_in_it():
    for form in ("1-bug.yml", "2-wrong-pdf.yml"):
        text = (FORMS / form).read_text(encoding="utf-8")
        last = text.rsplit("  - type: ", 1)[1]
        assert last.startswith("checkboxes") and "required: true" in last and "#what-never-goes-in-an-issue" in text
