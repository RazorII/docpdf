# Support

Questions go to [Discussions](https://github.com/RazorII/docpdf/discussions/categories/q-a), bugs to [Issues](https://github.com/RazorII/docpdf/issues/new/choose), security problems to [SECURITY.md](SECURITY.md).

## What never goes in an issue

An issue is public, and an edit doesn't take anything back. So never post:

- **A document, its PDF or a page of either**, not even a screenshot or a crop. Describe it by its kind instead: "a two-page contract with a logo in the header", "a CV with two columns".
- **The `docpdf --json` output as it is.** It holds your file paths, and the warnings can quote your document. With jq installed, this prints only the parts that are safe to post:

  ```
  docpdf --json FILE -o OUTDIR | jq '.results[] | {ok, engine, pages, expected_pages, fonts_checked, text_checked, images_expected, images_in_pdf, layout, tracked_changes, comments, problems}'
  ```

The best report is a small document you made up that shows the same problem. Type a few lines with the same layout, font and settings, and convert that. You can attach a made-up document.

## Known and planned

We know about these already, so they need no new issue unless one behaves differently from what's written here. Bigger additions are in the README's [What's planned](README.md#whats-planned).

- **docpdf can't be sure about every header and footer.** A Word document can store headers and footers it never prints, and the PDF doesn't say which ones should be there. docpdf warns when one is missing that it's sure about. For the others you get a note: those of a section that starts in the middle of a page or in a new column, some even-page ones, and some in documents with several sections. So the note can also come up when nothing is wrong. In an `.odt` docpdf checks no headers or footers and says nothing. Meanwhile, look at the pages when a letterhead or a footer matters.
- **Hidden tracked changes aren't always gone.** LibreOffice prints some deleted words even when the document hides its changes. docpdf looks for them in the PDF, but it can miss very short ones and words the document also has elsewhere. Meanwhile, accept or reject the changes in the document when a deletion has to be gone.
- **The warning about deleted text can be wrong.** docpdf goes by the words, so it can take the same words from another place, such as a cross-reference that was never updated, for the deleted ones. Meanwhile, look for them on the page.
- **A Strict Open XML `.docx` isn't checked for page count, text, pictures or tracked changes.** Word can save one on request, and docpdf says in its notes what it didn't check. Meanwhile, save it as a normal Word document.
- **f-office's PDFs lose some things.** They have no accessibility tags and no document language, page numbers can be missing, and something can stand in the wrong place. docpdf suggests a look at the pages every time it keeps one. Meanwhile, use `--engine libreoffice` when that matters more than the page count.
- **docpdf doesn't see every kind of hidden text.** It knows about text off the page and text under a picture or a filled box. White text on white, text cut off by a frame, and text under a slanted, rounded or see-through shape or a picture cut to a shape go unnoticed, and so does a covered passage whose words also stand elsewhere in the document. And some documents hide text themselves, such as a line under a cover picture, so the warning can come up although Word hides it too.
- **Comments aren't in the PDF.** docpdf says how many there are. Meanwhile, print the document to PDF from Word or LibreOffice with comments turned on.
- **docpdf can't open a locked document**, not even when you know the password. Meanwhile, save a copy without the password and convert that.
- **docpdf doesn't accept or reject tracked changes.** It tells you when the PDF shows them. Meanwhile, accept or reject them in Word or LibreOffice, then convert again.
- **`.doc`, `.dot`, `.rtf`, `.odt` and `.ott` files get fewer checks.** docpdf can't look inside a `.doc`, `.dot` or `.rtf` for text, pictures or tracked changes, and it can't read the fonts of a `.doc` or `.dot` either. For none of the five does it check the page count, and a note says so. Meanwhile, save a copy as `.docx` and convert that.
- **A page count warning can be wrong.** docpdf compares the PDF with the page count Word saved in the document, and that count can be out of date. When it can't be right, docpdf says so in a note instead, but it doesn't recognise every case. Meanwhile, look at the last page: if the document ends where it should, the count was old.
- **Some text can be called missing when it's in the PDF.** We've seen it with Arabic that has vowel marks, Persian names, keycap emoji, and text that a narrow table column breaks into several pieces. Meanwhile, look for the words on the page.
- **A missing font can go unnoticed.** That happens when LibreOffice replaces it with a font the document also uses. With a barcode font, for example, the PDF can show plain characters instead of the barcode, and docpdf says OK. Meanwhile, look at the pages when a document has a barcode or another special font.
- **"Most likely missing" can name a font you have.** docpdf says that when a font was swapped, but the font can also be installed and only lack those characters, such as Hindi in Arial. Meanwhile, check whether the font is on your computer before you look for it.
- **On a Mac, Times and Courier come out as Liberation Serif and Liberation Mono.** The letter widths are the same, so lines and pages break as they should. The cause is in LibreOffice ([tdf#151883](https://bugs.documentfoundation.org/show_bug.cgi?id=151883)).
- **The MCP server can't use files in most cloud folders on a Mac**, because they are inside `~/Library`, which it stays out of. iCloud Drive's own folder is the exception and works, but the iCloud folders of other apps, such as Pages, don't. Meanwhile, copy the document to iCloud Drive or to your Documents folder.
- **In claude.ai, docpdf has to be installed again in each chat**, because every chat starts in a fresh sandbox.
