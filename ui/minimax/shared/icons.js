/* Aris UI · 图标集（全矢量）
 *
 * 规范（详见 doc/24-前端设计规范.md §6）：
 *   - 24×24 栅格，1.75 描边，round 端点与拐角；
 *   - 只用 currentColor，颜色跟着文字走 —— 主题切换零成本；
 *   - 纯描边，不填色（实心语义用 CSS 的状态圆点表达）；
 *   - 新增图标：先在这里加，名字用「动词-名词」小写短横线，禁止用 emoji 顶替。
 */
(function (g) {
  'use strict';

  var P = {
    /* —— 动作 —— */
    'play': '<path d="M7 5v14l12-7z"/>',
    'stop': '<rect x="6" y="6" width="12" height="12" rx="2.5"/>',
    'save': '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><path d="M8 20v-6h8v6"/>',
    'refresh': '<path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4v5h-5"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'trash': '<path d="M4 7h16"/><path d="M9 7V5h6v2"/><path d="M6 7l1 12h10l1-12"/><path d="M10 11v6M14 11v6"/>',
    'search': '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6"/>',
    'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    'close': '<path d="M6 6l12 12M18 6L6 18"/>',
    'edit': '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M14 6l4 4"/>',
    'copy': '<rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M5 15V5h10"/>',
    'undo': '<path d="M9 14L4 9l5-5"/><path d="M4 9h9a6 6 0 0 1 0 12h-3"/>',
    'filter': '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>',
    'more': '<path d="M6 12h.01M12 12h.01M18 12h.01"/>',
    'arrow-right': '<path d="M5 12h14M13 6l6 6-6 6"/>',
    'chevron-right': '<path d="M9 6l6 6-6 6"/>',
    'chevron-down': '<path d="M6 9l6 6 6-6"/>',
    'chevron-up': '<path d="M6 15l6-6 6 6"/>',
    'collapse': '<path d="M5 9l7-5 7 5M5 15l7 5 7-5"/>',
    'panel-right': '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M15 4v16"/>',
    'zoom-in': '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6M11 8v6M8 11h6"/>',
    'zoom-out': '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6M8 11h6"/>',
    'fit': '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',

    /* —— 调度 —— */
    'hand': '<path d="M8 12V6a1.6 1.6 0 0 1 3.2 0v5"/><path d="M11.2 11V4.6a1.6 1.6 0 0 1 3.2 0V11"/><path d="M14.4 11.5V7a1.6 1.6 0 0 1 3.2 0v8a6 6 0 0 1-6 6h-.6a6 6 0 0 1-4.6-2.2L4.6 15.6a1.7 1.7 0 0 1 2.5-2.3L8 14.4"/>',
    'calendar': '<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M8 3v4M16 3v4"/>',
    'repeat': '<path d="M4 9V7.5A2.5 2.5 0 0 1 6.5 5H18l-3-3"/><path d="M20 15v1.5a2.5 2.5 0 0 1-2.5 2.5H6l3 3"/>',
    'flag': '<path d="M6 21V4"/><path d="M6 4h11l-2 4 2 4H6"/>',
    'clock': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'loop': '<path d="M4 12a8 8 0 0 1 13.7-5.7"/><path d="M20 12a8 8 0 0 1-13.7 5.7"/><path d="M18 3.5v4h-4M6 20.5v-4h4"/>',

    /* —— 层级：链 / 任务 / 节点 —— */
    'chain': '<path d="M12 3l8 4.5-8 4.5-8-4.5z"/><path d="M4 12l8 4.5 8-4.5"/><path d="M4 16.5l8 4.5 8-4.5"/>',
    'task': '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M4 9.5h16"/>',
    'node': '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.5"/>',
    'temp': '<path d="M7 3h10M7 21h10"/><path d="M8 3c0 4.5 8 5 8 9s-8 4.5-8 9"/><path d="M16 3c0 4.5-8 5-8 9s8 4.5 8 9"/>',
    'code': '<path d="M9 8l-5 4 5 4"/><path d="M15 8l5 4-5 4"/><path d="M13.5 6l-3 12"/>',
    'jump': '<path d="M10.5 13.5a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M13.5 10.5a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',

    /* —— 状态 —— */
    'ok': '<circle cx="12" cy="12" r="8.5"/><path d="M8.2 12.3l2.6 2.6 5-5.2"/>',
    'fail': '<circle cx="12" cy="12" r="8.5"/><path d="M9 9l6 6M15 9l-6 6"/>',
    'abort': '<path d="M12 4l9 16H3z"/><path d="M12 10v4"/><path d="M12 17.2v.3"/>',
    'warn': '<path d="M12 4l9 16H3z"/><path d="M12 10v4"/><path d="M12 17.2v.3"/>',
    'info': '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5"/><path d="M12 7.6v.3"/>',
    'stopped': '<circle cx="12" cy="12" r="8.5"/><path d="M9 12h6"/>',
    'running': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'eye': '<path d="M2.5 12S6 6.5 12 6.5 21.5 12 21.5 12 18 17.5 12 17.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    'lock': '<rect x="5" y="11" width="14" height="9" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    'plug': '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v3"/>',
    'offline': '<path d="M4 4l16 16"/><path d="M9 3v5M15 3v5"/><path d="M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v3"/>',

    /* —— 面板 —— */
    'terminal': '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 9.5l2.8 2.8L7 15"/><path d="M12.5 15H17"/>',
    'history': '<path d="M4 12a8 8 0 1 0 2.6-5.9"/><path d="M4 4v5h5"/><path d="M12 8v4l3 2"/>',
    'flow': '<rect x="3" y="4" width="7" height="6" rx="2"/><rect x="14" y="14" width="7" height="6" rx="2"/><path d="M10 7h2.5a2 2 0 0 1 2 2v3"/>',
    'sliders': '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    'list': '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M4 6h.01M4 12h.01M4 18h.01"/>',
    'grid': '<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>',
    'folder': '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h3.6l2 2.2h7.4A2.5 2.5 0 0 1 21 9.7v7.8a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/>',
    'bell': '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
    'external': '<path d="M14 4h6v6"/><path d="M20 4l-8.5 8.5"/><path d="M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
    'doc': '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h6"/>'
  };

  var SIZE_DEFAULT = 16;

  function markup(name, size) {
    var body = P[name];
    if (!body) { body = P['node']; }
    var px = size || SIZE_DEFAULT;
    return '<svg class="ic ic-' + name + '" width="' + px + '" height="' + px + '" ' +
      'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      body + '</svg>';
  }

  /** 返回 SVG 字符串（只用于 innerHTML）。 */
  function icon(name, size) { return markup(name, size); }

  /** 返回包着图标的 <span class="ic-wrap">，方便做点击区与对齐。 */
  function el(name, size, cls) {
    var span = document.createElement('span');
    span.className = 'ic-wrap' + (cls ? ' ' + cls : '');
    span.innerHTML = markup(name, size);
    return span;
  }

  g.ArisIcons = { icon: icon, el: el, names: Object.keys(P) };
}(window));
