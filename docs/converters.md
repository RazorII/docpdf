# Converters

LibreOffice converts every document. f-office is optional and only gets a second try.

| Converter | macOS | Windows | Linux |
|---|---|---|---|
| LibreOffice (required) | yes | yes | yes |
| [f-office](https://github.com/f-hq/f-office) (optional) | yes | yes, not on ARM | yes, not on musl (Alpine) |
| Microsoft Word | planned | planned | n/a |

Word is the reference renderer for Word files, so it will go first once its automation has been tested against a licensed copy. Without a Microsoft 365 subscription, Word for Mac runs read-only and refuses to save, PDF included (tested with Word 16.114 on macOS 27). If you have a licensed Word on a Mac or on Windows and would like to help test, please open an issue.

## f-office, the second converter

LibreOffice sometimes breaks lines or pages in other places than Word, and the PDF gets a page more or less. For those documents docpdf can also try [f-office](https://github.com/f-hq/f-office), a separate open-source program (MIT license) by other people. You add it once:

```
docpdf --add-foffice
```

That downloads f-office 0.14.0 (about 33 MB) from its GitHub release, checks the file against the SHA-256 written into docpdf, and puts the program and its license into docpdf's own folder. Nothing goes on your PATH, and an f-office you installed yourself isn't touched. `docpdf --remove-foffice` deletes docpdf's copy again. Converting itself still uses no network.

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
- **It doesn't get every document.** Only `.docx` files do. Documents with tracked changes, documents whose text or pictures docpdf couldn't check, documents with scripts other than Latin, Greek and Cyrillic, and documents where one numbered list runs through the text and a text box always stay with LibreOffice.
- **Its Mac program isn't notarized by Apple.** The checksum is what tells docpdf that it's the right file.

`--engine libreoffice` leaves f-office out, and so does setting `DOCPDF_FOFFICE` to a path that doesn't exist. If you've installed a tested version of f-office yourself, docpdf uses that without `--add-foffice`. `DOCPDF_FOFFICE` can also name the `foffice` program to use, and then docpdf looks at no other. `--engine foffice` converts with f-office alone, `.docx` and `.doc` only.
