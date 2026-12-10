/* ============================================================================
   应用状态 + 动作。界面只读这里，所有写操作都从这里发命令。
   ----------------------------------------------------------------------------
   硬约束（doc/23）：
     · 整份提交：draft 是 get_chain 的完整对象就地改，不另拼 JSON
     · 校验只问后端：validate_chain / check_code，本地不重复实现
     · 乐观锁：保存带 expected_rev；冲突不硬覆盖
     · 断线重连拉全量；前端绝不发 shutdown
   ========================================================================= */

import { clone, setPath, debounce, nowSec } from './util.js';

const MAX_LOGS = 2000;

export const EMPTY_CHAIN = {
  schema: 1,
  id: '',
  name: '未命名链',
  kind: 'normal',
  enabled: true,
  schedule: { mode: 'manual', times: [], every_hours: 0, at: null },
  next_run: null,
  preamble: '',
  tasks: [],
};

const newId = () =>
  'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });

export function createStore(transport) {
  const state = {
    conn: transport.state(),
    chains: [],
    currentId: null,
    chain: null,
    original: null,
    isNew: false,
    dirty: false,
    selected: { taskId: null, nodeId: null },
    inspTab: 'node',
    conTab: 'logs',
    validation: { ok: true, errors: [], warnings: [] },
    nodeChecks: {},
    logs: [],
    history: [],
    status: null,
    nodeStates: {},
    runState: null,          // { chainId, runId, phase: 'running' | 'stopping' }
    readonly: false,
    external: null,          // 外部变更：{ rev, at }
    conflict: null,          // { message }
    sidebarOpen: true,
    consoleOpen: true,
    query: '',
    levelFilter: '',
    onlyCurrentChain: true,
    expanded: {},            // taskId -> bool（折叠状态，默认展开）
    busy: null,
    offline: false,
    lastError: null,
  };

  let ask = null;
  const setAsk = (fn) => { ask = fn; };

  const listeners = new Set();
  const emit = (topic = 'change', payload) => {
    listeners.forEach((fn) => {
      try { fn(topic, payload, state); } catch (e) { console.error('[store] listener', e); }
    });
  };
  const change = () => emit('change');
  const toast = (msg, tone = 'info', ms) => emit('toast', { msg, tone, ms });

  /* --------------------------------------------------------------- 派生 */
  const brief = (id) => state.chains.find((c) => c.id === id) || null;
  const currentNode = () => {
    const { taskId, nodeId } = state.selected;
    if (!state.chain || !taskId || !nodeId) return null;
    const task = state.chain.tasks.find((t) => t.id === taskId);
    if (!task) return null;
    return task.nodes.find((n) => n.id === nodeId) || null;
  };
  const currentTask = () => {
    const { taskId } = state.selected;
    return state.chain?.tasks.find((t) => t.id === taskId) || null;
  };

  /* --------------------------------------------------------------- 读 */
  async function refreshChains() {
    const list = await transport.request('list_chains');
    state.chains = list;
    // 演示后端里临时链会被自动清理，选中项要跟着消失
    if (state.currentId && !list.some((c) => c.id === state.currentId) && !state.isNew) {
      state.currentId = null;
      state.chain = null;
      state.original = null;
    }
    change();
  }

  async function refreshStatus() {
    try {
      state.status = await transport.request('get_status');
      change();
    } catch (e) { /* 状态是附加信息，失败不打断主流程 */ }
  }

  async function refreshHistory() {
    try {
      const key = state.currentId && !state.isNew ? state.currentId : undefined;
      state.history = await transport.request('get_history', key ? { key, limit: 50 } : { limit: 50 });
      change();
    } catch (e) { /* 同上 */ }
  }

  async function refreshLogs() {
    try {
      const args = { n: state.onlyCurrentChain && state.currentId && !state.isNew ? 300 : 300 };
      if (state.onlyCurrentChain && state.currentId && !state.isNew) args.chain = state.currentId;
      if (state.levelFilter) args.level = state.levelFilter;
      state.logs = await transport.request('tail_log', args);
      change();
    } catch (e) { /* 同上 */ }
  }

  async function openChain(key) {
    if (state.dirty && state.currentId !== key) {
      const ok = ask ? await ask({
        title: '切换链会丢掉未保存的改动',
        desc: `「${state.chain?.name || ''}」还有改动没保存，切过去就没了。`,
        okText: '丢掉改动并切换',
        tone: 'warn',
      }) : true;
      if (!ok) return;
    }
    const data = await transport.request('get_chain', { key });
    applyChain(data);
  }

  function applyChain(data) {
    state.chain = data;
    state.original = clone(data);
    state.currentId = data.id;
    state.isNew = false;
    state.dirty = false;
    state.external = null;
    state.selected = { taskId: data.tasks?.[0]?.id || null, nodeId: data.tasks?.[0]?.nodes?.[0]?.id || null };
    state.nodeStates = {};
    refreshLogs();
    refreshHistory();
    change();
  }

  /* --------------------------------------------------------------- 改 */
  function touch() {
    state.dirty = true;
    runValidate();
    change();
  }

  function patch(path, value) {
    if (!state.chain) return;
    setPath(state.chain, path, value);
    if (path === 'schedule.mode') {
      const s = state.chain.schedule;
      if (value === 'daily' && !(s.times || []).length) s.times = ['09:00'];
      if (value === 'daily') s.at = null;
      if (value === 'interval') { s.times = []; s.at = null; if (!(s.every_hours > 0)) s.every_hours = 6; }
      if (value === 'once') { s.times = []; if (!s.at) s.at = state.chain.next_run || new Date(Date.now() + 3600e3).toISOString().slice(0, 19); }
      if (value === 'manual') { s.times = []; s.at = null; }
    }
    if (path === 'schedule.times') {
      state.chain.schedule.times = String(value).split(/[,，\s]+/).map((t) => t.trim()).filter(Boolean);
    }
    touch();
  }

  const runValidate = debounce(async () => {
    if (!state.chain) return;
    try {
      state.validation = await transport.request('validate_chain', { chain: state.chain });
    } catch (e) {
      state.validation = { ok: false, errors: [{ where: '校验', message: e.message }], warnings: [] };
    }
    change();
  }, 420);

  async function validateNow() {
    runValidate.cancel();
    if (!state.chain) return state.validation;
    try {
      state.validation = await transport.request('validate_chain', { chain: state.chain });
    } catch (e) {
      state.validation = { ok: false, errors: [{ where: '校验', message: e.message }], warnings: [] };
    }
    change();
    return state.validation;
  }

  const runCodeCheck = debounce(async (nodeId) => {
    const task = state.chain?.tasks.find((t) => t.nodes.some((n) => n.id === nodeId));
    const node = task?.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    try {
      const res = await transport.request('check_code', { code: node.code || '', kind: 'node', label: node.name || node.id });
      state.nodeChecks[nodeId] = { ...res, at: nowSec() };
    } catch (e) {
      state.nodeChecks[nodeId] = { ok: false, error: e.message, at: nowSec() };
    }
    change();
  }, 700);

  function checkNode(nodeId) {
    state.nodeChecks[nodeId] = { pending: true, ok: true, error: '', at: nowSec() };
    change();
    runCodeCheck(nodeId);
  }

  /* --------------------------------------------------------------- 结构操作 */
  function selectNode(taskId, nodeId) {
    state.selected = { taskId, nodeId };
    if (nodeId) state.inspTab = 'node';
    change();
  }

  function addTask() {
    if (!state.chain) return;
    const id = newId();
    state.chain.tasks.push({ id, name: `新任务 ${state.chain.tasks.length + 1}`, preamble: '', retry: 0, enabled: true, nodes: [] });
    state.expanded[id] = true;
    state.selected = { taskId: id, nodeId: null };
    touch();
  }

  function addNode(taskId) {
    const task = state.chain?.tasks.find((t) => t.id === taskId);
    if (!task) return;
    const id = newId();
    task.nodes.push({ id, name: `新节点 ${task.nodes.length + 1}`, code: '', next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true });
    state.selected = { taskId, nodeId: id };
    state.inspTab = 'node';
    state.expanded[taskId] = true;
    touch();
  }

  function moveNode(taskId, nodeId, delta) {
    const task = state.chain?.tasks.find((t) => t.id === taskId);
    if (!task) return;
    const i = task.nodes.findIndex((n) => n.id === nodeId);
    const j = i + delta;
    if (i < 0 || j < 0 || j >= task.nodes.length) return;
    const [n] = task.nodes.splice(i, 1);
    task.nodes.splice(j, 0, n);
    touch();
  }

  function duplicateNode(taskId, nodeId) {
    const task = state.chain?.tasks.find((t) => t.id === taskId);
    const node = task?.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    const copy = clone(node);
    copy.id = newId();
    copy.name = `${node.name} 副本`;
    // 跳转指向原目标，但自跳要改到自己身上，否则复制出来就变成环
    if (copy.next === node.id) copy.next = copy.id;
    if (copy.on_error === node.id) copy.on_error = copy.id;
    task.nodes.splice(task.nodes.indexOf(node) + 1, 0, copy);
    state.selected = { taskId, nodeId: copy.id };
    touch();
    toast('已复制节点（跳转按原目标保留）', 'ok');
  }

  function deleteNode(taskId, nodeId) {
    const task = state.chain?.tasks.find((t) => t.id === taskId);
    if (!task) return;
    const i = task.nodes.findIndex((n) => n.id === nodeId);
    if (i < 0) return;
    task.nodes.splice(i, 1);
    // 别的节点跳到这里 → 断链，交给后端校验报错，前端不悄悄改别人的跳转
    if (state.selected.nodeId === nodeId) {
      const nextNode = task.nodes[Math.min(i, task.nodes.length - 1)];
      state.selected = { taskId, nodeId: nextNode ? nextNode.id : null };
    }
    touch();
  }

  function deleteTask(taskId) {
    const tasks = state.chain?.tasks || [];
    const i = tasks.findIndex((t) => t.id === taskId);
    if (i < 0) return;
    tasks.splice(i, 1);
    if (state.selected.taskId === taskId) {
      const next = tasks[Math.min(i, tasks.length - 1)];
      state.selected = { taskId: next?.id || null, nodeId: next?.nodes?.[0]?.id || null };
    }
    touch();
  }

  /* --------------------------------------------------------------- 保存 */
  async function save({ force = false } = {}) {
    if (!state.chain) return false;
    if (state.readonly) { toast('后端是只读模式（ipc.allow_write=false），改不了', 'warn'); return false; }
    state.busy = 'save';
    change();
    const validation = await validateNow();
    if (!validation.ok) {
      state.inspTab = 'checks';
      state.busy = null;
      change();
      toast(`结构有错，存不了：${validation.errors[0]?.message || '未知错误'}`, 'err');
      return false;
    }
    const payload = clone(state.chain);
    delete payload.running;
    try {
      let res;
      if (state.isNew || !payload.id) {
        res = await transport.request('create_chain', { chain: payload });
      } else {
        const args = { chain: payload };
        if (!force) args.expected_rev = state.original?.rev;
        res = await transport.request('update_chain', args);
      }
      state.chain = res.chain;
      state.original = clone(res.chain);
      state.currentId = res.chain.id;
      state.isNew = false;
      state.dirty = false;
      state.external = null;
      state.validation = res.validation || validation;
      state.busy = null;
      change();
      toast(res.running ? '已保存 · 当前这次运行仍用旧版本，改动下次生效' : `已保存 rev=${res.chain.rev}`, 'ok');
      refreshChains();
      return true;
    } catch (e) {
      state.busy = null;
      if (e.code === 'conflict') {
        state.conflict = { message: e.message };
        change();
        return false;
      }
      if (e.code === 'write_disabled') {
        state.readonly = true;
        change();
        toast('后端切成了只读模式，编辑已锁', 'warn');
        return false;
      }
      change();
      toast(`保存失败：${e.message}`, 'err');
      return false;
    }
  }

  /* --------------------------------------------------------------- 运行 */
  async function run({ task, node, trigger = 'ui' } = {}) {
    if (!state.chain) return;
    if (state.dirty) {
      const ok = ask ? await ask({
        title: '还没保存，要先存再跑吗？',
        desc: '浏览器里跑的是内存中这次运行；磁盘上的旧版本不会包含你的改动。',
        okText: '先保存再运行',
        cancelText: '直接跑旧版本',
      }) : false;
      if (ok) {
        const saved = await save();
        if (!saved) return;
      }
    }
    try {
      state.busy = 'run';
      change();
      const args = { key: state.currentId, trigger };
      if (task) args.task = task;
      if (node) args.node = node;
      const res = await transport.request('run_chain', args);
      state.runState = { chainId: res.chain_id, runId: res.run_id, phase: 'running' };
      toast(`已受理 · run ${res.run_id}`, 'ok');
      state.conTab = 'logs';
      refreshStatus();
    } catch (e) {
      if (e.code === 'already_running') toast('这条链已经在跑了', 'warn');
      else if (e.code === 'too_many_running') toast('并发已满（上限 2），等一条跑完', 'warn');
      else toast(`运行失败：${e.message}`, 'err');
    } finally {
      state.busy = null;
      change();
    }
  }

  async function stop() {
    if (!state.chain) return;
    try {
      state.runState = { ...(state.runState || {}), chainId: state.currentId, phase: 'stopping' };
      change();
      const res = await transport.request('stop_chain', { key: state.currentId });
      if (!res.stopped) {
        state.runState = null;
        toast('这条链当前没在跑', 'info');
      } else {
        toast('已请求停止 · 等当前节点响应', 'warn');
        pollUntilIdle();
      }
    } catch (e) {
      state.runState = null;
      toast(`停止失败：${e.message}`, 'err');
    }
    change();
  }

  async function pollUntilIdle() {
    for (let i = 0; i < 40; i += 1) {
      await new Promise((r) => setTimeout(r, 500));
      const s = state.runState;
      if (!s) return;
      try {
        const st = await transport.request('get_status', { key: s.chainId });
        if (!st.running) {
          state.runState = null;
          change();
          refreshChains();
          return;
        }
      } catch (e) { return; }
    }
  }

  /* --------------------------------------------------------------- 其它 */
  async function createChain() {
    state.chain = clone(EMPTY_CHAIN);
    state.chain.name = '未命名链';
    state.chain.tasks = [{ id: newId(), name: '第一个任务', preamble: '', retry: 0, enabled: true, nodes: [] }];
    state.original = null;
    state.currentId = null;
    state.isNew = true;
    state.dirty = true;
    state.selected = { taskId: state.chain.tasks[0].id, nodeId: null };
    state.validation = { ok: true, errors: [], warnings: [] };
    state.inspTab = 'chain';
    change();
    emit('focus:name', {});
  }

  async function deleteChain() {
    if (!state.chain || state.isNew) return;
    const ok = ask ? await ask({
      title: `删除「${state.chain.name}」？`,
      desc: '会送进回收站，不静默永久删除。正在运行也允许删（本次运行用内存快照）。',
      okText: '删除',
      tone: 'danger',
    }) : false;
    if (!ok) return;
    try {
      await transport.request('delete_chain', { key: state.currentId });
      toast('已删除（回收站）', 'ok');
      state.currentId = null;
      state.chain = null;
      state.original = null;
      await refreshChains();
      change();
    } catch (e) {
      toast(`删除失败：${e.message}`, 'err');
    }
  }

  async function reloadFromDisk() {
    if (!state.currentId) return;
    try {
      const data = await transport.request('get_chain', { key: state.currentId });
      applyChain(data);
      toast('已重新载入磁盘上的版本', 'ok');
    } catch (e) {
      toast(`载入失败：${e.message}`, 'err');
    }
  }

  async function overwriteConflict() {
    state.conflict = null;
    const data = await transport.request('get_chain', { key: state.currentId });
    // 用磁盘上的 rev 作基线，用户明确选择覆盖
    state.original = clone(data);
    change();
    await save({ force: true });
  }

  function dismissConflict() {
    state.conflict = null;
    change();
  }

  function toggleReadonlyDemo() {
    if (transport.kind !== 'mock') {
      toast('只读模式由后端 ipc.allow_write 决定，前端只负责显示', 'info');
      return;
    }
    transport.setReadonly(!state.readonly);
    if (!transport.backend.allowWrite) {
      state.readonly = true;
      toast('已切到只读：写命令会回 write_disabled', 'warn');
    } else {
      state.readonly = false;
      toast('已恢复可写', 'ok');
    }
    change();
  }

  function toggleTask(taskId) {
    state.expanded[taskId] = state.expanded[taskId] === false;
    change();
  }

  /* --------------------------------------------------------------- 事件 */
  function wireEvents() {
    transport.on('log', (rec) => {
      state.logs.push(rec);
      if (state.logs.length > MAX_LOGS) state.logs.splice(0, state.logs.length - MAX_LOGS);
      emit('logs', rec);
    });

    transport.on('status', (ev) => {
      state.nodeStates[ev.node_id] = { state: ev.state, detail: ev.detail, ts: ev.ts, ms: ev.ms };
      if (ev.chain_id === state.currentId) {
        state.selected.taskId = ev.task_id || state.selected.taskId;
      }
      emit('nodestate', ev);
    });

    transport.on('run', async (ev) => {
      if (ev.state === 'started') {
        state.runState = { chainId: ev.chain_id, runId: ev.run_id, phase: 'running' };
        if (ev.chain_id === state.currentId) {
          Object.keys(state.nodeStates).forEach((k) => delete state.nodeStates[k]);
        }
      } else if (ev.state === 'finished') {
        state.runState = null;
        refreshChains();
        refreshHistory();
      }
      change();
    });

    transport.on('chains_changed', async (ev) => {
      refreshChains().catch(() => {});
      if (!ev.chain_id || ev.chain_id !== state.currentId) return;
      if (['create', 'update'].includes(ev.reason)) {
        const mine = state.original && ev.rev === state.original.rev && !state.dirty;
        if (mine || state.isNew) return;
        if (ev.rev === state.original?.rev) return;
      }
      if (ev.reason === 'delete') return;
      state.external = { rev: ev.rev, at: ev.updated_at || '', reason: ev.reason };
      change();
    });

    transport.on('notice', (ev) => {
      if (ev?.msg) toast(ev.msg, ev.level === 'warn' ? 'warn' : 'info');
    });

    transport.on('reconnect', async () => {
      // doc/23 §3.4：重连第一件事是拉全量
      await refreshChains().catch(() => {});
      if (state.currentId && !state.isNew) {
        try {
          const data = await transport.request('get_chain', { key: state.currentId });
          if (!state.dirty) applyChain(data);
          else state.external = { rev: data.rev, at: data.updated_at, reason: 'rescan' };
        } catch (e) { /* 链可能被删了，refreshChains 已经处理 */ }
      }
      await refreshLogs();
      await refreshHistory();
      await refreshStatus();
    });

    transport.on('state', (s) => {
      state.conn = { ...state.conn, ...s };
      state.offline = s.mode === 'live' && s.connected === false;
      change();
    });
  }

  /* --------------------------------------------------------------- 启动 */
  async function boot() {
    wireEvents();
    try {
      const health = await transport.request('ping');
      state.conn = { ...transport.state(), info: health };
      if (transport.kind === 'mock') state.conn.mode = 'demo';
    } catch (e) {
      // 桥接在、后端没起：明确告诉用户，而不是安静地转圈
      state.offline = true;
      change();
      return;
    }
    await refreshChains();
    if (state.chains.length) {
      // 默认打开节点最多的那条，演示/日常使用都更像「主链」
      const first = [...state.chains].sort((a, b) => (b.node_count || 0) - (a.node_count || 0))[0];
      await openChain(first.id).catch((e) => toast(`打开链失败：${e.message}`, 'err'));
    }
    await refreshStatus();
    await refreshLogs();
    await refreshHistory();
    change();
  }

  return {
    state,
    transport,
    on: (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    emit,
    boot,
    // 读
    brief, currentNode, currentTask,
    refreshChains, refreshStatus, refreshHistory, refreshLogs,
    // 链
    openChain, createChain, deleteChain, save, validateNow, reloadFromDisk,
    overwriteConflict, dismissConflict,
    // 改
    patch, touch, selectNode, addTask, addNode, moveNode, duplicateNode, deleteNode, deleteTask,
    toggleTask, checkNode, toggleReadonlyDemo,
    // 运行
    run, stop,
    setAsk,
    // 视图
    setTab: (tab) => { state.inspTab = tab; change(); },
    setConTab: (tab) => { state.conTab = tab; change(); },
    toggleSidebar: () => { state.sidebarOpen = !state.sidebarOpen; change(); },
    toggleConsole: () => { state.consoleOpen = !state.consoleOpen; change(); },
    setQuery: (q) => { state.query = q; change(); },
    setLevel: (l) => { state.levelFilter = l; refreshLogs(); },
    setOnlyCurrent: (v) => { state.onlyCurrentChain = v; refreshLogs(); },
    toast,
  };
}
