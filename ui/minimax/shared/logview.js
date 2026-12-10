/* Aris UI · 日志面板（虚拟滚动）
 *
 * doc/23 §6：日志面板**必须虚拟滚动** —— tail_log 是环形缓冲，事件流来得很快。
 * 这里固定行高 + 只渲染可视窗口那几十行，5000 条也是常数开销。
 *
 * 行内只放四样东西：时间、级别、来源（链/任务/节点）、消息。
 * 级别用「文字 + 颜色」双编码，不靠颜色单独表意。
 */
(function (g) {
  'use strict';

  var D = g.ArisDom;
  var W = g.ArisWidgets;
  var F = g.ArisFmt;
  var I = g.ArisIcons;

  var ROW_H = 24;
  var OVERSCAN = 8;

  function create(store, opts) {
    opts = opts || {};
    var st = store.state;

    var countEl = D.h('span', { class: 'lv-count' });
    var followBtn = W.btn({
      label: '回到最新', icon: 'chevron-down', tone: 'ghost', size: 'sm',
      onClick: function () {
        viewport.scrollTop = viewport.scrollHeight;
        stick = true;
        followBtn.hidden = true;
        draw();
      }
    });
    followBtn.hidden = true;

    var levelSel = W.select({
      value: st.logFilter.level,
      options: [
        { value: 'all', label: '全部级别' },
        { value: 'debug', label: '调试' },
        { value: 'info', label: '信息' },
        { value: 'warn', label: '警告' },
        { value: 'error', label: '错误' }
      ],
      onChange: function (v) { store.setLogFilter({ level: v }); }
    });

    var search = W.input({
      value: st.logFilter.q,
      placeholder: '搜消息…',
      onInput: function (v) { store.setLogFilter({ q: v }); }
    });

    var onlySel = W.toggle({
      checked: st.logFilter.onlySelected,
      label: '只看当前链',
      onChange: function (v) { store.setLogFilter({ onlySelected: v }); }
    });

    var bar = D.h('div', { class: 'lv-bar' },
      I.el('terminal', 15),
      D.h('span', { class: 'lv-title' }, '日志'),
      countEl,
      D.h('div', { class: 'lv-flex' }),
      onlySel,
      levelSel,
      search,
      W.btn({
        icon: 'trash', tone: 'ghost', size: 'sm', title: '清空面板（只清前端这份，后端缓冲不动）',
        onClick: function () { store.clearLogs(); }
      })
    );

    var spacer = D.h('div', { class: 'lv-virtual' });
    var rows = D.h('div', { class: 'lv-rows' });
    var viewport = D.h('div', { class: 'lv-view', tabindex: '0' }, spacer, rows);
    var emptyEl = W.empty({ icon: 'terminal', title: '还没有日志', text: '触发一次运行，日志会实时滚进来' });
    emptyEl.hidden = true;

    var el = D.h('div', { class: 'lv' }, bar, viewport, emptyEl, followBtn);

    var stick = true;
    var lastLen = -1;

    function nameMaps() {
      var chains = {};
      var tasks = {};
      var nodes = {};
      (st.chains || []).forEach(function (c) { chains[c.id] = c.name || c.id; });
      if (st.draft) {
        (st.draft.tasks || []).forEach(function (t) {
          tasks[t.id] = t.name || t.id;
          (t.nodes || []).forEach(function (n) { nodes[n.id] = n.name || n.id; });
        });
      }
      return { chains: chains, tasks: tasks, nodes: nodes };
    }

    function filtered() {
      var f = st.logFilter;
      var q = (f.q || '').trim().toLowerCase();
      return (st.logs || []).filter(function (rec) {
        if (f.level !== 'all' && rec.level !== f.level) { return false; }
        if (f.onlySelected && st.selectedId && rec.chain_id !== st.selectedId) { return false; }
        if (q && String(rec.msg || '').toLowerCase().indexOf(q) < 0) { return false; }
        return true;
      });
    }

    function rowEl(rec, maps) {
      var tags = [];
      if (rec.chain_id) { tags.push(maps.chains[rec.chain_id] || rec.chain_id); }
      if (rec.task_id) { tags.push(maps.tasks[rec.task_id] || rec.task_id); }
      if (rec.node_id) { tags.push(maps.nodes[rec.node_id] || rec.node_id); }
      return D.h('div', { class: 'lv-row tone-' + F.levelTone(rec.level) },
        D.h('span', { class: 'lv-time' }, F.fmtTime(rec.ts)),
        D.h('span', { class: 'lv-level' }, F.levelText(rec.level)),
        D.h('span', { class: 'lv-src' }, tags.join(' › ')),
        D.h('span', { class: 'lv-msg' }, rec.msg)
      );
    }

    function draw() {
      var items = filtered();
      var total = items.length;
      countEl.textContent = total + ' 条';
      emptyEl.hidden = total > 0;
      viewport.hidden = total === 0;

      var scrollTop = viewport.scrollTop;
      var height = viewport.clientHeight || 240;
      var first = Math.max(0, Math.floor(scrollTop / ROW_H) - OVERSCAN);
      var last = Math.min(total, Math.ceil((scrollTop + height) / ROW_H) + OVERSCAN);

      spacer.style.height = (total * ROW_H) + 'px';
      D.clear(rows);
      var maps = nameMaps();
      for (var i = first; i < last; i++) {
        var row = rowEl(items[i], maps);
        row.style.top = (i * ROW_H) + 'px';
        rows.appendChild(row);
      }
    }

    viewport.addEventListener('scroll', function () {
      var atBottom = viewport.scrollTop + viewport.clientHeight >= viewport.scrollHeight - 6;
      stick = atBottom;
      followBtn.hidden = atBottom || !filtered().length;
      draw();
    });

    var unsub = store.subscribe(function (state, keys) {
      if (keys.indexOf('logs') < 0 && keys.indexOf('draft') < 0 && keys.indexOf('chains') < 0) { return; }
      var items = filtered();
      lastLen = items.length;
      draw();
      if (stick) {
        // 贴底时跟随最新；用户往上翻时不打断
        viewport.scrollTop = viewport.scrollHeight;
        draw();
      }
    });

    draw();

    return {
      el: el,
      refresh: draw,
      destroy: function () { unsub(); }
    };
  }

  g.ArisLogView = { create: create, ROW_H: ROW_H };
}(window));
