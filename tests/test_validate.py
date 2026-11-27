from datetime import date, timedelta
from decimal import Decimal

from piaojia import Invoice, InvoiceItem, Issue, parse_amount_in_words, validate_invoice
from piaojia.validate import (
    check_amount_identity,
    check_number_format,
    check_tax_id_value,
    check_words_match,
)


def test_parse_uppercase_rmb_examples():
    examples = {
        "壹佰贰拾叁元肆角伍分": "123.45",
        "贰万叁仟元整": "23000",
        "玖仟玖佰玖拾玖元玖角玖分": "9999.99",
        "壹拾万元整": "100000",
        "伍角": "0.5",
        "叁分": "0.03",
        "壹亿贰仟叁佰肆拾伍万陆仟柒佰捌拾玖元整": "123456789",
        "零元整": "0",
    }
    for words, amount in examples.items():
        assert parse_amount_in_words(words) == Decimal(amount)


def test_parse_none_empty_whitespace_and_garbage():
    for value in (None, "", "  ", "人民币", "十元", "abc", "壹元五角X", "角"):
        assert parse_amount_in_words(value) is None


def test_parse_digit_only_and_round_units():
    assert parse_amount_in_words("壹贰叁") == Decimal("123")
    assert parse_amount_in_words("壹仟贰佰叁拾肆") == Decimal("1234")
    assert parse_amount_in_words("壹圆整") == Decimal("1")


def uscc_check_char(body):
    charset = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    weights = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]
    return charset[(31 - sum(charset.index(char) * weight for char, weight in zip(body, weights)) % 31) % 31]


def make_valid_uscc(body="91350211M000100Y4"):
    body = (body + "0" * 17)[:17]
    return body + uscc_check_char(body)


def codes(issues):
    return [issue.code for issue in issues]


def test_uscc_valid_checksum_constructed_in_test():
    code = make_valid_uscc()
    assert len(code) == 18
    assert check_tax_id_value(code) == []


def test_uscc_flipped_check_character_fails_checksum():
    code = make_valid_uscc()
    flipped = code[:-1] + ("0" if code[-1] != "0" else "1")
    assert codes(check_tax_id_value(flipped)) == ["TAXID_CHECKSUM"]


def test_uscc_illegal_body_character_fails_charset():
    body = "I" + "0" * 16
    assert codes(check_tax_id_value(body + "0")) == ["TAXID_CHARSET"]


def test_legacy_fifteen_character_tax_id_is_accepted():
    assert check_tax_id_value("123456789012345") == []


def test_twelve_character_tax_id_gets_format_warning():
    assert codes(check_tax_id_value("123456789012")) == ["TAXID_FORMAT"]


def test_tax_id_empty_value_is_skipped():
    assert check_tax_id_value(None) == []
    assert check_tax_id_value("") == []


def test_amount_identity_passes_exact_totals():
    inv = Invoice(amount_excl_tax=Decimal("10"), tax_amount=Decimal("1.3"), total_incl_tax=Decimal("11.3"))
    assert check_amount_identity(inv) == []


def test_amount_identity_flags_difference_over_cent():
    inv = Invoice(amount_excl_tax=Decimal("10"), tax_amount=Decimal("1"), total_incl_tax=Decimal("11.02"))
    assert codes(check_amount_identity(inv)) == ["AMOUNT_MISMATCH"]


def test_amount_identity_allows_cent_tolerance():
    inv = Invoice(amount_excl_tax=Decimal("10"), tax_amount=Decimal("1"), total_incl_tax=Decimal("11.01"))
    assert "AMOUNT_MISMATCH" not in codes(check_amount_identity(inv))


def test_amount_identity_skips_missing_totals():
    assert check_amount_identity(Invoice(amount_excl_tax=Decimal("10"))) == []


def test_item_amount_sum_matches_excl_tax():
    inv = Invoice(amount_excl_tax=Decimal("30"), items=[
        InvoiceItem("a", amount=Decimal("10")), InvoiceItem("b", amount=Decimal("20"))
    ])
    assert check_amount_identity(inv) == []


def test_item_amount_sum_mismatch_warning():
    inv = Invoice(amount_excl_tax=Decimal("30"), items=[InvoiceItem("a", amount=Decimal("29.97"))])
    assert codes(check_amount_identity(inv)) == ["ITEM_SUM_MISMATCH"]


def test_item_amount_sum_skips_none_amounts():
    inv = Invoice(amount_excl_tax=Decimal("30"), items=[InvoiceItem("a"), InvoiceItem("b", amount=Decimal("30"))])
    assert check_amount_identity(inv) == []


def test_item_tax_sum_mismatch_warning():
    inv = Invoice(tax_amount=Decimal("3"), items=[InvoiceItem("a", tax_amount=Decimal("2.97"))])
    assert codes(check_amount_identity(inv)) == ["ITEM_TAX_MISMATCH"]


def test_item_tax_sum_matches_and_skips_none():
    inv = Invoice(tax_amount=Decimal("3"), items=[InvoiceItem("a"), InvoiceItem("b", tax_amount=Decimal("3"))])
    assert check_amount_identity(inv) == []


def test_words_match():
    inv = Invoice(total_in_words="壹佰贰拾叁元肆角伍分", total_incl_tax=Decimal("123.45"))
    assert check_words_match(inv) == []


def test_words_mismatch_over_half_cent():
    inv = Invoice(total_in_words="壹元", total_incl_tax=Decimal("1.01"))
    assert codes(check_words_match(inv)) == ["WORDS_MISMATCH"]


def test_words_match_allows_half_cent():
    inv = Invoice(total_in_words="壹元", total_incl_tax=Decimal("1.005"))
    assert check_words_match(inv) == []


def test_words_unparsed_warns():
    inv = Invoice(total_in_words="无效金额", total_incl_tax=Decimal("1"))
    assert codes(check_words_match(inv)) == ["WORDS_UNPARSED"]


def test_words_check_skips_absent_word_or_total():
    assert check_words_match(Invoice(total_incl_tax=Decimal("1"))) == []
    assert check_words_match(Invoice(total_in_words="壹元")) == []


def test_number_format_accepts_eight_and_twenty_digit_numbers():
    assert check_number_format(Invoice(number="12345678")) == []
    assert check_number_format(Invoice(number="1" * 20)) == []


def test_number_format_warns_on_wrong_length_or_nondigit():
    assert codes(check_number_format(Invoice(number="1234567"))) == ["NUMBER_FORMAT"]
    assert codes(check_number_format(Invoice(number="1234567a"))) == ["NUMBER_FORMAT"]


def test_missing_number_does_not_warn():
    assert check_number_format(Invoice()) == []


def test_code_format_accepts_ten_and_twelve_digits():
    assert check_number_format(Invoice(code="1" * 10)) == []
    assert check_number_format(Invoice(code="1" * 12)) == []


def test_code_format_warns_for_bad_length_or_nondigit():
    assert codes(check_number_format(Invoice(code="123"))) == ["CODE_FORMAT"]
    assert codes(check_number_format(Invoice(code="1" * 9 + "x"))) == ["CODE_FORMAT"]


def test_missing_code_does_not_warn():
    assert check_number_format(Invoice()) == []


def test_future_date_warns():
    assert codes(check_number_format(Invoice(issue_date=date.today() + timedelta(days=1)))) == ["DATE_FUTURE"]


def test_old_date_warns_before_2015():
    assert codes(check_number_format(Invoice(issue_date=date(2014, 12, 31)))) == ["DATE_OLD"]


def test_boundary_dates_do_not_warn():
    assert check_number_format(Invoice(issue_date=date(2015, 1, 1))) == []
    assert check_number_format(Invoice(issue_date=date.today())) == []


def test_validation_deduplicates_existing_issues_by_code_and_message():
    inv = Invoice(number="bad", buyer_tax_id="123", issues=[Issue("warning", "NUMBER_FORMAT", "发票号码应为8位或20位数字")])
    assert validate_invoice(inv) is inv
    assert codes(inv.issues).count("NUMBER_FORMAT") == 1
    assert any(issue.code == "TAXID_FORMAT" and "购买方" in issue.message for issue in inv.issues)
    initial_count = len(inv.issues)
    validate_invoice(inv)
    assert len(inv.issues) == initial_count


def test_validation_tax_id_message_has_seller_prefix():
    inv = Invoice(seller_tax_id="123")
    validate_invoice(inv)
    assert any(issue.code == "TAXID_FORMAT" and "销售方" in issue.message for issue in inv.issues)


def test_validation_runs_amount_and_words_checks():
    inv = Invoice(amount_excl_tax=Decimal("10"), tax_amount=Decimal("1"), total_incl_tax=Decimal("12"), total_in_words="壹元")
    validate_invoice(inv)
    assert {"AMOUNT_MISMATCH", "WORDS_MISMATCH"}.issubset(set(codes(inv.issues)))
