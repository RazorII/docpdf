# docpdf plugin for Claude

Turns Word documents (.docx, .doc, .rtf, .odt) into PDFs and checks that each PDF actually matches its document: the page count, the fonts, every paragraph of text and every picture. When a check fails, Claude tells you what went wrong. It also tells you whether it looked at the pages itself, and offers to when it didn't.

## Requirements

- **LibreOffice is required.** docpdf converts with LibreOffice and can't convert anything without it. If it's missing, Claude says so and asks before installing it, because it's a large download.
- **A place where Claude can run commands:** Claude Code on macOS, Windows or Linux, or claude.ai's own sandbox (tested 2026-10-23: LibreOffice is already installed there).
- Python 3.10 or newer, to install the `docpdf` command.

## What the plugin runs and downloads

- The plugin itself is one skill: instructions that tell Claude how to use the `docpdf` command. It has no hooks, no MCP servers and no background processes.
- If `docpdf` isn't installed, or is older than this plugin, Claude installs the release this plugin belongs to: the wheel attached to its [GitHub release](https://github.com/RazorII/docpdf/releases), checked against the SHA-256 written into the skill before anything is installed, with uv, pipx or pip. A download that doesn't match is deleted. With uv the command is:

  ```
  mkdir -p ~/.local/bin && curl -fsSL -o ~/.local/bin/docpdf-0.1.9-py3-none-any.whl https://github.com/RazorII/docpdf/releases/download/v0.1.9/docpdf-0.1.9-py3-none-any.whl && echo "6e9cfac8010fe2c4437e4c1d1edd9768f0366e35bbb41e6a8764f8a19ad58a9f  $HOME/.local/bin/docpdf-0.1.9-py3-none-any.whl" | shasum -a 256 -c - && uv tool install --force ~/.local/bin/docpdf-0.1.9-py3-none-any.whl && rm ~/.local/bin/docpdf-0.1.9-py3-none-any.whl || { rm -f ~/.local/bin/docpdf-0.1.9-py3-none-any.whl; echo "docpdf wasn't installed"; false; }
  ```

  pipx and pip get the same download and check. On Windows the check runs with Windows' own `certutil`, since Claude Code's shell there has no `shasum`. docpdf's only dependency is [pypdf](https://pypi.org/project/pypdf/) 7, from PyPI.
- If LibreOffice is missing, Claude offers to install it with your system's package manager (Homebrew, winget or apt), and only does so with your OK.
- Conversion runs entirely on your machine. docpdf sends nothing anywhere and has no telemetry ([privacy policy](https://github.com/RazorII/docpdf/blob/main/PRIVACY.md)).
- To check how a PDF looks, Claude may render its pages to images on your machine and look at them.

## Examples

- "Turn `contract.docx` into a PDF I can send." Claude converts it and tells you whether the PDF matches: same page count, same fonts, all the text and pictures.
- "Convert every Word file in this folder to PDF and put the PDFs in `out/`." Claude converts them in one run and lists any file whose PDF doesn't match.
- "The PDF of my CV has the wrong font. Make it again and tell me what went wrong." Claude converts it, names the font the document asks for that this computer doesn't have, and offers to install it and convert again.
- "Check how the report you just wrote looks." After another skill writes a `.docx`, Claude renders it and looks at the pages.

## Install

```
claude plugin marketplace add RazorII/claude-plugins
claude plugin install docpdf@razorii
```

## Permissions

Claude Code asks before each new command it runs. So that a conversion doesn't stop on a permission request, allow the three commands the skill runs on its own, in both forms it uses, in your Claude Code permission settings (`permissions.allow` in `~/.claude/settings.json`). The second form is how Claude runs docpdf while `~/.local/bin` isn't on your shell's PATH, as it often isn't right after the first install:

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

`docpdf --version` and `docpdf --engines` only report what's installed. `docpdf --json` writes a PDF next to each document (or into the folder given with `-o`), and never replaces an existing PDF unless `--overwrite` is given. Everything else stays on ask: Claude Code shows its permission prompt before Claude installs docpdf or LibreOffice.

Source, issues and the full documentation: [github.com/RazorII/docpdf](https://github.com/RazorII/docpdf). MIT licensed.
