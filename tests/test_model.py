from datetime import date
from decimal import Decimal

from piaojia import Invoice, InvoiceItem, Issue


def test_dedup_key_with_code():
    assert Invoice(code="123", number="456").dedup_key() == ("code", "123", "456")


def test_dedup_key_with_twenty_digit_number():
    assert Invoice(number="12345678901234567890").dedup_key() == (
        "digital",
        "12345678901234567890",
    )


def test_dedup_key_with_other_number():
    assert Invoice(number="456").dedup_key() == ("num", "456")


def test_dedup_key_without_identifiers():
    assert Invoice().dedup_key() is None


def test_is_digital_for_twenty_digit_number():
    assert Invoice(number="12345678901234567890").is_digital


def test_is_digital_for_invoice_type():
    assert Invoice(invoice_type="数电发票").is_digital


def test_is_digital_false_for_regular_invoice():
    assert not Invoice(invoice_type="增值税普通发票", number="123").is_digital


def test_to_row_has_ordered_keys_and_preserves_decimal():
    invoice = Invoice(
        issue_date=date(2026, 11, 27),
        amount_excl_tax=Decimal("10.00"),
        tax_amount=Decimal("1.30"),
        total_incl_tax=Decimal("11.30"),
    )
    row = invoice.to_row()
    assert list(row) == [
        "发票类型", "发票代码", "发票号码", "开票日期", "购买方名称", "购买方税号",
        "销售方名称", "销售方税号", "金额（不含税）", "税额", "价税合计", "大写金额",
        "校验码", "开票人", "校验结果", "重复", "来源格式", "来源文件",
    ]
    assert row["开票日期"] == "2026-11-27"
    assert row["金额（不含税）"] == Decimal("10.00")
    assert row["税额"] == Decimal("1.30")
    assert row["价税合计"] == Decimal("11.30")
    assert row["校验结果"] == "通过"


def test_issue_codes_appear_in_row():
    invoice = Invoice(issues=[Issue("error", "E001", "bad"), Issue("warning", "W002", "warn")])
    assert invoice.to_row()["校验结果"] == "E001;W002"


def test_defaults_are_sane():
    invoice = Invoice()
    assert invoice.invoice_type == "其他"
    assert invoice.number == ""
    assert invoice.items == []
    assert invoice.issues == []
    assert invoice.is_duplicate is False
    assert InvoiceItem("service").spec is None
    assert InvoiceItem("service").unit is None
