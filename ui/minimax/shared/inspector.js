/* Aris UI · 属性面板（链 / 任务 / 节点）
 *
 * 两套皮肤共用同一份表单，class 契约见 widgets.js 与设计规范 §5。
 * 编辑纪律（doc/23 §4）：
 *   - 标量字段就地改草稿，silent 提交 —— 面板不重画，输入焦点不丢；
 *   - 结构操作（增删任务 / 节点、排序）走 store 的动作，会重画；
 *   - 跳转下拉**显示名字、落库存 id**（改名不断链），只列同一个任务里的节点；
 *   - 校验只问后端（validate_chain / check_code），前端不自己判对错。
 */
(function (g) {
  'use strict';

  var D = g.ArisDom;
  var W = g.ArisWidgets;
  var I = g.ArisIcons;
  var F = g.ArisFmt;

  function toLocalInput(iso) {
    var d = F.parse(iso);
    if (!d) { return ''; }
    return d.getFullYear() + '-' + F.pad2(d.getMonth() + 1) + '-' + F.pad2(d.getDate()) + 'T' +
      F.pad2(d.getHours()) + ':' + F.pad2(d.getMinutes());
  }

  function fromLocalInput(value) {
    return value ? value + ':00' : null;
  }

  function isTimeShape(text) { return /^([01]?\d|2[0-3]):([0-5]\d)$/.test(String(text || '')); }

  /* ------------------------------------------------------------ 校验摘要 */

  function validation(report, opts) {
    opts = opts || {};
    if (!report) { return null; }
    var errors = report.errors || [];
    var warnings = report.warnings || [];
    if (!errors.length && !warnings.length) {
      return W.banner({ tone: 'ok', icon: 'ok', text: '后端校验通过：结构合法，没有警告' });
    }
    var box = D.h('div', { class: 'v-list' });
    if (errors.length) {
      var structural = errors.filter(F.isStructural);
      var soft = errors.filter(function (e) { return !F.isStructural(e); });
      if (structural.length) {
        box.appendChild(W.banner({
          tone: 'fail',
          text: '结构错 ' + structural.length + ' 条 —— 这条链存不进去，后端会回 invalid_chain'
        }));
      }
      if (soft.length) {
        box.appendChild(W.banner({
          tone: 'warn',
          text: '能存，但跑起来会出事 ' + soft.length + ' 条（执行器容错，别的节点照跑）'
        }));
      }
      errors.forEach(function (item) {
        box.appendChild(D.h('div', { class: 'v-item is-error' },
          I.el(F.isStructural(item) ? 'fail' : 'warn', 14),
          D.h('div', null, F.problemText(item))));
      });
    }
    if (warnings.length) {
      if (opts.showWarnings !== false) {
        box.appendChild(D.h('div', { class: 'v-title' }, '警告 ' + warnings.length + ' 条（能跑，但八成不是你要的）'));
        warnings.forEach(function (item) {
          box.appendChild(D.h('div', { class: 'v-item is-warn' },
            I.el('warn', 14),
            D.h('div', null, F.problemText(item))));
        });
      }
    }
    return box;
  }

  /* ------------------------------------------------------------ 面包屑 */

  function head(store, parts) {
    var st = store.state;
    var crumbs = D.h('div', { class: 'ins-crumbs' });
    parts.forEach(function (p, i) {
      if (i) { crumbs.appendChild(I.el('chevron-right', 12, 'crumb-sep')); }
      if (p.onClick) {
        crumbs.appendChild(W.btn({ label: p.label, tone: 'ghost', size: 'sm', onClick: p.onClick }));
      } else {
        crumbs.appendChild(D.h('span', { class: 'crumb is-current' }, p.label));
      }
    });
    return D.h('div', { class: 'ins-head' },
      crumbs,
      D.h('div', { class: 'ins-title' }, parts[parts.length - 1].label),
      st.dirty ? W.chip({ label: '未保存', tone: 'warn', icon: 'edit' }) : null
    );
  }

  function metaRow(label, value, opts) {
    opts = opts || {};
    return D.h('div', { class: 'meta-row' },
      D.h('span', { class: 'meta-key' }, label),
      D.h('span', { class: 'meta-val' + (opts.mono ? ' is-mono' : '') }, value));
  }

  /* ------------------------------------------------------------ 链 */

  function chainPanel(store) {
    var st = store.state;
    var draft = st.draft;
    var ro = st.readonly;
    var box = D.h('div', { class: 'ins-body' });

    box.appendChild(W.field({
      label: '链名',
      control: W.input({
        value: draft.name, disabled: ro, placeholder: '给人看的名字',
        onInput: function (v) { store.patch(function (d) { d.name = v; }, { silent: true }); }
      })
    }));

    box.appendChild(W.toggle({
      checked: draft.enabled !== false,
      disabled: ro,
      label: '启用这条链',
      hint: '停用后调度器不会触发它；手动点「运行」仍然可以跑',
      onChange: function (v) { store.patch(function (d) { d.enabled = v; }, { silent: true }); }
    }));

    box.appendChild(D.h('div', { class: 'meta-box' },
      metaRow('链 id', draft.id || '（保存后由后端生成）', { mono: true }),
      metaRow('修订号 rev', String(draft.rev === undefined ? '—' : draft.rev), { mono: true }),
      metaRow('最后更新', F.fmtDateTime(draft.updated_at, { seconds: true })),
      metaRow('类型', F.kindText(draft.kind))
    ));

    /* —— 调度 —— */
    box.appendChild(W.sectionTitle('调度', null, 'clock'));
    var sched = draft.schedule || { mode: 'manual' };
    box.appendChild(W.field({
      label: '触发方式',
      hint: F.modeHint(sched.mode),
      control: W.select({
        value: sched.mode || 'manual',
        disabled: ro,
        options: [
          { value: 'manual', label: '手动 —— 只在你点运行时跑' },
          { value: 'daily', label: '每天 —— 指定时刻' },
          { value: 'interval', label: '间隔 —— 每 N 小时' },
          { value: 'once', label: '仅一次 —— 指定时刻' }
        ],
        onChange: function (v) {
          store.patch(function (d) {
            d.schedule = d.schedule || {};
            d.schedule.mode = v;
            if (v === 'daily' && !(d.schedule.times || []).length) { d.schedule.times = ['09:00']; }
            if (v === 'interval' && !(d.schedule.every_hours > 0)) { d.schedule.every_hours = 6; }
            if (v === 'once' && !d.schedule.at) { d.schedule.at = F.fmtDateTime(new Date(Date.now() + 3600000).toISOString()).replace(' ', 'T') + ':00'; }
          });
        }
      })
    }));

    if (sched.mode === 'daily') {
      var times = sched.times || [];
      var rows = D.h('div', { class: 'f-rows' });
      times.forEach(function (t, i) {
        var control = isTimeShape(t) && t.length === 5
          ? W.input({
            type: 'time', value: t, disabled: ro,
            onChange: function (v) {
              store.patch(function (d) { d.schedule.times[i] = v; }, { silent: true });
            }
          })
          : W.input({
            value: t, disabled: ro, mono: true, placeholder: 'HH:MM',
            onInput: function (v) { store.patch(function (d) { d.schedule.times[i] = v; }, { silent: true }); }
          });
        rows.appendChild(D.h('div', { class: 'f-row' },
          control,
          W.btn({
            icon: 'close', tone: 'ghost', size: 'sm', title: '删掉这个时刻', disabled: ro,
            onClick: function () { store.patch(function (d) { d.schedule.times.splice(i, 1); }); }
          })
        ));
      });
      rows.appendChild(W.btn({
        label: '加一个时刻', icon: 'plus', tone: 'ghost', size: 'sm', disabled: ro,
        onClick: function () { store.patch(function (d) { d.schedule.times = (d.schedule.times || []).concat(['12:00']); }); }
      }));
      box.appendChild(W.field({ label: '每天这些时刻', control: rows, hint: 'HH:MM，本地时区' }));
    }

    if (sched.mode === 'interval') {
      box.appendChild(W.field({
        label: '每隔多少小时',
        hint: '从上次跑完开始算',
        control: W.input({
          type: 'number', value: sched.every_hours, min: 0.1, step: 0.5, disabled: ro,
          onInput: function (v) {
            var num = parseFloat(v);
            store.patch(function (d) { d.schedule.every_hours = isNaN(num) ? 0 : num; }, { silent: true });
          }
        })
      }));
    }

    if (sched.mode === 'once') {
      box.appendChild(W.field({
        label: '在什么时候跑一次',
        hint: '跑完不再排；at 已经过去的话这条链永远不会再自动跑',
        control: dateControl(sched.at, ro, function (v) {
          store.patch(function (d) { d.schedule.at = v; }, { silent: true });
        })
      }));
    }

    box.appendChild(W.field({
      label: '下次运行 next_run',
      hint: '调度器只认这个字段。留空 = 不排；改了 schedule 没动它，后端会按新 schedule 重算',
      control: D.h('div', { class: 'f-row' },
        dateControl(draft.next_run, ro, function (v) {
          store.patch(function (d) { d.next_run = v; }, { silent: true });
        }),
        W.btn({
          label: '清空', tone: 'ghost', size: 'sm', disabled: ro || !draft.next_run,
          onClick: function () { store.patch(function (d) { d.next_run = null; }); }
        })
      )
    }));

    /* —— 链级 preamble —— */
    box.appendChild(W.sectionTitle('链 preamble', null, 'code'));
    box.appendChild(D.h('div', { class: 'f-hint' },
      '脚本位置的代码：在这里 import 的库、声明的变量，所有任务、所有节点都能直接用；节点里写 global 改它。'));
    var edWrap = D.h('div', { class: 'ed-box' });
    box.appendChild(edWrap);
    g.ArisEditor.create(edWrap, {
      value: draft.preamble || '',
      readOnly: ro,
      label: '链 preamble',
      placeholder: '# 例如：import json\nCONFIG = {"mode": "daily"}',
      onChange: function (v) { store.patch(function (d) { d.preamble = v; }, { silent: true }); },
      onSave: function () { store.save(); }
    });

    return D.h('div', { class: 'ins' },
      head(store, [{ label: '链', onClick: null }, { label: draft.name || draft.id || '未命名' }]),
      box
    );
  }

  function dateControl(value, ro, onChange) {
    var local = toLocalInput(value);
    if (value && !local) {
      return W.input({
        value: value, mono: true, disabled: ro, placeholder: '2026-12-12T10:00:00',
        onInput: function (v) { onChange(v || null); }
      });
    }
    return W.input({
      type: 'datetime-local', value: local, disabled: ro,
      onChange: function (v) { onChange(fromLocalInput(v)); }
    });
  }

  /* ------------------------------------------------------------ 任务 */

  function taskPanel(store, resolved) {
    var st = store.state;
    var draft = st.draft;
    var task = resolved.task;
    var ro = st.readonly;
    var box = D.h('div', { class: 'ins-body' });

    box.appendChild(W.field({
      label: '任务名',
      control: W.input({
        value: task.name, disabled: ro,
        onInput: function (v) { store.patch(function (d) { taskRef(d, task).name = v; }, { silent: true }); }
      })
    }));
    box.appendChild(W.toggle({
      checked: task.enabled !== false,
      disabled: ro,
      label: '启用这个任务',
      hint: '停用后整条链会跳过它',
      onChange: function (v) { store.patch(function (d) { taskRef(d, task).enabled = v; }, { silent: true }); }
    }));
    box.appendChild(W.field({
      label: '失败后重试次数',
      hint: '普通失败才重试；完全失败（abort）和停止不重试。已完成的节点靠 is_done() 自己跳过',
      control: W.input({
        type: 'number', value: task.retry || 0, min: 0, step: 1, disabled: ro,
        onInput: function (v) {
          var num = parseInt(v, 10);
          store.patch(function (d) { taskRef(d, task).retry = isNaN(num) ? 0 : num; }, { silent: true });
        }
      })
    }));

    box.appendChild(W.sectionTitle('任务 preamble', null, 'code'));
    box.appendChild(D.h('div', { class: 'f-hint' },
      '任务体的开头：这个任务里的节点都能用（闭包）；节点想改它写 nonlocal。'));
    var edWrap = D.h('div', { class: 'ed-box' });
    box.appendChild(edWrap);
    g.ArisEditor.create(edWrap, {
      value: task.preamble || '',
      readOnly: ro,
      label: '任务 preamble',
      placeholder: '# 例如：import time',
      onChange: function (v) { store.patch(function (d) { taskRef(d, task).preamble = v; }, { silent: true }); },
      onSave: function () { store.save(); }
    });

    box.appendChild(W.sectionTitle('节点', W.btn({
      label: '加节点', icon: 'plus', tone: 'ghost', size: 'sm', disabled: ro,
      onClick: function () { store.addNode(task.id); }
    }), 'node'));

    var list = D.h('div', { class: 'mini-list' });
    (task.nodes || []).forEach(function (node, i) {
      var state = st.nodeStates[node.id];
      list.appendChild(D.h('button', {
        type: 'button',
        class: 'mini-item' + (node.enabled === false ? ' is-disabled' : ''),
        onclick: function () {
          store.setSelection({
            type: 'node', taskId: task.id, taskIndex: st.draft.tasks.indexOf(task),
            nodeId: node.id, nodeIndex: i
          });
        }
      },
        W.dot(state ? F.stateTone(state.state) : 'idle', state ? state.state : ''),
        D.h('span', { class: 'mini-name' }, node.name || node.id || ('节点 ' + (i + 1))),
        node.expose ? W.chip({ label: '暴露', tone: 'run' }) : null,
        D.h('span', { class: 'mini-meta' }, state ? F.stateText(state.state) : '')
      ));
    });
    box.appendChild((task.nodes || []).length ? list : W.empty({
      icon: 'node', title: '这个任务还没有节点', text: '没有节点的任务会直接算成功'
    }));

    box.appendChild(D.h('div', { class: 'ins-foot' },
      W.btn({
        label: '删掉这个任务', icon: 'trash', tone: 'danger', size: 'sm', disabled: ro,
        onClick: function () {
          if (g.confirm('删掉任务「' + (task.name || task.id) + '」？节点会一起删，保存后生效。')) {
            store.removeTask(task.id);
          }
        }
      })
    ));

    return D.h('div', { class: 'ins' },
      head(store, [
        { label: draft.name || draft.id, onClick: function () { store.setSelection({ type: 'chain' }); } },
        { label: task.name || task.id || '任务' }
      ]),
      box
    );
  }

  function taskRef(draft, task) {
    var hit = (draft.tasks || []).filter(function (t) { return t.id && t.id === task.id; })[0];
    if (hit) { return hit; }
    return (draft.tasks || []).filter(function (t) { return t === task; })[0] || task;
  }

  /* ------------------------------------------------------------ 节点 */

  function nodePanel(store, resolved) {
    var st = store.state;
    var draft = st.draft;
    var task = resolved.task;
    var node = resolved.node;
    var ro = st.readonly;
    var box = D.h('div', { class: 'ins-body' });
    var state = st.nodeStates[node.id];

    if (state) {
      box.appendChild(W.banner({
        tone: F.stateTone(state.state) === 'idle' ? 'info' : F.stateTone(state.state),
        icon: F.stateIcon(state.state),
        text: '最近一次运行：' + F.stateText(state.state) +
          (state.ms !== undefined && state.ms !== null ? ' · ' + F.fmtDuration(state.ms) : '') +
          (state.detail ? ' · ' + state.detail : '')
      }));
    }

    box.appendChild(W.field({
      label: '节点名',
      hint: '可以是中文标识符（Python 3 的规则）；它同时是节点函数名',
      control: W.input({
        value: node.name, disabled: ro,
        onInput: function (v) { store.patch(function (d) { nodeRef(d, node).name = v; }, { silent: true }); }
      })
    }));

    box.appendChild(W.toggle({
      checked: node.enabled !== false,
      disabled: ro,
      label: '启用这个节点',
      hint: '停用后顺序执行会跳过它；指向它的跳转也不会执行',
      onChange: function (v) { store.patch(function (d) { nodeRef(d, node).enabled = v; }, { silent: true }); }
    }));

    box.appendChild(W.toggle({
      checked: node.expose === true,
      disabled: ro,
      label: '暴露给控制台',
      hint: '打开后可以「从这个节点开始跑」（只跑这个任务，一路跟到底）',
      onChange: function (v) { store.patch(function (d) { nodeRef(d, node).expose = v; }, { silent: true }); }
    }));

    box.appendChild(W.field({
      label: '正常走完去哪（next）',
      hint: '留空 = 按列表顺序走下一个启用的节点；只列同一个任务里的节点',
      control: jumpSelect(store, task, node, 'next', ro)
    }));

    box.appendChild(W.field({
      label: '失败后去哪（on_error）',
      hint: '留空 = 按顺序试下一个，任务算失败；跳到补救节点并跑完，任务算成功',
      control: jumpSelect(store, task, node, 'on_error', ro)
    }));

    box.appendChild(W.field({
      label: '失败后（没有 on_error 时）',
      control: W.select({
        value: node.on_fail || 'next',
        disabled: ro,
        options: [
          { value: 'next', label: '试下一个节点（普通失败）' },
          { value: 'task', label: '跳到下一个任务（完全失败）' }
        ],
        onChange: function (v) { store.patch(function (d) { nodeRef(d, node).on_fail = v; }, { silent: true }); }
      })
    }));

    box.appendChild(W.field({
      label: '最多走几趟（max_visits）',
      hint: '允许环，靠这个兜底；超限记 error + 任务失败',
      control: W.input({
        type: 'number', value: node.max_visits === undefined ? 100 : node.max_visits, min: 1, step: 1, disabled: ro,
        onInput: function (v) {
          var num = parseInt(v, 10);
          store.patch(function (d) { nodeRef(d, node).max_visits = isNaN(num) ? 1 : num; }, { silent: true });
        }
      })
    }));

    box.appendChild(W.sectionTitle('节点代码', W.btn({
      label: '检查语法', icon: 'check', tone: 'ghost', size: 'sm',
      onClick: function () {
        store.call('check_code', { code: editor.getValue(), kind: 'node', label: node.name || node.id })
          .then(function (res) {
            if (res && res.ok) {
              editor.clearError();
              store.toast('语法没问题', 'ok');
            } else {
              var msg = res && res.error ? (typeof res.error === 'string' ? res.error : F.problemText(res.error)) : '语法有问题';
              var m = /第\s*(\d+)\s*行/.exec(msg);
              editor.setError(m ? parseInt(m[1], 10) : 0, msg);
            }
          })
          .catch(function (e) { store.toast('检查失败：' + e.message, 'fail'); });
      }
    }), 'code'));

    var edWrap = D.h('div', { class: 'ed-box' });
    box.appendChild(edWrap);
    var editor = g.ArisEditor.create(edWrap, {
      value: node.code || '',
      readOnly: ro,
      label: '节点代码',
      placeholder: '# 节点里能直接用：log / var / chain / proc / save_image / fail / abort / done …',
      onChange: function (v) { store.patch(function (d) { nodeRef(d, node).code = v; }, { silent: true }); },
      onSave: function () { store.save(); }
    });

    box.appendChild(D.h('div', { class: 'ins-foot' },
      W.btn({
        label: '上移', icon: 'chevron-up', tone: 'ghost', size: 'sm', disabled: ro,
        onClick: function () { store.moveNode(task.id, node.id, -1); }
      }),
      W.btn({
        label: '下移', icon: 'chevron-down', tone: 'ghost', size: 'sm', disabled: ro,
        onClick: function () { store.moveNode(task.id, node.id, 1); }
      }),
      W.btn({
        label: '从这跑', icon: 'play', tone: 'ghost', size: 'sm',
        disabled: node.expose !== true,
        title: node.expose === true ? '从这个节点开始跑（只跑这个任务）' : '先打开「暴露给控制台」',
        onClick: function () { store.run({ nodeId: node.id }); }
      }),
      W.btn({
        label: '删除', icon: 'trash', tone: 'danger', size: 'sm', disabled: ro,
        onClick: function () {
          if (g.confirm('删掉节点「' + (node.name || node.id) + '」？指向它的跳转会一起清掉。')) {
            store.removeNode(task.id, node.id);
          }
        }
      })
    ));

    return D.h('div', { class: 'ins' },
      head(store, [
        { label: draft.name || draft.id, onClick: function () { store.setSelection({ type: 'chain' }); } },
        { label: task.name || task.id, onClick: function () { store.setSelection({ type: 'task', taskId: task.id }); } },
        { label: node.name || node.id || '节点' }
      ]),
      box
    );
  }

  function nodeRef(draft, node) {
    var hit = null;
    (draft.tasks || []).forEach(function (t) {
      (t.nodes || []).forEach(function (n) {
        if (n === node || (n.id && n.id === node.id)) { hit = n; }
      });
    });
    return hit || node;
  }

  function jumpSelect(store, task, node, field, ro) {
    var options = [{ value: '', label: field === 'next' ? '（按顺序走下一个）' : '（按顺序试下一个）' }];
    (task.nodes || []).forEach(function (n, i) {
      if (!n.id) { return; }                        // 新节点还没 id，不能被引用
      options.push({
        value: n.id,
        label: (n.name || n.id) + (n.id === node.id ? '（自己）' : '') + (n.enabled === false ? ' · 已停用' : '')
      });
    });
    return W.select({
      value: node[field] || '',
      disabled: ro,
      options: options,
      onChange: function (v) {
        store.patch(function (d) { nodeRef(d, node)[field] = v || null; }, { silent: true });
      }
    });
  }

  /* ------------------------------------------------------------ 入口 */

  function build(store) {
    var st = store.state;
    if (!st.draft) {
      return D.h('div', { class: 'ins' },
        W.empty({ icon: 'sliders', title: '没有选中任务链', text: '在列表里选一条链，或者新建一条' })
      );
    }
    var resolved = store.resolveSelection();
    var sel = st.selection || { type: 'chain' };
    var panel;
    if (sel.type === 'node' && resolved.node) { panel = nodePanel(store, resolved); }
    else if (sel.type === 'task' && resolved.task) { panel = taskPanel(store, resolved); }
    else { panel = chainPanel(store); }

    if (st.readonly) {
      panel.insertBefore(W.banner({
        tone: 'warn', icon: 'lock',
        text: '后端是只读模式（ipc.allow_write=false）：能看、能触发运行，不能改链'
      }), panel.children[1] || null);
    }
    return panel;
  }

  g.ArisInspector = { build: build, validation: validation };
}(window));
