# 系统提示词工坊

把 2,956 条经逐条解读、语义分类的提示词（数据来源 prompts.chat / awesome-chatgpt-prompts，CC0 1.0）变成任务上可直接使用的系统提示词：检索基底 → 看结构拆解 → 补背景与变量 → 按清单核对 → 复制。

全部检索与组装都在浏览器里完成，数据在构建期预编译为静态文件，可直接托管在 GitHub Pages 上，无需任何后端。

## 快速开始

```bash
# 方式一：任意静态服务器（数据在 studio/data，页面在 studio/）
node tests/serve_static.js        # http://127.0.0.1:8137/studio/
# 或
python -m http.server             # 打开 /studio/

# 方式二：本地服务（同时提供 JSON API，便于脚本调用）
python studio/server.py           # http://127.0.0.1:8765/
```

直接双击 `studio/index.html`（file://）不可用：浏览器会拦截静态数据读取。

## 数据是如何预编译的

`tools/build_static.py` 读取 `kb/entries.jsonl`、`kb/stats.json`、`kb/prompts.db`，产出：

| 路径 | 内容 |
| --- | --- |
| `studio/data/manifest.json` | 版本、条目数、avgdl、BM25 参数、分片信息、源数据 SHA-256 |
| `studio/data/meta.json` | 检索结果与过滤所需摘要字段 |
| `studio/data/stats.json` | 类目 / 专题 / 统计（与 `kb/stats.json` 一致） |
| `studio/data/index/tokens.json` | 词表（按码点排序） |
| `studio/data/index/postings.bin` | 倒排表：词条计数 + 紧凑 `(doc \| qf<<16)` |
| `studio/data/index/docstats.bin` | 每篇文档 token 总数（uint16） |
| `studio/data/entries/NNN.json` | 条目正文分片（每片 128 条） |
| `tests/fixtures/*.json` | 黄金查询 / 组装的前后端同口径夹具 |

检索口径与 Python 侧 SQLite FTS5 完全一致（二元组分词 + BM25：k1=1.2、b=0.75，字段权重 3.0/2.5/2.5/1.5/1.0），外加标题精确命中和元请求降权。`tests/static_engine.test.js` 用夹具逐条锁定 JS 引擎与 Python 参考实现的排序与组装结果。

重建数据：

```bash
python -X utf8 tools/build_static.py
```

CI 会重新构建并运行 `git diff --exit-code -- studio/data tests/fixtures`：数据必须随源码一起提交，且与构建脚本输出一致。

## 测试与门禁

```bash
python -X utf8 tests/run_all.py   # G1–G5
npx playwright test               # UI 无障碍（axe WCAG 2.1/2.2 AA）与冒烟
```

| 门禁 | 内容 |
| --- | --- |
| G1 数据完整性 | 条目、类目、统计自洽 |
| G2 检索质量 | 25 条黄金查询 Top-1 ≥ 75% / Top-5 ≥ 90%，p95 < 80ms |
| G3 组装质量 | 组装结构、变量抽取、脚手架 |
| G4a CLI 契约 | `promptkit.py` 命令行行为 |
| G4b 服务契约 | `studio/server.py` 的 JSON API |
| G5 前端与静态引擎 | `core.js` 纯逻辑 + `engine.js` 与夹具逐条一致（`node --test`） |
| UI | 首次渲染、检索、条目、组装各状态零 axe 违规；移动端无横向溢出 |

当前指标：Top-1 92%，Top-5 100%，进程内 p95 ≈ 12ms。

## 目录结构

```
studio/            前端工作台（index.html + core.js + engine.js）与预编译数据 data/
tools/             promptkit.py（检索/组装）、build_kb.py、build_static.py
tests/             门禁测试、Node 测试、Playwright 用例、静态服务器、夹具
kb/                知识库源数据（entries.jsonl / prompts.db / stats.json / catalog.md）
prompts.csv        原始语料
.cache/            重建 kb 所需的中间产物
docs/              分主题提示词文档
DESIGN.md          界面设计契约（视觉语言、响应式、无障碍）
```

## 部署到 GitHub Pages

`.github/workflows/pages.yml` 在推送到 `main` 后把 `studio/` 作为站点根发布。仓库首次启用时，在 Settings → Pages → Source 选择 **GitHub Actions**。

数据是静态文件，Pages 不做任何构建；版本锚定只影响跑测试的 Actions 环境（`.python-version` / `.nvmrc` / `package-lock.json`）。

## 许可

- 代码：Apache-2.0（见 `LICENSE`）
- 提示词数据：CC0 1.0（见 `kb/README.md`），社区提交内容请人工审阅
