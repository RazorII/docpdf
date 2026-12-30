# <img src="https://raw.githubusercontent.com/RazorII/docpdf/main/claude-plugin/.claude-plugin/icon.png" alt="docpdf icon" width="40" height="40" align="top"> docpdf

[![release](https://img.shields.io/github/v/release/RazorII/docpdf?sort=semver)](https://github.com/RazorII/docpdf/releases/latest) [![license](https://img.shields.io/github/license/RazorII/docpdf)](LICENSE) [![test](https://github.com/RazorII/docpdf/actions/workflows/test.yml/badge.svg)](https://github.com/RazorII/docpdf/actions/workflows/test.yml) ![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-black) [![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-0A7CFF)](https://github.com/agentskills/agentskills)

Convert Word documents to PDF from the command line, then check that the PDF actually matches the document.

```
$ docpdf contract.docx
OK    contract.docx -> contract.pdf  (2 pages, 1.4 s)
```

Most headless converters stop at "a PDF came out". docpdf also checks the things that go wrong quietly:

- **Page count.** Word records how many pages a .docx had when it was last saved. If the PDF has a different count, the layout shifted. Sometimes the recorded count can't be right, such as "1 page" for a document with ten page breaks. Then docpdf prints a note instead of comparing.
- **Fonts.** If the PDF contains a font the document never asked for, the converter couldn't find the right one and swapped in a lookalike. That changes line breaks, spacing and often the page count.
- **Text.** Every paragraph of the document, including footnotes, text boxes and the headers and footers it prints, has to be findable in the PDF's text. A dropped text box or letterhead shows up here. Some headers and footers docpdf can't be sure about: when one of those isn't in the PDF, it prints a note. [SUPPORT.md](SUPPORT.md#known-and-planned) says which.
- **Text nobody can see.** Text can be in the PDF and still not be on the page: printed below its edge, or covered by a logo or a filled box. A text search finds it, a reader doesn't, so docpdf checks where it stands.
- **Pictures.** The PDF has to hold at least as many pictures as the document places, so a lost logo or signature image doesn't slip through.
- **Tracked changes.** If the document has tracked changes and the PDF shows them, docpdf says so. Otherwise a contract can go out with the old price struck through beside the new one.

Any of these prints a warning. With `--strict` docpdf then exits with code 4, so a script can stop before a bad PDF goes to print.

When the page count is wrong, docpdf can also try a [second converter](#a-second-converter), if it's there, and keep the better PDF.

docpdf also says when the pages are worth a look. Pictures, text boxes, drawn shapes, floating objects, columns and charts are where a converter is most likely to put something in the wrong place, and no automatic check sees a logo that moved. When a document has any of them, or a check failed, the output ends with `Worth a look at the pages:` and the reasons (`visual_check` in `--json`, with `image_pages` listing the pages that hold pictures).

Not every substitute is a problem. Some free fonts are drawn with exactly the same letter widths as a commercial one: Carlito for Calibri, Caladea for Cambria, Liberation Sans, Serif and Mono for Arial, Times New Roman and Courier New (and for Helvetica, Times and Courier). LibreOffice ships them and uses them when the original is missing. Lines and pages then break exactly as in Word, so docpdf prints a note rather than a warning, and `--strict` still passes.

The same goes for symbols. Many text fonts have no check box or star, so LibreOffice takes it from another font. If that font draws nothing else, docpdf prints a note that names the symbols.

On a Mac, Times and Courier come out as Liberation Serif and Liberation Mono even though macOS has both: they're among macOS's document-support fonts, which LibreOffice can't use ([tdf#151883](https://bugs.documentfoundation.org/show_bug.cgi?id=151883)). docpdf says so in its note rather than calling them missing. Documents from Pages and TextEdit ask for Times, so expect that note on them.

Fonts embedded in the Word file itself are used, so a document that carries its own fonts converts correctly even where they aren't installed (tested with LibreOffice 26.8 on macOS).

```
$ docpdf letter.docx
WARN  letter.docx -> letter.pdf  (3 pages, 1.5 s)
      Microsoft Office Word counted 2 pages when it last saved this file, but the PDF has 3. The layout has probably shifted.
      Fonts were swapped: the PDF uses LinuxLibertineG, which the document doesn't ask for. Most likely missing from this computer: Tahoma. Install those fonts and convert again.
```

## Why

I needed a few Word contracts as print-ready PDFs on a Mac. `soffice --headless --convert-to pdf` reported success every time. The PDFs looked plausible, but every page was set in the wrong font.

The cause is a macOS trap. With `--headless`, LibreOffice switches to a renderer that can't see the Mac's own fonts in `/System/Library/Fonts`, so it substitutes without saying so. In my case Tahoma came out as Linux Libertine G. docpdf runs LibreOffice's macOS renderer instead (`SAL_USE_VCLPLUGIN=osx`). It still runs headless, with no window, no Dock icon and no change of focus, and it sees every font the Mac has. If that renderer can't start (it needs a logged-in session), docpdf falls back to the plain one and the font check tells you what was swapped.

## Install

You need Python 3.10 or newer and **LibreOffice, which is required**: docpdf converts with it and can't convert anything without it.

```
uv tool install docpdf
```

or with pipx:

```
pipx install docpdf
```

That takes docpdf from [PyPI](https://pypi.org/project/docpdf/). The same file is on GitHub, if you'd rather install this exact release from there:

```
uv tool install https://github.com/RazorII/docpdf/releases/download/v0.3.0/docpdf-0.3.0-py3-none-any.whl
```

The wheel is attached to the [v0.3.0 release](https://github.com/RazorII/docpdf/releases/tag/v0.3.0), which can't be changed once it's published, and the release page lists the wheel's SHA-256 if you want to check your download. To check that a downloaded wheel was rebuilt from the release's tag in this repository's GitHub Actions, run `gh attestation verify docpdf-0.3.0-py3-none-any.whl --repo RazorII/docpdf`. Installing the wheel needs no git.

LibreOffice:

- macOS: `brew install --cask libreoffice`
- Windows: `winget install TheDocumentFoundation.LibreOffice`
- Debian / Ubuntu: `sudo apt install libreoffice-writer`

Run `docpdf --engines` to see what it found. If the shell says `docpdf` isn't found, uv put it in `~/.local/bin`, which isn't on your PATH yet: `uv tool update-shell` fixes that. If LibreOffice lives somewhere unusual, point `DOCPDF_SOFFICE` at its `soffice` binary.

To update later, run `uv tool upgrade docpdf` or `pipx upgrade docpdf`. That doesn't move a docpdf you installed by a wheel's address, as every release before 0.3.0 was. For that one, install once more with `--force` added after `install`.

## Use

```
docpdf report.docx                 # writes report.pdf next to it
docpdf *.docx -o pdfs/             # several at once, into another folder
docpdf contracts/ -o pdfs/         # a whole folder, subfolders kept
docpdf letter.doc --strict         # exit 4 if there's a warning
docpdf contract.docx --json        # machine-readable results
docpdf --engines                   # list the converters installed
docpdf --add-foffice               # add the optional second converter
```

An existing PDF is never replaced unless you pass `--overwrite`. The original document is never touched: docpdf converts a copy in a temporary folder.

If two documents in one run would become the same PDF, such as `a/report.docx` and `b/report.docx` with `-o pdfs/`, docpdf converts the first and refuses the second, with or without `--overwrite`.

Give docpdf a folder and it converts every document in it and in its subfolders. With `-o`, the PDFs go into the same subfolders there; without it, each PDF stands next to its document. docpdf says how many other files it left alone. It passes over hidden files, the `~$` files Word keeps beside an open document, and links to other folders.

Formats: `.docx`, `.doc`, `.rtf` and `.odt`, documents with macros (`.docm`) and templates (`.dotx`, `.dotm`, `.dot`, `.ott`). Macros don't run: LibreOffice converts without starting them. The font check covers all of these but `.doc` and `.dot`, which get a note saying so; the text, picture, layout and tracked-changes checks cover all but `.doc`, `.dot` and `.rtf`. The page-count check needs a Word file, `.docx` or its macro and template kinds, whose saving app recorded a page count, which Word always does.

A document locked with a password can't be converted. docpdf says so, and what to do: save a copy without the password, and convert that.

| Exit code | Meaning |
|---|---|
| 0 | Every document converted (warnings may have been printed) |
| 1 | At least one document failed to convert |
| 2 | Bad command-line arguments |
| 3 | No converter installed |
| 4 | `--strict` and at least one document got a warning |

### Comments

A PDF from docpdf never has the document's comments, whichever converter made it. When a document has any, docpdf prints a note with their number (`comments` in `--json`), so nobody takes the PDF for everything the file holds. It's a note rather than a warning, so `--strict` still passes.

### Tracked changes

Whether a PDF shows tracked changes depends on a setting saved in the document. docpdf reads it and tells you which way it went:

- **The PDF shows them:** deleted text struck through, new text beside it, bars in the margin. That's a warning, so `--strict` stops on it. For a clean copy, accept or reject the changes in the document, then convert again.
- **The document hides them:** the PDF should read as if every change were accepted, and docpdf prints a note. LibreOffice doesn't always leave deleted words out, for example when their formatting was changed too. So docpdf looks for them in the PDF and warns when it finds them as normal text. It can miss very short ones and words the document also has elsewhere, so look at the pages when a deletion has to be gone.
- **docpdf can't tell:** the changes are in a header or footer whose words don't settle whether it was printed, such as a page number. That's a warning too.

Whatever the setting, LibreOffice prints a deleted chart, an embedded object or a picture in Word's older format as if it were still there. docpdf warns about those.

In `--json`, `tracked_changes` counts the changes (`inserted`, `deleted`, `moved`, `formatting`) and says whether the PDF shows them (`shown`). `shown` is `null` when docpdf can't tell, and all of `tracked_changes` is `null` when it can't look, as in a `.doc` or `.rtf`.

## Converters

LibreOffice converts every document. f-office is optional and only gets a second try.

| Converter | macOS | Windows | Linux |
|---|---|---|---|
| LibreOffice (required) | yes | yes | yes |
| [f-office](https://github.com/f-hq/f-office) (optional) | yes | yes, not on ARM | yes, not on musl (Alpine) |
| Microsoft Word | planned | planned | n/a |

Word is the reference renderer for Word files, so it will go first once its automation has been tested against a licensed copy. Without a Microsoft 365 subscription, Word for Mac runs read-only and refuses to save, PDF included (tested with Word 16.114 on macOS 27). If you have a licensed Word on a Mac or on Windows and would like to help test, please open an issue.

### A second converter

LibreOffice sometimes breaks lines or pages in other places than Word, and the PDF gets a page more or less. For those documents docpdf can also try [f-office](https://github.com/f-hq/f-office), a separate open-source program (MIT licence) by other people. You add it once:

```
docpdf --add-foffice
```

That downloads f-office 0.14.0 (about 33 MB) from its GitHub release, checks the file against the SHA-256 written into docpdf, and puts the program and its licence into docpdf's own folder. Nothing goes on your PATH, and an f-office you installed yourself isn't touched. `docpdf --remove-foffice` deletes docpdf's copy again. Converting itself still uses no network.

From then on, when LibreOffice's PDF doesn't have the page count Word stored, docpdf makes a second PDF with f-office. It keeps that one only when:

- it has the page count Word stored,
- no text is missing or hidden and no picture is missing that LibreOffice's PDF shows,
- it has no fewer links and bookmarks than LibreOffice's PDF,
- LibreOffice's PDF doesn't have the right font where f-office swapped it for another,
- and f-office reported no trouble.

Otherwise you get LibreOffice's PDF, as without f-office. A note says which one it was. In `--json`, a result's `engine` is the converter whose PDF you got, and `tried` is the other one with the reason.

What to know before you add it:

- **f-office is young.** Its first release came out on 29 November 2026, and it changes fast. docpdf only uses the version it was tested with on its own, and says so when it finds another.
- **Look at the pages.** docpdf checks the text, pictures, links and page count, not every line and colour. In tests, a few of the PDFs docpdf kept had small faults that LibreOffice's didn't have: a page number under a table's shading, chart bars in one colour instead of several, a table without its right edge. docpdf suggests a look at every PDF from f-office.
- **Its PDFs have no accessibility tags and no document language**, which LibreOffice's have. If your PDFs need them, for a screen reader or a public authority, don't add it, or use `--engine libreoffice`.
- **It doesn't get every document.** `.doc`, `.rtf` and `.odt` files, documents with tracked changes, documents with scripts other than Latin, Greek and Cyrillic, and documents where one numbered list runs through the text and a text box always stay with LibreOffice.
- **Its Mac program isn't notarized by Apple.** The checksum is what tells docpdf that it's the right file.

`--engine libreoffice` leaves f-office out, and so does setting `DOCPDF_FOFFICE` to a path that doesn't exist. If you've installed a tested version of f-office yourself, docpdf uses that without `--add-foffice`. `DOCPDF_FOFFICE` can also name the `foffice` program to use, and then docpdf looks at no other. `--engine foffice` converts with f-office alone, `.docx` and `.doc` only.

## Benchmarks

[![docpdf benchmarks across releases](docs/benchmarks/history.svg)](docs/benchmarks.md)

500 real Word documents, converted by docpdf 0.2.0 with LibreOffice 26.8.4 alone, without the second converter. For 495 of them there is a PDF made by Microsoft Word to compare with:

- 85.3 % of the 495 have the same number of pages as Word's PDF. docpdf warned about 82.2 % of the others.
- 73 % of the 500 converted without any warning.

The numbers for every release, the documents and how to rerun it: [docs/benchmarks.md](docs/benchmarks.md).

## Use it with Claude

docpdf comes with a Claude plugin. Its skill tells Claude when to use docpdf, how to read the warnings, when the pages are worth looking at, and to tell you what it looked at. It needs somewhere Claude can run commands:

- **Claude Code** on macOS, Windows or Linux.
- **claude.ai**, in Claude's own sandbox (tested 2026-10-23: Ubuntu 24.04 with LibreOffice 24.2 already installed; docpdf installs there with uv).

```
claude plugin marketplace add RazorII/claude-plugins
claude plugin install docpdf@razorii
```

Install docpdf and LibreOffice first, as in [Install](#install): the plugin installs neither, and if one is missing, Claude points you back there. What the plugin runs is listed in [claude-plugin/README.md](claude-plugin/README.md).

Claude Code doesn't update plugins from this marketplace on its own until you let it: in `/plugin`, open **Marketplaces**, pick **razorii** and choose **Enable auto-update**. Without that, update by hand with `claude plugin update docpdf@razorii`.

On macOS the skill also covers rendering a Word document that another skill has just written, so Claude checks the layout with the Mac's real fonts.

## What's planned

Nothing here has a date yet.

- Microsoft Word as a converter, on a Mac and on Windows, once it has been tested against a licensed copy.

## Development

```
uv venv && uv pip install -e ".[test]"
pytest
```

The tests build their own small Word documents, so the repo carries no binaries. Tests that convert skip themselves when LibreOffice isn't installed. CI runs the suite on macOS, Windows and Linux on every push (first green run: LibreOffice 26.8.1 on macOS, 26.2.6 on Windows, 24.2.7 on Ubuntu).

## Questions and bugs

Ask questions in [Discussions](https://github.com/RazorII/docpdf/discussions/categories/q-a). Report bugs in [Issues](https://github.com/RazorII/docpdf/issues/new/choose). An issue is public, and the `docpdf --json` output holds file paths and text from your document, so read [what never goes in an issue](SUPPORT.md#what-never-goes-in-an-issue) first. [Known and planned](SUPPORT.md#known-and-planned) lists what we know about already. To fix something yourself, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Privacy

docpdf collects nothing and sends nothing anywhere; documents are converted on your own machine. The one download it can make is f-office, when you run `docpdf --add-foffice`. See [PRIVACY.md](PRIVACY.md).

## License

MIT
