/* ============================================================================
   小工具：格式化、路径读写、防抖。保持无副作用，方便单测和复用。
   ========================================================================= */

export const esc = (v) =>
  String(v == null ? '' : v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

export const byId = (id) => document.getElementById(id);

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export const pad2 = (n) => String(n).padStart(2, '0');

/** 普通防抖；返回的函数带 .cancel()。 */
export function debounce(fn, wait = 300) {
  let t = 0;
  const wrapped = (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), wait);
  };
  wrapped.cancel = () => clearTimeout(t);
  return wrapped;
}

export const clone = (v) => (typeof structuredClone === 'function' ? structuredClone(v) : JSON.parse(JSON.stringify(v)));

/** ISO 字符串或秒级时间戳 → Date；解析不了返回 null。 */
export function toDate(v) {
  if (v == null || v === '') return null;
  if (typeof v === 'number') return new Date(v * 1000);
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

export const clock = (v) => {
  const d = toDate(v);
  return d ? `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}` : '--:--:--';
};

export const hhmm = (v) => {
  const d = toDate(v);
  return d ? `${pad2(d.getHours())}:${pad2(d.getMinutes())}` : '—';
};

export function dateTime(v) {
  const d = toDate(v);
  if (!d) return '—';
  const now = new Date();
  const sameYear = d.getFullYear() === now.getFullYear();
  const md = `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  return `${sameYear ? md : d.getFullYear() + '-' + md} ${hhmm(d)}`;
}

/** 「下次运行」的人话：今天 / 明天 / 具体日期。 */
export function nextRunLabel(v) {
  const d = toDate(v);
  if (!d) return '不排期';
  const now = new Date();
  const dayMs = 86400000;
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const diffDays = Math.floor((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - startOfToday) / dayMs);
  const time = hhmm(d);
  if (diffDays === 0) return `今天 ${time}`;
  if (diffDays === 1) return `明天 ${time}`;
  if (diffDays === -1) return `昨天 ${time}`;
  if (diffDays > 1 && diffDays < 7) return `周${'日一二三四五六'[d.getDay()]} ${time}`;
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${time}`;
}

export function relTime(v) {
  const d = toDate(v);
  if (!d) return '';
  const diff = (d.getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  const suffix = diff >= 0 ? '后' : '前';
  if (abs < 60) return `${Math.round(abs)} 秒${suffix}`;
  if (abs < 3600) return `${Math.round(abs / 60)} 分钟${suffix}`;
  if (abs < 86400) return `${Math.round(abs / 3600)} 小时${suffix}`;
  return `${Math.round(abs / 86400)} 天${suffix}`;
}

/** 毫秒 → 1.2s / 2m03s / 1h07m */
export function fmtMs(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 1000) return `${Math.round(n)}ms`;
  const s = n / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)}s`;
  const m = Math.floor(s / 60);
  const rs = Math.round(s % 60);
  if (m < 60) return `${m}m${pad2(rs)}s`;
  const h = Math.floor(m / 60);
  return `${h}h${pad2(m % 60)}m`;
}

export function fmtUptime(sec) {
  const n = Number(sec) || 0;
  if (n < 60) return `${Math.round(n)} 秒`;
  if (n < 3600) return `${Math.floor(n / 60)} 分钟`;
  if (n < 86400) return `${Math.floor(n / 3600)} 小时 ${Math.floor((n % 3600) / 60)} 分`;
  return `${Math.floor(n / 86400)} 天 ${Math.floor((n % 86400) / 3600)} 小时`;
}

export function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

/** 按 "tasks.0.nodes.2.name" 取值。数组下标写成数字段。 */
export function getPath(obj, path) {
  return String(path)
    .split('.')
    .reduce((acc, key) => (acc == null ? acc : acc[key]), obj);
}

export function setPath(obj, path, value) {
  const parts = String(path).split('.');
  let cur = obj;
  for (let i = 0; i < parts.length - 1; i += 1) {
    const key = parts[i];
    if (cur[key] == null) cur[key] = /^\d+$/.test(parts[i + 1]) ? [] : {};
    cur = cur[key];
  }
  cur[parts[parts.length - 1]] = value;
  return obj;
}

/** 秒级时间戳（后端 log/status 事件用的就是秒）。 */
export const nowSec = () => Date.now() / 1000;

export function shortId(id) {
  const s = String(id || '');
  return s.length > 8 ? s.slice(0, 8) : s;
}

export const isMac = () => /Mac|iPhone|iPad/.test(navigator.platform || '');
export const modKey = () => (isMac() ? '⌘' : 'Ctrl');

/** 把纯文本塞进 textarea 时不触发 XSS，同时保留换行。 */
export const textAreaEsc = (v) => esc(v).replace(/\r/g, '');

export function copyText(text) {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); } finally { ta.remove(); }
  return Promise.resolve();
}

/** 节流（滚动事件用）。 */
export function rafThrottle(fn) {
  let queued = false;
  let lastArgs = null;
  return (...args) => {
    lastArgs = args;
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      fn(...lastArgs);
    });
  };
}

/* ---- 状态文案：后端给的是 ok / fail / abort / stopped / running，界面统一翻成中文 ---- */
const STATUS_TEXT = {
  ok: '成功',
  fail: '失败',
  abort: '中止',
  stopped: '已停止',
  running: '运行中',
  skipped: '跳过',
  pending: '未开始',
  idle: '未开始',
  finished: '已结束',
};

export const statusText = (state) => STATUS_TEXT[state] || state || '—';

const STATUS_CHIP = {
  ok: 'chip--ok',
  fail: 'chip--fail',
  abort: 'chip--abort',
  stopped: 'chip--stopped',
  running: 'chip--run',
  skipped: 'chip--off',
  pending: 'chip--off',
};

export const statusChipClass = (state) => STATUS_CHIP[state] || 'chip--off';

export const STATUS_ORDER = ['running', 'ok', 'fail', 'abort', 'stopped'];
