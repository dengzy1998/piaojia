"""Invoice data models, parsing, scanning, validation, and deduplication."""

from .dedup import apply_dedup, find_duplicates
from .errors import PiaojiaError
from .extract_text import extract_from_text
from .model import Invoice, InvoiceItem, Issue
from .parse_xml import parse_xml_bytes
from .scan import ScanResult, scan_paths
from .validate import parse_amount_in_words, validate_invoice

__version__ = "0.2.0"

__all__ = [
    "Invoice", "InvoiceItem", "Issue", "PiaojiaError", "__version__",
    "validate_invoice", "parse_amount_in_words", "extract_from_text", "parse_xml_bytes",
    "scan_paths", "ScanResult", "apply_dedup", "find_duplicates",
]
