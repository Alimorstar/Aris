/* ============================================================================
   左栏：任务链列表（正常链 / 临时链分组）+ 搜索 + 连接状态。
   分组顺序与后端 list_chains 的排序一致：正常链在前。
   ========================================================================= */

import { icon } from './icons.js';
import { esc, nextRunLabel } from './util.js';

const matches = (chain, q) => {
  if (!q) return true;
  const s = q.trim().toLowerCase();
  return (
    (chain.name || '').toLowerCase().includes(s) ||
    (chain.id || '').toLowerCase().includes(s)
  );
};

function row(chain, state) {
  const running = chain.running;
  const tone = running ? 'running' : 'idle';
  const next = chain.kind === 'temp' ? '临时链' : chain.next_run ? nextRunLabel(chain.next_run) : '不排期';
  const sub = `${chain.task_count} 任务 · ${chain.node_count} 节点`;
  const mode = { manual: '手动', daily: '每天', interval: '间隔', once: '单次' }[chain.schedule?.mode] || '手动';
  return `
    <button class="row" data-act="open-chain" data-chain-id="${esc(chain.id)}"
            aria-current="${state.currentId === chain.id && !state.isNew}">
      <span class="dot ${running ? 'dot--live' : ''}" data-state="${tone}"></span>
      <span class="row__main">
        <span class="row__name">${esc(chain.name || chain.id)}</span>
        <span class="row__sub">${esc(sub)}<i>·</i>${chain.enabled === false ? '已停用' : esc(mode)}</span>
      </span>
      <span class="row__next">${esc(next)}</span>
    </button>`;
}

export function renderSidebar(state) {
  const q = state.query;
  const all = state.chains.filter((c) => matches(c, q));
  const normal = all.filter((c) => c.kind !== 'temp');
  const temp = all.filter((c) => c.kind === 'temp');
  const totalRunning = state.chains.filter((c) => c.running).length;

  const group = (title, items) => (items.length
    ? `<div class="list__group">${esc(title)}<span class="list__count num">${items.length}</span></div>
       ${items.map((c) => row(c, state)).join('')}`
    : '');

  const empty = !all.length
    ? `<div class="empty" style="min-height:160px;padding:16px">
        ${icon('search', 22, 'empty__icon')}
        <span class="empty__desc">${q ? `没有匹配「${esc(q)}」的链` : '磁盘上还没有任务链'}</span>
        <button class="btn btn--sm" data-act="new-chain">${icon('plus', 13)} 新建</button>
      </div>`
    : '';

  const conn = state.conn || {};
  const connTone = conn.mode === 'demo' ? 'demo' : conn.connected === false ? 'down' : 'live';
  const connText = conn.mode === 'demo'
    ? '演示数据 · 未连后端'
    : conn.connected === false
      ? '桥接断开 · 重试中'
      : `后端 ${conn.info?.pid ? 'pid ' + conn.info.pid : '已连接'}`;

  return `
    <div class="side__head">
      <span class="side__title">任务链</span>
      ${totalRunning ? `<span class="chip chip--run">${totalRunning} 运行中</span>` : ''}
      <button class="btn btn--ghost btn--icon btn--sm" data-act="new-chain" title="新建任务链">${icon('plus', 15)}</button>
    </div>
    <div class="search">
      ${icon('search', 14)}
      <input type="search" placeholder="搜索链名 / id" value="${esc(q)}" data-act="search" aria-label="搜索任务链" />
    </div>
    <div class="list">
      ${empty}
      ${group('正常链', normal)}
      ${group('临时链', temp)}
    </div>
    <div class="side__foot">
      <button class="backend-line" data-act="conn-info" style="text-align:left">
        <span class="conn" data-state="${connTone}" style="height:20px;padding:0 6px 0 5px">
          <span class="conn__dot"></span>
        </span>
        <b>${esc(connText)}</b>
        ${conn.mode === 'demo' ? `<span class="hint" style="margin-left:auto">演示</span>` : ''}
      </button>
      <button class="btn btn--sm" data-act="open-settings">${icon('settings', 13)} 连接与设置</button>
    </div>`;
}
