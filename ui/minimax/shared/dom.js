/* Aris UI · DOM 小工具
 *
 * 无依赖、无构建：双击 index.html 就能跑（file:// 下 ES module 会被 CORS 拦，
 * 所以全项目统一用经典脚本 + window.Aris* 命名空间）。
 *
 * 约定：
 *   - h('div', {class:'x', onclick:fn}, child, '文本', [更多])
 *   - 文本一律走 textContent，用户内容（链名 / 节点名 / 日志）永远不进 innerHTML。
 *   - 只有 icons.js 里的图标字符串允许走 html 属性。
 */
(function (g) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';

  function applyAttrs(el, attrs) {
    if (!attrs) { return; }
    Object.keys(attrs).forEach(function (key) {
      var v = attrs[key];
      if (v === null || v === undefined || v === false) { return; }
      if (key === 'class') {
        el.setAttribute('class', v);
      } else if (key === 'style') {
        if (typeof v === 'string') {
          el.setAttribute('style', v);
        } else {
          Object.keys(v).forEach(function (p) { el.style[p] = v[p]; });
        }
      } else if (key === 'dataset') {
        Object.keys(v).forEach(function (p) { el.dataset[p] = v[p]; });
      } else if (key === 'html') {
        el.innerHTML = v;                       // 仅限可信内容（图标）
      } else if (key.slice(0, 2) === 'on' && typeof v === 'function') {
        el.addEventListener(key.slice(2), v);
      } else if (v === true) {
        el.setAttribute(key, '');
      } else {
        el.setAttribute(key, String(v));
      }
    });
  }

  function appendKids(el, kids) {
    for (var i = 0; i < kids.length; i++) {
      var kid = kids[i];
      if (kid === null || kid === undefined || kid === false) { continue; }
      if (Array.isArray(kid)) {
        appendKids(el, kid);
      } else if (kid instanceof Node) {
        el.appendChild(kid);
      } else {
        el.appendChild(document.createTextNode(String(kid)));
      }
    }
  }

  /** HTML 元素工厂。 */
  function h(tag, attrs) {
    var el = document.createElement(tag);
    applyAttrs(el, attrs);
    appendKids(el, Array.prototype.slice.call(arguments, 2));
    return el;
  }

  /** SVG 元素工厂。 */
  function s(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    applyAttrs(el, attrs);
    appendKids(el, Array.prototype.slice.call(arguments, 2));
    return el;
  }

  function frag() {
    var f = document.createDocumentFragment();
    appendKids(f, Array.prototype.slice.call(arguments));
    return f;
  }

  function clear(el) {
    while (el && el.firstChild) { el.removeChild(el.firstChild); }
    return el;
  }

  function esc(text) {
    return String(text === null || text === undefined ? '' : text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  /** 防抖：编辑器边改边校验用。 */
  function debounce(fn, wait) {
    var timer = null;
    return function () {
      var args = arguments;
      var self = this;
      if (timer) { clearTimeout(timer); }
      timer = setTimeout(function () { timer = null; fn.apply(self, args); }, wait);
    };
  }

  g.ArisDom = { h: h, s: s, frag: frag, clear: clear, esc: esc, debounce: debounce };
}(window));
