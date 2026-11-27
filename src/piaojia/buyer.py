"""Compare invoice buyer details with an expected reimbursement header."""

from .model import Invoice, Issue


def _norm_name(s: str) -> str:
    return "".join(s.split()).replace("（", "(").replace("）", ")").strip()


def check_buyer(inv: Invoice, *, name: str | None = None,
                tax_id: str | None = None) -> list[Issue]:
    issues = []
    if name is not None and _norm_name(inv.buyer_name or "") != _norm_name(name):
        issues.append(Issue(
            code="BUYER_MISMATCH", severity="error",
            message=f'购买方名称不符：应为「{name}」，票面为「{inv.buyer_name or "（空）"}」',
        ))
    if tax_id is not None and (inv.buyer_tax_id or "").upper() != tax_id.upper():
        issues.append(Issue(
            code="BUYER_MISMATCH", severity="error",
            message=f'购买方税号不符：应为「{tax_id}」，票面为「{inv.buyer_tax_id or "（空）"}」',
        ))
    return issues
