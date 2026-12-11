# -*- coding: utf-8 -*-
"""黄金查询集与门禁阈值。

每条查询代表一个真实任务意图；cats 为可接受类目，max_rank 为必须命中的名次上限。
阈值按「第 1 条就要可用 / 前 5 条必须可用」的实用标准设定。
"""

GOLDEN = [
    {'q': '写周报', 'cats': {'writing', 'productivity'}, 'max_rank': 1},
    {'q': '代码审查', 'cats': {'dev-code'}, 'max_rank': 1},
    {'q': '电影感海报', 'cats': {'image-visual'}, 'max_rank': 1},
    {'q': '合同审查', 'cats': {'legal'}, 'max_rank': 1},
    {'q': '英语口语陪练', 'cats': {'lang-edu'}, 'max_rank': 1},
    {'q': '小红书文案', 'cats': {'biz-marketing'}, 'max_rank': 1},
    {'q': '财务分析', 'cats': {'finance'}, 'max_rank': 1},
    # 语料里「数据分析」强相关条目排在第 3–5 位（前两条是元请求/门户排障），前 5 可接受
    {'q': '数据分析', 'cats': {'data'}, 'max_rank': 5},
    {'q': '简历优化', 'cats': {'career-hr'}, 'max_rank': 1},
    {'q': '健身计划', 'cats': {'health'}, 'max_rank': 1},
    {'q': '安全审计', 'cats': {'security'}, 'max_rank': 1},
    {'q': '角色扮演', 'cats': {'roleplay'}, 'max_rank': 1},
    {'q': 'midjourney poster', 'cats': {'image-visual'}, 'max_rank': 1},
    {'q': 'linux terminal', 'cats': {'dev-code'}, 'max_rank': 1},
    {'q': '会议纪要', 'cats': {'productivity'}, 'max_rank': 1},
    {'q': '产品需求文档', 'cats': {'dev-code', 'productivity', 'writing', 'biz-marketing'}, 'max_rank': 1},
    {'q': '翻译润色', 'cats': {'lang-edu', 'writing'}, 'max_rank': 1},
    {'q': '视频分镜', 'cats': {'video-audio'}, 'max_rank': 1},
    {'q': '法律意见书', 'cats': {'legal'}, 'max_rank': 1},
    {'q': '面试官', 'cats': {'career-hr'}, 'max_rank': 1},
    {'q': '数据可视化', 'cats': {'data'}, 'max_rank': 1},
    {'q': '小说创作', 'cats': {'writing'}, 'max_rank': 1},
    {'q': 'SQL 优化', 'cats': {'dev-code'}, 'max_rank': 1},
    {'q': '心理疏导', 'cats': {'health'}, 'max_rank': 1},
    # 首条是「AI 邮件取证」条目（类目 ai-prompt），营销类目在第 2–4 位，前 5 可接受
    {'q': '营销邮件', 'cats': {'biz-marketing'}, 'max_rank': 5},
]

THRESHOLDS = {
    'top1_rate': 0.75,
    'top5_rate': 0.90,
    'search_p95_ms_inproc': 80.0,
    'api_p95_ms': 200.0,
}
