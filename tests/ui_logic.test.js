'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const kit = require('../studio/core.js');

test('esc 阻断 XSS 与属性注入', () => {
  assert.equal(kit.esc('<script>alert("x")</script>'),
    '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;');
  assert.equal(kit.esc("a'b"), 'a&#39;b');
  assert.equal(kit.esc(null), '');
  assert.equal(kit.esc(undefined), '');
});

test('fmt 千分位', () => {
  assert.match(kit.fmt(2956), /2[,. ]?956/);
  assert.equal(kit.fmt(0), '0');
});

test('replaceToken 普通替换与约定写法保护', () => {
  assert.equal(kit.replaceToken('给 [T] 写邮件', '[T]', 'X'), '给 X 写邮件');
  assert.equal(kit.replaceToken('用 [T] 标注来源', '[T]', 'X'), '用 [T] 标注来源');
  assert.equal(kit.replaceToken('统一写作 [T] 形式', '[T]', 'X'), '统一写作 [T] 形式');
  assert.equal(kit.replaceToken('用 [T] 标注，再发给 [T]', '[T]', 'X'), '用 [T] 标注，再发给 X');
  assert.equal(kit.replaceToken('无占位符', '[T]', 'X'), '无占位符');
});

test('renderMD 跳空段、约束成列表、变量替换', () => {
  const sections = [
    {key: 'role', label: '角色', text: '资深顾问'},
    {key: 'background', label: '背景与目标', text: ''},
    {key: 'task', label: '任务', text: '为 [客户] 写周报'},
    {key: 'constraints', label: '约束', items: ['不编造数据', '']},
    {key: 'output', label: '输出格式', text: ''},
  ];
  const md = kit.renderMD(sections, {'[客户]': '华星科技'});
  assert.equal(md,
    '# 角色\n资深顾问\n\n# 任务\n为 华星科技 写周报\n\n# 约束\n- 不编造数据');
  const blank = sections.map(s => ({...s, text: '', items: []}));
  assert.equal(kit.renderMD(blank, {}), '');
});

test('checklistItems 7 项与缺项计数', () => {
  const sections = [
    {key: 'role', label: '角色', text: '顾问'},
    {key: 'background', label: '背景与目标', text: '团队 12 人'},
    {key: 'task', label: '任务', text: '写周报'},
    {key: 'constraints', label: '约束', items: ['不编造']},
    {key: 'output', label: '输出格式', text: 'Markdown'},
    {key: 'interaction', label: '交互方式', text: ''},
  ];
  const vars = [{token: '[客户]'}, {token: '[周期]'}];
  const full = kit.checklistItems(sections, vars, {'[客户]': 'A', '[周期]': '本周'}, true);
  assert.equal(full.total, 7);
  assert.equal(full.ok, 7);
  assert.ok(full.items.every(i => i.ok));

  const partial = kit.checklistItems(
    sections.map(s => s.key === 'output' ? {...s, text: ''} : s),
    vars, {'[客户]': 'A'}, false);
  assert.equal(partial.ok, 4);
  assert.match(partial.items[5].label, /剩 1 个/);
  assert.equal(partial.items[2].ok, false);
  assert.equal(partial.items[6].ok, false);
});

test('scopeLabel 明示筛选范围，避免类目总数与结果数混淆', () => {
  assert.equal(kit.scopeLabel('', '', '', 2956),
    '全部条目 · 共 ' + kit.fmt(2956) + ' 条');
  assert.equal(kit.scopeLabel('', '图像与视觉创作', '', 801),
    '图像与视觉创作 · 共 ' + kit.fmt(801) + ' 条');
  assert.equal(kit.scopeLabel('', '', '图片生成与编辑', 806),
    '专题 图片生成与编辑 · 共 ' + kit.fmt(806) + ' 条');
  assert.equal(kit.scopeLabel('海报', '图像与视觉创作', '图片生成与编辑', 3),
    '“海报” · 图像与视觉创作 · 专题 图片生成与编辑 · 共 ' + kit.fmt(3) + ' 条');
});

test('flagTag 输出安全标签', () => {
  assert.equal(kit.flagTag('risk'), '<span class="tag risk">风险</span>');
  assert.equal(kit.flagTag('unknown'), '<span class="tag warn">unknown</span>');
});
