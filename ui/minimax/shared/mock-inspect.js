/* Aris UI · 模拟后端的校验（**演示级，不是权威**）
 *
 * 真后端里校验只有一份（aris2/core/authoring.py 的 inspect_chain / check_code），
 * 前端绝不自己实现第二套 —— 两套必然漂移。这里只是为了没有后端时演示能跑：
 *   - errors 里 where 带「结构」的 = 存不进去；
 *   - 其余 error / warnings = 能存但会出事 / 能跑但八成不是你要的。
 * 单段代码的「语法检查」只抓括号与引号不配对，**不做 Python 解析**。
 */
(function (g) {
  'use strict';

  /* ------------------------------------------------------------------ 校验（演示级） */

  var TIME_RE = /^([01]?\d|2[0-3]):([0-5]\d)$/;
  var IDENT_RE = /^[A-Za-z_\u4e00-\u9fa5][A-Za-z0-9_\u4e00-\u9fa5]*$/;

  function inspect(chain) {
    var errors = [];
    var warnings = [];
    function E(where, message) { errors.push({ where: where, message: message }); }
    function W(where, message) { warnings.push({ where: where, message: message }); }

    if (!chain || typeof chain !== 'object') {
      E('结构', '链应该是对象');
      return { ok: false, errors: errors, warnings: warnings };
    }
    if (!chain.id) { E('结构', '链 id 为空'); }
    if (chain.kind && chain.kind !== 'normal' && chain.kind !== 'temp') {
      E('结构', 'kind 只能是 normal/temp，实际是 ' + chain.kind);
    }

    var sched = chain.schedule || { mode: 'manual' };
    var mode = sched.mode || 'manual';
    if (['manual', 'daily', 'interval', 'once'].indexOf(mode) < 0) {
      E('结构', 'schedule.mode 只能是 manual/daily/interval/once，实际是 ' + mode);
    } else if (mode === 'daily') {
      if (!(sched.times || []).length) { E('结构', 'schedule.mode=daily 必须给 times（至少一个 HH:MM）'); }
      (sched.times || []).forEach(function (t) {
        if (!TIME_RE.test(t)) { E('结构', 'schedule.times 里的 ' + t + ' 不是 HH:MM 格式'); }
      });
    } else if (mode === 'interval') {
      if (!(sched.every_hours > 0)) { E('结构', 'interval 模式下 every_hours 必须 > 0'); }
    } else if (mode === 'once') {
      if (!sched.at) { E('结构', 'schedule.mode=once 必须给 at（ISO 时间）'); }
    }

    var taskIds = {};
    var nodeIds = {};
    var tasks = chain.tasks || [];
    if (!tasks.length) { W('链 ' + (chain.name || chain.id), '一个任务都没有 —— 跑起来什么都不会发生'); }

    tasks.forEach(function (task, ti) {
      var tWhere = '任务 ' + (task.name || task.id || ('#' + (ti + 1)));
      if (!task.id) { E('结构', tWhere + ' 的 id 为空'); }
      if (taskIds[task.id]) { E('结构', '任务 id 重复：' + task.id); }
      taskIds[task.id] = true;
      if ((task.retry || 0) < 0) { E('结构', tWhere + ' 的 retry 不能是负数'); }

      var nodes = task.nodes || [];
      if (!nodes.length) { W(tWhere, '一个节点都没有 —— 这个任务会直接算成功'); }

      var local = {};
      nodes.forEach(function (node) {
        if (!node.id) { E('结构', tWhere + ' 里有节点的 id 为空'); }
        if (local[node.id]) { E('结构', tWhere + ' 里节点 id 重复：' + node.id); }
        local[node.id] = node;
        if (nodeIds[node.id]) { E('结构', '节点 id 在整条链内必须唯一：' + node.id); }
        nodeIds[node.id] = true;
      });

      nodes.forEach(function (node) {
        var nWhere = tWhere + ' / 节点 ' + (node.name || node.id);
        ['next', 'on_error'].forEach(function (field) {
          var target = node[field];
          if (target && !local[target]) {
            E('结构', nWhere + ' 的 ' + field + ' 指向不存在的节点：' + target);
          } else if (target && local[target] && !local[target].enabled) {
            W(nWhere, field + ' 指向已禁用的节点 ' + (local[target].name || target) +
              (field === 'on_error' ? ' —— 补救不会执行，任务按失败算' : ''));
          }
        });
        if (node.on_fail && ['next', 'task'].indexOf(node.on_fail) < 0) {
          E('结构', nWhere + ' 的 on_fail 只能是 next/task，实际是 ' + node.on_fail);
        }
        if ((node.max_visits === undefined ? 100 : node.max_visits) < 1) {
          E('结构', nWhere + ' 的 max_visits 必须 ≥ 1');
        }
        if (!(node.code || '').trim()) { W(nWhere, '节点代码是空的 —— 它会直接算成功'); }
        if (node.name && !IDENT_RE.test(node.name)) {
          W(nWhere, '节点名 ' + node.name + ' 不能直接当函数名，运行时改用 node_N');
        }
      });

      var seen = {};
      nodes.forEach(function (node) {
        if (!node.name) { return; }
        if (seen[node.name]) {
          W(tWhere + ' / 节点 ' + node.name, '节点重名（和 ' + seen[node.name] + ' 撞了）—— 用 id 区分更保险');
        } else { seen[node.name] = node.id; }
      });

      if (nodes.length && !nodes.some(function (n) { return n.enabled !== false; })) {
        W(tWhere, '所有节点都是禁用的 —— 这个任务会直接算成功');
      }
    });

    if (mode === 'manual' && chain.next_run) {
      W('链 ' + (chain.name || chain.id), 'schedule.mode=manual 却排了 next_run —— 调度器只认 next_run，到点照样会跑');
    }
    if (chain.enabled === false && chain.next_run) {
      W('链 ' + (chain.name || chain.id), '链是禁用的但排了 next_run —— 重新启用后会立刻跑');
    }
    if (mode === 'once' && sched.at && new Date(String(sched.at).replace(' ', 'T')).getTime() < Date.now()) {
      W('链 ' + (chain.name || chain.id), 'once 的 at 已经过去了 —— 这条链永远不会再自动跑');
    }

    return { ok: errors.length === 0, errors: errors, warnings: warnings };
  }

  /** 演示级语法检查：只抓括号 / 引号不配对，真语法检查在后端。 */
  function checkCode(code) {
    var text = String(code || '');
    var stack = [];
    var pairs = { ')': '(', ']': '[', '}': '{' };
    var line = 1;
    var quote = null;
    for (var i = 0; i < text.length; i++) {
      var ch = text[i];
      if (ch === '\n') { line++; quote = null; continue; }
      if (quote) {
        if (ch === '\\') { i++; continue; }
        if (ch === quote) { quote = null; }
        continue;
      }
      if (ch === '#') { while (i < text.length && text[i] !== '\n') { i++; } line++; continue; }
      if (ch === '"' || ch === "'") { quote = ch; continue; }
      if ('([{'.indexOf(ch) >= 0) { stack.push({ ch: ch, line: line }); }
      else if (pairs[ch]) {
        var top = stack.pop();
        if (!top || top.ch !== pairs[ch]) {
          return { ok: false, error: '第 ' + line + ' 行：括号不配对（多了一个 ' + ch + '）' };
        }
      }
    }
    if (quote) { return { ok: false, error: '第 ' + line + ' 行：引号没有闭合' }; }
    if (stack.length) {
      var last = stack[stack.length - 1];
      return { ok: false, error: '第 ' + last.line + ' 行：' + last.ch + ' 没有闭合' };
    }
    return { ok: true, error: null };
  }

  g.ArisMockInspect = { inspect: inspect, checkCode: checkCode };
}(window));
