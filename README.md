# <img src="https://raw.githubusercontent.com/RazorII/docpdf/main/claude-plugin/.claude-plugin/icon.png" alt="docpdf icon" width="40" height="40" align="top"> docpdf

[![PyPI](https://img.shields.io/pypi/v/docpdf?label=PyPI)](https://pypi.org/project/docpdf/) [![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FRazorII%2Fdocpdf%2Fmain%2Fpyproject.toml&label=Python)](#install) ![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-black) [![test](https://github.com/RazorII/docpdf/actions/workflows/test.yml/badge.svg)](https://github.com/RazorII/docpdf/actions/workflows/test.yml) [![license](https://img.shields.io/github/license/RazorII/docpdf)](LICENSE) [![Claude plugin](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FRazorII%2Fdocpdf%2Fmain%2Fclaude-plugin%2F.claude-plugin%2Fplugin.json&query=%24.version&label=Claude%20plugin&color=D97757)](#use-it-with-claude)

<!-- pypi:1 -->
Convert Word documents to PDF from the command line, then check that the PDF actually matches the document.

```
$ docpdf contract.docx
OK    contract.docx -> contract.pdf  (2 pages, 1.4 s)

$ docpdf letter.docx
WARN  letter.docx -> letter.pdf  (3 pages, 1.5 s)
      Microsoft Office Word counted 2 pages when it last saved this file, but the PDF has 3. The layout has probably shifted.
      Fonts were swapped: the PDF uses LinuxLibertineG, which the document doesn't ask for. Most likely missing from this computer: Tahoma. Install those fonts and convert again.
      Worth a look at the pages: the page count differs, fonts were swapped.
```

The second example leaves out one line, a note about an optional [second converter](#a-second-converter).

docpdf runs on macOS, Windows and Linux and never sends your documents anywhere. It needs **LibreOffice**, which does the converting. It can also show the pages as pictures, and [apps without a command line](#use-it-in-other-apps), such as Claude Desktop's chat, can use it too.
<!-- /pypi:1 -->

[Install](#install) · [Use](#use) · [Use it with Claude](#use-it-with-claude) · [Use it in other apps](#use-it-in-other-apps) · [Known limits](#known-limits) · [More documentation](#more-documentation)

<!-- pypi:2 -->
## What it checks

Most headless converters stop at "a PDF came out". docpdf also checks the things that go wrong quietly:

- **Page count:** does the PDF have as many pages as Word counted when it last saved the document?
- **Fonts:** did the converter swap in a font the document never asked for?
- **Text:** is every paragraph in the PDF, footnotes and text boxes included, and can a reader see it on the page?
- **Pictures:** does the PDF hold at least as many pictures as the document places?
- **Tracked changes:** does the PDF show them, with the old price struck through beside the new one?

docpdf prints a warning when it finds one of these wrong. No check sees a logo that moved, so docpdf also tells you when the pages are worth a look. [What docpdf checks](docs/checks.md) explains every check and its limits.

On a Mac the fonts are the usual trap: `soffice --headless` can't see the Mac's own fonts, swaps them and still reports success. docpdf runs LibreOffice so that it finds them, still without a window. A few fonts stay out of its reach, such as Times and Courier. Those two get stand-ins with the same letter widths ([more on fonts](docs/checks.md#fonts-on-a-mac)).
<!-- /pypi:2 -->

<!-- pypi:3 -->
## Install

You need Python 3.10 or newer (on a Mac also macOS 13 or newer) and **LibreOffice, which is required**: docpdf can't convert anything without it.

1. Install LibreOffice:
   - macOS: `brew install --cask libreoffice`
   - Windows: `winget install TheDocumentFoundation.LibreOffice`
   - Debian / Ubuntu: `sudo apt install libreoffice-writer`

2. Install docpdf with [uv](https://docs.astral.sh/uv/getting-started/installation/):

   ```
   uv tool install docpdf
   ```

   or with [pipx](https://pipx.pypa.io/stable/):

   ```
   pipx install docpdf
   ```

3. Check that it finds LibreOffice:

   ```
   docpdf --engines
   ```

If the shell says `docpdf` isn't found, it's in `~/.local/bin`, which isn't on your PATH yet. Run `uv tool update-shell` or `pipx ensurepath`, then open a new terminal. If LibreOffice lives somewhere unusual, point `DOCPDF_SOFFICE` at its `soffice` binary.
<!-- /pypi:3 -->

<details>
<summary>Update docpdf, or install one exact release from GitHub</summary>

To update later, run `uv tool upgrade docpdf` or `pipx upgrade docpdf`. That doesn't move a docpdf you installed by a wheel's address, as every release before 0.3.0 was. For that one, install once more with `--force` added after `install`.

The file on [PyPI](https://pypi.org/project/docpdf/) is also on GitHub, if you'd rather install this exact release from there:

```
uv tool install https://github.com/RazorII/docpdf/releases/download/v0.4.0/docpdf-0.4.0-py3-none-any.whl
```

The wheel is attached to the [v0.4.0 release](https://github.com/RazorII/docpdf/releases/tag/v0.4.0), which can't be changed once it's published, and the release page lists the wheel's SHA-256 if you want to check your download. To check that a downloaded wheel was rebuilt from the release's tag in this repository's GitHub Actions, run `gh attestation verify docpdf-0.4.0-py3-none-any.whl --repo RazorII/docpdf`. Installing the wheel needs no git.

</details>

<!-- pypi:4 -->
## Use

| Command | What it does |
|---|---|
| `docpdf report.docx` | Writes `report.pdf` next to the document |
| `docpdf report.docx letter.docx -o pdfs/` | Converts several documents, into another folder |
| `docpdf contracts/ -o pdfs/` | Converts a whole folder and keeps its subfolders |
| `docpdf report.docx --strict` | Ends with exit code 4 if there's a warning |
| `docpdf report.docx --json` | Prints the results as JSON, for scripts and AI agents |
| `docpdf pages report.docx` | Draws the pages as pictures (PNG) next to the document, so you can see how they will print |

- **It leaves your files alone.** docpdf converts a copy in a temporary folder, and replaces an existing PDF only with `--overwrite`.
- **It takes** `.docx`, `.doc`, `.rtf` and `.odt`, documents with macros (`.docm`) and templates (`.dotx`, `.dotm`, `.dot`, `.ott`). Macros don't run. `.doc`, `.dot`, `.rtf`, `.odt` and `.ott` files get fewer checks than `.docx`.
- **It never asks a question**, so it works in scripts. With `--strict` it exits with code 4 when there's a warning, so a script can stop there. The PDF is still written.

### Exit codes

| Exit code | Meaning |
|---|---|
| 0 | Every document converted (warnings may have been printed) |
| 1 | At least one document failed to convert |
| 2 | Bad command-line arguments |
| 3 | No converter installed |
| 4 | `--strict` and at least one document got a warning |
| 130 | Stopped before it was done, for example with Ctrl-C |
<!-- /pypi:4 -->

### Whole folders

Without `-o`, each PDF stands next to its document. docpdf passes over hidden files, the `~$` files Word keeps beside an open document, and links to other folders, and says how many other files it left alone. If two documents in one run would become the same PDF, such as `a/report.docx` and `b/report.docx` with `-o pdfs/`, it converts the first and refuses the second, even with `--overwrite`.

### Pages as pictures

`docpdf pages` takes a Word document or a PDF and writes one PNG for each page next to it: `report-page-1.png` and so on (`report-page-01.png` when there are 10 pages or more). An assistant that has just written a document can then look at it too. docpdf converts and checks a Word document first, and doesn't keep the PDF.

`-p 1,3-5` draws only those pages, `-o look/` puts the pictures into another folder, and `--size 2000` makes them bigger (pixels on the longer side, normally 1200). docpdf replaces a picture that is already there only with `--overwrite`. To convert a folder that is itself called `pages` or `mcp`, write `docpdf ./pages`.

### A second converter

LibreOffice sometimes breaks pages in other places than Word. For those documents docpdf can also try [f-office](https://github.com/f-hq/f-office), a separate open-source program, and keep its PDF when that one has the right page count and nothing is missing. It's optional, and you add it once with `docpdf --add-foffice` (about 33 MB). Read [what to know before you add it](docs/converters.md#f-office-the-second-converter) first.

## Use it with Claude

docpdf comes with a Claude plugin. Its skill tells Claude when to use docpdf, how to read the warnings, and when to look at the pages. It works in **Claude Code** on macOS, Windows or Linux, and in **claude.ai**'s own sandbox.

In Claude Code, install docpdf and LibreOffice first, as in [Install](#install): the plugin installs neither. Then:

```
claude plugin marketplace add RazorII/claude-plugins
claude plugin install docpdf@razorii
```

Claude Code doesn't update the plugin on its own until you allow it: open `/plugin`, then **Marketplaces**, **razorii**, **Enable auto-update**. Or update it by hand with `claude plugin update docpdf@razorii`.

In claude.ai, LibreOffice is already there, and docpdf has to be installed again in each chat. What the plugin runs is listed in [claude-plugin/README.md](claude-plugin/README.md).

### Other AI agents

Any agent that can run commands can use docpdf. Paste this:

```text
Use docpdf to turn my Word documents into PDFs.
Instructions: https://raw.githubusercontent.com/RazorII/docpdf/main/README.md
1. Run "docpdf --engines". If the command is missing, try ~/.local/bin/docpdf. If that is missing too, or it exits with code 3, tell me what has to be installed and ask me before you install it. Use whichever command works in every step below.
2. Convert with "docpdf --json FILE -o FOLDER".
3. Go through every entry in "results". If "ok" is false, tell me its "error". Otherwise tell me everything in "warnings" and "notes" in plain words. Don't call a PDF correct while it has warnings. If there is no JSON, or "results" is empty, the run didn't work: tell me the "error", or what docpdf printed. If "expected_pages" is null, add that the page count wasn't checked. For a .doc, .dot, .rtf, .odt or .ott file, add that docpdf checks it less than a .docx.
4. If "visual_check" says "suggested": true, tell me its "reasons", and look at the pages ("docpdf pages FILE -o FOLDER" draws them; it needs docpdf 0.4.0 or newer) or ask me to.
5. Never add --overwrite unless I say the old PDF can go, and never run --add-foffice unless I ask for it.
```

<!-- pypi:5 -->
## Use it in other apps

Some apps let an assistant use tools but not a command line, such as the chat in Claude Desktop, or [Osaurus](https://osaurus.ai). For those docpdf has a small MCP server (the Model Context Protocol, MCP, is how such apps connect to tools). It has two tools: `convert` makes the PDF and says what the checks found, and `pages` shows the pages as pictures. These commands print the settings to add, and change nothing themselves:

```
docpdf mcp connect claude-desktop
docpdf mcp connect osaurus
```

docpdf itself sends nothing anywhere. But the app gives docpdf's answers to the model it uses: the PDF's path, the findings, which can quote your document, and the pictures of its pages. If that model runs on somebody else's servers, they get those too. [How to set it up, and what it doesn't do](docs/mcp.md).
<!-- /pypi:5 -->

## Benchmarks

[![docpdf benchmarks across releases](docs/benchmarks/history.svg)](docs/benchmarks.md)

500 real Word documents, converted by docpdf 0.4.0 with LibreOffice 26.8.4 alone, without the second converter. For 495 of them there is a PDF made by Microsoft Word to compare with:

- 85.3 % of the 495 have the same number of pages as Word's PDF. docpdf warned about 82.2 % of the others.
- 73 % of the 500 converted without any warning.

The numbers for every release, the documents and how to rerun it: [docs/benchmarks.md](docs/benchmarks.md).

## Known limits

- A document locked with a password can't be converted. Save a copy without the password first.
- The PDF never has the document's comments. docpdf tells you how many it left out.
- `.doc`, `.dot`, `.rtf`, `.odt` and `.ott` files get fewer checks than `.docx`.
- A page count warning can be wrong, because the count Word saved can be out of date.

The full list, with what to do meanwhile: [Known and planned](SUPPORT.md#known-and-planned).

## More documentation

- [What docpdf checks](docs/checks.md): every check, fonts, tracked changes and comments
- [Converters](docs/converters.md): LibreOffice, f-office and Microsoft Word
- [Apps that can't run commands](docs/mcp.md): the MCP server, how to set it up and its limits
- [Benchmarks](docs/benchmarks.md): every release's numbers and how to rerun them
- [The Claude plugin](claude-plugin/README.md): what it runs, example prompts and permissions
- [Support](SUPPORT.md): known limits, and what never goes in an issue

## What's planned

Microsoft Word as a converter, on a Mac and on Windows, once it has been tested against a licensed copy. There's no date yet.

## Development

```
uv venv
uv pip install -e ".[test]"
.venv/bin/python -m pytest -rs
```

On Windows, the last line is `.venv\Scripts\python -m pytest -rs`.

The tests build their own small Word documents, so the repo carries no binaries. Tests that convert skip themselves when LibreOffice isn't installed. CI runs the suite on macOS, Windows and Linux on every push. To change something, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Questions and bugs

Ask questions in [Discussions](https://github.com/RazorII/docpdf/discussions/categories/q-a). Report bugs in [Issues](https://github.com/RazorII/docpdf/issues/new/choose). An issue is public, and the `docpdf --json` output holds file paths and text from your document, so read [what never goes in an issue](SUPPORT.md#what-never-goes-in-an-issue) first.

## Privacy

docpdf collects nothing and sends nothing anywhere; documents are converted on your own machine. The one download it can make is f-office, when you run `docpdf --add-foffice`. See [PRIVACY.md](PRIVACY.md).

## License

MIT
