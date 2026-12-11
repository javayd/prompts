# -*- coding: utf-8 -*-
"""门禁 3：组装质量。全量条目可组装、结构完整、不编造、占位符与注意标注语义一致。"""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from promptkit import (  # noqa: E402
    KB, compose, scaffold, render_sections, replace_token, IMAGE_VISUAL_TEMPLATE,
)

ADVISORY_RE = re.compile(r'未指定|未明确|预期为|无法确定|没有明确')
VAR_RE = re.compile(r'\$\{[^}\n]{1,120}\}|\[[^\[\]\n]{1,80}\]')
BASE_KEYS = ['role', 'background', 'task', 'constraints', 'output', 'interaction']


class ComposeQuality(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KB()
        with open(os.path.join(ROOT, 'kb', 'entries.jsonl'), encoding='utf-8') as f:
            cls.entries = [json.loads(line) for line in f]

    @classmethod
    def tearDownClass(cls):
        cls.kb.conn.close()

    def test_01_all_entries_compose(self):
        for e in self.entries:
            res = compose(e)
            keys = [s['key'] for s in res['sections']]
            want = BASE_KEYS + (['visual'] if e['category'] == 'image-visual' else [])
            self.assertEqual(keys, want, f'结构错误 id={e["id"]}')
            self.assertEqual(res['warnings'], e['notes'], f'注意未透传 id={e["id"]}')
            self.assertEqual(res['flags'], e['flags'])
            self.assertEqual(res['rendered'], render_sections(res['sections']),
                             f'渲染不一致 id={e["id"]}')
            for s in res['sections']:
                if s.get('text'):
                    self.assertEqual(bool(ADVISORY_RE.search(s['text'])), bool(s.get('advisory')),
                                     f'advisory 误判 id={e["id"]} {s["key"]}')
                if s.get('advisory'):
                    self.assertIn(s['key'], ('role', 'task', 'output', 'interaction'))

    def test_02_no_field_invention(self):
        for e in self.entries:
            res = compose(e)
            for s in res['sections']:
                if s['key'] in ('role', 'task', 'output', 'interaction'):
                    src = (e.get(s['key']) or '').strip()
                    self.assertEqual((s.get('text') or '').strip(), src)
                if s['key'] == 'constraints':
                    self.assertEqual(s.get('items'), [str(x).strip() for x in (e.get('constraints') or []) if str(x).strip()])
            for note in e['notes']:
                if len(note) >= 12:
                    self.assertNotIn(note, res['rendered'], f'注意混入正文 id={e["id"]}')

    def test_03_background(self):
        e = self.kb.entry(819)
        res = compose(e, background='  团队 12 人，下周上线  ')
        self.assertIn('# 背景与目标\n团队 12 人，下周上线', res['rendered'])
        blank = compose(e)
        self.assertNotIn('# 背景与目标', blank['rendered'])
        bg = next(s for s in blank['sections'] if s['key'] == 'background')
        self.assertTrue(bg['empty'])

    def test_04_constraints_render(self):
        e = self.kb.entry(819)
        res = compose(e)
        c = next(s for s in res['sections'] if s['key'] == 'constraints')
        if c['items']:
            for item in c['items']:
                self.assertIn('- ' + item, res['rendered'])
            self.assertNotIn('- - ', res['rendered'])

    def test_05_vars(self):
        for e in self.entries:
            res = compose(e)
            toks = [v['token'] for v in res['vars']]
            self.assertEqual(len(toks), len(set(toks)), f'变量未去重 id={e["id"]}')
            self.assertTrue(all(t.strip() for t in toks))
            for t in toks:
                if t.startswith('[') or t.startswith('${'):
                    self.assertRegex(t, VAR_RE, f'变量格式异常 id={e["id"]}')

        e = self.kb.entry(63)
        res = compose(e)
        tok = res['vars'][0]['token']
        text = '\n'.join([e.get('role', ''), e.get('task', ''), e.get('output', ''),
                          e.get('interaction', '')] + list(e.get('constraints') or []))
        self.assertEqual(text.count(tok), 2)
        out = replace_token(text, tok, 'VALUE')
        self.assertEqual(out.count(tok), 2, '约定写法应保留')
        self.assertNotIn('VALUE', out)

        found = False
        for e in self.entries:
            res = compose(e)
            for v in res['vars']:
                tok = v['token']
                for key in ('role', 'task', 'output', 'interaction'):
                    text = e.get(key) or ''
                    for m in re.finditer(re.escape(tok), text):
                        pre = text[max(0, m.start() - 6):m.start()]
                        if not re.search(r'(用|写作|以|写成|统一写|标注为)\s*$', pre):
                            out = replace_token(text, tok, 'VALUE')
                            self.assertIn('VALUE', out)
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        self.assertTrue(found, '全量数据中找不到可替换的普通占位符样本')

    def test_06_replace_token_unit(self):
        cases = [
            ('请用 [T] 标注来源', '[T]', 'X', '请用 [T] 标注来源'),
            ('统一写作 [T] 形式', '[T]', 'X', '统一写作 [T] 形式'),
            ('标注为 [T] 即可', '[T]', 'X', '标注为 [T] 即可'),
            ('给 [T] 写邮件', '[T]', 'X', '给 X 写邮件'),
            ('[T] 与 [T] 都要', '[T]', 'X', 'X 与 X 都要'),
            ('用 [T] 标注，再发给 [T]', '[T]', 'X', '用 [T] 标注，再发给 X'),
            ('无占位符', '[T]', 'X', '无占位符'),
        ]
        for text, tok, val, want in cases:
            self.assertEqual(replace_token(text, tok, val), want)

    def test_07_image_compose(self):
        img = next(e for e in self.entries if e['category'] == 'image-visual')
        res = compose(img)
        visual = res['sections'][-1]
        self.assertEqual(visual['key'], 'visual')
        self.assertEqual(visual['template'], IMAGE_VISUAL_TEMPLATE)
        self.assertEqual(visual['text'], '')
        self.assertEqual(len([l for l in visual['template'].splitlines() if l.startswith('- ')]), 7)
        self.assertNotIn('# 画面要素', res['rendered'])

    def test_08_scaffold(self):
        res = scaffold()
        self.assertTrue(res['blank'])
        self.assertEqual([s['key'] for s in res['sections']], BASE_KEYS)
        self.assertEqual(res['rendered'], '')
        self.assertEqual(res['warnings'], [])

        img = scaffold('image-visual')
        self.assertEqual([s['key'] for s in img['sections']],
                         ['role', 'background', 'task', 'visual', 'constraints', 'output', 'interaction'])
        visual = next(s for s in img['sections'] if s['key'] == 'visual')
        self.assertEqual(visual['text'], '')
        self.assertEqual(visual['template'], IMAGE_VISUAL_TEMPLATE)
        self.assertEqual(img['rendered'], '', '空白模板不应把指导语带进最终提示词')

    def test_09_rendered_values(self):
        e = self.kb.entry(819)
        res = compose(e)
        var = None
        for v in res['vars']:
            if v['token'] in res['rendered']:
                var = v['token']
                break
        if var:
            rendered = render_sections(res['sections'], values={var: 'ZZZ'})
            self.assertIn('ZZZ', rendered)


if __name__ == '__main__':
    unittest.main(verbosity=2)
