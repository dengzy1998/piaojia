"""v0.2 regressions against malformed data and public workflow contracts."""

import csv
from datetime import date, datetime
from decimal import Decimal
import json
import importlib.util
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import openpyxl
import pytest

from piaojia import Invoice, InvoiceItem, PiaojiaError, apply_dedup, parse_amount_in_words, parse_xml_bytes, scan_paths, validate_invoice
from piaojia.cli import main
from piaojia.export import LEDGER_COLUMNS, summarize, write_csv, write_xlsx
from piaojia.parse_qr import parse_qr_payload
from piaojia.rename import plan_renames, undo_renames
from piaojia.report import render_report_html, render_report_md
from piaojia.scan import PARSER_REGISTRY, register_parser

DATA = Path(__file__).parent / "data" / "v02"
REPO = Path(__file__).resolve().parents[1]
FIXED = datetime(2026, 11, 29, 0, 0)


def load(name="valid.xml"):
    return parse_xml_bytes((DATA / name).read_bytes(), source_path=name)


def test_valid_fixture_preserves_identifiers_items_and_leap_day():
    inv = validate_invoice(load(), as_of=FIXED.date())
    assert (inv.code, inv.number) == ("001234567890", "00000001")
    assert inv.issue_date == date(2024, 2, 29)
    assert inv.items[0].amount == Decimal("100.00")
    assert not inv.issues


@pytest.mark.parametrize("name", ["malformed.xml", "empty.xml"])
def test_invalid_fixture_raises_domain_error(name):
    with pytest.raises(PiaojiaError, match="XML"):
        load(name)


def test_missing_fixture_reports_specific_missing_fields():
    inv = load("missing-fields.xml")
    assert inv.number == "00000002"
    issue, = inv.issues
    assert issue.code == "XML_PARTIAL"
    assert "issue_date" in issue.message and "total_incl_tax" in issue.message
    assert "number" not in issue.message


def test_invalid_fixture_reports_headers_and_items():
    inv = load("invalid-values.xml")
    assert inv.issue_date is inv.total_incl_tax is None
    assert inv.items[0].amount is inv.items[0].quantity is None
    assert sum(i.code == "XML_VALUE_INVALID" for i in inv.issues) == 6
    assert any(i.code == "XML_PARTIAL" for i in inv.issues)


@pytest.mark.parametrize("raw", ["NaN", "sNaN", "Infinity", "-Infinity", "not-money", "--1"])
def test_invalid_xml_money_is_diagnosed(raw):
    inv = parse_xml_bytes(f"<Invoice><JSHJ>{raw}</JSHJ></Invoice>".encode(), source_path="bad.xml")
    assert inv.total_incl_tax is None
    assert any(i.code == "XML_VALUE_INVALID" and "total_incl_tax" in i.message for i in inv.issues)


@pytest.mark.parametrize("raw,expected", [("0", "0"), ("-0.01", "-0.01"), ("1,234.50", "1234.50"), (" 1 234.50 ", "1234.50")])
def test_xml_money_boundaries(raw, expected):
    inv = parse_xml_bytes(f"<Invoice><JSHJ>{raw}</JSHJ></Invoice>".encode(), source_path="a.xml")
    assert inv.total_incl_tax == Decimal(expected)
    assert not any(i.code == "XML_VALUE_INVALID" for i in inv.issues)


@pytest.mark.parametrize("declaration", [
    '<!DOCTYPE Invoice [<!ENTITY x "expanded">]>',
    '<!DOCTYPE Invoice SYSTEM "file:///nonexistent">',
])
def test_xml_rejects_dtd(declaration):
    with pytest.raises(PiaojiaError, match="DTD"):
        parse_xml_bytes((declaration + "<Invoice/>").encode(), source_path="dtd.xml")


def test_boundary_fixture_credit_and_oldest_date_are_valid():
    inv = validate_invoice(load("boundary.xml"), as_of=FIXED.date())
    assert not inv.issues
    assert summarize([inv]).sum_total == Decimal("-1.00")


@pytest.mark.parametrize("raw", [None, 42, b"01,04", [], {}])
def test_wrong_type_qr_returns_none(raw):
    assert parse_qr_payload(raw) is None


@pytest.mark.parametrize("raw", ["", "\x00", None, 123, b"file.xml"])
def test_bad_path_member_keeps_valid_batch(raw):
    result = scan_paths([raw, DATA / "valid.xml"])
    assert len(result.errors) == len(result.invoices) == 1
    assert result.errors[0].message


@pytest.mark.parametrize("paths", ["valid.xml", Path("valid.xml"), b"valid.xml"])
def test_scan_rejects_single_path_container(paths):
    with pytest.raises(TypeError, match="paths"):
        scan_paths(paths)


def test_scan_fixture_batch_is_sorted_and_continues():
    result = scan_paths([DATA])
    assert [Path(i.source_path).name for i in result.invoices] == ["boundary.xml", "invalid-values.xml", "missing-fields.xml", "valid.xml"]
    assert [Path(e.path).name for e in result.errors] == ["empty.xml", "malformed.xml"]


def test_empty_directory_and_generator_input(tmp_path):
    assert scan_paths(iter([tmp_path])).invoices == []
    assert scan_paths(iter([tmp_path])).errors == []


@pytest.mark.parametrize("ext", ["", ".", "bad/name", "bad\\name", "bad name", None])
def test_parser_registration_rejects_bad_extension(ext):
    with pytest.raises(ValueError):
        register_parser(ext, lambda data, **kw: Invoice())


def test_parser_registration_requires_callable():
    with pytest.raises(TypeError):
        register_parser("custom", None)


def test_blank_parser_exception_has_message(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError()
    monkeypatch.setitem(PARSER_REGISTRY, ".fail", fail)
    bad = tmp_path / "bad.fail"
    bad.write_bytes(b"x")
    assert scan_paths([bad]).errors[0].message == "RuntimeError"


def test_zip_output_independent_of_member_insertion_order(tmp_path):
    paths = []
    for idx, names in enumerate([['z.xml', 'a.xml'], ['a.xml', 'z.xml']]):
        path = tmp_path / f"{idx}.zip"
        with ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, (DATA / "valid.xml").read_bytes())
        paths.append(path)
    results = [scan_paths([p]) for p in paths]
    assert [[i.source_path.split('!')[1] for i in r.invoices] for r in results] == [['a.xml', 'z.xml']] * 2
    assert results[0].invoices[0].source_sha256 == results[1].invoices[0].source_sha256


def test_dedup_recomputes_after_membership_changes():
    first, second = load(), load()
    apply_dedup([first, second])
    assert second.is_duplicate
    apply_dedup(iter([second]))
    assert not second.is_duplicate and second.duplicate_of is None


def test_dedup_recomputes_after_identifier_changes():
    first, second = load(), load()
    apply_dedup([first, second])
    second.number = "00000009"
    assert apply_dedup([first, second]) == []
    assert not second.is_duplicate and second.duplicate_of is None


def test_code_only_invoices_cannot_be_deduplicated():
    records = [Invoice(code="001234567890"), Invoice(code="001234567890")]
    assert apply_dedup(records) == []
    assert all(i.dedup_key() is None for i in records)


@pytest.mark.parametrize("field,value", [("number", "１２３４５６７８"), ("code", "１２３４５６７８９０")])
def test_identifiers_require_ascii_digits(field, value):
    assert any(i.code == field.upper() + "_FORMAT" for i in validate_invoice(Invoice(**{field: value})).issues)


@pytest.mark.parametrize("issued,expected", [(date(2014,12,31), "DATE_OLD"), (date(2015,1,1), None), (date(2026,11,29), None), (date(2026,11,30), "DATE_FUTURE")])
def test_validation_date_boundary(issued, expected):
    issues = validate_invoice(Invoice(issue_date=issued), as_of=FIXED.date()).issues
    assert [i.code for i in issues] == ([expected] if expected else [])


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), 1.5])
def test_nonfinite_or_wrong_numeric_type_reports_issue(value):
    inv = Invoice(amount_excl_tax=value, tax_amount=Decimal(0), total_incl_tax=Decimal(1))
    assert any(i.code == "NUMERIC_INVALID" for i in validate_invoice(inv).issues)


def test_nonfinite_item_reports_field_without_crash():
    inv = Invoice(items=[InvoiceItem("bad", amount=Decimal("NaN"))])
    assert "items[1].amount" in validate_invoice(inv).issues[0].message


@pytest.mark.parametrize("writer", [write_csv, write_xlsx])
@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), "1.00"])
def test_export_bad_money_preserves_existing_file(tmp_path, writer, value):
    path = tmp_path / "existing"
    path.write_bytes(b"original")
    with pytest.raises(PiaojiaError, match="total_incl_tax"):
        writer([Invoice(total_incl_tax=value)], path)
    assert path.read_bytes() == b"original"


@pytest.mark.parametrize("text", ["=1+1", "+SUM(A1)", "-cmd", "@SUM(A1)", "\t=1", "  =1"])
def test_csv_neutralizes_formula_text(tmp_path, text):
    path = write_csv([Invoice(seller_name=text, total_incl_tax=Decimal("-1"))], tmp_path / "a.csv")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]['销售方名称'] == "'" + text
    assert rows[0]['价税合计'] == '-1.00'


@pytest.mark.parametrize("field,column", [("seller_name", "销售方名称"), ("invoice_type", "发票类型"), ("drawer", "开票人"), ("check_code", "校验码")])
def test_xlsx_strings_are_never_formulas(tmp_path, field, column):
    path = write_xlsx([Invoice(**{field: "=1+1"})], tmp_path / "a.xlsx")
    book = openpyxl.load_workbook(path)
    try:
        cell = book['发票台账'].cell(2, LEDGER_COLUMNS.index(column) + 1)
        assert cell.value == '=1+1' and cell.data_type == 's'
        assert all(c.data_type != 'f' for sheet in book for row in sheet for c in row)
    finally:
        book.close()


def test_csv_is_byte_repeatable_for_generator_input(tmp_path):
    first = write_csv(iter([load()]), tmp_path / 'a.csv').read_bytes()
    second = write_csv(iter([load()]), tmp_path / 'b.csv').read_bytes()
    assert first == second and first.startswith(b'\xef\xbb\xbf')


@pytest.mark.parametrize("writer", [write_csv, write_xlsx])
def test_empty_exports_have_headers_and_zero_totals(tmp_path, writer):
    path = tmp_path / ('empty.csv' if writer == write_csv else 'empty.xlsx')
    writer([], path)
    if writer == write_csv:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 1 and rows[0]['价税合计'] == '0.00'
    else:
        book = openpyxl.load_workbook(path)
        try:
            assert book['发票台账'].max_row == 2
            assert book['发票台账'].cell(2, LEDGER_COLUMNS.index('价税合计') + 1).value == 0
        finally:
            book.close()


def test_summary_tied_sellers_and_types_have_stable_order():
    records = [Invoice(seller_name=n, invoice_type=n, total_incl_tax=Decimal(1)) for n in ('z', 'a')]
    assert summarize(records) == summarize(reversed(records))
    assert [s[0] for s in summarize(records).by_seller] == ['a', 'z']
    assert list(summarize(records).by_type) == ['a', 'z']


@pytest.mark.parametrize("render", [render_report_md, render_report_html])
def test_reports_repeat_with_fixed_time(render):
    assert render([load()], generated_at=FIXED) == render(iter([load()]), generated_at=FIXED)
    assert '2026-11-29 00:00' in render([], generated_at=FIXED)


@pytest.mark.parametrize("template", ['{unknown}', '{', '{}', '{seller.missing}'])
def test_invalid_template_is_domain_error(template):
    inv = load()
    inv.source_path = str(DATA / 'valid.xml')
    with pytest.raises(PiaojiaError, match='模板'):
        plan_renames([inv], template=template)


@pytest.mark.parametrize("content", ['', 'wrong,header\na,b\n', 'src,dst\na,\n', 'src,dst\n,b\n'])
def test_invalid_undo_log_is_domain_error(tmp_path, content):
    path = tmp_path / 'bad.csv'
    path.write_text(content)
    with pytest.raises(PiaojiaError, match='日志'):
        undo_renames(path)


@pytest.mark.parametrize("port", ['0', '-1', '65536'])
def test_cli_invalid_port_is_readable_error(port, capsys):
    assert main(['serve', '--port', port]) == 1
    assert '端口' in capsys.readouterr().err


def test_cli_partial_failure_keeps_json_stdout_clean(tmp_path, capsys):
    assert main(['scan', str(DATA / 'valid.xml'), str(DATA / 'malformed.xml'), '--json']) == 0
    output = capsys.readouterr()
    assert len(json.loads(output.out)) == 1
    assert 'malformed.xml' in output.err and 'XML' in output.err


def test_cli_report_fixed_time(tmp_path):
    output = tmp_path / 'report.md'
    args = ['report', str(DATA / 'valid.xml'), '-o', str(output), '--generated-at', FIXED.isoformat()]
    assert main(args) == 0
    before = output.read_bytes()
    assert main(args) == 0
    assert output.read_bytes() == before


def test_demo_matches_checked_in_repeatable_output():
    first = subprocess.check_output([sys.executable, str(REPO / 'examples' / 'demo_v02.py')], cwd='/tmp')
    second = subprocess.check_output([sys.executable, str(REPO / 'examples' / 'demo_v02.py')], cwd=REPO)
    assert first == second == (DATA / 'repeatable-output.json').read_bytes()
    result = json.loads(first)
    assert result['count'] == 5 and result['duplicates'] == 1 and result['total'] == '105.00'


@pytest.mark.parametrize("field", ["number", "code", "buyer_tax_id", "seller_tax_id"])
@pytest.mark.parametrize("value", [0, 12345678, b"12345678", True])
def test_invalid_identifier_types_report_issues(field, value):
    inv = validate_invoice(Invoice(**{field: value}), as_of=FIXED.date())
    expected = "TAXID_FORMAT" if "tax_id" in field else field.upper() + "_FORMAT"
    assert any(issue.code == expected for issue in inv.issues)


@pytest.mark.parametrize("value", ["2026-11-29", 0, FIXED])
def test_invalid_date_type_reports_issue(value):
    inv = validate_invoice(Invoice(issue_date=value), as_of=FIXED.date())
    assert [issue.code for issue in inv.issues] == ["DATE_INVALID"]


@pytest.mark.parametrize("value", ["2026-11-29", 0, FIXED])
def test_invalid_reference_date_raises_clear_type_error(value):
    with pytest.raises(TypeError, match="as_of"):
        validate_invoice(Invoice(), as_of=value)


@pytest.mark.parametrize("value", [123, b"words", ["words"]])
def test_wrong_words_type_returns_unparsed_issue(value):
    assert parse_amount_in_words(value) is None
    inv = validate_invoice(Invoice(total_in_words=value, total_incl_tax=Decimal("1")))
    assert [issue.code for issue in inv.issues] == ["WORDS_UNPARSED"]


@pytest.mark.parametrize("ext", ["a\tb", "a\nb", "a\x00b", "a\x7fb", "a\u2003b"])
def test_parser_extensions_reject_control_and_whitespace(ext):
    with pytest.raises(ValueError):
        register_parser(ext, lambda data, **kw: Invoice())


@pytest.mark.parametrize("amount", ["1e309", "-1e309", "1e-400", "-1e-400"])
def test_xlsx_range_error_preserves_file_and_csv_retains_text(tmp_path, amount):
    inv = Invoice(total_incl_tax=Decimal(amount))
    path = tmp_path / "existing.xlsx"
    path.write_bytes(b"original")
    with pytest.raises(PiaojiaError, match="XLSX"):
        write_xlsx([inv], path)
    assert path.read_bytes() == b"original"
    csv_path = write_csv([inv], tmp_path / "ledger.csv")
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.DictReader(stream))["价税合计"] == f"{inv.total_incl_tax:.2f}"


def test_xlsx_total_overflow_rejected_before_save(tmp_path):
    records = [Invoice(total_incl_tax=Decimal("9e307")) for _ in range(2)]
    path = tmp_path / "ledger.xlsx"
    with pytest.raises(PiaojiaError, match="XLSX"):
        write_xlsx(records, path)
    assert not path.exists()


def test_xlsx_cell_values_are_repeatable(tmp_path):
    values = []
    for name in ("first.xlsx", "second.xlsx"):
        book = openpyxl.load_workbook(write_xlsx([load()], tmp_path / name))
        try:
            values.append({sheet.title: list(sheet.values) for sheet in book})
        finally:
            book.close()
    assert values[0] == values[1]


def test_cli_bad_fixed_time_is_usage_error(capsys):
    with pytest.raises(SystemExit) as error:
        main(["report", str(DATA / "valid.xml"), "-o", "unused.md", "--generated-at", "not-a-date"])
    assert error.value.code == 2
    assert "--generated-at" in capsys.readouterr().err


def test_path_stat_failure_keeps_valid_batch(monkeypatch):
    original = Path.exists
    def exists(path):
        if path.name == "denied.xml":
            raise PermissionError("stat denied")
        return original(path)
    monkeypatch.setattr(Path, "exists", exists)
    result = scan_paths([DATA / "denied.xml", DATA / "valid.xml"])
    assert len(result.invoices) == len(result.errors) == 1
    assert result.errors[0].message == "stat denied"


def test_bad_parser_result_is_diagnosed(tmp_path, monkeypatch):
    monkeypatch.setitem(PARSER_REGISTRY, ".custom", lambda data, **kw: object())
    path = tmp_path / "bad.custom"
    path.write_bytes(b"x")
    result = scan_paths([path, DATA / "valid.xml"])
    assert len(result.invoices) == len(result.errors) == 1
    assert result.errors[0].message == "解析器必须返回 Invoice"


@pytest.mark.parametrize("rule,sample", [
    ("private-key", b"-----BEGIN " + b"PRIVATE KEY-----"),
    ("github-token", b"ghp_" + b"A" * 36),
    ("aws-access-key", b"AKIA" + b"A" * 16),
    ("google-api-key", b"AIza" + b"A" * 35),
    ("slack-token", b"xoxb-" + b"A" * 20),
    ("openai-key", b"sk-proj-" + b"A" * 32),
    ("credential-url", b"https://" + b"user:abcdefgh@example.invalid"),
    ("high-entropy-credential", b'password="' + b"AbCdEf0123456789xyZY+/" + b'"'),
])
def test_secret_scan_detects_synthetic_signatures(rule, sample):
    spec = importlib.util.spec_from_file_location("secret_scan", REPO / "scripts" / "secret_scan.py")
    scanner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scanner)
    assert (2, rule) in list(scanner.findings(b"header\n" + sample))


def test_secret_scan_accepts_fixture_data():
    spec = importlib.util.spec_from_file_location("secret_scan", REPO / "scripts" / "secret_scan.py")
    scanner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scanner)
    assert list(scanner.findings((DATA / "valid.xml").read_bytes())) == []
