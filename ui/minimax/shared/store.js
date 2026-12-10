/* Aris UI · 状态仓库（不含任何 DOM）
 *
 * 两套皮肤共用这一份：皮肤只负责「把 state 画出来」+「把点击翻译成 action」。
 * 存链流程、乐观锁、事件处理、断线重连全在这里，遵循 doc/19 §5.3 与 doc/23：
 *
 *   get_chain → 就地改 → validate_chain → update_chain(expected_rev)
 *   成功 → 用返回值覆盖本地那份（rev 已变）
 *   conflict → 不硬覆盖，交给用户选「重新载入 / 覆盖保存」
 *   结构错 → 后端回 invalid_chain，界面要说清是「存不进去」而不是「存了会出事」
 *
 * 事件只当增量信号，状态以 get_chain / list_chains 为准；重连第一件事是拉全量。
 */
(function (g) {
  'use strict';

  var MAX_LOGS = 5000;

  function create(transport) {
    var toastSeq = 0;
    var pollTimer = null;
    var validateTimer = null;
    var subs = [];

    var state = {
      conn: { state: 'connecting', detail: '', mode: transport.mode },
      info: null,
      readonly: false,

      status: { running: [], running_count: 0, max_parallel: 2, chain_count: 0, temp_chain_count: 0, uptime: 0 },
      chains: [],
      query: '',
      kindFilter: 'all',            // all / normal / temp / running

      selectedId: null,
      selection: { type: 'chain' }, // chain / task / node
      draft: null,                  // 正在编辑的整份链 JSON（含未知键）
      baseRev: null,
      baseUpdatedAt: null,
      dirty: false,
      validation: null,
      running: null,                // 选中链的运行句柄
      stopping: false,
      nodeStates: {},               // nodeId → {state, ms, detail}（最近一次运行）
      progress: {},                 // chainId → 最近一条 status 事件

      logs: [],
      logFilter: { level: 'all', q: '', onlySelected: false },
      history: [],
      historyScope: 'all',          // all / selected

      conflict: null,
      external: null,
      saving: false,
      validating: false,
      toasts: []
    };

    function emit(keys) {
      subs.slice().forEach(function (cb) {
        try { cb(state, keys); } catch (e) { if (g.console) { g.console.error(e); } }
      });
    }

    function subscribe(cb) {
      subs.push(cb);
      return function () { subs = subs.filter(function (x) { return x !== cb; }); };
    }

    /* ------------------------------------------------------------ 提示 */

    function toast(message, tone, sticky) {
      var item = { id: ++toastSeq, message: message, tone: tone || 'info', ts: Date.now() };
      state.toasts.push(item);
      if (state.toasts.length > 4) { state.toasts.shift(); }
      emit(['toasts']);
      if (!sticky) {
        setTimeout(function () { dismissToast(item.id); }, 5200);
      }
      return item.id;
    }

    function dismissToast(id) {
      var before = state.toasts.length;
      state.toasts = state.toasts.filter(function (t) { return t.id !== id; });
      if (state.toasts.length !== before) { emit(['toasts']); }
    }

    /* ------------------------------------------------------------ 连接 */

    function connect() {
      return transport.connect().then(function (res) {
        state.info = res.info || null;
        state.readonly = !!res.readonly;
        emit(['conn', 'info']);
        return Promise.all([refreshChains(), tailLog(200), loadHistory()]);
      }).catch(function (e) {
        state.conn = { state: 'offline', detail: e.message || '连不上后端', mode: transport.mode };
        emit(['conn']);
        toast('后端未运行：' + (e.message || '连不上'), 'fail', true);
      });
    }

    transport.onConnection(function (conn) {
      var was = state.conn.state;
      state.conn = conn;
      emit(['conn']);
      if (conn.state === 'connected' && was === 'offline') {
        toast('已重新连上后端，正在拉全量', 'ok');
        refreshChains();
        tailLog(200);
        loadHistory();
        if (state.selectedId && !state.dirty) { loadChain(state.selectedId, { silent: true }); }
      }
    });

    /* ------------------------------------------------------------ 读 */

    function refreshChains() {
      return transport.call('list_chains', {}).then(function (list) {
        state.chains = list || [];
        var cur = state.chains.filter(function (c) { return c.id === state.selectedId; })[0];
        if (cur) { state.running = cur.running || null; }
        emit(['chains', 'flags']);
        return state.chains;
      }).catch(function (e) {
        if (e.code !== 'internal') { toast('读取任务链失败：' + e.message, 'fail'); }
      });
    }

    function refreshStatus() {
      return transport.call('get_status', {}).then(function (st) {
        state.status = st;
        emit(['status']);
        return st;
      }).catch(function () { /* 状态面板不是关键路径，失败不打扰 */ });
    }

    function loadChain(id, opts) {
      opts = opts || {};
      if (!id) { return Promise.resolve(); }
      return transport.call('get_chain', { key: id }).then(function (data) {
        var running = data.running || null;
        delete data.running;                       // 传输字段，别当链字段（doc/23 §4）
        state.selectedId = data.id;
        state.draft = data;
        state.baseRev = data.rev;
        state.baseUpdatedAt = data.updated_at;
        state.dirty = false;
        state.conflict = null;
        state.external = null;
        state.running = running;
        state.stopping = false;
        state.nodeStates = {};
        if (!opts.keepSelection) { state.selection = { type: 'chain' }; }
        emit(['draft', 'selection', 'flags', 'nodestates']);
        return validate({ quiet: true });
      }).catch(function (e) {
        if (e.code === 'chain_not_found') {
          toast('这条链已经不在了（可能被删或被节点自删）', 'warn');
          state.selectedId = null;
          state.draft = null;
          emit(['draft', 'selection', 'chains']);
          refreshChains();
        } else {
          toast('读取任务链失败：' + e.message, 'fail');
        }
      });
    }

    function select(id) {
      if (state.selectedId === id && state.draft) { return Promise.resolve(); }
      state.selectedId = id;
      state.draft = null;
      state.selection = { type: 'chain' };
      emit(['selection', 'draft']);
      return loadChain(id);
    }

    /** 关掉当前链（夜航皮肤关掉最后一个标签页时用）。 */
    function deselect() {
      state.selectedId = null;
      state.draft = null;
      state.selection = { type: 'chain' };
      state.validation = null;
      state.running = null;
      state.dirty = false;
      state.conflict = null;
      state.external = null;
      state.nodeStates = {};
      emit(['selection', 'draft', 'flags', 'nodestates']);
    }

    function tailLog(n) {
      return transport.call('tail_log', { n: n || 200 }).then(function (items) {
        state.logs = items || [];
        emit(['logs']);
      }).catch(function () { /* 日志拿不到不影响主流程 */ });
    }

    function loadHistory() {
      var args = { limit: 50 };
      if (state.historyScope === 'selected' && state.selectedId) { args.key = state.selectedId; }
      return transport.call('get_history', args).then(function (items) {
        state.history = items || [];
        emit(['history']);
      }).catch(function () { /* 同上 */ });
    }

    /* ------------------------------------------------------------ 改 */

    function scheduleValidate() {
      if (validateTimer) { clearTimeout(validateTimer); }
      validateTimer = setTimeout(function () { validateTimer = null; validate({ quiet: true }); }, 700);
    }

    /** 就地改草稿。silent=true 时只更新「未保存」标记，不触发重画（表单自己在输入）。 */
    function patch(mutator, opts) {
      if (!state.draft || state.readonly) { return; }
      mutator(state.draft);
      state.dirty = true;
      emit(opts && opts.silent ? ['flags'] : ['draft', 'flags']);
      scheduleValidate();
    }

    function validate(opts) {
      opts = opts || {};
      if (!state.draft) { return Promise.resolve(); }
      state.validating = true;
      if (!opts.quiet) { emit(['flags']); }
      var snapshot = state.draft;
      return transport.call('validate_chain', { chain: snapshot }).then(function (report) {
        if (state.draft !== snapshot) { return; }      // 期间又改了，这次结果作废
        state.validation = report;
        state.validating = false;
        emit(['validation', 'flags']);
      }).catch(function (e) {
        state.validating = false;
        emit(['flags']);
        if (!opts.quiet) { toast('校验失败：' + e.message, 'fail'); }
      });
    }

    function save(opts) {
      opts = opts || {};
      if (!state.draft || state.saving) { return Promise.resolve(); }
      state.saving = true;
      emit(['flags']);

      var args = { chain: state.draft };
      if (!opts.force && state.baseRev !== null && state.baseRev !== undefined) {
        args.expected_rev = state.baseRev;
      }

      return transport.call('update_chain', args).then(function (res) {
        var chain = res.chain;
        var running = res.running || null;
        delete chain.running;
        state.draft = chain;
        state.baseRev = chain.rev;
        state.baseUpdatedAt = chain.updated_at;
        state.dirty = false;
        state.saving = false;
        state.conflict = null;
        state.external = null;
        if (res.validation) { state.validation = res.validation; }
        if (running) { state.running = running; }
        toast('已保存（rev ' + chain.rev + '）', 'ok');
        if (running) {
          toast('当前这次运行用的是启动时的版本，改动下次生效', 'warn');
        }
        emit(['draft', 'flags', 'validation']);
        refreshChains();
        return res;
      }).catch(function (e) {
        state.saving = false;
        emit(['flags']);
        if (e.code === 'conflict') {
          state.conflict = { message: e.message, rev: null, updated_at: null };
          emit(['flags']);
          transport.call('get_chain', { key: state.selectedId }).then(function (data) {
            if (!state.conflict) { return; }
            state.conflict.rev = data.rev;
            state.conflict.updated_at = data.updated_at;
            emit(['flags']);
          }).catch(function () { /* 拿不到就只显示原话 */ });
          return;
        }
        if (e.code === 'write_disabled') {
          state.readonly = true;
          emit(['flags']);
          toast('后端是只读模式（ipc.allow_write=false），编辑界面已切成只读', 'warn', true);
          return;
        }
        if (e.code === 'invalid_chain') {
          toast('链结构不合法，存不进去：' + e.message, 'fail', true);
          validate({ quiet: true });
          return;
        }
        if (e.code === 'save_failed') {
          toast('写不进磁盘（磁盘满 / 文件被占用）—— 链本身没问题', 'fail', true);
          return;
        }
        toast('保存失败：' + e.message, 'fail', true);
      });
    }

    function resolveConflict(how) {
      if (how === 'overwrite') {
        state.conflict = null;
        emit(['flags']);
        return save({ force: true });
      }
      return loadChain(state.selectedId);            // 重新载入 = 丢弃我的改动
    }

    function reloadDraft() {
      if (!state.selectedId) { return Promise.resolve(); }
      return loadChain(state.selectedId, { keepSelection: true });
    }

    function dismissExternal() {
      state.external = null;
      emit(['flags']);
    }

    /* ------------------------------------------------------------ 结构操作 */
    var structure = g.ArisStoreStructure.create({ state: state, emit: emit, patch: patch });
    var findTask = structure.findTask;
    var findNode = structure.findNode;
    /* ------------------------------------------------------------ 新建 / 删除整条链 */
    function createChain() {
      var skeleton = {
        schema: 1,
        id: '',                                       // 留空由后端生成
        name: '新任务链',
        kind: 'normal',
        enabled: true,
        preamble: '',
        schedule: { mode: 'manual', times: [], every_hours: 0, at: null },
        next_run: null,
        tasks: [{
          id: '',
          name: '任务 1',
          preamble: '',
          retry: 0,
          enabled: true,
          nodes: [{
            id: '', name: '节点 1', code: '', next: null, on_error: null,
            expose: false, on_fail: 'next', max_visits: 100, enabled: true
          }]
        }]
      };
      return transport.call('create_chain', { chain: skeleton }).then(function (res) {
        toast('已新建任务链', 'ok');
        return refreshChains().then(function () { return select(res.chain.id); });
      }).catch(function (e) {
        if (e.code === 'write_disabled') {
          state.readonly = true;
          emit(['flags']);
          toast('后端是只读模式，不能新建', 'warn', true);
        } else {
          toast('新建失败：' + e.message, 'fail', true);
        }
      });
    }

    function removeChain(id) {
      var target = id || state.selectedId;
      if (!target) { return Promise.resolve(); }
      return transport.call('delete_chain', { key: target }).then(function (res) {
        toast('已删除（进回收站）', 'ok');
        if (res.running) { toast('这次运行用的是内存快照，会照跑完', 'warn'); }
        state.selectedId = null;
        state.draft = null;
        state.selection = { type: 'chain' };
        emit(['draft', 'selection']);
        return refreshChains();
      }).catch(function (e) {
        if (e.code === 'delete_failed') {
          toast('送回收站失败，文件还在 —— 没有删掉任何东西', 'fail', true);
        } else if (e.code === 'write_disabled') {
          state.readonly = true;
          emit(['flags']);
          toast('后端是只读模式，不能删除', 'warn', true);
        } else {
          toast('删除失败：' + e.message, 'fail', true);
        }
      });
    }

    /* ------------------------------------------------------------ 运行 */

    var RUN_ERROR = {
      already_running: '这条链正在跑，先等它结束或点停止',
      too_many_running: '并发已满，等别的链跑完',
      node_not_exposed: '这个节点没暴露给控制台，不能从它开始跑',
      node_not_found: '找不到这个节点',
      node_task_mismatch: '这个节点不属于指定的任务',
      bad_start: '起始参数解析失败',
      chain_not_found: '这条链已经不在了'
    };

    function run(opts) {
      opts = opts || {};
      if (!state.selectedId) { return Promise.resolve(); }
      var args = { key: state.selectedId, trigger: 'ui' };
      if (opts.taskId) { args.task = opts.taskId; }
      if (opts.nodeId) { args.node = opts.nodeId; }

      return transport.call('run_chain', args).then(function (res) {
        state.running = {
          chain_id: res.chain_id, chain_name: res.chain_name,
          run_id: res.run_id, trigger: res.trigger, started: res.started
        };
        state.stopping = false;
        state.nodeStates = {};
        toast(opts.nodeId ? '已受理：从指定节点开始跑（只跑这个任务）' : '已受理运行', 'ok');
        emit(['flags', 'nodestates']);
        startPolling();
        return res;
      }).catch(function (e) {
        toast(RUN_ERROR[e.code] || ('运行失败：' + e.message), 'fail');
      });
    }

    function stop() {
      if (!state.selectedId) { return Promise.resolve(); }
      return transport.call('stop_chain', { key: state.selectedId }).then(function (res) {
        if (res.stopped) {
          state.stopping = true;                      // 停止是请求，不是立刻（doc/23 §6）
          toast('已请求停止，正在等节点响应', 'warn');
          emit(['flags']);
          startPolling();
        } else {
          toast('这条链没在跑', 'info');
        }
      }).catch(function (e) {
        toast('停止失败：' + e.message, 'fail');
      });
    }

    function startPolling() {
      if (pollTimer) { return; }
      pollTimer = setInterval(function () {
        if (!state.running) {
          clearInterval(pollTimer);
          pollTimer = null;
          refreshStatus();
          return;
        }
        transport.call('get_status', { key: state.running.chain_id }).then(function (st) {
          if (!st.running) {
            state.running = null;
            state.stopping = false;
            emit(['flags', 'chains']);
            refreshChains();
          } else {
            state.running = st.running;
            emit(['flags']);
          }
        }).catch(function () { /* 轮询失败不打扰，下次再说 */ });
      }, 1200);
    }

    /* ------------------------------------------------------------ 事件 */

    function onEvent(name, data) {
      if (name === 'log') {
        state.logs.push(data);
        if (state.logs.length > MAX_LOGS) { state.logs.splice(0, state.logs.length - MAX_LOGS); }
        emit(['logs']);
        return;
      }

      if (name === 'status') {
        state.progress[data.chain_id] = data;
        if (data.chain_id === state.selectedId && data.node_id) {
          state.nodeStates[data.node_id] = {
            state: data.state,
            ms: data.ms,
            detail: data.detail || '',
            ts: data.ts
          };
          emit(['nodestates']);
        }
        return;
      }

      if (name === 'run') {
        if (data.state === 'started') {
          state.chains = state.chains.map(function (c) {
            if (c.id !== data.chain_id) { return c; }
            return Object.assign({}, c, {
              running: {
                chain_id: data.chain_id, chain_name: data.chain_name,
                run_id: data.run_id, trigger: data.trigger, started: data.started
              }
            });
          });
          if (data.chain_id === state.selectedId) {
            state.running = {
              chain_id: data.chain_id, chain_name: data.chain_name,
              run_id: data.run_id, trigger: data.trigger, started: data.started
            };
            state.stopping = false;
            state.nodeStates = {};
          }
        } else {
          state.chains = state.chains.map(function (c) {
            return c.id === data.chain_id ? Object.assign({}, c, { running: null }) : c;
          });
          if (data.chain_id === state.selectedId) {
            state.running = null;
            state.stopping = false;
          }
          loadHistory();
        }
        emit(['chains', 'flags', 'nodestates']);
        refreshStatus();
        return;
      }

      if (name === 'chains_changed') {
        onChainsChanged(data);
        return;
      }

      if (name === 'notice') {
        toast(data.msg || '后端提示', data.level === 'error' ? 'fail' : (data.level === 'warn' ? 'warn' : 'info'));
      }
    }

    function onChainsChanged(ev) {
      refreshChains();
      var sel = state.selectedId;
      if (!sel) { return; }
      var mine = ev.chain_id === sel || (ev.changed || []).indexOf(sel) >= 0;
      if (!mine) { return; }

      if (ev.reason === 'delete') {
        if (!state.dirty) {
          state.selectedId = null;
          state.draft = null;
          state.selection = { type: 'chain' };
          emit(['draft', 'selection']);
        } else {
          state.external = { reason: 'delete', message: '这条链被别的客户端删掉了' };
          emit(['flags']);
        }
        return;
      }

      var revChanged = ev.rev !== undefined && ev.rev !== null &&
        Number(ev.rev) !== Number(state.baseRev);
      var rescanHit = ev.reason === 'rescan';

      if (!revChanged && !rescanHit) { return; }      // 自己刚存的那次，认 rev 就够了

      if (!state.dirty) {
        loadChain(sel, { keepSelection: true, silent: true });
      } else {
        state.external = {
          reason: ev.reason,
          rev: ev.rev,
          updated_at: ev.updated_at,
          message: rescanHit
            ? '链文件在外部被改了'
            : (ev.reason === 'save' ? '这条链自己跑完更新了时间' : '别的客户端改了这条链')
        };
        emit(['flags']);
      }
    }

    transport.onEvent(onEvent);

    /* ------------------------------------------------------------ 选择与过滤 */

    function setSelection(sel) {
      state.selection = sel || { type: 'chain' };
      emit(['selection']);
    }

    function setQuery(q) { state.query = q || ''; emit(['chains']); }
    function setKindFilter(kind) { state.kindFilter = kind || 'all'; emit(['chains']); }
    function setLogFilter(patchObj) {
      state.logFilter = Object.assign({}, state.logFilter, patchObj || {});
      emit(['logs']);
    }
    function setHistoryScope(scope) {
      state.historyScope = scope;
      loadHistory();
    }
    function clearLogs() {
      state.logs = [];
      emit(['logs']);
    }

    function visibleChains() {
      var q = (state.query || '').trim().toLowerCase();
      return state.chains.filter(function (c) {
        if (state.kindFilter === 'normal' && c.kind !== 'normal') { return false; }
        if (state.kindFilter === 'temp' && c.kind !== 'temp') { return false; }
        if (state.kindFilter === 'running' && !c.running) { return false; }
        if (q) {
          var hay = (String(c.name || '') + ' ' + String(c.id || '')).toLowerCase();
          if (hay.indexOf(q) < 0) { return false; }
        }
        return true;
      });
    }

    function selectedBrief() {
      return state.chains.filter(function (c) { return c.id === state.selectedId; })[0] || null;
    }

    function chainById(id) {
      return state.chains.filter(function (c) { return c.id === id; })[0] || null;
    }

    /** 深链：?chain=<id>&node=<nodeId>&task=<taskId>（托盘 / CLI / 文档里跳到某条链某个节点）。 */
    function openFromQuery(search) {
      var q = {};
      String(search || '').replace(/^\?/, '').split('&').forEach(function (kv) {
        if (!kv) { return; }
        var parts = kv.split('=');
        q[decodeURIComponent(parts[0])] = decodeURIComponent(parts.slice(1).join('=') || '');
      });
      if (!q.chain) { return Promise.resolve(); }
      return select(q.chain).then(function () {
        if (!state.draft) { return; }
        if (q.node) {
          var hit = findNode(state.draft, q.node);
          if (hit) { setSelection({ type: 'node', taskId: hit.task.id, nodeId: hit.node.id }); }
        } else if (q.task) {
          setSelection({ type: 'task', taskId: q.task });
        }
      });
    }

    return {
      state: state,
      subscribe: subscribe,
      openFromQuery: openFromQuery,
      connect: connect,
      refreshChains: refreshChains,
      refreshStatus: refreshStatus,
      select: select,
      deselect: deselect,
      loadChain: loadChain,
      reloadDraft: reloadDraft,
      dismissExternal: dismissExternal,
      tailLog: tailLog,
      loadHistory: loadHistory,
      patch: patch,
      validate: validate,
      save: save,
      resolveConflict: resolveConflict,
      addTask: structure.addTask,
      removeTask: structure.removeTask,
      addNode: structure.addNode,
      removeNode: structure.removeNode,
      moveNode: structure.moveNode,
      createChain: createChain,
      removeChain: removeChain,
      run: run,
      stop: stop,
      setSelection: setSelection,
      setQuery: setQuery,
      setKindFilter: setKindFilter,
      setLogFilter: setLogFilter,
      setHistoryScope: setHistoryScope,
      clearLogs: clearLogs,
      visibleChains: visibleChains,
      selectedBrief: selectedBrief,
      chainById: chainById,
      findTask: structure.findTask,
      findNode: structure.findNode,
      resolveSelection: structure.resolveSelection,
      toast: toast,
      dismissToast: dismissToast,
      call: function (cmd, args) { return transport.call(cmd, args); }
    };
  }

  g.ArisStore = { create: create };
}(window));
