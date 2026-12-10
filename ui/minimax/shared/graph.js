/* Aris UI · 流程图（布局 + SVG 渲染，纯矢量）
 *
 * 画的是**执行语义**，不是装饰：
 *   任务 = 一条泳道（按顺序跑）；节点 = 泳道里从左到右的方块；
 *   实线 = 顺序往下走；上方弧线 = 显式 next 跳转；下方虚线 = on_error 补救；
 *   自环 = 跳回自己（等待 + 重试循环，doc/15 §5.4）。
 *
 * 跳转只能指向**同一个任务里**的节点（models.Task.validate 的硬约束），
 * 所以弧线不跨泳道 —— 界面上也不要让人以为能跨任务跳。
 *
 * 主题：所有颜色都走 class（gn-* / gl-* / ga-*），颜色在皮肤的 CSS 里给。
 */
(function (g) {
  'use strict';

  var LABEL_W = 172;
  var PAD_X = 20;
  var NODE_W = 178;
  var NODE_H = 62;
  var GAP_X = 46;
  var ARC = 48;
  var LANE_PAD_Y = 14;
  var LANE_GAP = 16;

  /** 估算文字宽度并截断（SVG 文本不能换行）。 */
  function fitText(text, maxPx, fontPx) {
    var s = String(text === null || text === undefined ? '' : text);
    var w = 0;
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var cw = s.charCodeAt(i) > 255 ? fontPx : fontPx * 0.58;
      if (w + cw > maxPx - fontPx) { return out + '…'; }
      out += s[i];
      w += cw;
    }
    return out;
  }

  function indexOfId(list, id) {
    for (var i = 0; i < list.length; i++) { if (list[i].id === id) { return i; } }
    return -1;
  }

  function layout(chain) {
    var lanes = [];
    var nodes = [];
    var edges = [];
    var y = 0;
    var width = 0;

    (chain.tasks || []).forEach(function (task, ti) {
      var list = task.nodes || [];
      var rowY = y + LANE_PAD_Y + ARC;
      var x0 = LABEL_W + PAD_X;
      var laneNodes = [];

      list.forEach(function (node, ni) {
        var item = {
          id: node.id || '',
          taskId: task.id || '',
          taskIndex: ti,
          nodeIndex: ni,
          name: node.name || node.id || ('节点 ' + (ni + 1)),
          x: x0 + ni * (NODE_W + GAP_X),
          y: rowY,
          w: NODE_W,
          h: NODE_H,
          enabled: node.enabled !== false,
          expose: node.expose === true,
          onFail: node.on_fail || 'next',
          maxVisits: node.max_visits === undefined ? 100 : node.max_visits,
          next: node.next || null,
          onError: node.on_error || null,
          hasCode: !!(node.code || '').trim(),
          raw: node
        };
        nodes.push(item);
        laneNodes.push(item);
      });

      var laneW = LABEL_W + PAD_X * 2 + Math.max(1, list.length) * NODE_W +
        Math.max(0, list.length - 1) * GAP_X;
      var laneH = LANE_PAD_Y * 2 + ARC * 2 + NODE_H;
      lanes.push({
        taskId: task.id || '',
        taskIndex: ti,
        name: task.name || task.id || ('任务 ' + (ti + 1)),
        x: 0,
        y: y,
        w: laneW,
        h: laneH,
        enabled: task.enabled !== false,
        retry: task.retry || 0,
        nodeCount: list.length,
        hasPreamble: !!(task.preamble || '').trim(),
        firstNodeX: x0
      });
      y += laneH + LANE_GAP;
      width = Math.max(width, laneW);

      list.forEach(function (node, ni) {
        var src = laneNodes[ni];
        if (ni < list.length - 1) {
          edges.push({ kind: 'seq', from: src, to: laneNodes[ni + 1] });
        }
        if (node.next) {
          var ti2 = indexOfId(list, node.next);
          if (ti2 === ni) { edges.push({ kind: 'loop', from: src, to: src }); }
          else if (ti2 >= 0 && ti2 !== ni + 1) { edges.push({ kind: 'next', from: src, to: laneNodes[ti2] }); }
        }
        if (node.on_error) {
          var ei = indexOfId(list, node.on_error);
          if (ei === ni) { edges.push({ kind: 'loop-error', from: src, to: src }); }
          else if (ei >= 0) { edges.push({ kind: 'error', from: src, to: laneNodes[ei] }); }
        }
      });
    });

    return {
      lanes: lanes,
      nodes: nodes,
      edges: edges,
      width: Math.max(width, 420),
      height: Math.max(y - LANE_GAP, 120)
    };
  }

  function edgePath(edge) {
    var a = edge.from;
    var b = edge.to;
    var sx;
    var sy;
    var tx;
    var ty;
    var k;
    if (edge.kind === 'seq') {
      return 'M' + (a.x + a.w) + ' ' + (a.y + a.h / 2) + ' L' + (b.x - 7) + ' ' + (b.y + b.h / 2);
    }
    if (edge.kind === 'next') {
      sx = a.x + a.w * 0.72; sy = a.y;
      tx = b.x + b.w * 0.28; ty = b.y - 6;
      k = ARC - 10 + Math.min(34, Math.abs(tx - sx) / 9);
      return 'M' + sx + ' ' + sy + ' C' + sx + ' ' + (sy - k) + ', ' + tx + ' ' + (ty - k) + ', ' + tx + ' ' + ty;
    }
    if (edge.kind === 'error') {
      sx = a.x + a.w * 0.72; sy = a.y + a.h;
      tx = b.x + b.w * 0.28; ty = b.y + b.h + 6;
      k = ARC - 10 + Math.min(34, Math.abs(tx - sx) / 9);
      return 'M' + sx + ' ' + sy + ' C' + sx + ' ' + (sy + k) + ', ' + tx + ' ' + (ty + k) + ', ' + tx + ' ' + ty;
    }
    if (edge.kind === 'loop') {
      sx = a.x + a.w * 0.68; sy = a.y;
      tx = a.x + a.w * 0.32; ty = a.y - 6;
      return 'M' + sx + ' ' + sy + ' C' + (sx + 26) + ' ' + (sy - 38) + ', ' + (tx - 26) + ' ' + (ty - 38) + ', ' + tx + ' ' + ty;
    }
    sx = a.x + a.w * 0.68; sy = a.y + a.h;
    tx = a.x + a.w * 0.32; ty = a.y + a.h + 6;
    return 'M' + sx + ' ' + sy + ' C' + (sx + 26) + ' ' + (sy + 38) + ', ' + (tx - 26) + ' ' + (ty + 38) + ', ' + tx + ' ' + ty;
  }

  function edgeLabel(edge) {
    var a = edge.from;
    var b = edge.to;
    if (edge.kind === 'next') {
      return { x: (a.x + a.w * 0.72 + b.x + b.w * 0.28) / 2, y: a.y - ARC + 14, text: 'next' };
    }
    if (edge.kind === 'error') {
      return { x: (a.x + a.w * 0.72 + b.x + b.w * 0.28) / 2, y: a.y + a.h + ARC - 8, text: 'on_error' };
    }
    if (edge.kind === 'loop') { return { x: a.x + a.w / 2, y: a.y - 44, text: '自环' }; }
    if (edge.kind === 'loop-error') { return { x: a.x + a.w / 2, y: a.y + a.h + 54, text: '失败自环' }; }
    return null;
  }

  function nodeMeta(item, lane) {
    var parts = [];
    var list = lane ? (lane.nodes || []) : [];
    function nameOf(id) {
      for (var i = 0; i < list.length; i++) { if (list[i].id === id) { return list[i].name; } }
      return id;
    }
    if (item.next) { parts.push('next → ' + nameOf(item.next)); }
    if (item.onError) { parts.push('失败 → ' + nameOf(item.onError)); }
    if (!parts.length) { parts.push('顺序'); }
    if (item.maxVisits !== 100) { parts.push('上限 ' + item.maxVisits); }
    if (item.onFail === 'task') { parts.push('完全失败'); }
    return parts.join(' · ');
  }

  var uid = 0;

  /**
   * @param chain   整份链 JSON
   * @param opts    {nodeStates, selection, onSelect, showEdges}
   * @returns SVGSVGElement
   */
  function render(chain, opts) {
    opts = opts || {};
    var S = g.ArisDom.s;
    var L = layout(chain);
    var sel = opts.selection || { type: 'chain' };
    var states = opts.nodeStates || {};
    var prefix = 'ag' + (++uid);

    var laneByTask = {};
    (chain.tasks || []).forEach(function (t) { laneByTask[t.id] = t; });

    var svg = S('svg', {
      class: 'ag-svg',
      width: L.width,
      height: L.height,
      viewBox: '0 0 ' + L.width + ' ' + L.height,
      role: 'group',
      'aria-label': (chain.name || chain.id || '任务链') + ' 的流程图'
    });

    var defs = S('defs', null,
      ['seq', 'next', 'error'].map(function (kind) {
        return S('marker', {
          id: prefix + '-ah-' + kind,
          viewBox: '0 0 10 10',
          refX: 8.5,
          refY: 5,
          markerWidth: 7,
          markerHeight: 7,
          orient: 'auto-start-reverse'
        }, S('path', { d: 'M1 1.5l7.5 3.5L1 8.5z', class: 'ga-head ga-head-' + kind }));
      })
    );
    svg.appendChild(defs);

    if (!L.lanes.length) {
      svg.appendChild(S('text', { x: 24, y: 40, class: 'ag-empty' }, '这条链还没有任务 —— 在右侧加一个任务'));
      return svg;
    }

    /* —— 泳道 —— */
    L.lanes.forEach(function (lane) {
      var task = (chain.tasks || [])[lane.taskIndex];
      var isSel = sel.type === 'task' && (sel.taskId === lane.taskId || sel.taskIndex === lane.taskIndex);
      var group = S('g', {
        class: 'gl' + (lane.enabled ? '' : ' is-disabled') + (isSel ? ' is-selected' : ''),
        role: 'button',
        tabindex: '0',
        'aria-label': '任务 ' + lane.name
      });
      group.appendChild(S('rect', { x: lane.x, y: lane.y, width: lane.w, height: lane.h, rx: 12, class: 'gl-box' }));
      group.appendChild(S('rect', { x: lane.x, y: lane.y, width: 4, height: lane.h, rx: 2, class: 'gl-bar' }));
      group.appendChild(S('text', { x: 20, y: lane.y + 34, class: 'gl-name' },
        fitText(lane.name, LABEL_W - 34, 13)));
      group.appendChild(S('text', { x: 20, y: lane.y + 54, class: 'gl-meta' },
        lane.nodeCount + ' 节点' + (lane.retry ? ' · 重试 ' + lane.retry : '')));
      group.appendChild(S('text', { x: 20, y: lane.y + 72, class: 'gl-meta' },
        lane.enabled ? (lane.hasPreamble ? '有 preamble' : '无 preamble') : '已停用'));
      if (!lane.nodeCount) {
        group.appendChild(S('text', { x: lane.firstNodeX, y: lane.y + lane.h / 2 + 4, class: 'ag-empty' },
          '这个任务没有节点 —— 会直接算成功'));
      }
      if (opts.onSelect) {
        group.addEventListener('click', function (ev) {
          ev.stopPropagation();
          opts.onSelect({ type: 'task', taskId: lane.taskId, taskIndex: lane.taskIndex });
        });
        group.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            opts.onSelect({ type: 'task', taskId: lane.taskId, taskIndex: lane.taskIndex });
          }
        });
      }
      svg.appendChild(group);
    });

    /* —— 连线（先画，压在节点下面） —— */
    if (opts.showEdges !== false) {
      L.edges.forEach(function (edge) {
        var kind = edge.kind === 'loop-error' ? 'error' : (edge.kind === 'loop' ? 'next' : edge.kind);
        var cls = 'ga ga-' + kind + (edge.from.enabled && edge.to.enabled ? '' : ' is-dim');
        svg.appendChild(S('path', {
          d: edgePath(edge),
          class: cls,
          'marker-end': 'url(#' + prefix + '-ah-' + (kind === 'seq' ? 'seq' : kind) + ')'
        }));
        var label = edgeLabel(edge);
        if (label) {
          svg.appendChild(S('text', { x: label.x, y: label.y, class: 'ga-label ga-label-' + kind, 'text-anchor': 'middle' }, label.text));
        }
      });
    }

    /* —— 节点 —— */
    L.nodes.forEach(function (item) {
      var task = (chain.tasks || [])[item.taskIndex];
      var st = states[item.id];
      var tone = st ? g.ArisFmt.stateTone(st.state) : 'idle';
      var isSel = sel.type === 'node' &&
        (sel.nodeId === item.id || (sel.nodeIndex === item.nodeIndex && sel.taskIndex === item.taskIndex));
      var cls = 'gn tone-' + tone +
        (item.enabled ? '' : ' is-disabled') +
        (isSel ? ' is-selected' : '') +
        (st && st.state === 'running' ? ' is-running' : '');

      var group = S('g', {
        class: cls,
        role: 'button',
        tabindex: '0',
        'aria-label': '节点 ' + item.name + (item.enabled ? '' : '（已停用）')
      });
      group.appendChild(S('rect', { x: item.x, y: item.y, width: item.w, height: item.h, rx: 10, class: 'gn-box' }));
      group.appendChild(S('circle', { cx: item.x + 16, cy: item.y + 20, r: 5, class: 'gn-dot' }));
      group.appendChild(S('text', { x: item.x + 30, y: item.y + 24, class: 'gn-name' },
        fitText(item.name, item.w - 62, 13)));
      group.appendChild(S('text', { x: item.x + 16, y: item.y + 45, class: 'gn-meta' },
        fitText(nodeMeta(item, task), item.w - 28, 11)));

      if (item.expose) {
        group.appendChild(S('rect', { x: item.x + item.w - 40, y: item.y + 10, width: 30, height: 18, rx: 9, class: 'gn-badge' }));
        group.appendChild(S('text', { x: item.x + item.w - 25, y: item.y + 23, class: 'gn-badge-text', 'text-anchor': 'middle' }, '暴露'));
      }
      if (!item.hasCode) {
        group.appendChild(S('text', { x: item.x + item.w - 12, y: item.y + 45, class: 'gn-warn', 'text-anchor': 'end' }, '空'));
      }
      if (st && st.ms !== undefined && st.ms !== null) {
        group.appendChild(S('text', { x: item.x + item.w - 12, y: item.y + item.h - 8, class: 'gn-ms', 'text-anchor': 'end' },
          g.ArisFmt.fmtDuration(st.ms)));
      }
      group.appendChild(S('title', null,
        item.name + '\n' + nodeMeta(item, task) + (st ? '\n状态：' + g.ArisFmt.stateText(st.state) : '')));

      if (opts.onSelect) {
        var payload = {
          type: 'node', taskId: item.taskId, taskIndex: item.taskIndex,
          nodeId: item.id, nodeIndex: item.nodeIndex
        };
        group.addEventListener('click', function (ev) { ev.stopPropagation(); opts.onSelect(payload); });
        group.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); opts.onSelect(payload); }
        });
      }
      svg.appendChild(group);
    });

    return svg;
  }

  g.ArisGraph = { layout: layout, render: render, fitText: fitText };
}(window));
