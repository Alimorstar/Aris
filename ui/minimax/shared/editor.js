/* Aris UI · 代码编辑器（轻量，可替换）
 *
 * doc/23 定的是 CodeMirror 6（不用 Monaco）。这里给的是**零依赖兜底**：
 * 行号 + Tab/Shift+Tab 缩进 + 错误行标记 + Ctrl+S，够编辑节点代码用，
 * 而且双击 index.html 就能跑（CDN 版本在离线环境会白屏）。
 *
 * 换成 CodeMirror 6 时只要保持这个接口：
 *   create(container, {value, onChange, onSave, readOnly, placeholder})
 *     → {el, getValue, setValue, setError, clearError, focus, destroy}
 * 皮肤只依赖 .ed / .ed-gutter / .ed-area 这三个 class。
 */
(function (g) {
  'use strict';

  var INDENT = '    ';

  function create(container, opts) {
    opts = opts || {};
    var D = g.ArisDom;
    var gutter = D.h('div', { class: 'ed-gutter', 'aria-hidden': 'true' });
    var area = D.h('textarea', {
      class: 'ed-area',
      spellcheck: 'false',
      wrap: 'off',
      placeholder: opts.placeholder || '',
      'aria-label': opts.label || '代码'
    });
    if (opts.readOnly) { area.readOnly = true; }
    var note = D.h('div', { class: 'ed-note' });
    note.hidden = true;
    var wrap = D.h('div', { class: 'ed' + (opts.readOnly ? ' is-readonly' : '') }, gutter, area, note);
    if (container) { container.appendChild(wrap); }

    var errorLine = 0;

    function lineCount(text) {
      var n = 1;
      for (var i = 0; i < text.length; i++) { if (text[i] === '\n') { n++; } }
      return n;
    }

    function syncGutter() {
      var total = lineCount(area.value);
      var html = '';
      for (var i = 1; i <= total; i++) {
        html += '<div class="ed-ln' + (i === errorLine ? ' is-error' : '') + '">' + i + '</div>';
      }
      gutter.innerHTML = html;
      gutter.scrollTop = area.scrollTop;
    }

    function setError(line, message) {
      errorLine = line || 0;
      if (message) {
        note.textContent = message;
        note.hidden = false;
      } else {
        note.hidden = true;
      }
      syncGutter();
    }

    function clearError() { setError(0, ''); }

    function insert(text) {
      var start = area.selectionStart;
      var end = area.selectionEnd;
      var value = area.value;
      area.value = value.slice(0, start) + text + value.slice(end);
      area.selectionStart = area.selectionEnd = start + text.length;
    }

    function indentSelection(outdent) {
      var start = area.selectionStart;
      var end = area.selectionEnd;
      var value = area.value;
      var lineStart = value.lastIndexOf('\n', start - 1) + 1;
      var block = value.slice(lineStart, end);
      var lines = block.split('\n');
      var delta = 0;
      var next = lines.map(function (line, i) {
        if (outdent) {
          if (line.indexOf(INDENT) === 0) { delta -= INDENT.length; return line.slice(INDENT.length); }
          if (line[0] === '\t' || line[0] === ' ') { delta -= 1; return line.slice(1); }
          return line;
        }
        if (i === lines.length - 1 && start === end) { return line; }
        delta += INDENT.length;
        return INDENT + line;
      }).join('\n');
      area.value = value.slice(0, lineStart) + next + value.slice(end);
      area.selectionStart = Math.max(lineStart, start + (outdent ? delta : 0));
      area.selectionEnd = Math.max(lineStart, end + delta);
    }

    area.addEventListener('input', function () {
      if (errorLine) { errorLine = 0; note.hidden = true; }
      syncGutter();
      if (opts.onChange) { opts.onChange(area.value); }
    });

    area.addEventListener('scroll', function () { gutter.scrollTop = area.scrollTop; });

    area.addEventListener('keydown', function (ev) {
      if (ev.key === 'Tab') {
        ev.preventDefault();
        if (area.readOnly) { return; }
        if (ev.shiftKey) { indentSelection(true); }
        else if (area.selectionStart !== area.selectionEnd) { indentSelection(false); }
        else { insert(INDENT); }
        syncGutter();
        if (opts.onChange) { opts.onChange(area.value); }
        return;
      }
      if ((ev.ctrlKey || ev.metaKey) && (ev.key === 's' || ev.key === 'S')) {
        ev.preventDefault();
        if (opts.onSave) { opts.onSave(); }
      }
    });

    syncGutter();

    return {
      el: wrap,
      textarea: area,
      getValue: function () { return area.value; },
      setValue: function (text) {
        area.value = text === null || text === undefined ? '' : String(text);
        clearError();
      },
      setError: setError,
      clearError: clearError,
      setReadOnly: function (flag) {
        area.readOnly = !!flag;
        wrap.classList.toggle('is-readonly', !!flag);
      },
      focus: function () { area.focus(); },
      destroy: function () { if (wrap.parentNode) { wrap.parentNode.removeChild(wrap); } }
    };
  }

  g.ArisEditor = { create: create };
}(window));
