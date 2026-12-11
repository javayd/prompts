# -*- coding: utf-8 -*-
"""门禁 4：本地服务契约。真实子进程启动，覆盖状态码、并发一致性、路径安全与延迟。"""
import json
import os
import socket
import statistics
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from golden import THRESHOLDS  # noqa: E402

SERVER = os.path.join(ROOT, 'studio', 'server.py')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ApiContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        cls.proc = subprocess.Popen(
            [sys.executable, '-X', 'utf8', SERVER, '--port', str(cls.port), '--no-open'],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                status, _, _ = cls.http('GET', '/api/stats')
                if status == 200:
                    return
            except Exception:
                time.sleep(0.1)
        out = cls.proc.stdout.read().decode('utf-8', 'replace') if cls.proc.stdout else ''
        raise RuntimeError('服务未能启动：\n' + out)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()

    @classmethod
    def http(cls, method, path, body=None, raw=None, headers=None):
        url = f'http://127.0.0.1:{cls.port}{path}'
        data = raw
        if body is not None:
            data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header('Content-Type', 'application/json')
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    @classmethod
    def get_json(cls, path):
        status, headers, body = cls.http('GET', path)
        return status, headers, json.loads(body) if body else None

    def test_01_index_and_assets(self):
        status, headers, body = self.http('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('text/html', headers.get('Content-Type', ''))
        self.assertEqual(headers.get('Cache-Control'), 'no-cache')
        html = body.decode('utf-8')
        self.assertIn('系统提示词工坊', html)
        self.assertIn('core.js', html)
        self.assertIn('id="connbar"', html)
        self.assertIn('data-action="retry"', html)

        status, headers, body = self.http('GET', '/core.js')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Cache-Control'), 'no-cache')
        self.assertIn('javascript', headers.get('Content-Type', ''))
        self.assertIn('SPKit', body.decode('utf-8'))

    def test_02_stats(self):
        status, headers, data = self.get_json('/api/stats')
        self.assertEqual(status, 200)
        self.assertEqual(data['total'], 2956)
        self.assertEqual(headers.get('Cache-Control'), 'no-store')
        self.assertEqual(len(data['categories']), 17)
        self.assertEqual(data['topics'],
                         [{'key': 'image', 'cn': '图片生成与编辑', 'count': 806}])

    def test_03_search(self):
        q = urllib.parse.quote('合同审查')
        status, _, data = self.get_json(f'/api/search?q={q}&cat=legal&k=3')
        self.assertEqual(status, 200)
        self.assertEqual(len(data['items']), 3)
        self.assertTrue(all(it['category'] == 'legal' for it in data['items']))
        self.assertEqual(data['query'], '合同审查')

        q = urllib.parse.quote('c++ "写周报" 100% 😀')
        status, _, data = self.get_json(f'/api/search?q={q}&k=5')
        self.assertEqual(status, 200)

        status, _, data = self.get_json('/api/search?topic=image&k=1')
        self.assertEqual(status, 200)
        self.assertEqual(data['total'], 806)
        self.assertEqual(data['items'][0]['category'], 'image-visual')

        status, _, data = self.get_json('/api/search?topic=image&k=900')
        self.assertEqual(len(data['items']), 806)

    def test_04_entry(self):
        status, _, e = self.get_json('/api/entry?id=819')
        self.assertEqual(status, 200)
        self.assertEqual(e['id'], 819)
        self.assertIn('代码审查', e['role'])
        status, _, _ = self.http('GET', '/api/entry?id=abc')
        self.assertEqual(status, 400)
        status, _, _ = self.http('GET', '/api/entry?id=999999')
        self.assertEqual(status, 404)
        status, _, _ = self.http('GET', '/api/entry')
        self.assertEqual(status, 404)

    def test_05_compose(self):
        status, _, data = self.get_json('/api/compose?id=819&background=' + urllib.parse.quote('团队 12 人'))
        self.assertEqual(status, 200)
        self.assertIn('# 背景与目标\n团队 12 人', data['rendered'])
        self.assertTrue(data['warnings'])

        status, _, data = self.get_json('/api/compose?cat=image-visual')
        self.assertEqual(status, 200)
        visual = data['sections'][3]
        self.assertEqual(visual['key'], 'visual')
        self.assertIn('主体：', visual['template'])
        self.assertEqual(data['rendered'], '')

        body = {'id': 819, 'background': '季度审计'}
        status, _, raw = self.http('POST', '/api/compose', body=body)
        self.assertEqual(status, 200)
        self.assertIn('季度审计', json.loads(raw)['rendered'])

        status, _, raw = self.http('POST', '/api/compose', body={'cat': 'image-visual'})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)['blank'])

        status, _, _ = self.http('POST', '/api/compose', body={'id': 999999})
        self.assertEqual(status, 404)

    def test_06_errors(self):
        for path in ['/api/search?k=-1', '/api/search?offset=-5', '/api/search?k=abc',
                     '/api/search?offset=x', '/api/entry?id=1.5']:
            status, _, _ = self.http('GET', path)
            self.assertEqual(status, 400, path)

        for raw in [b'{bad json', b'[1,2,3]', b'"string"', b'null']:
            status, _, _ = self.http('POST', '/api/compose', raw=raw)
            self.assertEqual(status, 400, raw)

        for path in ['/nope', '/../prompts.csv', '/core.js/../../prompts.csv',
                     '/api/../prompts.csv', '/api/entry/../stats']:
            status, _, _ = self.http('GET', path)
            self.assertEqual(status, 404, path)

        status, _, _ = self.http('DELETE', '/api/stats')
        self.assertEqual(status, 501)

    def test_07_concurrency(self):
        q = urllib.parse.quote('代码审查')
        baseline = self.get_json(f'/api/search?q={q}&k=10')[2]

        def one(_):
            status, _, data = self.get_json(f'/api/search?q={q}&k=10')
            return status, [it['id'] for it in data['items']]

        with ThreadPoolExecutor(max_workers=12) as ex:
            results = list(ex.map(one, range(24)))
        self.assertTrue(all(s == 200 for s, _ in results))
        ids = {tuple(x) for _, x in results}
        self.assertEqual(len(ids), 1, '并发结果不一致')
        self.assertEqual(list(ids)[0], tuple(it['id'] for it in baseline['items']))

    def test_08_api_latency(self):
        q = urllib.parse.quote('数据分析')
        for _ in range(3):
            self.get_json(f'/api/search?q={q}&k=30')
        times = []
        for _ in range(40):
            t0 = time.perf_counter()
            status, _, _ = self.get_json(f'/api/search?q={q}&k=30')
            times.append((time.perf_counter() - t0) * 1000)
            self.assertEqual(status, 200)
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        self.assertLess(p95, THRESHOLDS['api_p95_ms'],
                        f'HTTP 检索 p95={p95:.1f}ms 超过 {THRESHOLDS["api_p95_ms"]}ms')


if __name__ == '__main__':
    unittest.main(verbosity=2)
