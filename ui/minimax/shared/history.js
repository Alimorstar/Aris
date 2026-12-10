/* Aris UI · 运行历史
 *
 * 整链结果以记录里的 `status` 为准 —— **不能用最后一个节点的 ok 推断整链成功**（doc/23 §6）。
 * 每条记录可以展开看「任务 → 节点」两级结果与耗时。
 */
(function (g) {
  'use strict';

  var D = g.ArisDom;
  var W = g.ArisWidgets;
  var F = g.ArisFmt;
  var I = g.ArisIcons;

  var TRIGGER_TEXT = { ui: '前端', cli: '命令行', mcp: 'AI 客户端', scheduler: '调度器', manual: '手动' };

  function create(store) {
    var st = store.state;
    var expanded = {};
    var list = D.h('div', { class: 'hv-list' });
    var countEl = D.h('span', { class: 'hv-count' });

    var scope = W.select({
      value: st.historyScope,
      options: [
        { value: 'all', label: '全部链' },
        { value: 'selected', label: '只看当前链' }
      ],
      onChange: function (v) { store.setHistoryScope(v); }
    });

    var bar = D.h('div', { class: 'hv-bar' },
      I.el('history', 15),
      D.h('span', { class: 'hv-title' }, '运行历史'),
      countEl,
      D.h('div', { class: 'lv-flex' }),
      scope,
      W.btn({ icon: 'refresh', tone: 'ghost', size: 'sm', title: '重新拉取', onClick: function () { store.loadHistory(); } })
    );

    var el = D.h('div', { class: 'hv' }, bar, list);

    function detail(rec) {
      var box = D.h('div', { class: 'hv-detail' });
      if (rec.error) {
        box.appendChild(W.banner({ tone: 'fail', text: '整链错误：' + rec.error }));
      }
      (rec.tasks || []).forEach(function (task) {
        var row = D.h('div', { class: 'hv-task' },
          W.dot(F.stateTone(task.status), task.status),
          D.h('span', { class: 'hv-task-name' }, task.task_name || task.task_id),
          W.chip({ label: F.stateText(task.status), tone: F.stateTone(task.status) }),
          task.attempts > 1 ? W.chip({ label: '第 ' + task.attempts + ' 次', tone: 'warn' }) : null,
          D.h('span', { class: 'hv-ms' },
            F.fmtDuration(((task.finished || 0) - (task.started || 0)) * 1000))
        );
        box.appendChild(row);
        (task.nodes || []).forEach(function (node) {
          box.appendChild(D.h('div', { class: 'hv-node' },
            W.dot(F.stateTone(node.status), node.status),
            D.h('span', { class: 'hv-node-name' }, node.node_name || node.node_id),
            D.h('span', { class: 'hv-node-state' }, F.stateText(node.status)),
            node.error ? D.h('span', { class: 'hv-node-err' }, node.error) : null,
            D.h('span', { class: 'hv-ms' }, F.fmtDuration(node.ms))
          ));
        });
      });
      return box;
    }

    function item(rec) {
      var open = !!expanded[rec.run_id];
      var head = D.h('button', {
        type: 'button',
        class: 'hv-head' + (open ? ' is-open' : ''),
        'aria-expanded': open ? 'true' : 'false',
        onclick: function () {
          expanded[rec.run_id] = !expanded[rec.run_id];
          draw();
        }
      },
        I.el(open ? 'chevron-down' : 'chevron-right', 13),
        W.dot(F.stateTone(rec.status), rec.status),
        D.h('span', { class: 'hv-when' }, F.fmtDateTime(rec.finished_iso || rec.finished, { seconds: true })),
        D.h('span', { class: 'hv-chain' }, rec.chain_name || rec.chain_id),
        W.chip({ label: F.stateText(rec.status), tone: F.stateTone(rec.status) }),
        W.chip({ label: TRIGGER_TEXT[rec.trigger] || rec.trigger || '未知来源', tone: 'idle' }),
        D.h('span', { class: 'hv-ms' },
          F.fmtDuration(((rec.finished || 0) - (rec.started || 0)) * 1000))
      );
      var box = D.h('div', { class: 'hv-item' }, head);
      if (open) { box.appendChild(detail(rec)); }
      return box;
    }

    function draw() {
      var items = st.history || [];
      countEl.textContent = items.length + ' 条';
      D.clear(list);
      if (!items.length) {
        list.appendChild(W.empty({
          icon: 'history', title: '还没有运行记录',
          text: '点「运行」触发一次，或者等调度器到点自动跑'
        }));
        return;
      }
      items.forEach(function (rec) { list.appendChild(item(rec)); });
    }

    var unsub = store.subscribe(function (state, keys) {
      if (keys.indexOf('history') < 0) { return; }
      draw();
    });

    draw();

    return { el: el, refresh: draw, destroy: function () { unsub(); } };
  }

  g.ArisHistory = { create: create };
}(window));
