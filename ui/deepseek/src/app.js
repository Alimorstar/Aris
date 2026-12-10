/* ============================================================================
   组装：顶栏 / 左栏 / 画布 / 检查器 / 底栏，以及所有交互的委托处理。
   两套风格共用这一份 DOM 与逻辑，只有样式表不同（styles 由页面引入）。
   ========================================================================= */

import { icon } from './icons.js';
import { createTransport } from './transport.js';
import { createStore } from './store.js';
import { renderSidebar } from './view-sidebar.js';
import { renderCanvas, scheduleText } from './view-canvas.js';
import { renderInspector } from './view-inspector.js';
import { renderConsoleBar, renderHistory, renderRuns, LogView } from './view-console.js';
import { esc, clock, copyText } from './util.js';

const THEME = document.body.dataset.theme || 'light';
const OTHER_PAGE = THEME === 'light' ? 'app-dark.html' : 'app-light.html';
const MOD = /Mac|iPhone|iPad/.test(navigator.platform || '') ? '⌘' : 'Ctrl';

const loc = (k, d) => {
  try { return localStorage.getItem(k) || d; } catch (e) { return d; }
};
const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* 隐私模式忽略 */ } };

let api = null;
let logView = null;
let logFeedSig = '';
let keys = { side: '', canvas: '', insp: '', con: '' };
let lastChainKey = '';

/* ------------------------------------------------------------------ 骨架 */
function shellHtml() {
  return `
  <div class="shell" id="shell" data-console="open" data-side="open">
    <header class="top" id="top"></header>
    <aside class="side" id="side"></aside>
    <main class="main" id="main"></main>
    <aside class="insp" id="insp"></aside>
    <section class="con" id="con">
      <div id="con-bar"></div>
      <div class="con__panel" id="con-panel"></div>
    </section>
  </div>
  <div id="overlay"></div>
  <div class="toasts" id="toasts" aria-live="polite"></div>
  <svg width="0" height="0" style="position:absolute;pointer-events:none" aria-hidden="true"><defs>
    <marker id="spine-arrow" viewBox="0 0 8 8" refX="4" refY="6.4" markerWidth="7" markerHeight="7"
            markerUnits="userSpaceOnUse" orient="auto">
      <path d="M1.2 1.6 4 6 6.8 1.6" fill="none" stroke="context-stroke" stroke-width="1.5"
            stroke-linecap="round" stroke-linejoin="round"/>
    </marker>
  </defs></svg>`;
}

/* ------------------------------------------------------------------ 顶栏 */
function renderTop(state) {
  const chain = state.chain;
  const brief = chain && state.chains.find((c) => c.id === chain.id);
  const running = state.runState && state.runState.chainId === state.currentId;
  const stopping = running && state.runState.phase === 'stopping';
  const conn = state.conn || {};
  const connTone = conn.mode === 'demo' ? 'demo' : conn.connected === false ? 'down' : 'live';
  const connLabel = conn.mode === 'demo'
    ? '演示数据'
    : conn.connected === false
      ? '连接中断'
      : `已连接 ${conn.info?.version ? 'v' + String(conn.info.version).replace(/^v/, '') : ''}`;

  const dirtyDot = state.dirty ? `<span class="chip chip--accent">${icon('dot', 9)}未保存</span>` : '';

  return `
    <div class="brand">
      <span class="brand__mark">${icon('flow', 16)}</span>
      <span class="brand__text">
        <span class="brand__name">Aris</span>
        <span class="brand__ver">2.0 · 任务链调度</span>
      </span>
    </div>

    <div class="topbar__crumbs">
      ${chain ? `
        <div class="crumb-chain">
          <span class="crumb-chain__name" id="chain-title">${esc(chain.name || '未命名链')}</span>
          ${chain.kind === 'temp' ? '<span class="chip chip--temp">临时链</span>' : ''}
          ${chain.enabled === false ? '<span class="chip chip--off">已停用</span>' : ''}
          ${dirtyDot}
          <button class="crumb-chain__edit" data-act="edit-name" title="编辑链名">${icon('pencil', 12)}</button>
        </div>
        <span class="hint">${esc(scheduleText(chain.schedule))}${chain.next_run ? ' · 下次 ' + esc(clock(chain.next_run).slice(0, 5)) : ''}</span>
      ` : '<span class="hint">没有打开的链</span>'}
    </div>

    <div class="topbar__actions">
      <button class="conn" data-state="${connTone}" data-act="open-settings" title="${esc(connLabel)}">
        <span class="conn__dot"></span>${esc(connLabel)}
      </button>
      <button class="btn btn--sm" data-act="toggle-sidebar" title="${MOD}B 收起/展开左栏">${icon('sliders', 13)}</button>
      ${running
        ? `<button class="btn ${stopping ? '' : 'btn--danger'} btn--lg" data-act="stop" ${stopping ? 'disabled' : ''}>
             ${icon(stopping ? 'refresh' : 'stop', 14, stopping ? 'spin' : '')} ${stopping ? '停止中…' : '停止'}
           </button>`
        : `<button class="btn btn--run btn--lg" data-act="run" ${chain ? '' : 'disabled'} title="F5">
             ${icon('play', 14)} 运行
           </button>`}
      <button class="btn btn--primary" data-act="save" ${chain && !state.readonly ? '' : 'disabled'} title="${MOD}S">
        ${icon('save', 14)} 保存
      </button>
      <button class="btn btn--icon" data-act="menu" title="更多">${icon('more', 16)}</button>
    </div>`;
}

/* ------------------------------------------------------------------ 渲染 */
function signature(state) {
  const s = state.chains.map((c) => `${c.id}:${c.name}:${c.running ? 1 : 0}:${c.next_run || ''}:${c.enabled ? 1 : 0}:${c.task_count}`).join('|');
  return `${s}#${state.currentId}#${state.query}#${state.isNew}`;
}

function canvasKey(state) {
  const c = state.chain;
  if (!c) return 'none';
  const structure = c.tasks.map((t) => `${t.id}:${(t.nodes || []).length}:${t.name}:${t.enabled ? 1 : 0}`).join('|');
  const states = Object.entries(state.nodeStates)
    .map(([k, v]) => `${k}:${v.state}:${v.detail || ''}`)
    .join(',');
  return [c.id, c.rev, state.dirty, state.selected.taskId, state.selected.nodeId, structure, states,
    state.runState ? state.runState.phase : '', state.readonly, c.kind, c.enabled ? 1 : 0,
    JSON.stringify(Object.keys(state.expanded).map((k) => [k, state.expanded[k]])),
    c.next_run, c.name, JSON.stringify(c.schedule), c.preamble, c.updated_at].join('#');
}

function inspKey(state) {
  const v = state.validation || {};
  return [state.chain?.id || 'none', state.selected.taskId, state.selected.nodeId, state.inspTab,
    v.errors?.length || 0, v.warnings?.length || 0, state.readonly,
    JSON.stringify(Object.keys(state.nodeChecks)),
    state.chain?.schedule?.mode, state.chain?.kind, state.chain?.rev, state.isNew].join('#');
}

function conKey(state) {
  return [state.conTab, state.onlyCurrentChain, state.levelFilter, state.history.length,
    state.status?.running_count || 0, state.consoleOpen].join('#');
}

/** 保住焦点与光标：检查器里正在输入时不能因为重绘丢焦点。 */
function renderInto(el, html) {
  const active = document.activeElement;
  const inside = active && el.contains(active);
  const bind = inside ? active.dataset.bind : null;
  const start = inside ? active.selectionStart : null;
  const end = inside ? active.selectionEnd : null;
  const scroller = el.querySelector('.insp__body');
  const scrollTop = scroller ? scroller.scrollTop : 0;

  el.innerHTML = html;

  if (bind != null) {
    const again = el.querySelector(`[data-bind="${CSS.escape(bind)}"]`);
    if (again) {
      again.focus({ preventScroll: true });
      if (start != null && again.setSelectionRange) {
        try { again.setSelectionRange(start, end); } catch (e) { /* number 输入不支持选区 */ }
      }
    }
  }
  const nextScroller = el.querySelector('.insp__body');
  if (nextScroller && scrollTop) nextScroller.scrollTop = scrollTop;
}

function renderSide(state, force = false) {
  const sig = signature(state);
  const el = document.getElementById('side');
  if (!force && sig === keys.side) return;
  keys.side = sig;
  el.innerHTML = renderSidebar(state);
  const input = el.querySelector('[data-act="search"]');
  if (input && document.activeElement !== input) input.value = state.query;
}

function renderMain(state, force = false) {
  const sig = canvasKey(state);
  const el = document.getElementById('main');
  const scroller = el.querySelector('.main__scroll');
  const keep = state.chain ? `${state.chain.id}:${state.chain.tasks.length}` : '';
  const sameChain = keep === lastChainKey;
  const top = scroller ? scroller.scrollTop : 0;
  if (!force && sig === keys.canvas) return;
  keys.canvas = sig;
  el.innerHTML = renderCanvas(state);
  const next = el.querySelector('.main__scroll');
  if (next) {
    const reset = !sameChain && !state.isNew;
    next.scrollTop = reset ? 0 : top;
  }
  lastChainKey = keep;
}

function renderInsp(state, force = false) {
  const sig = inspKey(state);
  const el = document.getElementById('insp');
  el.dataset.readonly = String(!!state.readonly);
  if (!force && sig === keys.insp) return;
  keys.insp = sig;
  renderInto(el, renderInspector(state, api));
}

function renderConsole(state, force = false) {
  const sig = conKey(state);
  const bar = document.getElementById('con-bar');
  const panel = document.getElementById('con-panel');
  if (!force && sig === keys.con) return;
  keys.con = sig;
  bar.innerHTML = renderConsoleBar(state);

  if (state.conTab === 'logs') {
    const feedSig = `${state.logs.length}|${state.onlyCurrentChain}|${state.levelFilter}`;
    if (!logView || !panel.contains(logView.el) || feedSig !== logFeedSig) {
      panel.innerHTML = '<div class="logs"></div>';
      logView = new LogView(panel.firstElementChild);
      logView.setRows(state.logs);
      logFeedSig = feedSig;
    }
  } else {
    logView = null;
    panel.innerHTML = state.conTab === 'history' ? renderHistory(state) : renderRuns(state);
  }
}

function renderAll(force = false) {
  const s = api.state;
  document.getElementById('shell').dataset.console = s.consoleOpen ? 'open' : 'closed';
  document.getElementById('shell').dataset.side = s.sidebarOpen ? 'open' : 'closed';
  document.getElementById('top').innerHTML = renderTop(s);
  renderSide(s, force);
  renderMain(s, force);
  renderInsp(s, force);
  renderConsole(s, force);
}

/* ------------------------------------------------------------------ 浮层 */
function toast(msg, tone = 'info') {
  const host = document.getElementById('toasts');
  const el = document.createElement('div');
  el.className = 'toast';
  el.dataset.tone = tone;
  const ic = tone === 'ok' ? 'check' : tone === 'err' ? 'alert' : tone === 'warn' ? 'alert' : 'info';
  el.innerHTML = `${icon(ic, 15)}<span class="toast__msg">${esc(msg)}</span>`;
  host.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

function closeOverlay() {
  const host = document.getElementById('overlay');
  host.innerHTML = '';
  delete host.dataset.modal;
}

function modal({ title, desc = '', body = '', okText = '确定', cancelText = '取消', tone = '' }) {
  return new Promise((resolve) => {
    const host = document.getElementById('overlay');
    host.innerHTML = `<div class="modal-host" data-act="overlay-bg">
      <div class="sheet ${cancelText ? '' : 'sheet--sm'}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
        <div class="sheet__head">
          <span class="sheet__title">${esc(title)}</span>
          <button class="btn btn--ghost btn--icon btn--sm" data-act="modal-cancel">${icon('close', 14)}</button>
        </div>
        ${desc ? `<div class="sheet__desc">${desc}</div>` : ''}
        ${body ? `<div class="sheet__body">${body}</div>` : ''}
        <div class="sheet__foot">
          ${cancelText ? `<button class="btn" data-act="modal-cancel">${esc(cancelText)}</button>` : ''}
          <button class="btn ${tone === 'danger' ? 'btn--danger' : 'btn--primary'}" data-act="modal-ok">${esc(okText)}</button>
        </div>
      </div>
    </div>`;
    const done = (v) => { closeOverlay(); resolve(v); };
    host.querySelector('[data-act="modal-ok"]').onclick = () => {
      const input = host.querySelector('[data-modal-input]');
      done(input ? input.value : true);
    };
    host.querySelectorAll('[data-act="modal-cancel"]').forEach((b) => { b.onclick = () => done(false); });
    host.querySelector('[data-act="overlay-bg"]').onclick = (e) => { if (e.target.dataset.act === 'overlay-bg') done(false); };
    const first = host.querySelector('[data-modal-input]') || host.querySelector('[data-act="modal-ok"]');
    first?.focus();
  });
}

function menu(anchor, items) {
  const host = document.getElementById('overlay');
  const r = anchor.getBoundingClientRect();
  const html = `<div class="menu" style="top:${Math.round(r.bottom + 6)}px;right:${Math.round(window.innerWidth - r.right)}px">
    ${items.map((it, i) => (it === '-'
      ? '<div class="menu__sep"></div>'
      : `<button class="menu__item" data-menu="${i}" data-danger="${!!it.danger}">${it.icon ? icon(it.icon, 14) : ''}${esc(it.label)}${it.kbd ? `<span class="kbd">${esc(it.kbd)}</span>` : ''}</button>`))
      .join('')}
  </div>`;
  host.innerHTML = html;
  const el = host.firstElementChild;
  el.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-menu]');
    if (!btn) return;
    const item = items[Number(btn.dataset.menu)];
    closeOverlay();
    item?.run?.();
  });
  setTimeout(() => {
    const off = (ev) => {
      if (!host.contains(ev.target)) { closeOverlay(); document.removeEventListener('mousedown', off); }
    };
    document.addEventListener('mousedown', off);
  }, 0);
}

async function openSettings() {
  const s = api.state;
  const body = `
    <div class="field">
      <div class="field__label"><span>连接方式</span></div>
      <div class="hint">${s.conn.mode === 'demo'
        ? '当前是演示数据（内存里的假后端）。要连真后端：先在仓库根目录跑 <code>python main.py</code>，再跑 <code>python ui/tools/bridge.py</code>，然后重新打开本页。'
        : `正在通过 <code>ui/tools/bridge.py</code> 连到本机后端（127.0.0.1 loopback）。`}</div>
    </div>
    <div class="field">
      <div class="field__label"><span>版本信息</span></div>
      <div class="hint" style="font-family:var(--mono)">
        app ${esc(s.conn.info?.app || '—')} · version ${esc(s.conn.info?.version || '—')}<br>
        proto ${esc(String(s.conn.info?.proto ?? '—'))} · schema ${esc(String(s.conn.info?.schema ?? '—'))} · pid ${esc(String(s.conn.info?.pid ?? '—'))}
      </div>
    </div>
    <div class="field">
      <div class="field__label"><span>快捷操作</span></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button class="btn btn--sm" data-act="reload-disk">${icon('refresh', 13)} 重新载入当前链</button>
        <button class="btn btn--sm" data-act="reload-dir">${icon('folder', 13)} 重扫任务链目录</button>
        <button class="btn btn--sm" data-act="toggle-readonly">${icon('eye', 13)} 只读模式${s.readonly ? '（开）' : ''}</button>
      </div>
    </div>
    <div class="field">
      <div class="field__label"><span>风格</span></div>
      <div class="hint">当前：${THEME === 'light' ? 'A · 晨光（浅色）' : 'B · 控制室（深色）'}　<a href="${OTHER_PAGE}${location.search}" style="color:var(--accent)">换成另一种 →</a></div>
    </div>`;
  await modal({ title: '连接与设置', body, okText: '知道了', cancelText: '' });
}

function showConflict() {
  const cr = api.state.conflict;
  if (!cr) return;
  const host = document.getElementById('overlay');
  host.dataset.modal = 'conflict';
  host.innerHTML = `<div class="modal-host">
    <div class="sheet" role="dialog" aria-modal="true">
      <div class="sheet__head">
        <span class="sheet__title">磁盘上的版本变了</span>
      </div>
      <div class="sheet__desc">${esc(cr.message)}<br><br>
        可能是别人（CLI / 另一个前端 / 节点自修改 / 调度器维护 next_run）先存了一次。<br>
        别硬覆盖 —— 先拉下来看看再决定。</div>
      <div class="sheet__body">
        <div class="hint">你的改动还在这个页面里，没有丢。</div>
      </div>
      <div class="sheet__foot">
        <button class="btn btn--ghost" data-act="conflict-overwrite">用我的版本覆盖</button>
        <button class="btn btn--primary" data-act="conflict-reload">重新载入磁盘版本</button>
      </div>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ 交互 */
const findNode = (state, taskId, nodeId) => state.chain?.tasks.find((t) => t.id === taskId)?.nodes.find((n) => n.id === nodeId);

async function handleAction(act, el) {
  const s = api.state;
  const taskId = el.dataset.taskId;
  const nodeId = el.dataset.nodeId;

  switch (act) {
    case 'open-chain':
      await api.openChain(el.dataset.chainId).catch((e) => toast(e.message, 'err'));
      break;
    case 'new-chain':
      await api.createChain();
      renderAll(true);
      break;
    case 'select-node':
      api.selectNode(taskId, nodeId);
      break;
    case 'toggle-task':
      api.toggleTask(taskId);
      break;
    case 'add-task':
      api.addTask();
      break;
    case 'add-node':
      api.addNode(taskId);
      break;
    case 'task-del': {
      const task = s.chain.tasks.find((t) => t.id === taskId);
      const ok = await modal({
        title: `删除任务「${task?.name || ''}」？`,
        desc: '任务里的节点会一起删掉。取消后可以再想一下。',
        okText: '删除任务', tone: 'danger',
      });
      if (ok) api.deleteTask(taskId);
      break;
    }
    case 'node-up':
      api.moveNode(taskId, nodeId, -1);
      break;
    case 'node-down':
      api.moveNode(taskId, nodeId, 1);
      break;
    case 'node-dup':
      api.duplicateNode(taskId, nodeId);
      break;
    case 'node-del': {
      const node = findNode(s, taskId, nodeId);
      const ok = await modal({
        title: `删除节点「${node?.name || ''}」？`,
        desc: '别的节点跳到它的跳转会变成断链，保存时后端会报出来。',
        okText: '删除节点', tone: 'danger',
      });
      if (ok) api.deleteNode(taskId, nodeId);
      break;
    }
    case 'node-expose-run':
      await api.run({ task: taskId, node: nodeId });
      break;
    case 'run-task':
      await api.run({ task: taskId });
      break;
    case 'run':
      await api.run({});
      break;
    case 'stop':
      await api.stop();
      break;
    case 'save':
      await api.save();
      break;
    case 'delete-chain':
      await api.deleteChain();
      break;
    case 'toggle-bool': {
      const path = el.dataset.bind;
      const cur = path.split('.').reduce((o, k) => (o == null ? o : o[k]), s.chain);
      api.patch(path, !cur);
      break;
    }
    case 'set-enum':
      api.patch(el.dataset.bind, el.dataset.value);
      break;
    case 'insp-tab':
      api.setTab(el.dataset.tab);
      break;
    case 'con-tab':
      api.setConTab(el.dataset.tab);
      break;
    case 'check-code': {
      const kind = el.dataset.kind || 'node';
      const id = el.dataset.nodeId;
      if (kind === 'chain') {
        try {
          const res = await api.transport.request('check_code', { code: s.chain.preamble || '', kind: 'chain', label: s.chain.name });
          toast(res.ok ? '链级代码语法通过' : `链级代码语法错误：${res.error}`, res.ok ? 'ok' : 'err');
        } catch (e) { toast(e.message, 'err'); }
      } else {
        api.checkNode(id);
      }
      break;
    }
    case 'validate':
      await api.validateNow();
      break;
    case 'copy-id':
      await copyText(el.dataset.value);
      toast('节点 id 已复制', 'ok');
      break;
    case 'edit-name':
      api.setTab('chain');
      setTimeout(() => document.querySelector('[data-name-input]')?.select(), 30);
      break;
    case 'toggle-sidebar':
      api.toggleSidebar();
      break;
    case 'toggle-console':
      api.toggleConsole();
      renderAll(true);
      break;
    case 'only-current':
      api.setOnlyCurrent(!s.onlyCurrentChain);
      break;
    case 'clear-logs':
      s.logs = [];
      logView?.clear();
      renderConsole(s, true);
      toast('已清空本地日志显示（后端缓冲没动）', 'info');
      break;
    case 'reload-disk':
      await api.reloadFromDisk();
      break;
    case 'reload-dir':
      try {
        const res = await api.transport.request('reload');
        toast(`已重扫：${res.reloaded} 条有变化，共 ${res.chain_count} 条链`, 'ok');
        await api.refreshChains();
      } catch (e) { toast(e.message, 'err'); }
      break;
    case 'toggle-readonly':
      api.toggleReadonlyDemo();
      break;
    case 'open-settings':
      await openSettings();
      closeOverlay();
      break;
    case 'conn-info':
      await openSettings();
      break;
    case 'conflict-reload':
      closeOverlay();
      api.dismissConflict();
      await api.reloadFromDisk();
      break;
    case 'conflict-overwrite':
      closeOverlay();
      await api.overwriteConflict();
      break;
    case 'retry-connect':
      location.reload();
      break;
    case 'use-demo': {
      const url = new URL(location.href);
      url.searchParams.set('mode', 'mock');
      location.href = url.href;
      break;
    }
    case 'menu': {
      const items = [
        { label: '重新载入当前链', icon: 'refresh', run: () => api.reloadFromDisk() },
        { label: '重扫任务链目录', icon: 'folder', run: () => handleAction('reload-dir', el) },
        '-',
        { label: '切换风格', icon: 'sliders', run: () => { location.href = OTHER_PAGE + location.search; } },
        { label: '设计规范', icon: 'kv', run: () => window.open(new URL('design/gui-spec.md', location.href).href, '_blank') },
        { label: '连接与设置', icon: 'plug', run: () => openSettings() },
        '-',
        { label: '删除当前链', icon: 'trash', danger: true, run: () => api.deleteChain() },
      ];
      menu(el, items);
      break;
    }
    default:
      break;
  }
}

function bindEvents() {
  document.addEventListener('click', (e) => {
    const target = e.target.closest('[data-act]');
    if (!target) return;
    const act = target.dataset.act;
    if (['search', 'level-filter', 'only-current'].includes(act)) return;
    if (target.tagName === 'SELECT') return;
    e.preventDefault();
    handleAction(act, target);
  });

  document.addEventListener('keydown', (e) => {
    const active = document.activeElement;
    const typing = active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT');
    if (e.key === 'Escape') {
      if (document.getElementById('overlay').innerHTML) { closeOverlay(); return; }
      if (typing) active.blur();
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      api.save();
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
      e.preventDefault();
      api.toggleSidebar();
    }
    if (e.key === 'F5' || ((e.ctrlKey || e.metaKey) && e.key === 'Enter')) {
      e.preventDefault();
      if (!api.state.runState) api.run({});
    }
    if ((typing && !(e.ctrlKey || e.metaKey)) || e.altKey) return;
  });

  document.addEventListener('input', (e) => {
    const el = e.target.closest('[data-bind]');
    if (!el || el.tagName === 'SELECT') return;
    if (el.dataset.act === 'search') { api.setQuery(el.value); return; }
    const path = el.dataset.bind;
    const type = el.dataset.type || 'text';
    let value = el.value;
    if (type === 'num') value = value === '' ? 0 : Number(value);
    if (type === 'iso') value = value ? (value.length === 16 ? `${value}:00` : value) : null;
    api.patch(path, value);
    if (el.dataset.code) {
      const nodeId = el.closest('[data-bind]')?.dataset.bind?.split('.').slice(-3, -1).join('.') || '';
      const taskIdx = path.startsWith('tasks.') ? Number(path.split('.')[1]) : -1;
      const nodeIdx = path.startsWith('tasks.') ? Number(path.split('.')[3]) : -1;
      const node = taskIdx >= 0 ? api.state.chain?.tasks[taskIdx]?.nodes[nodeIdx] : null;
      if (node) api.checkNode(node.id);
      void nodeId;
    }
    if (el.dataset.nameInput) {
      const title = document.getElementById('chain-title');
      if (title) title.textContent = el.value || '未命名链';
    }
  });

  document.addEventListener('change', (e) => {
    const el = e.target.closest('[data-act="level-filter"]');
    if (el) { api.setLevel(el.value); return; }
    const sel = e.target.closest('select[data-bind]');
    if (sel) api.patch(sel.dataset.bind, sel.value);
  });

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.node__card[role="button"]');
    if (card) { e.preventDefault(); card.click(); }
  });

  // 代码编辑器：Tab 缩进、行号滚动同步
  document.addEventListener('keydown', (e) => {
    const area = e.target.closest('[data-code]');
    if (!area) return;
    if (e.key === 'Tab') {
      e.preventDefault();
      const { selectionStart: a, selectionEnd: b, value } = area;
      area.value = `${value.slice(0, a)}    ${value.slice(b)}`;
      area.selectionStart = area.selectionEnd = a + 4;
      area.dispatchEvent(new Event('input', { bubbles: true }));
    }
    if (e.key === 'Enter') {
      const { selectionStart: a, value } = area;
      const line = value.slice(0, a).split('\n').pop();
      const indent = (line.match(/^[ \t]*/) || [''])[0];
      const extra = /:\s*$/.test(line) ? '    ' : '';
      if (indent || extra) {
        e.preventDefault();
        const ins = `\n${indent}${extra}`;
        area.value = value.slice(0, a) + ins + value.slice(a);
        area.selectionStart = area.selectionEnd = a + ins.length;
        area.dispatchEvent(new Event('input', { bubbles: true }));
      }
    }
  });

  document.addEventListener('scroll', (e) => {
    const area = e.target.closest?.('[data-code]');
    if (!area) return;
    const gutter = area.closest('.code__wrap')?.querySelector('.code__gutter');
    if (gutter) gutter.scrollTop = area.scrollTop;
  }, true);
}

/* ------------------------------------------------------------------ 启动 */
async function boot() {
  document.getElementById('app').innerHTML = shellHtml();
  bindEvents();

  let transport;
  try {
    transport = await createTransport();
  } catch (e) {
    toast(`${e.message} · 先切成演示数据`, 'err');
    const url = new URL(location.href);
    url.searchParams.set('mode', 'mock');
    location.replace(url.href);
    return;
  }
  api = createStore(transport);
  api.setAsk((payload) => modal(payload));

  api.state.sidebarOpen = loc('aris.side', 'open') === 'open';
  api.state.consoleOpen = loc('aris.console', 'open') === 'open';

  api.on((topic, payload, state) => {
    if (topic === 'toast') { toast(payload.msg, payload.tone); return; }
    if (topic === 'logs' && logView && state.conTab === 'logs') {
      logView.append(payload);
      return;
    }
    if (topic === 'nodestate') { renderMain(state); return; }
    if (topic === 'confirm') return;
    renderAll();
    const host = document.getElementById('overlay');
    if (state.conflict && host.dataset.modal !== 'conflict') showConflict();
    save('aris.side', state.sidebarOpen ? 'open' : 'closed');
    save('aris.console', state.consoleOpen ? 'open' : 'closed');
  });

  await api.boot().catch((e) => toast(`启动失败：${e.message}`, 'err'));
  renderAll(true);

  if (api.state.conn.mode === 'demo') {
    setTimeout(() => toast('当前是演示数据 · 想连真后端见 README', 'info'), 900);
  }
  window.addEventListener('beforeunload', (e) => {
    if (api.state.dirty) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
  window.__aris = api; // 调试用，正式壳里可删
}

boot();

