'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Engine = require('../studio/engine.js');

const DATA = path.join(__dirname, '..', 'studio', 'data');
const FIX = path.join(__dirname, 'fixtures');

const readJSON = p => JSON.parse(fs.readFileSync(p, 'utf8'));
const fixture = name => readJSON(path.join(FIX, name));

const idx = Engine.parseIndex({
  tokens: readJSON(path.join(DATA, 'index', 'tokens.json')),
  meta: readJSON(path.join(DATA, 'meta.json')),
  manifest: readJSON(path.join(DATA, 'manifest.json')),
  stats: readJSON(path.join(DATA, 'stats.json')),
  docStats: fs.readFileSync(path.join(DATA, 'index', 'docstats.bin')),
  postings: fs.readFileSync(path.join(DATA, 'index', 'postings.bin')),
});
const stats = idx.stats;
const goldenDoc = fixture('golden.json');
const searchExpected = fixture('search_expected.json');
const composeExpected = fixture('compose_expected.json');

const shardCache = new Map();
function entryById(id) {
  const s = Math.floor(id / idx.manifest.shard_size);
  if (!shardCache.has(s)) {
    const name = String(s).padStart(3, '0') + '.json';
    shardCache.set(s, readJSON(path.join(DATA, 'entries', name)).entries);
  }
  const entry = shardCache.get(s).find(e => e.id === id);
  assert.ok(entry, '条目 ' + id + ' 应存在于分片 ' + s);
  return entry;
}

test('分词与查询词元与 Python 同口径', () => {
  assert.equal(Engine.bigramText('写周报'), '写周 周报');
  assert.equal(Engine.bigramText('MidJourney 海报'), 'midjourney 海报');
  assert.equal(Engine.bigramText('a b'), 'a b');
  assert.deepEqual(Engine.queryTokens('写周报'), ['写周', '周报']);
  assert.deepEqual(Engine.queryTokens('the "写周报"'), ['写周', '周报']);
  assert.deepEqual(Engine.queryTokens('😀'), []);
  assert.deepEqual(Engine.queryTokens(''), []);
});

test('索引结构自洽', () => {
  assert.equal(idx.words.length, idx.manifest.tokens);
  assert.equal(idx.meta.length, idx.manifest.n);
  assert.equal(idx.lens.length, idx.meta.length);
  assert.equal(idx.N, idx.manifest.n);
  const words = idx.words;
  const cpCmp = (a, b) => {
    const A = Array.from(a), B = Array.from(b);
    const n = Math.min(A.length, B.length);
    for (let i = 0; i < n; i++) {
      const d = A[i].codePointAt(0) - B[i].codePointAt(0);
      if (d) return d;
    }
    return A.length - B.length;
  };
  for (let i = 1; i < words.length; i++) {
    assert.ok(cpCmp(words[i - 1], words[i]) < 0, '词表应按码点严格升序去重');
  }
  let sum = 0;
  for (let i = 0; i < idx.counts.length; i++) sum += idx.counts[i];
  assert.equal(sum, idx.manifest.postings);
  assert.equal(idx.postings.length, idx.manifest.postings + idx.words.length);
  for (let i = 0; i < 2000; i++) {
    const p = idx.postings[idx.postings.length - 1 - i];
    assert.ok((p & 0xFFFF) < idx.N, '倒排 doc 越界');
    assert.ok((p >>> 16) > 0, '倒排 qf 应为正');
  }
});

test('黄金查询与 Python 参考实现逐条一致', () => {
  for (const g of goldenDoc.golden) {
    const got = Engine.search(idx, { q: g.q, k: 10 }).items.map(it => it.id);
    assert.deepEqual(got, searchExpected[g.q], '查询「' + g.q + '」排序不一致');
  }
});

test('黄金查询命中率满足门禁', () => {
  const thresholds = goldenDoc.thresholds;
  let top1 = 0, top5 = 0;
  const failures = [];
  for (const g of goldenDoc.golden) {
    const cats = Engine.search(idx, { q: g.q, k: 5 }).items.map(it => it.category);
    top1 += cats.length > 0 && g.cats.includes(cats[0]) ? 1 : 0;
    top5 += cats.slice(0, 5).some(c => g.cats.includes(c)) ? 1 : 0;
    const rank = cats.findIndex(c => g.cats.includes(c)) + 1;
    if (!rank || rank > g.max_rank) {
      failures.push(g.q + '：期望 ' + g.cats.join('/') + ' 进前 ' + g.max_rank + '，实得 ' + cats.join(','));
    }
  }
  assert.deepEqual(failures, []);
  assert.ok(top1 / goldenDoc.golden.length >= thresholds.top1_rate);
  assert.ok(top5 / goldenDoc.golden.length >= thresholds.top5_rate);
});

test('检索延迟在门禁内', () => {
  const queries = goldenDoc.golden.map(g => g.q);
  const times = [];
  for (let round = 0; round < 3; round++) {
    for (const q of queries) {
      const t0 = process.hrtime.bigint();
      Engine.search(idx, { q, k: 30 });
      times.push(Number(process.hrtime.bigint() - t0) / 1e6);
    }
  }
  times.sort((a, b) => a - b);
  const p95 = times[Math.floor(times.length * 0.95) - 1];
  assert.ok(p95 < goldenDoc.thresholds.search_p95_ms_inproc,
    'p95=' + p95.toFixed(1) + 'ms 超过门禁');
});

test('过滤条件精确', () => {
  const all = Engine.search(idx, { q: '合同审查', k: 30 });
  const legal = Engine.search(idx, { q: '合同审查', cat: 'legal', k: 30 });
  assert.ok(legal.total > 0);
  assert.ok(legal.total <= all.total);
  assert.ok(legal.items.every(it => it.category === 'legal'));

  const img = Engine.search(idx, { q: '海报', type: 'IMAGE', k: 30 });
  assert.ok(img.total > 0);
  assert.ok(img.items.every(it => it.type === 'IMAGE'));

  const dev = Engine.search(idx, { q: '代码审查', dev: true, k: 30 });
  assert.ok(dev.total > 0);
  assert.ok(dev.items.every(it => it.for_devs));

  const dataCat = Engine.search(idx, { cat: 'data', k: 5 });
  const dataStat = stats.categories.find(c => c.key === 'data');
  assert.equal(dataCat.total, dataStat.count);
  assert.ok(dataCat.items.every(it => it.category === 'data'));

  const combo = Engine.search(idx, { q: '给我一个模板', cat: 'legal', type: 'TEXT', dev: true, k: 10 });
  assert.ok(combo.items.every(it => it.category === 'legal' && it.type === 'TEXT' && it.for_devs));

  const topic = Engine.search(idx, { topic: 'image', k: 2000 });
  assert.equal(topic.total, 806);
  assert.ok(topic.items.some(it => it.id === 456));
  const visual = Engine.search(idx, { cat: 'image-visual', k: 2000 });
  assert.ok(!visual.items.some(it => it.id === 2019));
});

test('分页与全量一致', () => {
  const full = Engine.search(idx, { q: '数据分析', k: 35 });
  const pages = [];
  for (let off = 0; off < 35; off += 7) {
    const page = Engine.search(idx, { q: '数据分析', k: 7, offset: off }).items;
    assert.equal(page.length, full.items.slice(off, off + 7).length, 'offset=' + off + ' 欠填或错位');
    pages.push(...page);
  }
  assert.deepEqual(pages.map(it => it.id), full.items.map(it => it.id));
  assert.equal(new Set(pages.map(it => it.id)).size, pages.length);
  const beyond = Engine.search(idx, { q: '数据分析', k: 10, offset: full.total + 100 });
  assert.deepEqual(beyond.items, []);
  assert.equal(beyond.total, full.total);
});

test('特殊查询不崩溃', () => {
  for (const q of ['c++', '"写周报"', 'a AND b', '100%', '😀', '   ',
    "O'Reilly", '代码; DROP TABLE entries;--', '***', '[my placeholder]']) {
    const res = Engine.search(idx, { q, k: 5 });
    assert.ok(Array.isArray(res.items), '查询崩溃：' + JSON.stringify(q));
  }
  assert.equal(Engine.search(idx, { k: 1 }).total, 2956);
});

test('空查询浏览按 id 顺序', () => {
  const res = Engine.search(idx, { k: 5 });
  assert.deepEqual(res.items.map(it => it.id), [0, 1, 2, 3, 4]);
  assert.equal(res.total, 2956);
  assert.equal(res.items[0].score, null);
});

test('元请求条目语义', () => {
  const normal = Engine.search(idx, { q: '数据分析', k: 5 });
  assert.notEqual(normal.items[0].id, 2482, '任务型查询不应被元请求抢占首位');
  const explicit = Engine.search(idx, { q: '索要数据分析看板提示词', k: 10 });
  assert.ok(explicit.items.some(it => it.id === 2482), '明确索要时元请求条目应可达');
});

test('非法参数抛错', () => {
  assert.throws(() => Engine.search(idx, { q: '周报', k: 0 }), /k 必须为正整数/);
  assert.throws(() => Engine.search(idx, { q: '周报', k: 5, offset: -1 }), /offset 不能为负/);
});

test('组装结果与 Python 参考实现一致', () => {
  for (const [id, expected] of Object.entries(composeExpected.compose)) {
    const got = Engine.compose(entryById(Number(id)), '', entryById(Number(id)).category);
    assert.deepEqual(got, expected, '条目 ' + id + ' 组装不一致');
  }
});

test('空白脚手架与 Python 参考实现一致', () => {
  assert.deepEqual(Engine.scaffold(''), composeExpected.scaffold.default);
  assert.deepEqual(Engine.scaffold('image-visual'), composeExpected.scaffold['image-visual']);
  assert.deepEqual(Engine.compose(null, '', 'image-visual'), composeExpected.scaffold['image-visual']);
});

test('分片覆盖全部条目且 id 连续', () => {
  const shardSize = idx.manifest.shard_size;
  const shards = idx.manifest.shards;
  const ids = [];
  for (let s = 0; s < shards; s++) {
    const name = String(s).padStart(3, '0') + '.json';
    const entries = readJSON(path.join(DATA, 'entries', name)).entries;
    const expectLen = s === shards - 1
      ? idx.manifest.n - shardSize * (shards - 1) : shardSize;
    assert.equal(entries.length, expectLen, '分片 ' + s + ' 条目数不符');
    ids.push(...entries.map(e => e.id));
  }
  assert.deepEqual(ids, Array.from({ length: idx.manifest.n }, (_, i) => i));
});
