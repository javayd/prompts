# -*- coding: utf-8 -*-
"""门禁 1：数据完整性。kb/ 产物必须与原始 CSV / 解读 / 分类逐字一致，统计可重算。"""
import collections
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from promptkit import KB, bigram_text  # noqa: E402

CSV_FILE = os.path.join(ROOT, 'prompts.csv')
INTERP_DIR = os.path.join(ROOT, '.cache', 'interp')
FINAL_FILE = os.path.join(ROOT, '.cache', 'reclass', 'final.json')
KB_DIR = os.path.join(ROOT, 'kb')
DB_FILE = os.path.join(KB_DIR, 'prompts.db')

CAT_CN = {
    'image-visual': '图像与视觉创作', 'dev-code': '编程开发与代码',
    'productivity': '效率工具与生活', 'lang-edu': '语言学习与教育',
    'writing': '写作与内容创作', 'biz-marketing': '商业与市场营销',
    'roleplay': '角色扮演与娱乐', 'ai-prompt': 'AI 与提示词工程',
    'video-audio': '视频与音频制作', 'society': '社会文化与公共事务',
    'data': '数据分析与科研', 'career-hr': '职业发展与人力资源',
    'health': '健康医疗与身心', 'finance': '金融投资与财务',
    'security': '网络安全与风控', 'legal': '法律合规与审计',
    'misc': '其他与未分类',
}
CATS = list(CAT_CN)

FLAG_RULES = [
    ('incomplete', r'残缺|未完成|写到一半|中断|截断|正文为空|仅有标题|空模板|不完整'),
    ('language', r'拼写|错别字|机翻|语法错误|表述错乱|几乎每词'),
    ('duplicate', r'重复|雷同|高度重叠|截断版并存'),
    ('vars', r'占位符|变量'),
    ('contradiction', r'矛盾|不符|冲突|跳号|未闭合|不一致'),
    ('fabricated', r'虚构|不存在|未清理|残留示例'),
    ('risk', r'不构成.{0,6}建议|风险|法律|医疗|投资|伦理|隐私|误导'),
]

EXPECTED = {
    'total': 2956,
    'dup_groups': 4,
    'dup_entries': 8,
    'notes_total': 14107,
    'for_devs': 240,
    'types': {'TEXT': 2557, 'STRUCTURED': 378, 'IMAGE': 21},
}


class DataIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        csv.field_size_limit(10 ** 9)
        with open(CSV_FILE, encoding='utf-8') as f:
            cls.rows = list(csv.DictReader(f))
        with open(os.path.join(KB_DIR, 'entries.jsonl'), encoding='utf-8') as f:
            cls.entries = [json.loads(line) for line in f]
        with open(os.path.join(KB_DIR, 'stats.json'), encoding='utf-8') as f:
            cls.stats = json.load(f)
        cls.by_id = {e['id']: e for e in cls.entries}
        cls.kb = KB()

    @classmethod
    def tearDownClass(cls):
        cls.kb.conn.close()

    def test_01_counts_and_ids(self):
        self.assertEqual(len(self.rows), EXPECTED['total'])
        self.assertEqual(len(self.entries), EXPECTED['total'])
        self.assertEqual([e['id'] for e in self.entries], list(range(EXPECTED['total'])))
        self.assertEqual(self.stats['total'], EXPECTED['total'])
        self.assertEqual(self.stats['interp_coverage'], 1.0)

    def test_02_prompt_verbatim(self):
        for i, row in enumerate(self.rows):
            e = self.by_id[i]
            self.assertEqual(e['prompt'], row['prompt'] or '', f'prompt 漂移 id={i}')
            self.assertEqual(e['act'], (row['act'] or '').strip(), f'act 漂移 id={i}')

    def test_03_metadata_consistency(self):
        for i, row in enumerate(self.rows):
            e = self.by_id[i]
            self.assertIn(e['category'], CATS, f'未知类目 id={i}')
            self.assertEqual(e['category_cn'], CAT_CN[e['category']])
            self.assertEqual(e['type'], (row['type'] or 'TEXT').strip().upper())
            self.assertEqual(e['for_devs'], (row['for_devs'] or '').strip().upper() == 'TRUE')
            self.assertEqual(e['contributor'], (row['contributor'] or '').strip())
            self.assertEqual(e['length'], len(row['prompt'] or ''))
            self.assertTrue(e['title'])
            self.assertTrue(e['one_line'])
            self.assertTrue(e['notes'], f'缺少使用注意 id={i}')

    def test_04_stats_recomputed(self):
        cats = collections.Counter(e['category'] for e in self.entries)
        self.assertEqual({c['key']: c['count'] for c in self.stats['categories']}, dict(cats))
        for c in self.stats['categories']:
            self.assertEqual(c['count'], cats.get(c['key'], 0))
        self.assertEqual(sum(c['count'] for c in self.stats['categories']), EXPECTED['total'])
        types = collections.Counter(e['type'] for e in self.entries)
        self.assertEqual(self.stats['types'], dict(types))
        self.assertEqual(types, collections.Counter(EXPECTED['types']))
        self.assertEqual(sum(1 for e in self.entries if e['for_devs']), EXPECTED['for_devs'])
        self.assertEqual(self.stats['for_devs'], EXPECTED['for_devs'])
        notes = sum(len(e['notes']) for e in self.entries)
        self.assertEqual(notes, EXPECTED['notes_total'])
        self.assertEqual(self.stats['notes']['total_notes'], EXPECTED['notes_total'])
        self.assertEqual(self.stats['notes']['with_notes'], EXPECTED['total'])
        lens = sorted(e['length'] for e in self.entries)
        self.assertEqual(self.stats['length']['min'], lens[0])
        self.assertEqual(self.stats['length']['median'], lens[len(lens) // 2])
        self.assertEqual(self.stats['length']['max'], lens[-1])
        self.assertEqual(self.stats['length']['mean'], round(sum(lens) / len(lens)))

    def test_05_flags_recomputed(self):
        for e in self.entries:
            text = ' '.join(e['notes'])
            want = [k for k, pat in FLAG_RULES if re.search(pat, text)]
            self.assertEqual(e['flags'], want, f'质量标签漂移 id={e["id"]}')
        counts = collections.Counter(f for e in self.entries for f in e['flags'])
        self.assertEqual(self.stats['flags'], dict(counts))

    def test_06_duplicates(self):
        norm = lambda s: re.sub(r'\s+', ' ', (s or '').strip()).lower()
        seen, pairs = {}, []
        for e in self.entries:
            n = norm(e['prompt'])
            if not n:
                continue
            h = hashlib.md5(n.encode('utf-8')).hexdigest()
            if h in seen:
                pairs.append((e['id'], seen[h]))
            else:
                seen[h] = e['id']
        self.assertEqual(len(pairs), EXPECTED['dup_entries'] - EXPECTED['dup_groups'])
        self.assertEqual(self.stats['duplicates']['entries'], EXPECTED['dup_entries'])
        for eid, first in pairs:
            self.assertEqual(self.by_id[eid]['dup_of'], first)
            self.assertLess(first, eid)
            self.assertEqual(norm(self.by_id[eid]['prompt']), norm(self.by_id[first]['prompt']))

    def test_07_db_mapping(self):
        conn = sqlite3.connect(DB_FILE)
        try:
            self.assertEqual(conn.execute('SELECT count(*) FROM entries').fetchone()[0], EXPECTED['total'])
            self.assertEqual(conn.execute('SELECT count(*) FROM fts').fetchone()[0], EXPECTED['total'])
            for eid in range(0, EXPECTED['total'], 37):
                row = conn.execute(
                    'SELECT data FROM entries WHERE id = ?', (eid,)).fetchone()
                self.assertIsNotNone(row, f'DB 缺条目 {eid}')
                self.assertEqual(json.loads(row[0])['title'], self.by_id[eid]['title'])
                fts = conn.execute(
                    'SELECT title FROM fts WHERE rowid = ?', (eid + 1,)).fetchone()
                self.assertEqual(fts[0], bigram_text(self.by_id[eid]['title']))
        finally:
            conn.close()
        for eid in range(0, EXPECTED['total'], 97):
            self.assertEqual(self.kb.entry(eid)['title'], self.by_id[eid]['title'])
        self.assertIsNone(self.kb.entry(EXPECTED['total']))

    def test_08_catalog_rows(self):
        path = os.path.join(KB_DIR, 'catalog.md')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        ids = [int(m) for m in re.findall(r'^\| (\d+) \|', text, re.M)]
        self.assertEqual(len(ids), EXPECTED['total'])
        self.assertEqual(sorted(ids), list(range(EXPECTED['total'])))
        self.assertEqual(text.count('\n## '), 17)

    def test_10_topics(self):
        conn = sqlite3.connect(DB_FILE)
        try:
            rows = conn.execute('SELECT id, topic, family, section FROM topics').fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 806)
        self.assertTrue(all(r[1] == 'image' for r in rows))
        cats = collections.Counter(self.by_id[r[0]]['category'] for r in rows)
        self.assertEqual((cats['image-visual'], len(rows) - cats['image-visual']), (801, 5))
        fams = collections.Counter(r[2] for r in rows)
        self.assertEqual(fams, collections.Counter({
            'A': 281, 'B': 146, 'C': 85, 'D': 19, 'E': 10, 'F': 43,
            'G': 79, 'H': 78, 'I': 53, 'J': 11, 'X': 1}))
        secs = collections.Counter(r[3] for r in rows)
        self.assertEqual(secs, collections.Counter({'s1': 459, 's2': 76, 's3': 189, 's4': 82}))
        self.assertEqual(self.stats['topics'],
                         [{'key': 'image', 'cn': '图片生成与编辑', 'count': 806}])

    def test_09_readme(self):
        with open(os.path.join(KB_DIR, 'README.md'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('2,956', text)
        self.assertIn('17 类目', text)
        self.assertIn('全部 2,956 条都带有使用注意', text)
        self.assertIn('14,107', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
