"""Compose the first page of invoice PDFs onto printable A4 sheets."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from typing import Iterable

from .errors import PiaojiaError


_A4_WIDTH = 595.27
_A4_HEIGHT = 841.89
_MARGIN = 36.0
_GAP = 18.0


def _slots(per_page: int) -> list[tuple[float, float, float, float]]:
    """Return slot rectangles in visual reading order (left-to-right, top-to-bottom)."""
    available_width = _A4_WIDTH - 2 * _MARGIN
    available_height = _A4_HEIGHT - 2 * _MARGIN
    if per_page == 1:
        return [(_MARGIN, _MARGIN, available_width, available_height)]
    if per_page == 2:
        slot_height = (available_height - _GAP) / 2
        bottom = (_MARGIN, _MARGIN, available_width, slot_height)
        top = (_MARGIN, _MARGIN + slot_height + _GAP, available_width, slot_height)
        return [top, bottom]
    slot_width = (available_width - _GAP) / 2
    slot_height = (available_height - _GAP) / 2
    left = _MARGIN
    right = _MARGIN + slot_width + _GAP
    bottom = _MARGIN
    top = _MARGIN + slot_height + _GAP
    return [
        (left, top, slot_width, slot_height),
        (right, top, slot_width, slot_height),
        (left, bottom, slot_width, slot_height),
        (right, bottom, slot_width, slot_height),
    ]


def merge_invoice_pdfs(
    pdf_paths: Iterable[str | Path],
    out_path: str | Path,
    *,
    per_page: int = 1,
) -> tuple[Path, list[str]]:
    """Merge readable invoices into A4 sheets, using the first page of each PDF."""
    if per_page not in (1, 2, 4):
        raise ValueError("per_page must be 1, 2, or 4")
    try:
        from pypdf import PdfReader, PdfWriter, Transformation
        from pypdf._page import PageObject
    except ImportError as exc:
        raise PiaojiaError("合并 PDF 需要 pypdf，请安装 piaojia[pdf]") from exc

    out_path = Path(out_path)
    warnings: list[str] = []
    writer = PdfWriter()
    slots = _slots(per_page)
    readable_pages = []

    with ExitStack() as stack:
        for input_path in pdf_paths:
            try:
                path = Path(input_path)
                if path.suffix.lower() != ".pdf":
                    warnings.append(f"{path.name}: 不是可读的 PDF，已跳过")
                    continue
                stream = stack.enter_context(path.open("rb"))
                reader = PdfReader(stream)
                page = reader.pages[0]
                left = float(page.mediabox.left)
                bottom = float(page.mediabox.bottom)
                width = float(page.mediabox.width)
                height = float(page.mediabox.height)
                # Force content parsing here so malformed pages are skipped with a warning.
                contents = page.get_contents()
                if contents is not None:
                    contents.get_data()
                if width <= 0 or height <= 0:
                    raise ValueError("invalid page size")
                readable_pages.append((path, page, left, bottom, width, height))
            except Exception:
                name = Path(input_path).name
                warnings.append(f"{name}: 不是可读的 PDF，已跳过")

        if not readable_pages:
            raise PiaojiaError("没有可合并的 PDF 发票")

        for start in range(0, len(readable_pages), per_page):
            page_batch = readable_pages[start:start + per_page]
            output_page = PageObject.create_blank_page(None, _A4_WIDTH, _A4_HEIGHT)
            for source, slot in zip(page_batch, slots):
                path, source_page, source_left, source_bottom, source_width, source_height = source
                slot_x, slot_y, slot_width, slot_height = slot
                scale = min(slot_width / source_width, slot_height / source_height)
                tx = slot_x + (slot_width - source_width * scale) / 2 - source_left * scale
                ty = slot_y + (slot_height - source_height * scale) / 2 - source_bottom * scale
                try:
                    output_page.merge_transformed_page(
                        source_page,
                        Transformation().scale(scale).translate(tx, ty),
                    )
                except Exception as exc:
                    raise PiaojiaError(f"无法合并 PDF 发票：{path.name}") from exc
            writer.add_page(output_page)

    with out_path.open("wb") as stream:
        writer.write(stream)
    return out_path, warnings
