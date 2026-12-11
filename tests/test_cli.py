# -*- coding: utf-8 -*-
"""门禁 4：CLI 契约。检索/查看/统计/组装/空白模板的退出码与产物可用性。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, 'tools', 'cli.py')


def run_cli(*args, cwd=ROOT):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    return subprocess.run(
        [sys.executable, '-X', 'utf8', CLI, *args],
        cwd=cwd, capture_output=True, text=True, encoding='utf-8',
        errors='replace', timeout=180, env=env,
    )


class CliContract(unittest.TestCase):
    def test_01_search_json(self):
        p = run_cli('search', '合同审查', '--cat', 'legal', '-k', '3', '--json')
        self.assertEqual(p.returncode, 0, p.stderr)
        res = json.loads(p.stdout)
        self.assertGreater(res['total'], 0)
        self.assertEqual(len(res['items']), 3)
        self.assertTrue(all(it['category'] == 'legal' for it in res['items']))
        self.assertEqual(res['tokens'], ['合同', '同审', '审查'])

    def test_02b_search_topic(self):
        p = run_cli('search', '--topic', 'image', '-k', '2', '--json')
        self.assertEqual(p.returncode, 0, p.stderr)
        res = json.loads(p.stdout)
        self.assertEqual(res['total'], 806)
        self.assertEqual(len(res['items']), 2)

    def test_02_search_text(self):
        p = run_cli('search', '写周报', '-k', '3')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('条匹配', p.stdout)
        self.assertIn('原文标题：', p.stdout)

    def test_03_show_prompt(self):
        p = run_cli('show', '1', '--prompt')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('[1] Linux 终端模拟', p.stdout)
        self.assertIn('【完整原文】', p.stdout)
        self.assertIn('I want you to act as a linux terminal', p.stdout)

    def test_04_show_missing(self):
        p = run_cli('show', '999999')
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue('未找到条目' in p.stdout or '未找到条目' in p.stderr)

    def test_05_stats(self):
        p = run_cli('stats')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('条目总数：2,956', p.stdout)
        self.assertIn('解读覆盖：100.0%', p.stdout)
        self.assertIn('使用注意：2,956 条含注意', p.stdout)

    def test_06_compose_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, 'prompt.md')
            p = run_cli('compose', '819', '--background', '团队 12 人', '--out', out)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out, encoding='utf-8') as f:
                md = f.read()
            self.assertTrue(md.startswith('# 角色'))
            self.assertIn('# 背景与目标\n团队 12 人', md)
            self.assertIn('# 任务', md)
            self.assertNotIn('【使用注意', md)
            self.assertIn('使用注意', p.stdout)

    def test_07_compose_meta_token(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, 'p.md')
            p = run_cli('compose', '63', '--var', '[my placeholder]=REPLACED', '--out', out)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out, encoding='utf-8') as f:
                md = f.read()
            self.assertIn('[my placeholder]', md)
            self.assertNotIn('REPLACED', md)

    def test_08_scaffold_worksheet(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, 'blank.md')
            p = run_cli('scaffold', '--cat', 'image-visual', '--out', out)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out, encoding='utf-8') as f:
                md = f.read()
            for heading in ['# 角色', '# 背景与目标', '# 任务', '# 画面要素',
                            '# 约束', '# 输出格式', '# 交互方式']:
                self.assertIn(heading, md)
            self.assertIn('<!--', md)
            bullets = [l for l in md.splitlines() if l.startswith('- 主体：')]
            self.assertEqual(len(bullets), 1)
            self.assertIn('- 输出规格：', md)
            outside = md.split('<!--')[0]
            self.assertNotIn('主体：', outside)

    def test_09_vars_bad_format(self):
        p = run_cli('compose', '819', '--var', 'badformat')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('变量格式', p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
