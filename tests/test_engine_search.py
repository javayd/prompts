# -*- coding: utf-8 -*-
"""门禁 2：检索质量。黄金查询命中率、延迟、过滤精确性、分页一致性、异常查询鲁棒性。"""
import json
import os
import statistics
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from promptkit import KB  # noqa: E402
from golden import GOLDEN, THRESHOLDS  # noqa: E402

METRICS_FILE = os.path.join(ROOT, 'tests', '.metrics.json')


class SearchQuality(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KB()

    @classmethod
    def tearDownClass(cls):
        cls.kb.conn.close()

    def test_01_golden_queries(self):
        details, failures = [], []
        top1 = top5 = 0
        for g in GOLDEN:
            res = self.kb.search(g['q'], k=5)
            cats = [it['category'] for it in res['items']]
            hit1 = bool(cats) and cats[0] in g['cats']
            hit5 = any(c in g['cats'] for c in cats[:5])
            top1 += hit1
            top5 += hit5
            rank = next((i + 1 for i, c in enumerate(cats) if c in g['cats']), None)
            details.append({'q': g['q'], 'expect': sorted(g['cats']), 'top': cats,
                            'rank': rank, 'max_rank': g['max_rank']})
            if rank is None or rank > g['max_rank']:
                failures.append(f"{g['q']}：期望 {sorted(g['cats'])} 进前 {g['max_rank']}，实得 {cats}")
        n = len(GOLDEN)
        metrics = {
            'golden_total': n,
            'top1_rate': round(top1 / n, 4),
            'top5_rate': round(top5 / n, 4),
            'required_failures': failures,
            'details': details,
        }
        self._merge_metrics(metrics)
        self.assertEqual(failures, [], '\n' + '\n'.join(failures))
        self.assertGreaterEqual(metrics['top1_rate'], THRESHOLDS['top1_rate'])
        self.assertGreaterEqual(metrics['top5_rate'], THRESHOLDS['top5_rate'])

    def test_02_latency(self):
        queries = [g['q'] for g in GOLDEN]
        for q in queries[:5]:
            self.kb.search(q, k=30)
        times = []
        for _ in range(3):
            for q in queries:
                t0 = time.perf_counter()
                self.kb.search(q, k=30)
                times.append((time.perf_counter() - t0) * 1000)
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        self._merge_metrics({'search_p95_ms_inproc': round(p95, 2),
                             'search_p50_ms_inproc': round(statistics.median(times), 2)})
        self.assertLess(p95, THRESHOLDS['search_p95_ms_inproc'],
                        f'检索 p95={p95:.1f}ms 超过 {THRESHOLDS["search_p95_ms_inproc"]}ms')

    def test_03_filters(self):
        all_ = self.kb.search('合同审查', k=30)
        legal = self.kb.search('合同审查', cat='legal', k=30)
        self.assertGreater(legal['total'], 0)
        self.assertLessEqual(legal['total'], all_['total'])
        self.assertTrue(all(it['category'] == 'legal' for it in legal['items']))

        img = self.kb.search('海报', type_='IMAGE', k=30)
        self.assertGreater(img['total'], 0)
        self.assertTrue(all(it['type'] == 'IMAGE' for it in img['items']))

        dev = self.kb.search('代码审查', dev=True, k=30)
        self.assertGreater(dev['total'], 0)
        self.assertTrue(all(it['for_devs'] for it in dev['items']))

        data_cat = self.kb.search('', cat='data', k=5)
        stat = {c['key']: c['count'] for c in self.kb.categories()}
        self.assertEqual(data_cat['total'], stat['data'])
        self.assertTrue(all(it['category'] == 'data' for it in data_cat['items']))

        combo = self.kb.search('给我一个模板', cat='legal', type_='TEXT', dev=True, k=10)
        self.assertTrue(all(
            it['category'] == 'legal' and it['type'] == 'TEXT' and it['for_devs']
            for it in combo['items']))

        topic = self.kb.search('', topic='image', k=2000)
        self.assertEqual(topic['total'], 806)
        topic_ids = {it['id'] for it in topic['items']}
        self.assertIn(456, topic_ids)
        self.assertNotIn(2019, {it['id'] for it in self.kb.search(
            '', cat='image-visual', k=2000)['items']})

    def test_04_pagination(self):
        res35 = self.kb.search('数据分析', k=35)
        full = res35['items']
        pages, seen = [], []
        for off in range(0, 35, 7):
            page = self.kb.search('数据分析', k=7, offset=off)['items']
            self.assertEqual(len(page), len(full[off:off + 7]),
                             f'offset={off} 欠填或错位')
            pages.extend(page)
        self.assertEqual([it['id'] for it in pages], [it['id'] for it in full])
        seen = [it['id'] for it in pages]
        self.assertEqual(len(seen), len(set(seen)))
        beyond = self.kb.search('数据分析', k=10, offset=res35['total'] + 100)
        self.assertEqual(beyond['items'], [])
        self.assertEqual(beyond['total'], res35['total'])

    def test_05_special_queries(self):
        for q in ['c++', '"写周报"', 'a AND b', '100%', '😀', '   ',
                  "O'Reilly", '代码; DROP TABLE entries;--', '***', '[my placeholder]']:
            res = self.kb.search(q, k=5)
            self.assertIn('items', res, f'查询崩溃：{q!r}')
        self.assertIsNotNone(self.kb.entry(0), '特殊查询后 DB 应完好')
        self.assertEqual(self.kb.search('', k=1)['total'], 2956)

    def test_06_empty_browse(self):
        res = self.kb.search('', k=5)
        self.assertEqual([it['id'] for it in res['items']], [0, 1, 2, 3, 4])
        self.assertEqual(res['total'], 2956)

    def test_08_meta_request_semantics(self):
        normal = self.kb.search('数据分析', k=5)
        self.assertNotEqual(normal['items'][0]['id'], 2482,
                            '任务型查询不应被「索要提示词」的元请求抢占首位')
        explicit = self.kb.search('索要数据分析看板提示词', k=10)
        self.assertIn(2482, [it['id'] for it in explicit['items']],
                      '明确索要提示词时，元请求条目应可达')

    def test_07_invalid_args(self):
        with self.assertRaises(ValueError):
            self.kb.search('周报', k=0)
        with self.assertRaises(ValueError):
            self.kb.search('周报', k=5, offset=-1)

    def _merge_metrics(self, patch):
        data = {}
        if os.path.exists(METRICS_FILE):
            try:
                with open(METRICS_FILE, encoding='utf-8') as f:
                    data = json.load(f)
            except ValueError:
                data = {}
        data.update(patch)
        with open(METRICS_FILE, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
