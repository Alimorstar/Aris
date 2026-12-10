/* Aris 2.0 · 皮肤「晨曦」主程序
 *
 * 布局（符合同类桌面工具的排放习惯）：
 *   顶栏  —— 品牌 / 连接状态 / 运行占用
 *   左栏  —— 任务链列表（搜索、过滤、分组）
 *   中间  —— 链头（状态 + 操作）+ 流程图 + 后端校验；底部可折叠的日志 / 历史
 *   右栏  —— 属性面板（链 / 任务 / 节点，随选中对象切换）
 *
 * 这一层只做两件事：把 store.state 画出来，把点击翻译成 store 的动作。
 * 存链、乐观锁、事件处理在 shared/store.js，链头 / 提示条 / 校验 / 流程图在
 * shared/chainview.js —— 换皮肤不换逻辑。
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
    dockTab: 'log',
    dockState: 'normal',     // collapsed / normal / tall
    showEdges: true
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

  function renderTopbar() {
    var state = st.conn.state;
    el.conn.className = 'conn' + (state === 'offline' ? ' is-offline' : '');
    D.clear(el.conn);
    el.conn.appendChild(W.dot(state === 'connected' ? 'ok' : (state === 'connecting' ? 'run' : 'fail'),
      state === 'connecting' ? 'running' : ''));
    el.conn.appendChild(D.h('span', { class: 'conn-text' }, connText()));
    el.conn.title = connText();

    D.clear(el.stat);
    el.stat.appendChild(I.el('running', 14));
    el.stat.appendChild(D.h('span', null,
      '运行中 ' + (st.status.running_count || 0) + ' / ' + (st.status.max_parallel || 0)));
    el.stat.title = '并发上限来自后端配置 general.max_parallel';

    D.clear(el.flags);
    if (st.readonly) { el.flags.appendChild(W.chip({ label: '只读模式', tone: 'warn', icon: 'lock' })); }
    if (transport.mode === 'mock') { el.flags.appendChild(W.chip({ label: '模拟数据', tone: 'idle', icon: 'info' })); }
  }

  /* ---------------------------------------------------------------- 侧栏 */

  function buildSidebar() {
    el.sideFilters = D.h('div', { class: 'side-filters' });
    el.sideList = D.h('div', { class: 'side-list' });

    var search = W.input({
      placeholder: '搜链名或 id…',
      onInput: function (v) { store.setQuery(v); }
    });

    var head = D.h('div', { class: 'side-head' },
      D.h('div', { class: 'side-search' }, I.el('search', 14), search),
      el.sideFilters,
      W.btn({
        label: '新建任务链', icon: 'plus', tone: 'primary', size: 'sm',
        disabled: st.readonly,
        onClick: function () { store.createChain(); }
      })
    );

    return D.h('aside', { class: 'sidebar' }, head, el.sideList);
  }

  var FILTERS = [
    { key: 'all', label: '全部' },
    { key: 'running', label: '运行中' },
    { key: 'temp', label: '临时链' }
  ];

  function renderSidebar() {
    D.clear(el.sideFilters);
    FILTERS.forEach(function (f) {
      el.sideFilters.appendChild(D.h('button', {
        type: 'button',
        class: 'side-filter' + (st.kindFilter === f.key ? ' is-active' : ''),
        onclick: function () { store.setKindFilter(f.key); }
      }, f.label));
    });

    D.clear(el.sideList);
    var items = store.visibleChains();
    if (!items.length) {
      el.sideList.appendChild(W.empty({
        icon: 'chain',
        title: st.chains.length ? '没有匹配的链' : '还没有任务链',
        text: st.chains.length ? '换个关键词，或者把过滤切回「全部」' : '链是磁盘上的 JSON 文件，新建一条试试',
        action: st.chains.length ? null : W.btn({
          label: '新建任务链', icon: 'plus', tone: 'primary', size: 'sm',
          onClick: function () { store.createChain(); }
        })
      }));
      return;
    }

    [
      { title: '正常链', icon: 'chain', items: items.filter(function (c) { return c.kind !== 'temp'; }) },
      { title: '临时链', icon: 'temp', items: items.filter(function (c) { return c.kind === 'temp'; }) }
    ].forEach(function (group) {
      if (!group.items.length) { return; }
      el.sideList.appendChild(D.h('div', { class: 'side-group-title' },
        I.el(group.icon, 12),
        D.h('span', null, group.title + ' · ' + group.items.length)
      ));
      group.items.forEach(function (c) { el.sideList.appendChild(chainItem(c)); });
    });
  }

  function chainItem(c) {
    var running = !!c.running;
    var prog = st.progress[c.id];
    var sched = c.schedule || { mode: 'manual' };
    return D.h('button', {
      type: 'button',
      class: 'chain-item' + (c.id === st.selectedId ? ' is-selected' : ''),
      onclick: function () { store.select(c.id); }
    },
      D.h('div', { class: 'chain-item-top' },
        W.dot(running ? 'run' : (c.enabled === false ? 'idle' : 'ok'), running ? 'running' : ''),
        D.h('span', { class: 'chain-name' }, c.name || c.id),
        c.kind === 'temp' ? W.chip({ label: '临时', tone: 'warn' }) : null,
        c.enabled === false ? W.chip({ label: '停用', tone: 'idle' }) : null
      ),
      D.h('div', { class: 'chain-meta' },
        I.el(F.modeIcon(sched.mode), 13),
        D.h('span', null, F.scheduleText(sched))
      ),
      D.h('div', { class: 'chain-meta' },
        I.el('clock', 13),
        D.h('span', null, c.next_run ? '下次 ' + F.fmtRel(c.next_run) : '不排时间'),
        D.h('span', null, '·'),
        D.h('span', null, F.countText(c))
      ),
      running && prog
        ? D.h('div', { class: 'chain-progress' },
          '正在：' + (prog.node_name || prog.task_name || '运行中') + ' · ' + F.stateText(prog.state))
        : null
    );
  }

  /* ---------------------------------------------------------------- 主区 */

  function flowCard() {
    var head = D.h('div', { class: 'card-head' },
      D.h('div', { class: 'card-title' }, I.el('flow', 15), D.h('span', null, '流程')),
      D.h('div', { class: 'lv-flex' }),
      CV.legend(),
      W.btn({
        label: '连线', icon: 'flow', size: 'sm', tone: 'ghost', active: ui.showEdges,
        title: '显示 / 隐藏跳转连线',
        onClick: function () { ui.showEdges = !ui.showEdges; renderMain(); }
      })
    );

    var body = D.h('div', { class: 'flow' }, CV.flow(store, { showEdges: ui.showEdges }));
    body.addEventListener('click', function () { store.setSelection({ type: 'chain' }); });

    return D.h('div', { class: 'card' }, head, body);
  }

  function renderMain() {
    var mainScroll = el.main.scrollTop;
    var flow = el.main.querySelector('.flow');
    var flowLeft = flow ? flow.scrollLeft : 0;
    var flowTop = flow ? flow.scrollTop : 0;

    D.clear(el.main);

    if (!st.draft) {
      el.main.appendChild(D.h('div', { class: 'card' },
        W.empty({
          icon: 'chain',
          title: '没有选中任务链',
          text: '在左边选一条链看流程和日志，或者新建一条。链 = 一个脚本，任务 = 一级函数，节点 = 二级函数。',
          action: W.btn({
            label: '新建任务链', icon: 'plus', tone: 'primary',
            disabled: st.readonly,
            onClick: function () { store.createChain(); }
          })
        })
      ));
      return;
    }

    var card = D.h('div', { class: 'card' }, CV.head(store));
    var list = CV.banners(store);
    if (list.length) { card.appendChild(D.h('div', { class: 'banners' }, list)); }
    el.main.appendChild(card);
    el.main.appendChild(flowCard());
    el.main.appendChild(D.h('div', { class: 'card' }, CV.validation(store)));

    el.main.scrollTop = mainScroll;
    var newFlow = el.main.querySelector('.flow');
    if (newFlow) { newFlow.scrollLeft = flowLeft; newFlow.scrollTop = flowTop; }
  }

  /* ---------------------------------------------------------------- 右栏 */

  function renderInspector() {
    var top = el.inspector.scrollTop;
    D.clear(el.inspector);
    el.inspector.appendChild(window.ArisInspector.build(store));
    el.inspector.scrollTop = top;
  }

  /* ---------------------------------------------------------------- 底部面板 */

  function buildDock() {
    el.dockTabs = D.h('div', { class: 'dock-head' });
    el.dockBody = D.h('div', { class: 'dock-body' });
    logView = window.ArisLogView.create(store);
    historyView = window.ArisHistory.create(store);
    el.dockBody.appendChild(logView.el);
    el.dockBody.appendChild(historyView.el);
    el.dock = D.h('footer', { class: 'dock' }, el.dockTabs, el.dockBody);
    return el.dock;
  }

  function renderDock() {
    D.clear(el.dockTabs);
    [
      { key: 'log', label: '日志', icon: 'terminal' },
      { key: 'history', label: '运行历史', icon: 'history' }
    ].forEach(function (tab) {
      el.dockTabs.appendChild(D.h('button', {
        type: 'button',
        class: 'dock-tab' + (ui.dockTab === tab.key ? ' is-active' : ''),
        onclick: function () {
          ui.dockTab = tab.key;
          if (ui.dockState === 'collapsed') { ui.dockState = 'normal'; }
          renderDock();
        }
      }, I.el(tab.icon, 14), D.h('span', null, tab.label)));
    });

    el.dockTabs.appendChild(D.h('div', { class: 'lv-flex' }));
    el.dockTabs.appendChild(W.btn({
      icon: ui.dockState === 'tall' ? 'collapse' : 'chevron-up',
      tone: 'ghost', size: 'sm',
      title: ui.dockState === 'tall' ? '恢复默认高度' : '加高面板',
      onClick: function () {
        ui.dockState = ui.dockState === 'tall' ? 'normal' : 'tall';
        renderDock();
      }
    }));
    el.dockTabs.appendChild(W.btn({
      icon: ui.dockState === 'collapsed' ? 'chevron-up' : 'chevron-down',
      tone: 'ghost', size: 'sm',
      title: ui.dockState === 'collapsed' ? '展开面板' : '收起面板',
      onClick: function () {
        ui.dockState = ui.dockState === 'collapsed' ? 'normal' : 'collapsed';
        renderDock();
      }
    }));

    el.dock.classList.toggle('is-collapsed', ui.dockState === 'collapsed');
    el.dock.classList.toggle('is-tall', ui.dockState === 'tall');
    logView.el.hidden = ui.dockTab !== 'log';
    historyView.el.hidden = ui.dockTab !== 'history';
    if (ui.dockState !== 'collapsed') {
      if (ui.dockTab === 'log') { logView.refresh(); } else { historyView.refresh(); }
    }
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

    el.conn = D.h('div', { class: 'conn' });
    el.stat = D.h('div', { class: 'topbar-stat' });
    el.flags = D.h('div', { class: 'topbar-flags' });

    var topbar = D.h('header', { class: 'topbar' },
      D.h('div', { class: 'brand' },
        D.h('div', { class: 'brand-mark' }, I.el('chain', 16)),
        D.h('div', null,
          D.h('div', { class: 'brand-name' }, 'Aris 2.0'),
          D.h('div', { class: 'brand-sub' }, '任务链调度器'))
      ),
      D.h('div', { class: 'topbar-flex' }),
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

    el.main = D.h('main', { class: 'main' });
    el.inspector = D.h('aside', { class: 'inspector' });
    el.toasts = D.h('div', { class: 'toasts' });

    var center = D.h('div', { class: 'center' }, el.main, buildDock());
    var body = D.h('div', { class: 'body' }, buildSidebar(), center, el.inspector);

    D.clear(app);
    app.appendChild(topbar);
    app.appendChild(body);
    app.appendChild(el.toasts);
    app.setAttribute('aria-busy', 'false');

    renderTopbar();
    renderSidebar();
    renderMain();
    renderInspector();
    renderDock();
  }

  function has(keys, key) { return keys.indexOf(key) >= 0; }

  store.subscribe(function (state, keys) {
    if (has(keys, 'conn') || has(keys, 'status') || has(keys, 'info') || has(keys, 'flags')) { renderTopbar(); }
    if (has(keys, 'chains') || has(keys, 'status') || has(keys, 'selection')) { renderSidebar(); }
    if (has(keys, 'draft') || has(keys, 'selection') || has(keys, 'flags') ||
        has(keys, 'validation') || has(keys, 'nodestates') || has(keys, 'chains') || has(keys, 'conn')) {
      renderMain();
    }
    if (has(keys, 'draft') || has(keys, 'selection')) { renderInspector(); }
    if (has(keys, 'toasts')) { renderToasts(); }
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
    if (ev.key === 'Escape' && st.selection && st.selection.type !== 'chain') {
      store.setSelection({ type: 'chain' });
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
