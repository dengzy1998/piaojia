from datetime import date
from decimal import Decimal

from piaojia import extract_from_text
from fixtures import text_digital_vat, text_missing_fields, text_traditional_vat


def parse(text):
    return extract_from_text(text, source_format="txt", source_path="sample.txt")


def test_traditional_type_and_raw_title():
    inv = parse(text_traditional_vat())
    assert inv.invoice_type == "增值税专用发票"
    assert inv.invoice_type_raw == "增值税专用发票"


def test_traditional_identifiers():
    inv = parse(text_traditional_vat())
    assert inv.code == "1100203130"
    assert inv.number == "12345678"
    assert inv.issue_date == date(2026, 10, 15)


def test_traditional_check_code_and_machine_number():
    inv = parse(text_traditional_vat())
    assert inv.check_code == "01234567890123456789"
    assert inv.machine_no == "661234567890"


def test_traditional_buyer_fields():
    inv = parse(text_traditional_vat())
    assert inv.buyer_name == "蚌埠市示例科技有限公司"
    assert inv.buyer_tax_id == "91340300MA2XXXXX1A"


def test_traditional_seller_fields():
    inv = parse(text_traditional_vat())
    assert inv.seller_name == "合肥市样例商贸有限公司"
    assert inv.seller_tax_id == "91340100MA2YYYYY2B"


def test_traditional_amounts_are_decimals():
    inv = parse(text_traditional_vat())
    assert inv.amount_excl_tax == Decimal("1000.00")
    assert inv.tax_amount == Decimal("130.00")
    assert inv.total_incl_tax == Decimal("1130.00")


def test_traditional_uppercase_amount():
    assert parse(text_traditional_vat()).total_in_words == "壹仟壹佰叁拾元整"


def test_traditional_people_fields():
    inv = parse(text_traditional_vat())
    assert (inv.drawer, inv.payee, inv.reviewer) == ("张三", "李四", "王五")


def test_source_metadata_is_preserved():
    inv = parse(text_traditional_vat())
    assert inv.source_format == "txt"
    assert inv.source_path == "sample.txt"


def test_digital_invoice_type_and_digital_number():
    inv = parse(text_digital_vat())
    assert inv.invoice_type == "电子发票（增值税专用发票）"
    assert inv.invoice_type_raw == "电子发票（增值税专用发票）"
    assert inv.is_digital
    assert inv.number == "26312000000012345678"


def test_digital_has_no_code():
    assert parse(text_digital_vat()).code is None


def test_digital_date_and_parties():
    inv = parse(text_digital_vat())
    assert inv.issue_date == date(2026, 11, 2)
    assert inv.buyer_name == "深圳市云帆网络有限公司"
    assert inv.buyer_tax_id == "91440300MA5XXXXX3C"
    assert inv.seller_name == "北京市星野餐饮有限公司"
    assert inv.seller_tax_id == "91110108MA0YYYYY4D"


def test_digital_amounts_and_words():
    inv = parse(text_digital_vat())
    assert inv.amount_excl_tax == Decimal("200.00")
    assert inv.tax_amount == Decimal("12.00")
    assert inv.total_incl_tax == Decimal("212.00")
    assert inv.total_in_words == "贰佰壹拾贰元整"


def test_missing_fields_warning_lists_both_fields():
    inv = parse(text_missing_fields())
    assert inv.number == "87654321"
    assert len(inv.issues) == 1
    assert inv.issues[0].code == "TEXT_PARTIAL"
    assert "开票日期" in inv.issues[0].message
    assert "价税合计" in inv.issues[0].message


def test_empty_text_returns_partial_invoice():
    inv = parse("")
    assert inv.number == ""
    assert inv.issues and inv.issues[0].code == "TEXT_PARTIAL"
    assert all(label in inv.issues[0].message for label in ("发票号码", "开票日期", "价税合计"))


def test_full_width_digits_letters_colons_and_parentheses():
    ascii_chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz:()"
    fullwidth_chars = "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ：（）"
    text = text_traditional_vat().translate(str.maketrans(ascii_chars, fullwidth_chars))
    inv = parse(text)
    assert inv.code == "1100203130"
    assert inv.number == "12345678"
    assert inv.buyer_tax_id == "91340300MA2XXXXX1A"
    assert inv.total_incl_tax == Decimal("1130.00")


def test_yen_sign_variant_parses_amounts():
    inv = parse(text_traditional_vat().replace("¥", "￥"))
    assert inv.amount_excl_tax == Decimal("1000.00")
    assert inv.tax_amount == Decimal("130.00")
    assert inv.total_incl_tax == Decimal("1130.00")


def test_name_and_tax_fallback_without_party_labels():
    inv = parse("发票号码：12345678 名称：甲公司 纳税人识别号：91340000ABCDEF1234 名称：乙公司 纳税人识别号：91340000ABCDEF5678")
    assert inv.buyer_name == "甲公司"
    assert inv.seller_name == "乙公司"
    assert inv.buyer_tax_id == "91340000ABCDEF1234"
    assert inv.seller_tax_id == "91340000ABCDEF5678"


def test_optional_colons_and_spaces_are_supported():
    inv = parse("增值税普通发票 发票号码  :  12345678 开票日期 : 2026年 1月 2日 价税合计(大写)壹元整(小写)￥1.00 合计 ￥0.90 ￥0.10")
    assert inv.number == "12345678"
    assert inv.issue_date == date(2026, 1, 2)
    assert inv.total_incl_tax == Decimal("1.00")
    assert inv.amount_excl_tax == Decimal("0.90")
    assert inv.tax_amount == Decimal("0.10")


def test_electronic_ordinary_alias_is_detected():
    inv = parse("增值税电子普通发票 发票号码：12345678")
    assert inv.invoice_type == "电子发票（增值税普通发票）"
    assert inv.invoice_type_raw == "增值税电子普通发票"


def test_special_type_precedes_generic_type():
    inv = parse("电子发票（增值税专用发票） 增值税专用发票 发票号码：12345678")
    assert inv.invoice_type == "电子发票（增值税专用发票）"


def test_toll_type_detection():
    inv = parse("通行费发票 发票号码：12345678")
    assert inv.invoice_type == "通行费发票"
    assert inv.invoice_type_raw == "通行费发票"


def test_invalid_check_code_length_is_ignored():
    inv = parse("发票号码：12345678 校验码：1234")
    assert inv.check_code is None


def test_malformed_date_does_not_raise():
    inv = parse("发票号码：12345678 开票日期：2026年2月31日")
    assert inv.issue_date is None


def test_total_zero_is_not_marked_missing():
    inv = parse("发票号码：12345678 开票日期：2026年1月1日 价税合计(大写)零元整(小写)¥0.00")
    assert inv.total_incl_tax == Decimal("0.00")
    assert not inv.issues
