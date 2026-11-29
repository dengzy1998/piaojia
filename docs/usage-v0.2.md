# piaojia v0.2: dependable local workflows

This guide supplements [the complete CLI reference](usage.md),
[format coverage](formats.md), and [validation codes](validation.md).
Python 3.10+ is required. All examples use synthetic fixtures and local files.

## Clean checkout and deterministic demo

```bash
git clone https://github.com/dengzy1998/piaojia.git
cd piaojia
python3 examples/demo_v02.py > /tmp/piaojia-demo.json
cmp /tmp/piaojia-demo.json tests/data/v02/repeatable-output.json
```

The demo needs only Python's standard library, no installation, network, private
invoices, or optional libraries. It scans valid, missing-field, invalid-value,
malformed, empty and boundary fixtures, validates with a fixed reference date,
adds a duplicate, exports CSV, and renders Markdown at a fixed timestamp. Expected:
5 records, 1 duplicate, total 105.00; empty and malformed XML are per-file errors.
Output includes all rows, diagnostics, CSV and report. Source labels are relative
fixture names so output is independent of checkout location. It uses a temporary
output directory and leaves the inputs unchanged.

For the installed CLI and full test suite:

```bash
python3 -m pip install -e '.[full]'
python3 -m pip install pytest
pytest -q
python3 scripts/secret_scan.py
```

PDF needs `piaojia[pdf]`, XLSX needs `piaojia[xlsx]`, and image QR needs
`piaojia[image]`. Core XML/OFD, CSV and reports require no optional libraries.

## Python API

```python
from datetime import date, datetime
from pathlib import Path
from piaojia import scan_paths, validate_invoice, apply_dedup
from piaojia.export import summarize, write_csv, write_xlsx
from piaojia.report import render_report_md

result = scan_paths([Path('tests/data/v02/valid.xml')])
for error in result.errors:
    print(error.path, error.message)
for skipped in result.skipped:
    print(skipped.path, skipped.reason)
for invoice in result.invoices:
    validate_invoice(invoice, as_of=date(2026, 11, 29))
    for issue in invoice.issues:
        print(issue.severity, issue.code, issue.message)
apply_dedup(result.invoices)
summary = summarize(result.invoices)
write_csv(result.invoices, 'ledger.csv')
# write_xlsx(result.invoices, 'ledger.xlsx')  # optional openpyxl
report = render_report_md(result.invoices,
                          generated_at=datetime(2026, 11, 29, 0, 0))
Path('report.md').write_text(report, encoding='utf-8')
```

- `scan_paths(paths, recursive=True)` accepts an iterable of path strings or
  `PathLike` objects. Pass `[path]`, not a bare string or `Path`. It returns a
  `ScanResult` with `invoices`, `errors` (`path`, `message`) and `skipped`
  (`path`, `reason`). Each bad member, including an empty/NUL path, is reported
  without abandoning the rest. `[]` or an empty directory returns empty lists.
  Directory entries and ZIP members are sorted; the order of explicit input
  paths is preserved. Nested ZIPs are skipped. File hashes cover the input bytes.
  Custom parsers registered with `piaojia.scan.register_parser(ext, fn)` must be
  callable, accept `(data, *, source_path)` and return an `Invoice`. Extensions
  are case-insensitive, with an optional leading dot; whitespace, controls and
  path separators are rejected. Parser failures and filesystem inspection errors
  are retained as per-file errors.
- `parse_xml_bytes(data, source_path=...)` accepts bytes. Syntax/encoding failures
  raise `PiaojiaError`. DTD/entity declarations are rejected; invoices do not need
  them. Missing fields remain empty/`None`, with `XML_PARTIAL` listing missing
  number, date or inclusive total. Present but invalid date/money values become
  `None` with `XML_VALUE_INVALID`; item diagnostics name the item and field.
  Blank tags count as missing. Warnings retain the usable portion of the invoice.
- `Invoice`/`InvoiceItem` are mutable dataclasses. Money, quantity and rates must
  be finite `Decimal` values or `None`, never floats, numeric strings, NaN or
  infinity. Missing money differs from zero; negative credit amounts are allowed.
  Identifiers are strings so leading zeros survive. Validation requires ASCII
  digits for invoice code/number; wrong identifier types produce format issues.
  `issue_date` and `as_of` require `datetime.date`, excluding `datetime.datetime`.
  Wrong invoice date types produce `DATE_INVALID`; a wrong `as_of` raises
  `TypeError`. Construct money with `Decimal('1.23')`.
- `validate_invoice(invoice, as_of=None)` mutates and returns the same invoice.
  Numeric type/nonfinite problems produce `NUMERIC_INVALID` errors instead of
  unsafe arithmetic. Date checks use `as_of`, defaulting to the local current
  date. Issues are appended once per `(code, message)`; validation does not remove
  old issues after edits. Reparse or clear issues when validating edited data.
- `apply_dedup(iterable)` mutates duplicate flags and returns groups. Every call
  clears old flags, including former singletons. A code without a number cannot
  identify an invoice. Complete records and format richness choose the canonical
  record; equal scores preserve the first input. Use a stable input order.
- `summarize(iterable)` counts every record and records with error issues, while
  excluding duplicates from monetary sums and type/month/seller groupings.
  Types/months sort lexically; sellers sort by descending total then name.
  Summary and export reject invalid money with `PiaojiaError`.
  Validation diagnoses common field errors but does not coerce them into correct
  values. Correct invalid dataclass fields before exporting or rendering reports.
- `render_report_md` and `render_report_html` accept the same `generated_at`
  datetime keyword. Omit it for the existing local wall-clock behavior. Reports
  show all detail rows and exclude duplicates from totals.

## CLI

```bash
piaojia scan tests/data/v02 --json > scan.json
piaojia export tests/data/v02/valid.xml -o ledger.csv
piaojia export tests/data/v02/valid.xml -o ledger.xlsx --include-duplicates
piaojia report tests/data/v02/valid.xml -o report.md \
  --generated-at 2026-11-29T00:00:00
piaojia rename tests/data/v02/valid.xml --template '{date}_{number}'
piaojia serve --host 127.0.0.1 --port 8765
```

`scan`, `export`, `rename`, `report`, `printpack`, and `serve` retain the v0.1
arguments; `report --generated-at ISO_DATETIME` fixes the display timestamp.
Ports must be 1..65535. Rename remains a dry run until `--apply`; invalid templates
and malformed undo-log columns/empty paths produce readable domain errors.

Exit status is 0 for completed commands (including partial batches and validation
issues), 1 for operational failure, and 2 for argparse usage errors. If all
supported inputs fail parsing, the CLI returns 1. Empty directories and batches
with only unsupported files remain successful empty scans. Partial parse failures
are printed to stderr with paths; `scan --json` stdout remains a JSON array.
Use the Python API to enforce a stricter policy based on `errors` or issue severity.
Validation issues are not a truth/authenticity determination.

## Export contract

CSV and XLSX use the ordered columns in `piaojia.export.LEDGER_COLUMNS` and finish
with a nonduplicate totals row. `include_duplicates=False` is the default; opting
in includes duplicate detail rows but never double-counts the totals. Empty input
still writes headers and zero totals. Caller supplies an existing parent directory;
writers return the output `Path` and overwrite an existing output.

CSV is UTF-8 with BOM, uses standard CSV quoting and CRLF row separators, writes
missing values as empty fields, ISO dates, and money rounded/formatted to two
decimals using Python's Decimal context. Numeric negative amounts remain numeric.
Text starting with `=`, `+`, `-` or `@` after whitespace receives a leading
apostrophe to reduce spreadsheet formula interpretation. This intentionally
changes that CSV text representation. CSV carries no type metadata: import code,
number and tax-ID columns as text in spreadsheet tools to preserve leading zeros.

XLSX contains `发票台账` and `汇总` sheets. All string cells are explicitly text,
including untrusted names, type labels and check codes; formulas are never inferred.
Money cells use Excel numeric values and two-decimal display. Excel floating-point
precision cannot preserve arbitrarily large/high-precision Decimals; use CSV for
two-decimal text without float conversion. XLSX rejects amounts (including
aggregates) that overflow float or underflow to zero, with a `PiaojiaError`
recommending CSV. CSV still rounds sub-cent values to two decimals. Arithmetic
uses the active Decimal context; extreme exponents or custom traps may raise
Decimal exceptions. Export numeric preflight runs before opening the
output, so bad money cannot truncate an existing file. I/O failures are not atomic
and may leave a partial output; write to a caller-owned temporary path if needed.

## Reproducibility and limitations

The same ordered records and Decimal context produce identical CSV bytes. Fixed
`generated_at` yields identical report text; fixed `as_of` stabilizes date checks.
For portable output also normalize `source_path`, as the demo does. XLSX contents
are repeatable at the cell level, but ZIP/workbook timestamps make raw XLSX bytes
nonreproducible. Live web scan IDs and upload temporary paths are also variable.
Optional parser/library versions can affect parsing. No lockfile or cross-version
binary reproducibility is promised.

No OCR or authenticity verification is added. ZIP/OFD/XML processing has no new
resource quotas; process untrusted large files with external memory/time limits.
The web service remains a local convenience without authentication or persistent
storage. The offline secret check scans tracked and unignored working-tree files
for common token/key signatures and high-entropy credential assignments; it does
not audit git history or guarantee detection of arbitrary secrets.
