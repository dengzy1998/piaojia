"""Exercise the public CLI against real invoice files and output readers."""

import csv
import json
from pathlib import Path
import re

import openpyxl
from pypdf import PdfReader, PdfWriter
import pytest

from fixtures import xml_digital_invoice, xml_minimal_invoice
from piaojia.buyer import _norm_name, check_buyer
from piaojia.cli import main
from piaojia.model import Invoice


@pytest.fixture
def invoice_dir(tmp_path):
    folder = tmp_path / "invoices"
    folder.mkdir()
    (folder / "invoice.xml").write_bytes(xml_digital_invoice())
    return folder


def test_scan_summary(invoice_dir, capsys):
    assert main(["scan", str(invoice_dir)]) == 0
    output = capsys.readouterr().out
    assert "发票号码\t开票日期\t销售方\t价税合计\t状态" in output
    assert "共 1 张，重复 0 张，" in output
    assert "价税合计 ¥212.00" in output


def test_scan_json(invoice_dir, capsys):
    assert main(["scan", str(invoice_dir), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert isinstance(rows, list)
    assert rows[0]["发票号码"] == "26312000000012345678"
    assert rows[0]["开票日期"] == "2026-11-02"
    assert rows[0]["价税合计"] == "212.00"


def test_scan_duplicates_excluded_from_total(invoice_dir, capsys):
    (invoice_dir / "copy.xml").write_bytes(xml_digital_invoice())
    assert main(["scan", str(invoice_dir)]) == 0
    output = capsys.readouterr().out
    assert "共 2 张，重复 1 张，" in output
    assert "价税合计 ¥212.00" in output
    assert "\t重复\n" in output


def test_scan_no_recursive(invoice_dir, capsys):
    nested = invoice_dir / "nested"
    nested.mkdir()
    (nested / "second.xml").write_bytes(xml_minimal_invoice())
    assert main(["scan", str(invoice_dir), "--no-recursive", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1
    assert main(["scan", str(invoice_dir), "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2


def test_scan_validation(invoice_dir, capsys):
    source = invoice_dir / "invoice.xml"
    source.write_bytes(xml_digital_invoice().replace(b">212.00<", b">213.00<"))
    assert main(["scan", str(invoice_dir)]) == 0
    output = capsys.readouterr().out
    assert "AMOUNT_MISMATCH" in output
    assert "问题 1 张" in output


def test_export_xlsx(invoice_dir, tmp_path, capsys):
    out = tmp_path / "ledger.xlsx"
    assert main(["export", str(invoice_dir), "-o", str(out)]) == 0
    assert out.exists()
    book = openpyxl.load_workbook(out)
    try:
        assert "发票台账" in book.sheetnames
        assert book["发票台账"]["D2"].value == "26312000000012345678"
    finally:
        book.close()
    assert f"已生成 {out}" in capsys.readouterr().out


def test_export_wrong_buyer(invoice_dir, tmp_path, capsys):
    out = tmp_path / "ledger.csv"
    assert main(["export", str(invoice_dir), "-o", str(out),
                 "--buyer-name", "另一家公司", "--buyer-tax-id", "WRONG"]) == 0
    output = capsys.readouterr().out
    match = re.search(r"抬头/校验问题 (\d+) 张", output)
    assert match and int(match[1]) >= 1
    with out.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert "BUYER_MISMATCH" in rows[0]["校验结果"]


@pytest.mark.parametrize("include,expected", [(False, 2), (True, 3)])
def test_export_csv_duplicates(invoice_dir, tmp_path, include, expected):
    (invoice_dir / "copy.xml").write_bytes(xml_digital_invoice())
    out = tmp_path / "ledger.csv"
    argv = ["export", str(invoice_dir), "-o", str(out)]
    if include:
        argv.append("--include-duplicates")
    assert main(argv) == 0
    with out.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == expected
    assert rows[-1]["价税合计"] == "212.00"


def test_rename_dry_run(invoice_dir, capsys):
    before = set(invoice_dir.iterdir())
    assert main(["rename", str(invoice_dir)]) == 0
    output = capsys.readouterr().out
    assert "→" in output
    assert "（试运行，加 --apply 执行）" in output
    assert set(invoice_dir.iterdir()) == before
    assert (invoice_dir / "invoice.xml").exists()


def test_rename_apply_and_undo(invoice_dir, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = invoice_dir / "invoice.xml"
    original = source.read_bytes()
    assert main(["rename", str(invoice_dir), "--apply", "--by-month",
                 "--template", "{number}"]) == 0
    output = capsys.readouterr().out
    assert "日志" in output
    log_path = Path(output.split("完成，日志：", 1)[1].strip())
    assert log_path.is_file()
    assert not source.exists()
    destination = invoice_dir / "2026-11" / "26312000000012345678.xml"
    assert destination.read_bytes() == original
    assert main(["rename", "--undo", str(log_path)]) == 0
    assert "已全部撤销" in capsys.readouterr().out
    assert source.read_bytes() == original
    assert not destination.exists()


def test_rename_undo_problems(tmp_path, capsys):
    log = tmp_path / "moves.csv"
    with log.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["timestamp", "src", "dst"])
        writer.writeheader()
        writer.writerow({"src": tmp_path / "old.xml", "dst": tmp_path / "missing.xml"})
    assert main(["rename", "--undo", str(log)]) == 0
    assert "目标文件不存在" in capsys.readouterr().out


@pytest.mark.parametrize("suffix,title", [(".md", "报销发票汇总单"), (".html", "出差报销"), (".htm", "出差报销")])
def test_report(invoice_dir, tmp_path, capsys, suffix, title):
    out = tmp_path / ("report" + suffix)
    assert main(["report", str(invoice_dir), "-o", str(out), "--title", title,
                 "--buyer-name", "另一家公司", "--buyer-tax-id", "WRONG"]) == 0
    text = out.read_text(encoding="utf-8")
    assert title in text and "合计" in text and "212.00" in text
    assert "抬头不符" in text
    if suffix in (".html", ".htm"):
        assert "<!doctype html>" in text
    assert f"已生成 {out}" in capsys.readouterr().out


@pytest.mark.parametrize("per_page,page_count", [(1, 2), (2, 1), (4, 1)])
def test_printpack(tmp_path, capsys, per_page, page_count):
    pdfs = []
    for name in ("first.pdf", "second.pdf"):
        path = tmp_path / name
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=300)
        with path.open("wb") as stream:
            writer.write(stream)
        pdfs.append(str(path))
    out = tmp_path / "pack.pdf"
    assert main(["printpack", *pdfs, "-o", str(out), "--per-page", str(per_page)]) == 0
    assert out.exists()
    assert len(PdfReader(out).pages) == page_count
    assert f"已生成 {out}" in capsys.readouterr().out


def test_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    for command in ("scan", "export", "rename", "report", "printpack", "serve"):
        assert command in output


def test_export_invalid_suffix(invoice_dir, tmp_path, capsys):
    out = tmp_path / "ledger.txt"
    assert main(["export", str(invoice_dir), "-o", str(out)]) == 1
    assert "piaojia: 输出文件须为 .xlsx 或 .csv" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("argv", [["scan"], ["rename"], ["printpack", "x.pdf", "-o", "out.pdf", "--per-page", "3"]])
def test_usage_errors(argv):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2


def test_missing_input(tmp_path, capsys):
    assert main(["scan", str(tmp_path / "missing.xml")]) == 1
    assert "piaojia:" in capsys.readouterr().err


def test_missing_undo_log(tmp_path, capsys):
    assert main(["rename", "--undo", str(tmp_path / "missing.csv")]) == 1
    assert "piaojia:" in capsys.readouterr().err


def test_printpack_no_readable_pdf(tmp_path, capsys):
    assert main(["printpack", str(tmp_path / "missing.pdf"), "-o", str(tmp_path / "out.pdf")]) == 1
    assert "piaojia: 没有可合并的 PDF 发票" in capsys.readouterr().err


def test_buyer_normalization():
    assert _norm_name(" \t公司 （上海）\n ") == "公司(上海)"
    invoice = Invoice(buyer_name="公司（上海）", buyer_tax_id="AbC")
    assert check_buyer(invoice, name=" 公 司 (上海) ", tax_id="aBc") == []
    assert invoice.issues == []


def test_buyer_mismatch_messages():
    issues = check_buyer(Invoice(), name="公司", tax_id="ABC")
    assert len(issues) == 2
    assert all(issue.code == "BUYER_MISMATCH" and issue.severity == "error" for issue in issues)
    assert issues[0].message == "购买方名称不符：应为「公司」，票面为「（空）」"
    assert issues[1].message == "购买方税号不符：应为「ABC」，票面为「（空）」"
    assert check_buyer(Invoice()) == []
    assert check_buyer(Invoice(), name="", tax_id="") == []
