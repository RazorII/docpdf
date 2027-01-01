# docpdf plugin for Claude

Turns Word documents (.docx, .doc, .rtf, .odt, .docm and templates), or whole folders of them, into PDFs and checks that each PDF actually matches its document: the page count, the fonts, the text and the pictures. It also warns when the PDF shows the document's tracked changes. When a check fails, Claude tells you what went wrong. Claude also tells you whether it looked at the pages itself, and offers to when it didn't.

## Requirements

- **LibreOffice is required.** docpdf converts with LibreOffice and can't convert anything without it. If it's missing, Claude tells you and points you to the install instructions, which say how to get it on each system.
- **A place where Claude can run commands:** Claude Code on macOS, Windows or Linux, or claude.ai's own sandbox (tested 2026-10-23: LibreOffice is already installed there).
- docpdf 0.1.10 or newer, installed as [its README says](https://github.com/RazorII/docpdf#install), with Python 3.10 or newer. On a Mac, docpdf 0.4.0 and later need macOS 13 or newer. The plugin doesn't install it. In claude.ai each new chat starts in a fresh sandbox, so docpdf has to be installed again in each chat.

## What the plugin runs

- The plugin itself is one skill: instructions that tell Claude how to use the `docpdf` command. It has no hooks, no MCP servers and no background processes.
- It runs `docpdf`, MIT licensed, source at [github.com/RazorII/docpdf](https://github.com/RazorII/docpdf). To find it, Claude may also ask `uv` where it put it. With a docpdf older than 0.4.0, Claude may use `pdftoppm`, if that's installed, to draw the pages. The plugin doesn't install docpdf: if it's missing, or older than the plugin needs, Claude tells you and points you to the install instructions in docpdf's README.
- Conversion runs entirely on your machine. docpdf sends nothing anywhere and has no telemetry ([privacy policy](https://github.com/RazorII/docpdf/blob/main/PRIVACY.md)).
- If f-office, an optional second converter, is there, docpdf also uses it on the same machine. The plugin never adds it.
- To check how a PDF looks, Claude may render its pages to images on your machine and look at them.

## Examples

- "Turn `contract.docx` into a PDF I can send." Claude converts it and tells you whether the PDF matches: same page count, same fonts, all the text and pictures, and no tracked changes showing.
- "Convert every Word file in this folder to PDF and put the PDFs in `out/`." Claude converts them in one run and lists any file whose PDF doesn't match.
- "The PDF of my CV has the wrong font. Make it again and tell me what went wrong." Claude converts it, names the font the document asks for that this computer doesn't have, and offers to install it and convert again.
- "Check how the report you just wrote looks." After another skill writes a `.docx`, Claude renders it and looks at the pages.

## Install

```
claude plugin marketplace add RazorII/claude-plugins
claude plugin install docpdf@razorii
```

## Permissions

Claude Code asks before each new command it runs. So that a conversion doesn't stop on a permission request, allow the three commands the skill runs on its own, in both forms it uses, in your Claude Code permission settings (`permissions.allow` in `~/.claude/settings.json`). The second form is how Claude runs docpdf while `~/.local/bin` isn't on your shell's PATH, as it often isn't right after you install docpdf:

```json
{
  "permissions": {
    "allow": [
      "Bash(docpdf --version:*)",
      "Bash(docpdf --engines:*)",
      "Bash(docpdf --json:*)",
      "Bash(~/.local/bin/docpdf --version:*)",
      "Bash(~/.local/bin/docpdf --engines:*)",
      "Bash(~/.local/bin/docpdf --json:*)"
    ]
  }
}
```

`docpdf --version` and `docpdf --engines` only report what's installed. `docpdf --json` writes a PDF next to each document (or into the folder given with `-o`), and never replaces an existing PDF unless `--overwrite` is given. Every other command stays on ask: Claude Code shows its permission prompt before Claude turns a PDF's pages into images (`docpdf pages`), for example.

Source, issues and the full documentation: [github.com/RazorII/docpdf](https://github.com/RazorII/docpdf). MIT licensed.
