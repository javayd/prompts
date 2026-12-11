/* 工作台纯函数：浏览器与 Node 测试共用，避免前后端/测试三份实现漂移。 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.SPKit = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const FLAG_CN = {
    incomplete: '残缺', language: '语言', duplicate: '重复', vars: '变量',
    contradiction: '结构', fabricated: '虚构', risk: '风险',
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  function fmt(n) {
    return Number(n || 0).toLocaleString('zh-CN');
  }

  function replaceToken(text, tok, val) {
    let out = '', i = 0;
    while (true) {
      const j = text.indexOf(tok, i);
      if (j < 0) { out += text.slice(i); break; }
      const pre = text.slice(Math.max(0, j - 6), j);
      out += text.slice(i, j) + (/(用|写作|以|写成|统一写|标注为)\s*$/.test(pre) ? tok : val);
      i = j + tok.length;
    }
    return out;
  }

  function renderMD(sections, values) {
    const parts = [];
    sections.forEach(s => {
      let text;
      if (s.key === 'constraints') text = (s.items || []).filter(Boolean).map(x => '- ' + x).join('\n');
      else text = (s.text || '').trim();
      if (!text) return;
      Object.keys(values || {}).forEach(tok => { if (values[tok]) text = replaceToken(text, tok, values[tok]); });
      parts.push('# ' + s.label + '\n' + text);
    });
    return parts.join('\n\n');
  }

  function flagTag(f) {
    const cls = f === 'risk' ? 'tag risk' : 'tag warn';
    return '<span class="' + cls + '">' + esc(FLAG_CN[f] || f) + '</span>';
  }

  function scopeLabel(q, catLabel, topicLabel, total) {
    const scope = [];
    if (q) scope.push('“' + q + '”');
    if (catLabel) scope.push(catLabel);
    if (topicLabel) scope.push('专题 ' + topicLabel);
    return (scope.length ? scope.join(' · ') : '全部条目') + ' · 共 ' + fmt(total) + ' 条';
  }

  function checklistItems(sections, vars, values, ack) {
    const get = k => sections.find(s => s.key === k) || {};
    const role = (get('role').text || '').trim();
    const task = (get('task').text || '').trim();
    const output = (get('output').text || '').trim();
    const constraints = (get('constraints').items || []).filter(Boolean);
    const bg = (get('background').text || '').trim();
    const unfilled = (vars || []).filter(v => !(values || {})[v.token]).length;
    const items = [
      {label: '角色已写明身份与边界', ok: !!role},
      {label: '任务是一条清晰主线', ok: !!task},
      {label: '输出格式可验收', ok: !!output},
      {label: '至少一条硬约束', ok: constraints.length > 0},
      {label: '补充了任务背景', ok: !!bg},
      {label: '占位符全部填写' + (unfilled ? '（剩 ' + unfilled + ' 个）' : ''), ok: unfilled === 0},
      {label: '已核对使用注意', ok: !!ack},
    ];
    return {items, ok: items.filter(i => i.ok).length, total: items.length};
  }

  return {FLAG_CN, esc, fmt, replaceToken, renderMD, flagTag, checklistItems, scopeLabel};
});
