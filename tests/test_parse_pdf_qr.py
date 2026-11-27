from datetime import date
from decimal import Decimal
from io import BytesIO
import importlib.util
from types import SimpleNamespace

import pytest

from fixtures import xml_digital_invoice
from piaojia import scan
from piaojia.errors import PiaojiaError
from piaojia.model import Invoice
from piaojia.parse_pdf import parse_pdf_bytes
from piaojia.parse_qr import parse_image_bytes, parse_qr_payload


VAT_PAYLOAD = "01,04,1100203130,12345678,1000.00,20261015,345678,XYZ"
HAS_PYPDF = importlib.util.find_spec("pypdf") is not None
HAS_IMAGE_DEPS = all(importlib.util.find_spec(name) is not None for name in ("zxingcpp", "PIL"))


def test_qr_parses_traditional_vat_fields():
    invoice = parse_qr_payload(VAT_PAYLOAD)
    assert invoice is not None
    assert (invoice.code, invoice.number) == ("1100203130", "12345678")
    assert invoice.amount_excl_tax == Decimal("1000.00")
    assert invoice.issue_date == date(2026, 10, 15)
    assert invoice.invoice_type == "增值税专用发票"
    assert invoice.check_code == "345678"
    assert "QR_PARTIAL" in {issue.code for issue in invoice.issues}


def test_qr_parses_digital_invoice_with_empty_code():
    invoice = parse_qr_payload("01,31,,26312000000012345678,200.00,20261102,123456,R")
    assert invoice is not None
    assert invoice.code is None
    assert invoice.number == "26312000000012345678"
    assert invoice.invoice_type == "电子发票（增值税专用发票）"


@pytest.mark.parametrize("payload", [
    "hello",
    "01,04,123,12345678,100.00,20260230,123456",
    "01,04,123,12345678,not-money,20261015,123456",
    "01,04,123,12345678,100.00,20261015",
    "02,04,123,12345678,100.00,20261015,123456",
    "01,04,123,1234,100.00,20261015,123456",
])
def test_invalid_qr_payloads_return_none(payload):
    assert parse_qr_payload(payload) is None


def test_qr_rejects_nonfinite_amount_and_non_digits():
    assert parse_qr_payload("01,04,123,12345678,NaN,20261015,123456") is None
    assert parse_qr_payload("01,04,123,12A45678,1.00,20261015,123456") is None


def _write_pdf(*, attachment=False, password=None):
    from pypdf import PdfWriter

    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    if attachment:
        writer.add_attachment("invoice.xml", xml_digital_invoice())
    if password:
        writer.encrypt(password)
    writer.write(output)
    return output.getvalue()


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_pdf_uses_embedded_xml_attachment_first():
    invoice = parse_pdf_bytes(_write_pdf(attachment=True), source_path="invoice.pdf")
    assert invoice.number == "26312000000012345678"
    assert invoice.source_format == "pdf"
    assert invoice.parse_method == "embedded-xml"
    assert invoice.amount_excl_tax == Decimal("200.00")


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_pdf_searchable_text_is_extracted(monkeypatch):
    import pypdf

    class Page:
        def extract_text(self):
            return "增值税专用发票\n发票号码：12345678\n开票日期：2026年10月15日"

    class Reader:
        is_encrypted = False
        attachments = {}
        pages = [Page()]

        def __init__(self, stream):
            pass

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    invoice = parse_pdf_bytes(b"valid enough for fake reader", source_path="text.pdf")
    assert invoice.number == "12345678"
    assert invoice.issue_date == date(2026, 10, 15)
    assert invoice.source_format == "pdf"
    assert invoice.parse_method == "text"


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_blank_pdf_returns_partial_or_empty_invoice_with_warning():
    invoice = parse_pdf_bytes(_write_pdf(), source_path="blank.pdf")
    assert isinstance(invoice, Invoice)
    assert invoice.source_format == "pdf"
    assert invoice.parse_method in {"none", "text"}
    assert "PDF_NO_TEXT" in {issue.code for issue in invoice.issues}


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_encrypted_pdf_without_empty_password_is_rejected():
    with pytest.raises(PiaojiaError, match="加密"):
        parse_pdf_bytes(_write_pdf(password="secret"), source_path="secret.pdf")


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_invalid_pdf_is_rejected():
    with pytest.raises(PiaojiaError, match="不是有效的 PDF 文件"):
        parse_pdf_bytes(b"not a pdf", source_path="bad.pdf")


def _png_bytes(image):
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.mark.skipif(not HAS_IMAGE_DEPS, reason="zxing-cpp or Pillow is not installed in this test interpreter")
def test_image_parser_reads_qr_payload(tmp_path, monkeypatch):
    import zxingcpp
    from PIL import Image

    image_data = None
    create = getattr(zxingcpp, "create_barcode", None)
    write = getattr(zxingcpp, "write_barcode", None)
    barcode_format = getattr(getattr(zxingcpp, "BarcodeFormat", None), "QRCode", None)
    if callable(create) and callable(write) and barcode_format is not None:
        try:
            barcode = create(barcode_format, VAT_PAYLOAD)
            rendered = write(barcode, width=320, height=320)
            if hasattr(rendered, "save"):
                image_data = _png_bytes(rendered)
            elif isinstance(rendered, bytes):
                image_data = rendered
        except Exception:
            image_data = None

    if image_data is None:
        # Some zxing-cpp builds expose QR decoding but no compatible QR writer API.
        image_data = _png_bytes(Image.new("RGB", (40, 40), "white"))
        monkeypatch.setattr(
            zxingcpp, "read_barcodes", lambda image: [SimpleNamespace(text=VAT_PAYLOAD)]
        )

    invoice = parse_image_bytes(image_data, source_path="invoice.png")
    assert invoice.number == "12345678"
    assert invoice.amount_excl_tax == Decimal("1000.00")
    assert invoice.source_format == "image"
    assert invoice.source_path == "invoice.png"


@pytest.mark.skipif(not HAS_IMAGE_DEPS, reason="zxing-cpp or Pillow is not installed in this test interpreter")
def test_blank_image_without_qr_returns_issue():
    from PIL import Image

    data = _png_bytes(Image.new("RGB", (100, 100), "white"))
    invoice = parse_image_bytes(data, source_path="blank.png")
    assert invoice.number == ""
    assert "IMAGE_NO_QR" in {issue.code for issue in invoice.issues}


@pytest.mark.skipif(not HAS_IMAGE_DEPS, reason="zxing-cpp or Pillow is not installed in this test interpreter")
def test_invalid_image_bytes_raise_piaojia_error():
    with pytest.raises(PiaojiaError, match="不是有效的图片文件"):
        parse_image_bytes(b"not an image", source_path="bad.png")


def test_scanner_registers_pdf_and_image_parsers():
    assert ".pdf" in scan.PARSER_REGISTRY
    assert ".png" in scan.PARSER_REGISTRY


@pytest.mark.skipif(not HAS_PYPDF, reason="pypdf is not installed in this test interpreter")
def test_scan_paths_parses_pdf_attachment(tmp_path):
    path = tmp_path / "invoice.pdf"
    path.write_bytes(_write_pdf(attachment=True))
    result = scan.scan_paths([tmp_path])
    assert len(result.invoices) == 1
    assert result.invoices[0].number == "26312000000012345678"
    assert result.invoices[0].parse_method == "embedded-xml"
    assert result.errors == []
