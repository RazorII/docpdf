"""Comments, which no PDF gets, and locked documents, which no converter opens."""

from __future__ import annotations

import json
import struct
import subprocess
import zipfile

import pytest

from conftest import CONTENT_TYPES, RELS, make_docx, make_rtf
from docpdf import cli, left_out, oldword
from docpdf.content import read_content
from docpdf.engines import Engine

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT_W = "http://purl.oclc.org/ooxml/wordprocessingml/main"
OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"


def with_comments(path, stored=(0, 1), used=(0, 1), namespace=W):
    """A .docx with these comments, and a text that refers to those."""
    marks = "".join(f'<w:r><w:commentReference w:id="{i}"/></w:r>' for i in used)
    comments = "".join(
        f'<w:comment w:id="{i}" w:author="Ann"><w:p><w:r><w:t>secret remark {i}</w:t></w:r></w:p></w:comment>'
        for i in stored
    )
    types = CONTENT_TYPES.replace(
        "</Types>",
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument'
        '.wordprocessingml.comments+xml"/></Types>',
    ).replace('<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument'
              '.extended-properties+xml"/>', "")
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", RELS.split('<Relationship Id="rId2"')[0] + "</Relationships>")
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/document.xml", f'<w:document xmlns:w="{namespace}"><w:body><w:p><w:r><w:t>The text.</w:t></w:r>'
                   f"{marks}</w:p></w:body></w:document>")
        z.writestr("word/comments.xml", f'<w:comments xmlns:w="{namespace}">{comments}</w:comments>')
    return path


def make_odt(path, body, manifest="", mimetype="application/vnd.oasis.opendocument.text", more=()):
    entries = "".join(
        f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type="{kind}">{inside}</manifest:file-entry>'
        for name, kind, inside in (("/", mimetype, ""), ("content.xml", "text/xml", manifest), *((n, "text/xml", "") for n in more))
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", mimetype)
        z.writestr("content.xml", f'<office:document-content xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:script="urn:oasis:names:tc:opendocument:xmlns:script:1.0" '
                   f'xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.3">{body}</office:document-content>')
        z.writestr("META-INF/manifest.xml", '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns'
                   f':manifest:1.0" manifest:version="1.3">{entries}</manifest:manifest>')
    return path


REMARK = "<office:annotation><dc:creator>Ann</dc:creator><text:p>secret remark</text:p></office:annotation>"
COMMENTED = (
    f"<office:body><office:text><text:p>{REMARK}Words after a remark. More {REMARK}words<text:s/>{REMARK} at the end."
    "</text:p></office:text></office:body>"
)


def compound(streams, small=True):
    """A compound file, the way Word 97 writes one, with every stream in one piece.

    small puts them where streams under 4 KB go. Otherwise each is filled up to 4 KB, which gives it blocks of its own.
    """
    block, end, free = 512, 0xFFFFFFFE, 0xFFFFFFFF
    fat, blocks, entries = [0xFFFFFFFD], [b""], []

    def add(data):
        first = len(blocks)
        for at in range(0, max(len(data), 1), block):
            blocks.append(data[at : at + block].ljust(block, b"\0"))
            fat.append(len(blocks))
        fat[-1] = end
        return first

    inside, table = b"", []
    for name, data in streams.items():
        if small:
            count = -(-len(data) // 64)
            entries.append((name, 2, len(table), len(data)))
            table += [*range(len(table) + 1, len(table) + count), end]
            inside += data.ljust(count * 64, b"\0")
        else:
            entries.append((name, 2, add(data.ljust(4096, b"\0")), 4096))
    root = add(inside) if small else end
    small_table = add(struct.pack(f"<{len(table)}I", *table).ljust(block, b"\xff")) if small else end
    listed = b""
    for name, kind, first, size in [("Root Entry", 5, root, len(inside)), *entries]:
        spelled = (name + "\0").encode("utf-16-le")
        listed += (spelled.ljust(64, b"\0") + struct.pack("<HBBIII", len(spelled), kind, 1, free, free, free)
                   + b"\0" * 36 + struct.pack("<IQ", first, size))
    names = add(listed)
    head = (oldword.MAGIC + b"\0" * 16 + struct.pack("<HHHHH6x", 0x3E, 3, 0xFFFE, 9, 6)
            + struct.pack("<9I", 0, 1, names, 0, 4096, small_table, int(small), end, 0) + struct.pack("<I", 0)
            + b"\xff" * 108 * 4)
    blocks[0] = struct.pack(f"<{len(fat)}I", *fat).ljust(block, b"\xff")
    return head + b"".join(blocks)


def word_97(locked=False, comments=0):
    start = bytearray(1024)
    struct.pack_into("<HH", start, 0, 0xA5EC, 0x00C1)
    struct.pack_into("<H", start, 0x0A, 0x1000 | (0x0100 if locked else 0))
    struct.pack_into("<I", start, 0xBE, 4 + 34 * comments if comments else 0)
    return bytes(start)


@pytest.mark.parametrize("small", [True, False])
@pytest.mark.parametrize("comments", [0, 1, 12])
def test_the_comments_of_a_doc_are_counted(tmp_path, small, comments):
    doc = tmp_path / "a.doc"
    doc.write_bytes(compound({"1Table": b"x" * 700, "WordDocument": word_97(comments=comments)}, small))
    assert left_out.count_comments(doc) == comments
    assert not left_out.is_locked(doc)


@pytest.mark.parametrize("small", [True, False])
def test_a_locked_doc_is_seen(tmp_path, small):
    doc = tmp_path / "a.doc"
    doc.write_bytes(compound({"1Table": b"x" * 700, "WordDocument": word_97(locked=True)}, small))
    assert left_out.is_locked(doc)


def test_a_locked_docx_is_a_compound_file_with_the_document_inside(tmp_path):
    docx = tmp_path / "a.docx"
    docx.write_bytes(compound({"EncryptionInfo": b"x" * 100, "EncryptedPackage": b"y" * 900}))
    assert left_out.is_locked(docx)


def test_a_locked_odt_says_so_in_its_list_of_parts(tmp_path):
    locked = make_odt(tmp_path / "a.odt", "", manifest='<manifest:encryption-data manifest:checksum="x"/>')
    assert left_out.is_locked(locked)
    assert not left_out.is_locked(make_odt(tmp_path / "b.odt", COMMENTED))


@pytest.mark.parametrize("cut", [0, 7, 511, 512, 700, 1500, 2100])
def test_a_file_that_stops_too_early_is_no_locked_one(tmp_path, cut):
    doc = tmp_path / "a.doc"
    doc.write_bytes(compound({"WordDocument": word_97()})[:cut])
    assert not left_out.is_locked(doc)
    assert left_out.count_comments(doc) in (None, 0)


def test_a_file_whose_blocks_go_in_a_circle_comes_to_an_end(tmp_path):
    whole = bytearray(compound({"WordDocument": word_97(comments=2)}, small=False))
    for place in range(1, 40):  # every block says the first one comes next
        struct.pack_into("<I", whole, 512 + place * 4, 1)
    doc = tmp_path / "a.doc"
    doc.write_bytes(whole)
    assert not left_out.is_locked(doc)


@pytest.mark.parametrize("name", ["a.docx", "a.doc", "a.odt"])
def test_docpdf_says_that_a_document_is_locked(tmp_path, capsys, monkeypatch, name):
    class Never(Engine):
        name, label = "libreoffice", "LibreOffice"

        def convert(self, src, workdir, timeout):
            raise AssertionError("a locked document needs no converter")

    monkeypatch.setattr(cli, "_pick_engine", lambda wanted: Never())
    path = tmp_path / name
    if name.endswith(".odt"):
        make_odt(path, "", manifest='<manifest:encryption-data manifest:checksum="x"/>')
    else:
        path.write_bytes(compound({"EncryptedPackage": b"y"} if name == "a.docx" else {"WordDocument": word_97(True)}))
    assert cli.main(["--json", str(path)]) == cli.EXIT_FAILED
    result = json.loads(capsys.readouterr().out)["results"][0]
    assert "locked" in result["error"] and "password" in result["error"]
    assert result["pdf"] is None and not path.with_suffix(".pdf").exists()


@pytest.mark.parametrize("namespace", [W, STRICT_W])
def test_only_comments_the_text_refers_to_count(tmp_path, namespace):
    assert left_out.count_comments(with_comments(tmp_path / "a.docx", namespace=namespace)) == 2
    assert left_out.count_comments(with_comments(tmp_path / "b.docx", (0, 1, 2), (1,), namespace)) == 1
    assert left_out.count_comments(with_comments(tmp_path / "c.docx", (), (0,), namespace)) == 0


def test_the_comments_of_the_other_formats(tmp_path):
    assert left_out.count_comments(make_docx(tmp_path / "a.docx", ["text"])) == 0
    assert left_out.count_comments(make_odt(tmp_path / "a.odt", COMMENTED)) == 3
    assert left_out.count_comments(make_rtf(tmp_path / "a.rtf", r"text{\*\atnid A}{\*\annotation remark}")) == 1
    assert left_out.count_comments(make_rtf(tmp_path / "b.rtf", r"annotation")) == 0
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"PK no")
    assert left_out.count_comments(broken) is None


def test_the_words_around_a_comment_in_an_odt_are_still_expected(tmp_path):
    read = read_content(make_odt(tmp_path / "a.odt", COMMENTED))
    assert ["".join("".join(p).split()) for p in read.paragraphs] == ["Wordsafteraremark.Morewordsattheend."]


def test_a_note_says_the_pdf_has_no_comments(tmp_path, capsys, libreoffice):
    one = with_comments(tmp_path / "one.docx", (0,), (0,))
    two = with_comments(tmp_path / "two.docx")
    odt = make_odt(tmp_path / "three.odt", COMMENTED)
    none = make_docx(tmp_path / "none.docx", ["text"])
    code = cli.main(["--json", "--strict", "-o", str(tmp_path / "out"), *map(str, (one, two, odt, none))])
    results = json.loads(capsys.readouterr().out)["results"]
    assert [r["comments"] for r in results] == [1, 2, 3, 0]
    said = [[note for note in r["notes"] if "comment" in note] for r in results]
    assert said == [
        ["The document has a comment, and it isn't in the PDF."],
        ["The document has 2 comments, and they aren't in the PDF."],
        ["The document has 3 comments, and they aren't in the PDF."],
        [],
    ]
    assert code == cli.EXIT_OK, results  # a note is no warning, and the .odt's remarks aren't missed as text
    from pypdf import PdfReader

    for r in results:
        pages = PdfReader(r["pdf"]).pages
        assert "secret" not in "".join(p.extract_text() for p in pages)
        assert not any(p.get("/Annots") for p in pages)


def test_a_macro_in_the_document_never_runs(tmp_path, capsys, libreoffice):
    """The macro would write a file as soon as the document opens. It does when LibreOffice opens it with macros on."""
    trace = tmp_path / "it ran"
    listener = (
        '<office:scripts><office:event-listeners><script:event-listener script:language="ooo:script" '
        'script:event-name="dom:load" xlink:href="vnd.sun.star.script:Standard.M1.Doit?language=Basic&amp;'
        'location=document" xlink:type="simple"/></office:event-listeners></office:scripts>'
    )
    basic = f"Sub Doit\nOpen &quot;{trace}&quot; For Output As #1\nPrint #1, 1\nClose #1\nEnd Sub"
    library = 'xmlns:library="http://openoffice.org/2000/library"'
    extra = {
        "Basic/script-lc.xml": f'<library:libraries {library}><library:library library:name="Standard" '
        'library:link="false"/></library:libraries>',
        "Basic/Standard/script-lb.xml": f'<library:library {library} library:name="Standard" library:readonly="false" '
        'library:passwordprotected="false"><library:element library:name="M1"/></library:library>',
        "Basic/Standard/M1.xml": '<script:module xmlns:script="http://openoffice.org/2000/script" script:name="M1" '
        f'script:language="StarBasic">{basic}</script:module>',
    }
    document = make_odt(tmp_path / "a.odt", listener + COMMENTED, more=extra)
    with zipfile.ZipFile(document, "a") as z:
        for name, content in extra.items():
            z.writestr(name, content)
    assert cli.main(["--json", str(document)]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["results"][0]["ok"]
    assert not trace.exists()


NEW_TYPES = {"dotx": "docx", "dot": "doc", "ott": "odt"}


def test_templates_and_macro_files_get_the_checks_of_their_kind(tmp_path, capsys, libreoffice):
    plain = make_docx(tmp_path / "plain.docx", ["one", "two"], stored_pages=2)
    made = []
    for suffix in NEW_TYPES:
        subprocess.run(
            libreoffice._command(tmp_path / "profile", ["--convert-to", suffix, "--outdir", str(tmp_path), str(plain)]),
            check=True, capture_output=True, timeout=180,
        )
        made.append((tmp_path / f"plain.{suffix}").rename(tmp_path / f"{suffix}.{suffix}"))
    for suffix, kind in (("docm", "document.macroEnabled"), ("dotm", "template.macroEnabledTemplate")):
        made.append(tmp_path / f"{suffix}.{suffix}")
        with zipfile.ZipFile(plain) as old, zipfile.ZipFile(made[-1], "w") as new:
            for name in old.namelist():
                new.writestr(name, old.read(name).replace(
                    b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                    f"application/vnd.ms-word.{kind}.main+xml".encode()))
    assert cli.main(["--json", "-o", str(tmp_path / "out"), *map(str, made)]) == cli.EXIT_OK
    for r in json.loads(capsys.readouterr().out)["results"]:
        assert r["pages"] == 2 and r["missing_text"] == [], r
        assert r["problems"] == [], r
        old = r["source"].endswith(".dot")
        assert r["text_checked"] is not old and r["fonts_checked"] is not old, r
        assert not old or any("a binary .dot asks for" in note for note in r["notes"])


@pytest.mark.parametrize("font", ["Liberation Serif", "No Such Font"])
def test_a_font_named_only_on_the_text_of_an_odt(font, tmp_path, capsys, libreoffice):
    """As LibreOffice 26 saves it: on the text's own style, not in the document's list of fonts."""
    with zipfile.ZipFile(tmp_path / "a.odt", "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("META-INF/manifest.xml", '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
                   '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                   '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        z.writestr("content.xml", '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
                   ' xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
                   ' xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"'
                   ' xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.3">'
                   '<office:font-face-decls><style:font-face style:name="Liberation Sans" svg:font-family="&apos;Liberation Sans&apos;"/>'
                   '</office:font-face-decls><office:automatic-styles><style:style style:name="T1" style:family="text">'
                   f'<style:text-properties fo:font-family="&apos;{font}&apos;"/></style:style></office:automatic-styles>'
                   '<office:body><office:text><text:p><text:span text:style-name="T1">Some words in that font.</text:span></text:p>'
                   '</office:text></office:body></office:document-content>')
    cli.main(["--json", str(tmp_path / "a.odt")])
    r = json.loads(capsys.readouterr().out)["results"][0]
    assert r["fonts_checked"]
    if font == "Liberation Serif":
        assert r["problems"] == [], r
    else:
        assert r["problems"] == ["fonts were swapped"] and "No Such Font" in r["warnings"][0], r
