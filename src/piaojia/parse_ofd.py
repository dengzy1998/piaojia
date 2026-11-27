"""Read structured attachments or positioned text from OFD containers."""

from io import BytesIO
import posixpath
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .errors import PiaojiaError
from .extract_text import extract_from_text
from .model import Invoice, Issue
from .parse_xml import parse_xml_bytes


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _relative(base: str, path: str) -> str:
    return posixpath.normpath(posixpath.join(base, path.strip()))


def _attachments(archive: ZipFile) -> list[str]:
    names = archive.namelist()
    listed = set()
    for name in names:
        if posixpath.basename(name).lower() != "attachments.xml":
            continue
        try:
            root = ET.fromstring(archive.read(name))
            for element in root.iter():
                for value in [element.text or "", *element.attrib.values()]:
                    value = value.strip()
                    if value.lower().endswith(".xml"):
                        listed.add(value)
                        listed.add(_relative(posixpath.dirname(name), value))
        except Exception:
            continue
    return [name for name in names if name.lower().endswith(".xml")
            and ("attach" in name.lower() or name in listed)]


def _pages(archive: ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("OFD.xml"))
        docroot = next((element.text.strip() for element in root.iter()
                        if _local(element.tag) == "DocRoot" and element.text and element.text.strip()), None)
        if docroot:
            document = ET.fromstring(archive.read(docroot))
            pages = [_relative(posixpath.dirname(docroot), element.attrib["BaseLoc"])
                     for element in document.iter()
                     if _local(element.tag) == "Page" and element.get("BaseLoc")]
            if pages:
                return pages
    except (KeyError, ET.ParseError):
        pass
    return sorted(name for name in archive.namelist() if name.endswith("Content.xml"))


def _text(archive: ZipFile) -> str:
    runs = []
    for page_index, name in enumerate(_pages(archive)):
        root = ET.fromstring(archive.read(name))
        parents = {child: parent for parent in root.iter() for child in parent}
        for element in root.iter():
            if _local(element.tag) != "TextCode" or not element.text:
                continue
            seq = len(runs)
            x, y = 0.0, float(seq)
            parent = parents.get(element)
            if parent is not None and _local(parent.tag) == "TextObject":
                boundary = parent.get("Boundary", "").split()
                if len(boundary) == 4:
                    x, y = float(boundary[0]), float(boundary[1])
            x = float(element.get("X", x))
            y = float(element.get("Y", y))
            runs.append((page_index, y, x, seq, element.text))
    runs.sort(key=lambda run: (run[0], round(run[1]), run[2], run[3]))
    lines = []
    first_y = 0.0
    line_page = None
    for page, y, x, seq, text in runs:
        if page != line_page or abs(y - first_y) > 2.0:
            lines.append(text)
            first_y, line_page = y, page
        else:
            lines[-1] += text
    return "\n".join(lines)


def parse_ofd_bytes(data: bytes, *, source_path: str) -> Invoice:
    """Prefer invoice XML attachments, falling back to the page text layer."""
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile as exc:
        raise PiaojiaError("不是有效的 OFD 文件（zip 结构损坏）") from exc
    with archive:
        for name in _attachments(archive):
            try:
                invoice = parse_xml_bytes(archive.read(name), source_path=source_path)
                if invoice.number:
                    invoice.source_format = "ofd"
                    return invoice
            except Exception:
                continue
        text = _text(archive)
    if not text.strip():
        return Invoice(source_format="ofd", source_path=source_path,
                       issues=[Issue("warning", "OFD_NO_TEXT", "OFD 文件中没有可提取的文本")])
    return extract_from_text(text, source_format="ofd", source_path=source_path)
