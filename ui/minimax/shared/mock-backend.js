/* Aris UI · 模拟后端（仅演示用）
 *
 * 目的：没有后端 / 没装 Tauri 时，前端也能完整跑一遍「看链 → 改链 → 校验 → 存 →
 * 触发 → 看日志 → 看历史」。它**照 doc/19 的命令与事件形状**实现，所以前端代码
 * 是按真协议写的，接上真后端只换 transport。
 *
 * 明确的边界：
 *   - 校验在 mock-inspect.js，**只是为了让演示能跑**，不是权威；
 *   - 节点执行是「假装跑」：按声明顺序推进、发 status / log 事件，不真的执行 Python；
 *   - 数据在内存里，刷新页面即还原。
 *
 * 拆成四个文件：mock-util（小工具）/ mock-data（示例链）/ mock-inspect（校验）/ 本文件（引擎）。
 */
(function (g) {
  'use strict';

  var U = g.ArisMockUtil;
  var clone = U.clone;
  var iso = U.iso;
  var fail = U.fail;
  var inspect = g.ArisMockInspect.inspect;
  var checkCode = g.ArisMockInspect.checkCode;
  var seedChains = g.ArisMockData.seedChains;

  /* ------------------------------------------------------------------ 后端本体 */

  function create(opt) {
    opt = opt || {};
    var speed = opt.speed || 1;
    var readonly = !!opt.readonly;
    var chains = seedChains();
    var runs = {};
    var stopFlags = {};
    var history = [];
    var logs = [];
    var subs = [];
    var startedAt = Date.now() / 1000;
    var maxParallel = 2;
    var seq = 0;

    function emit(name, data) {
      subs.slice().forEach(function (cb) {
        try { cb(name, data); } catch (e) { /* 订阅者自己炸了不影响后端 */ }
      });
    }

    function pushLog(level, msg, ctx) {
      ctx = ctx || {};
      var rec = {
        ts: Date.now() / 1000,
        level: level,
        msg: String(msg),
        chain_id: ctx.chain_id || null,
        task_id: ctx.task_id || null,
        node_id: ctx.node_id || null,
        run_id: ctx.run_id || null
      };
      logs.push(rec);
      if (logs.length > 5000) { logs.splice(0, logs.length - 5000); }
      emit('log', rec);
      return rec;
    }

    function brief(chain) {
      return {
        id: chain.id,
        name: chain.name,
        kind: chain.kind || 'normal',
        enabled: chain.enabled !== false,
        next_run: chain.next_run || null,
        schedule: clone(chain.schedule || { mode: 'manual', times: [], every_hours: 0, at: null }),
        task_count: (chain.tasks || []).length,
        node_count: (chain.tasks || []).reduce(function (a, t) { return a + (t.nodes || []).length; }, 0),
        updated_at: chain.updated_at || '',
        running: runs[chain.id] ? clone(runs[chain.id]) : null
      };
    }

    function findChain(key) {
      if (!key) { throw fail('bad_args', '缺少参数 key'); }
      var hit = chains.filter(function (c) { return c.id === key; });
      if (!hit.length) {
        hit = chains.filter(function (c) { return c.name === key; });
      }
      if (!hit.length) { throw fail('chain_not_found', '找不到任务链：' + key); }
      if (hit.length > 1) { throw fail('ambiguous_chain', '名字匹配到多条，请用 id：' + key); }
      return hit[0];
    }

    function fillIds(chain) {
      function uid(prefix) { return prefix + '-' + Math.random().toString(36).slice(2, 10); }
      (chain.tasks || []).forEach(function (task) {
        if (!task.id) { task.id = uid('t'); }
        (task.nodes || []).forEach(function (node) {
          if (!node.id) { node.id = uid('n'); }
        });
      });
      return chain;
    }

    function indexOfNode(task, nodeId) {
      var nodes = task.nodes || [];
      for (var i = 0; i < nodes.length; i++) { if (nodes[i].id === nodeId) { return i; } }
      return -1;
    }

    function nextEnabledFrom(task, from) {
      var nodes = task.nodes || [];
      for (var i = from; i < nodes.length; i++) { if (nodes[i].enabled !== false) { return i; } }
      return -1;
    }

    /* doc/15 §4：指定节点 = 控制台运行，**只跑这一个任务**，不继续后面的任务；
     * 只指定任务 = 从那个任务开始往后跑。 */
    function planTasks(chain, taskKey, nodeKey) {
      var tasks = (chain.tasks || []).filter(function (t) { return t.enabled !== false; });
      if (!taskKey && !nodeKey) {
        return tasks.map(function (t) { return { task: t, startNode: null }; });
      }
      var startIndex = 0;
      if (taskKey) {
        startIndex = -1;
        tasks.forEach(function (t, i) {
          if (t.id === taskKey || t.name === taskKey) { startIndex = i; }
        });
        if (startIndex < 0) { throw fail('bad_start', '任务不存在或已禁用：' + taskKey); }
      }
      if (nodeKey) {
        var pool = taskKey ? [tasks[startIndex]] : tasks;
        var hits = [];
        pool.forEach(function (t) {
          (t.nodes || []).forEach(function (n) {
            if (n.id === nodeKey || n.name === nodeKey) { hits.push({ task: t, node: n }); }
          });
        });
        if (!hits.length) {
          throw fail(taskKey ? 'node_task_mismatch' : 'node_not_found', '找不到节点：' + nodeKey);
        }
        if (hits[0].node.expose !== true) {
          throw fail('node_not_exposed', '节点「' + (hits[0].node.name || nodeKey) + '」没暴露给控制台，不能从它开始跑');
        }
        return [{ task: hits[0].task, startNode: hits[0].node.id }];
      }
      return tasks.slice(startIndex).map(function (t) { return { task: t, startNode: null }; });
    }

    function computeNextRun(chain) {
      var sched = chain.schedule || { mode: 'manual' };
      var now = Date.now() / 1000;
      if (sched.mode === 'daily' && (sched.times || []).length) {
        var best = null;
        (sched.times || []).forEach(function (t) {
          var parts = String(t).split(':');
          var d = new Date();
          d.setHours(parseInt(parts[0], 10), parseInt(parts[1], 10), 0, 0);
          if (d.getTime() / 1000 <= now) { d = new Date(d.getTime() + 86400000); }
          if (best === null || d.getTime() < best) { best = d.getTime(); }
        });
        return best ? iso(best / 1000) : null;
      }
      if (sched.mode === 'interval' && sched.every_hours > 0) {
        return iso(now + sched.every_hours * 3600);
      }
      return null;                                   // manual / once 跑完不再排
    }

    function touch(chain) {
      chain.rev = (chain.rev || 0) + 1;
      chain.updated_at = iso();
      return chain;
    }

    function emitChanged(reason, chain, extra) {
      var data = { reason: reason, chain_id: chain ? chain.id : null, ts: Date.now() / 1000 };
      if (chain && reason !== 'delete' && reason !== 'rescan') {
        data.rev = chain.rev;
        data.updated_at = chain.updated_at;
      }
      if (extra) { Object.keys(extra).forEach(function (k) { data[k] = extra[k]; }); }
      emit('chains_changed', data);
    }

    /* ---------------------------------------------------------- 运行模拟 */

    function wait(ms) {
      return new Promise(function (resolve) { setTimeout(resolve, ms / speed); });
    }

    function decide(node) {
      var code = node.code || '';
      if (/abort\(/.test(code) && Math.random() < 0.12) { return 'abort'; }
      if (/fail\(/.test(code) && Math.random() < 0.3) { return 'fail'; }
      return 'ok';
    }

    function parseReport(code) {
      var m = /report\(\s*["']([^"']+)["']/.exec(code || '');
      return m ? m[1] : null;
    }

    function execute(chain, plan, handle) {
      var result = {
        run_id: handle.run_id,
        chain_id: chain.id,
        chain_name: chain.name || chain.id,
        trigger: handle.trigger,
        status: 'ok',
        error: '',
        started: handle.started,
        finished: 0,
        requested_next_run: null,
        next_run_touched: false,
        self_delete: false,
        tasks: []
      };
      var stopped = false;

      function statusEvent(task, node, state, detail, ms) {
        var data = {
          ts: Date.now() / 1000,
          run_id: handle.run_id,
          chain_id: chain.id,
          chain_name: chain.name || chain.id,
          task_id: task ? task.id : null,
          task_name: task ? task.name : null,
          node_id: node ? node.id : null,
          node_name: node ? node.name : null,
          state: state,
          detail: detail || ''
        };
        if (ms !== undefined) { data.ms = ms; }
        emit('status', data);
      }

      function runTask(task, startNodeId, attempt) {
        return new Promise(function (resolve) {
          var tResult = {
            task_id: task.id, task_name: task.name, status: 'ok',
            attempts: attempt, error: '', started: Date.now() / 1000, finished: 0, nodes: []
          };
          var visits = {};
          var failed = false;
          var recovering = false;
          var idx = startNodeId ? indexOfNode(task, startNodeId) : nextEnabledFrom(task, 0);

          function finish(status) {
            tResult.status = status;
            tResult.finished = Date.now() / 1000;
            resolve(tResult);
          }

          function step() {
            if (stopFlags[chain.id]) { stopped = true; finish('stopped'); return; }
            if (idx < 0 || idx >= (task.nodes || []).length) { finish(failed && !recovering ? 'failed' : 'ok'); return; }
            var node = task.nodes[idx];
            if (node.enabled === false) { idx = idx + 1; step(); return; }

            visits[node.id] = (visits[node.id] || 0) + 1;
            var maxVisits = node.max_visits === undefined ? 100 : node.max_visits;
            if (visits[node.id] > maxVisits) {
              pushLog('error', '节点「' + (node.name || node.id) + '」超过 max_visits=' + maxVisits + '，任务失败',
                { chain_id: chain.id, task_id: task.id, node_id: node.id, run_id: handle.run_id });
              tResult.error = '超过 max_visits';
              finish('failed');
              return;
            }

            var t0 = Date.now();
            statusEvent(task, node, 'running', '');
            pushLog('info', '节点「' + (node.name || node.id) + '」开始',
              { chain_id: chain.id, task_id: task.id, node_id: node.id, run_id: handle.run_id });

            wait(450 + Math.random() * 900).then(function () {
              var ms = Date.now() - t0;
              var custom = parseReport(node.code);
              if (custom) { statusEvent(task, node, custom, '节点 report()', ms); }

              if (stopFlags[chain.id]) {
                stopped = true;
                tResult.nodes.push({ node_id: node.id, node_name: node.name, status: 'stopped', error: '', ms: ms });
                statusEvent(task, node, 'stopped', '收到停止请求', ms);
                finish('stopped');
                return;
              }

              var outcome = decide(node);
              tResult.nodes.push({
                node_id: node.id, node_name: node.name,
                status: outcome === 'ok' ? 'ok' : outcome,
                error: outcome === 'ok' ? '' : (outcome === 'abort' ? '完全失败' : '普通失败'),
                ms: ms
              });
              statusEvent(task, node, outcome, '', ms);
              pushLog(outcome === 'ok' ? 'info' : (outcome === 'abort' ? 'error' : 'warn'),
                '节点「' + (node.name || node.id) + '」' + (outcome === 'ok' ? '完成' : (outcome === 'abort' ? '完全失败' : '失败')),
                { chain_id: chain.id, task_id: task.id, node_id: node.id, run_id: handle.run_id });

              if (outcome === 'ok') {
                recovering = false;
                idx = node.next ? indexOfNode(task, node.next) : nextEnabledFrom(task, idx + 1);
                step();
              } else if (outcome === 'fail') {
                if (node.on_error) {
                  recovering = true;
                  idx = indexOfNode(task, node.on_error);
                  step();
                } else {
                  failed = true;
                  recovering = false;
                  idx = nextEnabledFrom(task, idx + 1);
                  step();
                }
              } else {
                tResult.error = '节点完全失败';
                finish('aborted');
              }
            });
          }

          step();
        });
      }

      function runTaskWithRetry(entry) {
        var attempt = 1;
        var max = 1 + (entry.task.retry || 0);
        function again() {
          return runTask(entry.task, entry.startNode, attempt).then(function (tResult) {
            if (tResult.status === 'failed' && attempt < max && !stopFlags[chain.id]) {
              attempt += 1;
              pushLog('warn', '任务「' + entry.task.name + '」失败，重试 ' + (attempt - 1) + '/' + (max - 1),
                { chain_id: chain.id, task_id: entry.task.id, run_id: handle.run_id });
              return again();
            }
            return tResult;
          });
        }
        return again();
      }

      var chainFailed = false;
      var chainAborted = false;
      var i = 0;

      function nextTask() {
        if (i >= plan.length || stopped) { return Promise.resolve(); }
        var entry = plan[i++];
        return runTaskWithRetry(entry).then(function (tResult) {
          result.tasks.push(tResult);
          if (tResult.status === 'failed') { chainFailed = true; }
          if (tResult.status === 'aborted') { chainAborted = true; }
          return nextTask();
        });
      }

      return nextTask().then(function () {
        result.finished = Date.now() / 1000;
        result.status = stopped ? 'stopped' : (chainFailed || chainAborted ? 'failed' : 'ok');
        if (chainFailed) { result.error = '有任务失败'; }
        return result;
      });
    }

    function startRun(key, taskKey, nodeKey, trigger) {
      var chain = findChain(key);
      if (runs[chain.id]) {
        throw fail('already_running', '链 ' + (chain.name || chain.id) + ' 正在运行中');
      }
      if (Object.keys(runs).length >= maxParallel) {
        throw fail('too_many_running', '同时最多跑 ' + maxParallel + ' 条链，现在已经有 ' + Object.keys(runs).length + ' 条在跑');
      }
      var plan = planTasks(chain, taskKey, nodeKey);
      if (!plan.length) { throw fail('bad_start', '这条链没有可运行的任务'); }

      var snapshot = clone(chain);
      var handle = {
        chain_id: chain.id,
        chain_name: chain.name || chain.id,
        run_id: 'run-' + (++seq) + '-' + Math.random().toString(36).slice(2, 8),
        trigger: trigger || 'ui',
        started: Date.now() / 1000
      };
      runs[chain.id] = handle;
      stopFlags[chain.id] = false;

      emit('run', {
        chain_id: handle.chain_id, chain_name: handle.chain_name, run_id: handle.run_id,
        trigger: handle.trigger, started: handle.started, state: 'started'
      });
      pushLog('info', '链「' + handle.chain_name + '」开始运行（触发：' + handle.trigger + '）',
        { chain_id: chain.id, run_id: handle.run_id });

      execute(snapshot, plan, handle).then(function (result) {
        delete runs[chain.id];
        delete stopFlags[chain.id];
        result.finished_iso = iso(result.finished);
        history.push(result);
        if (history.length > 200) { history.splice(0, history.length - 200); }

        var live = chains.filter(function (c) { return c.id === snapshot.id; })[0];
        if (live) {
          live.next_run = computeNextRun(live);
          touch(live);
        }
        emit('run', {
          chain_id: handle.chain_id, chain_name: handle.chain_name, run_id: handle.run_id,
          trigger: handle.trigger, started: handle.started, state: 'finished', status: result.status
        });
        pushLog(result.status === 'ok' ? 'info' : 'warn',
          '链「' + handle.chain_name + '」结束：' + result.status,
          { chain_id: chain.id, run_id: handle.run_id });

        if (live && live.kind === 'temp' && result.status === 'ok') {
          chains = chains.filter(function (c) { return c.id !== live.id; });
          pushLog('info', '临时链「' + live.name + '」运行成功，已清除', { chain_id: live.id });
          emitChanged('delete', live);
        } else if (live) {
          emitChanged('save', live);
        }
      });

      return clone(handle);
    }

    /* ---------------------------------------------------------- 命令分发 */

    function dispatch(cmd, args) {
      args = args || {};
      switch (cmd) {
        case 'ping':
          return { app: 'Aris', version: '2.0.0', proto: 1, schema: 1, pid: 4242, mock: true };

        case 'list_chains': {
          var out = chains.map(brief);
          if (args.kind) { out = out.filter(function (c) { return c.kind === args.kind; }); }
          out.sort(function (a, b) {
            if ((a.kind === 'temp') !== (b.kind === 'temp')) { return a.kind === 'temp' ? 1 : -1; }
            return String(a.name).localeCompare(String(b.name), 'zh-CN');
          });
          return out;
        }

        case 'get_chain': {
          var chain = findChain(args.key);
          var data = clone(chain);
          data.running = runs[chain.id] ? clone(runs[chain.id]) : null;
          return data;
        }

        case 'run_chain':
          return startRun(args.key, args.task, args.node, args.trigger);

        case 'stop_chain': {
          var target = findChain(args.key);
          if (!runs[target.id]) { return { stopped: false }; }
          stopFlags[target.id] = true;
          pushLog('warn', '收到停止请求：' + (target.name || target.id), { chain_id: target.id });
          return { stopped: true };
        }

        case 'get_status': {
          if (args.key) {
            var one = findChain(args.key);
            return { chain: brief(one), running: runs[one.id] ? clone(runs[one.id]) : null, progress: null };
          }
          var running = Object.keys(runs).map(function (k) { return clone(runs[k]); });
          return {
            running: running,
            running_count: running.length,
            max_parallel: maxParallel,
            chain_count: chains.length,
            temp_chain_count: chains.filter(function (c) { return c.kind === 'temp'; }).length,
            uptime: Date.now() / 1000 - startedAt
          };
        }

        case 'tail_log': {
          var items = logs.slice();
          if (args.chain) {
            var cid = findChain(args.chain).id;
            items = items.filter(function (r) { return r.chain_id === cid; });
          }
          if (args.task) { items = items.filter(function (r) { return r.task_id === args.task; }); }
          if (args.node) { items = items.filter(function (r) { return r.node_id === args.node; }); }
          if (args.level) { items = items.filter(function (r) { return r.level === args.level; }); }
          var n = args.n === undefined ? 200 : args.n;
          return items.slice(Math.max(0, items.length - n));
        }

        case 'get_history': {
          var list = history.slice();
          if (args.key) {
            var hid = findChain(args.key).id;
            list = list.filter(function (r) { return r.chain_id === hid; });
          }
          list.reverse();
          return list.slice(0, args.limit === undefined ? 50 : args.limit);
        }

        case 'reload':
          return { reloaded: false, chain_count: chains.length };

        case 'shutdown':
          return { ok: true };

        case 'validate_chain':
          return inspect(clone(args.chain || {}));

        case 'check_code':
          return checkCode(args.code);

        case 'create_chain': {
          if (readonly) { throw fail('write_disabled', '后端配置 ipc.allow_write=false（只读模式）'); }
          var fresh = fillIds(clone(args.chain || {}));
          if (!fresh.id) { fresh.id = 'chain-' + Math.random().toString(36).slice(2, 10); }
          if (chains.some(function (c) { return c.id === fresh.id; })) {
            throw fail('chain_exists', 'id 已存在：' + fresh.id);
          }
          var report = inspect(fresh);
          if (!report.ok && report.errors.some(function (e) { return /结构/.test(e.where); })) {
            throw fail('invalid_chain', report.errors.map(function (e) { return e.message; }).join('；'));
          }
          fresh.schema = 1;
          fresh.created_at = iso();
          fresh.rev = 0;
          touch(fresh);
          chains.push(fresh);
          emitChanged('create', fresh);
          return { chain: clone(fresh), validation: report, running: null };
        }

        case 'update_chain': {
          if (readonly) { throw fail('write_disabled', '后端配置 ipc.allow_write=false（只读模式）'); }
          var incoming = clone(args.chain || {});
          if (!incoming.id) { throw fail('bad_args', 'update_chain 必须给链 id'); }
          var live = chains.filter(function (c) { return c.id === incoming.id; })[0];
          if (!live) { throw fail('chain_not_found', '找不到任务链：' + incoming.id); }
          if (args.expected_rev !== undefined && args.expected_rev !== null &&
              Number(args.expected_rev) !== Number(live.rev)) {
            throw fail('conflict', '磁盘上的 rev 是 ' + live.rev + '，你给的是 ' + args.expected_rev + '（别人先改了）');
          }
          if (args.expected_updated_at && args.expected_updated_at !== live.updated_at) {
            throw fail('conflict', '磁盘上的 updated_at 是 ' + live.updated_at + '，你给的是 ' + args.expected_updated_at);
          }
          var check = inspect(fillIds(incoming));
          if (!check.ok && check.errors.some(function (e) { return /结构/.test(e.where); })) {
            throw fail('invalid_chain', check.errors.map(function (e) { return e.message; }).join('；'));
          }
          incoming.rev = live.rev;
          incoming.created_at = live.created_at;
          incoming.schema = live.schema || 1;
          delete incoming.running;                     // 传输字段，不写盘
          touch(incoming);
          chains = chains.map(function (c) { return c.id === incoming.id ? incoming : c; });
          emitChanged('update', incoming);
          return { chain: clone(incoming), validation: check, running: runs[incoming.id] ? clone(runs[incoming.id]) : null };
        }

        case 'delete_chain': {
          if (readonly) { throw fail('write_disabled', '后端配置 ipc.allow_write=false（只读模式）'); }
          var victim = findChain(args.key);
          chains = chains.filter(function (c) { return c.id !== victim.id; });
          emitChanged('delete', victim);
          return { deleted: true, chain_id: victim.id, running: runs[victim.id] ? clone(runs[victim.id]) : null };
        }

        default:
          throw fail('unknown_command', '未知命令：' + cmd);
      }
    }

    function call(cmd, args) {
      return new Promise(function (resolve, reject) {
        var timer = setTimeout(function () { reject(fail('internal', '模拟后端响应超时')); }, 8000);
        try {
          var data = dispatch(cmd, args);
          clearTimeout(timer);
          resolve(data);
        } catch (e) {
          clearTimeout(timer);
          reject(e);
        }
      });
    }

    function onEvent(cb) {
      subs.push(cb);
      return function () { subs = subs.filter(function (x) { return x !== cb; }); };
    }

    /** 连上后自动触发一次运行，让界面一打开就有东西在跑（演示用）。 */
    function demoKick() {
      setTimeout(function () {
        try {
          startRun('shot-patrol', null, null, 'scheduler');
        } catch (e) { /* 已经在跑就算了 */ }
      }, 900 / speed);
      setTimeout(function () {
        emit('notice', { ts: Date.now() / 1000, level: 'info', msg: '当前是模拟后端：数据在内存里，刷新页面即还原' });
      }, 300);
    }

    return { call: call, onEvent: onEvent, demoKick: demoKick, mode: 'mock' };
  }

  g.ArisMock = { create: create, inspect: inspect, checkCode: checkCode };
}(window));
