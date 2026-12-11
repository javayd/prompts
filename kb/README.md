# 自有系统提示词知识库

> 由 `prompts.csv`（prompts.chat / awesome-chatgpt-prompts，CC0 1.0）与逐条中文解读、
> 终版语义分类合并而成。生成时间 2026-12-10 22:03。

## 内容

- **2,956 条**提示词，解读覆盖率 100.0%
- 17 类目：图像与视觉创作801、编程开发与代码669、效率工具与生活229、语言学习与教育193、写作与内容创作123、商业与市场营销184、角色扮演与娱乐49、AI 与提示词工程192、视频与音频制作162、社会文化与公共事务31、数据分析与科研68、职业发展与人力资源73、健康医疗与身心43、金融投资与财务64、网络安全与风控48、法律合规与审计19、其他与未分类8
- 每条含：中文标题、一句话定位、作用与含义、结构拆解（角色/任务/约束/输出/交互/变量）、
  适用场景、使用注意、质量标签，以及逐字原文
- 全部 2,956 条都带有使用注意，共 14,107 条提醒
- 重复正文：4 组（记录于 `dup_of` 字段）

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
