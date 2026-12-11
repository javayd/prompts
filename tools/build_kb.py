# -*- coding: utf-8 -*-
"""构建自有知识库：kb/entries.jsonl + kb/prompts.db + kb/stats.json + kb/catalog.md

数据源：
  prompts.csv                    原始语料（CC0）
  .cache/interp/*.json           逐条中文解读（id 为 CSV 行号，0 基）
  .cache/reclass/final.json      终版语义分类

用法：python tools/build_kb.py
"""
import argparse
import collections
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_FILE = os.path.join(ROOT, 'prompts.csv')
INTERP_DIR = os.path.join(ROOT, '.cache', 'interp')
FINAL_FILE = os.path.join(ROOT, '.cache', 'reclass', 'final.json')
KB_DIR = os.path.join(ROOT, 'kb')
IMAGE_TOPIC_FILE = os.path.join(ROOT, '.cache', '_image_topic_classified.json')

csv.field_size_limit(10 ** 9)

CATS = [
    ('image-visual', '图像与视觉创作'),
    ('dev-code', '编程开发与代码'),
    ('productivity', '效率工具与生活'),
    ('lang-edu', '语言学习与教育'),
    ('writing', '写作与内容创作'),
    ('biz-marketing', '商业与市场营销'),
    ('roleplay', '角色扮演与娱乐'),
    ('ai-prompt', 'AI 与提示词工程'),
    ('video-audio', '视频与音频制作'),
    ('society', '社会文化与公共事务'),
    ('data', '数据分析与科研'),
    ('career-hr', '职业发展与人力资源'),
    ('health', '健康医疗与身心'),
    ('finance', '金融投资与财务'),
    ('security', '网络安全与风控'),
    ('legal', '法律合规与审计'),
    ('misc', '其他与未分类'),
]
CAT_CN = dict(CATS)
CAT_ORDER = {k: i for i, (k, _) in enumerate(CATS)}

FLAG_RULES = [
    ('incomplete', r'残缺|未完成|写到一半|中断|截断|正文为空|仅有标题|空模板|不完整'),
    ('language', r'拼写|错别字|机翻|语法错误|表述错乱|几乎每词'),
    ('duplicate', r'重复|雷同|高度重叠|截断版并存'),
    ('vars', r'占位符|变量'),
    ('contradiction', r'矛盾|不符|冲突|跳号|未闭合|不一致'),
    ('fabricated', r'虚构|不存在|未清理|残留示例'),
    ('risk', r'不构成.{0,6}建议|风险|法律|医疗|投资|伦理|隐私|误导'),
]
FLAG_RE = [(k, re.compile(p)) for k, p in FLAG_RULES]

_CJK = re.compile(r'[\u4e00-\u9fff]+')


def to_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        v = v.strip()
        return [v] if v else []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v)]


def to_text(v):
    if v is None:
        return ''
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return '\n'.join(str(x).strip() for x in v if str(x).strip())
    return str(v).strip()


def bigram_text(s):
    """中文按字符二元组切分，英文原样保留，供 FTS5 索引与查询共用。"""
    if not s:
        return ''
    s = str(s).lower()
    out, pos = [], 0
    for m in _CJK.finditer(s):
        out.append(s[pos:m.start()])
        run = m.group(0)
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
        pos = m.end()
    out.append(s[pos:])
    return ' '.join(x for x in ' '.join(out).split())


def load_sources():
    rows = list(csv.DictReader(open(CSV_FILE, encoding='utf-8')))
    interp = {}
    for fn in sorted(os.listdir(INTERP_DIR)):
        if not fn.endswith('.json') or fn.startswith('_'):
            continue
        for it in json.load(open(os.path.join(INTERP_DIR, fn), encoding='utf-8')):
            if isinstance(it, dict) and 'id' in it:
                interp[int(it['id'])] = it
    final = json.load(open(FINAL_FILE, encoding='utf-8'))['final']
    final = {int(k): v for k, v in final.items()}
    return rows, interp, final


def build_entries(rows, interp, final):
    dup_of = {}
    seen = {}
    for i, r in enumerate(rows):
        norm = re.sub(r'\s+', ' ', (r['prompt'] or '').strip()).lower()
        if not norm:
            continue
        h = hashlib.md5(norm.encode('utf-8')).hexdigest()
        if h in seen:
            dup_of[i] = seen[h]
        else:
            seen[h] = i

    entries = []
    for i, r in enumerate(rows):
        it = interp.get(i) or {}
        cat = final.get(i, 'misc')
        prompt = r['prompt'] or ''
        notes = to_list(it.get('notes'))
        note_text = ' '.join(notes)
        flags = [k for k, rx in FLAG_RE if rx.search(note_text)]
        e = {
            'id': i,
            'act': (r['act'] or '').strip(),
            'title': (it.get('title') or r['act'] or '').strip(),
            'category': cat,
            'category_cn': CAT_CN.get(cat, cat),
            'type': (r['type'] or 'TEXT').strip().upper(),
            'for_devs': (r['for_devs'] or '').strip().upper() == 'TRUE',
            'contributor': (r['contributor'] or '').strip(),
            'length': len(prompt),
            'one_line': to_text(it.get('one_line')),
            'purpose': to_text(it.get('purpose')),
            'role': to_text(it.get('role')),
            'task': to_text(it.get('task')),
            'constraints': to_list(it.get('constraints')),
            'output': to_text(it.get('output')),
            'interaction': to_text(it.get('interaction')),
            'vars': to_list(it.get('vars')),
            'scenes': to_list(it.get('scenes')),
            'notes': notes,
            'flags': flags,
            'prompt': prompt,
        }
        if i in dup_of:
            e['dup_of'] = dup_of[i]
        entries.append(e)
    return entries, dup_of


def load_topics():
    """专题分类来自 docs 同源的语义缓存；它不是 CSV 的 type 字段。"""
    if not os.path.exists(IMAGE_TOPIC_FILE):
        return []
    data = json.load(open(IMAGE_TOPIC_FILE, encoding='utf-8'))
    topics = [{
        'id': int(eid), 'topic': 'image', 'family': v.get('fam'),
        'style': v.get('style'), 'section': v.get('section'), 'band': v.get('band'),
    } for eid, v in data.items()]
    topics.sort(key=lambda t: t['id'])
    return topics


def build_stats(entries, dup_of, topics):
    lens = sorted(e['length'] for e in entries)
    cats = collections.Counter(e['category'] for e in entries)
    types = collections.Counter(e['type'] for e in entries)
    flags = collections.Counter(f for e in entries for f in e['flags'])
    with_notes = sum(1 for e in entries if e['notes'])
    total_notes = sum(len(e['notes']) for e in entries)
    for_devs = sum(1 for e in entries if e['for_devs'])
    dup_groups = len(set(dup_of.values()))
    dup_entries = len(dup_of) + dup_groups
    median = lens[len(lens) // 2] if lens else 0
    return {
        'total': len(entries),
        'interp_coverage': round(sum(1 for e in entries if e['one_line']) / len(entries), 4),
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'categories': [
            {'key': k, 'cn': CAT_CN[k], 'count': cats.get(k, 0)} for k, _ in CATS
        ],
        'types': dict(types),
        'topics': [{'key': 'image', 'cn': '图片生成与编辑',
                    'count': sum(1 for t in topics if t['topic'] == 'image')}],
        'for_devs': for_devs,
        'length': {
            'min': lens[0], 'median': median, 'max': lens[-1],
            'mean': round(sum(lens) / len(lens)),
        },
        'notes': {'with_notes': with_notes, 'total_notes': total_notes},
        'flags': dict(flags),
        'duplicates': {'groups': dup_groups, 'entries': dup_entries},
    }


def write_jsonl(path, entries):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')


def write_db(path, entries, topics):
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE entries (
            id INTEGER PRIMARY KEY,
            title TEXT, act TEXT, one_line TEXT,
            category TEXT, type TEXT, for_devs INTEGER,
            length INTEGER, n_notes INTEGER, flags TEXT,
            data TEXT NOT NULL
        );
        CREATE INDEX idx_cat ON entries(category);
        CREATE INDEX idx_type ON entries(type);
        CREATE TABLE topics (
            id INTEGER PRIMARY KEY,
            topic TEXT NOT NULL,
            family TEXT, style TEXT, section TEXT, band TEXT
        );
        CREATE INDEX idx_topic ON topics(topic, section);
        CREATE VIRTUAL TABLE fts USING fts5(
            title, act, one_line, scenes, body, tokenize='unicode61'
        );
    ''')
    conn.executemany(
        'INSERT INTO topics VALUES (?,?,?,?,?,?)',
        [(t['id'], t['topic'], t['family'], t['style'], t['section'], t['band'])
         for t in topics],
    )
    for e in entries:
        body = ' '.join([
            e['category_cn'], e['purpose'], e['role'], e['task'],
            ' '.join(e['constraints']), e['output'], e['interaction'],
            ' '.join(e['notes']),
        ])
        conn.execute(
            'INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (e['id'], e['title'], e['act'], e['one_line'], e['category'],
             e['type'], 1 if e['for_devs'] else 0, e['length'],
             len(e['notes']), ','.join(e['flags']),
             json.dumps(e, ensure_ascii=False)),
        )
        conn.execute(
            'INSERT INTO fts(rowid, title, act, one_line, scenes, body) VALUES (?,?,?,?,?,?)',
            (e['id'] + 1, bigram_text(e['title']), bigram_text(e['act']),
             bigram_text(e['one_line']), bigram_text(' '.join(e['scenes'])),
             bigram_text(body)),
        )
    conn.commit()
    conn.execute('VACUUM')
    conn.close()


def write_catalog(path, entries):
    lines = [
        '# 提示词知识库目录',
        '',
        '> 全部条目速查表。检索与组装请使用 `studio/`（`python studio/server.py`）。',
        '> 字段：id（CSV 行号，0 基）/ 标题 / 一句话定位 / 类型 / 注意数 / 质量标签。',
        '',
    ]
    by_cat = collections.defaultdict(list)
    for e in entries:
        by_cat[e['category']].append(e)
    flag_cn = {
        'incomplete': '残缺', 'language': '语言', 'duplicate': '重复',
        'vars': '变量', 'contradiction': '结构', 'fabricated': '虚构', 'risk': '风险',
    }
    for key, cn in CATS:
        items = by_cat.get(key, [])
        lines.append(f'## {cn}（{len(items)} 条）')
        lines.append('')
        lines.append('| id | 标题 | 一句话定位 | 类型 | 注意 | 标签 |')
        lines.append('|---:|---|---|---|---:|---|')
        for e in items:
            tags = ' '.join(flag_cn.get(f, f) for f in e['flags'])
            one = e['one_line'].replace('|', '\\|')
            title = e['title'].replace('|', '\\|')
            lines.append(f"| {e['id']} | {title} | {one} | {e['type']} | {len(e['notes'])} | {tags} |")
        lines.append('')
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines))


def write_readme(path, stats):
    cats = '、'.join(f"{c['cn']}{c['count']}" for c in stats['categories'])
    nw = stats['notes']['with_notes']
    if nw >= stats['total']:
        note_line = f'- 全部 {stats["total"]:,} 条都带有使用注意，共 {stats["notes"]["total_notes"]:,} 条提醒'
    else:
        note_line = f'- {nw:,} 条带有使用注意，共 {stats["notes"]["total_notes"]:,} 条提醒'
    text = f"""# 自有系统提示词知识库

> 由 `prompts.csv`（prompts.chat / awesome-chatgpt-prompts，CC0 1.0）与逐条中文解读、
> 终版语义分类合并而成。生成时间 {stats['generated_at']}。

## 内容

- **{stats['total']:,} 条**提示词，解读覆盖率 {stats['interp_coverage'] * 100:.1f}%
- 17 类目：{cats}
- 每条含：中文标题、一句话定位、作用与含义、结构拆解（角色/任务/约束/输出/交互/变量）、
  适用场景、使用注意、质量标签，以及逐字原文
{note_line}
- 重复正文：{stats['duplicates']['groups']} 组（记录于 `dup_of` 字段）

## 文件

| 文件 | 用途 |
|---|---|
| `entries.jsonl` | 权威数据（一行一条，UTF-8，可移植、可被任何程序消费） |
| `prompts.db` | SQLite 库：`entries`（全量条目）+ `topics`（专题分类，图片生成与编辑 806 条）+ `fts`（FTS5 中文二元组索引），同源生成 |
| `stats.json` | 统计信息与类目分布 |
| `catalog.md` | 全部条目速查表（按类目分组） |

## 条目字段

`id`（CSV 行号，0 基）、`act`（原始英文标题）、`title`（中文标题）、`category` / `category_cn`、
`type`（TEXT / STRUCTURED / IMAGE）、`for_devs`、`contributor`、`length`、
`one_line`、`purpose`、`role`、`task`、`constraints[]`、`output`、`interaction`、
`vars[]`、`scenes[]`、`notes[]`（使用注意）、`flags[]`（质量标签）、`prompt`（逐字原文）、
`dup_of`（可选，与哪条正文重复）。

质量标签：`incomplete` 残缺、`language` 语言、`duplicate` 重复、`vars` 变量、
`contradiction` 结构、`fabricated` 虚构、`risk` 风险边界。

## 重建

```bash
python tools/build_kb.py
```

数据集更新流程：替换 `prompts.csv` → 重跑 `.cache` 的解读/分类管线 →
`python tools/build_kb.py`。知识库与检索库同源生成，不会漂移。

## 使用

```bash
python studio/server.py                    # 打开本地工作台（浏览器）
python tools/cli.py search "写周报"        # 检索
python tools/cli.py show 1234              # 查看某条解读
python tools/cli.py compose 1234 --out my.md   # 以某条为基底组装系统提示词
python tools/cli.py scaffold --cat image-visual --out blank.md
```

工作台流程：描述任务 → 检索并挑一条最接近的基底 → 补全背景与变量 →
按「使用前自检」清单核对 → 复制或下载为系统提示词。

引擎代码：`tools/promptkit.py`（FTS5 检索 + 系统提示词组装），
工作台：`studio/server.py` + `studio/index.html`（仅监听 127.0.0.1，零第三方依赖）。

## 质量声明

这是社区自由提交的聚合数据，全量审计显示约 15.6% 条目存在残缺、拼写、变量缺陷、
内部矛盾等问题，均已在各条「使用注意」中标注。知识库提供**检索与参照**，
不构成对条目的质量背书；投入生产前请逐条审阅。
"""
    open(path, 'w', encoding='utf-8', newline='\n').write(text)


def main():
    ap = argparse.ArgumentParser(description='构建自有提示词知识库')
    ap.add_argument('--quiet', action='store_true')
    args = ap.parse_args()

    os.makedirs(KB_DIR, exist_ok=True)
    rows, interp, final = load_sources()
    if len(rows) != len(interp) or len(rows) != len(final):
        sys.exit(f'数据不完整：rows={len(rows)} interp={len(interp)} final={len(final)}')

    entries, dup_of = build_entries(rows, interp, final)
    topics = load_topics()
    if len(topics) != 806:
        sys.exit(f'专题分类不完整：{len(topics)} 条（应为 806）')
    stats = build_stats(entries, dup_of, topics)

    write_jsonl(os.path.join(KB_DIR, 'entries.jsonl'), entries)
    json.dump(stats, open(os.path.join(KB_DIR, 'stats.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    write_catalog(os.path.join(KB_DIR, 'catalog.md'), entries)
    write_readme(os.path.join(KB_DIR, 'README.md'), stats)
    write_db(os.path.join(KB_DIR, 'prompts.db'), entries, topics)

    if not args.quiet:
        print(f"知识库已生成：{len(entries):,} 条，17 类，解读覆盖 {stats['interp_coverage'] * 100:.1f}%")
        print(f"  带注意条目 {stats['notes']['with_notes']:,} 条 / {stats['notes']['total_notes']:,} 条提醒")
        print(f"  质量标签分布：{stats['flags']}")
        print(f"  重复正文：{stats['duplicates']['groups']} 组")
        print(f"  输出目录：{KB_DIR}")


if __name__ == '__main__':
    main()
