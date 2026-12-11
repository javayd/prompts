# -*- coding: utf-8 -*-
"""知识库检索与系统提示词组装引擎（零第三方依赖）。

KB        ：读取 kb/prompts.db（FTS5 全文检索）
search    ：中文二元组 + BM25 排序，支持类目/类型/开发者过滤
compose   ：把一条已解读提示词转成结构化系统提示词（角色/背景/任务/约束/输出/交互）
scaffold  ：无基底时的空白专家模板（含图片七要素）
"""
import json
import os
import re
import sqlite3
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, 'kb')
DB_FILE = os.path.join(KB_DIR, 'prompts.db')
STATS_FILE = os.path.join(KB_DIR, 'stats.json')

_CJK = re.compile(r'[\u4e00-\u9fff]+')
_VAR_RE = re.compile(r'\$\{[^}\n]{1,120}\}|\[[^\[\]\n]{1,80}\]')
_TOKEN_OK_RE = re.compile(r'\$\{[^{}\n]{1,120}\}|\[[^\[\]\n]{1,80}\]')
_ADVISORY_RE = re.compile(r'未指定|未明确|预期为|无法确定|没有明确')
_META_PREFIX = re.compile(r'(用|写作|以|写成|统一写|标注为)\s*$')
# 向 AI 索要提示词的元请求（不是可直接使用的系统提示词），非提示词类查询时降权
_META_REQUEST_RE = re.compile(
    r'索要|求一条|请求一条|求助|帮我写.{0,24}提示词|给(?:我|你).{0,12}提示词'
    r'|write me a prompt|give me a prompt|a prompt (?:to|that|for)\b|prompt to use',
    re.I)
_PROMPT_INTENT_RE = re.compile(r'提示词|prompt', re.I)


def replace_token(text, token, value):
    """字面替换，但跳过「用 X 标注 / 写作 X 形式」这类把占位符当约定写法的提及。"""
    if not token or token not in text:
        return text
    out, i = [], 0
    while True:
        j = text.find(token, i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        pre = text[max(0, j - 6):j]
        out.append(token if _META_PREFIX.search(pre) else value)
        i = j + len(token)
    return ''.join(out)
_LATIN_STOP = {
    'a', 'an', 'the', 'and', 'or', 'of', 'to', 'in', 'on', 'for', 'with',
    'is', 'are', 'be', 'as', 'at', 'by', 'it', 'this', 'that', 'you', 'your',
}

SECTION_HINTS = {
    'role': '设定模型的身份、专业水平与职责边界。写清领域、经验层次、以谁的口吻工作。',
    'background': '补充模型无法自行知道的业务背景：项目、受众、当前进展、成功标准。',
    'task': '用动词开头，一条主任务。避免把多个目标并列——先主线，再细节。',
    'constraints': '写死必须遵守与禁止的规则：范围、口径、伦理与合规边界、不得编造等。',
    'output': '规定格式（Markdown / JSON / 表格）、字段、长度、语言，最好给一个样式示例。',
    'interaction': '规定何时追问、何时停止、模糊输入如何澄清，避免模型自行假设。',
    'visual': '图片提示词的七要素：主体、场景、构图、镜头、光线、质感风格、输出规格。',
}

IMAGE_VISUAL_TEMPLATE = """- 主体：谁/什么，外观、动作、情绪
- 场景与环境：地点、时间、天气、氛围
- 构图与视角：景别、机位、透视、留白
- 镜头与景别：焦段、景深、特殊镜头效果
- 光线与色彩：光源、方向、色温、色调
- 质感与风格：材质、媒介、艺术风格、参考方向
- 输出规格：画幅比例、分辨率、用途平台"""


def bigram_text(s):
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


def query_tokens(q):
    toks = []
    for t in bigram_text(q).split():
        t = t.replace('"', '').strip()
        if not t:
            continue
        if len(t) < 2 and not _CJK.match(t):
            continue
        if t in _LATIN_STOP:
            continue
        if t not in toks:
            toks.append(t)
    return toks


class KB:
    def __init__(self, db_file=DB_FILE):
        if not os.path.exists(db_file):
            raise SystemExit('未找到知识库：请先运行 python tools/build_kb.py')
        self.conn = sqlite3.connect(db_file, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._stats = None

    def stats(self):
        if self._stats is None:
            with open(STATS_FILE, encoding='utf-8') as f:
                self._stats = json.load(f)
        return self._stats

    def categories(self):
        return self.stats()['categories']

    def entry(self, eid):
        with self._lock:
            row = self.conn.execute(
                'SELECT data FROM entries WHERE id = ?', (int(eid),)).fetchone()
            return json.loads(row['data']) if row else None

    def search(self, q='', cat='', type_='', topic='', dev=False, k=30, offset=0):
        with self._lock:
            return self._search(q, cat, type_, topic, dev, k, offset)

    def _search(self, q='', cat='', type_='', topic='', dev=False, k=30, offset=0):
        if k < 1:
            raise ValueError('k 必须为正整数')
        if offset < 0:
            raise ValueError('offset 不能为负')
        q = (q or '').strip()
        where, params = [], []
        if cat:
            where.append('e.category = ?')
            params.append(cat)
        if type_:
            where.append('e.type = ?')
            params.append(type_)
        if topic:
            where.append('e.id IN (SELECT id FROM topics WHERE topic = ?)')
            params.append(topic)
        if dev:
            where.append('e.for_devs = 1')
        filt = (' AND ' + ' AND '.join(where)) if where else ''

        tokens = query_tokens(q)
        if tokens:
            match = ' OR '.join('"%s"' % t for t in tokens)
            base = ('FROM fts JOIN entries e ON e.id = fts.rowid - 1 '
                    'WHERE fts MATCH ?' + filt)
            total = self.conn.execute(
                'SELECT count(*) ' + base, [match] + params).fetchone()[0]
            # 全量重排：分页切片基于同一确定性顺序，避免 offset 欠填与跨页重复
            rows = self.conn.execute(
                'SELECT e.id, e.title, e.act, e.one_line, e.category, e.type, '
                'e.for_devs, e.length, e.n_notes, e.flags, '
                'bm25(fts, 3.0, 2.5, 2.5, 1.5, 1.0) AS score ' + base +
                ' ORDER BY score',
                [match] + params).fetchall()
            needle = q.lower()
            prompt_intent = bool(_PROMPT_INTENT_RE.search(q))
            out = []
            for r in rows:
                score = -r['score']
                hay = (r['title'] + ' ' + r['act'] + ' ' + r['one_line']).lower()
                if len(needle) >= 2 and needle in hay:
                    score += 0.6
                title_hits = sum(1 for t in tokens if t in hay)
                if title_hits:
                    score += 0.25 * title_hits
                if not prompt_intent and _META_REQUEST_RE.search(
                        r['title'] + ' ' + r['act'] + ' ' + r['one_line']):
                    score *= 0.3
                out.append((score, r))
            out.sort(key=lambda x: -x[0])
            items = [self._compact(r, s) for s, r in out[offset:offset + k]]
            return {'total': total, 'items': items, 'query': q, 'tokens': tokens}

        base = 'FROM entries e WHERE 1=1' + filt
        total = self.conn.execute(
            'SELECT count(*) ' + base, params).fetchone()[0]
        rows = self.conn.execute(
            'SELECT e.id, e.title, e.act, e.one_line, e.category, e.type, '
            'e.for_devs, e.length, e.n_notes, e.flags ' + base +
            ' ORDER BY e.id LIMIT ? OFFSET ?', params + [k, offset]).fetchall()
        items = [self._compact(r, None) for r in rows]
        return {'total': total, 'items': items, 'query': q, 'tokens': []}

    @staticmethod
    def _compact(r, score):
        return {
            'id': r['id'], 'title': r['title'], 'act': r['act'],
            'one_line': r['one_line'], 'category': r['category'],
            'type': r['type'], 'for_devs': bool(r['for_devs']),
            'length': r['length'], 'n_notes': r['n_notes'],
            'flags': [f for f in (r['flags'] or '').split(',') if f],
            'score': round(score, 3) if score is not None else None,
        }


def _var_entries(entry):
    """从 vars 字段与正文字段里收集占位符，去重且保持出现顺序。"""
    found = []
    seen = set()

    def add(token, hint=''):
        token = token.strip()
        if not token or token in seen:
            return
        # 嵌套/残缺的花括号或方括号占位符无法安全替换，不展示
        if token[0] in '$[' and not _TOKEN_OK_RE.fullmatch(token):
            return
        seen.add(token)
        found.append({'token': token, 'hint': hint.strip()})

    for raw in entry.get('vars') or []:
        m = _TOKEN_OK_RE.search(str(raw))
        if m:
            hint = str(raw).replace(m.group(0), '').strip(' ，,。；;：:—-')
            add(m.group(0), hint)
        else:
            add(str(raw))
    text = '\n'.join(filter(None, [
        entry.get('role', ''), entry.get('task', ''),
        entry.get('output', ''), entry.get('interaction', ''),
        '\n'.join(entry.get('constraints') or []),
    ]))
    for m in _VAR_RE.finditer(text):
        add(m.group(0))
    return found


def compose(entry, background='', cat_for_hint=''):
    """把一条已解读提示词转成系统提示词结构。返回 sections / vars / warnings / rendered。"""
    if not entry:
        return scaffold(cat_for_hint)
    constraints = [str(c).strip() for c in (entry.get('constraints') or []) if str(c).strip()]
    role = entry.get('role') or ''
    task = entry.get('task') or ''
    output = entry.get('output') or ''
    interaction = entry.get('interaction') or ''

    sections = [
        {'key': 'role', 'label': '角色', 'text': role,
         'hint': SECTION_HINTS['role'], 'empty': not role},
        {'key': 'background', 'label': '背景与目标', 'text': '',
         'hint': SECTION_HINTS['background'], 'empty': not background.strip()},
        {'key': 'task', 'label': '任务', 'text': task,
         'hint': SECTION_HINTS['task'], 'empty': not task},
        {'key': 'constraints', 'label': '约束', 'items': constraints,
         'hint': SECTION_HINTS['constraints'], 'empty': not constraints},
        {'key': 'output', 'label': '输出格式', 'text': output,
         'hint': SECTION_HINTS['output'], 'empty': not output},
        {'key': 'interaction', 'label': '交互方式', 'text': interaction,
         'hint': SECTION_HINTS['interaction'], 'empty': not interaction},
    ]
    for s in sections:
        if s.get('text') and _ADVISORY_RE.search(s['text']):
            s['advisory'] = True
    if entry.get('category') == 'image-visual':
        sections.append({'key': 'visual', 'label': '画面要素', 'text': '',
                         'hint': SECTION_HINTS['visual'], 'empty': True,
                         'template': IMAGE_VISUAL_TEMPLATE})
    vars_ = _var_entries(entry)
    rendered = render_sections(sections, background=background)
    return {
        'base': {
            'id': entry['id'], 'title': entry['title'], 'act': entry['act'],
            'category': entry['category'], 'category_cn': entry['category_cn'],
            'one_line': entry['one_line'],
        },
        'sections': sections,
        'vars': vars_,
        'warnings': entry.get('notes') or [],
        'flags': entry.get('flags') or [],
        'rendered': rendered,
    }


def scaffold(cat=''):
    sections = [
        {'key': 'role', 'label': '角色', 'text': '',
         'hint': SECTION_HINTS['role'], 'empty': True},
        {'key': 'background', 'label': '背景与目标', 'text': '',
         'hint': SECTION_HINTS['background'], 'empty': True},
        {'key': 'task', 'label': '任务', 'text': '',
         'hint': SECTION_HINTS['task'], 'empty': True},
        {'key': 'constraints', 'label': '约束', 'items': [],
         'hint': SECTION_HINTS['constraints'], 'empty': True},
        {'key': 'output', 'label': '输出格式', 'text': '',
         'hint': SECTION_HINTS['output'], 'empty': True},
        {'key': 'interaction', 'label': '交互方式', 'text': '',
         'hint': SECTION_HINTS['interaction'], 'empty': True},
    ]
    if cat == 'image-visual':
        sections.insert(3, {'key': 'visual', 'label': '画面要素',
                            'text': '', 'hint': SECTION_HINTS['visual'],
                            'empty': True, 'template': IMAGE_VISUAL_TEMPLATE})
    return {
        'base': None,
        'sections': sections,
        'vars': [],
        'warnings': [],
        'flags': [],
        'rendered': render_sections(sections),
        'blank': True,
    }


def render_sections(sections, background='', values=None):
    values = values or {}
    parts = []
    for s in sections:
        key = s['key']
        if key == 'background':
            text = background.strip()
        elif key == 'constraints':
            items = [str(x).strip() for x in s.get('items') or [] if str(x).strip()]
            text = '\n'.join('- ' + it for it in items)
        else:
            text = (s.get('text') or '').strip()
        if not text:
            continue
        for tok, val in values.items():
            if val:
                text = replace_token(text, tok, val)
        parts.append('# %s\n%s' % (s['label'], text))
    return '\n\n'.join(parts)
