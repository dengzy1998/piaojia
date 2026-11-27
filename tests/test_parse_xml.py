from datetime import date
from decimal import Decimal
import pytest

from fixtures import xml_digital_invoice, xml_minimal_invoice
from piaojia.errors import PiaojiaError
from piaojia.parse_xml import parse_xml_bytes
from piaojia.validate import validate_invoice


def parse(data=None):
    return parse_xml_bytes(data if data is not None else xml_digital_invoice(), source_path="invoice.xml")


def test_header_fields_and_source_metadata():
    inv = parse()
    assert inv.number == "26312000000012345678"
    assert inv.issue_date == date(2026, 11, 2)
    assert (inv.buyer_name, inv.buyer_tax_id) == ("深圳市云帆网络有限公司", "91440300MA5XXXXX3C")
    assert (inv.seller_name, inv.seller_tax_id) == ("北京市星野餐饮有限公司", "91110108MA0YYYYY4D")
    assert inv.amount_excl_tax == Decimal("200.00")
    assert inv.tax_amount == Decimal("12.00")
    assert inv.total_incl_tax == Decimal("212.00")
    assert inv.total_in_words == "贰佰壹拾贰元整"
    assert inv.drawer == "赵六"
    assert inv.source_format == "xml"
    assert inv.source_path == "invoice.xml"


def test_electronic_type_and_digital_flag():
    inv = parse()
    assert "专用发票" in inv.invoice_type
    assert inv.is_digital
    assert inv.invoice_type_raw == "电子发票（增值税专用发票）"


def test_two_items_parse_names_amounts_and_rates():
    items = parse().items
    assert len(items) == 2
    assert [item.name for item in items] == ["*餐饮服务*餐费", "*餐饮服务*餐位费"]
    assert [item.amount for item in items] == [Decimal("150.00"), Decimal("50.00")]
    assert [item.tax_amount for item in items] == [Decimal("9.00"), Decimal("3.00")]
    assert [item.tax_rate for item in items] == [Decimal("0.06"), Decimal("0.06")]
    assert [item.quantity for item in items] == [Decimal("1"), Decimal("1")]
    assert [item.unit_price for item in items] == [Decimal("150.00"), Decimal("50.00")]


def test_validation_has_no_amount_or_words_mismatch():
    inv = validate_invoice(parse())
    codes = {issue.code for issue in inv.issues}
    assert "AMOUNT_MISMATCH" not in codes
    assert "WORDS_MISMATCH" not in codes


def test_minimal_legacy_tags_parse_without_error():
    inv = parse(xml_minimal_invoice())
    assert inv.number == "87654321"
    assert inv.total_incl_tax == Decimal("10.00")
    assert inv.issue_date is None
    assert inv.buyer_name is None
    assert inv.seller_name is None
    assert inv.amount_excl_tax is None
    assert inv.items == []


def test_garbage_bytes_raise_invoice_error():
    with pytest.raises(PiaojiaError, match="不是有效的 XML 文件"):
        parse(b"this is not XML <")


def test_utf8_bom_is_accepted():
    inv = parse(xml_digital_invoice().decode("utf-8").encode("utf-8-sig"))
    assert inv.number == "26312000000012345678"


def test_compact_numeric_date_is_parsed():
    data = xml_digital_invoice().replace(b"2026-11-02", b"20261102")
    assert parse(data).issue_date == date(2026, 11, 2)


def test_datetime_date_is_parsed():
    data = xml_digital_invoice().replace(b"2026-11-02", b"2026-11-02 10:30:00")
    assert parse(data).issue_date == date(2026, 11, 2)


def test_chinese_date_is_parsed():
    data = xml_digital_invoice().replace(b"2026-11-02", "2026年11月2日".encode())
    assert parse(data).issue_date == date(2026, 11, 2)


def test_namespaces_and_underscores_are_normalized():
    data = b"""<n:Invoice xmlns:n='urn:test'><n:Invoice_Number>12345678</n:Invoice_Number>
    <n:Issue_Date>2026-11-02</n:Issue_Date></n:Invoice>"""
    inv = parse(data)
    assert inv.number == "12345678"
    assert inv.issue_date == date(2026, 11, 2)


def test_gb18030_xml_is_decoded():
    data = "<Invoice><Title>增值税专用发票</Title><InvoiceNumber>12345678</InvoiceNumber></Invoice>".encode("gb18030")
    inv = parse(data)
    assert inv.invoice_type == "增值税专用发票"
    assert inv.number == "12345678"


def test_first_nonempty_normalized_header_text_wins():
    data = b"<Invoice><EInvoiceNumber> </EInvoiceNumber><InvoiceNumber>12345678</InvoiceNumber><InvoiceNumber>87654321</InvoiceNumber></Invoice>"
    assert parse(data).number == "12345678"


def test_money_commas_and_spaces_are_removed():
    data = b"<Invoice><TotalTaxIncludedAmount> 1, 234.50 </TotalTaxIncludedAmount></Invoice>"
    assert parse(data).total_incl_tax == Decimal("1234.50")


def test_invalid_money_becomes_none():
    data = b"<Invoice><TotalTaxIncludedAmount>not money</TotalTaxIncludedAmount></Invoice>"
    assert parse(data).total_incl_tax is None


def test_item_spec_and_unit_fields_are_parsed():
    data = b"""<Invoice><ItemInformation><GoodsName>Service</GoodsName><Specification>Large</Specification>
    <Unit>hour</Unit><Count>2</Count><UnitPrice>5.00</UnitPrice><Amount>10.00</Amount>
    <Rate>0.13</Rate><TaxAmount>1.30</TaxAmount></ItemInformation></Invoice>"""
    item, = parse(data).items
    assert (item.name, item.spec, item.unit) == ("Service", "Large", "hour")
    assert (item.quantity, item.unit_price, item.amount) == (Decimal("2"), Decimal("5.00"), Decimal("10.00"))
    assert (item.tax_rate, item.tax_amount) == (Decimal("0.13"), Decimal("1.30"))


def test_duplicate_item_containers_are_deduplicated():
    data = b"""<Invoice><Item><ItemName>Meal</ItemName><Quantity>1</Quantity><Amount>4.00</Amount></Item>
    <Item><ItemName>Meal</ItemName><Quantity>1</Quantity><Amount>4.00</Amount></Item></Invoice>"""
    assert len(parse(data).items) == 1


def test_invoice_type_from_digital_wording():
    data = "<Invoice><Title>全电发票增值税普通发票</Title></Invoice>".encode("utf-8")
    inv = parse(data)
    assert inv.invoice_type == "数电票（增值税普通发票）"
    assert inv.invoice_type_raw == "全电发票增值税普通发票"


def test_vehicle_type_fallback():
    inv = parse("<Invoice><Title>机动车票据</Title></Invoice>".encode("utf-8"))
    assert inv.invoice_type == "机动车销售统一发票"


def test_malformed_xml_raises_invoice_error():
    with pytest.raises(PiaojiaError):
        parse(b"<Invoice>")
