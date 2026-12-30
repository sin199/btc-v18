"""Local static V23 research panel. No proxy, account, or trade interface."""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import re

BASE = Path(__file__).resolve().parent
MIME = {'.html': 'text/html', '.json': 'application/json', '.css': 'text/css',
        '.mjs': 'text/javascript'}


def assets(root=BASE):
    files = {}
    for line in (root/'SHA256SUMS').read_text(encoding='ascii').splitlines():
        row = re.fullmatch(r'([a-f0-9]{64})  ([A-Za-z0-9_-]+\.(?:html|mjs|json|css))', line)
        if not row:
            raise ValueError('清单格式异常')
        checksum, name = row.groups()
        f = root/'panel'/name
        if f.is_symlink() or f.resolve().parent != root.resolve()/'panel' or name in files:
            raise ValueError('发现异常路径')
        data = f.read_bytes()
        if sha256(data).hexdigest() != checksum:
            raise ValueError('文件校验失败 '+name)
        files[name] = (MIME[f.suffix]+'; charset=utf-8', data)
    if not {'index.html', 'app.mjs', 'study.html', 'market.mjs'}.issubset(files):
        raise ValueError('缺少看板文件')
    return files


class Panel(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_asset(True)

    def do_HEAD(self):
        self.send_asset(False)

    def send_asset(self, body):
        if self.headers.get('Host') != '127.0.0.1:'+str(self.server.server_port):
            self.send_error(403)
            return
        path = urlsplit(self.path)
        name = 'index.html' if path.path == '/' else path.path[1:]
        if path.scheme or path.netloc or not path.path.startswith('/') or name not in self.server.files:
            self.send_error(404)
            return
        mime, data = self.server.files[name]
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        if name == 'index.html':
            self.send_header('Content-Security-Policy', (
                "default-src 'self'; connect-src 'self' https://www.okx.com https://fapi.binance.com; "
                "script-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; "
                "form-action 'none'; object-src 'none'; frame-ancestors 'none'"))
        self.end_headers()
        if body:
            self.wfile.write(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8723)
    p.add_argument('--check', action='store_true')
    opts = p.parse_args()
    files = assets()
    print('校验通过', len(files), '个文件。')
    if opts.check:
        return
    if not 1024 <= opts.port <= 65535:
        p.error('请使用 1024 至 65535 的端口。')
    with ThreadingHTTPServer(('127.0.0.1', opts.port), Panel) as httpd:
        httpd.files = files
        print('在本机浏览器打开 http://127.0.0.1:'+str(opts.port)+'/')
        print('保持页面在前台。仅观察公开行情。按 Ctrl+C 退出。', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
