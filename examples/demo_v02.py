"""Deterministic, offline stdlib-only demo, runnable without installation."""

from dataclasses import replace
from datetime import date, datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from piaojia import apply_dedup, scan_paths, validate_invoice
from piaojia.export import summarize, write_csv
from piaojia.report import render_report_md


def demo():
    fixtures = REPO / "tests" / "data" / "v02"
    result = scan_paths([fixtures])
    # Use portable source labels so clean checkouts in different paths agree.
    for invoice in result.invoices:
        invoice.source_path = Path(invoice.source_path).name
        validate_invoice(invoice, as_of=date(2026, 11, 29))
    original = next(inv for inv in result.invoices if inv.source_path == "valid.xml")
    result.invoices.append(replace(original, source_path="valid-copy.xml", issues=list(original.issues)))
    apply_dedup(result.invoices)
    summary = summarize(result.invoices)
    with TemporaryDirectory(prefix="piaojia-demo-") as folder:
        csv_path = write_csv(result.invoices, Path(folder) / "ledger.csv")
        ledger = csv_path.read_bytes().decode("utf-8-sig")
    return {
        "count": summary.total_count,
        "duplicates": summary.duplicate_count,
        "total": str(summary.sum_total),
        "errors": [{"path": Path(error.path).name, "message": error.message} for error in result.errors],
        "rows": [inv.to_row() for inv in result.invoices],
        "ledger": ledger,
        "report": render_report_md(result.invoices, generated_at=datetime(2026, 11, 29, 0, 0)),
    }


if __name__ == "__main__":
    print(json.dumps(demo(), ensure_ascii=False, default=str, sort_keys=True, indent=2))
