/* ============================================================================
   演示后端：只在「没有连上真实后端」时顶替 aris2/core/runtime.py 的角色。
   目的：让界面在没有后端的情况下也能完整走一遍
   查链 → 改链 → 校验 → 存盘 → 冲突 → 运行 → 停止 → 日志 / 历史。
   连上真实后端后本文件不参与任何逻辑（见 transport.js 的探测顺序）。
   ========================================================================= */

import { seedChains, nodePlans, seedLogs, seedHistory } from './mock-data.js';
import { clone, nowSec, hhmm } from './util.js';

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

const err = (code, message) => Object.assign(new Error(message), { code, message });

const iso = (d = new Date()) => {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

const uid = () =>
  'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });

const BAD_ID = /[\x00-\x1f/\\:*?"<>|]/;

export class MockBackend {
  constructor() {
    this.chains = new Map();
    this.runs = new Map();
    this.logs = [];
    this.history = [];
    this.allowWrite = true;
    this.startedAt = Date.now() / 1000 - 3 * 3600 - 720;
    this._seq = 0;
    this._listeners = new Set();

    seedChains.forEach((c) => this.chains.set(c.id, clone(c)));
    const t = nowSec();
    seedLogs.forEach((l, i) => {
      this.logs.push({ ...l, ts: t - (seedLogs.length - i) * 8, seq: this._seq++ });
    });
    seedHistory.forEach((h, i) => {
      const finished = t - (i + 1) * 5400;
      this.history.push({
        ...h,
        started: finished - 42 - i * 7,
        finished,
        finished_iso: iso(new Date(finished * 1000)),
      });
    });
    this._sweepNextRun();
  }

  /* ------------------------------------------------------------ 事件总线 */
  on(evt, cb) {
    const wrapped = { evt, cb };
    this._listeners.add(wrapped);
    return () => this._listeners.delete(wrapped);
  }

  emit(evt, data = {}) {
    this._listeners.forEach(({ evt: name, cb }) => {
      if (name === evt || name === '*') {
        try { cb(data); } catch (e) { console.error('[mock] listener failed', e); }
      }
    });
  }

  log(level, msg, extra = {}) {
    const rec = {
      ts: nowSec(),
      level,
      msg,
      chain_id: extra.chain_id || '',
      task_id: extra.task_id || '',
      node_id: extra.node_id || '',
      run_id: extra.run_id || '',
      seq: this._seq++,
    };
    this.logs.push(rec);
    if (this.logs.length > 5000) this.logs.splice(0, this.logs.length - 5000);
    this.emit('log', rec);
  }

  /* ------------------------------------------------------------ 入口 */
  async request(cmd, args = {}) {
    await delay(60 + Math.random() * 90);
    const a = args || {};
    const WRITE = ['create_chain', 'update_chain', 'delete_chain'];
    if (WRITE.includes(cmd) && !this.allowWrite) {
      throw err('write_disabled', `后端配置 ipc.allow_write=false（只读模式），不接受命令 ${cmd}`);
    }
    switch (cmd) {
      case 'ping': return this._ping();
      case 'list_chains': return this._listChains(a.kind);
      case 'get_chain': return this._getChain(a.key);
      case 'run_chain': return this._runChain(a);
      case 'stop_chain': return this._stopChain(a.key);
      case 'get_status': return this._status(a.key);
      case 'tail_log': return this._tailLog(a);
      case 'get_history': return this._historyCmd(a);
      case 'reload': return this._reload();
      case 'validate_chain': return this.validate(a.chain);
      case 'check_code': return this.checkCode(a.code, a.kind, a.label);
      case 'create_chain': return this._create(a.chain);
      case 'update_chain': return this._update(a);
      case 'delete_chain': return this._delete(a.key);
      case 'shutdown': throw err('bad_args', '前端不会发送 shutdown');
      default: throw err('unknown_command', `未知命令 ${cmd}`);
    }
  }

  _ping() {
    return { app: 'Aris', version: '2.0.0-demo', proto: 1, schema: 1, pid: 0 };
  }

  _brief(c) {
    return {
      id: c.id,
      name: c.name,
      kind: c.kind,
      enabled: c.enabled,
      next_run: c.next_run,
      schedule: clone(c.schedule),
      task_count: c.tasks.length,
      node_count: c.tasks.reduce((n, t) => n + t.nodes.length, 0),
      updated_at: c.updated_at,
      running: this.runs.has(c.id),
    };
  }

  _listChains(kind) {
    const out = [...this.chains.values()]
      .filter((c) => !kind || c.kind === kind)
      .map((c) => this._brief(c));
    out.sort((x, y) => (x.kind !== 'normal') - (y.kind !== 'normal') || x.name.localeCompare(y.name, 'zh'));
    return out;
  }

  _find(key) {
    if (!key) throw err('bad_args', '缺少参数 key');
    if (this.chains.has(key)) return this.chains.get(key);
    const hits = [...this.chains.values()].filter((c) => c.name === key);
    if (hits.length === 1) return hits[0];
    if (hits.length > 1) throw err('ambiguous_chain', `叫「${key}」的链有 ${hits.length} 条，请用 id`);
    throw err('chain_not_found', `找不到任务链「${key}」`);
  }

  _handleOf(chainId) {
    const run = this.runs.get(chainId);
    if (!run) return null;
    return {
      chain_id: run.chain_id,
      chain_name: run.chain_name,
      run_id: run.run_id,
      trigger: run.trigger,
      started: run.started,
    };
  }

  _getChain(key) {
    const chain = this._find(key);
    const data = clone(chain);
    data.running = this._handleOf(chain.id);
    return data;
  }

  /* ------------------------------------------------------------ 校验（演示版的「后端唯一一份」） */
  validate(chain) {
    const errors = [];
    const warnings = [];
    const push = (where, message) => errors.push({ where, message });
    const warn = (where, message) => warnings.push({ where, message });

    if (!chain || typeof chain !== 'object') {
      return { ok: false, errors: [{ where: '链', message: '链应该是对象' }], warnings };
    }
    const id = String(chain.id || '');
    if (id) {
      if (BAD_ID.test(id)) push('链 id', '含有不能用的字符（/ \\ : * ? " < > | 或控制字符）');
      if (id.includes('..')) push('链 id', '含有 ..，会逃出任务链目录');
      if (id.length > 128) push('链 id', '太长（上限 128 字符）');
      if (id !== id.trim() || id.endsWith('.')) push('链 id', '首尾有空白或以点结尾');
    }
    if (!String(chain.name || '').trim()) warn('链', '链名是空的，列表里会显示 id');
    const ids = new Set();
    (chain.tasks || []).forEach((task, ti) => {
      const tw = `任务 ${ti + 1}「${task.name || task.id || '未命名'}」`;
      if (!task.id) push(tw, '任务 id 为空，后端会补一个 UUID');
      else if (ids.has(task.id)) push(tw, `任务 id 重复：${task.id}`);
      ids.add(task.id);
      const local = new Set();
      const names = new Map();
      const nodes = task.nodes || [];
      nodes.forEach((n, ni) => {
        const nw = `${tw}的节点 ${ni + 1}「${n.name || n.id || '未命名'}」`;
        if (!n.id) push(nw, '节点 id 为空，后端会补一个 UUID');
        if (local.has(n.id)) push(nw, `节点 id 重复：${n.id}`);
        local.add(n.id);
        if (!['next', 'task'].includes(n.on_fail)) push(nw, `on_fail 只能是 next / task，实际是 ${n.on_fail}`);
        if (Number(n.max_visits) < 1) push(nw, `max_visits 必须 ≥ 1，实际是 ${n.max_visits}`);
        if (!String(n.code || '').trim()) warn(nw, '空节点，运行时直接算成功（多半是占位）');
        else if (!n.name) warn(nw, '没写节点名，日志里只能看到 id');
        const nm = String(n.name || '');
        if (nm) names.set(nm, (names.get(nm) || 0) + 1);
      });
      names.forEach((count, nm) => {
        if (count > 1) warn(tw, `节点名「${nm}」有 ${count} 个，日志里会分不清`);
      });
      nodes.forEach((n, ni) => {
        const nw = `${tw}的节点 ${ni + 1}「${n.name || n.id}」`;
        ['next', 'on_error'].forEach((k) => {
          const target = n[k];
          if (!target) return;
          const hit = nodes.find((x) => x.id === target);
          if (!hit) push(nw, `${k} 指向不存在的节点：${target}`);
          else if (hit.enabled === false) warn(nw, `${k} 指向已停用的节点「${hit.name || hit.id}」，运行时会跳过它`);
        });
      });
    });
    const s = chain.schedule || { mode: 'manual' };
    if (!['manual', 'daily', 'interval', 'once'].includes(s.mode)) push('schedule', `mode 只能是 manual / daily / interval / once，实际是 ${s.mode}`);
    if (s.mode === 'daily') {
      (s.times || []).forEach((t) => {
        if (!/^([01]?\d|2[0-3]):[0-5]\d$/.test(t)) push('schedule', `times 里的 ${t} 不是 HH:MM`);
      });
      if (!(s.times || []).length) push('schedule', 'daily 模式至少要有一个时间点');
    }
    if (s.mode === 'interval' && !(Number(s.every_hours) > 0)) push('schedule', 'interval 模式的 every_hours 必须大于 0');
    if (s.mode === 'once' && !s.at) push('schedule', 'once 模式必须给 at');
    if (s.mode === 'manual' && chain.next_run) warn('schedule', 'manual 模式却排了 next_run，到点不会触发（但会显示）');
    return { ok: errors.length === 0, errors, warnings };
  }

  checkCode(code, kind = 'node', label = '') {
    const src = String(code || '');
    if (!src.trim()) return { ok: true, error: '' };
    const pairs = { '(': ')', '[': ']', '{': '}' };
    const stack = [];
    let quote = null;
    let line = 1;
    for (let i = 0; i < src.length; i += 1) {
      const ch = src[i];
      if (ch === '\n') line += 1;
      if (quote) {
        if (ch === '\\') { i += 1; continue; }
        if (ch === quote) quote = null;
        continue;
      }
      if (ch === '#') { while (i < src.length && src[i] !== '\n') i += 1; line += 1; continue; }
      if (ch === '"' || ch === "'") {
        if (src[i + 1] === ch && src[i + 2] === ch) { i += 2; continue; }
        quote = ch;
        continue;
      }
      if (pairs[ch]) stack.push({ ch, line });
      else if (ch === ')' || ch === ']' || ch === '}') {
        const top = stack.pop();
        if (!top || pairs[top.ch] !== ch) {
          return { ok: false, error: `SyntaxError: 第 ${line} 行的 ${ch} 没有匹配的左括号（${label || kind}）` };
        }
      }
    }
    if (quote) return { ok: false, error: `SyntaxError: 字符串引号 ${quote} 没有闭合（${label || kind}）` };
    if (stack.length) {
      const last = stack[stack.length - 1];
      return { ok: false, error: `SyntaxError: 第 ${last.line} 行的 ${last.ch} 没有闭合（${label || kind}）` };
    }
    return { ok: true, error: '' };
  }

  /* ------------------------------------------------------------ 写命令 */
  _create(chain) {
    const draft = clone(chain || {});
    if (!draft.id) {
      const slug = String(draft.name || 'chain')
        .trim()
        .replace(/[^\w\u4e00-\u9fa5-]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 32) || 'chain';
      draft.id = `${slug}-${Math.random().toString(36).slice(2, 6)}`;
    }
    if (this.chains.has(draft.id)) throw err('chain_exists', `链 id「${draft.id}」已经存在`);
    draft.schema = 1;
    draft.kind = draft.kind === 'temp' ? 'temp' : 'normal';
    draft.tasks = (draft.tasks || []).map((t) => ({ ...t, id: t.id || uid(), nodes: (t.nodes || []).map((n) => ({ ...n, id: n.id || uid() })) }));
    draft.created_at = iso();
    draft.updated_at = draft.created_at;
    draft.rev = 1;
    const validation = this.validate(draft);
    if (!validation.ok) throw err('invalid_chain', validation.errors[0].message);
    this.chains.set(draft.id, draft);
    this._sweepNextRun();
    this.log('info', `新建链「${draft.name}」`, { chain_id: draft.id });
    this.emit('chains_changed', { reason: 'create', chain_id: draft.id, rev: draft.rev, updated_at: draft.updated_at, ts: nowSec() });
    return { chain: clone(draft), validation, running: null };
  }

  _update({ chain, expected_rev, expected_updated_at } = {}) {
    if (!chain || typeof chain !== 'object') throw err('bad_args', '缺少参数 chain');
    const draft = clone(chain);
    if (!draft.id) throw err('bad_args', 'update_chain 必须给链 id');
    const disk = this.chains.get(draft.id);
    if (!disk) throw err('chain_not_found', `找不到任务链「${draft.id}」`);
    if (expected_rev != null && Number(expected_rev) !== Number(disk.rev)) {
      throw err('conflict', `磁盘上的版本已经变了（disk rev=${disk.rev}，你手上是 ${expected_rev}）`);
    }
    if (expected_updated_at != null && String(expected_updated_at) !== String(disk.updated_at)) {
      throw err('conflict', '磁盘上的 updated_at 和预期不一致（别人先改了）');
    }
    const validation = this.validate(draft);
    if (!validation.ok) throw err('invalid_chain', validation.errors[0].message);
    draft.tasks = (draft.tasks || []).map((t) => ({ ...t, id: t.id || uid(), nodes: (t.nodes || []).map((n) => ({ ...n, id: n.id || uid() })) }));
    delete draft.running;
    draft.rev = Number(disk.rev) + 1;
    draft.created_at = disk.created_at;
    draft.updated_at = iso();
    draft.schema = 1;
    this.chains.set(draft.id, draft);
    this._sweepNextRun();
    this.log('info', `保存链「${draft.name}」 rev=${draft.rev}`, { chain_id: draft.id });
    this.emit('chains_changed', { reason: 'update', chain_id: draft.id, rev: draft.rev, updated_at: draft.updated_at, ts: nowSec() });
    return { chain: clone(draft), validation, running: this._handleOf(draft.id) };
  }

  _delete(key) {
    const chain = this._find(key);
    const running = this._handleOf(chain.id);
    this.chains.delete(chain.id);
    this.log('warn', `删除链「${chain.name}」（已送回收站）`, { chain_id: chain.id });
    this.emit('chains_changed', { reason: 'delete', chain_id: chain.id, ts: nowSec() });
    return { deleted: true, chain_id: chain.id, running };
  }

  /* ------------------------------------------------------------ 运行 */
  _runChain({ key, task, node, trigger = 'demo' } = {}) {
    const chain = this._find(key);
    if (this.runs.has(chain.id)) throw err('already_running', `链「${chain.name}」正在跑`);
    if (this.runs.size >= 2) throw err('too_many_running', '并发上限 2，先等一条跑完');
    const validation = this.validate(chain);
    if (!validation.ok) throw err('invalid_chain', validation.errors[0].message);
    const runId = 'r-' + Math.floor(1000 + Math.random() * 9000);
    const run = {
      chain_id: chain.id,
      chain_name: chain.name,
      run_id: runId,
      trigger,
      started: nowSec(),
      stop: false,
      snapshot: clone(chain),
      progress: null,
    };
    this.runs.set(chain.id, run);
    this.emit('run', { chain_id: chain.id, chain_name: chain.name, run_id: runId, trigger, started: run.started, state: 'started' });
    this.log('info', `开始运行（${trigger}）`, { chain_id: chain.id, run_id: runId });
    this._execute(run, task, node);
    return { chain_id: chain.id, chain_name: chain.name, run_id: runId, trigger, started: run.started };
  }

  async _execute(run, startTask, startNode) {
    const chain = run.snapshot;
    const tasks = chain.tasks.filter((t) => t.enabled !== false);
    let startedTask = !startTask;
    let chainStatus = 'ok';
    let errorMsg = '';

    for (const task of tasks) {
      if (run.stop) { chainStatus = 'stopped'; break; }
      if (!startedTask && task.id !== startTask && task.name !== startTask) continue;
      startedTask = true;

      let idx = 0;
      if (startNode) {
        const at = task.nodes.findIndex((n) => n.id === startNode || n.name === startNode);
        if (at >= 0) idx = at;
      }
      const visits = new Map();
      let taskFailed = false;

      while (idx >= 0 && idx < task.nodes.length) {
        if (run.stop) { chainStatus = 'stopped'; errorMsg = '用户请求停止'; break; }
        const node = task.nodes[idx];
        if (node.enabled === false) {
          this._status(run, task, node, 'skipped', '节点已停用，跳过');
          idx += 1;
          continue;
        }
        const count = (visits.get(node.id) || 0) + 1;
        visits.set(node.id, count);
        if (count > Number(node.max_visits || 100)) {
          this._status(run, task, node, 'fail', `超过 max_visits=${node.max_visits}，判定死循环`);
          taskFailed = true;
          break;
        }

        const plan = nodePlans[node.id] || { ms: 700, outcome: 'ok', note: '' };
        run.progress = { chain_id: chain.id, task_id: task.id, node_id: node.id, task_name: task.name, node_name: node.name };
        this._status(run, task, node, 'running', `第 ${count} 次进入`);
        await delay(plan.ms);
        if (run.stop) {
          this._status(run, task, node, 'stopped', '被停止打断');
          chainStatus = 'stopped';
          errorMsg = '用户请求停止';
          break;
        }
        this.log(plan.outcome === 'fail' ? 'warn' : 'info',
          `${task.name} / ${node.name}${plan.note ? '：' + plan.note : ''}`,
          { chain_id: chain.id, task_id: task.id, node_id: node.id, run_id: run.run_id });
        this._status(run, task, node, plan.outcome, plan.note || '');

        if (plan.outcome === 'ok') {
          const nextIdx = node.next ? task.nodes.findIndex((n) => n.id === node.next) : idx + 1;
          idx = nextIdx;
        } else {
          if (node.on_error) {
            idx = task.nodes.findIndex((n) => n.id === node.on_error);
            this.log('info', `按 on_error 跳到「${(task.nodes[idx] || {}).name || node.on_error}」`,
              { chain_id: chain.id, task_id: task.id, node_id: node.id, run_id: run.run_id });
          } else if (node.on_fail === 'task') {
            taskFailed = true;
            chainStatus = 'abort';
            errorMsg = `节点「${node.name}」失败且 on_fail=task`;
            break;
          } else {
            idx += 1;
          }
        }
      }

      if (taskFailed && chainStatus !== 'stopped') { chainStatus = chainStatus === 'ok' ? 'fail' : chainStatus; }
      if (chainStatus === 'stopped' || taskFailed) break;
    }

    await delay(200);
    this.runs.delete(chain.id);
    const finished = nowSec();
    const record = {
      run_id: run.run_id,
      chain_id: chain.id,
      chain_name: chain.name,
      trigger: run.trigger,
      status: chainStatus,
      error: errorMsg,
      started: run.started,
      finished,
      requested_next_run: null,
      next_run_touched: false,
      self_delete: false,
      tasks: [],
      finished_iso: iso(new Date(finished * 1000)),
    };
    this.history.unshift(record);
    if (this.history.length > 200) this.history.pop();
    this.log(chainStatus === 'ok' ? 'info' : 'error',
      `运行结束：${chainStatus}${errorMsg ? ' · ' + errorMsg : ''}`,
      { chain_id: chain.id, run_id: run.run_id });
    this.emit('run', { chain_id: chain.id, chain_name: chain.name, run_id: run.run_id, trigger: run.trigger, started: run.started, state: 'finished', status: chainStatus });
    this.emit('chains_changed', { reason: 'save', chain_id: chain.id, rev: chain.rev + 1, ts: nowSec() });
    this._sweepNextRun();
    if (chain.kind === 'temp' && chainStatus === 'ok') {
      this.chains.delete(chain.id);
      this.log('info', '临时链运行成功，已自动清理', { chain_id: chain.id });
      this.emit('chains_changed', { reason: 'delete', chain_id: chain.id, ts: nowSec() });
    }
  }

  _status(run, task, node, state, detail) {
    this.emit('status', {
      ts: nowSec(),
      run_id: run.run_id,
      chain_id: run.chain_id,
      chain_name: run.chain_name,
      task_id: task.id,
      task_name: task.name,
      node_id: node.id,
      node_name: node.name,
      state,
      detail,
    });
    if (state !== 'running' && state !== 'skipped') {
      this.emit('chains_changed', { reason: 'save', chain_id: run.chain_id, ts: nowSec() });
    }
  }

  _stopChain(key) {
    const chain = this._find(key);
    const run = this.runs.get(chain.id);
    if (!run) return { stopped: false };
    run.stop = true;
    this.log('warn', '收到停止请求：当前节点响应后停止', { chain_id: chain.id, run_id: run.run_id });
    return { stopped: true };
  }

  /* ------------------------------------------------------------ 查询 */
  _statusOf(key) {
    if (!key) {
      const running = [...this.runs.values()].map((r) => this._handleOf(r.chain_id));
      return {
        running,
        running_count: running.length,
        max_parallel: 2,
        chain_count: this.chains.size,
        temp_chain_count: [...this.chains.values()].filter((c) => c.kind === 'temp').length,
        uptime: nowSec() - this.startedAt,
      };
    }
    const chain = this._find(key);
    const run = this.runs.get(chain.id);
    return {
      chain: this._brief(chain),
      running: run ? { ...this._handleOf(chain.id), progress: run.progress } : null,
      progress: run ? run.progress : null,
    };
  }

  _tailLog({ n = 200, chain, task, node, level } = {}) {
    let list = this.logs;
    if (chain) {
      const id = this._find(chain).id;
      list = list.filter((l) => l.chain_id === id);
    }
    if (task) list = list.filter((l) => l.task_id === task);
    if (node) list = list.filter((l) => l.node_id === node);
    if (level) list = list.filter((l) => l.level === level);
    return list.slice(Math.max(0, list.length - n)).map(({ seq, ...rest }) => rest);
  }

  _historyCmd({ key, limit = 50 } = {}) {
    let items = this.history;
    if (key) {
      const id = this._find(key).id;
      items = items.filter((r) => r.chain_id === id);
    }
    return clone(items.slice(0, Math.max(0, limit)));
  }

  _reload() {
    this.emit('notice', { ts: nowSec(), level: 'info', msg: '演示后端：已重扫任务链目录（1 条内容变化）' });
    return { reloaded: 1, chain_count: this.chains.size };
  }

  /* 让演示里的下次运行时间永远是「未来」，避免看起来像已经过期 */
  _sweepNextRun() {
    const now = new Date();
    this.chains.forEach((chain) => {
      const s = chain.schedule || {};
      if (s.mode === 'daily' && (s.times || []).length) {
        const cands = [];
        s.times.forEach((t) => {
          const [h, m] = t.split(':').map(Number);
          [0, 1].forEach((dayOffset) => {
            const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + dayOffset, h, m, 0, 0);
            if (d > now) cands.push(d);
          });
        });
        cands.sort((a, b) => a - b);
        chain.next_run = cands.length ? iso(cands[0]) : null;
      } else if (s.mode === 'interval' && Number(s.every_hours) > 0) {
        const d = new Date(now.getTime() + Math.max(1, Number(s.every_hours) * 60 - 35) * 60000);
        chain.next_run = iso(new Date(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes()));
      } else if (s.mode === 'once') {
        const at = s.at ? new Date(s.at) : null;
        if (!at || at <= now) {
          const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 8, 0, 0, 0);
          s.at = iso(d);
        }
        chain.next_run = s.at;
      } else if (s.mode === 'manual') {
        chain.next_run = null;
      }
    });
  }
}
