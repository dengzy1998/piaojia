"""Pure invoice checks and Chinese uppercase RMB amount parsing."""

from datetime import date
from decimal import Decimal

from .model import Invoice, Issue

_DIGITS = dict(zip("零壹贰叁肆伍陆柒捌玖", range(10)))
_SMALL_UNITS = {"拾": 10, "佰": 100, "仟": 1000}
_BIG_UNITS = {"万": 10000, "亿": 100000000}
_USCC_CHARSET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def parse_amount_in_words(text: str | None) -> Decimal | None:
    """Parse uppercase RMB digits and units, returning None for unknown text."""
    if not text or not text.strip():
        return None
    integer = 0
    section = 0
    digit = None
    fraction = Decimal(0)
    has_number = False
    for char in text.strip():
        if char in _DIGITS:
            digit = (digit or 0) * 10 + _DIGITS[char]
            has_number = True
        elif char in _SMALL_UNITS:
            section += (1 if digit is None else digit) * _SMALL_UNITS[char]
            digit = None
            has_number = True
        elif char in _BIG_UNITS:
            integer += (section + (digit or 0)) * _BIG_UNITS[char]
            section = 0
            digit = None
        elif char in "元圆":
            integer += section + (digit or 0)
            section = 0
            digit = None
        elif char in "角分":
            if digit is None:
                return None
            fraction += Decimal(digit) * Decimal("0.1" if char == "角" else "0.01")
            digit = None
        elif char not in "整正":
            return None
    if not has_number:
        return None
    return Decimal(integer + section + (digit or 0)) + fraction


def check_amount_identity(inv: Invoice) -> list[Issue]:
    """Check total arithmetic and available item amount and tax sums."""
    issues = []
    excl, tax, total = inv.amount_excl_tax, inv.tax_amount, inv.total_incl_tax
    if all(value is not None for value in (excl, tax, total)):
        if abs(excl + tax - total) > Decimal("0.01"):
            issues.append(Issue("error", "AMOUNT_MISMATCH", "不含税金额与税额之和不等于价税合计"))
    amounts = [item.amount for item in inv.items if item.amount is not None]
    if amounts and excl is not None and abs(sum(amounts, Decimal(0)) - excl) > Decimal("0.02"):
        issues.append(Issue("warning", "ITEM_SUM_MISMATCH", "明细金额之和与不含税金额不一致"))
    taxes = [item.tax_amount for item in inv.items if item.tax_amount is not None]
    if taxes and tax is not None and abs(sum(taxes, Decimal(0)) - tax) > Decimal("0.02"):
        issues.append(Issue("warning", "ITEM_TAX_MISMATCH", "明细税额之和与税额不一致"))
    return issues


def check_words_match(inv: Invoice) -> list[Issue]:
    """Compare uppercase RMB text with the numeric inclusive total."""
    if not inv.total_in_words or inv.total_incl_tax is None:
        return []
    amount = parse_amount_in_words(inv.total_in_words)
    if amount is None:
        return [Issue("warning", "WORDS_UNPARSED", "无法解析大写金额")]
    if abs(amount - inv.total_incl_tax) > Decimal("0.005"):
        return [Issue("error", "WORDS_MISMATCH", "大写金额与价税合计不一致")]
    return []


def check_tax_id_value(tax_id: str | None) -> list[Issue]:
    """Validate an 18-character USCC or the legacy 15-character format."""
    if not tax_id:
        return []
    if len(tax_id) == 18:
        if any(char not in _USCC_CHARSET for char in tax_id):
            return [Issue("error", "TAXID_CHARSET", "税号包含非法字符")]
        checksum = sum(_USCC_CHARSET.index(char) * weight
                       for char, weight in zip(tax_id[:17], _USCC_WEIGHTS))
        expected = _USCC_CHARSET[(31 - checksum % 31) % 31]
        if tax_id[-1] != expected:
            return [Issue("error", "TAXID_CHECKSUM", "税号校验位不正确")]
        return []
    if len(tax_id) == 15 and tax_id.isascii() and tax_id.isalnum():
        return []
    return [Issue("warning", "TAXID_FORMAT", "税号格式不正确")]


def check_number_format(inv: Invoice) -> list[Issue]:
    """Check invoice identifiers and dates for suspicious values."""
    issues = []
    if inv.number and (len(inv.number) not in (8, 20) or not inv.number.isdigit()):
        issues.append(Issue("warning", "NUMBER_FORMAT", "发票号码应为8位或20位数字"))
    if inv.code and (len(inv.code) not in (10, 12) or not inv.code.isdigit()):
        issues.append(Issue("warning", "CODE_FORMAT", "发票代码应为10位或12位数字"))
    if inv.issue_date is not None:
        if inv.issue_date > date.today():
            issues.append(Issue("warning", "DATE_FUTURE", "开票日期晚于今天"))
        if inv.issue_date < date(2015, 1, 1):
            issues.append(Issue("warning", "DATE_OLD", "开票日期早于2015年"))
    return issues


def validate_invoice(inv: Invoice) -> Invoice:
    """Append validation issues once per (code, message), returning the invoice."""
    issues = check_amount_identity(inv) + check_words_match(inv) + check_number_format(inv)
    for prefix, tax_id in (("购买方", inv.buyer_tax_id), ("销售方", inv.seller_tax_id)):
        for issue in check_tax_id_value(tax_id):
            issues.append(Issue(issue.severity, issue.code, prefix + issue.message))
    seen = {(issue.code, issue.message) for issue in inv.issues}
    for issue in issues:
        key = (issue.code, issue.message)
        if key not in seen:
            inv.issues.append(issue)
            seen.add(key)
    return inv
