"""Exercise the local web GUI over real HTTP connections."""

import io
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import openpyxl
import pytest

from fixtures import xml_digital_invoice
from piaojia import webapp
from piaojia.cli import main


@pytest.fixture
def server():
    try:
        httpd = webapp.make_server('127.0.0.1', 0)
    except PermissionError:
        pytest.skip('Environment prohibits sockets; HTTP handlers are tested in memory below')
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{httpd.server_address[1]}'
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        webapp._SCANS.clear()


@pytest.fixture
def invoice_dir(tmp_path):
    folder = tmp_path / 'invoices'
    folder.mkdir()
    (folder / 'invoice.xml').write_bytes(xml_digital_invoice())
    return folder


def post_scan(server, folder):
    request = Request(server + '/api/scan',
                      data=json.dumps({'paths': [str(folder)]}).encode(),
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=5) as response:
        assert response.status == 200
        return json.load(response)


def multipart(server, files, boundary='----testboundary'):
    body = b''
    for filename, content in files:
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; '
                 f'filename="{filename}"\r\nContent-Type: application/xml\r\n\r\n').encode()
        body += content + b'\r\n'
    body += f'--{boundary}--\r\n'.encode()
    request = Request(server + '/api/scan-upload', data=body,
                      headers={'Content-Type': f'multipart/form-data; boundary="{boundary}"'})
    with urlopen(request, timeout=5) as response:
        assert response.status == 200
        return json.load(response)


def test_home(server):
    with urlopen(server, timeout=5) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == 'text/html'
        body = response.read().decode()
    assert '台账' in body and 'piaojia' in body
    assert '全部在本机处理，不上传任何服务器' in body
    assert '<style>' in body and '<script>' in body


def test_scan(server, invoice_dir):
    data = post_scan(server, invoice_dir)
    assert len(data['scan_id']) == 32
    assert data['invoices'][0]['发票号码'] == '26312000000012345678'
    assert data['invoices'][0]['价税合计'] == '212.00'
    assert data['invoices'][0]['开票日期'] == '2026-11-02'
    assert isinstance(data['invoices'][0]['issues'], list)
    assert data['invoices'][0]['is_duplicate'] is False
    assert data['summary']['count'] == len(data['invoices']) == 1
    assert data['summary']['total'] == '212.00'


def test_scan_validation_and_duplicates(server, invoice_dir):
    (invoice_dir / 'copy.xml').write_bytes(xml_digital_invoice())
    (invoice_dir / 'bad.xml').write_bytes(xml_digital_invoice().replace(b'>212.00<', b'>213.00<'))
    data = post_scan(server, invoice_dir)
    assert data['summary']['count'] == 3
    assert data['summary']['duplicates'] == 2
    assert data['summary']['errors'] >= 1
    assert any(issue['code'] == 'AMOUNT_MISMATCH' and issue['severity'] == 'error'
               and issue['message'] for inv in data['invoices'] for issue in inv['issues'])


@pytest.mark.parametrize('fmt,signature,content_type,filename', [
    ('xlsx', b'PK', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'piaojia-ledger.xlsx'),
    ('csv', b'\xef\xbb\xbf', 'text/csv', 'piaojia-ledger.csv'),
    ('report-html', b'<!doctype html>', 'text/html', 'piaojia-report.html'),
])
def test_export(server, invoice_dir, fmt, signature, content_type, filename):
    data = post_scan(server, invoice_dir)
    url = server + f'/api/export?scan_id={data["scan_id"]}&format={fmt}'
    with urlopen(url, timeout=5) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == content_type
        assert filename in response.headers['Content-Disposition']
        body = response.read()
    assert body.startswith(signature)
    if fmt == 'xlsx':
        book = openpyxl.load_workbook(io.BytesIO(body))
        try:
            assert book['发票台账']['D2'].value == '26312000000012345678'
        finally:
            book.close()
    else:
        assert '26312000000012345678' in body.decode('utf-8-sig')


@pytest.mark.parametrize('route', ['/api/export?scan_id=missing&format=xlsx', '/nope'])
def test_not_found(server, route):
    with pytest.raises(HTTPError) as error:
        urlopen(server + route, timeout=5)
    assert error.value.code == 404
    assert isinstance(json.load(error.value)['error'], str)


def test_upload(server):
    data = multipart(server, [('invoice.xml', xml_digital_invoice())])
    assert data['invoices'][0]['发票号码'] == '26312000000012345678'
    assert data['summary']['count'] == 1
    assert data['warnings'] == []
    assert not Path(data['invoices'][0]['来源文件']).parent.exists()
    with urlopen(server + f'/api/export?scan_id={data["scan_id"]}&format=csv', timeout=5) as response:
        assert b'26312000000012345678' in response.read()


def test_upload_names_and_duplicates(server):
    data = multipart(server, [('../../invoice.xml', xml_digital_invoice()),
                              ('../../invoice.xml', xml_digital_invoice())])
    assert data['summary']['count'] == 2
    assert data['summary']['duplicates'] == 1
    assert data['summary']['total'] == '212.00'
    assert all('..' not in inv['来源文件'] for inv in data['invoices'])


def test_upload_file_cap(server, monkeypatch):
    monkeypatch.setattr(webapp, 'MAX_FILE_SIZE', len(xml_digital_invoice()))
    data = multipart(server, [('large.xml', xml_digital_invoice() + b' '),
                              ('valid.xml', xml_digital_invoice())])
    assert data['summary']['count'] == 1
    assert len(data['warnings']) == 1
    assert 'large.xml' in data['warnings'][0]


def test_upload_total_cap(server, monkeypatch):
    monkeypatch.setattr(webapp, 'MAX_BODY_SIZE', 100)
    with pytest.raises(HTTPError) as error:
        multipart(server, [('invoice.xml', xml_digital_invoice())])
    assert error.value.code == 413
    assert 'error' in json.load(error.value)


@pytest.mark.parametrize('body', [b'{', b'[]', b'{"paths":"wrong"}', b'{"paths":[1]}'])
def test_invalid_json(server, body):
    with pytest.raises(HTTPError) as error:
        urlopen(Request(server + '/api/scan', data=body,
                        headers={'Content-Type': 'application/json'}), timeout=5)
    assert error.value.code == 400
    assert 'error' in json.load(error.value)


def test_missing_path(server, tmp_path):
    with pytest.raises(HTTPError) as error:
        post_scan(server, tmp_path / 'missing')
    assert error.value.code == 400
    assert '路径不存在' in json.load(error.value)['error']


def test_upload_failure_cleanup(server, monkeypatch):
    folders = []
    original = webapp.tempfile.mkdtemp

    def track_directory(*args, **kwargs):
        folder = original(*args, **kwargs)
        folders.append(Path(folder))
        return folder

    monkeypatch.setattr(webapp.tempfile, 'mkdtemp', track_directory)
    with pytest.raises(HTTPError) as error:
        multipart(server, [('invalid.xml', b'<broken')])
    assert error.value.code == 400
    assert folders and all(not folder.exists() for folder in folders)


def test_bad_export_format(server, invoice_dir):
    data = post_scan(server, invoice_dir)
    with pytest.raises(HTTPError) as error:
        urlopen(server + f'/api/export?scan_id={data["scan_id"]}&format=bad', timeout=5)
    assert error.value.code == 400
    assert 'error' in json.load(error.value)


@pytest.mark.parametrize('host', ['127.0.0.1', 'localhost', '::1'])
def test_serve_loopback(monkeypatch, host):
    calls = []
    monkeypatch.setattr(webapp, 'serve', lambda host, port: calls.append((host, port)))
    assert main(['serve', '--host', host]) == 0
    assert calls == [(host, 8765)]


def test_serve_lan_requires_opt_in(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(webapp, 'serve', lambda *args: calls.append(args))
    assert main(['serve', '--host', '0.0.0.0']) == 1
    assert 'piaojia: 非本机地址需加 --allow-lan' in capsys.readouterr().err
    assert calls == []
    assert main(['serve', '--host', '0.0.0.0', '--port', '9000', '--allow-lan']) == 0
    assert calls == [('0.0.0.0', 9000)]
    assert '警告：将监听 0.0.0.0，局域网内其他设备可访问，请勿在不可信网络使用' in capsys.readouterr().err


class MemorySocket:
    """Transport HTTP bytes through the real handler without opening a socket."""

    def __init__(self, request):
        self.request = request
        self.response = bytearray()

    def makefile(self, *args, **kwargs):
        return io.BytesIO(self.request)

    def sendall(self, data):
        self.response.extend(data)


def memory_request(method, path, body=b'', content_type='application/json'):
    from http.client import HTTPResponse

    raw = (f'{method} {path} HTTP/1.0\r\nHost: localhost\r\n'
           f'Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n\r\n').encode() + body
    transport = MemorySocket(raw)
    webapp.Handler(transport, ('127.0.0.1', 12345), None)
    response = HTTPResponse(MemorySocket(bytes(transport.response)))
    response.begin()
    return response


@pytest.fixture
def memory_scan(invoice_dir):
    try:
        response = memory_request('POST', '/api/scan',
                                  json.dumps({'paths': [str(invoice_dir)]}).encode())
        assert response.status == 200
        yield json.load(response)
    finally:
        webapp._SCANS.clear()


def test_memory_home():
    response = memory_request('GET', '/')
    assert response.status == 200
    assert '票夹 piaojia — 发票台账' in response.read().decode()


def test_memory_scan(memory_scan):
    assert memory_scan['summary'] == {'count': 1, 'duplicates': 0, 'errors': 1, 'total': '212.00'}
    assert memory_scan['invoices'][0]['发票号码'] == '26312000000012345678'
    assert memory_scan['invoices'][0]['价税合计'] == '212.00'
    assert memory_scan['invoices'][0]['is_duplicate'] is False


@pytest.mark.parametrize('fmt,signature', [('xlsx', b'PK'), ('csv', b'\xef\xbb\xbf'),
                                         ('report-html', b'<!doctype html>')])
def test_memory_export(memory_scan, fmt, signature):
    response = memory_request('GET', f'/api/export?scan_id={memory_scan["scan_id"]}&format={fmt}')
    assert response.status == 200
    assert response.read().startswith(signature)
    assert 'attachment' in response.headers['Content-Disposition']


@pytest.mark.parametrize('path', ['/nope', '/api/export?scan_id=missing&format=xlsx'])
def test_memory_not_found(path):
    response = memory_request('GET', path)
    assert response.status == 404
    assert 'error' in json.load(response)


def test_memory_upload(monkeypatch):
    boundary = '----testboundary'
    content = xml_digital_invoice()
    monkeypatch.setattr(webapp, 'MAX_FILE_SIZE', len(content))
    body = b''
    for name, data in [('../../invoice.xml', content), ('../../invoice.xml', content),
                       ('large.xml', content + b' ')]:
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; '
                 f'filename="{name}"\r\n\r\n').encode() + data + b'\r\n'
    body += f'--{boundary}--\r\n'.encode()
    try:
        response = memory_request('POST', '/api/scan-upload', body,
                                  f'multipart/form-data; boundary="{boundary}"')
        assert response.status == 200
        data = json.load(response)
        assert data['summary'] == {'count': 2, 'duplicates': 1, 'errors': 2, 'total': '212.00'}
        assert 'large.xml' in data['warnings'][0]
        for inv in data['invoices']:
            assert inv['发票号码'] == '26312000000012345678'
            assert '..' not in inv['来源文件']
            assert not Path(inv['来源文件']).parent.exists()
        response = memory_request('GET', f'/api/export?scan_id={data["scan_id"]}&format=csv')
        assert response.status == 200
        assert b'26312000000012345678' in response.read()
    finally:
        webapp._SCANS.clear()


@pytest.mark.parametrize('body', [b'{', b'[]', b'{"paths":"wrong"}', b'{"paths":[1]}'])
def test_memory_invalid_json(body):
    response = memory_request('POST', '/api/scan', body)
    assert response.status == 400
    assert 'error' in json.load(response)


def test_memory_total_cap(monkeypatch):
    monkeypatch.setattr(webapp, 'MAX_BODY_SIZE', 5)
    response = memory_request('POST', '/api/scan-upload', b'123456')
    assert response.status == 413
    assert 'error' in json.load(response)


def test_memory_upload_failure_cleanup(monkeypatch):
    folders = []
    original = webapp.tempfile.mkdtemp

    def track_directory(*args, **kwargs):
        folder = original(*args, **kwargs)
        folders.append(Path(folder))
        return folder

    monkeypatch.setattr(webapp.tempfile, 'mkdtemp', track_directory)
    body = (b'--test\r\nContent-Disposition: form-data; name="files"; filename="bad.xml"'
            b'\r\n\r\n<broken\r\n--test--\r\n')
    response = memory_request('POST', '/api/scan-upload', body, 'multipart/form-data; boundary=test')
    assert response.status == 400
    assert 'error' in json.load(response)
    assert folders and all(not folder.exists() for folder in folders)
