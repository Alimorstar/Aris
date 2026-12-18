// Classic script: desktop uses only the Tauri relay. Preview never interprets source.
(() => {
  'use strict';
  const shell = window.__TAURI__;
  const demo =
    !shell?.core?.invoke &&
    !window.__TAURI_INTERNALS__ &&
    document.documentElement.dataset.runtime !== 'desktop' &&
    location.hostname !== 'tauri.localhost' &&
    location.protocol !== 'tauri:';
  const key = 'aris2.design.preview.v1',
    uid = () => crypto.randomUUID();
  const jobs = new Map(),
    stopping = new Set();
  let notify = () => {},
    subscribed = false,
    queued,
    polling,
    generation = 0;
  let incoming;
  const api = (window.ArisBackend = {
    demo,
    connected: false,
    readonly: false,
    chains: [],
    running: [],
    history: [],
    logs: [],
    async init(onChange) {
      notify = typeof onChange === 'function' ? onChange : () => {};
      if (!demo && !subscribed && shell?.event?.listen) {
        try {
          const off = await shell.event.listen('aris-event', ({ payload }) => receive(payload));
          try {
            await shell.event.listen('aris-connection', ({ payload }) => {
              if (payload.connected) {
                api.readonly = false;
                queueRefresh();
              } else offline();
            });
          } catch (error) {
            off();
            throw error;
          }
          subscribed = true;
        } catch {
          throw new Error('订阅桌面事件失败，请重新打开 ArisUI。');
        }
      }
      await api.refresh();
    },
    async refresh() {
      if (demo) return loadPreview();
      clearTimeout(queued);
      const version = ++generation;
      incoming = [];
      try {
        const [briefs, status, history, logs] = await Promise.all([
          request('list_chains'),
          request('get_status'),
          request('get_history', { limit: 200 }),
          request('tail_log', { n: 500 }),
        ]);
        const chains = [];
        // Each request opens a socket, so avoid unbounded concurrency.
        for (let i = 0; i < briefs.length; i += 6) {
          const batch = await Promise.all(
            briefs.slice(i, i + 6).map(async ({ id }) => {
              try {
                return full(await request('get_chain', { key: id }));
              } catch (e) {
                if (e.code !== 'chain_not_found') throw e;
              }
            }),
          );
          if (generation !== version) return;
          chains.push(...batch.filter(Boolean));
        }
        const running = await readRuns(status.running);
        if (generation !== version) return;
        const names = new Map([
          ...history.map((h) => [h.chain_id, h.chain_name]),
          ...chains.map((c) => [c.id, c.name]),
        ]);
        // A log event can arrive while the snapshot and full chains are in flight.
        const identity = (l) =>
          JSON.stringify([l.ts, l.run_id, l.chain_id, l.task_id, l.node_id, l.level, l.msg]);
        const counts = new Map();
        for (const l of logs) counts.set(identity(l), (counts.get(identity(l)) || 0) + 1);
        for (const l of incoming) {
          const k = identity(l);
          if (counts.get(k)) counts.set(k, counts.get(k) - 1);
          else logs.push(l);
        }
        incoming = null;
        Object.assign(api, {
          chains,
          running,
          connected: true,
          history: history
            .map((h) => ({
              id: h.chain_id,
              name: h.chain_name || names.get(h.chain_id) || h.chain_id,
              state: h.status,
              time: Math.round(h.started * 1000),
              duration: Math.max(0, h.finished - h.started),
              message: h.error || '',
            }))
            .sort((a, b) => b.time - a.time),
          logs: logs
            .sort((a, b) => a.ts - b.ts)
            .slice(-500)
            .map((l) => logRow(l, names.get(l.chain_id))),
        });
        monitor();
        notify();
      } catch (e) {
        if (generation === version) offline();
        throw e;
      }
    },
    async save(chain, isNew = false) {
      writable();
      if (!isNew && (!chain.id || !Number.isInteger(chain.rev)))
        throw new Error('缺少任务链编号或版本，请重新加载。');
      const draft = full(structuredClone(chain));
      const saved = demo
        ? savePreview(draft, isNew)
        : full(
            (
              await request(
                isNew ? 'create_chain' : 'update_chain',
                isNew ? { chain: draft } : { chain: draft, expected_rev: draft.rev },
              )
            ).chain,
          );
      const chains = api.chains.filter((c) => c.id !== saved.id);
      const index = api.chains.findIndex((c) => c.id === saved.id);
      chains.splice(index < 0 ? chains.length : index, 0, saved);
      commit({ chains });
      return saved;
    },
    async remove(chain) {
      writable();
      if (!chain.id) throw new Error('缺少任务链编号。');
      if (!demo) await request('delete_chain', { key: chain.id });
      else if (!api.chains.some((c) => c.id === chain.id)) throw new Error('任务链不存在。');
      commit({ chains: api.chains.filter((c) => c.id !== chain.id) });
    },
    async run(chain, task, node) {
      if (!chain.id || (task && !task.id) || (node && !node.id))
        throw new Error('请先保存任务链和运行起点。');
      if (demo) return simulate(chain.id, task, node);
      const args = { key: chain.id, trigger: 'gui' };
      if (task) args.task = task.id;
      if (node) args.node = node.id;
      const handle = await request('run_chain', args);
      commit({ running: [...api.running.filter((r) => r.id !== chain.id), runRow(handle)] });
    },
    async stop(chain) {
      const id = chain.id;
      if (demo) {
        const job = jobs.get(id);
        if (!job) throw new Error('演示任务已结束。');
        clearTimeout(job.timer);
        job.timer = setTimeout(() => job.finish('stopped'), 650);
      } else {
        const run = api.running.find((r) => r.id === id);
        if (!(await request('stop_chain', { key: id })).stopped) {
          queueRefresh();
          throw new Error('这条链已经不在运行。');
        }
        if (run) stopping.add(runKey(run));
      }
      commit({ running: api.running.map((r) => (r.id === id ? { ...r, stopping: true } : r)) });
    },
    async check(chain) {
      const { errors, warnings } = demo ? inspect(chain) : await request('validate_chain', { chain });
      return { errors, warnings };
    },
  });

  function writable() {
    if (api.readonly) throw new Error('后端已关闭写入，当前为只读模式。');
  }
  function full(chain) {
    delete chain.running;
    for (const task of chain.tasks || [])
      for (const n of task.nodes || []) {
        n.type ??= n.code?.trim() ? 'python' : 'empty';
      }
    return chain;
  }
  function commit(changes) {
    if (demo) persist({ ...api, ...changes });
    else {
      generation++;
      queueRefresh();
    }
    Object.assign(api, changes);
    notify();
  }
  async function request(cmd, args = {}) {
    if (!shell?.core?.invoke) throw new Error('桌面通信桥不可用，请使用 ArisUI 打开。');
    try {
      return await shell.core.invoke('aris_request', { cmd, args });
    } catch (e) {
      if (e?.code === 'write_disabled') {
        api.readonly = true;
        notify();
      }
      if (e?.code === 'offline') offline();
      throw Object.assign(new Error('后端请求失败：' + (e?.message || String(e))), { code: e?.code });
    }
  }
  function offline() {
    generation++;
    clearTimeout(polling);
    clearTimeout(queued);
    api.connected = false;
    notify();
  }
  function queueRefresh() {
    clearTimeout(queued);
    queued = setTimeout(() => api.refresh().catch(() => {}), 160);
  }
  const runKey = (r) => r.id + ':' + r.start;
  function runRow(h, p) {
    const r = {
      id: h.chain_id,
      name: h.chain_name || h.chain_id,
      start: Math.round(h.started * 1000),
      runId: h.run_id,
      taskId: p?.task_id || '',
      nodeId: p?.node_id || '',
      task: p?.task_name || '',
      node: p?.node_name || '',
    };
    return { ...r, stopping: stopping.has(runKey(r)) };
  }
  async function readRuns(handles) {
    return Promise.all(
      handles.map(async (h) => {
        try {
          const s = await request('get_status', { key: h.chain_id });
          return runRow(h, s.running?.run_id === h.run_id ? s.progress : null);
        } catch (e) {
          if (e.code === 'chain_not_found') return runRow(h); // Deleted during execution.
          throw e;
        }
      }),
    );
  }
  function monitor() {
    clearTimeout(polling);
    const runs = api.running.map(runKey);
    for (const k of stopping) if (!runs.includes(k)) stopping.delete(k);
    if (!runs.length) return;
    polling = setTimeout(
      async () => {
        const version = generation;
        try {
          const status = await request('get_status');
          const rows = await readRuns(status.running);
          if (generation !== version) return;
          if (rows.length !== runs.length || rows.some((r) => !runs.includes(runKey(r))))
            return queueRefresh();
          api.running = rows;
          monitor();
          notify();
        } catch {
          if (generation === version) offline();
        }
      },
      stopping.size ? 650 : 2500,
    );
  }
  function logRow(l, name) {
    const level = String(l.level).toLowerCase();
    return {
      time: Math.round(l.ts * 1000),
      name: name || l.chain_name || l.chain_id || '系统',
      message: l.msg || '',
      level: ['critical', 'error'].includes(level)
        ? 'error'
        : ['warning', 'warn'].includes(level)
          ? 'warn'
          : level === 'debug'
            ? 'debug'
            : 'info',
    };
  }
  let frame;
  function receive({ event, data }) {
    if (event === 'log') {
      if (incoming && incoming.push(data) > 500) incoming.shift();
      api.logs.push(logRow(data, api.chains.find((c) => c.id === data.chain_id)?.name));
      if (api.logs.length > 500) api.logs.shift();
    } else if (event === 'status') {
      api.running = api.running.map((r) =>
        r.id !== data.chain_id || (r.runId && data.run_id && r.runId !== data.run_id)
          ? r
          : {
              ...r,
              taskId: data.task_id || '',
              nodeId: data.node_id || '',
              task: data.task_name || '',
              node: data.node_name || '',
            },
      );
    } else {
      if (event === 'run' || event === 'chains_changed') queueRefresh();
      return;
    }
    frame ??= setTimeout(() => {
      frame = null;
      notify();
    }, 100);
  }

  // Preview schedules use local ISO seconds; UI timestamps are milliseconds.
  function iso(ms = Date.now()) {
    const d = new Date(ms);
    return new Date(ms - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
  }
  function nextTime(s, now = Date.now()) {
    if (s.mode === 'interval') return iso(now + s.every_hours * 3600000);
    if (s.mode === 'once') return Date.parse(s.at) > now ? s.at : null;
    if (s.mode !== 'daily') return null;
    return iso(
      Math.min(
        ...s.times.map((time) => {
          const [h, m] = time.split(':').map(Number),
            d = new Date(now);
          d.setHours(h, m, 0, 0);
          if (+d <= now) d.setDate(d.getDate() + 1);
          return +d;
        }),
      ),
    );
  }
  function seed() {
    const node = (name, code = '') => ({
      id: uid(),
      name,
      code,
      type: code ? 'python' : 'empty',
      next: null,
      on_error: null,
      enabled: true,
      expose: true,
      on_fail: 'next',
      max_visits: 100,
    });
    const task = (name, ...nodes) => ({ id: uid(), name, enabled: true, retry: 0, preamble: '', nodes });
    const chain = (name, time, tasks, enabled = true, kind = 'normal') => {
      const schedule = {
        mode: time ? 'daily' : 'manual',
        times: time ? [time] : [],
        every_hours: 0,
        at: null,
      };
      return {
        schema: 1,
        id: uid(),
        name,
        kind,
        enabled,
        tasks,
        schedule,
        next_run: enabled ? nextTime(schedule) : null,
        created_at: iso(Date.now() - 604800000),
        updated_at: iso(),
        rev: 1,
        preamble: '',
      };
    };
    const source = node(
      '探测数据源',
      'if not source_ready:\n    raise RuntimeError("数据源暂不可用")\nprint("数据源连接正常")',
    );
    const count = node('核对记录', 'print(f"已核对 {len(records)} 条记录")');
    const fallback = node('标记异常', 'print("数据源不可用，已标记为待复查")');
    const end = node('检查结束');
    source.next = count.id;
    source.on_error = fallback.id;
    count.next = fallback.next = end.id;
    const check = task('检查数据源', source, count, fallback, end);
    check.preamble = 'source_ready = True\nrecords = ["订单", "库存", "客户"]';
    const chains = [
      chain('每日备份', '03:00', [
        check,
        task('打包并上传', node('生成压缩包', 'print("打包完成")'), node('上传备份')),
      ]),
      chain('游戏日常', null, [
        task('启动脚本', node('准备环境'), node('进入日常', 'print("日常准备就绪")')),
      ]),
      chain(
        '每周归档',
        '04:30',
        [task('归并目录', node('扫描目录'), node('整理文件', 'print("整理归档清单")'), node('完成归档'))],
        false,
      ),
      chain(
        '临时巡检',
        null,
        [
          task('探测端口', node('读取配置'), node('检查连接', 'print("检查连接状态")')),
          task('写报告', node('汇总结果')),
        ],
        true,
        'temp',
      ),
    ];
    const history = [
      [0, 3, 0, 11, 'ok', '已备份 3 组数据'],
      [3, 21, 14, 8, 'fail', '连接超时，未生成巡检报告'],
      [1, 20, 2, 36, 'stopped', '用户停止了日常任务'],
      [0, 3, 0, 13, 'ok', '已生成并上传备份', 2],
    ]
      .map(([index, h, m, duration, state, message, days = 1]) => {
        const { id, name } = chains[index],
          d = new Date();
        d.setHours(h, m, 0, 0);
        d.setDate(d.getDate() - (index === 0 && +d + 13000 <= Date.now() ? days - 1 : days));
        return { id, name, state, time: +d, duration, message };
      })
      .sort((a, b) => b.time - a.time);
    const logs = history
      .flatMap((h) => [
        { time: h.time, level: 'info', name: h.name, message: '演示 · 任务链开始' },
        {
          time: h.time + h.duration * 1000,
          level: h.state === 'ok' ? 'info' : h.state === 'fail' ? 'error' : 'warn',
          name: h.name,
          message: '演示 · ' + h.message,
        },
      ])
      .sort((a, b) => a.time - b.time);
    return { chains, history, logs };
  }
  function persist({ chains, history, logs }) {
    try {
      localStorage.setItem(key, JSON.stringify({ chains, history, logs }));
    } catch {
      throw new Error('无法保存演示数据，请允许浏览器使用本地存储并检查剩余空间。');
    }
  }
  function loadPreview() {
    let state;
    try {
      const raw = localStorage.getItem(key);
      state = raw === null ? seed() : JSON.parse(raw);
      for (const c of state.chains) {
        if (c.enabled && c.next_run && Date.parse(c.next_run) <= Date.now())
          c.next_run = nextTime(c.schedule);
      }
    } catch {
      throw new Error('无法读取演示数据，请检查浏览器本地存储。');
    }
    persist(state);
    Object.assign(api, { chains: state.chains, history: state.history, logs: state.logs, connected: true });
    notify();
  }
  if (demo)
    window.addEventListener('storage', (event) => {
      if (event.key !== key || !event.newValue) return;
      const data = JSON.parse(event.newValue);
      Object.assign(api, { chains: data.chains, history: data.history, logs: data.logs });
      notify();
    });
  function inspect(c) {
    const errors = [],
      warnings = ['演示模式仅检查基本结构，不解析或执行 Python。'];
    const s = c.schedule || {},
      ids = new Set();
    if (!['manual', 'daily', 'interval', 'once'].includes(s.mode)) errors.push('计划类型无效');
    if (
      s.mode === 'daily' &&
      (!s.times?.length || !s.times.every((t) => /^([01]?[0-9]|2[0-3]):[0-5][0-9]$/.test(t)))
    )
      errors.push('每日计划需要有效的 HH:MM 时间');
    if (s.mode === 'interval' && !(Number.isFinite(s.every_hours) && s.every_hours > 0))
      errors.push('间隔小时数必须大于零');
    if (s.mode === 'once' && !Number.isFinite(Date.parse(s.at))) errors.push('请设置有效的单次运行时间');
    if (c.next_run && !Number.isFinite(Date.parse(c.next_run))) errors.push('下次运行时间无效');
    if (!c.tasks?.length) warnings.push('任务链还没有任务');
    for (const t of c.tasks || []) {
      if (t.retry < 0) errors.push('重试次数不能为负');
      const local = new Set(t.nodes.map((n) => n.id));
      for (const item of [t, ...t.nodes]) {
        if (!item.id || ids.has(item.id)) errors.push('任务或节点编号为空或重复：' + item.name);
        ids.add(item.id);
      }
      for (const n of t.nodes) {
        if (n.max_visits < 1) errors.push(n.name + ' 的最大访问次数必须大于零');
        for (const k of ['next', 'on_error'])
          if (n[k] && !local.has(n[k])) errors.push(n.name + ' 的跳转目标不在当前任务中');
      }
    }
    return { errors, warnings };
  }
  // Re-read the shared preview before committing a draft, not when editing it.
  function savePreview(c, isNew) {
    const stored = JSON.parse(localStorage.getItem(key) || 'null');
    if (stored) Object.assign(api, { chains: stored.chains, history: stored.history, logs: stored.logs });
    const previous = api.chains.find((row) => row.id === c.id);
    if (isNew && previous) throw new Error('任务链编号已存在。');
    if (!isNew && previous?.rev !== c.rev) throw new Error('任务链已更改或删除，请刷新后重试。');
    if (!c.id) c.id = uid();
    const { errors } = inspect(c);
    if (errors.length) throw new Error('结构错误：' + errors.join('；'));
    c.rev = (previous?.rev || 0) + 1;
    c.created_at = previous?.created_at || iso();
    c.updated_at = iso();
    if (
      !c.next_run ||
      !previous ||
      JSON.stringify(previous.schedule) !== JSON.stringify(c.schedule) ||
      previous.enabled !== c.enabled
    ) {
      c.next_run = c.enabled ? nextTime(c.schedule) : null;
    }
    return c;
  }

  // Success edges only, using the saved snapshot, never the code or preambles.
  function simulate(id, task, node) {
    const c = structuredClone(api.chains.find((row) => row.id === id));
    if (!c?.enabled) throw new Error('任务链不存在或已停用。');
    if (jobs.has(id)) throw new Error('这条链已在模拟运行。');
    const i = task
      ? c.tasks.findIndex((t) => t.id === task.id)
      : node
        ? c.tasks.findIndex((t) => t.nodes.some((n) => n.id === node.id))
        : 0;
    if (i < 0) throw new Error('找不到指定任务。');
    const tasks = c.tasks.slice(i, node ? i + 1 : undefined).filter((t) => t.enabled);
    let j = node ? tasks[0]?.nodes.findIndex((n) => n.id === node.id) : 0;
    if (node && !tasks[0]?.nodes[j]?.expose) throw new Error('节点不存在、任务已停用或节点未暴露给控制台。');
    const name = c.name,
      start = Date.now(),
      visits = new Map();
    const job = { finish };
    function record(message, level = 'info') {
      return [...api.logs, { time: Date.now(), name, level, message: '演示 · ' + message }].slice(-500);
    }
    function finish(state) {
      jobs.delete(id);
      const message = { ok: '模拟完成，未执行代码', stopped: '模拟已停止', abort: '达到模拟访问上限' }[state];
      const history = [
        { id, name, state, time: start, duration: (Date.now() - start) / 1000, message },
        ...api.history,
      ].slice(0, 200);
      commit({
        history,
        running: api.running.filter((r) => r.id !== id),
        logs: record(message, state === 'ok' ? 'info' : 'warn'),
      });
    }
    function step() {
      while (tasks.length) {
        const t = tasks[0],
          n = t.nodes[j];
        if (!n) {
          tasks.shift();
          j = 0;
          continue;
        }
        if (!n.enabled) {
          j++;
          continue;
        }
        const count = (visits.get(n.id) || 0) + 1;
        if (count > (n.max_visits || 100)) return finish('abort');
        visits.set(n.id, count);
        j = n.next ? t.nodes.findIndex((item) => item.id === n.next) : j + 1;
        const row = {
          id,
          name,
          start,
          taskId: t.id,
          nodeId: n.id,
          task: t.name,
          node: n.name,
          stopping: false,
        };
        commit({
          running: [...api.running.filter((r) => r.id !== id), row],
          logs: record('模拟经过 ' + t.name + ' / ' + n.name + '（不执行代码）'),
        });
        job.timer = setTimeout(step, 1900);
        return;
      }
      finish('ok');
    }
    jobs.set(id, job);
    try {
      step();
    } catch (error) {
      jobs.delete(id);
      throw error;
    }
  }
})();
