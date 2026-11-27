"""Human-readable reports and printable PDF contact sheets."""

from datetime import date
from decimal import Decimal

import pytest

from piaojia.errors import PiaojiaError
from piaojia.model import Invoice, Issue
from piaojia.printpack import merge_invoice_pdfs
from piaojia.report import DISCLAIMER, render_report_html, render_report_md


def sample_invoice(**overrides):
    values = {
        "number": "26312000000012345678",
        "issue_date": date(2026, 11, 2),
        "buyer_name": "深圳市云帆网络有限公司",
        "buyer_tax_id": "91440300MA5XXXXX3C",
        "seller_name": "北京市星野餐饮有限公司",
        "amount_excl_tax": Decimal("200.00"),
        "tax_amount": Decimal("12.00"),
        "total_incl_tax": Decimal("212.00"),
        "source_path": "invoice.xml",
    }
    values.update(overrides)
    return Invoice(**values)


def make_pdf(path, width, height, page_count=1):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=width, height=height)
    with path.open("wb") as stream:
        writer.write(stream)
    return path


def pdf_page_count(path):
    from pypdf import PdfReader

    return len(PdfReader(path).pages)


def test_markdown_report_has_totals_problems_and_disclaimer():
    invoice = sample_invoice(issues=[Issue("error", "MISSING", "缺少开票日期")])
    report = render_report_md([invoice])
    assert "212.00" in report
    assert "金额（不含税）" in report
    assert "## 问题清单" in report
    assert "26312000000012345678：缺少开票日期" in report
    assert DISCLAIMER in report


def test_markdown_report_notes_duplicate_count_and_duplicate_status():
    invoice = sample_invoice()
    duplicate = sample_invoice(number="duplicate-number", is_duplicate=True)
    report = render_report_md([invoice, duplicate])
    assert "发票张数：2（重复 1 张不计入合计）" in report
    assert "| 2 | 2026-11-02 | 北京市星野餐饮有限公司 | duplicate-number | 212.00 | 重复 |" in report
    # Duplicate totals are excluded.
    assert "| 价税合计 | 212.00 |" in report


def test_markdown_buyer_name_mismatch_is_reported():
    report = render_report_md([sample_invoice()], buyer_name="另一家公司")
    assert "抬头不符：购买方名称" in report
    assert "购买方：另一家公司" in report


def test_markdown_buyer_tax_id_mismatch_is_reported():
    report = render_report_md([sample_invoice()], buyer_tax_id="DIFFERENT-TAX-ID")
    assert "抬头不符：购买方税号" in report


def test_markdown_clean_report_shows_no_problems():
    assert "## 问题清单\n\n无" in render_report_md([sample_invoice()])


def test_markdown_optional_note_is_appended():
    assert "请检查附件。" in render_report_md([sample_invoice()], note="请检查附件。")


def test_html_report_contains_tables_and_escapes_seller_text():
    report = render_report_html([sample_invoice(seller_name="<b>危险商家</b>")])
    assert report.count("<table>") == 2
    assert "&lt;b&gt;危险商家&lt;/b&gt;" in report
    assert "<b>危险商家</b>" not in report
    assert DISCLAIMER in report


def test_html_report_escapes_title_note_and_problem_text():
    invoice = sample_invoice(issues=[Issue("error", "BAD", "<script>alert(1)</script>")])
    report = render_report_html([invoice], title="<img src=x>", note="<em>备注</em>")
    assert "&lt;img src=x&gt;" in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report
    assert "&lt;em&gt;备注&lt;/em&gt;" in report
    assert "<script>alert(1)</script>" not in report


def test_html_report_has_a4_print_css():
    report = render_report_html([])
    assert "@media print" in report
    assert "size: A4" in report


def test_merge_pdfs_one_invoice_per_page(tmp_path):
    first = make_pdf(tmp_path / "first.pdf", 200, 300)
    second = make_pdf(tmp_path / "second.pdf", 600, 400)
    output, warnings = merge_invoice_pdfs([first, second], tmp_path / "one.pdf", per_page=1)
    assert output == tmp_path / "one.pdf"
    assert warnings == []
    assert pdf_page_count(output) == 2


def test_merge_pdfs_two_invoices_per_page(tmp_path):
    first = make_pdf(tmp_path / "first.pdf", 200, 300)
    second = make_pdf(tmp_path / "second.pdf", 600, 400)
    output, warnings = merge_invoice_pdfs([first, second], tmp_path / "two.pdf", per_page=2)
    assert warnings == []
    assert pdf_page_count(output) == 1


def test_merge_pdfs_four_invoices_per_page(tmp_path):
    first = make_pdf(tmp_path / "first.pdf", 200, 300)
    second = make_pdf(tmp_path / "second.pdf", 600, 400)
    output, warnings = merge_invoice_pdfs([first, second], tmp_path / "four.pdf", per_page=4)
    assert warnings == []
    assert pdf_page_count(output) == 1


def test_merge_pdfs_warns_for_non_pdf_and_keeps_valid_input(tmp_path):
    valid = make_pdf(tmp_path / "valid.pdf", 200, 300)
    text = tmp_path / "notes.txt"
    text.write_text("not a pdf", encoding="utf-8")
    output, warnings = merge_invoice_pdfs([text, valid], tmp_path / "mixed.pdf")
    assert warnings == ["notes.txt: 不是可读的 PDF，已跳过"]
    assert pdf_page_count(output) == 1


def test_merge_pdfs_warns_for_unreadable_pdf(tmp_path):
    invalid = tmp_path / "broken.pdf"
    invalid.write_text("not a PDF", encoding="utf-8")
    valid = make_pdf(tmp_path / "valid.pdf", 200, 300)
    _, warnings = merge_invoice_pdfs([invalid, valid], tmp_path / "skip.pdf")
    assert warnings == ["broken.pdf: 不是可读的 PDF，已跳过"]


def test_merge_pdfs_without_readable_pdfs_raises(tmp_path):
    with pytest.raises(PiaojiaError, match="没有可合并的 PDF 发票"):
        merge_invoice_pdfs([], tmp_path / "empty.pdf")


def test_merge_pdfs_rejects_unsupported_page_count(tmp_path):
    with pytest.raises(ValueError, match="per_page"):
        merge_invoice_pdfs([], tmp_path / "invalid.pdf", per_page=3)
