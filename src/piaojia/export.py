"""Export invoice ledgers and summarize their nonduplicate amounts."""

import csv
from dataclasses import dataclass
from decimal import Decimal
import math
from pathlib import Path
from typing import Iterable

from .errors import PiaojiaError
from .model import Invoice


LEDGER_COLUMNS = ["序号", *Invoice().to_row().keys()]
_MONEY_COLUMNS = ("金额（不含税）", "税额", "价税合计")


@dataclass
class Summary:
    total_count: int
    duplicate_count: int
    issue_error_count: int
    sum_excl: Decimal
    sum_tax: Decimal
    sum_total: Decimal
    by_type: dict[str, int]
    by_month: dict[str, dict]
    by_seller: list[tuple[str, int, Decimal]]


def _check_money(inv: Invoice) -> None:
    for field in ("amount_excl_tax", "tax_amount", "total_incl_tax"):
        value = getattr(inv, field)
        if value is not None and (not isinstance(value, Decimal) or not value.is_finite()):
            raise PiaojiaError(f"{inv.source_path or inv.number}: {field} 必须是有限 Decimal 或 None")


def _csv_text(value):
    # CSV has no text-cell type; neutralize spreadsheet formula prefixes.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _xlsx_number(value: Decimal) -> float:
    """Reject float overflow/underflow instead of silently losing Excel amounts."""
    number = float(value)
    if not math.isfinite(number) or (value != 0 and number == 0):
        raise PiaojiaError("金额超出 XLSX 数值范围，请使用 CSV 导出")
    return number


def summarize(invoices: Iterable[Invoice]) -> Summary:
    """Count all invoices, but exclude duplicates from sums and groupings."""
    result = Summary(0, 0, 0, Decimal("0"), Decimal("0"), Decimal("0"), {}, {}, [])
    sellers: dict[str, dict] = {}
    for inv in invoices:
        _check_money(inv)
        result.total_count += 1
        result.duplicate_count += int(inv.is_duplicate)
        result.issue_error_count += int(any(issue.severity == "error" for issue in inv.issues))
        if inv.is_duplicate:
            continue
        for field, value in (("sum_excl", inv.amount_excl_tax),
                             ("sum_tax", inv.tax_amount),
                             ("sum_total", inv.total_incl_tax)):
            if value is not None:
                setattr(result, field, getattr(result, field) + value)
        result.by_type[inv.invoice_type] = result.by_type.get(inv.invoice_type, 0) + 1
        if inv.issue_date is not None:
            month = inv.issue_date.strftime("%Y-%m")
            group = result.by_month.setdefault(month, {"count": 0, "total": Decimal("0")})
            group["count"] += 1
            if inv.total_incl_tax is not None:
                group["total"] += inv.total_incl_tax
        if inv.seller_name is not None:
            group = sellers.setdefault(inv.seller_name, {"count": 0, "total": Decimal("0")})
            group["count"] += 1
            if inv.total_incl_tax is not None:
                group["total"] += inv.total_incl_tax
    result.by_type = dict(sorted(result.by_type.items()))
    result.by_month = dict(sorted(result.by_month.items()))
    result.by_seller = sorted(
        ((name, group["count"], group["total"]) for name, group in sellers.items()),
        key=lambda seller: (-seller[2], seller[0]),
    )
    return result


def _totals(summary: Summary) -> dict:
    return dict(zip(_MONEY_COLUMNS, (summary.sum_excl, summary.sum_tax, summary.sum_total)))


def write_csv(invoices: Iterable[Invoice], path: str | Path, *, include_duplicates: bool = False) -> Path:
    """Write a UTF-8 BOM ledger with an independent nonduplicate totals row."""
    invoices = list(invoices)
    summary = summarize(invoices)
    path = Path(path)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=LEDGER_COLUMNS)
        writer.writeheader()
        index = 0
        for inv in invoices:
            if inv.is_duplicate and not include_duplicates:
                continue
            index += 1
            row = {"序号": index, **inv.to_row()}
            writer.writerow({key: f"{value:.2f}" if isinstance(value, Decimal) else _csv_text(value)
                             for key, value in row.items()})
        writer.writerow({"序号": "合计", **{key: f"{value:.2f}" for key, value in
                                         _totals(summary).items()}})
    return path


def write_xlsx(invoices: Iterable[Invoice], path: str | Path, *, include_duplicates: bool = False) -> Path:
    """Write a styled Excel ledger; openpyxl remains an optional dependency."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise PiaojiaError("导出 Excel 需要 openpyxl，请安装 piaojia[xlsx]") from exc

    invoices = list(invoices)
    summary = summarize(invoices)
    workbook = Workbook()
    ledger = workbook.active
    ledger.title = "发票台账"
    ledger.append(LEDGER_COLUMNS)
    for cell in ledger[1]:
        cell.font = Font(bold=True)
    ledger.freeze_panes = "A2"
    ledger.auto_filter.ref = f"A1:{get_column_letter(len(LEDGER_COLUMNS))}1"
    text_columns = {"发票代码", "发票号码", "购买方税号", "销售方税号"}
    number_columns = text_columns | {"校验码"}
    index = 0
    for inv in invoices:
        if inv.is_duplicate and not include_duplicates:
            continue
        index += 1
        values = {"序号": index, **inv.to_row()}
        ledger.append([None] * len(LEDGER_COLUMNS))
        for column, name in enumerate(LEDGER_COLUMNS, 1):
            cell = ledger.cell(ledger.max_row, column)
            value = values[name]
            if name in text_columns:
                cell.value = str(value) if value is not None else ""
                cell.data_type = "s"
                cell.number_format = "@"
            elif name in _MONEY_COLUMNS:
                cell.value = _xlsx_number(value) if value is not None else None
                cell.number_format = "#,##0.00"
            else:
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"
            if inv.is_duplicate:
                cell.font = Font(color="999999")
                cell.fill = PatternFill(fill_type="solid", fgColor="FCE4E4")
    totals = {"序号": "合计", **_totals(summary)}
    ledger.append([_xlsx_number(totals[name]) if name in _MONEY_COLUMNS else totals.get(name, "")
                   for name in LEDGER_COLUMNS])
    for cell, name in zip(ledger[ledger.max_row], LEDGER_COLUMNS):
        cell.font = Font(bold=True)
        if name in _MONEY_COLUMNS:
            cell.number_format = "#,##0.00"
    for column, name in enumerate(LEDGER_COLUMNS, 1):
        width = 24 if name.endswith("名称") else 22 if name in number_columns else 13 if name in _MONEY_COLUMNS else 12
        ledger.column_dimensions[get_column_letter(column)].width = width

    sheet = workbook.create_sheet("汇总")
    for row in (("总张数", summary.total_count), ("重复张数", summary.duplicate_count),
                ("价税合计总计", _xlsx_number(summary.sum_total))):
        sheet.append(row)
    sheet["B3"].number_format = "#,##0.00"
    sheet.append([])
    sheet.append(["发票类型", "张数"])
    for kind, count in summary.by_type.items():
        sheet.append([kind, count])
    sheet.append([])
    sheet.append(["月份", "张数", "价税合计"])
    for month, group in summary.by_month.items():
        sheet.append([month, group["count"], _xlsx_number(group["total"])])
        sheet.cell(sheet.max_row, 3).number_format = "#,##0.00"
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["B"].width = 16
    sheet.column_dimensions["C"].width = 16
    # openpyxl infers formulas in append(); all strings are untrusted text.
    for worksheet in workbook:
        for row in worksheet:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
    path = Path(path)
    workbook.save(path)
    workbook.close()
    return path
