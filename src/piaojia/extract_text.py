"""Extract invoice header fields and totals from plain text."""

from datetime import date
from decimal import Decimal
import re
import unicodedata

from .model import Invoice, Issue

_FULLWIDTH = str.maketrans({
    chr(ord(char) + 0xFEE0): char
    for char in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz:()"
})
_MONEY = r"([\d,]+\.\d{2})(?!\d)"
_NAME = r"名称\s*:?\s*(\S+)"
_TAX_ID = r"纳税人识别号\s*:?\s*([0-9A-Za-z]{15,18})(?![0-9A-Za-z])"


def _first(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text)
    return match.group(1) if match else None


def _clean_name(name: str | None) -> str | None:
    if name:
        while name and unicodedata.category(name[-1]).startswith("P"):
            name = name[:-1]
    return name or None


def _detect_type(text: str, invoice: Invoice) -> None:
    compact = re.sub(r"\s+", "", text)
    for title, invoice_type in (
        ("机动车销售统一发票", "机动车销售统一发票"),
        ("二手车销售统一发票", "二手车销售统一发票"),
        ("电子发票(增值税专用发票)", "电子发票（增值税专用发票）"),
        ("增值税专用发票", "增值税专用发票"),
        ("电子发票(增值税普通发票)", "电子发票（增值税普通发票）"),
        ("增值税电子普通发票", "电子发票（增值税普通发票）"),
        ("增值税普通发票", "增值税普通发票"),
    ):
        if title in compact:
            invoice.invoice_type = invoice_type
            invoice.invoice_type_raw = title.replace("(", "（").replace(")", "）")
            return
    # Require an invoice title around 通行费, rather than a fee in an item row.
    title = re.search(r"通行费[^:：\d]{0,20}?发票", compact)
    if title:
        invoice.invoice_type = "通行费发票"
        invoice.invoice_type_raw = title.group()


def extract_from_text(text: str, *, source_format: str, source_path: str) -> Invoice:
    """Extract available fields, reporting incomplete core fields as a warning."""
    working = text.translate(_FULLWIDTH)
    invoice = Invoice(source_format=source_format, source_path=source_path)
    _detect_type(working, invoice)
    for field, pattern in (
        ("code", r"发票代码\s*:?\s*(\d{12}|\d{10})(?!\d)"),
        ("number", r"发票号码\s*:?\s*(\d{20}|\d{8})(?!\d)"),
        ("machine_no", r"机器编号\s*:?\s*(\d{12})(?!\d)"),
    ):
        value = _first(pattern, working)
        if value is not None:
            setattr(invoice, field, value)
    issued = re.search(r"开票日期\s*:?\s*(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", working)
    if issued:
        try:
            invoice.issue_date = date(*(int(value) for value in issued.groups()))
        except ValueError:
            pass
    check_code = _first(r"校验码\s*:?\s*([\d ]{20,30})(?![\d ])", working)
    if check_code:
        check_code = check_code.replace(" ", "")
        if len(check_code) == 20 and check_code.isdigit():
            invoice.check_code = check_code
    for field, label in (("drawer", "开票人"), ("payee", "收款人"), ("reviewer", "复核")):
        value = _first(rf"{label}\s*:?\s*((?:(?!开票人|收款人|复核)\S)+)", working)
        if value:
            setattr(invoice, field, value)

    buyer_index, seller_index = working.find("购买方"), working.find("销售方")
    all_names = re.findall(_NAME, working)
    all_tax_ids = re.findall(_TAX_ID, working)
    for position, (party, start) in enumerate((("buyer", buyer_index), ("seller", seller_index))):
        if start >= 0:
            end = seller_index if party == "buyer" and seller_index > start else start + 300
            segment = working[start:end]
            name, tax_id = _first(_NAME, segment), _first(_TAX_ID, segment)
        else:
            name = all_names[position] if len(all_names) > position else None
            tax_id = all_tax_ids[position] if len(all_tax_ids) > position else None
        setattr(invoice, f"{party}_name", _clean_name(name))
        setattr(invoice, f"{party}_tax_id", tax_id)

    total = re.search(
        r"价税合计\s*:?\s*\(\s*大写\s*\)\s*"
        r"([零壹贰叁肆伍陆柒捌玖拾佰仟万亿圆元角分整正]+)\s*"
        r"\(\s*小写\s*\)\s*[¥￥]?\s*" + _MONEY,
        working,
    )
    if total:
        invoice.total_in_words = total.group(1)
        invoice.total_incl_tax = Decimal(total.group(2).replace(",", ""))
    subtotal = re.search(r"(?<!价税)合计\s*:?\s*[¥￥]\s*" + _MONEY + r"\s*[¥￥]\s*" + _MONEY, working)
    if subtotal:
        invoice.amount_excl_tax = Decimal(subtotal.group(1).replace(",", ""))
        invoice.tax_amount = Decimal(subtotal.group(2).replace(",", ""))
    missing = [label for field, label in (
        ("number", "发票号码"), ("issue_date", "开票日期"), ("total_incl_tax", "价税合计")
    ) if getattr(invoice, field) is None or getattr(invoice, field) == ""]
    if missing:
        invoice.issues.append(Issue("warning", "TEXT_PARTIAL", "文本提取不完整，缺少：" + "、".join(missing)))
    return invoice
