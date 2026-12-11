# -*- coding: utf-8 -*-
"""本地工作台：python studio/server.py [--port 8765] [--no-open]

仅监听 127.0.0.1，零第三方依赖。
"""
import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from promptkit import KB, compose, scaffold  # noqa: E402

STUDIO_DIR = os.path.join(ROOT, 'studio')
INDEX_FILE = os.path.join(STUDIO_DIR, 'index.html')


class Handler(BaseHTTPRequestHandler):
    kb = None

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _err(self, msg, status=400):
        self._json({'error': msg}, status)

    def _file(self, path, ctype):
        with open(path, 'rb') as f:
            body = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        try:
            if parsed.path in ('/', '/index.html'):
                self._file(INDEX_FILE, 'text/html; charset=utf-8')
            elif parsed.path == '/core.js':
                self._file(os.path.join(STUDIO_DIR, 'core.js'),
                           'application/javascript; charset=utf-8')
            elif parsed.path == '/engine.js':
                self._file(os.path.join(STUDIO_DIR, 'engine.js'),
                           'application/javascript; charset=utf-8')
            elif parsed.path.startswith('/data/'):
                data_dir = os.path.realpath(os.path.join(STUDIO_DIR, 'data'))
                target = os.path.realpath(os.path.join(
                    data_dir, unquote(parsed.path[len('/data/'):])))
                if target != data_dir and not target.startswith(data_dir + os.sep):
                    return self._err('路径不存在', 404)
                ctype = ('application/json; charset=utf-8' if target.endswith('.json')
                         else 'application/octet-stream')
                try:
                    self._file(target, ctype)
                except FileNotFoundError:
                    self._err('路径不存在', 404)
            elif parsed.path == '/api/stats':
                self._json(self.kb.stats())
            elif parsed.path == '/api/search':
                res = self.kb.search(
                    q=qs.get('q', ''),
                    cat=qs.get('cat', ''),
                    type_=qs.get('type', ''),
                    topic=qs.get('topic', ''),
                    dev=qs.get('dev', '') == '1',
                    k=min(5000, int(qs.get('k', 30) or 30)),
                    offset=int(qs.get('offset', 0) or 0),
                )
                self._json(res)
            elif parsed.path == '/api/entry':
                e = self.kb.entry(int(qs.get('id', -1)))
                if not e:
                    return self._err('未找到条目', 404)
                self._json(e)
            elif parsed.path == '/api/compose':
                eid = qs.get('id')
                if eid:
                    e = self.kb.entry(int(eid))
                    if not e:
                        return self._err('未找到条目', 404)
                    self._json(compose(e, background=qs.get('background', ''),
                                       cat_for_hint=e['category']))
                else:
                    self._json(scaffold(qs.get('cat', '')))
            elif parsed.path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
            else:
                self._err('路径不存在', 404)
        except (ValueError, TypeError) as e:
            self._err(f'请求参数错误：{e}', 400)
        except Exception as e:
            self._err(f'服务内部错误：{e}', 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(length) or b'{}')
        except (ValueError, json.JSONDecodeError):
            return self._err('请求体不是合法 JSON')
        if not isinstance(body, dict):
            return self._err('请求体必须是 JSON 对象')
        try:
            if parsed.path == '/api/compose':
                eid = body.get('id')
                if eid is not None:
                    e = self.kb.entry(int(eid))
                    if not e:
                        return self._err('未找到条目', 404)
                    self._json(compose(e, background=body.get('background', ''),
                                       cat_for_hint=e['category']))
                else:
                    self._json(scaffold(body.get('cat', '')))
            else:
                self._err('路径不存在', 404)
        except (ValueError, TypeError) as e:
            self._err(f'请求参数错误：{e}', 400)
        except Exception as e:
            self._err(f'服务内部错误：{e}', 500)


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description='系统提示词工坊')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--no-open', action='store_true')
    args = ap.parse_args()

    Handler.kb = KB()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f'http://{args.host}:{args.port}/'
    print(f'系统提示词工坊已启动：{url}')
    print('按 Ctrl+C 退出')
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已退出')
        server.server_close()


if __name__ == '__main__':
    main()
