"""Read invoice data from PDF attachments or searchable text."""

from io import BytesIO

from .errors import PiaojiaError
from .model import Invoice, Issue
from . import extract_text, parse_xml


def parse_pdf_bytes(data: bytes, *, source_path: str) -> Invoice:
    """Parse embedded invoice XML first, then searchable page text."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PiaojiaError(
            '未安装 pypdf，无法读取 PDF。请先执行：pip install "piaojia[pdf]"'
        ) from exc

    try:
        reader = PdfReader(BytesIO(data))
    except Exception as exc:
        raise PiaojiaError("不是有效的 PDF 文件") from exc

    try:
        if reader.is_encrypted and not reader.decrypt(""):
            raise PiaojiaError("PDF 已加密，无法读取")
    except PiaojiaError:
        raise
    except Exception as exc:
        raise PiaojiaError("PDF 已加密，无法读取") from exc

    try:
        attachments = reader.attachments
        for name, contents in attachments.items():
            if not name.lower().endswith(".xml"):
                continue
            if isinstance(contents, (bytes, bytearray)):
                contents = [contents]
            for content in contents:
                try:
                    invoice = parse_xml.parse_xml_bytes(bytes(content), source_path=source_path)
                except PiaojiaError:
                    continue
                if invoice.number:
                    invoice.source_format = "pdf"
                    invoice.parse_method = "embedded-xml"
                    return invoice
    except PiaojiaError:
        raise
    except Exception:
        # Attachments are optional; continue with any text available in the pages.
        pass

    try:
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise PiaojiaError("不是有效的 PDF 文件") from exc
    invoice = None
    if text.strip():
        invoice = extract_text.extract_from_text(
            text, source_format="pdf", source_path=source_path
        )
        invoice.parse_method = "text"
        if invoice.number:
            return invoice

    if invoice is None:
        invoice = Invoice(source_format="pdf", source_path=source_path)
    invoice.parse_method = "none"
    invoice.issues.append(Issue(
        "warning",
        "PDF_NO_TEXT",
        "未能从 PDF 提取到文本，可能是扫描件；可用图片方式处理或借助 OCR 工具",
    ))
    return invoice


def _parse_pdf_for_scan(data: bytes, *, source_path: str) -> Invoice:
    return parse_pdf_bytes(data, source_path=source_path)


from piaojia.scan import register_parser

register_parser(".pdf", _parse_pdf_for_scan)
