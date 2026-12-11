# -*- coding: utf-8 -*-
"""运行全部门禁，输出指标表与失败详情。退出码 0 表示全部通过。

用法：python -X utf8 tests/run_all.py
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, 'tests')
METRICS = os.path.join(TESTS, '.metrics.json')

GATES = [
    ('G1 数据完整性', 'test_data_integrity'),
    ('G2 检索质量', 'test_engine_search'),
    ('G3 组装质量', 'test_engine_compose'),
    ('G4a CLI 契约', 'test_cli'),
    ('G4b 服务契约', 'test_api'),
]


def run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, text=True, encoding='utf-8', errors='replace',
                          capture_output=True, timeout=900, env=env)


def tail(text, limit=6000):
    text = text.strip()
    return text if len(text) <= limit else text[-limit:]


def main():
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    results = []

    for label, module in GATES:
        t0 = time.time()
        p = run([sys.executable, '-X', 'utf8', '-m', 'unittest', '-v', f'tests.{module}'],
                cwd=ROOT, env=env)
        results.append((label, p.returncode == 0, time.time() - t0, p.stderr or p.stdout))
        print(f'== {label}: {"PASS" if p.returncode == 0 else "FAIL"} '
              f'({time.time() - t0:.1f}s)')

    t0 = time.time()
    p = run(['node', '--test'], cwd=ROOT)
    results.append(('G5 前端与静态引擎', p.returncode == 0, time.time() - t0, p.stdout + p.stderr))
    print(f'== G5 前端与静态引擎: {"PASS" if p.returncode == 0 else "FAIL"} '
          f'({time.time() - t0:.1f}s)')

    metrics = {}
    if os.path.exists(METRICS):
        with open(METRICS, encoding='utf-8') as f:
            metrics = json.load(f)

    print('\n---- 指标 ----')
    if metrics:
        print(f"黄金查询：{metrics.get('golden_total')} 条，"
              f"Top-1 {metrics.get('top1_rate', 0) * 100:.0f}%（阈值 75%），"
              f"Top-5 {metrics.get('top5_rate', 0) * 100:.0f}%（阈值 90%）")
        print(f"检索延迟：进程内 p50 {metrics.get('search_p50_ms_inproc', '-')}ms / "
              f"p95 {metrics.get('search_p95_ms_inproc', '-')}ms（阈值 80ms）")
    else:
        print('（检索测试未产出指标）')

    failed = [r for r in results if not r[1]]
    print('\n---- 门禁 ----')
    for label, ok, cost, _ in results:
        print(f'  {label:<14} {"PASS" if ok else "FAIL"}  {cost:.1f}s')

    if failed:
        print('\n---- 失败详情 ----')
        for label, ok, _, output in failed:
            print(f'\n### {label}')
            print(tail(output))
        sys.exit(1)
    print('\n全部门禁通过。')


if __name__ == '__main__':
    main()
