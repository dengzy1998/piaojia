"""Render invoice summaries as Markdown or standalone HTML."""

from __future__ import annotations

import html
from datetime import datetime
from decimal import Decimal
from typing import Iterable

from .export import summarize
from .model import Invoice


DISCLAIMER = "本单由 piaojia 在本地生成，仅作整理汇总之用，不构成发票真伪查验结论。"


def _assemble(invoices, buyer_name, buyer_tax_id):
    """Build shared report data, retaining duplicates for the detail view."""
    invoices = list(invoices)
    summary = summarize(invoices)
    included = [invoice for invoice in invoices if not invoice.is_duplicate]
    problems = []
    for invoice in invoices:
        messages = [issue.message for issue in invoice.issues if issue.severity == "error"]
        if invoice.is_duplicate:
            messages.append("重复发票")
        if buyer_name is not None and invoice.buyer_name != buyer_name:
            messages.append("抬头不符：购买方名称")
        if buyer_tax_id is not None and invoice.buyer_tax_id != buyer_tax_id:
            messages.append("抬头不符：购买方税号")
        if messages:
            problems.append((invoice.number or invoice.source_path, messages))
    return summary, included, problems


def _money(value: Decimal | None) -> str:
    return "" if value is None else f"{value:.2f}"


def _date(invoice: Invoice) -> str:
    return invoice.issue_date.isoformat() if invoice.issue_date else ""


def _status(invoice: Invoice) -> str:
    if invoice.is_duplicate:
        return "重复"
    codes = [issue.code for issue in invoice.issues if issue.severity == "error"]
    return ",".join(codes) if codes else "通过"


def _buyer_line(buyer_name: str | None, buyer_tax_id: str | None) -> str | None:
    if buyer_name is None and buyer_tax_id is None:
        return None
    parts = []
    if buyer_name is not None:
        parts.append(buyer_name)
    if buyer_tax_id is not None:
        parts.append(f"税号：{buyer_tax_id}")
    return "购买方：" + "；".join(parts)


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", r"\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def render_report_md(
    invoices: Iterable[Invoice],
    *,
    title: str = "报销发票汇总单",
    buyer_name: str | None = None,
    buyer_tax_id: str | None = None,
    note: str | None = None,
    generated_at: datetime | None = None,
) -> str:
    """Render invoices into a human-readable Markdown report."""
    invoices = list(invoices)
    summary, included, problems = _assemble(invoices, buyer_name, buyer_tax_id)
    total_count = len(included) + summary.duplicate_count
    generated = (generated_at if generated_at is not None else datetime.now()).strftime("%Y-%m-%d %H:%M")
    lines = [
        f"# {_markdown_cell(title)}",
        "",
        f"生成时间：{generated}",
        f"发票张数：{total_count}（重复 {summary.duplicate_count} 张不计入合计）",
    ]
    buyer = _buyer_line(buyer_name, buyer_tax_id)
    if buyer is not None:
        lines.append(_markdown_cell(buyer))

    lines.extend([
        "",
        "## 合计",
        "",
        "| 项目 | 金额 |",
        "| --- | ---: |",
        f"| 金额（不含税） | {_money(summary.sum_excl)} |",
        f"| 税额 | {_money(summary.sum_tax)} |",
        f"| 价税合计 | {_money(summary.sum_total)} |",
        "",
        "## 明细",
        "",
        "| 序号 | 日期 | 销售方 | 发票号码 | 价税合计 | 状态 |",
        "| ---: | --- | --- | --- | ---: | --- |",
    ])
    for index, invoice in enumerate(invoices, start=1):
        values = (
            index,
            _date(invoice),
            invoice.seller_name or "",
            invoice.number,
            _money(invoice.total_incl_tax),
            _status(invoice),
        )
        lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")

    lines.extend(["", "## 问题清单", ""])
    if problems:
        lines.extend(
            f"- {_markdown_cell(number)}：{_markdown_cell('；'.join(messages))}"
            for number, messages in problems
        )
    else:
        lines.append("无")
    if note:
        lines.extend(["", _markdown_cell(note)])
    lines.extend(["", DISCLAIMER])
    return "\n".join(lines)


def render_report_html(
    invoices: Iterable[Invoice],
    *,
    title: str = "报销发票汇总单",
    buyer_name: str | None = None,
    buyer_tax_id: str | None = None,
    note: str | None = None,
    generated_at: datetime | None = None,
) -> str:
    """Render invoices as a standalone HTML document with print styling."""
    invoices = list(invoices)
    summary, included, problems = _assemble(invoices, buyer_name, buyer_tax_id)
    total_count = len(included) + summary.duplicate_count
    escape = lambda value: html.escape(str(value), quote=True)
    generated = (generated_at if generated_at is not None else datetime.now()).strftime("%Y-%m-%d %H:%M")
    meta = [f"<p>生成时间：{escape(generated)}</p>",
            f"<p>发票张数：{total_count}（重复 {summary.duplicate_count} 张不计入合计）</p>"]
    buyer = _buyer_line(buyer_name, buyer_tax_id)
    if buyer is not None:
        meta.append(f"<p>{escape(buyer)}</p>")

    totals = "\n".join(
        f"<tr><th scope=\"row\">{escape(label)}</th><td>{escape(_money(value))}</td></tr>"
        for label, value in (
            ("金额（不含税）", summary.sum_excl),
            ("税额", summary.sum_tax),
            ("价税合计", summary.sum_total),
        )
    )
    detail_rows = "\n".join(
        "<tr>" + "".join(f"<td>{escape(value)}</td>" for value in (
            index,
            _date(invoice),
            invoice.seller_name or "",
            invoice.number,
            _money(invoice.total_incl_tax),
            _status(invoice),
        )) + "</tr>"
        for index, invoice in enumerate(invoices, start=1)
    )
    if problems:
        problem_list = "<ul>" + "".join(
            f"<li>{escape(number)}：{escape('；'.join(messages))}</li>"
            for number, messages in problems
        ) + "</ul>"
    else:
        problem_list = "<p>无</p>"
    note_html = f"<p>{escape(note)}</p>" if note else ""

    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>""" + escape(title) + """</title>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans CJK SC", sans-serif; color: #222; line-height: 1.55; margin: 2rem auto; max-width: 960px; padding: 0 1.25rem; }
h1, h2 { color: #17324d; }
table { border-collapse: collapse; width: 100%; margin: 0.75rem 0 1.5rem; }
th, td { border: 1px solid #999; padding: 0.45rem 0.6rem; text-align: left; }
thead th { background: #eef2f6; }
footer { border-top: 1px solid #bbb; color: #555; margin-top: 2rem; padding-top: 0.75rem; }
@media print { @page { size: A4; margin: 18mm; } body { max-width: none; margin: 0; padding: 0; } h1, h2 { break-after: avoid; } table { break-inside: auto; } tr { break-inside: avoid; } }
</style>
</head>
<body>
<h1>""" + escape(title) + """</h1>
<section aria-label="报告信息">
""" + "\n".join(meta) + """
</section>
<h2>合计</h2>
<table>
<thead><tr><th>项目</th><th>金额</th></tr></thead>
<tbody>
""" + totals + """
</tbody>
</table>
<h2>明细</h2>
<table>
<thead><tr><th>序号</th><th>日期</th><th>销售方</th><th>发票号码</th><th>价税合计</th><th>状态</th></tr></thead>
<tbody>
""" + detail_rows + """
</tbody>
</table>
<h2>问题清单</h2>
""" + problem_list + """
""" + note_html + """
<footer>""" + DISCLAIMER + """</footer>
</body>
</html>
"""
