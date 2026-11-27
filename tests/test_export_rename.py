"""Ledger exports and reversible invoice-file renames."""

import builtins
import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from fixtures import xml_digital_invoice
from piaojia.errors import PiaojiaError
from piaojia.export import LEDGER_COLUMNS, summarize, write_csv, write_xlsx
from piaojia.model import Invoice, Issue
from piaojia.parse_xml import parse_xml_bytes
from piaojia.rename import apply_renames, plan_renames, sanitize, undo_renames


@pytest.fixture
def invoice():
    return parse_xml_bytes(xml_digital_invoice(), source_path="invoice.xml")


@pytest.fixture
def invoices(invoice):
    return [invoice, replace(invoice, is_duplicate=True)]


@pytest.fixture
def source_invoice(tmp_path, invoice):
    source = tmp_path / "original.XML"
    source.write_bytes(xml_digital_invoice())
    return replace(invoice, source_path=str(source))


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def workbook(path):
    from openpyxl import load_workbook
    return load_workbook(path)


def test_ledger_columns_match_model(invoice):
    assert LEDGER_COLUMNS == ["序号", *invoice.to_row()]


def test_summary_counts_and_sums(invoices):
    result = summarize(invoices)
    assert (result.total_count, result.duplicate_count, result.issue_error_count) == (2, 1, 0)
    assert (result.sum_excl, result.sum_tax, result.sum_total) == (Decimal("200"), Decimal("12"), Decimal("212"))
    assert all(isinstance(value, Decimal) for value in (result.sum_excl, result.sum_tax, result.sum_total))


def test_summary_counts_invoices_with_errors_once(invoice):
    bad = replace(invoice, issues=[Issue("error", "A", "a"), Issue("error", "B", "b")])
    warn = replace(invoice, issues=[Issue("warning", "C", "c")])
    assert summarize([bad, replace(bad, is_duplicate=True), warn]).issue_error_count == 2


def test_summary_groups_exclude_duplicates(invoices):
    result = summarize(iter(invoices))
    assert result.by_type == {invoices[0].invoice_type: 1}
    assert result.by_month == {"2026-11": {"count": 1, "total": Decimal("212")}}
    assert result.by_seller == [("北京市星野餐饮有限公司", 1, Decimal("212"))]


def test_summary_missing_values_and_sorting(invoice):
    extra = replace(invoice, seller_name="大额销方", total_incl_tax=Decimal("1000"), issue_date=date(2026, 10, 1))
    result = summarize([invoice, extra, Invoice(), replace(invoice, total_incl_tax=None)])
    assert result.total_count == 4
    assert result.sum_total == Decimal("1212")
    assert list(result.by_month) == ["2026-10", "2026-11"]
    assert result.by_month["2026-11"] == {"count": 2, "total": Decimal("212")}
    assert result.by_seller == [("大额销方", 1, Decimal("1000")), (invoice.seller_name, 2, Decimal("212"))]


def test_summary_empty():
    result = summarize([])
    assert result.total_count == result.duplicate_count == result.issue_error_count == 0
    assert result.sum_total == result.sum_excl == result.sum_tax == Decimal("0")
    assert result.by_type == result.by_month == {}
    assert result.by_seller == []


def test_csv_bom_headers_money_and_totals(tmp_path, invoices):
    path = tmp_path / "ledger.csv"
    assert write_csv(iter(invoices), path) == path
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    rows = csv_rows(path)
    assert list(rows[0]) == LEDGER_COLUMNS
    assert len(rows) == 2
    assert rows[0]["序号"] == "1"
    assert rows[0]["金额（不含税）"] == "200.00"
    assert rows[0]["税额"] == "12.00"
    assert rows[-1]["序号"] == "合计"
    assert rows[-1]["价税合计"] == "212.00"
    assert rows[-1]["销售方名称"] == ""


def test_csv_include_duplicates_keeps_totals(tmp_path, invoices):
    rows = csv_rows(write_csv(invoices, tmp_path / "ledger.csv", include_duplicates=True))
    assert [row["序号"] for row in rows] == ["1", "2", "合计"]
    assert rows[1]["重复"] == "是"
    assert rows[-1]["价税合计"] == "212.00"


def test_csv_numbering_after_excluded_duplicate(tmp_path, invoices):
    rows = csv_rows(write_csv([invoices[1], invoices[0], invoices[0]], tmp_path / "ledger.csv"))
    assert [row["序号"] for row in rows] == ["1", "2", "合计"]


def test_csv_empty_and_none(tmp_path):
    rows = csv_rows(write_csv([], tmp_path / "empty.csv"))
    assert len(rows) == 1
    assert rows[0]["价税合计"] == "0.00"
    rows = csv_rows(write_csv([Invoice()], tmp_path / "none.csv"))
    assert rows[0]["金额（不含税）"] == ""


def test_xlsx_preserves_identifiers_and_money(tmp_path, invoices):
    invoices[0].code = "001234"
    path = tmp_path / "ledger.xlsx"
    assert write_xlsx(iter(invoices), path) == path
    book = workbook(path)
    try:
        sheet = book["发票台账"]
        columns = {cell.value: cell.column for cell in sheet[1]}
        number = sheet.cell(2, columns["发票号码"])
        assert number.value == "26312000000012345678"
        assert number.data_type == "s"
        for name in ("发票代码", "发票号码", "购买方税号", "销售方税号"):
            cell = sheet.cell(2, columns[name])
            assert isinstance(cell.value, str)
            assert cell.number_format == "@"
        assert sheet.cell(2, columns["发票代码"]).value == "001234"
        money = sheet.cell(2, columns["价税合计"])
        assert money.data_type == "n"
        assert money.value == pytest.approx(212)
        assert money.number_format == "#,##0.00"
        assert sheet.max_row == 3
        assert sheet.cell(3, 1).value == "合计"
        assert sheet.cell(3, columns["价税合计"]).value == 212
        assert sheet.cell(3, 1).font.bold
        assert sheet.freeze_panes == "A2"
        assert sheet.auto_filter.ref == "A1:S1"
        assert all(cell.font.bold for cell in sheet[1])
        assert sheet.column_dimensions["H"].width == 24
        assert sheet.column_dimensions["D"].width == 22
        assert sheet.column_dimensions["L"].width == 13
        assert sheet.column_dimensions["B"].width == 12
        assert "汇总" in book.sheetnames
        summary_rows = list(book["汇总"].values)
        assert ("总张数", 2, None) in summary_rows
        assert ("重复张数", 1, None) in summary_rows
        assert ("价税合计总计", 212, None) in summary_rows
        assert ("2026-11", 1, 212) in summary_rows
    finally:
        book.close()


def test_xlsx_duplicate_style_and_totals(tmp_path, invoices):
    book = workbook(write_xlsx(invoices, tmp_path / "dup.xlsx", include_duplicates=True))
    try:
        sheet = book["发票台账"]
        assert sheet.max_row == 4
        assert sheet["A3"].font.color.rgb[-6:] == "999999"
        assert sheet["A3"].fill.fgColor.rgb[-6:] == "FCE4E4"
        assert sheet["A3"].fill.patternType == "solid"
        assert sheet["L4"].value == 212
        assert sheet["A4"].value == "合计"
    finally:
        book.close()


def test_xlsx_empty(tmp_path):
    book = workbook(write_xlsx([], tmp_path / "empty.xlsx"))
    try:
        assert book["发票台账"]["A2"].value == "合计"
        assert book["发票台账"]["L2"].value == 0
    finally:
        book.close()


def test_xlsx_missing_optional_dependency(tmp_path, invoice, monkeypatch):
    original = builtins.__import__

    def no_openpyxl(name, *args, **kwargs):
        if name == "openpyxl":
            raise ImportError("missing openpyxl")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_openpyxl)
    with pytest.raises(PiaojiaError, match=r"piaojia\[xlsx\]"):
        write_xlsx([invoice], tmp_path / "missing.xlsx")


def test_sanitize():
    assert sanitize(' a\\b/c:d*e?f"g<h>i|j\x00\n\x7f z ') == "a_b_c_d_e_f_g_h_i_j___z"
    assert sanitize("x" * 200) == "x" * 110
    assert sanitize("a\u3000b") == "ab"


def test_plan_default(source_invoice):
    op, = plan_renames([source_invoice])
    assert op.dst.name == "20261102_北京市星野餐饮有限公司_212.00元_26312000000012345678.xml"
    assert op.src.exists()
    assert not op.dst.exists()
    assert op.reason is None
    assert op.invoice is source_invoice


def test_apply_and_undo_round_trip(source_invoice, tmp_path):
    op, = plan_renames([source_invoice])
    log = apply_renames([op], log_path=tmp_path / "logs" / "renames.csv")
    assert log.exists()
    assert log.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not op.src.exists()
    assert op.dst.read_bytes() == xml_digital_invoice()
    rows = csv_rows(log)
    assert list(rows[0]) == ["timestamp", "src", "dst"]
    assert rows[0]["timestamp"]
    assert Path(rows[0]["dst"]) == op.dst
    assert undo_renames(log) == []
    assert op.src.read_bytes() == xml_digital_invoice()
    assert not op.dst.exists()


def test_default_log_path(source_invoice, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    log = apply_renames(plan_renames([source_invoice]))
    assert log.parent == tmp_path
    assert log.name.startswith("piaojia-rename-") and log.suffix == ".csv"
    assert undo_renames(log) == []


def test_two_identical_invoices_collision(source_invoice, tmp_path):
    second = tmp_path / "second.xml"
    second.write_bytes(xml_digital_invoice())
    ops = plan_renames([source_invoice, replace(source_invoice, source_path=str(second))])
    assert ops[1].dst.stem == ops[0].dst.stem + "_2"
    log = apply_renames(ops, log_path=tmp_path / "moves.csv")
    assert all(op.dst.exists() for op in ops)
    assert undo_renames(log) == []


def test_existing_destinations_increment_suffix(source_invoice):
    destination = plan_renames([source_invoice])[0].dst
    destination.write_bytes(b"existing")
    destination.with_stem(destination.stem + "_2").write_bytes(b"existing two")
    op, = plan_renames([source_invoice])
    assert op.dst.stem == destination.stem + "_3"


def test_apply_rechecks_destination(source_invoice, tmp_path):
    op, = plan_renames([source_invoice])
    planned = op.dst
    planned.write_bytes(b"keep me")
    log = apply_renames([op], log_path=tmp_path / "moves.csv")
    assert planned.read_bytes() == b"keep me"
    assert op.dst.stem == planned.stem + "_2"
    assert Path(csv_rows(log)[0]["dst"]) == op.dst
    assert undo_renames(log) == []


@pytest.mark.parametrize("source,number,reason", [
    ("archive.zip!invoice.xml", "123", "压缩包内文件不支持重命名"),
    ("missing.xml", "", "缺少发票号码"),
    ("missing.xml", "123", "源文件不存在"),
])
def test_skipped_sources(tmp_path, source, number, reason, invoice):
    op, = plan_renames([replace(invoice, source_path=str(tmp_path / source), number=number)])
    assert op.reason == reason
    assert op.dst == op.src
    log = apply_renames([op], log_path=tmp_path / "skips.csv")
    assert csv_rows(log) == []


def test_already_named(source_invoice, tmp_path):
    op, = plan_renames([source_invoice])
    apply_renames([op], log_path=tmp_path / "moves.csv")
    again, = plan_renames([replace(source_invoice, source_path=str(op.dst))])
    assert again.reason == "文件名已符合模板"


def test_archive_by_month_and_tokens(source_invoice, tmp_path):
    inv = replace(source_invoice, code="00123", invoice_type="数电票（增值税专用发票）")
    op, = plan_renames([inv], archive_by_month=True,
                       template="{month}_{date}_{number}_{code}_{seller}_{buyer}_{total}_{amount}_{type}_{ext}")
    assert op.dst.parent == tmp_path / "2026-11"
    assert op.dst.stem.startswith("2026-11_20261102_26312000000012345678_00123_")
    assert "212.00_200.00_数电专票_xml" in op.dst.stem
    log = apply_renames([op], log_path=tmp_path / "moves.csv")
    assert op.dst.exists()
    assert undo_renames(log) == []


def test_missing_token_values(source_invoice):
    inv = replace(source_invoice, issue_date=None, seller_name=None, buyer_name=None,
                  total_incl_tax=None, amount_excl_tax=None, code=None)
    op, = plan_renames([inv], template="{date}_{month}_{seller}_{buyer}_{total}_{amount}_{code}", archive_by_month=True)
    assert op.dst.parent.name == "无日期"
    assert op.dst.name == "无日期_无日期_未知销方_未知购方_0.00_0.00_.xml"


@pytest.mark.parametrize("kind,short", [
    ("数电增值税专用发票", "数电专票"), ("数电增值税普通发票", "数电普票"),
    ("增值税专用发票", "专票"), ("增值税普通发票", "普票"), ("机动车销售统一发票", "其他"),
])
def test_type_shortening(source_invoice, kind, short):
    op, = plan_renames([replace(source_invoice, invoice_type=kind)], template="{type}")
    assert op.dst.name == short + ".xml"


def test_rename_sanitizes_template(source_invoice):
    op, = plan_renames([source_invoice], template=' bad / : * ? " < > | name ')
    assert op.dst.name == "bad________name.xml"


def test_undo_reports_missing_destination(source_invoice, tmp_path):
    op, = plan_renames([source_invoice])
    log = apply_renames([op], log_path=tmp_path / "moves.csv")
    op.dst.unlink()
    problems = undo_renames(log)
    assert len(problems) == 1
    assert str(op.dst) in problems[0]


def test_undo_does_not_overwrite_source(source_invoice, tmp_path):
    op, = plan_renames([source_invoice])
    log = apply_renames([op], log_path=tmp_path / "moves.csv")
    op.src.write_bytes(b"new source")
    problems = undo_renames(log)
    assert len(problems) == 1
    assert op.src.read_bytes() == b"new source"
    assert op.dst.exists()


def test_undo_moves_in_reverse_order(tmp_path):
    first, second, third = [tmp_path / name for name in ("first.xml", "second.xml", "third.xml")]
    first.write_bytes(xml_digital_invoice())
    from piaojia.rename import RenameOp
    log = apply_renames([RenameOp(first, second, None, None), RenameOp(second, third, None, None)],
                        log_path=tmp_path / "chain.csv")
    assert undo_renames(log) == []
    assert first.read_bytes() == xml_digital_invoice()
    assert not second.exists() and not third.exists()
