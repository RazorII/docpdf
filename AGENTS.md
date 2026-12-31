# AGENTS.md

You're helping someone contribute to docpdf: a command that converts Word documents to PDF with LibreOffice and then checks that the PDF matches the document. If they only want to use docpdf, read [README.md](README.md) instead.

## Route the request

| The person wants to | Read and follow |
|---|---|
| Change anything | [CONTRIBUTING.md](CONTRIBUTING.md), in full, before you start |
| Change a check or a warning | [docs/checks.md](docs/checks.md), and [Known and planned](SUPPORT.md#known-and-planned) for what is already known |
| Change how a converter is used | [docs/converters.md](docs/converters.md) |
| Change the MCP server | [docs/mcp.md](docs/mcp.md): what it promises not to do is there |
| Understand or rerun the benchmarks | [docs/benchmarks.md](docs/benchmarks.md) |

## Where things are

- `src/docpdf/cli.py`: the command, its options and exit codes, and where the checks come together.
- `src/docpdf/engines.py`: runs LibreOffice. `foffice.py`, `second.py`, `links.py` and `addon.py`: the optional second converter.
- `src/docpdf/pages.py`: `docpdf pages`, the pages as pictures. `mcp.py`: the MCP server, which runs docpdf's own command for every call.
- `src/docpdf/folders.py`: folders on the command line. `oldword.py`: Word's older files, and locked ones.
- The checks: `checks.py` (page count and fonts), `content.py` (text and pictures), `evidence.py` and `reread.py` (which words are in the PDF), `visible.py` (text nobody can see), `tracked.py` (tracked changes) and `left_out.py` (comments, locked documents).
- `claude-plugin/`: the Claude plugin. `tests/test_plugin_folder.py` says what may be in it.
- `README.md`: the text between the `pypi:N` markers is also the PyPI page, so keep the markers. `tests/test_release.py` checks the install text, so run the tests after you edit it.

## Run the tests

```
uv venv
uv pip install -e ".[test]"
.venv/bin/python -m pytest -rs
```

On Windows, the last line is `.venv\Scripts\python -m pytest -rs`.

Tests that convert skip themselves when LibreOffice isn't installed. The tests with the real f-office skip unless `DOCPDF_TEST_FOFFICE` is set; CI runs them. A skip isn't a pass: say which tests skipped and why.

## Stop and check with the person

- Any change to an exit code, an option, a field in the `--json` output or an MCP tool: scripts, apps and the Claude plugin depend on them.
- Any change to a dependency's version, or to the f-office version or its checksums.
- Any test or CI failure you can't explain.

## What docpdf must never do

- Change the original document, or replace an existing PDF without `--overwrite`.
- Open a network connection anywhere in `src/docpdf/` but in `addon.py`, and there only for `--add-foffice`.
- Wait for an answer. It has to run in a script with nobody watching.

## What you must never do

- Commit a real document, its PDF or any personal data. Tests build their documents in code from made-up text.
- Edit `scripts/release.sh`. It's the same file in several projects.
- Change the version number. That's part of a release.
- Push, tag, release or publish anything. The person and the maintainer do that.
