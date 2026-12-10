/* ============================================================================
   主区（画布）：链元信息 + 任务分区 + 节点流。
   只产出 HTML 字符串，交互全靠 data-act 委托给 app.js。
   ========================================================================= */

import { icon } from './icons.js';
import { esc, statusText, statusChipClass, nextRunLabel, dateTime, shortId, hhmm } from './util.js';

const SCHEDULE_TEXT = {
  manual: '仅手动',
  daily: '每天定时',
  interval: '固定间隔',
  once: '单次',
};

export function scheduleText(s = {}) {
  if (!s) return '仅手动';
  if (s.mode === 'daily') return (s.times || []).length ? `每天 ${(s.times || []).join(' · ')}` : '每天（未设时间）';
  if (s.mode === 'interval') return `每 ${Number(s.every_hours) || 0} 小时`;
  if (s.mode === 'once') return s.at ? `一次 · ${dateTime(s.at)}` : '一次（未设时间）';
  return '仅手动';
}

const firstLine = (code) => {
  const line = String(code || '').split('\n').find((l) => l.trim()) || '';
  return line.trim().length > 96 ? line.trim().slice(0, 96) + '…' : line.trim();
};

function jumpsFor(task, node) {
  const name = (id) => {
    const hit = (task.nodes || []).find((n) => n.id === id);
    return hit ? hit.name || shortId(hit.id) : `未知节点 ${shortId(id)}`;
  };
  const out = [];
  if (node.next) out.push(`<span class="jump" title="成功后跳到「${esc(name(node.next))}」">${icon('arrowRight', 11)}${esc(name(node.next))}</span>`);
  if (node.on_error) out.push(`<span class="jump jump--err" title="失败后跳到「${esc(name(node.on_error))}」">${icon('cornerRight', 11)}${esc(name(node.on_error))}</span>`);
  if (node.expose) out.push(`<span class="jump jump--expose" title="允许在控制台从这个节点开始跑">${icon('eye', 11)}可从此节点起跑</span>`);
  if (node.on_fail === 'task') out.push(`<span class="jump jump--err" title="失败即放弃整个任务，跳到下一个任务">${icon('alert', 11)}失败即弃任务</span>`);
  return out.join('');
}

function nodeCard(chain, task, node, index, isLast, state) {
  const live = state.nodeStates?.[node.id];
  const chip = live ? `<span class="chip ${statusChipClass(live.state)}">${esc(statusText(live.state))}</span>` : '';
  const code = firstLine(node.code);
  const selected = state.selected.nodeId === node.id;

  return `
    <div class="node" data-task-id="${esc(task.id)}" data-node-id="${esc(node.id)}"
         data-state="${esc(live?.state || 'idle')}" data-enabled="${node.enabled !== false}"
         aria-selected="${selected}">
      <div class="node__spine" aria-hidden="true">
        <svg class="spine-svg" width="100%" height="100%" preserveAspectRatio="none">
          <line class="spine-line" data-state="${esc(live?.state || 'idle')}"
                x1="50%" y1="20" x2="50%" y2="${isLast ? 20 : '100%'}"
                ${isLast ? '' : 'marker-end="url(#spine-arrow)"'} />
        </svg>
        <span class="spine-dot num">${index + 1}</span>
      </div>
      <div class="node__card" role="group" tabindex="0" aria-label="节点 ${esc(node.name || '')}"
           aria-current="${selected}" data-act="select-node" data-task-id="${esc(task.id)}" data-node-id="${esc(node.id)}">
        <span class="node__head">
          <span class="node__name">${esc(node.name || '未命名节点')}</span>
          ${chip}
          ${node.enabled === false ? '<span class="chip chip--off">已停用</span>' : ''}
          <span class="node__tools">
            <button class="btn btn--ghost btn--icon btn--sm" data-act="node-up" title="上移">${icon('chevronDown', 14, 'flip')}</button>
            <button class="btn btn--ghost btn--icon btn--sm" data-act="node-down" title="下移">${icon('chevronDown', 14)}</button>
            <button class="btn btn--ghost btn--icon btn--sm" data-act="node-dup" title="复制节点">${icon('copy', 14)}</button>
            <button class="btn btn--ghost btn--icon btn--sm" data-act="node-del" title="删除节点">${icon('trash', 14)}</button>
          </span>
        </span>
        <span class="node__code" data-empty="${!code}">${code ? esc(code) : '空节点 · 运行时会直接算成功'}</span>
        <span class="node__meta">
          ${jumpsFor(task, node)}
          ${live?.detail ? `<span class="hint">${esc(live.detail)}</span>` : ''}
        </span>
      </div>
    </div>`;
}

function taskSection(chain, task, ti, state) {
  const open = state.expanded[task.id] !== false;
  const enabledNodes = (task.nodes || []).filter((n) => n.enabled !== false).length;
  const body = (task.nodes || []).length
    ? `<div class="nodes">${task.nodes
        .map((n, i) => nodeCard(chain, task, n, i, i === task.nodes.length - 1, state))
        .join('')}
        <div class="node node--add">
          <div class="node__spine" aria-hidden="true">
            <svg class="spine-svg" width="100%" height="100%" preserveAspectRatio="none">
              <line class="spine-line" x1="15" y1="8" x2="15" y2="18" />
            </svg>
          </div>
          <button class="node__add" data-act="add-node" data-task-id="${esc(task.id)}">${icon('plus', 14)} 添加节点</button>
        </div>
       </div>`
    : `<button class="node__add" data-act="add-node" data-task-id="${esc(task.id)}">${icon('plus', 14)} 这个任务还没有节点</button>`;

  return `
    <section class="task" data-task-id="${esc(task.id)}" data-open="${open}" data-active="${state.selected.taskId === task.id}">
      <header class="task__head">
        <button class="task__disclose" data-act="toggle-task" data-task-id="${esc(task.id)}" title="${open ? '收起' : '展开'}">${icon('chevronDown', 16)}</button>
        <span class="task__kick">区域 ${String(ti + 1).padStart(2, '0')}</span>
        <h3 class="task__name">${esc(task.name || '未命名任务')}</h3>
        <span class="task__count">${enabledNodes} / ${(task.nodes || []).length} 节点</span>
        ${task.retry ? `<span class="chip chip--line" title="任务失败后整任务重试次数">重试 ${task.retry} 次</span>` : ''}
        ${task.enabled === false ? '<span class="chip chip--off">任务已停用</span>' : ''}
        <span class="task__tools">
          <button class="btn btn--ghost btn--icon btn--sm" data-act="run-task" data-task-id="${esc(task.id)}" title="从这个任务开始运行">${icon('play', 13)}</button>
          <button class="btn btn--ghost btn--icon btn--sm" data-act="task-del" data-task-id="${esc(task.id)}" title="删除任务">${icon('trash', 13)}</button>
        </span>
      </header>
      ${open ? `<div class="task__body">
        ${task.preamble ? `<div class="preamble">
            <span class="preamble__label">${icon('code', 12)}任务开头</span>
            <code class="preamble__code">${esc(task.preamble)}</code>
          </div>` : ''}
        ${body}
      </div>` : ''}
    </section>`;
}

function metaStrip(chain, state) {
  const totalNodes = chain.tasks.reduce((n, t) => n + (t.nodes || []).length, 0);
  const runningHere = state.runState?.chainId === chain.id;
  return `
    <div class="meta">
      <div class="meta__item">
        <span class="meta__k">触发方式</span>
        <span class="meta__v">${icon(chain.schedule?.mode === 'manual' ? 'sliders' : 'calendar', 14)}${esc(scheduleText(chain.schedule))}</span>
      </div>
      <div class="meta__item">
        <span class="meta__k">下次运行</span>
        <span class="meta__v num">${chain.next_run ? esc(nextRunLabel(chain.next_run)) : '不排期'}</span>
      </div>
      <div class="meta__item">
        <span class="meta__k">结构</span>
        <span class="meta__v num">${chain.tasks.length} 任务 · ${totalNodes} 节点</span>
      </div>
      <div class="meta__item">
        <span class="meta__k">版本</span>
        <span class="meta__v num">rev ${chain.rev ?? 0} <span class="hint">${esc((chain.updated_at || '').slice(5, 16).replace('T', ' '))}</span></span>
      </div>
      <div class="meta__spacer"></div>
      ${state.dirty ? `<span class="chip chip--accent">${icon('dot', 10)}未保存</span>` : ''}
      ${state.readonly ? `<span class="chip chip--warn">${icon('eye', 11)}只读模式</span>` : ''}
      ${runningHere ? `<span class="meta__note">${icon('info', 12)}当前这次运行用的是启动时的版本，改动下次生效</span>` : ''}
    </div>`;
}

export function renderCanvas(state) {
  const chain = state.chain;
  if (state.offline) {
    return `<div class="empty">
      ${icon('offline', 40, 'empty__icon')}
      <span class="empty__title">后端没有运行</span>
      <span class="empty__desc">前端不会自己去拉后端（关掉前端不该影响正在挂机的链）。<br>到仓库根目录跑 <code>python main.py</code> 起后端，这边会自动接上；也可以先用演示数据看界面。</span>
      <div style="display:flex;gap:8px">
        <button class="btn btn--primary" data-act="retry-connect">${icon('refresh', 15)} 重新连接</button>
        <button class="btn" data-act="use-demo">${icon('eye', 15)} 用演示数据</button>
      </div>
      <span class="hint">连上之后这里会变成「选一条链，或者新建一条」。</span>
    </div>`;
  }
  if (!chain) {
    return `<div class="empty">
      ${icon('flow', 40, 'empty__icon')}
      <span class="empty__title">选一条链，或者新建一条</span>
      <span class="empty__desc">左边是磁盘上的任务链。链 = 任务 → 节点，节点就是一段 Python，跑起来之后这里会实时显示状态。</span>
      <button class="btn btn--primary" data-act="new-chain">${icon('plus', 16)} 新建任务链</button>
    </div>`;
  }

  const structure = chain.tasks.map((t) => `${t.id}:${(t.nodes || []).length}`).join('|');
  return `<div class="main__scroll" data-scroll-key="${esc(chain.id + ':' + structure)}">
    ${metaStrip(chain, state)}
    ${chain.tasks.length
      ? chain.tasks.map((t, i) => taskSection(chain, t, i, state)).join('')
      : `<div class="empty">
          <span class="empty__title">这条链还没有任务</span>
          <span class="empty__desc">任务 = 一个区域 = 一级函数；节点是区域里按顺序执行的小函数。</span>
          <button class="btn" data-act="add-task">${icon('plus', 15)} 添加第一个任务</button>
        </div>`}
    <button class="btn btn--ghost" data-act="add-task" style="margin-top:4px">${icon('plus', 15)} 添加任务</button>
  </div>`;
}

export function renderScheduleSummary(chain) {
  const time = chain.next_run ? hhmm(chain.next_run) : '—';
  return `${scheduleText(chain.schedule)} · 下次 ${time}`;
}

export const SCHEDULE_MODES = SCHEDULE_TEXT;
