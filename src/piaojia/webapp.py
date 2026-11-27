"""本地单机工具，仅绑定回环地址，勿暴露公网。"""

from email.message import Message
from email.parser import BytesHeaderParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import tempfile
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from .cli import _scan
from .errors import PiaojiaError
from .export import summarize, write_csv, write_xlsx
from .model import Invoice
from .report import render_report_html

_SCANS: dict[str, list[Invoice]] = {}
MAX_BODY_SIZE = 50 * 1024 * 1024
MAX_FILE_SIZE = 20 * 1024 * 1024

PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>票夹 piaojia — 发票台账</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; background: #f4f6f8; color: #233544; font: 16px/1.6 system-ui, sans-serif; }
main { max-width: 1200px; margin: 3rem auto; padding: 0 1.25rem; }
h1 { font-size: clamp(1.4rem, 4vw, 2rem); }
section { background: white; border: 1px solid #dce3e8; border-radius: 12px; padding: 1.25rem; margin: 1rem 0; }
form { display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; margin: .75rem 0; }
input { padding: .6rem; border: 1px solid #bac9d4; border-radius: 6px; min-width: 0; }
input[type=text] { flex: 1; }
button, nav a { border: 0; border-radius: 6px; padding: .65rem 1rem; background: #146b67; color: white; font: inherit; }
button { cursor: pointer; } button:disabled { opacity: .5; cursor: wait; }
nav { display: flex; flex-wrap: wrap; gap: .75rem; margin-top: 1rem; }
nav a { text-decoration: none; } nav a[aria-disabled=true] { opacity: .4; pointer-events: none; }
.table-wrap { overflow-x: auto; } table { width: 100%; border-collapse: collapse; white-space: nowrap; }
th, td { padding: .8rem; text-align: left; border-bottom: 1px solid #e2e8ec; }
th { background: #f1f6f6; } td:last-child { white-space: normal; min-width: 12rem; }
#message { white-space: pre-wrap; } #totals { font-weight: 600; } .note { color: #526775; }
</style>
</head>
<body><main>
<h1>票夹 piaojia — 发票台账</h1>
<p class="note">全部在本机处理，不上传任何服务器</p>
<section aria-label="扫描发票">
<form id="path-form"><label for="folder">本地文件夹</label>
<input id="folder" type="text" placeholder="请输入本机文件夹路径" required><button>扫描路径</button></form>
<form id="upload-form"><label for="files">发票文件</label>
<input id="files" type="file" multiple required><button>上传扫描</button></form>
<p id="message" role="status" aria-live="polite">选择文件夹或发票文件，开始建立台账。</p>
</section>
<section aria-label="发票台账">
<div id="totals" aria-live="polite">共 0 张 · 重复 0 张 · 问题 0 张 · 价税合计 ¥0.00</div>
<nav aria-label="下载台账">
<a data-format="xlsx" aria-disabled="true">台账.xlsx</a>
<a data-format="csv" aria-disabled="true">台账.csv</a>
<a data-format="report-html" aria-disabled="true">报销单.html</a>
</nav>
<div class="table-wrap"><table>
<thead><tr><th>发票号码</th><th>日期</th><th>销售方</th><th>价税合计</th><th>状态</th><th>问题</th></tr></thead>
<tbody id="rows"></tbody></table></div>
</section>
</main>
<script>
const message = document.querySelector('#message');
async function scan(url, options) {
  const buttons = document.querySelectorAll('button');
  buttons.forEach(button => button.disabled = true);
  message.textContent = '正在扫描，请稍候…';
  try {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '扫描失败');
    const rows = document.querySelector('#rows');
    rows.replaceChildren();
    for (const inv of data.invoices) {
      const tr = document.createElement('tr');
      const status = inv.is_duplicate ? '重复' : inv.issues.some(i => i.severity === 'error') ? '错误' : inv.issues.length ? '警告' : '通过';
      for (const value of [inv['发票号码'], inv['开票日期'], inv['销售方名称'], inv['价税合计'], status, inv.issues.map(i => i.message).join('；')]) {
        const td = document.createElement('td');
        td.textContent = value == null ? '' : String(value);
        tr.append(td);
      }
      rows.append(tr);
    }
    const s = data.summary;
    document.querySelector('#totals').textContent = `共 ${s.count} 张 · 重复 ${s.duplicates} 张 · 问题 ${s.errors} 张 · 价税合计 ¥${s.total}`;
    document.querySelectorAll('nav a').forEach(link => {
      link.href = '/api/export?' + new URLSearchParams({scan_id: data.scan_id, format: link.dataset.format});
      link.removeAttribute('aria-disabled');
    });
    message.textContent = ['扫描完成。', ...(data.warnings || [])].join('\n');
  } catch (error) {
    message.textContent = '扫描失败：' + error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}
document.querySelector('#path-form').addEventListener('submit', event => {
  event.preventDefault();
  scan('/api/scan', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({paths: [document.querySelector('#folder').value]})});
});
document.querySelector('#upload-form').addEventListener('submit', event => {
  event.preventDefault();
  const body = new FormData();
  for (const file of document.querySelector('#files').files) body.append('files', file);
  scan('/api/scan-upload', {method: 'POST', body});
});
</script>
</body></html>
"""


def invoice_payload(invoices: list[Invoice]) -> dict:
    rows = []
    for inv in invoices:
        row = json.loads(json.dumps(inv.to_row(), default=str, ensure_ascii=False))
        rows.append({**row, "issues": [
            {"code": issue.code, "severity": issue.severity, "message": issue.message}
            for issue in inv.issues
        ], "is_duplicate": inv.is_duplicate})
    summary = summarize(invoices)
    return {"invoices": rows, "summary": {
        "count": summary.total_count, "duplicates": summary.duplicate_count,
        "errors": summary.issue_error_count, "total": str(summary.sum_total),
    }}


def run_scan_on_paths(paths) -> tuple[str, dict]:
    invoices = _scan(paths)
    scan_id = uuid4().hex
    _SCANS[scan_id] = invoices
    return scan_id, invoice_payload(invoices)


class Handler(BaseHTTPRequestHandler):
    def _respond(self, status, body, content_type, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        self._respond(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                      "application/json; charset=utf-8")

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/":
            self._respond(200, PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif url.path == "/api/export":
            query = parse_qs(url.query)
            invoices = _SCANS.get(query.get("scan_id", [""])[0])
            if invoices is None:
                self._json(404, {"error": "扫描记录不存在"})
                return
            fmt = query.get("format", [""])[0]
            try:
                if fmt == "report-html":
                    data = render_report_html(invoices).encode("utf-8")
                    content_type, filename = "text/html; charset=utf-8", "piaojia-report.html"
                elif fmt in ("xlsx", "csv"):
                    with tempfile.TemporaryDirectory(prefix="piaojia-export-") as directory:
                        path = Path(directory) / f"piaojia-ledger.{fmt}"
                        (write_xlsx if fmt == "xlsx" else write_csv)(invoices, path)
                        data = path.read_bytes()
                    content_type = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                                    if fmt == "xlsx" else "text/csv; charset=utf-8")
                    filename = path.name
                else:
                    self._json(400, {"error": "不支持的导出格式"})
                    return
                self._respond(200, data, content_type, filename)
            except (PiaojiaError, OSError, ValueError) as exc:
                self._json(400, {"error": str(exc)})
        else:
            self._json(404, {"error": "页面不存在"})

    def do_POST(self):
        route = urlsplit(self.path).path
        if route not in ("/api/scan", "/api/scan-upload"):
            self._json(404, {"error": "页面不存在"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0:
                raise ValueError("Content-Length 无效")
            if length > MAX_BODY_SIZE:
                self._json(413, {"error": "请求总大小超过 50MB"})
                return
            body = self.rfile.read(length)
            if route == "/api/scan":
                data = json.loads(body)
                if (not isinstance(data, dict) or not isinstance(data.get("paths"), list)
                        or not all(isinstance(path, str) and path for path in data["paths"])):
                    raise ValueError("paths 必须是路径字符串列表")
                scan_id, payload = run_scan_on_paths(data["paths"])
            else:
                scan_id, payload = self._scan_upload(body)
            self._json(200, {"scan_id": scan_id, **payload})
        except (ValueError, UnicodeError, PiaojiaError, OSError) as exc:
            self._json(400, {"error": str(exc)})

    def _scan_upload(self, body):
        content_type = Message()
        content_type["Content-Type"] = self.headers.get("Content-Type", "")
        boundary = content_type.get_boundary()
        if content_type.get_content_type() != "multipart/form-data" or not boundary:
            raise ValueError("需要带 boundary 的 multipart/form-data")
        delimiter = b"--" + boundary.encode("ascii")
        if delimiter not in body:
            raise ValueError("上传数据缺少 multipart boundary")
        warnings = []
        directory = tempfile.mkdtemp(prefix="piaojia-upload-")
        try:
            for index, part in enumerate(body.split(delimiter)[1:]):
                if part.startswith(b"--"):
                    break
                headers, separator, content = part.lstrip(b"\r\n").partition(b"\r\n\r\n")
                if not separator:
                    continue
                filename = BytesHeaderParser().parsebytes(headers).get_filename()
                if not filename:
                    continue
                # Remove only the framing CRLF, preserving the file's own final bytes.
                if content.endswith(b"\r\n"):
                    content = content[:-2]
                filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
                if len(content) > MAX_FILE_SIZE:
                    warnings.append(f"{filename}：超过 20MB，已跳过")
                    continue
                # Prefix names to retain separate uploads with identical filenames.
                (Path(directory) / f"{index}-{filename}").write_bytes(content)
            scan_id, payload = run_scan_on_paths([directory])
            payload["warnings"] = warnings
            return scan_id, payload
        finally:
            shutil.rmtree(directory, ignore_errors=True)


def make_server(host="127.0.0.1", port=8765) -> ThreadingHTTPServer:
    server_class = ThreadingHTTPServer
    if ":" in host:
        class IPv6Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6
        server_class = IPv6Server
    return server_class((host, port), Handler)


def serve(host="127.0.0.1", port=8765):
    with make_server(host, port) as server:
        print(f"票夹已启动：http://{host}:{port}/ （Ctrl+C 停止）")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
