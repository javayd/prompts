# -*- coding: utf-8 -*-
"""预编译静态工作台数据。

产物（供 GitHub Pages 直接使用，无需 Python/SQLite）：
  studio/data/manifest.json     索引元信息（版本、计数、avgdl、权重、分片大小）
  studio/data/stats.json        统计信息（与 kb/stats.json 一致）
  studio/data/meta.json         条目摘要（检索结果与过滤所需字段）
  studio/data/index/tokens.json 词表（按字典序）
  studio/data/index/postings.bin 倒排表：uint32 计数 + uint32(doc | qf<<16)
  studio/data/index/docstats.bin 每篇文档的 token 总数（uint16）
  studio/data/entries/NNN.json  条目正文分片（每片 128 条）
  tests/fixtures/*.json         前后端同口径校验夹具（黄金查询 / 组装）

用法：python -X utf8 tools/build_static.py
数据一致性校验：CI 中重建后运行 `git diff --exit-code studio/data tests/fixtures`。
"""
import array
import hashlib
import json
import math
import os
import shutil
import sqlite3
import sys
import collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from promptkit import (  # noqa: E402
    bigram_text, query_tokens, compose, scaffold,
    _META_REQUEST_RE, _PROMPT_INTENT_RE,
)
from golden import GOLDEN, THRESHOLDS  # noqa: E402

ENTRIES_FILE = os.path.join(ROOT, 'kb', 'entries.jsonl')
STATS_FILE = os.path.join(ROOT, 'kb', 'stats.json')
DB_FILE = os.path.join(ROOT, 'kb', 'prompts.db')
DATA_DIR = os.path.join(ROOT, 'studio', 'data')
FIXTURE_DIR = os.path.join(ROOT, 'tests', 'fixtures')

COLS = ['title', 'act', 'one_line', 'scenes', 'body']
WEIGHTS = [3.0, 2.5, 2.5, 1.5, 1.0]
K1, B = 1.2, 0.75
SHARD_SIZE = 128


def dump_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')


def write_array(path, typecode, values):
    arr = array.array(typecode, values)
    if sys.byteorder != 'little':
        arr.byteswap()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(arr.tobytes())


def load_entries():
    entries = []
    with open(ENTRIES_FILE, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    entries.sort(key=lambda e: e['id'])
    assert [e['id'] for e in entries] == list(range(len(entries))), 'id 必须连续'
    return entries


def field_tokens(entry):
    fields = [
        entry['title'],
        entry['act'],
        entry['one_line'],
        ' '.join(entry.get('scenes') or []),
        ' '.join([
            entry.get('category_cn') or '', entry.get('purpose') or '',
            entry.get('role') or '', entry.get('task') or '',
            ' '.join(entry.get('constraints') or []), entry.get('output') or '',
            entry.get('interaction') or '', ' '.join(entry.get('notes') or []),
        ]),
    ]
    return [bigram_text(x).split() for x in fields]


def build_index(entries):
    postings = collections.defaultdict(list)
    doc_len = []
    meta = []
    for i, e in enumerate(entries):
        freq = collections.defaultdict(int)
        D = 0
        for c, toks in enumerate(field_tokens(e)):
            D += len(toks)
            w = int(round(WEIGHTS[c] * 2))
            for t in toks:
                freq[t] += w
        assert D <= 65535, f'文档 {e["id"]} token 数超限'
        doc_len.append(D)
        for t, qf in freq.items():
            assert qf <= 65535, f'文档 {e["id"]} 词频超限'
            postings[t].append((i, qf))
        meta.append({
            'id': e['id'],
            'title': e.get('title') or '',
            'act': e.get('act') or '',
            'one_line': e.get('one_line') or '',
            'category': e.get('category') or '',
            'type': e.get('type') or '',
            'for_devs': bool(e.get('for_devs')),
            'length': int(e.get('length') or 0),
            'n_notes': len(e.get('notes') or []),
            'flags': [f for f in (e.get('flags') or []) if f],
            'topic': '',
        })
    tokens = sorted(postings)
    return postings, tokens, doc_len, meta


def load_image_ids():
    conn = sqlite3.connect(DB_FILE)
    try:
        return {r[0] for r in conn.execute("SELECT id FROM topics WHERE topic='image'")}
    finally:
        conn.close()


class RefIndex:
    """与 studio/engine.js 同口径的参考实现，用于生成测试夹具。"""

    def __init__(self, entries, postings, tokens, doc_len, meta):
        self.entries = entries
        self.postings = postings
        self.doc_len = doc_len
        self.meta = meta
        self.N = len(entries)
        self.avgdl = round(sum(doc_len) / self.N, 6)  # 与 manifest 同值，保证 JS 端口精确一致
        self.pass_cache = {}

    def _passes(self, m, cat, type_, topic, dev):
        return ((not cat or m['category'] == cat)
                and (not type_ or m['type'] == type_)
                and (not topic or m['topic'] == topic)
                and (not dev or m['for_devs']))

    def search(self, q='', cat='', type_='', topic='', dev=False, k=30, offset=0):
        q = (q or '').strip()
        toks = query_tokens(q)
        if toks:
            scores = collections.defaultdict(float)
            for t in toks:
                plist = self.postings.get(t)
                if not plist:
                    continue
                df = len(plist)
                idf = math.log((self.N - df + 0.5) / (df + 0.5))
                if idf <= 0:
                    idf = 1e-6
                for d, qf in plist:
                    m = self.meta[d]
                    if not self._passes(m, cat, type_, topic, dev):
                        continue
                    D = self.doc_len[d]
                    scores[d] += idf * (qf * (K1 + 1)) / (
                        qf + K1 * (1 - B + B * D / self.avgdl))
            total = len(scores)
            order = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
            needle = q.lower()
            prompt_intent = bool(_PROMPT_INTENT_RE.search(q))
            adj = []
            for d, base in order:
                m = self.meta[d]
                s = base
                hay = (m['title'] + ' ' + m['act'] + ' ' + m['one_line']).lower()
                if len(needle) >= 2 and needle in hay:
                    s += 0.6
                s += 0.25 * sum(1 for t in toks if t in hay)
                if not prompt_intent and _META_REQUEST_RE.search(
                        m['title'] + ' ' + m['act'] + ' ' + m['one_line']):
                    s *= 0.3
                adj.append((s, d))
            adj.sort(key=lambda x: -x[0])
            items = [self._compact(self.meta[d], s) for s, d in adj[offset:offset + k]]
        else:
            filtered = [m for m in self.meta if self._passes(m, cat, type_, topic, dev)]
            total = len(filtered)
            items = [self._compact(m, None) for m in filtered[offset:offset + k]]
        return {'total': total, 'items': items, 'query': q, 'tokens': toks}

    @staticmethod
    def _compact(m, score):
        return {
            'id': m['id'], 'title': m['title'], 'act': m['act'],
            'one_line': m['one_line'], 'category': m['category'],
            'type': m['type'], 'for_devs': m['for_devs'],
            'length': m['length'], 'n_notes': m['n_notes'],
            'flags': list(m['flags']),
            'score': round(score, 3) if score is not None else None,
        }


def main():
    entries = load_entries()
    with open(STATS_FILE, encoding='utf-8') as f:
        stats = json.load(f)
    assert stats['total'] == len(entries)

    image_ids = load_image_ids()
    postings, tokens, doc_len, meta = build_index(entries)
    for m in meta:
        if m['id'] in image_ids:
            m['topic'] = 'image'

    # ---- studio/data ----
    if os.path.isdir(DATA_DIR):
        shutil.rmtree(DATA_DIR)
    os.makedirs(os.path.join(DATA_DIR, 'index'), exist_ok=True)
    os.makedirs(os.path.join(DATA_DIR, 'entries'), exist_ok=True)

    shutil.copyfile(STATS_FILE, os.path.join(DATA_DIR, 'stats.json'))
    dump_json(os.path.join(DATA_DIR, 'meta.json'), meta)
    dump_json(os.path.join(DATA_DIR, 'index', 'tokens.json'), tokens)

    counts, flat = [], []
    for t in tokens:
        plist = postings[t]
        counts.append(len(plist))
        for d, qf in plist:
            flat.append((d & 0xFFFF) | ((qf & 0xFFFF) << 16))
    write_array(os.path.join(DATA_DIR, 'index', 'postings.bin'), 'I', counts + flat)
    write_array(os.path.join(DATA_DIR, 'index', 'docstats.bin'), 'H', doc_len)

    shard_count = (len(entries) + SHARD_SIZE - 1) // SHARD_SIZE
    for s in range(shard_count):
        chunk = entries[s * SHARD_SIZE:(s + 1) * SHARD_SIZE]
        dump_json(os.path.join(DATA_DIR, 'entries', '%03d.json' % s), {'entries': chunk})

    with open(ENTRIES_FILE, 'rb') as f:
        source_sha = hashlib.sha256(f.read()).hexdigest()
    manifest = {
        'version': 1,
        'n': len(entries),
        'avgdl': round(sum(doc_len) / len(entries), 6),
        'vendor': {'k1': K1, 'b': B, 'weights': WEIGHTS},
        'shard_size': SHARD_SIZE,
        'shards': shard_count,
        'tokens': len(tokens),
        'postings': len(flat),
        'source_sha256': source_sha,
    }
    dump_json(os.path.join(DATA_DIR, 'manifest.json'), manifest)

    # ---- 测试夹具（与 JS 引擎同口径） ----
    ref = RefIndex(entries, postings, tokens, doc_len, meta)
    golden_ids = {g['q']: [it['id'] for it in ref.search(g['q'], k=10)['items']]
                  for g in GOLDEN}
    golden_out = [{'q': g['q'], 'cats': sorted(g['cats']), 'max_rank': g['max_rank']}
                  for g in GOLDEN]
    dump_json(os.path.join(FIXTURE_DIR, 'golden.json'),
              {'golden': golden_out, 'thresholds': THRESHOLDS})
    dump_json(os.path.join(FIXTURE_DIR, 'search_expected.json'), golden_ids)

    image_id = next(e['id'] for e in entries if e['category'] == 'image-visual')
    sample_ids = [0, 476, 2019, image_id]
    compose_expected = {
        'compose': {str(i): compose(entries[i], background='', cat_for_hint=entries[i]['category'])
                    for i in sample_ids},
        'scaffold': {'default': scaffold(''), 'image-visual': scaffold('image-visual')},
    }
    dump_json(os.path.join(FIXTURE_DIR, 'compose_expected.json'), compose_expected)

    print('static data written:', os.path.relpath(DATA_DIR, ROOT))
    print('  entries %d, shards %d, tokens %d, postings %d, avgdl %.3f'
          % (len(entries), shard_count, len(tokens), len(flat), manifest['avgdl']))
    print('fixtures written:', os.path.relpath(FIXTURE_DIR, ROOT))


if __name__ == '__main__':
    main()
