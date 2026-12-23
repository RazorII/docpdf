"""Small Word documents written part by part: tracked changes, sections, headers, footnotes and text boxes.

Everything in them is made up, and each helper returns the XML it stands for, so a test reads like the document.
"""

from __future__ import annotations

import itertools
import re
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Optional
from xml.sax.saxutils import escape

from conftest import NS

OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
DRAWINGML = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WML = "application/vnd.openxmlformats-officedocument.wordprocessingml"
HIDE = '<w:revisionView w:markup="0"/>'  # Word's "No Markup", stored in word/settings.xml
ODD_EVEN = "<w:evenAndOddHeaders/>"
PAGE_BREAK = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'

_ids = itertools.count(100)


def mark(author: str = "Ann", dated: bool = True) -> str:
    """The attributes every tracked change carries. The date can be missing."""
    return f'w:id="{next(_ids)}" w:author="{author}"' + (' w:date="2026-01-01T00:00:00Z"' if dated else "")


def run(text: str, props: str = "", tag: str = "t") -> str:
    props = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{props}<w:{tag} xml:space="preserve">{escape(text)}</w:{tag}></w:r>'


def inserted(text: str, author: str = "Ann") -> str:
    return f"<w:ins {mark(author)}>{run(text)}</w:ins>"


def deleted(text: str, author: str = "Ann", props: str = "") -> str:
    return f'<w:del {mark(author)}>{run(text, props, "delText")}</w:del>'


def formatted(author: str = "Ann") -> str:
    """Run properties for bold that was added as a tracked change."""
    return f"<w:b/><w:rPrChange {mark(author)}><w:rPr/></w:rPrChange>"


def field(code: str, result: str = "", tag: str = "instrText") -> str:
    """A field with the result the file stores, which LibreOffice works out again. Many programs store none."""
    char = '<w:r><w:fldChar w:fldCharType="{}"/></w:r>'
    return (char.format("begin") + run(f" {code} ", tag=tag) + char.format("separate")
            + (run(result) if result else "") + char.format("end"))


def moved(text: str) -> tuple:
    """The two ends of a move: where the text was, and where it is now."""
    name = f"move{next(_ids)}"
    a, b = next(_ids), next(_ids)
    who = 'w:author="Ann" w:date="2026-01-01T00:00:00Z"'
    return (
        f'<w:moveFromRangeStart w:id="{a}" w:name="{name}" {who}/><w:moveFrom {mark()}>{run(text)}</w:moveFrom>'
        f'<w:moveFromRangeEnd w:id="{a}"/>',
        f'<w:moveToRangeStart w:id="{b}" w:name="{name}" {who}/><w:moveTo {mark()}>{run(text)}</w:moveTo>'
        f'<w:moveToRangeEnd w:id="{b}"/>',
    )


def para(*content: str, props: str = "") -> str:
    props = f"<w:pPr>{props}</w:pPr>" if props else ""
    return f'<w:p>{props}{"".join(content)}</w:p>'


def text(words: str) -> str:
    return para(run(words))


def ref(name: str, use: str = "default", kind: str = "header") -> str:
    return f'<w:{kind}Reference w:type="{use}" r:id="{name}"/>'


def section(refs: str = "", first_differs: bool = False, start: str = "", extra: str = "", old: str = "",
            landscape: bool = False) -> str:
    """Section properties. start is the w:type ("continuous", "oddPage", ...), old goes in as a tracked change."""
    start = f'<w:type w:val="{start}"/>' if start else ""
    size = 'w:w="16838" w:h="11906" w:orient="landscape"' if landscape else 'w:w="11906" w:h="16838"'
    old = f"<w:sectPrChange {mark()}>{old}</w:sectPrChange>" if old else ""
    return (
        f'<w:sectPr>{refs}{start}<w:pgSz {size}/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" '
        f'w:left="1440" w:header="708" w:footer="708" w:gutter="0"/>{extra}{"<w:titlePg/>" if first_differs else ""}'
        f"{old}</w:sectPr>"
    )


def ends(properties: str) -> str:
    """An empty paragraph that ends a section."""
    return para(props=properties)


def text_box(*paragraphs: str) -> str:
    return (
        f'<w:r><w:pict><v:shape id="box{next(_ids)}" type="#_x0000_t202" style="width:300pt;height:80pt"><v:textbox>'
        f'<w:txbxContent>{"".join(paragraphs)}</w:txbxContent></v:textbox></v:shape></w:pict></w:r>'
    )


def note_ref(number: int, props: str = "", kind: str = "footnote") -> str:
    props = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{props}<w:{kind}Reference w:id="{number}"/></w:r>'


def table(*rows: str, props: str = "", grid: str = "") -> str:
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="4000" w:type="dxa"/>{props}</w:tblPr><w:tblGrid><w:gridCol w:w="4000"/>{grid}'
        f'</w:tblGrid>{"".join(rows)}</w:tbl>'
    )


def row(content: str, props: str = "", cell: str = "") -> str:
    props = f"<w:trPr>{props}</w:trPr>" if props else ""
    return f'<w:tr>{props}<w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/>{cell}</w:tcPr>{para(content)}</w:tc></w:tr>'


def picture(name: str, props: str = "") -> str:
    props = f"<w:rPr>{props}</w:rPr>" if props else ""
    number = next(_ids)
    return (
        f'<w:r>{props}<w:drawing><wp:inline><wp:extent cx="900000" cy="900000"/><wp:docPr id="{number}" name="{name}"/>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
        f'<pic:nvPicPr><pic:cNvPr id="{number}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill>'
        f'<a:blip r:embed="{name}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm>'
        '<a:off x="0" y="0"/><a:ext cx="900000" cy="900000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        "</pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
    )


def shape(floating: bool = True) -> str:
    """A rectangle the way Word has written it since 2010."""
    size = '<wp:extent cx="1800000" cy="600000"/>'
    drawn = (
        f'<wp:docPr id="{next(_ids)}" name="Shape"/><a:graphic><a:graphicData uri="{WPS}"><wps:wsp xmlns:wps="{WPS}">'
        '<wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1800000" cy="600000"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:ln w="9525"><a:solidFill><a:srgbClr val="000000"/>'
        "</a:solidFill></a:ln></wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic>"
    )
    placed = (
        '<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="2" behindDoc="0" locked="0" '
        'layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column">'
        "<wp:posOffset>900000</wp:posOffset></wp:positionH><wp:positionV relativeFrom=\"paragraph\">"
        f"<wp:posOffset>300000</wp:posOffset></wp:positionV>{size}<wp:wrapNone/>{drawn}</wp:anchor>"
        if floating else f"<wp:inline>{size}{drawn}</wp:inline>"
    )
    return (
        f'<w:r><mc:AlternateContent xmlns:mc="{MC}"><mc:Choice Requires="wps"><w:drawing>{placed}</w:drawing>'
        "</mc:Choice><mc:Fallback/></mc:AlternateContent></w:r>"
    )


def chart() -> str:
    """The place of a chart in the line. Its data comes from add_chart."""
    return (
        f'<w:r><w:drawing><wp:inline><wp:extent cx="2400000" cy="1200000"/><wp:docPr id="{next(_ids)}" name="Chart"/>'
        f'<a:graphic><a:graphicData uri="{CHART}"><c:chart xmlns:c="{CHART}" r:id="rIdChart"/></a:graphicData>'
        "</a:graphic></wp:inline></w:drawing></w:r>"
    )


def add_chart(path: Path) -> Path:
    """Put a grey column chart of three numbers behind chart()."""
    def points(values) -> str:
        return f'<c:ptCount val="{len(values)}"/>' + "".join(
            f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(values))

    def axis(kind: str, number: int, side: str) -> str:
        return (f'<c:{kind}><c:axId val="{number}"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
                f'<c:axPos val="{side}"/><c:crossAx val="{3 - number}"/></c:{kind}>')

    data = (
        f'<?xml version="1.0" encoding="UTF-8"?><c:chartSpace xmlns:c="{CHART}" xmlns:a="{DRAWINGML}">'
        '<c:chart><c:plotArea><c:layout/><c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>'
        '<c:ser><c:idx val="0"/><c:order val="0"/><c:spPr><a:solidFill><a:srgbClr val="808080"/></a:solidFill></c:spPr>'
        f'<c:cat><c:strRef><c:f>S!A1:A3</c:f><c:strCache>{points(["tea", "oat", "rye"])}</c:strCache></c:strRef>'
        "</c:cat>"
        f"<c:val><c:numRef><c:f>S!B1:B3</c:f><c:numCache>{points([3, 5, 4])}</c:numCache></c:numRef></c:val></c:ser>"
        f'<c:axId val="1"/><c:axId val="2"/></c:barChart>{axis("catAx", 1, "b")}{axis("valAx", 2, "l")}'
        "</c:plotArea></c:chart></c:chartSpace>"
    )
    kind = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"

    def link(name: str, xml: str) -> str:
        if name == "word/_rels/document.xml.rels":
            target = f'<Relationship Id="rIdChart" Type="{OFFICE}/chart" Target="charts/chart1.xml"/>'
            return xml.replace("</Relationships>", f"{target}</Relationships>")
        if name == "[Content_Types].xml":
            part = f'<Override PartName="/word/charts/chart1.xml" ContentType="{kind}"/>'
            return xml.replace("</Types>", f"{part}</Types>")
        return xml

    return change_parts(path, link, add={"word/charts/chart1.xml": data})


def old_picture(name: str) -> str:
    """A picture the way Word wrote it before 2007, and still writes the preview of an embedded object."""
    return (
        f'<w:r><w:pict><v:shape id="old{next(_ids)}" type="#_x0000_t75" style="width:70pt;height:70pt">'
        f'<v:imagedata r:id="{name}"/></v:shape></w:pict></w:r>'
    )


def png(red: int, green: int, blue: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + bytes((red, green, blue)) * 20 for _ in range(20))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 20, 20, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def docx(path: Path, body: str, settings: str = "", sections: Optional[str] = None,
         headers: Optional[Dict[str, str]] = None, footers: Optional[Dict[str, str]] = None,
         footnotes: Optional[Dict[int, str]] = None, endnotes: Optional[Dict[int, str]] = None,
         pictures: Optional[Dict[str, bytes]] = None) -> Path:
    """Write a .docx. Headers and footers are named by the id ref() uses; sections is the last section's properties."""
    parts: Dict[str, bytes] = {}
    types: List[str] = []
    rels: List[str] = []

    def add(name: str, xml: str, kind: str, rel: str, rel_id: str) -> None:
        parts[f"word/{name}"] = f'<?xml version="1.0" encoding="UTF-8"?>{xml}'.encode("utf-8")
        types.append(f'<Override PartName="/word/{name}" ContentType="{WML}.{kind}+xml"/>')
        rels.append(f'<Relationship Id="{rel_id}" Type="{OFFICE}/{rel}" Target="{name}"/>')

    add("settings.xml", f"<w:settings {NS}>{settings}</w:settings>", "settings", "settings", "rIdSettings")
    add("styles.xml", f'<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Liberation Serif" '
        'w:hAnsi="Liberation Serif" w:eastAsia="Liberation Serif" w:cs="Liberation Serif"/></w:rPr></w:rPrDefault>'
        "</w:docDefaults></w:styles>", "styles", "styles", "rIdStyles")
    for kind, tag, group in (("header", "hdr", headers), ("footer", "ftr", footers)):
        for i, (rel_id, content) in enumerate((group or {}).items(), 1):
            content = content if content.startswith("<w:") else text(content)
            add(f"{kind}{i}.xml", f"<w:{tag} {NS}>{content}</w:{tag}>", kind, kind, rel_id)
    for kind, group in (("footnote", footnotes), ("endnote", endnotes)):
        if group:
            notes = (
                f'<w:{kind} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{kind}>'
                f'<w:{kind} w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p>'
                f"</w:{kind}>"
            )
            for number, content in group.items():
                notes += f'<w:{kind} w:id="{number}">{para(f"<w:r><w:{kind}Ref/></w:r>", content)}</w:{kind}>'
            add(f"{kind}s.xml", f"<w:{kind}s {NS}>{notes}</w:{kind}s>", f"{kind}s", f"{kind}s", f"rId{kind}s")
    for name, data in (pictures or {}).items():
        parts[f"word/media/{name}.png"] = data
        rels.append(f'<Relationship Id="{name}" Type="{OFFICE}/image" Target="media/{name}.png"/>')

    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    relationships = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
            f'<Override PartName="/word/document.xml" ContentType="{WML}.document.main+xml"/>{"".join(types)}</Types>',
        )
        z.writestr("_rels/.rels", f'{head}{relationships}<Relationship Id="rId1" Type="{OFFICE}/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'{head}{relationships}{"".join(rels)}</Relationships>')
        z.writestr("word/document.xml",
                   f"{head}<w:document {NS}><w:body>{body}{sections or section()}</w:body></w:document>")
        for name, data in parts.items():
            z.writestr(name, data)
    return path


def change_parts(path: Path, change: Callable[[str, str], str], to: Optional[Path] = None,
                 add: Optional[dict] = None, rename: Callable[[str], str] = str) -> Path:
    """Rewrite a document's XML parts, one call of change(name, xml) each. Names and further parts can change too."""
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(to or path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            if name.endswith((".xml", ".rels")):
                data = change(name, data.decode("utf-8")).encode("utf-8")
            z.writestr(rename(name), data)
        for name, data in (add or {}).items():
            z.writestr(name, data)
    return to or path


def as_odt(libreoffice, profile: Path, out: Path, documents: List[Path]) -> List[Path]:
    """The same documents saved as .odt by LibreOffice, tracked changes and their setting included."""
    subprocess.run(
        [str(libreoffice.location()), f"-env:UserInstallation={profile.resolve().as_uri()}", "--headless",
         "--convert-to", "odt", "--outdir", str(out), *map(str, documents)],
        check=True, capture_output=True, timeout=180,
    )
    made = [out / (d.stem + ".odt") for d in documents]
    assert all(m.is_file() for m in made), "LibreOffice didn't save every document as .odt"
    return made


def colours(pdf: Path, page: int = 0) -> List[str]:
    """The fill and line colours on a page (the first one by default) that aren't black, white or grey."""
    from pypdf import PdfReader

    data = PdfReader(str(pdf)).pages[page].get_contents().get_data().decode("latin-1")
    found = {m for m in re.findall(r"([\d.]+ [\d.]+ [\d.]+) (?:rg|RG)", data) if len(set(m.split())) > 1}
    return sorted(found)


def bars(pdf: Path, page: int = 0) -> int:
    """How many lines of a page (the first one by default) have LibreOffice's bar in the margin: a thin upright line."""
    from pypdf import PdfReader

    data = PdfReader(str(pdf)).pages[page].get_contents().get_data().decode("latin-1")
    return len(re.findall(r"^([\d.]+) [\d.]+ m \1 [\d.]+ l S$", data, re.M))


def as_pdfs(libreoffice, profile: Path, out: Path, documents: List[Path]) -> Dict[Path, Path]:
    """Convert many documents in one go. They need different names, and an .odt gets its own folder."""
    made = {}
    for suffix in sorted({d.suffix for d in documents}):
        batch = [d for d in documents if d.suffix == suffix]
        folder = out / suffix.strip(".")
        subprocess.run(
            [str(libreoffice.location()), f"-env:UserInstallation={profile.resolve().as_uri()}", "--headless",
             "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(folder), *map(str, batch)],
            check=True, capture_output=True, timeout=300,
        )
        made.update({d: folder / (d.stem + ".pdf") for d in batch})
    assert all(p.is_file() for p in made.values()), "LibreOffice didn't convert every document"
    return made


def checked(document: Path, pdf: Path):
    """docpdf's verdict on a document and a PDF made from it."""
    from docpdf.cli import Result, _check_content

    result = Result(source=str(document))
    _check_content(result, document, pdf)
    return result
