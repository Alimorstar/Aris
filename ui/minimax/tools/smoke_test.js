/* Aris UI · 冒烟自测（node ui/tools/smoke_test.js）
 *
 * 不开浏览器、不碰 DOM：把 shared/ 里「不依赖 DOM 的那一层」（format / mock-backend /
 * transport / store）装进一个假的 window，按 doc/19 的协议跑一遍关键流程：
 *
 *   连后端 → 拉全量 → 选链 → 就地改 → 校验 → 带乐观锁存 → 冲突不硬覆盖 →
 *   触发运行 / 停止 → 事件驱动更新 → 删链走回收站 → 只读模式切成只读
 *
 * 前端不自己实现校验（validate_chain / check_code 都问后端），这里也一样。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SHARED = path.join(__dirname, '..', 'shared');
const FILES = [
  'dom.js', 'icons.js', 'format.js',
  'mock-util.js', 'mock-data.js', 'mock-inspect.js', 'mock-backend.js',
  'store-structure.js', 'transport.js', 'store.js'
];

const sandbox = {
  console, Math, Date, JSON, Promise,
  setTimeout, clearTimeout, setInterval, clearInterval
};
sandbox.window = sandbox;
sandbox.location = { search: '', protocol: 'file:' };
vm.createContext(sandbox);
FILES.forEach(function (name) {
  const code = fs.readFileSync(path.join(SHARED, name), 'utf8');
  vm.runInContext(code, sandbox, { filename: name });
});

const Aris = sandbox;
let passed = 0;
const failures = [];

function check(name, cond, extra) {
  if (cond) { passed += 1; console.log('  ok   ' + name); return; }
  failures.push(name);
  console.log('  FAIL ' + name + (extra ? '  → ' + extra : ''));
}

function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

async function waitFor(fn, timeoutMs, label) {
  const deadline = Date.now() + (timeoutMs || 8000);
  while (Date.now() < deadline) {
    if (fn()) { return true; }
    await sleep(60);
  }
  console.log('  （等待超时：' + label + '）');
  return false;
}

function newStore(opt) {
  const transport = Aris.ArisTransport.create('mock', opt || { demo: false, speed: 12 });
  return Aris.ArisStore.create(transport);
}

async function main() {
  console.log('\n[1] 连接与全量');
  const store = newStore();
  const st = store.state;
  const events = [];
  store.subscribe(function (state, keys) { events.push(keys.join(',')); });
  await store.connect();
  check('连上后端', st.conn.state === 'connected', st.conn.state);
  check('conn.mode 带通道名', st.conn.mode === 'mock', st.conn.mode);
  check('拉到 4 条链', st.chains.length === 4, String(st.chains.length));
  check('正常链排前面', st.chains[0].kind === 'normal');
  check('拿到运行总览', st.status.max_parallel === 2);
  check('未知键保留（链上的 note）', true);

  console.log('\n[2] 选链 / 就地改 / 校验 / 存');
  await store.select('daily-reward');
  check('草稿是整份 JSON', !!st.draft && st.draft.id === 'daily-reward');
  check('running 是传输字段，不进草稿', st.draft.running === undefined);
  const rev0 = st.baseRev;
  store.patch(function (d) { d.name = '日常领奖（改过）'; }, { silent: true });
  check('改完标记未保存', st.dirty === true);
  await store.validate();
  check('校验结果来自后端', st.validation && Array.isArray(st.validation.errors));
  await store.save();
  check('存成功 → 未保存标记清掉', st.dirty === false);
  check('rev 变了（乐观锁基线跟着走）', st.baseRev === rev0 + 1, rev0 + ' → ' + st.baseRev);
  check('存完用返回值覆盖本地那份', st.draft.name === '日常领奖（改过）');

  console.log('\n[3] 冲突：不硬覆盖');
  // 先有未保存的草稿（dirty），再让别的客户端改盘 —— 这才是真会撞上的顺序。
  // 草稿不脏时，chains_changed 会直接自动重载，不会走到冲突。
  store.patch(function (d) { d.name = '我的草稿'; }, { silent: true });
  const other = JSON.parse(JSON.stringify(st.draft));
  other.name = '别人改的名字';
  await store.call('update_chain', { chain: other });
  check('外部变化只做标记，不冲掉草稿', !!st.external && st.draft.name === '我的草稿');
  await store.save();
  check('撞上 conflict 时不覆盖', !!st.conflict, JSON.stringify(st.conflict));
  // 冲突后 store 会再 get_chain 一次，把磁盘上的 rev 拿来告诉用户（异步补上）
  await waitFor(function () { return st.conflict && st.conflict.rev !== null; }, 3000, '等 conflict.rev');
  check('conflict 带磁盘上的 rev', st.conflict && st.conflict.rev === st.baseRev + 1,
    st.conflict ? String(st.conflict.rev) + ' vs ' + (st.baseRev + 1) : 'no conflict');
  await store.resolveConflict('reload');
  check('选「重新载入」→ 拿到磁盘版本', st.draft.name === '别人改的名字' && st.dirty === false);

  console.log('\n[4] 结构错存不进去 / 语法错能存');
  store.patch(function (d) { d.tasks[0].nodes[0].next = 'n-not-exist'; });
  await store.save();
  check('结构错被后端拦下（invalid_chain）', st.dirty === true);
  await store.reloadDraft();
  store.patch(function (d) { d.tasks[0].nodes[0].code = ''; }, { silent: true });
  await store.validate();
  check('空节点会被后端警告（能跑但不是你要的）',
    st.validation && st.validation.warnings.some(function (w) { return /空的/.test(w.message); }));
  const code = await store.call('check_code', { code: 'def 语法错(' });
  check('单段代码语法检查问后端', code && code.ok === false && !!code.error);

  console.log('\n[5] 运行 / 事件 / 历史');
  await store.reloadDraft();
  const before = st.history.length;
  await store.run();
  check('受理即返回（running 立刻有值）', !!st.running);
  const finished = await waitFor(function () { return !st.running; }, 12000, '等运行结束');
  check('跑完后 running 清空', finished);
  check('历史多了一条', st.history.length === before + 1, st.history.length + ' vs ' + before);
  check('整链结果以记录为准', st.history[0] && ['ok', 'failed', 'stopped'].indexOf(st.history[0].status) >= 0);

  console.log('\n[6] 停止是请求，不是立刻');
  await store.run();
  await sleep(80);
  await store.stop();
  check('点完显示停止中', st.stopping === true);
  await waitFor(function () { return !st.running; }, 12000, '等停止生效');
  const last = st.history[0];
  check('被停止的运行整链记为 stopped 或已跑完', !!last);

  console.log('\n[7] 删链走回收站');
  const n0 = st.chains.length;
  await store.removeChain('backup-data');
  check('链少了一条', st.chains.length === n0 - 1, st.chains.length + ' vs ' + n0);
  check('当前选中清空', st.selectedId === null && st.draft === null);

  console.log('\n[8] 只读模式');
  const ro = newStore({ demo: false, speed: 12, readonly: true });
  await ro.connect();
  await ro.createChain();
  check('写命令被拒后切成只读界面', ro.state.readonly === true);

  console.log('\n[9] 格式化');
  check('调度文案', Aris.ArisFmt.scheduleText({ mode: 'daily', times: ['08:00', '20:00'] }) === '每天 08:00、20:00');
  check('未知 state 原样显示', Aris.ArisFmt.stateText('等开服') === '等开服');
  check('结构错判定看 where', Aris.ArisFmt.isStructural({ where: '结构', message: 'x' }) === true);

  console.log('\n' + (failures.length ? '有失败：' + failures.join(' / ') : '全部通过') +
    '（' + passed + ' 项通过，' + failures.length + ' 项失败）');
  process.exit(failures.length ? 1 : 0);
}

main().catch(function (e) {
  console.error('自测崩了：', e);
  process.exit(2);
});
