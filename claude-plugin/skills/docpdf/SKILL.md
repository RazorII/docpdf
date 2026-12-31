---
name: docpdf
description: Convert Word documents (.docx, .doc, .rtf, .odt, .docm and templates), or whole folders of them, to PDF from the command line with docpdf, which converts with LibreOffice and then checks the PDF's page count, fonts, text and pictures against the document. Use whenever the user wants a Word file as a PDF (to print, sign, send, attach or upload), asks to convert doc/docx/rtf/odt to PDF, a PDF made from a Word file looks wrong, or you need to render a Word document to check how it looks (especially on macOS).
license: MIT
compatibility: Needs docpdf 0.1.10 or newer (the plugin doesn't install it), LibreOffice, Python 3.10 or newer, macOS 13 or newer on a Mac (for docpdf 0.4.0 and later), and a shell to run commands in (Claude Code on macOS, Windows or Linux, or claude.ai's sandbox). Converting uses no network.
---

# docpdf: Word documents to faithful PDFs

docpdf converts a document, then checks the result: the page count Word recorded against the PDF's, the fonts the document asks for against the fonts in the PDF, that the text made it in, that no picture went missing, and whether the PDF shows tracked changes. A conversion can "succeed" and still be wrong, so the checks, and a look at the pages when it's worth it, are part of the job.

This skill needs **docpdf 0.1.10 or newer**, and **LibreOffice, which is required**: docpdf can't convert anything without it. It works wherever you can run shell commands: Claude Code on macOS, Windows or Linux, and claude.ai's own sandbox (tested 2026-10-23: Ubuntu 24.04, LibreOffice 24.2 already installed, uv available).

## 1. Find docpdf

uv puts the command in `~/.local/bin`, which often isn't on the shell's PATH. So look in all three places:

1. `docpdf --version`
2. `~/.local/bin/docpdf --version` (on Windows, `%USERPROFILE%\.local\bin\docpdf.exe --version`)
3. `"$(uv tool dir --bin)/docpdf" --version`, when uv is installed

Use whichever works for everything below. This plugin doesn't install docpdf. If none of them works, or the version is older than 0.1.10, tell the user that this skill needs docpdf 0.1.10 or newer, point them to the install instructions at https://github.com/RazorII/docpdf#install, and stop.

Then run `docpdf --engines`. Exit code 3 means LibreOffice isn't installed, and nothing can be converted until it is. Tell the user that plainly, point them to the same install instructions, which say how to get LibreOffice on each system, and stop.

In a sandbox (claude.ai and the like), write PDFs where that environment hands files to the user, not just into its working folder.

## 2. Convert

```
docpdf --json FILE-OR-FOLDER [...] [-o OUTDIR]
```

- Without `-o`, each PDF is written next to its document.
- Since docpdf 0.3.0, a folder is converted with its subfolders, and `-o` keeps them. `folders` in the output says how many documents were found and how many other files were left alone: pass that on in one line.
- `.docm`, `.dotx`, `.dotm`, `.dot` and `.ott` work since 0.3.0 too. An older docpdf says a folder isn't found and the type isn't supported: tell the user a newer one can do it. Macros don't run during conversion.
- docpdf refuses to replace an existing PDF. Only add `--overwrite` once the user has said the old PDF can go.
- Two documents with the same name can't go into one `-o` folder: the second one fails, with or without `--overwrite`. Convert it into another folder.
- Add `--strict` in scripts that must stop on any warning (exit code 4).

Exit codes: 0 converted (read the warnings anyway), 1 a document failed, 2 bad arguments, 3 no converter, 4 a strict check failed.

## 3. Read the result

For each entry in `results`:

- `ok` false: report `error` in plain words. Don't retry with other tools without saying so. When it says the document is locked, ask the user for a copy without the password. Never ask for the password, and never try to break the lock.
- `warnings`: every warning goes to the user, in plain words. Never call a PDF faithful while it has warnings.
- `unexpected_fonts` not empty: the converter swapped fonts. `fonts_not_in_pdf` lists the fonts the document asked for that didn't make it in, most used first, so the first one or two are usually the ones missing from this computer. Offer to install them (or ask the user where they come from), then convert again.
- `stand_ins` / `notes`: a font the document asks for wasn't used, and a free font with exactly the same letter widths stood in (Carlito for Calibri, Caladea for Cambria, Liberation for Arial, Helvetica, Times New Roman, Times, Courier New and Courier). Lines and pages break as in the original; only the letter shapes differ slightly. Mention it in one line, in the note's own terms: usually the font isn't installed, but on a Mac, Times and Courier are installed and LibreOffice can't use them (LibreOffice bug tdf#151883), so installing them changes nothing. It isn't a failure, unless the user needs the exact typeface (a brand font, say), in which case the original font has to be installed.
- `symbol_fonts` / `notes`: a font the document doesn't ask for drew only symbols or fixed-width spaces, such as a check box or an arrow that the document's own font doesn't have. No words are affected. Mention it only if the exact look of those symbols matters.
- `pages` vs `expected_pages`: a difference means the layout reflowed, usually because of the font swap. `expected_pages` null: the page count wasn't checked. The note says why: the count stored in the document can't be right, docpdf found none, or it can't check this format (`.doc`, `.dot`, `.rtf`, `.odt`, `.ott`). Before docpdf 0.4.0 the note can be missing. It isn't a failure, but don't say the page count is right.
- `missing_text` not empty: those passages aren't in the PDF. Usually a text box, header or footer was dropped. Name the first one or two.
- `unsure_text` not empty: a header or footer isn't in the PDF, and docpdf can't tell whether it should be, mostly in documents with several sections. It isn't a failure. Look at the pages, and tell the user if a letterhead or a footer is missing. In an `.odt`, docpdf never checks headers and footers, and says nothing.
- `comments` above 0 (since 0.3.0): the document has comments, and the PDF doesn't. Say so in one line, with the number: the user may want them settled, or gone from the original, before anything is sent. `null`: docpdf couldn't tell.
- `tracked_changes`: how many tracked changes the document has, and `shown`, whether the PDF shows them.
  - `shown` true: the PDF has the changes marked, with deleted text struck through. Tell the user before the PDF goes anywhere, with the example from the warning. For a clean copy, the user decides which changes to accept or reject; never decide that for them.
  - A warning that deleted text is shown as normal text, or a deleted picture or object as if it were still there: say so first, because nothing in the PDF marks it as deleted.
  - `shown` false and counts above 0, without such a warning: pass on the note in one line. If a deletion has to be gone (an old price, a name), look for it on the pages first: docpdf can miss very short ones and words the document also has elsewhere.
  - `shown` null: the changes are in a header or footer, and docpdf can't tell whether it was printed. Look at the pages.
  - `tracked_changes` itself `null`: docpdf couldn't look (always so for `.doc` and `.rtf`). Say so if the document may have tracked changes.
- `hidden_text` not empty (older versions of docpdf don't have this check or `tried`): those passages are in the PDF, but nobody can see them: they stand off the page or under a picture or a filled box. Say so like missing text, and look at the pages.
- `engine` "foffice": docpdf also tried an optional second converter, f-office, and kept its PDF because LibreOffice's had the wrong page count (`tried` says what was wrong with it; the `engine` at the top of the output only names the converter that goes first). Tell the user in one line, with the note's own words about accessibility tags. Always look at the pages: page numbers, chart colours, table edges and the position of logos are where it goes wrong.
- A note that f-office may get the page count right: pass it on in one line and point to https://github.com/RazorII/docpdf#a-second-converter. Whether to add another program is the user's decision, so never add it yourself.
- `images_in_pdf` lower than `images_expected`: a picture (often a logo or a signature) is missing.
- `fonts_checked` false: the font check couldn't run, and a note says why. A binary `.doc` never gets it, so a swapped font wouldn't show; say so, and if the fonts matter, offer to convert a `.docx` copy instead. `text_checked` false: the text, picture and tracked-changes checks couldn't run either, so say that too. That's always so for `.doc` and `.rtf`, and for the odd `.docx` docpdf can't read, where a note says why. With a warning that docpdf couldn't read the text on some pages of the PDF, only the text check is missing: look at those pages.

## 4. Decide whether to look at the pages

`visual_check.suggested` is true when a check found a problem (`problems` names which), when the document has pictures, text boxes, drawn shapes, floating objects, columns or charts (where a converter is most likely to put something in the wrong place), or when docpdf couldn't look inside the file. `visual_check.reasons` says which.

Look at the pages when `visual_check.suggested` is true, or when the PDF is going to be printed, signed, or sent to a court, an authority or a client, whatever docpdf says. Skip the look when it's false and nothing says the PDF is headed somewhere that matters: plain text and tables, every check passed.

To look, draw the pages into a scratch folder and read the images: `docpdf pages file.pdf -o <scratch folder>`, with `-p 1,7,30` for some of them (since docpdf 0.4.0; with an older one, `pdftoppm -r 60 -png file.pdf page`, if it's installed). Check what a reader would notice: letterhead and logos, text boxes, tables, columns, page breaks, signature lines. For a long document (more than about 10 pages), look at the first page, the last page and the pages in `image_pages`, not every page.

## 5. Tell the user what you looked at

Always end with one short line about the pages, so the user knows what they're relying on:

- Looked at every page: "I looked at both pages: the letterhead and the signature lines are in place."
- Looked at some: name them and why, and offer the rest: "I looked at pages 1, 7 and 30 (first, last, and the ones with pictures). Want me to check the other 27?"
- Didn't look: give the reason in a few words, say when it would still be worth it, and offer: "I didn't look at the pages: plain text and every check passed. Worth a look if it's going to print. Want me to?"

## Checking a Word document you made or edited

When another skill has just written or changed a `.docx` and you want to see how it looks, render it with docpdf: `docpdf pages --json file.docx -o <scratch folder>` draws the pages and brings the same findings under `conversion` (since docpdf 0.4.0; with an older one, `docpdf --json -o <scratch folder> file.docx`, then `pdftoppm`). On macOS this matters: a LibreOffice helper that forces `SAL_USE_VCLPLUGIN=svp` (Anthropic's `docx` skill does, in `scripts/office/soffice.py`) can't see the Mac's fonts, so its renders show substitute fonts and shifted line and page breaks. Judging layout from such a render leads to "fixing" problems that aren't there, or missing ones that are.

## Don't

- Don't call `soffice --headless --convert-to pdf` directly on a Mac. It silently substitutes the Mac's own fonts; docpdf exists to avoid that.
- Don't use pandoc, textutil or Quick Look for this. They rebuild the layout instead of rendering it.
- Don't edit the original document to make a conversion pass.
