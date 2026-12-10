/* Aris 2.0 · 皮肤「夜航」主程序
 *
 * 布局（画布优先，参考流程类工具的排放习惯）：
 *   顶栏    —— 品牌 / 已打开的链标签页 / 「+」快速切换（Ctrl+K）/ 连接与占用
 *   横栏    —— 链名 + 状态胶囊 + 操作按钮 + 该说清楚的提示条
 *   画布    —— 可缩放的流程图（SVG）+ 后端校验
 *   右侧    —— 属性面板（链 / 任务 / 节点）
 *   底部    —— 终端式日志 / 运行历史
 *
 * 逻辑和「晨曦」完全共用：store 负责状态与协议，chainview 负责链头 / 提示 / 校验 / 流程图。
 */
(function () {
  'use strict';

  var D = window.ArisDom;
  var W = window.ArisWidgets;
  var I = window.ArisIcons;
  var F = window.ArisFmt;
  var CV = window.ArisChainView;

  var transport = window.ArisTransport.create();
  var store = window.ArisStore.create(transport);
  var st = store.state;

  var ui = {
    tabs: [],                // 已打开的链 id
    zoom: 1,
    showEdges: true,
    termTab: 'log',
    termState: 'normal',     // collapsed / normal / tall
    pickerOpen: false,
    pickerQuery: ''
  };

  var el = {};
  var logView = null;
  var historyView = null;

  /* ---------------------------------------------------------------- 顶栏 */

  function connText() {
    if (st.conn.state === 'connected') {
      var info = st.info ? (' · v' + (st.info.version || '?')) : '';
      return (st.conn.detail || '已连接') + info;
    }
    if (st.conn.state === 'connecting') { return '正在连接后端…'; }
    return '后端未运行 · ' + (st.conn.detail || '连不上');
  }

  function renderBar() {
    if (st.selectedId && ui.tabs.indexOf(st.selectedId) < 0) { ui.tabs.push(st.selectedId); }
    ui.tabs = ui.tabs.filter(function (id) { return !!store.chainById(id); });

    D.clear(el.tabs);
    ui.tabs.forEach(function (id) {
      var c = store.chainById(id);
      var running = !!c.running;
      var active = id === st.selectedId;
      el.tabs.appendChild(D.h('div', {
        class: 'tab' + (active ? ' is-active' : '') + (active && st.dirty ? ' is-dirty' : ''),
        title: (c.name || c.id) + ' · ' + F.scheduleText(c.schedule),
        onclick: function () { store.select(id); }
      },
        W.dot(running ? 'run' : (c.enabled === false ? 'idle' : 'ok'), running ? 'running' : ''),
        D.h('span', { class: 'tab-name' }, c.name || c.id),
        D.h('span', {
          class: 'tab-close',
          title: '关掉这个标签（不影响后台运行）',
          onclick: function (ev) { ev.stopPropagation(); closeTab(id); }
        }, I.el('close', 12))
      ));
    });

    D.clear(el.conn);
    var state = st.conn.state;
    el.conn.className = 'conn' + (state === 'offline' ? ' is-offline' : '');
    el.conn.appendChild(W.dot(state === 'connected' ? 'ok' : (state === 'connecting' ? 'run' : 'fail'),
      state === 'connecting' ? 'running' : ''));
    el.conn.appendChild(D.h('span', { class: 'conn-text' }, connText()));
    el.conn.title = connText();

    D.clear(el.stat);
    el.stat.appendChild(I.el('running', 14));
    el.stat.appendChild(D.h('span', null,
      '运行中 ' + (st.status.running_count || 0) + ' / ' + (st.status.max_parallel || 0)));

    D.clear(el.flags);
    if (st.readonly) { el.flags.appendChild(W.chip({ label: '只读模式', tone: 'warn', icon: 'lock' })); }
    if (transport.mode === 'mock') { el.flags.appendChild(W.chip({ label: '模拟数据', tone: 'idle', icon: 'info' })); }
  }

  function closeTab(id) {
    ui.tabs = ui.tabs.filter(function (t) { return t !== id; });
    if (st.selectedId === id) {
      var next = ui.tabs[ui.tabs.length - 1];
      if (next) { store.select(next); } else { store.deselect(); }
    }
    renderBar();
  }

  /* ---------------------------------------------------------------- 链横栏 */

  function renderChainBar() {
    D.clear(el.chainbar);
    if (!st.draft) { el.chainbar.hidden = true; return; }
    el.chainbar.hidden = false;
    el.chainbar.appendChild(CV.head(store, { compact: true }));
    var list = CV.banners(store);
    if (list.length) { el.chainbar.appendChild(D.h('div', { class: 'banners' }, list)); }
  }

  /* ---------------------------------------------------------------- 画布 */

  function setZoom(z) {
    ui.zoom = Math.min(1.6, Math.max(0.5, Math.round(z * 20) / 20));
    renderCanvas();
  }

  function fitCanvas() {
    if (!st.draft) { return; }
    var layout = window.ArisGraph.layout(st.draft);
    var width = el.canvas.clientWidth - 40;
    if (width > 100) { setZoom(width / layout.width); }
  }

  function renderCanvas() {
    var left = el.canvas.scrollLeft;
    var top = el.canvas.scrollTop;
    D.clear(el.canvas);

    if (!st.draft) {
      el.canvas.appendChild(D.h('div', { class: 'canvas-inner' },
        W.empty({
          icon: 'flow',
          title: '没有打开的链',
          text: '点顶栏的「+」或者按 Ctrl+K 选一条链；也可以直接新建一条。',
          action: W.btn({
            label: '新建任务链', icon: 'plus', tone: 'primary',
            disabled: st.readonly,
            onClick: function () { store.createChain(); }
          })
        })
      ));
      return;
    }

    var tools = D.h('div', { class: 'canvas-tools' },
      W.btn({ icon: 'zoom-out', tone: 'ghost', size: 'sm', title: '缩小', onClick: function () { setZoom(ui.zoom - 0.1); } }),
      D.h('span', { class: 'canvas-zoom' }, Math.round(ui.zoom * 100) + '%'),
      W.btn({ icon: 'zoom-in', tone: 'ghost', size: 'sm', title: '放大', onClick: function () { setZoom(ui.zoom + 0.1); } }),
      W.btn({ icon: 'fit', tone: 'ghost', size: 'sm', title: '适应宽度', onClick: fitCanvas }),
      W.btn({
        icon: 'flow', tone: 'ghost', size: 'sm', active: ui.showEdges,
        title: '显示 / 隐藏跳转连线',
        onClick: function () { ui.showEdges = !ui.showEdges; renderCanvas(); }
      }),
      CV.legend()
    );

    var layout = window.ArisGraph.layout(st.draft);
    var scaled = D.h('div', { class: 'canvas-scale' }, CV.flow(store, { showEdges: ui.showEdges }));
    scaled.style.transform = 'scale(' + ui.zoom + ')';
    scaled.style.width = layout.width + 'px';
    scaled.style.height = layout.height + 'px';

    var inner = D.h('div', { class: 'canvas-inner' }, scaled);
    inner.style.width = (layout.width * ui.zoom) + 'px';
    inner.style.height = (layout.height * ui.zoom) + 'px';
    inner.addEventListener('click', function () { store.setSelection({ type: 'chain' }); });

    el.canvas.appendChild(tools);
    el.canvas.appendChild(inner);
    el.canvas.appendChild(CV.validation(store));

    el.canvas.scrollLeft = left;
    el.canvas.scrollTop = top;
  }

  /* ---------------------------------------------------------------- 右侧属性 */

  function renderSide() {
    var top = el.side.scrollTop;
    D.clear(el.side);
    el.side.appendChild(window.ArisInspector.build(store));
    el.side.scrollTop = top;
  }

  /* ---------------------------------------------------------------- 终端 */

  function buildTerm() {
    el.termHead = D.h('div', { class: 'term-head' });
    el.termBody = D.h('div', { class: 'term-body' });
    logView = window.ArisLogView.create(store);
    historyView = window.ArisHistory.create(store);
    el.termBody.appendChild(logView.el);
    el.termBody.appendChild(historyView.el);
    el.term = D.h('footer', { class: 'term' }, el.termHead, el.termBody);
    return el.term;
  }

  function renderTerm() {
    D.clear(el.termHead);
    [
      { key: 'log', label: '日志', icon: 'terminal' },
      { key: 'history', label: '运行历史', icon: 'history' }
    ].forEach(function (tab) {
      el.termHead.appendChild(D.h('button', {
        type: 'button',
        class: 'term-tab' + (ui.termTab === tab.key ? ' is-active' : ''),
        onclick: function () {
          ui.termTab = tab.key;
          if (ui.termState === 'collapsed') { ui.termState = 'normal'; }
          renderTerm();
        }
      }, I.el(tab.icon, 14), D.h('span', null, tab.label)));
    });

    el.termHead.appendChild(D.h('div', { class: 'lv-flex' }));
    el.termHead.appendChild(W.btn({
      icon: ui.termState === 'tall' ? 'collapse' : 'chevron-up',
      tone: 'ghost', size: 'sm',
      title: ui.termState === 'tall' ? '恢复默认高度' : '加高终端',
      onClick: function () {
        ui.termState = ui.termState === 'tall' ? 'normal' : 'tall';
        renderTerm();
      }
    }));
    el.termHead.appendChild(W.btn({
      icon: ui.termState === 'collapsed' ? 'chevron-up' : 'chevron-down',
      tone: 'ghost', size: 'sm',
      title: ui.termState === 'collapsed' ? '展开终端' : '收起终端',
      onClick: function () {
        ui.termState = ui.termState === 'collapsed' ? 'normal' : 'collapsed';
        renderTerm();
      }
    }));

    el.term.classList.toggle('is-collapsed', ui.termState === 'collapsed');
    el.term.classList.toggle('is-tall', ui.termState === 'tall');
    logView.el.hidden = ui.termTab !== 'log';
    historyView.el.hidden = ui.termTab !== 'history';
    if (ui.termState !== 'collapsed') {
      if (ui.termTab === 'log') { logView.refresh(); } else { historyView.refresh(); }
    }
  }

  /* ---------------------------------------------------------------- 快速切换 */

  function renderPicker() {
    if (!el.picker) { return; }
    if (!ui.pickerOpen) { el.picker.hidden = true; return; }
    el.picker.hidden = false;
    D.clear(el.picker);

    var input = W.input({
      value: ui.pickerQuery,
      placeholder: '搜链名 / id，回车打开第一条',
      onInput: function (v) { ui.pickerQuery = v; renderPickerList(); }
    });
    el.pickerInput = input;
    el.picker.appendChild(input);
    el.pickerList = D.h('div', { class: 'picker-list' });
    el.picker.appendChild(el.pickerList);
    el.picker.appendChild(D.h('div', { class: 'picker-foot' },
      D.h('span', null, 'Enter 打开'), D.h('span', null, 'Esc 关闭'),
      D.h('div', { class: 'lv-flex' }),
      W.btn({
        label: '新建链', icon: 'plus', tone: 'ghost', size: 'sm', disabled: st.readonly,
        onClick: function () { closePicker(); store.createChain(); }
      })
    ));
    renderPickerList();
    setTimeout(function () { input.focus(); input.select(); }, 0);
  }

  function pickerItems() {
    var q = (ui.pickerQuery || '').trim().toLowerCase();
    return st.chains.filter(function (c) {
      if (!q) { return true; }
      return ((c.name || '') + ' ' + c.id).toLowerCase().indexOf(q) >= 0;
    });
  }

  function renderPickerList() {
    if (!el.pickerList) { return; }
    D.clear(el.pickerList);
    var items = pickerItems();
    if (!items.length) {
      el.pickerList.appendChild(W.empty({ icon: 'search', title: '没有匹配的链', text: '换个关键词，或者直接新建一条' }));
      return;
    }
    items.forEach(function (c, i) {
      el.pickerList.appendChild(D.h('button', {
        type: 'button',
        class: 'picker-item' + (i === 0 ? ' is-active' : ''),
        onclick: function () { openChain(c.id); }
      },
        W.dot(c.running ? 'run' : (c.enabled === false ? 'idle' : 'ok'), c.running ? 'running' : ''),
        D.h('span', { class: 'picker-name' }, c.name || c.id),
        c.kind === 'temp' ? W.chip({ label: '临时', tone: 'warn' }) : null,
        D.h('span', { class: 'picker-meta' }, F.scheduleText(c.schedule))
      ));
    });
  }

  function openPicker() { ui.pickerOpen = true; ui.pickerQuery = ''; renderPicker(); }

  function closePicker() { ui.pickerOpen = false; renderPicker(); }

  function openChain(id) {
    closePicker();
    if (ui.tabs.indexOf(id) < 0) { ui.tabs.push(id); }
    store.select(id);
    renderBar();
  }

  /* ---------------------------------------------------------------- 提示 */

  function renderToasts() {
    D.clear(el.toasts);
    st.toasts.forEach(function (t) {
      el.toasts.appendChild(D.h('div', { class: 'toast tone-' + (t.tone || 'info') },
        I.el(t.tone === 'ok' ? 'ok' : (t.tone === 'warn' ? 'warn' : (t.tone === 'fail' ? 'fail' : 'info')), 15),
        D.h('div', { class: 'toast-text' }, t.message),
        W.btn({ icon: 'close', tone: 'ghost', size: 'sm', title: '关掉', onClick: function () { store.dismissToast(t.id); } })
      ));
    });
  }

  /* ---------------------------------------------------------------- 装配 */

  function mount() {
    var app = document.getElementById('app');

    el.tabs = D.h('div', { class: 'tabs' });
    el.conn = D.h('div', { class: 'conn' });
    el.stat = D.h('div', { class: 'bar-stat' });
    el.flags = D.h('div', { class: 'bar-flags' });
    el.openBtn = W.btn({
      icon: 'plus', tone: 'ghost', title: '打开 / 切换链（Ctrl+K）',
      onClick: function (ev) {
        ev.stopPropagation();
        if (ui.pickerOpen) { closePicker(); } else { openPicker(); }
      }
    });

    var bar = D.h('header', { class: 'bar' },
      D.h('div', { class: 'brand' },
        D.h('div', { class: 'brand-mark' }, I.el('chain', 15)),
        D.h('span', { class: 'brand-name' }, 'Aris 2.0')
      ),
      el.tabs,
      el.openBtn,
      D.h('div', { class: 'bar-flex' }),
      el.flags,
      el.stat,
      el.conn,
      W.btn({
        icon: 'refresh', tone: 'ghost', title: '重新拉取全量（链 / 状态 / 历史）',
        onClick: function () {
          store.refreshChains();
          store.refreshStatus();
          store.loadHistory();
          if (st.selectedId && !st.dirty) { store.loadChain(st.selectedId, { keepSelection: true }); }
        }
      })
    );

    el.chainbar = D.h('div', { class: 'chainbar' });
    el.canvas = D.h('div', { class: 'canvas' });
    el.side = D.h('aside', { class: 'side' });
    el.toasts = D.h('div', { class: 'toasts' });
    el.picker = D.h('div', { class: 'picker' });
    el.picker.hidden = true;

    var col = D.h('div', { class: 'canvas-col' }, el.chainbar, el.canvas, buildTerm());
    var stage = D.h('div', { class: 'stage' }, col, el.side);

    D.clear(app);
    app.appendChild(bar);
    app.appendChild(stage);
    app.appendChild(el.picker);
    app.appendChild(el.toasts);
    app.setAttribute('aria-busy', 'false');

    renderBar();
    renderChainBar();
    renderCanvas();
    renderSide();
    renderTerm();
  }

  function has(keys, key) { return keys.indexOf(key) >= 0; }

  store.subscribe(function (state, keys) {
    if (has(keys, 'conn') || has(keys, 'status') || has(keys, 'info') ||
        has(keys, 'flags') || has(keys, 'chains') || has(keys, 'selection')) {
      renderBar();
    }
    if (has(keys, 'draft') || has(keys, 'selection') || has(keys, 'flags') || has(keys, 'conn')) {
      renderChainBar();
    }
    if (has(keys, 'draft') || has(keys, 'selection') || has(keys, 'flags') ||
        has(keys, 'validation') || has(keys, 'nodestates') || has(keys, 'chains') || has(keys, 'conn')) {
      renderCanvas();
    }
    if (has(keys, 'draft') || has(keys, 'selection')) { renderSide(); }
    if (has(keys, 'toasts')) { renderToasts(); }
    if (ui.pickerOpen && has(keys, 'chains')) { renderPickerList(); }
  });

  document.addEventListener('click', function (ev) {
    if (!ui.pickerOpen) { return; }
    if (el.picker.contains(ev.target) || el.openBtn.contains(ev.target)) { return; }
    closePicker();
  });

  document.addEventListener('keydown', function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === 's' || ev.key === 'S')) {
      ev.preventDefault();
      if (st.draft && st.dirty) { store.save(); }
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      ev.preventDefault();
      if (st.draft && !st.running) { store.run(); }
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === 'k' || ev.key === 'K')) {
      ev.preventDefault();
      if (ui.pickerOpen) { closePicker(); } else { openPicker(); }
      return;
    }
    if (ev.key === 'Escape') {
      if (ui.pickerOpen) { closePicker(); return; }
      if (st.selection && st.selection.type !== 'chain') { store.setSelection({ type: 'chain' }); }
      return;
    }
    if (ui.pickerOpen && ev.key === 'Enter') {
      var items = pickerItems();
      if (items.length) { ev.preventDefault(); openChain(items[0].id); }
    }
  });

  window.addEventListener('beforeunload', function (ev) {
    if (st.dirty) { ev.preventDefault(); ev.returnValue = ''; }
  });

  window.addEventListener('error', function (ev) {
    var box = document.querySelector('.app-error') || D.h('div', { class: 'app-error' });
    box.textContent = '界面出错：' + (ev.message || '未知错误') +
      (ev.filename ? '\n' + ev.filename + ':' + ev.lineno : '');
    if (!box.parentNode) { document.body.appendChild(box); }
  });

  mount();

  store.connect().then(function () {
    if (window.location.search.indexOf('chain=') >= 0) {
      store.openFromQuery(window.location.search);
      return;
    }
    if (!st.selectedId && st.chains.length) { store.select(st.chains[0].id); }
  });
}());
