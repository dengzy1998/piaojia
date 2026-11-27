from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from fixtures import ofd_invoice, ofd_with_attachment, xml_digital_invoice
from piaojia.errors import PiaojiaError
from piaojia.parse_ofd import parse_ofd_bytes
from piaojia.parse_xml import parse_xml_bytes


def archive_bytes(entries):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def parse(data=None):
    return parse_ofd_bytes(ofd_invoice() if data is None else data, source_path="invoice.ofd")


def test_text_number():
    assert parse().number == "26312000000012345678"


def test_text_date():
    assert parse().issue_date == date(2026, 11, 2)


def test_text_buyer():
    invoice = parse()
    assert (invoice.buyer_name, invoice.buyer_tax_id) == ("深圳市云帆网络有限公司", "91440300MA5XXXXX3C")


def test_text_seller():
    invoice = parse()
    assert (invoice.seller_name, invoice.seller_tax_id) == ("北京市星野餐饮有限公司", "91110108MA0YYYYY4D")


def test_text_amounts():
    invoice = parse()
    assert (invoice.amount_excl_tax, invoice.tax_amount, invoice.total_incl_tax) == (
        Decimal("200"), Decimal("12"), Decimal("212"))
    assert invoice.total_in_words == "贰佰壹拾贰元整"


def test_source_metadata():
    invoice = parse()
    assert (invoice.source_format, invoice.source_path) == ("ofd", "invoice.ofd")


def test_attachment_preserves_structured_items():
    invoice = parse(ofd_with_attachment())
    xml = parse_xml_bytes(xml_digital_invoice(), source_path="invoice.xml")
    assert invoice.number == xml.number
    assert len(invoice.items) == 2
    assert (invoice.source_format, invoice.source_path) == ("ofd", "invoice.ofd")


def test_invalid_zip():
    with pytest.raises(PiaojiaError, match=r"不是有效的 OFD 文件（zip 结构损坏）"):
        parse(b"not a zip")


def test_empty_zip_has_no_text_warning():
    invoice = parse(archive_bytes({}))
    assert invoice.number == ""
    assert invoice.source_format == "ofd"
    assert invoice.source_path == "invoice.ofd"
    assert [(issue.severity, issue.code) for issue in invoice.issues] == [("warning", "OFD_NO_TEXT")]


def test_empty_page_has_no_text_warning():
    invoice = parse(archive_bytes({"Content.xml": "<Page/>"}))
    assert invoice.issues[0].code == "OFD_NO_TEXT"


def test_failed_and_numberless_attachments_fall_back_to_text():
    output = BytesIO(ofd_invoice())
    with ZipFile(output, "a") as archive:
        archive.writestr("Attach/broken.XML", b"<broken")
        archive.writestr("Attach/empty.xml", b"<Invoice/>")
    assert parse(output.getvalue()).number == "26312000000012345678"


def test_uppercase_attachment_extension():
    invoice = parse(archive_bytes({"ATTACH/invoice.XML": xml_digital_invoice()}))
    assert len(invoice.items) == 2


def test_manifest_attachment_relative_path():
    invoice = parse(archive_bytes({
        "Doc_0/Attachments.xml": '<Attachments><Attachment><FileLoc>Data/invoice.xml</FileLoc></Attachment></Attachments>',
        "Doc_0/Data/invoice.xml": xml_digital_invoice(),
    }))
    assert len(invoice.items) == 2


def test_unlisted_xml_is_not_used_as_attachment():
    invoice = parse(archive_bytes({"Data/invoice.xml": xml_digital_invoice()}))
    assert invoice.number == ""
    assert invoice.issues[0].code == "OFD_NO_TEXT"


def test_missing_docroot_uses_sorted_content_files():
    invoice = parse(archive_bytes({
        "OFD.xml": "<OFD/>",
        "Z/Content.xml": '<Page><TextCode>开票日期：2026年11月2日</TextCode></Page>',
        "A/Content.xml": '<Page><TextCode>发票号码：26312000000012345678</TextCode></Page>',
    }))
    assert invoice.number == "26312000000012345678"
    assert invoice.issue_date == date(2026, 11, 2)


def test_missing_pages_uses_content_fallback():
    invoice = parse(archive_bytes({
        "OFD.xml": "<OFD><DocRoot>Doc/Document.xml</DocRoot></OFD>",
        "Doc/Document.xml": "<Document/>",
        "Doc/Content.xml": '<Page><TextCode>发票号码：26312000000012345678</TextCode></Page>',
    }))
    assert invoice.number == "26312000000012345678"


def test_text_coordinates_override_boundary_and_sort_runs():
    data = archive_bytes({"Content.xml": '''<Page>
      <TextObject Boundary="0 0 500 10"><TextCode X="100" Y="10">26312000000012345678</TextCode></TextObject>
      <TextObject Boundary="0 100 500 10"><TextCode X="0" Y="10">发票号码：</TextCode></TextObject>
      </Page>'''})
    assert parse(data).number == "26312000000012345678"


def test_page_order_and_line_tolerance(monkeypatch):
    import piaojia.parse_ofd as module
    captured = {}

    def extract(text, **kwargs):
        captured["text"] = text
        from piaojia.model import Invoice
        return Invoice(**kwargs)

    monkeypatch.setattr(module, "extract_from_text", extract)
    parse(archive_bytes({
        "OFD.xml": "<OFD><DocRoot>D/Document.xml</DocRoot></OFD>",
        "D/Document.xml": '<Document><Page BaseLoc="Z.xml"/><Page BaseLoc="A.xml"/></Document>',
        "D/Z.xml": '<Page><TextCode X="10" Y="11.4">B</TextCode><TextCode X="0" Y="10">A</TextCode><TextCode X="0" Y="12.1">C</TextCode></Page>',
        "D/A.xml": '<Page><TextCode X="0" Y="10">D</TextCode></Page>',
    }))
    assert captured["text"] == "AB\nC\nD"
