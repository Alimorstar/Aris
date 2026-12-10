/* Aris UI · 文案与格式化（纯函数，无 DOM）
 *
 * 所有「给人看的话」集中在这里，两套皮肤共用 —— 文案不跟着主题走。
 * 时间一律按**本地时区**显示（doc/23 §6：next_run 是本地时间戳）。
 */
(function (g) {
  'use strict';

  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  /** 兼容三种来源：ISO 字符串 / epoch 秒 / epoch 毫秒。 */
  function parse(value) {
    if (value === null || value === undefined || value === '') { return null; }
    if (typeof value === 'number') {
      var ms = value > 1e11 ? value : value * 1000;
      var d = new Date(ms);
      return isNaN(d.getTime()) ? null : d;
    }
    var text = String(value).trim();
    if (/^\d+(\.\d+)?$/.test(text)) { return parse(parseFloat(text)); }
    var date = new Date(text.replace(' ', 'T'));
    return isNaN(date.getTime()) ? null : date;
  }

  function fmtDateTime(value, opts) {
    var d = parse(value);
    if (!d) { return '—'; }
    var now = new Date();
    var sameYear = d.getFullYear() === now.getFullYear();
    var base = (sameYear && !(opts && opts.year) ? '' : d.getFullYear() + '-') +
      pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    return opts && opts.seconds ? base + ':' + pad2(d.getSeconds()) : base;
  }

  function fmtTime(value, seconds) {
    var d = parse(value);
    if (!d) { return '--:--'; }
    var base = pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    return seconds === false ? base : base + ':' + pad2(d.getSeconds());
  }

  function fmtRel(value) {
    var d = parse(value);
    if (!d) { return '—'; }
    var diff = (d.getTime() - Date.now()) / 1000;
    var abs = Math.abs(diff);
    var unit;
    if (abs < 45) { return diff >= 0 ? '即将' : '刚刚'; }
    if (abs < 3600) { unit = Math.round(abs / 60) + ' 分钟'; }
    else if (abs < 86400) { unit = Math.round(abs / 3600) + ' 小时'; }
    else if (abs < 86400 * 30) { unit = Math.round(abs / 86400) + ' 天'; }
    else { return fmtDateTime(value); }
    return diff > 0 ? unit + '后' : unit + '前';
  }

  function fmtDuration(ms) {
    if (ms === null || ms === undefined || isNaN(ms)) { return '—'; }
    if (ms < 1000) { return Math.round(ms) + ' ms'; }
    if (ms < 60000) { return (ms / 1000).toFixed(1) + ' s'; }
    var m = Math.floor(ms / 60000);
    var s = Math.round((ms % 60000) / 1000);
    return m + ' 分 ' + pad2(s) + ' 秒';
  }

  function fmtUptime(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    if (sec < 60) { return sec + ' 秒'; }
    if (sec < 3600) { return Math.floor(sec / 60) + ' 分钟'; }
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    return h + ' 小时 ' + m + ' 分';
  }

  /* ------------------------------------------------------------ 调度 */

  var MODE_TEXT = { manual: '手动', daily: '每天', interval: '间隔', once: '仅一次' };
  var MODE_ICON = { manual: 'hand', daily: 'calendar', interval: 'repeat', once: 'flag' };
  var MODE_HINT = {
    manual: '只在手动触发时运行，不排时间',
    daily: '每天在指定时刻触发',
    interval: '每隔固定小时数触发一次',
    once: '在指定时刻触发一次，跑完不再排'
  };

  function scheduleText(sched) {
    if (!sched) { return '手动'; }
    var mode = sched.mode || 'manual';
    if (mode === 'daily') {
      var times = (sched.times || []).join('、');
      return times ? '每天 ' + times : '每天（未设时刻）';
    }
    if (mode === 'interval') {
      var hours = sched.every_hours;
      return hours > 0 ? '每 ' + hours + ' 小时' : '间隔（未设小时数）';
    }
    if (mode === 'once') {
      return sched.at ? '一次 · ' + fmtDateTime(sched.at) : '一次（未设时间）';
    }
    return '手动';
  }

  function modeText(mode) { return MODE_TEXT[mode] || mode || '手动'; }
  function modeIcon(mode) { return MODE_ICON[mode] || 'hand'; }
  function modeHint(mode) { return MODE_HINT[mode] || ''; }

  /* ------------------------------------------------------------ 状态 */

  /* state 可能来自节点自己 report()，别写死枚举（doc/23 §6）—— 未知值原样显示。 */
  var STATE_TEXT = {
    running: '运行中',
    ok: '成功',
    fail: '失败',
    abort: '完全失败',
    stopped: '已停止',
    finished: '已结束',
    pending: '等待中',
    skipped: '已跳过',
    disabled: '已停用'
  };

  /* tone 是主题里的语义色槽位：run / ok / fail / warn / idle */
  var STATE_TONE = {
    running: 'run',
    ok: 'ok',
    finished: 'ok',
    fail: 'fail',
    abort: 'fail',
    stopped: 'idle',
    pending: 'idle',
    skipped: 'idle',
    disabled: 'idle'
  };

  var STATE_ICON = {
    running: 'running',
    ok: 'ok',
    finished: 'ok',
    fail: 'fail',
    abort: 'abort',
    stopped: 'stopped',
    pending: 'clock',
    disabled: 'stopped'
  };

  function stateText(state) {
    if (!state) { return '—'; }
    return STATE_TEXT[state] || String(state);
  }
  function stateTone(state) { return STATE_TONE[state] || 'warn'; }
  function stateIcon(state) { return STATE_ICON[state] || 'info'; }

  var LEVEL_TONE = { debug: 'idle', info: 'run', warn: 'warn', error: 'fail' };
  var LEVEL_TEXT = { debug: '调试', info: '信息', warn: '警告', error: '错误' };
  function levelTone(level) { return LEVEL_TONE[level] || 'idle'; }
  function levelText(level) { return LEVEL_TEXT[level] || level || ''; }

  function kindText(kind) { return kind === 'temp' ? '临时链' : '正常链'; }

  var ON_FAIL_TEXT = { next: '试下一个节点', task: '跳到下一个任务' };
  function onFailText(v) { return ON_FAIL_TEXT[v] || v || '试下一个节点'; }

  function countText(chain) {
    var t = chain.task_count;
    var n = chain.node_count;
    if (t === undefined && chain.tasks) {
      t = chain.tasks.length;
      n = (chain.tasks || []).reduce(function (acc, task) { return acc + (task.nodes || []).length; }, 0);
    }
    return (t || 0) + ' 任务 · ' + (n || 0) + ' 节点';
  }

  /** 校验项分级（doc/23 §4）：`where` 带「结构」的是**拦你的**（存不进去），
   *  其余 error 是「能存，但跑起来会出事」（比如节点语法错，执行器容错）。 */
  function isStructural(item) {
    if (!item) { return false; }
    return /结构/.test(String(item.where || ''));
  }

  function problemText(item) {
    if (!item) { return ''; }
    if (typeof item === 'string') { return item; }
    var where = item.where ? item.where + '：' : '';
    return where + (item.message || '');
  }

  g.ArisFmt = {
    pad2: pad2,
    parse: parse,
    fmtDateTime: fmtDateTime,
    fmtTime: fmtTime,
    fmtRel: fmtRel,
    fmtDuration: fmtDuration,
    fmtUptime: fmtUptime,
    scheduleText: scheduleText,
    modeText: modeText,
    modeIcon: modeIcon,
    modeHint: modeHint,
    stateText: stateText,
    stateTone: stateTone,
    stateIcon: stateIcon,
    levelTone: levelTone,
    levelText: levelText,
    kindText: kindText,
    onFailText: onFailText,
    countText: countText,
    isStructural: isStructural,
    problemText: problemText
  };
}(window));
