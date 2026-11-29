"""Plan, apply, and undo invoice file renames with CSV audit logs."""

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import shutil
from typing import Iterable

from .errors import PiaojiaError
from .model import Invoice


DEFAULT_TEMPLATE = "{date}_{seller}_{total}元_{number}"
# Ordered fragment requirements: the more specific digital types match first.
TYPE_SHORT = {
    ("数电", "专用"): "数电专票",
    ("数电", "普通"): "数电普票",
    ("专用",): "专票",
    ("普通",): "普票",
    (): "其他",
}


def sanitize(name: str) -> str:
    """Replace forbidden/control characters, remove whitespace, and limit length."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f-\x9f]', "_", name)
    return "".join(name.split())[:110]


@dataclass
class RenameOp:
    src: Path
    dst: Path
    invoice: Invoice | None
    reason: str | None


def _free_destination(dst: Path, src: Path, reserved: set[Path]) -> Path:
    candidate = dst
    suffix = 2
    while (candidate.resolve() in reserved or
           (candidate.exists() and candidate.resolve() != src.resolve()) or
           candidate.is_symlink()):
        candidate = dst.with_name(f"{dst.stem}_{suffix}{dst.suffix}")
        suffix += 1
    return candidate


def plan_renames(invoices: Iterable[Invoice], *, template: str = DEFAULT_TEMPLATE,
                 archive_by_month: bool = False) -> list[RenameOp]:
    """Build a collision-free plan without modifying any files."""
    ops = []
    reserved: set[Path] = set()
    for inv in invoices:
        src = Path(inv.source_path)
        reason = None
        if "!" in str(src):
            reason = "压缩包内文件不支持重命名"
        elif not inv.number:
            reason = "缺少发票号码"
        elif not src.is_file():
            reason = "源文件不存在"
        if reason:
            ops.append(RenameOp(src, src, inv, reason))
            continue
        month = inv.issue_date.strftime("%Y-%m") if inv.issue_date else "无日期"
        short_type = next(label for fragments, label in TYPE_SHORT.items()
                          if all(fragment in inv.invoice_type for fragment in fragments))
        tokens = {
            "date": inv.issue_date.strftime("%Y%m%d") if inv.issue_date else "无日期",
            "month": month, "number": inv.number, "code": inv.code or "",
            "seller": inv.seller_name or "未知销方", "buyer": inv.buyer_name or "未知购方",
            "total": f"{inv.total_incl_tax:.2f}" if inv.total_incl_tax is not None else "0.00",
            "amount": f"{inv.amount_excl_tax:.2f}" if inv.amount_excl_tax is not None else "0.00",
            "type": short_type, "ext": src.suffix.lower().lstrip("."),
        }
        try:
            stem = sanitize(template.format(**tokens)) or "_"
        except (KeyError, ValueError, IndexError, AttributeError) as exc:
            raise PiaojiaError(f"重命名模板无效：{exc}") from exc
        parent = src.parent / month if archive_by_month else src.parent
        dst = parent / f"{stem}{src.suffix.lower()}"
        if dst == src:
            ops.append(RenameOp(src, dst, inv, "文件名已符合模板"))
            continue
        dst = _free_destination(dst, src, reserved)
        reserved.add(dst.resolve())
        ops.append(RenameOp(src, dst, inv, None))
    return ops


def apply_renames(ops: Iterable[RenameOp], *, log_path: str | Path | None = None) -> Path:
    """Move actionable files and log their actual absolute source/destination paths."""
    path = Path(log_path) if log_path is not None else Path.cwd() / f"piaojia-rename-{datetime.now():%Y%m%d%H%M%S}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["timestamp", "src", "dst"])
        writer.writeheader()
        stream.flush()
        for op in ops:
            if op.reason is not None:
                continue
            src = op.src.resolve()
            dst = _free_destination(op.dst, op.src, set())
            dst.parent.mkdir(parents=True, exist_ok=True)
            actual = Path(shutil.move(str(op.src), str(dst)))
            op.dst = actual
            writer.writerow({"timestamp": datetime.now().isoformat(timespec="seconds"),
                             "src": str(src), "dst": str(actual.absolute())})
            stream.flush()
    return path


def undo_renames(log_path: str | Path) -> list[str]:
    """Reverse logged moves where possible, returning problems without overwrites."""
    with Path(log_path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not {"src", "dst"}.issubset(reader.fieldnames):
            raise PiaojiaError("重命名日志缺少 src/dst 列")
        rows = list(reader)
        if any(not row.get("src") or not row.get("dst") for row in rows):
            raise PiaojiaError("重命名日志含空 src/dst 路径")
    problems = []
    for row in reversed(rows):
        src, dst = Path(row["src"]), Path(row["dst"])
        if not dst.exists():
            problems.append(f"目标文件不存在：{dst}")
        elif src.exists() or src.is_symlink():
            problems.append(f"源路径已存在：{src}")
        else:
            try:
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))
            except OSError as exc:
                problems.append(f"无法还原 {dst} 到 {src}：{exc}")
    return problems
