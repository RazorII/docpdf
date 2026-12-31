# What docpdf checks

After every conversion docpdf compares the PDF with the document. This page explains each check and its limits. What it can't see is in [Known and planned](../SUPPORT.md#known-and-planned).

- [The checks](#the-checks)
- [When to look at the pages](#when-to-look-at-the-pages)
- [Which checks cover which format](#which-checks-cover-which-format)
- [Fonts](#fonts)
- [Tracked changes](#tracked-changes)
- [Comments](#comments)

## The checks

- **Page count.** Word records how many pages a .docx had when it was last saved. If the PDF has a different count, the layout shifted. Sometimes there is no recorded count, or it can't be right, such as "1 page" for a document with ten page breaks. Then docpdf prints a note instead of comparing.
- **Fonts.** If the PDF contains a font the document never asked for, the converter couldn't find the right one and swapped in a lookalike. That changes line breaks, spacing and often the page count.
- **Text.** Every paragraph of the document, including footnotes, text boxes and the headers and footers it prints, has to be findable in the PDF's text. A dropped text box or letterhead shows up here. Some headers and footers docpdf can't be sure about: when one of those isn't in the PDF, it prints a note. [SUPPORT.md](../SUPPORT.md#known-and-planned) says which.
- **Text nobody can see.** Text can be in the PDF and still not be on the page: printed below its edge, or covered by a logo or a filled box. A text search finds it, a reader doesn't, so docpdf checks where it stands.
- **Pictures.** The PDF has to hold at least as many pictures as the document places, so a lost logo or signature image doesn't slip through.
- **Tracked changes.** If the document has tracked changes and the PDF shows them, docpdf says so. Otherwise a contract can go out with the old price struck through beside the new one.

Any of these prints a warning, and with `--strict` docpdf then exits with code 4.

## When to look at the pages

docpdf also says when the pages are worth a look. Pictures, text boxes, drawn shapes, floating objects, columns and charts are where a converter is most likely to put something in the wrong place, and no automatic check sees a logo that moved. When a document has any of them, or a check failed, the output ends with `Worth a look at the pages:` and the reasons (`visual_check` in `--json`, with `image_pages` listing the pages that hold pictures).

## Which checks cover which format

Formats: `.docx`, `.doc`, `.rtf` and `.odt`, documents with macros (`.docm`) and templates (`.dotx`, `.dotm`, `.dot`, `.ott`). Macros don't run: LibreOffice converts without starting them. The font check covers all of these but `.doc` and `.dot`, which get a note saying so; the text, picture, layout and tracked-changes checks cover all but `.doc`, `.dot` and `.rtf`. The page-count check needs a Word file, `.docx` or its macro and template kinds, with a page count saved in it. Word saves one. In a Strict Open XML `.docx` docpdf can't read it.

Whenever the page count wasn't checked, docpdf says so and why. It's a note rather than a warning, so `--strict` still passes, and `expected_pages` in `--json` is `null`. When docpdf finds no count in a Word file, the note reads:

> The page count wasn't checked: docpdf found no saved page count in this file to compare with.

And for the other formats, with the file's own ending:

> The page count wasn't checked: docpdf can't do that for .odt files, only for .docx, .docm, .dotx and .dotm.

When the saved count can't be right, the note says why docpdf doesn't trust it.

## Fonts

### Stand-ins with the same letter widths

Not every substitute is a problem. Some free fonts are drawn with exactly the same letter widths as a commercial one: Carlito for Calibri, Caladea for Cambria, Liberation Sans, Serif and Mono for Arial, Times New Roman and Courier New (and for Helvetica, Times and Courier). LibreOffice ships them and uses them when the original is missing. Lines and pages then break exactly as in Word, so docpdf prints a note rather than a warning, and `--strict` still passes.

The same goes for symbols. Many text fonts have no check box or star, so LibreOffice takes it from another font. If that font draws nothing else, docpdf prints a note that names the symbols.

### Fonts in the document

Fonts embedded in the Word file itself are used, so a document that carries its own fonts converts correctly even where they aren't installed (tested with LibreOffice 26.8 on macOS).

### Fonts on a Mac

With `--headless`, LibreOffice switches to a renderer that can't see the Mac's own fonts in `/System/Library/Fonts`, so it substitutes without saying so. docpdf runs LibreOffice's macOS renderer instead (`SAL_USE_VCLPLUGIN=osx`). It still runs headless, with no window, no Dock icon and no change of focus, and it sees the Mac's fonts, except document-support fonts such as Times and Courier (below). If that renderer can't start (it needs a logged-in session), docpdf falls back to the plain one and the font check tells you what was swapped.

On a Mac, Times and Courier come out as Liberation Serif and Liberation Mono even though macOS has both: they're among macOS's document-support fonts, which LibreOffice can't use ([tdf#151883](https://bugs.documentfoundation.org/show_bug.cgi?id=151883)). docpdf says so in its note rather than calling them missing. Documents from Pages and TextEdit ask for Times, so expect that note on them.

## Tracked changes

Whether a PDF shows tracked changes depends on a setting saved in the document. docpdf reads it and tells you which way it went:

- **The PDF shows them:** deleted text struck through, new text beside it, bars in the margin. That's a warning, so `--strict` stops on it. For a clean copy, accept or reject the changes in the document, then convert again.
- **The document hides them:** the PDF should read as if every change were accepted, and docpdf prints a note. LibreOffice doesn't always leave deleted words out, for example when their formatting was changed too. So docpdf looks for them in the PDF and warns when it finds them as normal text. It can miss very short ones and words the document also has elsewhere, so look at the pages when a deletion has to be gone.
- **docpdf can't tell:** the changes are in a header or footer whose words don't settle whether it was printed, such as a page number. That's a warning too.

Whatever the setting, LibreOffice prints a deleted chart, an embedded object or a picture in Word's older format as if it were still there. docpdf warns about those.

In `--json`, `tracked_changes` counts the changes (`inserted`, `deleted`, `moved`, `formatting`) and says whether the PDF shows them (`shown`). `shown` is `null` when docpdf can't tell, and all of `tracked_changes` is `null` when it can't look, as in a `.doc` or `.rtf`.

## Comments

A PDF from docpdf never has the document's comments, whichever converter made it. When a document has any, docpdf prints a note with their number (`comments` in `--json`), so nobody takes the PDF for everything the file holds. It's a note rather than a warning, so `--strict` still passes.
