"""Parse invoice headers and line items from XML exports."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
import xml.etree.ElementTree as ET

from .errors import PiaojiaError
from .model import Invoice, InvoiceItem, Issue

_FIELDS = {
    "number": ("einvoicenumber", "invoicenumber", "fphm", "invoiceno", "fpnum"),
    "code": ("invoicecode", "fpdm", "code"),
    "issue_date": ("invoicedate", "issuedate", "requesttime", "kprq", "invoicingdate"),
    "buyer_name": ("buyername", "purchasename", "gmfmc"),
    "buyer_tax_id": ("buyeridnum", "buyertaxid", "buyeridnumber", "gmfnsrsbh"),
    "seller_name": ("sellername", "salename", "xsfmc"),
    "seller_tax_id": ("selleridnum", "sellertaxid", "selleridnumber", "xsfnsrsbh"),
    "amount_excl_tax": ("totalamwithouttax", "amountwithouttax", "totalamountwithouttax", "hjje"),
    "tax_amount": ("totaltaxam", "totaltaxamount", "hjse"),
    "total_incl_tax": ("totaltaxincludedamount", "totalamountwithtax", "totaltaxinamount", "jshj", "totaltax-includedamount"),
    "total_in_words": ("totaltaxincludedamountinchinese", "totalamountinchinese", "jshjdx", "totaltax-includedamountinchinese"),
    "check_code": ("checkcode", "jym"),
    "drawer": ("drawer", "invoicedrawer", "kpr"),
}
_ITEM_FIELDS = {
    "name": ("itemname", "goodsname", "spmc"),
    "spec": ("specification", "model", "ggxh"),
    "unit": ("unit", "dw"),
    "quantity": ("quantity", "count", "sl"),
    "unit_price": ("unprice", "unitprice", "dj"),
    "amount": ("amount", "je"),
    "tax_rate": ("taxrate", "rate", "slv"),
    "tax_amount": ("comtaxam", "taxamount", "se"),
}
_ITEM_CONTAINERS = {"issuiteminformation", "iteminformation", "item", "detail", "goodslist"}
_MONEY_FIELDS = {"amount_excl_tax", "tax_amount", "total_incl_tax"}


def _tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].replace("_", "").lower()


def _flat(element: ET.Element) -> dict[str, str]:
    fields = {}
    for child in element.iter():
        value = (child.text or "").strip()
        if value:
            fields.setdefault(_tag(child.tag), value)
    return fields


def _pick(fields: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    return next((fields[tag] for tag in candidates if tag in fields), None)


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        result = Decimal(re.sub(r"[,\s]", "", value))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def _date(value: str | None) -> date | None:
    if value:
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y%m%d", "%Y年%m月%d日"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
    return None


def _items(root: ET.Element, issues: list[Issue]) -> list[InvoiceItem]:
    items = []
    seen = set()

    def visit(element: ET.Element, in_item: bool = False) -> bool:
        in_item = in_item or _tag(element.tag) in _ITEM_CONTAINERS
        # Consume the smallest qualifying subtree, avoiding duplicate wrapper rows.
        has_child_item = False
        for child in element:
            has_child_item = visit(child, in_item) or has_child_item
        if has_child_item:
            return True
        fields = _flat(element)
        name = _pick(fields, _ITEM_FIELDS["name"] + (("name",) if in_item else ()))
        if not name or not any(tag in fields for tag in _ITEM_FIELDS["amount"] + _ITEM_FIELDS["quantity"]):
            return False
        values = {field: _pick(fields, tags) for field, tags in _ITEM_FIELDS.items()}
        values["name"] = name
        for field in ("quantity", "unit_price", "amount", "tax_rate", "tax_amount"):
            raw = values[field]
            values[field] = _decimal(raw)
            if raw is not None and values[field] is None:
                issues.append(Issue("warning", "XML_VALUE_INVALID",
                                    f"明细 {name} 的 {field} 无效"))
        key = tuple(values.values())
        if key not in seen:
            items.append(InvoiceItem(**values))
            seen.add(key)
        return True

    visit(root)
    return items


def _detect_type(root: ET.Element) -> tuple[str, str | None]:
    snippets = [text.strip() for text in root.itertext() if text.strip()]
    text = " ".join(snippets)
    if "数电" in text or "全电" in text:
        for kind in ("专用", "普通"):
            if kind in text:
                raw = next(part for part in snippets if "数电" in part or "全电" in part)
                return f"数电票（增值税{kind}发票）", raw
    for label in ("电子发票（增值税专用发票）", "增值税专用发票",
                  "电子发票（增值税普通发票）", "增值税普通发票"):
        if label in text:
            return label, next((part for part in snippets if label in part), label)
    if "机动车" in text:
        return "机动车销售统一发票", next(part for part in snippets if "机动车" in part)
    return "其他", None


def parse_xml_bytes(data: bytes, *, source_path: str) -> Invoice:
    """Read available invoice fields; reject undecodable or malformed XML."""
    try:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
            raise PiaojiaError("XML 不支持 DTD 或实体声明")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError, ValueError) as exc:
        raise PiaojiaError("不是有效的 XML 文件") from exc
    fields = _flat(root)
    invoice = Invoice(source_path=source_path, source_format="xml")
    for field, candidates in _FIELDS.items():
        value = _pick(fields, candidates)
        if value is not None:
            if field in _MONEY_FIELDS:
                value = _decimal(value)
            elif field == "issue_date":
                value = _date(value)
            if value is None:
                invoice.issues.append(Issue("warning", "XML_VALUE_INVALID", f"XML 字段 {field} 无效"))
            setattr(invoice, field, value)
    invoice.invoice_type, invoice.invoice_type_raw = _detect_type(root)
    invoice.items = _items(root, invoice.issues)
    missing = [field for field in ("number", "issue_date", "total_incl_tax")
               if getattr(invoice, field) in (None, "")]
    if missing:
        invoice.issues.append(Issue("warning", "XML_PARTIAL", "XML 缺少有效字段：" + "、".join(missing)))
    return invoice
