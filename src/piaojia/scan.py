"""Scan local paths and ZIP members using extensible format dispatch."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
import hashlib
import importlib
import os
from pathlib import Path
from zipfile import ZipFile

from .model import Invoice
from .parse_ofd import parse_ofd_bytes
from .parse_xml import parse_xml_bytes

PARSER_REGISTRY: dict[str, Callable[[bytes, str], Invoice]] = {
    ".xml": parse_xml_bytes,
    ".ofd": parse_ofd_bytes,
}


def register_parser(ext: str, fn: Callable[[bytes, str], Invoice]) -> None:
    if (not isinstance(ext, str) or not ext or ext == "."
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "/\\" for c in ext)):
        raise ValueError("解析器扩展名无效")
    if not callable(fn):
        raise TypeError("解析器必须可调用")
    ext = ext.lower()
    PARSER_REGISTRY[ext if ext.startswith(".") else "." + ext] = fn


@dataclass
class SkippedFile:
    path: str
    reason: str


@dataclass
class ScanError:
    path: str
    message: str


@dataclass
class ScanResult:
    invoices: list[Invoice] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)
    errors: list[ScanError] = field(default_factory=list)


def scan_paths(paths: Iterable[str | os.PathLike], *, recursive: bool = True) -> ScanResult:
    """Parse supported files, retaining per-file failures without stopping a batch."""
    if isinstance(paths, (str, bytes, os.PathLike)):
        raise TypeError("paths 必须是路径列表，而非单个路径")
    result = ScanResult()

    def candidate(display_path: str, suffix: str, read) -> None:
        parser = PARSER_REGISTRY.get(suffix.lower())
        if parser is None:
            result.skipped.append(SkippedFile(display_path, "暂不支持的格式"))
            return
        try:
            data = read()
            invoice = parser(data, source_path=display_path)
            if not isinstance(invoice, Invoice):
                raise TypeError("解析器必须返回 Invoice")
            invoice.source_sha256 = hashlib.sha256(data).hexdigest()
            result.invoices.append(invoice)
        except Exception as exc:
            result.errors.append(ScanError(display_path, str(exc) or type(exc).__name__))

    def handle(path: Path) -> None:
        if path.suffix.lower() != ".zip":
            candidate(str(path), path.suffix, path.read_bytes)
            return
        try:
            with ZipFile(path) as archive:
                for member in sorted(archive.infolist(), key=lambda info: info.filename):
                    if not member.is_dir():
                        display = f"{path}!{member.filename}"
                        if Path(member.filename).suffix.lower() == ".zip":
                            result.skipped.append(SkippedFile(display, "暂不支持的格式"))
                        else:
                            candidate(display, Path(member.filename).suffix,
                                      lambda: archive.read(member))
        except Exception as exc:
            result.errors.append(ScanError(str(path), str(exc) or type(exc).__name__))

    for raw_path in paths:
        try:
            if not os.fspath(raw_path) or "\x00" in os.fsdecode(raw_path):
                raise ValueError("路径为空或含 NUL 字符")
            path = Path(raw_path)
        except (TypeError, ValueError, OSError) as exc:
            result.errors.append(ScanError(str(raw_path), str(exc)))
            continue
        try:
            if not path.exists():
                result.errors.append(ScanError(str(path), "路径不存在"))
            elif path.is_dir():
                def walk_error(exc):
                    result.errors.append(ScanError(str(exc.filename), str(exc) or type(exc).__name__))

                for directory, dirs, files in os.walk(path, onerror=walk_error):
                    dirs.sort()
                    for name in sorted(files):
                        handle(Path(directory) / name)
                    if not recursive:
                        break
            else:
                handle(path)
        except OSError as exc:
            result.errors.append(ScanError(str(path), str(exc) or type(exc).__name__))
    return result


# Optional parsers register themselves after this module's registry is ready.
for _module in ("piaojia.parse_pdf", "piaojia.parse_qr"):
    try:
        importlib.import_module(_module)
    except ImportError:
        pass
