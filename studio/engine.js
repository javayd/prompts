/* 静态检索与组装引擎：浏览器与 Node 测试共用，口径与 Python 版一致（二元组 + BM25）。 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('./core.js'));
  else root.SPEngine = factory(root.SPKit);
})(typeof self !== 'undefined' ? self : this, function (core) {
  'use strict';

  const WEIGHTS = [3.0, 2.5, 2.5, 1.5, 1.0];
  const K1 = 1.2, B = 0.75;
  const CJK_RUN = /[\u4e00-\u9fff]+/g;
  const LATIN_STOP = new Set([
    'a', 'an', 'the', 'and', 'or', 'of', 'to', 'in', 'on', 'for', 'with',
    'is', 'are', 'be', 'as', 'at', 'by', 'it', 'this', 'that', 'you', 'your',
  ]);
  const META_REQUEST_RE = /索要|求一条|请求一条|求助|帮我写.{0,24}提示词|给(?:我|你).{0,12}提示词|write me a prompt|give me a prompt|a prompt (?:to|that|for)\b|prompt to use/i;
  const PROMPT_INTENT_RE = /提示词|prompt/i;

  function bigramText(s) {
    s = String(s == null ? '' : s).toLowerCase();
    const out = [];
    let pos = 0, m;
    CJK_RUN.lastIndex = 0;
    while ((m = CJK_RUN.exec(s))) {
      out.push(s.slice(pos, m.index));
      const run = m[0];
      if (run.length === 1) out.push(run);
      else for (let i = 0; i + 1 < run.length; i++) out.push(run.slice(i, i + 2));
      pos = m.index + run.length;
    }
    out.push(s.slice(pos));
    return out.join(' ').split(/\s+/).filter(Boolean).join(' ');
  }

  function queryTokens(q) {
    const toks = [];
    bigramText(q).split(' ').forEach(raw => {
      const t = raw.replace(/"/g, '').trim();
      if (!t) return;
      if (Array.from(t).length < 2 && !/^[\u4e00-\u9fff]/.test(t)) return;
      if (LATIN_STOP.has(t)) return;
      if (toks.indexOf(t) < 0) toks.push(t);
    });
    return toks;
  }

  function toArrayBuffer(b) {
    if (b instanceof ArrayBuffer) return b;
    return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
  }

  /* postings.bin 布局：前 T 个 uint32 为各词条命中文档数，其后为紧凑倒排 (doc | qf<<16)。 */
  function parseIndex(assets) {
    const words = assets.tokens;
    const meta = assets.meta;
    const wordIndex = new Map();
    words.forEach((w, i) => wordIndex.set(w, i));
    const u32 = new Uint32Array(toArrayBuffer(assets.postings));
    const lens = new Uint16Array(toArrayBuffer(assets.docStats));
    const T = words.length;
    const counts = new Uint32Array(T);
    const offsets = new Uint32Array(T);
    let acc = T;
    for (let i = 0; i < T; i++) {
      counts[i] = u32[i];
      offsets[i] = acc;
      acc += counts[i];
    }
    if (acc !== u32.length) throw new Error('倒排索引长度不一致');
    if (lens.length !== meta.length) throw new Error('文档长度表与条目数不一致');
    return {
      words, wordIndex, postings: u32, counts, offsets, lens, meta,
      manifest: assets.manifest, stats: assets.stats,
      N: meta.length, avgdl: assets.manifest.avgdl, base: '',
    };
  }

  async function loadIndex(base) {
    base = base || 'data/';
    if (!/\/$/.test(base)) base += '/';
    const getJSON = async p => {
      const r = await fetch(base + p);
      if (!r.ok) throw new Error('数据加载失败：' + p);
      return r.json();
    };
    const getBuf = async p => {
      const r = await fetch(base + p);
      if (!r.ok) throw new Error('数据加载失败：' + p);
      return r.arrayBuffer();
    };
    const [manifest, tokens, meta, stats, docStats, postings] = await Promise.all([
      getJSON('manifest.json'), getJSON('index/tokens.json'), getJSON('meta.json'),
      getJSON('stats.json'), getBuf('index/docstats.bin'), getBuf('index/postings.bin'),
    ]);
    const idx = parseIndex({ tokens, postings, docStats, meta, manifest, stats });
    idx.base = base;
    return idx;
  }

  function passes(m, cat, type, topic, dev) {
    return (!cat || m.category === cat)
      && (!type || m.type === type)
      && (!topic || m.topic === topic)
      && (!dev || !!m.for_devs);
  }

  function compact(m, score) {
    return {
      id: m.id, title: m.title, act: m.act, one_line: m.one_line,
      category: m.category, type: m.type, for_devs: !!m.for_devs,
      length: m.length, n_notes: m.n_notes, flags: m.flags || [],
      score: score == null ? null : Math.round(score * 1000) / 1000,
    };
  }

  function search(idx, opts) {
    opts = opts || {};
    const q = (opts.q == null ? '' : String(opts.q)).trim();
    const cat = opts.cat || '', type = opts.type || '';
    const topic = opts.topic || '', dev = !!opts.dev;
    const k = opts.k == null ? 30 : Number(opts.k);
    const offset = opts.offset == null ? 0 : Number(opts.offset);
    if (!(k >= 1)) throw new Error('k 必须为正整数');
    if (!(offset >= 0)) throw new Error('offset 不能为负');
    const toks = queryTokens(q);
    if (toks.length) {
      const scores = new Map();
      for (const t of toks) {
        const ti = idx.wordIndex.get(t);
        if (ti === undefined) continue;
        const df = idx.counts[ti];
        if (!df) continue;
        let idf = Math.log((idx.N - df + 0.5) / (df + 0.5));
        if (!(idf > 0)) idf = 1e-6;
        const start = idx.offsets[ti], end = start + df;
        for (let p = start; p < end; p++) {
          const packed = idx.postings[p];
          const d = packed & 0xFFFF, qf = packed >>> 16;
          const m = idx.meta[d];
          if (!passes(m, cat, type, topic, dev)) continue;
          const D = idx.lens[d];
          scores.set(d, (scores.get(d) || 0)
            + idf * (qf * (K1 + 1)) / (qf + K1 * (1 - B + B * D / idx.avgdl)));
        }
      }
      const total = scores.size;
      const order = Array.from(scores.entries()).sort((a, b) => (b[1] - a[1]) || (a[0] - b[0]));
      const needle = q.toLowerCase();
      const promptIntent = PROMPT_INTENT_RE.test(q);
      const adj = order.map(pair => {
        const d = pair[0];
        const m = idx.meta[d];
        let s = pair[1];
        const hay = (m.title + ' ' + m.act + ' ' + m.one_line).toLowerCase();
        if (needle.length >= 2 && hay.indexOf(needle) >= 0) s += 0.6;
        let hits = 0;
        for (const t of toks) if (hay.indexOf(t) >= 0) hits++;
        s += 0.25 * hits;
        if (!promptIntent && META_REQUEST_RE.test(m.title + ' ' + m.act + ' ' + m.one_line)) s *= 0.3;
        return [s, d];
      });
      adj.sort((a, b) => b[0] - a[0]);
      const items = adj.slice(offset, offset + k).map(pair => compact(idx.meta[pair[1]], pair[0]));
      return { total, items, query: q, tokens: toks };
    }
    const filtered = idx.meta.filter(m => passes(m, cat, type, topic, dev));
    return {
      total: filtered.length,
      items: filtered.slice(offset, offset + k).map(m => compact(m, null)),
      query: q, tokens: [],
    };
  }

  /* ---------- 组装（与 tools/promptkit.py 同口径） ---------- */
  const SECTION_HINTS = {
    role: '设定模型的身份、专业水平与职责边界。写清领域、经验层次、以谁的口吻工作。',
    background: '补充模型无法自行知道的业务背景：项目、受众、当前进展、成功标准。',
    task: '用动词开头，一条主任务。避免把多个目标并列——先主线，再细节。',
    constraints: '写死必须遵守与禁止的规则：范围、口径、伦理与合规边界、不得编造等。',
    output: '规定格式（Markdown / JSON / 表格）、字段、长度、语言，最好给一个样式示例。',
    interaction: '规定何时追问、何时停止、模糊输入如何澄清，避免模型自行假设。',
    visual: '图片提示词的七要素：主体、场景、构图、镜头、光线、质感风格、输出规格。',
  };
  const IMAGE_VISUAL_TEMPLATE = [
    '- 主体：谁/什么，外观、动作、情绪',
    '- 场景与环境：地点、时间、天气、氛围',
    '- 构图与视角：景别、机位、透视、留白',
    '- 镜头与景别：焦段、景深、特殊镜头效果',
    '- 光线与色彩：光源、方向、色温、色调',
    '- 质感与风格：材质、媒介、艺术风格、参考方向',
    '- 输出规格：画幅比例、分辨率、用途平台',
  ].join('\n');
  const ADVISORY_RE = /未指定|未明确|预期为|无法确定|没有明确/;
  const TOKEN_SRC = '\\$\\{[^}\\n]{1,120}\\}|\\[[^\\[\\]\\n]{1,80}\\]';
  const TOKEN_ONE = new RegExp(TOKEN_SRC);
  const TOKEN_ALL = new RegExp(TOKEN_SRC, 'g');
  const TOKEN_FULL = new RegExp('^(?:' + TOKEN_SRC + ')$');

  function varEntries(entry) {
    const found = [], seen = new Set();
    const add = (token, hint) => {
      token = String(token == null ? '' : token).trim();
      hint = String(hint == null ? '' : hint).trim();
      if (!token || seen.has(token)) return;
      if ('$['.indexOf(token[0]) >= 0 && !TOKEN_FULL.test(token)) return;
      seen.add(token);
      found.push({ token, hint });
    };
    (entry.vars || []).forEach(raw => {
      const s = String(raw);
      const m = s.match(TOKEN_ONE);
      if (m) add(m[0], s.replace(m[0], '').replace(/^[\s，,。；;：:—-]+/, '').replace(/[\s，,。；;：:—-]+$/, ''));
      else add(s);
    });
    const text = [
      entry.role || '', entry.task || '', entry.output || '', entry.interaction || '',
      (entry.constraints || []).join('\n'),
    ].filter(Boolean).join('\n');
    for (const m of text.matchAll(TOKEN_ALL)) add(m[0], '');
    return found;
  }

  function compose(entry, background, catForHint) {
    if (!entry) return scaffold(catForHint);
    const constraints = (entry.constraints || [])
      .map(c => String(c).trim()).filter(Boolean);
    const sections = [
      { key: 'role', label: '角色', text: entry.role || '', hint: SECTION_HINTS.role, empty: !entry.role },
      { key: 'background', label: '背景与目标', text: '', hint: SECTION_HINTS.background, empty: !String(background || '').trim() },
      { key: 'task', label: '任务', text: entry.task || '', hint: SECTION_HINTS.task, empty: !entry.task },
      { key: 'constraints', label: '约束', items: constraints, hint: SECTION_HINTS.constraints, empty: !constraints.length },
      { key: 'output', label: '输出格式', text: entry.output || '', hint: SECTION_HINTS.output, empty: !entry.output },
      { key: 'interaction', label: '交互方式', text: entry.interaction || '', hint: SECTION_HINTS.interaction, empty: !entry.interaction },
    ];
    sections.forEach(s => { if (s.text && ADVISORY_RE.test(s.text)) s.advisory = true; });
    if (entry.category === 'image-visual') {
      sections.push({
        key: 'visual', label: '画面要素', text: '', hint: SECTION_HINTS.visual,
        empty: true, template: IMAGE_VISUAL_TEMPLATE,
      });
    }
    return {
      base: {
        id: entry.id, title: entry.title, act: entry.act,
        category: entry.category, category_cn: entry.category_cn,
        one_line: entry.one_line,
      },
      sections,
      vars: varEntries(entry),
      warnings: entry.notes || [],
      flags: entry.flags || [],
      rendered: core.renderMD(sections, {}),
    };
  }

  function scaffold(cat) {
    const sections = [
      { key: 'role', label: '角色', text: '', hint: SECTION_HINTS.role, empty: true },
      { key: 'background', label: '背景与目标', text: '', hint: SECTION_HINTS.background, empty: true },
      { key: 'task', label: '任务', text: '', hint: SECTION_HINTS.task, empty: true },
      { key: 'constraints', label: '约束', items: [], hint: SECTION_HINTS.constraints, empty: true },
      { key: 'output', label: '输出格式', text: '', hint: SECTION_HINTS.output, empty: true },
      { key: 'interaction', label: '交互方式', text: '', hint: SECTION_HINTS.interaction, empty: true },
    ];
    if (cat === 'image-visual') {
      sections.splice(3, 0, {
        key: 'visual', label: '画面要素', text: '', hint: SECTION_HINTS.visual,
        empty: true, template: IMAGE_VISUAL_TEMPLATE,
      });
    }
    return {
      base: null, sections, vars: [], warnings: [], flags: [],
      rendered: core.renderMD(sections, {}), blank: true,
    };
  }

  return {
    bigramText, queryTokens, parseIndex, loadIndex, search, compose, scaffold,
    WEIGHTS, K1, B,
  };
});
