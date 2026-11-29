"""Chinese command-line interface for local invoice workflows."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

from .buyer import check_buyer
from .dedup import apply_dedup
from .errors import PiaojiaError
from .export import summarize, write_csv, write_xlsx
from .model import Invoice
from .printpack import merge_invoice_pdfs
from .rename import DEFAULT_TEMPLATE, apply_renames, plan_renames, undo_renames
from .report import render_report_html, render_report_md
from .scan import scan_paths
from .validate import validate_invoice


def _parser() -> argparse.ArgumentParser:
    def chinese_help(parser):
        parser.add_argument("-h", "--help", action="help", help="显示帮助信息并退出")

    parser = argparse.ArgumentParser(prog="piaojia", description="本地发票扫描、整理与报销汇总工具",
                                     add_help=False)
    chinese_help(parser)
    commands = parser.add_subparsers(dest="command", required=True, title="命令")

    def command(name, help_text, *, paths=True):
        sub = commands.add_parser(name, help=help_text, description=help_text, add_help=False)
        chinese_help(sub)
        if paths:
            sub.add_argument("paths", nargs="*" if name == "rename" else "+",
                             metavar="路径", help="发票文件或目录")
        return sub

    def buyer_options(sub):
        sub.add_argument("--buyer-name", metavar="名称", help="预期购买方名称")
        sub.add_argument("--buyer-tax-id", metavar="税号", help="预期购买方税号")

    scan = command("scan", "扫描并校验发票")
    scan.add_argument("--no-recursive", action="store_true", help="不扫描子目录")
    scan.add_argument("--json", action="store_true", help="输出 JSON 台账")
    export = command("export", "导出 Excel 或 CSV 台账")
    export.add_argument("-o", required=True, metavar="输出文件", help=".xlsx 或 .csv 文件")
    buyer_options(export)
    export.add_argument("--include-duplicates", action="store_true", help="包含重复发票明细")
    rename = command("rename", "预览、执行或撤销发票重命名")
    rename.add_argument("--template", metavar="模板", help="文件名模板")
    rename.add_argument("--by-month", action="store_true", help="按开票月份归档")
    rename.add_argument("--apply", action="store_true", help="执行重命名并记录日志")
    rename.add_argument("--undo", metavar="日志", help="撤销指定日志中的重命名")
    report = command("report", "生成报销汇总单")
    report.add_argument("-o", required=True, metavar="输出文件", help="HTML 或 Markdown 文件")
    report.add_argument("--title", default="报销发票汇总单", metavar="标题", help="汇总单标题")
    buyer_options(report)
    report.add_argument("--generated-at", type=datetime.fromisoformat, help="固定报告时间（ISO 8601）")
    pack = command("printpack", "合并 PDF 发票为 A4 打印包", paths=False)
    pack.add_argument("pdfs", nargs="+", metavar="PDF", help="待合并的 PDF 文件")
    pack.add_argument("-o", required=True, metavar="输出文件", help="输出 PDF 文件")
    pack.add_argument("--per-page", type=int, choices=(1, 2, 4), default=1, help="每页发票数（默认 1）")
    serve = command("serve", "启动本地网页发票台账", paths=False)
    serve.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    serve.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    serve.add_argument("--allow-lan", action="store_true", help="允许监听非本机地址")
    return parser


def _scan(paths, *, recursive=True) -> list[Invoice]:
    result = scan_paths(paths, recursive=recursive)
    if result.errors and not result.invoices:
        raise PiaojiaError("；".join(f"{error.path}：{error.message}" for error in result.errors))
    for error in result.errors:
        print(f"piaojia: {error.path}：{error.message}", file=sys.stderr)
    for invoice in result.invoices:
        validate_invoice(invoice)
    apply_dedup(result.invoices)
    return result.invoices


def _run(args) -> int:
    if args.command == "serve":
        if not 1 <= args.port <= 65535:
            raise PiaojiaError("端口必须在 1..65535 之间")
        from . import webapp

        non_loopback = args.host not in ("127.0.0.1", "localhost", "::1")
        if non_loopback and not args.allow_lan:
            print("piaojia: 非本机地址需加 --allow-lan", file=sys.stderr)
            return 1
        if non_loopback and args.allow_lan:
            print(f"警告：将监听 {args.host}，局域网内其他设备可访问，请勿在不可信网络使用",
                  file=sys.stderr)
        webapp.serve(args.host, args.port)
    elif args.command == "scan":
        invoices = _scan(args.paths, recursive=not args.no_recursive)
        if args.json:
            print(json.dumps([inv.to_row() for inv in invoices], ensure_ascii=False,
                             indent=2, default=str))
        else:
            print("发票号码\t开票日期\t销售方\t价税合计\t状态")
            for inv in invoices:
                errors = [issue.code for issue in inv.issues if issue.severity == "error"]
                status = "重复" if inv.is_duplicate else ",".join(errors) or "通过"
                total = f"{inv.total_incl_tax:.2f}" if inv.total_incl_tax is not None else ""
                print("\t".join((inv.number, inv.issue_date.isoformat() if inv.issue_date else "",
                                 inv.seller_name or "", total, status)))
            summary = summarize(invoices)
            print(f"共 {summary.total_count} 张，重复 {summary.duplicate_count} 张，"
                  f"问题 {summary.issue_error_count} 张，价税合计 ¥{summary.sum_total:.2f}")
    elif args.command == "export":
        out = Path(args.o)
        writers = {".xlsx": write_xlsx, ".csv": write_csv}
        if out.suffix.lower() not in writers:
            raise PiaojiaError("输出文件须为 .xlsx 或 .csv")
        invoices = _scan(args.paths)
        for inv in invoices:
            inv.issues.extend(check_buyer(inv, name=args.buyer_name, tax_id=args.buyer_tax_id))
        writers[out.suffix.lower()](invoices, out, include_duplicates=args.include_duplicates)
        summary = summarize(invoices)
        print(f"已生成 {out}（{summary.total_count} 张，重复 {summary.duplicate_count} 张，"
              f"抬头/校验问题 {summary.issue_error_count} 张）")
    elif args.command == "rename":
        if args.undo:
            problems = undo_renames(Path(args.undo))
            print("\n".join(problems) if problems else "已全部撤销")
            return 0
        ops = plan_renames(_scan(args.paths), template=args.template or DEFAULT_TEMPLATE,
                           archive_by_month=args.by_month)
        for op in ops:
            print(f"跳过 {op.src}：{op.reason}" if op.reason is not None
                  else f"{op.src} → {op.dst}")
        if args.apply:
            log_path = apply_renames(ops)
            print(f"完成，日志：{log_path}")
        else:
            print("（试运行，加 --apply 执行）")
    elif args.command == "report":
        invoices = _scan(args.paths)
        out = Path(args.o)
        render = render_report_html if out.suffix.lower() in (".html", ".htm") else render_report_md
        out.write_text(render(invoices, title=args.title, buyer_name=args.buyer_name,
                              buyer_tax_id=args.buyer_tax_id, generated_at=args.generated_at), encoding="utf-8")
        print(f"已生成 {out}")
    elif args.command == "printpack":
        out, warnings = merge_invoice_pdfs(args.pdfs, Path(args.o), per_page=args.per_page)
        for warning in warnings:
            print(warning)
        print(f"已生成 {out}")
    return 0


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "rename" and not args.undo and not args.paths:
        parser.error("rename 需要至少一个路径，或使用 --undo 日志")
    try:
        return _run(args)
    except (PiaojiaError, OSError) as exc:
        print(f"piaojia: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
