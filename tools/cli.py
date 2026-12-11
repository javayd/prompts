# -*- coding: utf-8 -*-
"""命令行入口：search / show / stats / compose / scaffold

用法：
  python tools/cli.py search "写周报" --cat productivity
  python tools/cli.py show 1234 --prompt
  python tools/cli.py compose 1234 --out my_prompt.md
  python tools/cli.py scaffold --cat image-visual --out blank.md
  python tools/cli.py stats
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from promptkit import KB, compose, scaffold, replace_token  # noqa: E402

FLAG_CN = {
    'incomplete': '残缺', 'language': '语言', 'duplicate': '重复',
    'vars': '变量', 'contradiction': '结构', 'fabricated': '虚构', 'risk': '风险',
}


def out(s=''):
    print(s)


def cmd_search(kb, args):
    res = kb.search(args.query, cat=args.cat, type_=args.type, topic=args.topic,
                    dev=args.dev, k=args.k, offset=args.offset)
    if args.json:
        out(json.dumps(res, ensure_ascii=False, indent=2))
        return
    out(f"共 {res['total']:,} 条匹配" + (f"，显示第 {args.offset + 1}–{args.offset + len(res['items'])} 条" if res['items'] else ''))
    out('')
    for it in res['items']:
        flags = ' '.join(FLAG_CN.get(f, f) for f in it['flags'])
        out(f"[{it['id']}] {it['title']}  ·  {it['category']}  ·  {it['type']}"
            f"  ·  {it['length']:,} 字  ·  注意 {it['n_notes']}"
            + (f"  ·  {flags}" if flags else ''))
        out(f"      {it['one_line']}")
        out(f"      原文标题：{it['act']}")
        out('')


def cmd_show(kb, args):
    e = kb.entry(args.id)
    if not e:
        sys.exit(f'未找到条目 {args.id}')
    out(f"[{e['id']}] {e['title']}")
    out(f"原文标题：{e['act']}")
    out(f"类目：{e['category_cn']}  ·  类型：{e['type']}  ·  面向开发者：{'是' if e['for_devs'] else '否'}"
        f"  ·  {e['length']:,} 字  ·  贡献者：{e['contributor'] or '-'}")
    if e.get('flags'):
        out('质量标签：' + ' '.join(FLAG_CN.get(f, f) for f in e['flags']))
    if e.get('dup_of') is not None:
        out(f"正文与 [{e['dup_of']}] 重复")
    out('')
    out('定位：' + (e['one_line'] or '-'))
    out('')
    if e.get('purpose'):
        out('【作用与含义】'); out(e['purpose']); out('')
    for key, label in [('role', '角色设定'), ('task', '核心任务')]:
        if e.get(key):
            out(f'【{label}】'); out(e[key]); out('')
    if e.get('constraints'):
        out('【约束条件】')
        for c in e['constraints']:
            out('  - ' + c)
        out('')
    if e.get('output'):
        out('【输出要求】'); out(e['output']); out('')
    if e.get('interaction'):
        out('【交互方式】'); out(e['interaction']); out('')
    if e.get('vars'):
        out('【变量与占位符】')
        for v in e['vars']:
            out('  - ' + v)
        out('')
    if e.get('scenes'):
        out('【适用场景】')
        for s in e['scenes']:
            out('  - ' + s)
        out('')
    if e.get('notes'):
        out('【使用注意】')
        for n in e['notes']:
            out('  - ' + n)
        out('')
    if args.prompt:
        out('【完整原文】')
        out(e['prompt'])


def cmd_stats(kb, args):
    s = kb.stats()
    out(f"条目总数：{s['total']:,}　解读覆盖：{s['interp_coverage'] * 100:.1f}%")
    out(f"生成时间：{s['generated_at']}")
    out('')
    for c in s['categories']:
        out(f"  {c['cn']:<12} {c['count']:>5}")
    out('')
    out(f"类型分布（上游字段）：{s['types']}")
    out('专题：' + '，'.join(f"{t['cn']} {t['count']} 条" for t in s.get('topics', [])))
    out(f"面向开发者：{s['for_devs']:,}")
    out(f"原文长度：最短 {s['length']['min']} / 中位 {s['length']['median']} / 平均 {s['length']['mean']} / 最长 {s['length']['max']}")
    out(f"使用注意：{s['notes']['with_notes']:,} 条含注意，共 {s['notes']['total_notes']:,} 条提醒")
    out('质量标签：' + '，'.join(f"{FLAG_CN.get(k, k)} {v}" for k, v in s['flags'].items()))


def _parse_vars(pairs):
    values = {}
    for p in pairs or []:
        if '=' not in p:
            sys.exit(f'变量格式应为 TOKEN=值：{p}')
        k, v = p.split('=', 1)
        values[k] = v
    return values


def cmd_compose(kb, args):
    e = kb.entry(args.id)
    if not e:
        sys.exit(f'未找到条目 {args.id}')
    res = compose(e, background=args.background or '',
                  cat_for_hint=e['category'])
    md = compose_rendered(res, args.background or '', _parse_vars(args.var))
    if args.out:
        with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(md + '\n')
        out(f'已写入 {args.out}')
    else:
        out(md)
    if res['warnings'] and not args.no_warnings:
        out('')
        out('【使用注意（请人工核对，勿直接信任）】')
        for n in res['warnings']:
            out('  - ' + n)


def compose_rendered(res, background, values):
    from promptkit import render_sections
    return render_sections(res['sections'], background=background, values=values)


def scaffold_worksheet(res, background, values):
    """空白模板写成「逐段填写的作业纸」：提示放在 HTML 注释里，不污染最终提示词。"""
    parts = []
    for s in res['sections']:
        if s['key'] == 'background':
            text = (background or '').strip()
        elif s['key'] == 'constraints':
            text = '\n'.join('- ' + str(x).strip() for x in s.get('items') or [] if str(x).strip())
        else:
            text = (s.get('text') or '').strip()
        for tok, val in values.items():
            if val:
                text = replace_token(text, tok, val)
        if not text:
            hint = s.get('hint') or ''
            template = ('\n' + s['template']) if s.get('template') else ''
            text = '<!-- 提示：' + hint + template + '\n填写后删除本注释 -->'
        parts.append('# ' + s['label'] + '\n' + text)
    return '\n\n'.join(parts)


def cmd_scaffold(kb, args):
    res = scaffold(args.cat or '')
    md = scaffold_worksheet(res, args.background or '', _parse_vars(args.var))
    if args.out:
        with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(md + '\n')
        out(f'已写入 {args.out}')
    else:
        out(md)


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description='自有提示词知识库命令行')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('search', help='检索')
    p.add_argument('query', nargs='?', default='')
    p.add_argument('--cat', default='')
    p.add_argument('--type', default='')
    p.add_argument('--topic', default='', help='专题：image（图片生成与编辑，806 条）')
    p.add_argument('--dev', action='store_true')
    p.add_argument('-k', type=int, default=10)
    p.add_argument('--offset', type=int, default=0)
    p.add_argument('--json', action='store_true')
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser('show', help='查看条目解读')
    p.add_argument('id', type=int)
    p.add_argument('--prompt', action='store_true', help='附带完整原文')
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser('stats', help='统计信息')
    p.set_defaults(fn=cmd_stats)

    p = sub.add_parser('compose', help='以某条为基底组装系统提示词')
    p.add_argument('id', type=int)
    p.add_argument('--background', default='')
    p.add_argument('--var', action='append', help='TOKEN=值，可重复')
    p.add_argument('--out', default='')
    p.add_argument('--no-warnings', action='store_true')
    p.set_defaults(fn=cmd_compose)

    p = sub.add_parser('scaffold', help='空白专家模板')
    p.add_argument('--cat', default='')
    p.add_argument('--background', default='')
    p.add_argument('--var', action='append')
    p.add_argument('--out', default='')
    p.set_defaults(fn=cmd_scaffold)

    args = ap.parse_args()
    kb = KB()
    args.fn(kb, args)


if __name__ == '__main__':
    main()
