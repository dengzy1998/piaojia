from dataclasses import replace
import hashlib
from zipfile import ZipFile

import pytest

from fixtures import ofd_invoice, ofd_with_attachment, xml_digital_invoice
from piaojia import ScanResult, apply_dedup, find_duplicates, scan_paths
from piaojia.dedup import find_exact_file_duplicates
from piaojia.extract_text import extract_from_text
from piaojia.model import Invoice, InvoiceItem
from piaojia.parse_ofd import parse_ofd_bytes
from piaojia.parse_xml import parse_xml_bytes
from piaojia.scan import PARSER_REGISTRY, register_parser


def representations():
    xml = parse_xml_bytes(xml_digital_invoice(), source_path="a.xml")
    ofd = parse_ofd_bytes(ofd_with_attachment(), source_path="b.ofd")
    pdf = Invoice(number=xml.number, source_format="pdf", source_path="c.pdf",
                  buyer_name=xml.buyer_name, total_incl_tax=xml.total_incl_tax)
    return xml, ofd, pdf


def test_formats_share_group_and_xml_is_canonical():
    xml, ofd, pdf = representations()
    group, = find_duplicates([ofd, pdf, xml])
    assert group.key == xml.dedup_key()
    assert group.canonical is xml
    assert group.duplicates == [ofd, pdf]


def test_apply_marks_duplicates():
    xml, ofd, pdf = representations()
    group, = apply_dedup([xml, ofd, pdf])
    assert group.canonical is xml
    assert not xml.is_duplicate and xml.duplicate_of is None
    for duplicate in (ofd, pdf):
        assert duplicate.is_duplicate
        assert duplicate.duplicate_of == "a.xml"


def test_canonical_stale_flags_cleared():
    xml, ofd, _ = representations()
    xml.is_duplicate, xml.duplicate_of = True, "old.xml"
    apply_dedup([ofd, xml])
    assert not xml.is_duplicate
    assert xml.duplicate_of is None


def test_keyless_invoices_not_grouped():
    assert find_duplicates([Invoice(), Invoice()]) == []


def test_singletons_not_grouped():
    assert find_duplicates([Invoice(number="12345678"), Invoice(number="87654321")]) == []


def test_code_is_part_of_key():
    assert find_duplicates([Invoice(code="a", number="12345678"), Invoice(code="b", number="12345678")]) == []


def test_richer_image_can_beat_sparse_xml():
    sparse = Invoice(number="12345678", source_format="xml")
    rich = Invoice(number="12345678", source_format="image", items=[InvoiceItem("a"), InvoiceItem("b")])
    assert find_duplicates([sparse, rich])[0].canonical is rich


@pytest.mark.parametrize("higher,lower", [("xml", "ofd"), ("ofd", "pdf"), ("pdf", "image")])
def test_format_rank_breaks_ties(higher, lower):
    first = Invoice(number="12345678", source_format=lower)
    second = Invoice(number="12345678", source_format=higher)
    assert find_duplicates([first, second])[0].canonical is second


def test_equal_score_prefers_first_and_keeps_duplicate_order():
    invoices = [Invoice(number="12345678", source_path=str(i)) for i in range(3)]
    group, = find_duplicates(iter(invoices))
    assert group.canonical is invoices[0]
    assert group.duplicates == invoices[1:]


def test_empty_string_fields_count_as_non_none():
    first = Invoice(number="12345678")
    second = replace(first, code=None, buyer_name="")
    assert find_duplicates([first, second])[0].canonical is second


def test_exact_file_duplicates_skip_empty_hashes():
    first = Invoice(number="12345678", source_sha256="abc")
    second = Invoice(number="87654321", source_sha256="abc")
    group, = find_exact_file_duplicates([first, Invoice(), second, Invoice()])
    assert group.key == "abc"
    assert group.canonical is first
    assert group.duplicates == [second]


def test_scan_mixed_batch_continues_and_dispatches(tmp_path):
    (tmp_path / "a.xml").write_bytes(xml_digital_invoice())
    (tmp_path / "b.ofd").write_bytes(ofd_invoice())
    (tmp_path / "c.txt").write_text("junk")
    (tmp_path / "d.xml").write_bytes(b"<broken")
    with ZipFile(tmp_path / "e.zip", "w") as archive:
        archive.writestr("f.xml", xml_digital_invoice())
    result = scan_paths([tmp_path])
    assert isinstance(result, ScanResult)
    assert len(result.invoices) == 3
    assert len(result.skipped) == len(result.errors) == 1
    assert [inv.source_format for inv in result.invoices] == ["xml", "ofd", "xml"]
    assert result.invoices[2].source_path.endswith("e.zip!f.xml")
    assert all(inv.source_sha256 for inv in result.invoices)
    assert result.invoices[0].source_sha256 == hashlib.sha256(xml_digital_invoice()).hexdigest()
    assert result.skipped[0].reason == "暂不支持的格式"
    assert result.errors[0].path.endswith("d.xml")
    assert all(not inv.is_duplicate for inv in result.invoices)
    assert all(not inv.issues for inv in result.invoices)


def test_missing_path(tmp_path):
    missing = tmp_path / "missing"
    result = scan_paths([missing])
    assert result.errors[0].path == str(missing)
    assert result.errors[0].message == "路径不存在"


def test_recursive_flag_and_sorted_walk(tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    for path in (tmp_path / "z.xml", tmp_path / "a.xml", child / "c.xml"):
        path.write_bytes(xml_digital_invoice())
    shallow = scan_paths([tmp_path], recursive=False)
    assert [inv.source_path for inv in shallow.invoices] == [str(tmp_path / "a.xml"), str(tmp_path / "z.xml")]
    assert len(scan_paths([tmp_path]).invoices) == 3


def test_single_file_uppercase_suffix(tmp_path):
    path = tmp_path / "invoice.XML"
    path.write_bytes(xml_digital_invoice())
    assert len(scan_paths([path]).invoices) == 1


def test_zip_skips_directories_and_nested_archives(tmp_path):
    path = tmp_path / "data.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("folder/", "")
        archive.writestr("folder/nested.ZIP", b"junk")
        archive.writestr("folder/unknown.txt", "junk")
        archive.writestr("folder/good.xml", xml_digital_invoice())
        archive.writestr("folder/bad.xml", b"<broken")
    result = scan_paths([path])
    assert len(result.invoices) == 1
    assert len(result.skipped) == 2
    assert len(result.errors) == 1
    assert "!folder/bad.xml" in result.errors[0].path


def test_corrupt_zip_is_batch_error(tmp_path):
    path = tmp_path / "bad.zip"
    path.write_bytes(b"junk")
    result = scan_paths([path])
    assert len(result.errors) == 1
    assert result.errors[0].path == str(path)


def test_registered_parser_receives_bytes_and_keyword_path(tmp_path, monkeypatch):
    monkeypatch.setattr("piaojia.scan.PARSER_REGISTRY", dict(PARSER_REGISTRY))
    calls = []

    def parser(data, *, source_path):
        calls.append((data, source_path))
        return Invoice(source_path=source_path, source_format="custom")

    register_parser(".CUSTOM", parser)
    path = tmp_path / "a.custom"
    path.write_bytes(b"hello")
    result = scan_paths([path])
    assert calls == [(b"hello", str(path))]
    assert result.invoices[0].source_sha256 == hashlib.sha256(b"hello").hexdigest()


def test_unexpected_parser_exception_continues(tmp_path, monkeypatch):
    def parser(data, *, source_path):
        raise RuntimeError("parser failed")

    monkeypatch.setitem(PARSER_REGISTRY, ".fail", parser)
    bad = tmp_path / "a.fail"
    bad.write_bytes(b"junk")
    good = tmp_path / "b.xml"
    good.write_bytes(xml_digital_invoice())
    result = scan_paths([bad, good])
    assert result.errors[0].message == "parser failed"
    assert len(result.invoices) == 1


def test_empty_input():
    assert scan_paths([]) == ScanResult()
