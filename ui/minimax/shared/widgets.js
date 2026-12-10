/* Aris UI · 原子组件（两套皮肤共用 markup，样式各写各的）
 *
 * class 契约（皮肤 CSS 必须实现，设计规范 §5 有完整清单）：
 *   .btn [.btn-primary|.btn-ghost|.btn-danger] [.btn-sm] [.btn-icon] [.is-active]
 *   .chip [.tone-run|.tone-ok|.tone-fail|.tone-warn|.tone-idle]
 *   .dot  [.tone-*]                     状态圆点（和文字双编码，色盲友好）
 *   .banner [.banner-info|warn|fail|ok]
 *   .f-field / .f-label / .f-hint / .f-row
 *   .f-input / .f-select / .f-switch
 *   .empty
 */
(function (g) {
  'use strict';

  var D = g.ArisDom;
  var I = g.ArisIcons;

  /** 按钮。opts: {label, icon, tone, size, onClick, disabled, title, active, iconOnly} */
  function btn(opts) {
    opts = opts || {};
    var cls = 'btn';
    if (opts.tone === 'primary') { cls += ' btn-primary'; }
    if (opts.tone === 'danger') { cls += ' btn-danger'; }
    if (opts.tone === 'ghost') { cls += ' btn-ghost'; }
    if (opts.size === 'sm') { cls += ' btn-sm'; }
    if (opts.iconOnly || !opts.label) { cls += ' btn-icon'; }
    if (opts.active) { cls += ' is-active'; }

    var el = D.h('button', {
      type: 'button',
      class: cls,
      title: opts.title || opts.label || '',
      'aria-label': opts.label || opts.title || ''
    });
    if (opts.disabled) { el.disabled = true; }
    if (opts.icon) { el.appendChild(I.el(opts.icon, opts.size === 'sm' ? 14 : 16)); }
    if (opts.label) { el.appendChild(D.h('span', { class: 'btn-label' }, opts.label)); }
    if (opts.onClick) { el.addEventListener('click', opts.onClick); }
    return el;
  }

  /** 胶囊标签。opts: {label, icon, tone, title, onClick} */
  function chip(opts) {
    opts = opts || {};
    var cls = 'chip' + (opts.tone ? ' tone-' + opts.tone : '');
    var el = D.h(opts.onClick ? 'button' : 'span', {
      class: cls,
      title: opts.title || ''
    });
    if (opts.onClick) {
      el.setAttribute('type', 'button');
      el.addEventListener('click', opts.onClick);
    }
    if (opts.icon) { el.appendChild(I.el(opts.icon, 13)); }
    el.appendChild(D.h('span', null, opts.label || ''));
    return el;
  }

  /** 状态圆点：颜色 + 形状（run 带脉冲），不单靠颜色传达状态。 */
  function dot(tone, state) {
    var cls = 'dot tone-' + (tone || 'idle');
    if (state === 'running') { cls += ' is-pulse'; }
    return D.h('span', { class: cls, 'aria-hidden': 'true' });
  }

  /** 提示条。opts: {text, tone, icon, actions:[Element]} */
  function banner(opts) {
    opts = opts || {};
    var tone = opts.tone || 'info';
    var el = D.h('div', { class: 'banner banner-' + tone, role: tone === 'fail' ? 'alert' : 'status' });
    el.appendChild(I.el(opts.icon || (tone === 'fail' ? 'fail' : (tone === 'warn' ? 'warn' : (tone === 'ok' ? 'ok' : 'info'))), 16));
    el.appendChild(D.h('div', { class: 'banner-text' }, opts.text || ''));
    if (opts.actions && opts.actions.length) {
      el.appendChild(D.h('div', { class: 'banner-actions' }, opts.actions));
    }
    return el;
  }

  /** 表单字段：label + 控件 + 提示。 */
  function field(opts) {
    opts = opts || {};
    var id = 'f-' + Math.random().toString(36).slice(2, 9);
    var label = D.h('label', { class: 'f-label', for: id }, opts.label || '');
    var control = opts.control;
    if (control && control.setAttribute) { control.setAttribute('id', id); }
    var kids = [label, control];
    if (opts.hint) { kids.push(D.h('div', { class: 'f-hint' }, opts.hint)); }
    return D.h('div', { class: 'f-field' + (opts.inline ? ' is-inline' : '') }, kids);
  }

  function input(opts) {
    opts = opts || {};
    var el = D.h('input', {
      class: 'f-input' + (opts.mono ? ' is-mono' : ''),
      type: opts.type || 'text',
      placeholder: opts.placeholder || '',
      value: opts.value === null || opts.value === undefined ? '' : String(opts.value)
    });
    if (opts.disabled) { el.disabled = true; }
    if (opts.min !== undefined) { el.setAttribute('min', opts.min); }
    if (opts.max !== undefined) { el.setAttribute('max', opts.max); }
    if (opts.step !== undefined) { el.setAttribute('step', opts.step); }
    if (opts.title) { el.setAttribute('title', opts.title); }
    if (opts.onInput) { el.addEventListener('input', function () { opts.onInput(el.value, el); }); }
    if (opts.onChange) { el.addEventListener('change', function () { opts.onChange(el.value, el); }); }
    return el;
  }

  /** options: [{value, label, disabled}] */
  function select(opts) {
    opts = opts || {};
    var el = D.h('select', { class: 'f-select' });
    (opts.options || []).forEach(function (o) {
      var opt = D.h('option', { value: o.value === null || o.value === undefined ? '' : String(o.value) }, o.label);
      if (o.disabled) { opt.disabled = true; }
      el.appendChild(opt);
    });
    var want = opts.value === null || opts.value === undefined ? '' : String(opts.value);
    el.value = want;
    if (el.value !== want && (opts.options || []).length) {
      // 值不在选项里（外部数据 / 未来字段）：补一个只读项，别静默改掉用户的值
      var extra = D.h('option', { value: want }, want + '（未知）');
      el.appendChild(extra);
      el.value = want;
    }
    if (opts.disabled) { el.disabled = true; }
    if (opts.onChange) { el.addEventListener('change', function () { opts.onChange(el.value); }); }
    return el;
  }

  /** 开关。opts: {checked, label, hint, disabled, onChange} */
  function toggle(opts) {
    opts = opts || {};
    var box = D.h('input', { type: 'checkbox', class: 'f-switch-input' });
    box.checked = !!opts.checked;
    if (opts.disabled) { box.disabled = true; }
    if (opts.onChange) { box.addEventListener('change', function () { opts.onChange(box.checked); }); }
    var el = D.h('label', { class: 'f-switch' + (opts.disabled ? ' is-disabled' : '') },
      box,
      D.h('span', { class: 'f-switch-track' }, D.h('span', { class: 'f-switch-thumb' })),
      D.h('span', { class: 'f-switch-text' },
        D.h('span', { class: 'f-switch-label' }, opts.label || ''),
        opts.hint ? D.h('span', { class: 'f-hint' }, opts.hint) : null)
    );
    return el;
  }

  /** 空状态。opts: {icon, title, text, action} */
  function empty(opts) {
    opts = opts || {};
    return D.h('div', { class: 'empty' },
      I.el(opts.icon || 'chain', 28, 'empty-icon'),
      D.h('div', { class: 'empty-title' }, opts.title || '这里还没有东西'),
      opts.text ? D.h('div', { class: 'empty-text' }, opts.text) : null,
      opts.action || null
    );
  }

  /** 小节标题 + 右侧动作。 */
  function sectionTitle(text, actions, icon) {
    return D.h('div', { class: 'sec-title' },
      icon ? I.el(icon, 14) : null,
      D.h('span', null, text),
      actions ? D.h('div', { class: 'sec-actions' }, actions) : null
    );
  }

  g.ArisWidgets = {
    btn: btn,
    chip: chip,
    dot: dot,
    banner: banner,
    field: field,
    input: input,
    select: select,
    toggle: toggle,
    empty: empty,
    sectionTitle: sectionTitle
  };
}(window));
