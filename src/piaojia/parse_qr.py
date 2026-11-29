"""Parse invoice QR payloads and decode invoice QR codes from images."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

from .errors import PiaojiaError
from .model import Invoice, Issue

_INVOICE_TYPES = {
    "04": "增值税专用发票",
    "10": "增值税普通发票",
    "31": "电子发票（增值税专用发票）",
    "32": "电子发票（增值税普通发票）",
    "01": "增值税专用发票",
    "02": "增值税普通发票",
    "03": "机动车销售统一发票",
    "11": "增值税普通发票",
    "14": "通行费发票",
    "15": "二手车销售统一发票",
}


def parse_qr_payload(payload: str) -> Invoice | None:
    """Parse the standard comma-separated invoice fields carried by a QR code."""
    if not isinstance(payload, str):
        return None
    try:
        fields = payload.split(",")
        if len(fields) < 7 or fields[0] != "01":
            return None
        type_code, code, number, amount_raw, date_raw, check_code = fields[1:7]
        if re.fullmatch(r"(?:[0-9]{8}|[0-9]{20})", number) is None:
            return None
        amount = Decimal(amount_raw)
        if not amount.is_finite():
            return None
        issue_date = datetime.strptime(date_raw, "%Y%m%d").date()
    except (InvalidOperation, ValueError, TypeError):
        return None

    invoice = Invoice(
        invoice_type=_INVOICE_TYPES.get(type_code, "其他"),
        code=code or None,
        number=number,
        amount_excl_tax=amount,
        issue_date=issue_date,
        check_code=check_code,
        source_format="qr",
    )
    invoice.issues.append(Issue(
        "warning",
        "QR_PARTIAL",
        "二维码仅包含部分字段（号码/金额/日期/校验码后六位）",
    ))
    return invoice


def parse_image_bytes(data: bytes, *, source_path: str) -> Invoice:
    """Decode a QR invoice from an image, if one is present."""
    try:
        import zxingcpp
        from PIL import Image
    except ImportError as exc:
        raise PiaojiaError(
            '未安装图片解析依赖，无法读取图片。请先执行：pip install "piaojia[image]"'
        ) from exc

    try:
        with Image.open(BytesIO(data)) as opened:
            image = opened.convert("RGB")
    except Exception as exc:
        raise PiaojiaError("不是有效的图片文件") from exc

    for result in zxingcpp.read_barcodes(image):
        text = result if isinstance(result, str) else getattr(result, "text", None)
        if not isinstance(text, str):
            continue
        invoice = parse_qr_payload(text)
        if invoice:
            invoice.source_format = "image"
            invoice.source_path = source_path
            return invoice

    invoice = Invoice(source_format="image", source_path=source_path)
    invoice.issues.append(Issue(
        "error",
        "IMAGE_NO_QR",
        "图片中未识别到发票二维码；扫描件全文识别需要 OCR，本工具不内置 OCR",
    ))
    return invoice


def _parse_image_for_scan(data: bytes, *, source_path: str) -> Invoice:
    return parse_image_bytes(data, source_path=source_path)


from piaojia.scan import register_parser

for _extension in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
    register_parser(_extension, _parse_image_for_scan)
