"""Core invoice data models."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class Issue:
    severity: str
    code: str
    message: str


@dataclass
class InvoiceItem:
    name: str
    spec: str | None = None
    unit: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_rate: Decimal | None = None


@dataclass
class Invoice:
    invoice_type: str = "其他"
    invoice_type_raw: str | None = None
    code: str | None = None
    number: str = ""
    issue_date: date | None = None
    buyer_name: str | None = None
    buyer_tax_id: str | None = None
    seller_name: str | None = None
    seller_tax_id: str | None = None
    amount_excl_tax: Decimal | None = None
    tax_amount: Decimal | None = None
    total_incl_tax: Decimal | None = None
    total_in_words: str | None = None
    check_code: str | None = None
    machine_no: str | None = None
    drawer: str | None = None
    payee: str | None = None
    reviewer: str | None = None
    items: list[InvoiceItem] = field(default_factory=list)
    source_path: str = ""
    source_format: str = ""
    parse_method: str | None = None
    source_sha256: str = ""
    issues: list[Issue] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of: str | None = None

    def dedup_key(self) -> tuple | None:
        if not self.number:
            return None
        if self.code:
            return ("code", self.code, self.number)
        if self.number and len(self.number) == 20:
            return ("digital", self.number)
        if self.number:
            return ("num", self.number)
        return None

    @property
    def is_digital(self) -> bool:
        return len(self.number) == 20 or "数电" in self.invoice_type

    def to_row(self) -> dict:
        return {
            "发票类型": self.invoice_type,
            "发票代码": self.code or "",
            "发票号码": self.number,
            "开票日期": self.issue_date.isoformat() if self.issue_date else "",
            "购买方名称": self.buyer_name or "",
            "购买方税号": self.buyer_tax_id or "",
            "销售方名称": self.seller_name or "",
            "销售方税号": self.seller_tax_id or "",
            "金额（不含税）": self.amount_excl_tax,
            "税额": self.tax_amount,
            "价税合计": self.total_incl_tax,
            "大写金额": self.total_in_words or "",
            "校验码": self.check_code or "",
            "开票人": self.drawer or "",
            "校验结果": ";".join(issue.code for issue in self.issues) or "通过",
            "重复": "是" if self.is_duplicate else "",
            "来源格式": self.source_format,
            "来源文件": self.source_path,
        }
