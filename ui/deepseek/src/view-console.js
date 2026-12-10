/* ============================================================================
   底部面板：日志（虚拟滚动）/ 历史 / 运行状态。
   日志事件来得快（tail_log 是环形缓冲 + 实时推送），整份渲染会卡，
   所以只渲染可视区 ±20 行 —— doc/23 §6 明确要求虚拟滚动。
   ========================================================================= */

import { icon } from './icons.js';
import { esc, clock, dateTime, fmtMs, fmtUptime, statusText, statusChipClass, shortId } from './util.js';

const LEVELS = [
  ['', '全部'],
  ['debug', 'debug'],
  ['info', 'info'],
  ['warn', 'warn'],
  ['error', 'error'],
];

export function renderConsoleBar(state) {
  const tabs = [
    ['logs', '日志', 'terminal', 0],
    ['history', '历史', 'history', state.history.length],
    ['runs', '运行', 'layers', state.status?.running_count || 0],
  ];
  return `<div class="con__bar">
    <div class="con__tabs" role="tablist">
      ${tabs.map(([id, label, ic, count]) => `<button class="tab" role="tab" data-act="con-tab" data-tab="${id}" aria-selected="${state.conTab === id}">
        ${icon(ic, 13)} ${label}${count ? `<span class="tab__count num">${count}</span>` : ''}
      </button>`).join('')}
    </div>
    <div class="con__tools">
      ${state.conTab === 'logs' ? `
        <button class="btn btn--ghost btn--sm" data-act="only-current" title="只看当前链的日志">
          ${icon('filter', 12)} ${state.onlyCurrentChain ? '仅当前链' : '全部链'}
        </button>
        <select class="select" style="height:24px;width:96px;font-size:11px" data-act="level-filter" aria-label="日志级别">
          ${LEVELS.map(([v, l]) => `<option value="${v}" ${state.levelFilter === v ? 'selected' : ''}>${l}</option>`).join('')}
        </select>
        <button class="btn btn--ghost btn--icon btn--sm" data-act="clear-logs" title="清空本地显示">${icon('x', 12)}</button>` : ''}
      <button class="btn btn--ghost btn--icon btn--sm" data-act="toggle-console" title="${state.consoleOpen ? '收起面板' : '展开面板'}">
        ${icon('chevronDown', 13, state.consoleOpen ? '' : 'flip')}
      </button>
    </div>
  </div>`;
}

export function renderHistory(state) {
  const rows = state.history || [];
  if (!rows.length) {
    return `<div class="con__empty">还没有运行记录（内存里保留最近 200 条）</div>`;
  }
  return `<div style="height:100%;overflow:auto">
    <table class="table">
      <thead><tr>
        <th>结束时间</th><th>链</th><th>触发</th><th>结果</th><th>耗时</th><th>run</th><th>错误</th>
      </tr></thead>
      <tbody>
        ${rows.map((r) => {
          const dur = r.finished && r.started ? (r.finished - r.started) * 1000 : null;
          return `<tr>
            <td class="mono">${esc(dateTime(r.finished))}</td>
            <td>${esc(r.chain_name || r.chain_id)}</td>
            <td>${esc(r.trigger || '')}</td>
            <td><span class="chip ${statusChipClass(r.status)}">${esc(statusText(r.status))}</span></td>
            <td class="mono">${dur == null ? '—' : esc(fmtMs(dur))}</td>
            <td class="mono" style="color:var(--text-mute)">${esc(r.run_id || '')}</td>
            <td class="cell-err" title="${esc(r.error || '')}">${esc(r.error || '')}</td>
          </tr>`;
        }).join('')}
      </tbody>
    </table>
  </div>`;
}

export function renderRuns(state) {
  const s = state.status;
  if (!s) return `<div class="con__empty">拿不到状态</div>`;
  const running = s.running || [];
  return `<div class="run-list">
    <div style="display:flex;gap:8px;flex-wrap:wrap;padding:0 2px 6px">
      <span class="chip chip--line">${icon('layers', 11)}并发 ${s.running_count} / ${s.max_parallel}</span>
      <span class="chip chip--line">${icon('chain', 11)}${s.chain_count} 条链</span>
      <span class="chip chip--line">${icon('clock', 11)}已运行 ${esc(fmtUptime(s.uptime))}</span>
      ${s.temp_chain_count ? `<span class="chip chip--temp">${s.temp_chain_count} 条临时链</span>` : ''}
    </div>
    ${running.length
      ? running.map((r) => {
          const p = r.progress || {};
          return `<div class="run-item">
            <span class="dot dot--live" data-state="running"></span>
            <span>
              <div class="run-item__name">${esc(r.chain_name)}</div>
              <div class="run-item__sub">${esc(p.task_name ? `${p.task_name} / ${p.node_name}` : '等待第一个节点')} · ${esc(r.trigger)} · ${esc(clock(r.started))} 开始</div>
            </span>
            <button class="btn btn--sm" data-act="stop">${icon('stop', 12)} 停止</button>
          </div>`;
        }).join('')
      : `<div class="con__empty" style="height:auto;padding:24px 0">当前没有链在跑</div>`}
  </div>`;
}

export class LogView {
  constructor(el, { stick = true } = {}) {
    this.el = el;
    this.rows = [];
    this.stick = stick;
    this.rowH = 21;
    this._inner = null;
    this._onScroll = () => {
      const el = this.el;
      this.stick = el.scrollTop + el.clientHeight >= el.scrollHeight - 6;
      this.render();
    };
    el.addEventListener('scroll', this._onScroll, { passive: true });
    this.setRows([]);
  }

  measure() {
    const probe = document.createElement('div');
    probe.className = 'log';
    probe.style.visibility = 'hidden';
    probe.innerHTML = '<span>00:00:00</span><span>info</span><span>x</span>';
    this.el.appendChild(probe);
    const h = probe.getBoundingClientRect().height;
    probe.remove();
    if (h > 0) this.rowH = h;
  }

  setRows(rows) {
    this.rows = rows || [];
    if (!this._inner) {
      this.el.innerHTML = '<div class="logs__inner"></div>';
      this._inner = this.el.firstElementChild;
      this.measure();
    }
    this._inner.style.height = `${this.rows.length * this.rowH}px`;
    this.render();
    if (this.stick) this.scrollToEnd();
  }

  append(rec) {
    this.rows.push(rec);
    if (this.rows.length > 2000) this.rows.splice(0, this.rows.length - 2000);
    this._inner.style.height = `${this.rows.length * this.rowH}px`;
    if (this.stick) this.scrollToEnd();
    else this.render();
  }

  clear() {
    this.rows = [];
    this._inner.style.height = '0px';
    this._inner.innerHTML = '';
  }

  scrollToEnd() {
    this.el.scrollTop = this.el.scrollHeight;
    this.render();
  }

  render() {
    if (!this._inner) return;
    const h = this.el.clientHeight || 200;
    const top = this.el.scrollTop;
    const start = Math.max(0, Math.floor(top / this.rowH) - 12);
    const end = Math.min(this.rows.length, Math.ceil((top + h) / this.rowH) + 12);
    const parts = [];
    for (let i = start; i < end; i += 1) {
      const r = this.rows[i];
      const time = clock(r.ts);
      const src = r.node_id ? shortId(r.node_id) : r.chain_id ? shortId(r.chain_id) : '';
      parts.push(
        `<div class="log" data-level="${esc(r.level || 'info')}" style="top:${i * this.rowH}px;height:${this.rowH}px">` +
          `<span class="log__ts num">${time}</span>` +
          `<span class="log__lv">${esc(r.level || 'info')}</span>` +
          `<span class="log__msg">${esc(r.msg)}${src ? ` <span class="log__src">· ${esc(src)}</span>` : ''}</span>` +
        `</div>`,
      );
    }
    this._inner.innerHTML = parts.join('');
  }
}

export function renderLogsEmpty() {
  return `<div class="con__empty">还没有日志。运行一条链，或者把后端跑起来。</div>`;
}
