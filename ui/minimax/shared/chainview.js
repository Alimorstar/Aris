/* Aris UI · 链视图零件（链头 / 提示条 / 校验 / 流程图）
 *
 * 两套皮肤的**内容**一样、排法不一样：晨曦把它们放进卡片，夜航把它们压成一条横栏。
 * 所以 markup 统一在这里生成（class 前缀 ch-），皮肤各自写 CSS。
 * 行为上的硬规矩也集中在这里：
 *   - 运行中改链 → 必须说清「改的是磁盘，不是正在跑的那次」；
 *   - conflict / 外部变化 → 不硬覆盖，给「重新载入 / 覆盖保存」；
 *   - 只读模式（write_disabled）→ 切成只读界面，而不是弹一个看不懂的错；
 *   - 后端没运行 → 明确提示，不静默转圈，也不自己去拉后端。
 */
(function (g) {
  'use strict';

  var D = g.ArisDom;
  var W = g.ArisWidgets;
  var I = g.ArisIcons;
  var F = g.ArisFmt;

  /** 链头：名字 + 状态胶囊 + 操作按钮。 */
  function head(store, opts) {
    opts = opts || {};
    var st = store.state;
    var draft = st.draft;
    var running = !!st.running;
    var sched = draft.schedule || { mode: 'manual' };

    var chips = [
      W.chip({ label: F.kindText(draft.kind), tone: draft.kind === 'temp' ? 'warn' : 'idle', icon: 'chain' }),
      W.chip({
        label: running ? '运行中' : (draft.enabled === false ? '已停用' : '空闲'),
        tone: running ? 'run' : (draft.enabled === false ? 'idle' : 'ok'),
        icon: running ? 'running' : 'ok'
      }),
      W.chip({ label: F.scheduleText(sched), icon: F.modeIcon(sched.mode) }),
      W.chip({
        label: draft.next_run ? '下次 ' + F.fmtRel(draft.next_run) : '不排时间',
        icon: 'clock',
        title: draft.next_run ? F.fmtDateTime(draft.next_run, { seconds: true }) : '调度器只认 next_run'
      }),
      W.chip({ label: F.countText(draft), icon: 'flow' })
    ];
    if (st.dirty) { chips.push(W.chip({ label: '未保存', tone: 'warn', icon: 'edit' })); }

    var actions = D.h('div', { class: 'ch-actions' },
      running
        ? W.btn({
          label: st.stopping ? '停止中…' : '停止', icon: 'stop', tone: 'danger',
          disabled: st.stopping, onClick: function () { store.stop(); }
        })
        : W.btn({ label: '运行', icon: 'play', tone: 'primary', onClick: function () { store.run(); } }),
      W.btn({
        label: st.saving ? '保存中…' : '保存', icon: 'save',
        tone: st.dirty ? 'primary' : 'ghost',
        disabled: st.saving || st.readonly || !st.dirty,
        title: st.dirty ? '整份提交，带乐观锁（Ctrl+S）' : '没有改动',
        onClick: function () { store.save(); }
      }),
      W.btn({ icon: 'refresh', tone: 'ghost', title: '重新校验（问后端）', onClick: function () { store.validate(); } }),
      W.btn({
        icon: 'trash', tone: 'ghost', title: '删除这条链（进回收站）', disabled: st.readonly,
        onClick: function () {
          if (g.confirm('删除任务链「' + (draft.name || draft.id) + '」？\n文件会进回收站；正在跑的那次用内存快照照跑完。')) {
            store.removeChain(draft.id);
          }
        }
      })
    );

    return D.h('div', { class: 'ch-head' },
      D.h('div', { class: 'ch-main' },
        D.h('div', { class: 'ch-title' }, draft.name || draft.id || '未命名'),
        opts.compact ? null : D.h('div', { class: 'ch-sub' },
          (draft.id || '（保存后由后端生成 id）') +
          ' · rev ' + (draft.rev === undefined ? '—' : draft.rev) +
          ' · 更新于 ' + F.fmtDateTime(draft.updated_at, { seconds: true })),
        D.h('div', { class: 'ch-chips' }, chips)
      ),
      actions
    );
  }

  /** 提示条：按优先级列出当前该说清楚的事。 */
  function banners(store) {
    var st = store.state;
    var mode = st.conn.mode;
    var list = [];

    if (mode === 'mock') {
      list.push(W.banner({
        tone: 'info', icon: 'info',
        text: '当前是模拟后端：数据在内存里，刷新页面就还原。接真后端见 ui/README.md。'
      }));
    }
    if (st.conn.state === 'offline') {
      list.push(W.banner({
        tone: 'fail', icon: 'offline',
        text: '后端未运行：' + (st.conn.detail || '连不上') +
          '。前端不会自己去拉后端 —— 请先启动 Aris 后端（python main.py），它会常驻托盘。'
      }));
    }
    if (st.readonly) {
      list.push(W.banner({
        tone: 'warn', icon: 'lock',
        text: '只读模式（后端 ipc.allow_write=false）：可以看、可以触发运行，不能改链。'
      }));
    }
    if (st.conflict) {
      list.push(W.banner({
        tone: 'warn', icon: 'warn',
        text: '保存被拦下：磁盘上的版本已经变了' +
          (st.conflict.rev !== null && st.conflict.rev !== undefined ? '（rev ' + st.conflict.rev + '）' : '') +
          '。可能是别的客户端改了，也可能是这条链自己跑完更新了时间。',
        actions: [
          W.btn({ label: '重新载入', size: 'sm', title: '丢弃我的改动，拉磁盘上的最新版',
            onClick: function () { store.resolveConflict('reload'); } }),
          W.btn({ label: '覆盖保存', size: 'sm', tone: 'primary', title: '不带乐观锁直接写盘',
            onClick: function () { store.resolveConflict('overwrite'); } })
        ]
      }));
    }
    if (st.external) {
      list.push(W.banner({
        tone: 'info', icon: 'info',
        text: st.external.message + (st.external.rev ? '（rev ' + st.external.rev + '）' : '') +
          '。你正在编辑的草稿没被动过。',
        actions: [
          W.btn({ label: '重新载入', size: 'sm', onClick: function () { store.reloadDraft(); } }),
          W.btn({ label: '先不管', size: 'sm', tone: 'ghost', onClick: function () { store.dismissExternal(); } })
        ]
      }));
    }
    if (st.running && st.dirty) {
      list.push(W.banner({
        tone: 'info', icon: 'running',
        text: '这条链正在跑：改的是磁盘，不是正在跑的那次 —— 改动下次生效。'
      }));
    }
    if (st.running && st.stopping) {
      list.push(W.banner({
        tone: 'warn', icon: 'stopped',
        text: '已请求停止，正在等节点响应（停止是请求，不是立刻）。'
      }));
    }
    return list;
  }

  /** 后端校验结果块（校验只有后端一份，前端不自己判）。 */
  function validation(store) {
    var st = store.state;
    return D.h('div', { class: 'ch-validation' },
      D.h('div', { class: 'ch-validation-head' },
        I.el('ok', 14),
        D.h('span', null, '后端校验'),
        st.validating ? W.chip({ label: '校验中…', tone: 'run' }) : null,
        D.h('div', { class: 'lv-flex' }),
        W.btn({ label: '重新校验', icon: 'refresh', size: 'sm', tone: 'ghost', onClick: function () { store.validate(); } })
      ),
      D.h('div', { class: 'ch-validation-body' },
        g.ArisInspector.validation(st.validation) ||
        D.h('div', { class: 'f-hint' }, '还没校验过。校验只有后端一份（validate_chain），前端不自己判对错。'))
    );
  }

  /** 流程图 SVG。opts: {showEdges, onSelect} */
  function flow(store, opts) {
    opts = opts || {};
    var st = store.state;
    return g.ArisGraph.render(st.draft, {
      nodeStates: st.nodeStates,
      selection: st.selection,
      showEdges: opts.showEdges !== false,
      onSelect: opts.onSelect || function (sel) { store.setSelection(sel); }
    });
  }

  /** 图例：顺序 / next / on_error。 */
  function legend() {
    return D.h('div', { class: 'ch-legend' },
      D.h('span', { class: 'legend-item' }, D.h('span', { class: 'legend-line' }), '顺序'),
      D.h('span', { class: 'legend-item' }, D.h('span', { class: 'legend-line is-next' }), 'next 跳转'),
      D.h('span', { class: 'legend-item' }, D.h('span', { class: 'legend-line is-error' }), 'on_error 补救')
    );
  }

  g.ArisChainView = { head: head, banners: banners, validation: validation, flow: flow, legend: legend };
}(window));
