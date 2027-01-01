# Benchmarks

How often docpdf's PDFs have the same number of pages as Microsoft Word's own, and how many of the differences docpdf warns about. Every release converts the same 500 real Word documents.

![Page counts that match Word's, differences docpdf warns about, documents without a warning, fonts the document doesn't ask for and seconds per document, by release](benchmarks/history.svg)

<!-- bench-history:start -->
| Version | Date | Mac | Dataset | Same number of pages as Word's PDF (%) ↑ | Different page counts docpdf warns about (%) ↑ | Documents without a warning (%) ↑ | Fonts per document that it doesn't ask for ↓ | Seconds per document (s) ↓ | Raw run |
|---|---|---|---|---|---|---|---|---|---|
| 0.1.1 | 2026-12-24 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 37.2 | 1.138 |  | [`run-0.1.1-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.1-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.2 | 2026-12-24 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 73.0 | 0.208 |  | [`run-0.1.2-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.2-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.3 | 2026-12-24 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.0 | 0.206 |  | [`run-0.1.3-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.3-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.4 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.0 | 0.212 |  | [`run-0.1.4-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.4-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.5 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.0 | 0.208 |  | [`run-0.1.5-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.5-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.6 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.0 | 0.208 |  | [`run-0.1.6-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.6-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.7 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.2 | 0.202 |  | [`run-0.1.7-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.7-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.8 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.2 | 0.204 |  | [`run-0.1.8-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.8-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.9 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 66.2 | 0.204 |  | [`run-0.1.9-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.9-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.10 | 2026-12-23 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 67.2 | 0.204 |  | [`run-0.1.10-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.10-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.11 | 2026-12-24 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 83.6 | 68.6 | 0.204 | 1.53 | [`run-0.1.11-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.11-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.1.12 | 2026-12-24 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 82.2 | 73.6 | 0.206 | 1.54 | [`run-0.1.12-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.1.12-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.2.0 | 2026-12-25 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 82.2 | 73.0 | 0.202 |  | [`run-0.2.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.2.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.3.0 | 2026-12-31 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 82.2 | 73.0 | 0.204 | 1.59 | [`run-0.3.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.3.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |
| 0.4.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (libreoffice-26.8.4) | `happendev/office-render-corpus` @`39314a8516bc` | 85.3 | 82.2 | 73.0 | 0.204 | 1.61 | [`run-0.4.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.4.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json) |

The chart joins a line only between runs on the same Mac and the same dataset revision (and variant, where one is named), so a changed machine or dataset starts a new line.
<!-- bench-history:end -->

## Reading the figures

- **The page counts are LibreOffice's.** LibreOffice lays out the pages, and docpdf checks the result. All these releases ran with the same LibreOffice, so every document has the same number of pages in all of them. That includes 0.2.0 and later, which were measured without the optional second converter. A new LibreOffice starts a new line in the chart.
- **0.1.2 and 0.1.3 changed what docpdf warns about.** In 0.1.2, free fonts with the same letter widths as the missing one became a note instead of a warning. 0.1.3 added the checks for missing text and pictures, so fewer documents came out without a warning. The PDFs didn't get worse.
- **0.1.11 turned harmless font warnings into notes.** When a font the document doesn't ask for drew only symbols, such as a check box or a bullet, docpdf now prints a note. The number of documents with a font warning went from 56 to 44. The symbols still count in "Fonts per document that it doesn't ask for", so that figure stays comparable.
- **0.1.12 took back false warnings.** docpdf no longer compares with a saved page count that can't be right, and it recognises text that is split over two places in the PDF. False page warnings went from 37 to 16, and documents with a warning about missing text from 39 to 27. The share of differences docpdf warns about went from 83.6 to 82.2 %: one of the 73 documents with a different page count had saved a count that can't be right, so docpdf no longer compares with it. The rules were found on these 500 documents, so we also tried them on 300 others from the same collection: 70.3 % without a warning became 74.3 %, and false page warnings went from 17 to 10.
- **0.2.0 also warns about text nobody can see.** The new check found some in 6 of the 500 documents. Three of them had no other warning, so the share without a warning went from 73.6 to 73.0 %. The PDFs didn't get worse.
- **The font figure moves a little by itself.** LibreOffice doesn't always pick the same stand-in for a missing character. One document, converted six times by the same docpdf, got an extra font in three of the PDFs. A difference of 0.01 between two releases means nothing, and "Documents without a warning" can move by a document or two with it.
- **Only 0.1.11, 0.1.12, 0.3.0 and 0.4.0 are timed.** The releases before 0.1.11 were measured in December 2026, several documents at a time on a busy Mac. Three documents each failed there with 0.1.9 and 0.1.10 and converted on a second try, which the run files mark with `"tries": 2`. A timed run gets no second try. 0.2.0 was converted one document at a time, twice, but both times other programs kept the Mac too busy for a fair timing, so it has no seconds. 0.4.0 takes 1.61 seconds per document, 0.3.0 took 1.59 and 0.1.12 took 1.54. 0.4.0 was also run twice, because other programs kept the Mac too busy the first time.

<!-- bench-conditions:start -->
## Test conditions

What the newest timed run ran under, recorded by `scripts/bench_conditions.py`. A run that isn't clean has no seconds per document in the table above.

**docpdf 0.4.0 with LibreOffice 26.8.4**, 2027-01-01, MacBook Pro, Apple M5 Pro, 64 GB ([`run-0.4.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json`](benchmarks/run-0.4.0-macbook-pro-m5-pro-libreoffice-26.8.4-39314a8.json)):

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (6 Super, 12 Performance), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 1274 s |
| Chip temperature | 57.5 °C on average, 65 at most |
| Fans | 1461 rpm on average, 1466 at most |
| System power | 18.7 W on average, 33.7 at most; 0.833 Wh per 100 documents |
| docpdf's peak memory | 1.03 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |
<!-- bench-conditions:end -->

## What is measured

- **Same number of pages as Word's PDF.** The share of documents whose PDF has as many pages as the one Word made. It covers the 495 documents that have a PDF from Word.
- **Different page counts docpdf warns about.** Of the documents whose page count differs from Word's PDF, the share docpdf gave a page-count warning. docpdf doesn't see Word's PDF: it compares with the page count Word saved in the document. When that saved count is out of date, docpdf misses a difference or warns about a PDF that matches. The run files count those false warnings as `false_page_warnings`: 37 in every release up to 0.1.11, and 16 since 0.1.12.
- **Documents without a warning.** The share of all 500 documents that converted without any warning.
- **Fonts per document that it doesn't ask for.** Fonts in the PDF that the document doesn't name and that aren't a stand-in with the same letter widths, on average. Symbols count too.
- **Seconds per document.** From starting docpdf to its exit, with LibreOffice starting anew each time, on average. One document at a time.

A document that fails or takes longer than five minutes counts as a failure. It is never dropped, and its time counts.

The benchmark doesn't compare what the pages look like. Two PDFs with the same number of pages can still differ.

## The documents

500 .docx files from UK public-sector websites, collected for [NapierOne](https://github.com/simonrdavies/NapierOne) by Edinburgh Napier University. They come from the [Office Render Corpus](https://huggingface.co/datasets/happendev/office-render-corpus), which adds a PDF of each made by Microsoft 365 Word on Windows. The corpus has 4,992 different Word files from NapierOne. The 500 were picked by hash, before any of them was converted. Five of the 500 have more than 60 pages, and the corpus has no PDF of those.

Most are in English and a few in Welsh. The figures say little about other languages, and nothing about .doc, .rtf and .odt files.

[`bench/documents.csv`](../bench/documents.csv) lists the 500 with their SHA-256 and the page count of Word's PDF. The documents themselves aren't in this repository.

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Source: S. R. Davies, R. Macfarlane and W. J. Buchanan, [NapierOne: A modern mixed file data set alternative to Govdocs1](https://doi.org/10.1016/j.fsidi.2021.301330).

## Running it yourself

From a checkout of this repository, with docpdf and LibreOffice installed. The download is 136 MB.

```
python3 bench/bench_corpus.py fetch ~/docpdf-bench
python3 bench/bench_corpus.py run ~/docpdf-bench --out my-run.json --gate 7200
python3 bench/bench_corpus.py show my-run.json
```

`fetch` checks every document against its SHA-256. `run` waits up to two hours for the Mac to be cool and idle, then times one document after another. If you only want the counts, `--jobs 3` is faster and times nothing. The font figures depend on the fonts on your computer.
