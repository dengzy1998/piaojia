"""Find duplicate invoices and prefer the most complete representation."""

from dataclasses import dataclass
from collections.abc import Iterable

from .model import Invoice


@dataclass
class DupGroup:
    key: tuple | str
    canonical: Invoice
    duplicates: list[Invoice]


def _richness(invoice: Invoice) -> int:
    fields = ("code", "issue_date", "buyer_name", "buyer_tax_id", "seller_name",
              "seller_tax_id", "amount_excl_tax", "tax_amount", "total_incl_tax",
              "total_in_words", "check_code")
    return (sum(getattr(invoice, field) is not None for field in fields)
            + len(invoice.items) * 2
            + {"xml": 3, "ofd": 2, "pdf": 1, "image": 0}.get(invoice.source_format, 0))


def _groups(invoices: Iterable[Invoice], key_fn) -> list[DupGroup]:
    grouped = {}
    for invoice in invoices:
        key = key_fn(invoice)
        if key is not None and key != "":
            grouped.setdefault(key, []).append(invoice)
    result = []
    for key, members in grouped.items():
        if len(members) > 1:
            canonical_index = max(range(len(members)), key=lambda i: _richness(members[i]))
            result.append(DupGroup(key, members[canonical_index],
                                   [inv for i, inv in enumerate(members) if i != canonical_index]))
    return result


def find_duplicates(invoices: Iterable[Invoice]) -> list[DupGroup]:
    return _groups(invoices, lambda inv: inv.dedup_key())


def find_exact_file_duplicates(invoices: Iterable[Invoice]) -> list[DupGroup]:
    return _groups(invoices, lambda inv: inv.source_sha256)


def apply_dedup(invoices: Iterable[Invoice]) -> list[DupGroup]:
    invoices = list(invoices)
    for invoice in invoices:
        invoice.is_duplicate = False
        invoice.duplicate_of = None
    groups = find_duplicates(invoices)
    for group in groups:
        group.canonical.is_duplicate = False
        group.canonical.duplicate_of = None
        for duplicate in group.duplicates:
            duplicate.is_duplicate = True
            duplicate.duplicate_of = group.canonical.source_path
    return groups
