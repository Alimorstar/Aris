/* ============================================================================
   右栏：检查器。三个页签——节点 / 链 / 检查。
   表单统一走 data-bind="tasks.0.nodes.1.name"，由 app.js 写回 draft。
   ========================================================================= */

import { icon } from './icons.js';
import { esc, shortId, dateTime } from './util.js';

const lineCount = (text) => Math.max(1, String(text || '').split('\n').length);

function field(label, control, hint = '') {
  return `<div class="field">
    <div class="field__label"><span>${esc(label)}</span>${hint ? `<span class="hint">${esc(hint)}</span>` : ''}</div>
    ${control}
  </div>`;
}

function switchRow(title, desc, path, checked, disabled = false) {
  return `<div class="switch-row">
    <div class="switch-row__text">
      <div class="switch-row__title">${esc(title)}</div>
      ${desc ? `<div class="switch-row__desc">${esc(desc)}</div>` : ''}
    </div>
    <button class="sw" role="switch" aria-checked="${checked ? 'true' : 'false'}"
            data-act="toggle-bool" data-bind="${esc(path)}" ${disabled ? 'disabled' : ''}></button>
  </div>`;
}

function nodeSelect(path, task, value, emptyLabel) {
  const opts = [`<option value="" ${!value ? 'selected' : ''}>${esc(emptyLabel)}</option>`];
  (task.nodes || []).forEach((n) => {
    opts.push(`<option value="${esc(n.id)}" ${value === n.id ? 'selected' : ''}>${esc(n.name || shortId(n.id))}${n.enabled === false ? '（已停用）' : ''}</option>`);
  });
  return `<select class="select" data-bind="${esc(path)}" data-type="text">${opts.join('')}</select>`;
}

function codeEditor(node, state, kind, value, path) {
  const check = state.nodeChecks?.[node?.id] || null;
  const counts = lineCount(value);
  const gutter = Array.from({ length: counts }, (_, i) => i + 1).join('\n');
  const status = check?.pending
    ? `<span class="code__status">${icon('refresh', 12, 'spin')}检查中</span>`
    : check
      ? check.ok
        ? `<span class="code__status" data-ok="true">${icon('check', 12)}语法通过</span>`
        : `<span class="code__status" data-ok="false">${icon('alert', 12)}语法错误</span>`
      : `<span class="code__status">${icon('info', 12)}未检查</span>`;
  return `<div class="code">
    <div class="code__head">
      <span>${kind === 'node' ? 'python · 节点函数体' : 'python · 链级作用域'}</span>
      <span class="grow"></span>
      ${status}
      <button class="btn btn--ghost btn--sm" data-act="check-code" data-node-id="${esc(node?.id || '')}" data-kind="${kind}" title="${esc('用后端 check_code 查语法')}">检查</button>
    </div>
    <div class="code__wrap">
      <pre class="code__gutter num">${gutter}</pre>
      <textarea class="code__area" spellcheck="false" data-bind="${esc(path)}" data-code="1"
        placeholder="${kind === 'node' ? 'log.info("你好")' : 'import time'}">${esc(value)}</textarea>
    </div>
    ${check && !check.ok && !check.pending ? `<div class="code__err">${esc(check.error)}</div>` : ''}
  </div>`;
}

function nodeTab(state, api) {
  const task = api.currentTask();
  const node = api.currentNode();
  if (!task || !node) {
    return `<div class="empty" style="min-height:300px">
      ${icon('node', 28, 'empty__icon')}
      <span class="empty__title">没有选中的节点</span>
      <span class="empty__desc">点左边画布里任意一个节点卡，这里会显示它的代码和跳转规则。</span>
    </div>`;
  }
  const ti = state.chain.tasks.indexOf(task);
  const ni = task.nodes.indexOf(node);
  const base = `tasks.${ti}.nodes.${ni}`;

  return `
    <div class="group">
      <div class="group__head">节点</div>
      ${field('名称', `<input class="input" data-bind="${base}.name" data-type="text" value="${esc(node.name)}" placeholder="节点名（可用中文）" />`)}
      ${switchRow('启用', '停用的节点运行时会被跳过', `${base}.enabled`, node.enabled !== false)}
      ${switchRow('暴露给控制台', '允许「从这个节点开始」单独跑', `${base}.expose`, !!node.expose)}
    </div>

    <div class="group">
      <div class="group__head">失败与跳转</div>
      ${field('失败之后', `<div class="seg" role="group" aria-label="失败后行为">
        <button class="seg__item" data-act="set-enum" data-bind="${base}.on_fail" data-value="next" aria-pressed="${node.on_fail !== 'task'}">试下一个节点</button>
        <button class="seg__item" data-act="set-enum" data-bind="${base}.on_fail" data-value="task" aria-pressed="${node.on_fail === 'task'}">放弃整个任务</button>
      </div>`, 'abort() 总是放弃整个任务')}
      ${field('成功后跳转', nodeSelect(`${base}.next`, task, node.next, '按顺序往下走'), '留空 = 下一个节点')}
      ${field('失败后跳转', nodeSelect(`${base}.on_error`, task, node.on_error, '不跳转（走上面的失败策略）'))}
      ${field('最多访问次数', `<input class="input num" type="number" min="1" step="1" data-bind="${base}.max_visits" data-type="num" value="${Number(node.max_visits) || 100}" />`, '环的兜底保险')}
    </div>

    <div class="group">
      <div class="group__head">代码</div>
      ${codeEditor(node, state, 'node', node.code || '', `${base}.code`)}
      <div style="display:flex;gap:6px;margin-top:8px">
        <button class="btn btn--sm" data-act="node-expose-run" ${node.expose ? '' : 'disabled title="先勾选「暴露给控制台」"'}>${icon('play', 12)} 从此节点开始跑</button>
        <button class="btn btn--sm" data-act="node-dup">${icon('copy', 12)} 复制</button>
        <button class="btn btn--sm btn--danger" data-act="node-del">${icon('trash', 12)} 删除</button>
      </div>
    </div>

    <div class="group">
      <div class="group__head">标识</div>
      <div class="hint" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <code style="font-family:var(--mono);font-size:10px;color:var(--text-dim)">${esc(node.id)}</code>
        <button class="btn btn--ghost btn--icon btn--sm" data-act="copy-id" data-value="${esc(node.id)}" title="复制节点 id">${icon('copy', 12)}</button>
      </div>
      <div class="hint" style="margin-top:4px">跳转存的是节点 id，改名不断链；新节点的 id 留空，存盘时由后端补。</div>
    </div>`;
}

function chainTab(state) {
  const c = state.chain;
  const s = c.schedule || { mode: 'manual' };
  const modeBtn = (mode, label) =>
    `<button class="seg__item" data-act="set-enum" data-bind="schedule.mode" data-value="${mode}" aria-pressed="${s.mode === mode}">${esc(label)}</button>`;

  let params = '';
  if (s.mode === 'daily') {
    params = field('每天的时刻', `<input class="input num" data-bind="schedule.times" data-type="text" value="${esc((s.times || []).join(', '))}" placeholder="09:00, 21:30" />`, '多个用逗号隔开');
  } else if (s.mode === 'interval') {
    params = field('间隔（小时）', `<input class="input num" type="number" min="0.25" step="0.25" data-bind="schedule.every_hours" data-type="num" value="${Number(s.every_hours) || 0}" />`, '支持小数，如 0.5');
  } else if (s.mode === 'once') {
    params = field('执行时刻', `<input class="input num" type="datetime-local" data-bind="schedule.at" data-type="iso" value="${esc((s.at || '').slice(0, 16))}" />`, '跑完不再排');
  }

  return `
    <div class="group">
      <div class="group__head">基本信息</div>
      ${field('链名', `<input class="input" data-bind="name" data-type="text" value="${esc(c.name)}" data-name-input="1" />`)}
      ${switchRow('启用', '停用后调度器不再触发它', 'enabled', c.enabled !== false)}
      ${field('类型', `<div class="seg">
        <button class="seg__item" data-act="set-enum" data-bind="kind" data-value="normal" aria-pressed="${c.kind !== 'temp'}">正常链</button>
        <button class="seg__item" data-act="set-enum" data-bind="kind" data-value="temp" aria-pressed="${c.kind === 'temp'}">临时链</button>
      </div>`, '临时链跑成功后自动清理')}
    </div>

    <div class="group">
      <div class="group__head">调度</div>
      <div class="seg" role="group" aria-label="调度模式" style="width:100%">
        ${modeBtn('manual', '手动')}${modeBtn('daily', '每天')}${modeBtn('interval', '间隔')}${modeBtn('once', '单次')}
      </div>
      <div style="height:10px"></div>
      ${params}
      ${field('下次运行（权威字段）', `<input class="input num" type="datetime-local" data-bind="next_run" data-type="iso" value="${esc((c.next_run || '').slice(0, 16))}" />
        <div class="hint" style="margin-top:4px">调度器只认这个字段。改了调度模式，后端会按新规则重算；这里手填就以你填的为准。</div>`)}
      <div class="hint">${icon('clock', 11)} ${esc(c.next_run ? dateTime(c.next_run) : '当前不排期')}</div>
    </div>

    <div class="group">
      <div class="group__head">链级代码</div>
      ${codeEditor(null, state, 'chain', c.preamble || '', 'preamble')}
      <div class="hint" style="margin-top:6px">在这里 import 的库、声明的变量，所有任务和节点都能直接用（最后一个节点里用 global 改）。</div>
    </div>

    <div class="group">
      <div class="group__head">危险区</div>
      <button class="btn btn--danger" style="width:100%" data-act="delete-chain" ${state.isNew ? 'disabled' : ''}>
        ${icon('trash', 14)} 删除这条链（进回收站）
      </button>
      <div class="hint" style="margin-top:6px">id <code style="font-family:var(--mono)">${esc(c.id || '（存盘时后端生成）')}</code> · rev ${c.rev ?? 0}</div>
    </div>`;
}

function checksTab(state) {
  const { errors = [], warnings = [] } = state.validation || {};
  const nodeChecks = Object.entries(state.nodeChecks || {}).filter(([, v]) => v && !v.pending && !v.ok);
  const items = [
    ...errors.map((e) => ({ sev: 'error', ...e })),
    ...warnings.map((w) => ({ sev: 'warn', ...w })),
  ];
  const nodeIssues = nodeChecks.map(([id, v]) => {
    const node = state.chain?.tasks.flatMap((t) => t.nodes).find((n) => n.id === id);
    return { sev: 'error', where: `节点「${node?.name || shortId(id)}」`, message: `语法检查：${v.error}` };
  });
  const all = [...items, ...nodeIssues];

  const head = `
    <div class="group">
      <div class="group__head">校验结果</div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">
        <span class="chip ${errors.length ? 'chip--fail' : 'chip--ok'}">${icon(errors.length ? 'alert' : 'check', 11)}${errors.length} 个结构错误</span>
        <span class="chip ${warnings.length ? 'chip--warn' : 'chip--ok'}">${icon('info', 11)}${warnings.length} 条提醒</span>
        <span class="chip chip--line">${icon('code', 11)}${nodeChecks.length} 个语法问题</span>
      </div>
      <button class="btn btn--sm" style="width:100%" data-act="validate">${icon('refresh', 13)} 用后端重新校验</button>
      <div class="hint" style="margin-top:6px">校验只有后端一份（validate_chain / check_code）。结构错拦住存盘；语法错可以存，运行时那个节点会变成 raise。</div>
    </div>`;

  const list = all.length
    ? `<div class="checks">${all
        .map((it) => `<div class="check" data-sev="${it.sev}">
          <span class="check__icon">${icon(it.sev === 'error' ? 'alert' : 'info', 13)}</span>
          <span>
            <div class="check__where">${esc(it.where || '链')}</div>
            <div class="check__msg">${esc(it.message)}</div>
          </span>
        </div>`)
        .join('')}</div>`
    : `<div class="check" data-sev="ok" style="border-color:var(--st-ok-line);background:var(--st-ok-soft)">
        <span class="check__icon" style="color:var(--st-ok)">${icon('check', 13)}</span>
        <span><div class="check__msg">没发现问题，可以存盘运行。</div></span>
      </div>`;

  return head + `<div class="group"><div class="group__head">明细</div>${list}</div>`;
}

export function renderInspector(state, api) {
  const tab = state.inspTab;
  const { errors = [], warnings = [] } = state.validation || {};
  const body = tab === 'node' ? nodeTab(state, api) : tab === 'chain' ? chainTab(state) : checksTab(state);

  return `
    <div class="insp__tabs" role="tablist">
      <button class="tab" role="tab" data-act="insp-tab" data-tab="node" aria-selected="${tab === 'node'}">
        ${icon('node', 14)} 节点
      </button>
      <button class="tab" role="tab" data-act="insp-tab" data-tab="chain" aria-selected="${tab === 'chain'}">
        ${icon('chain', 14)} 链
      </button>
      <button class="tab" role="tab" data-act="insp-tab" data-tab="checks" aria-selected="${tab === 'checks'}">
        ${icon('alert', 14)} 检查
        ${errors.length ? `<span class="tab__count" data-tone="err">${errors.length}</span>` : warnings.length ? `<span class="tab__count" data-tone="warn">${warnings.length}</span>` : ''}
      </button>
      <span class="stretch"></span>
      ${state.readonly ? `<span class="chip chip--warn" title="后端 ipc.allow_write=false">只读</span>` : ''}
    </div>
    <div class="insp__body">${body}</div>`;
}
