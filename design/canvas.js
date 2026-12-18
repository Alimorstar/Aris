(() => {
  'use strict';
  const W = 232,
    H = 128,
    GRID = 16;
  const portY = { input: 80, next: 80, on_error: 108 };
  let serial = 0;
  // The editor and the read-only task maps must agree on unsaved positions.
  window.arisNodeLayout = function (nodes, keep = true) {
    // Layer forward paths by depth so a failure branch runs alongside the normal one.
    // Back edges don't increase depth. Long linear flows wrap to avoid tiny cards.
    const byId = new Map(nodes.map((n, i) => [n.id, i]));
    const depth = nodes.map(() => 0);
    nodes.forEach((n, i) => {
      for (const to of [n.next == null ? i + 1 : byId.get(n.next), byId.get(n.on_error)]) {
        if (to > i && to < nodes.length) depth[to] = Math.max(depth[to], depth[i] + 1);
      }
    });
    const columns = new Map(),
      row = [];
    depth.forEach((v, i) => {
      if (!columns.has(v)) columns.set(v, []);
      row[i] = columns.get(v).length;
      columns.get(v).push(i);
    });
    const layered = columns.size <= Math.max(3, Math.ceil(Math.sqrt(nodes.length) * 1.4));
    const cols = Math.max(3, Math.ceil(Math.sqrt(nodes.length * 0.95)));
    const result = nodes.map((n) =>
      keep && Number.isFinite(n.x) && Number.isFinite(n.y) ? { x: n.x, y: n.y } : null,
    );
    const hasSaved = result.some(Boolean);
    nodes.forEach((n, i) => {
      if (result[i]) return;
      if (layered) {
        const group = columns.get(depth[i]);
        const x = depth[i] * 336,
          y = (row[i] - (group.length - 1) / 2) * 256;
        if (!hasSaved || !result.some((p) => p && Math.abs(p.x - x) < W + 16 && Math.abs(p.y - y) < H + 16)) {
          result[i] = { x, y };
          return;
        }
      }
      let x,
        y,
        slot = i;
      do {
        const col = slot % cols;
        x = col * 336;
        y = Math.floor(slot / cols) * 256 + (col % 2 ? 32 : 0);
        slot++;
      } while (hasSaved && result.some((p) => p && Math.abs(p.x - x) < W + 16 && Math.abs(p.y - y) < H + 16));
      result[i] = { x, y };
    });
    return result;
  };
  const paths = {
    select: 'M4 3l16 10-7 1-4 7z',
    hand: 'M7 12V6a1.6 1.6 0 0 1 3.2 0v5-7a1.6 1.6 0 0 1 3.2 0v7-5a1.6 1.6 0 0 1 3.2 0v6-3a1.6 1.6 0 0 1 3.2 0v6a7 7 0 0 1-7 7h-1q-3 0-5-3l-4-6q-.6-3 2-2L7 14z',
    plus: 'M5 12h14M12 5v14',
    minus: 'M5 12h14',
    empty: 'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM3 9h18M7 14h5',
    layout: 'M2 9h6v6H2zM16 3h6v6h-6zM16 15h6v6h-6zM8 12h4M16 6h-4v12h4',
    fit: 'M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M9 9h6v6H9z',
    lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 15v2',
    unlock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0M12 15v2',
    duplicate: 'M9 9h12v12H9zM15 6V3H3v12h3',
    remove: 'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
    cut: 'M9 7v2m-6 3h3m10 3v3m2-6h3M9 15l6-6M4 10l-1-1a4 4 0 0 1 6-6l2 2M13 19l2 2a4 4 0 0 0 6-6l-2-2',
    next: 'M4 12h16m-6-6 6 6-6 6',
    on_error: 'M12 3 2 20h20zM12 9v4m0 3v.2',
    more: 'M5 12h.2M12 12h.2M19 12h.2',
    toggle: 'M12 3v9M6 6a9 9 0 1 0 12 0',
  };
  const svg = (key) =>
    `<svg class="acv-icon" viewBox="0 0 24 24" aria-hidden="true">${key === 'python' ? '<use href="#i-python"/>' : `<path d="${paths[key]}"/>`}</svg>`;
  const esc = (value) =>
    String(value).replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(x, hi));
  const snap = (x) => Math.round(x / GRID) * GRID;
  const keyOf = (i, field) => i + ':' + field;
  function button(action, title, icon = action) {
    return (
      '<button type="button" data-act="' +
      action +
      '" title="' +
      title +
      '" aria-label="' +
      title +
      '">' +
      svg(icon) +
      '</button>'
    );
  }

  // Forward edges share a horizontal tangent. Return edges turn in the gap between rows.
  function curve(a, b) {
    const dx = b.x - a.x;
    if (dx >= 30) {
      const h = Math.max(26, dx * 0.48);
      return (
        'M' +
        a.x +
        ' ' +
        a.y +
        ' C' +
        (a.x + h) +
        ' ' +
        a.y +
        ' ' +
        (b.x - h) +
        ' ' +
        b.y +
        ' ' +
        b.x +
        ' ' +
        b.y
      );
    }
    const dy = b.y - a.y;
    const y = Math.abs(dy) < H + 24 ? Math.max(a.y, b.y) + 84 : (a.y + b.y) / 2 - 18;
    const r = Math.max(34, Math.min(68, Math.abs(dy) / 4));
    return (
      'M' +
      a.x +
      ' ' +
      a.y +
      ' C' +
      (a.x + r) +
      ' ' +
      a.y +
      ' ' +
      (a.x + r) +
      ' ' +
      y +
      ' ' +
      a.x +
      ' ' +
      y +
      ' H' +
      b.x +
      ' C' +
      (b.x - r) +
      ' ' +
      y +
      ' ' +
      (b.x - r) +
      ' ' +
      b.y +
      ' ' +
      b.x +
      ' ' +
      b.y
    );
  }

  window.mountCanvas = function mountCanvas(root, api) {
    const uid = 'acv' + ++serial;
    const el = document.createElement('div');
    el.className = 'acv';
    el.tabIndex = 0;
    el.setAttribute('aria-label', '任务流程画布');
    el.innerHTML =
      '<div class="acv-world"><svg class="acv-lines" width="1" height="1"><defs>' +
      ['quiet', 'main', 'active']
        .map(
          (t) =>
            '<marker id="' +
            uid +
            t +
            '" markerWidth="9" markerHeight="10" refX="8" refY="5" orient="auto" markerUnits="userSpaceOnUse"><path class="acv-' +
            t +
            '" d="M0 0L9 5 0 10 2 5Z"/></marker>',
        )
        .join('') +
      '</defs><g class="acv-edges"></g><path class="acv-preview"/></svg><div class="acv-cards"></div></div>' +
      '<div class="acv-hint"></div>' +
      '<div class="acv-panel acv-tools">' +
      button('select', '选择 (V)') +
      button('hand', '平移 (H / 按住空格)') +
      '<i></i>' +
      button('empty', '新增空节点', 'plus') +
      button('python', '新增 Python 节点') +
      '<i></i>' +
      button('layout', '自动排版') +
      '</div>' +
      '<div class="acv-panel acv-zoom">' +
      button('minus', '缩小') +
      '<button type="button" data-act="reset" title="恢复 100%"></button>' +
      button('plus', '放大') +
      '<i></i>' +
      button('fit', '适配画布 (F)') +
      button('lock', '锁定编辑', 'unlock') +
      '</div>' +
      '<svg class="acv-map" viewBox="0 0 160 100" aria-label="小地图" title="点击定位"></svg><div class="acv-menu" hidden></div>';
    root.appendChild(el);
    const $ = (selector) => el.querySelector(selector);
    const world = $('.acv-world'),
      cards = $('.acv-cards'),
      edges = $('.acv-edges');
    const preview = $('.acv-preview'),
      map = $('.acv-map'),
      menu = $('.acv-menu'),
      hint = $('.acv-hint');
    const controller = new AbortController();
    const listen = (target, event, fn, opts) =>
      target.addEventListener(event, fn, { signal: controller.signal, ...opts });
    let nodes = [],
      pos = [],
      links = [],
      view = { x: 0, y: 0, k: 1 },
      mini,
      initial = true;
    let locked = false,
      hand = false,
      space = false,
      gesture,
      wire,
      selectedEdge,
      context;
    const width = () => el.clientWidth,
      height = () => el.clientHeight;
    const center = () => ({ x: width() / 2, y: height() / 2 });
    const screen = (e) => {
      const box = el.getBoundingClientRect();
      return { x: e.clientX - box.left, y: e.clientY - box.top };
    };
    const project = (p) => ({ x: (p.x - view.x) / view.k, y: (p.y - view.y) / view.k });
    const layout = (keep) => window.arisNodeLayout(nodes, keep);
    function bounds() {
      if (!pos.length) return { x: 0, y: 0, w: W, h: H };
      const xs = pos.map((p) => p.x),
        ys = pos.map((p) => p.y);
      const x = Math.min(...xs),
        y = Math.min(...ys);
      return { x, y, w: Math.max(...xs) - x + W, h: Math.max(...ys) - y + H };
    }
    function paintMap() {
      map.hidden = !api.minimap() || !pos.length;
      map.style.display = map.hidden ? 'none' : '';
      if (map.hidden) return;
      const b = bounds(),
        v = project({ x: 0, y: 0 });
      const w = width() / view.k,
        h = height() / view.k;
      if (gesture?.type !== 'map') {
        const left = Math.min(b.x, v.x),
          top = Math.min(b.y, v.y);
        const bw = Math.max(b.x + b.w, v.x + w) - left,
          bh = Math.max(b.y + b.h, v.y + h) - top;
        const k = Math.min(142 / bw, 82 / bh);
        mini = { k, x: 80 - (left + bw / 2) * k, y: 50 - (top + bh / 2) * k };
      }
      const rect = (p, w, h, c) =>
        '<rect class="acv-' +
        c +
        '" x="' +
        p.x +
        '" y="' +
        p.y +
        '" width="' +
        w +
        '" height="' +
        h +
        '" rx="' +
        Math.min(14, 2 / mini.k) +
        '"/>';
      map.innerHTML =
        '<g transform="translate(' +
        mini.x +
        ' ' +
        mini.y +
        ') scale(' +
        mini.k +
        ')">' +
        links.map((l) => '<path d="' + line(l) + '"/>').join('') +
        pos.map((p, i) => rect(p, W, H, nodes[i].id === api.selected() ? 'current' : 'block')).join('') +
        rect(v, w, h, 'viewport') +
        '</g>';
    }
    function paintView() {
      world.style.transform = 'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.k + ')';
      let step = GRID * view.k;
      while (step < 12) step *= 2;
      el.style.backgroundSize = step + 'px ' + step + 'px';
      el.style.backgroundPosition = view.x - step / 2 + 'px ' + (view.y - step / 2) + 'px';
      $('[data-act="reset"]').textContent = Math.round(view.k * 100) + '%';
      paintMap();
    }
    function place(p, k = view.k, anchor = center()) {
      view = { x: anchor.x - p.x * k, y: anchor.y - p.y * k, k };
      paintView();
    }
    function fit() {
      if (!width() || !height()) return;
      initial = !nodes.length;
      const b = bounds();
      const k = clamp(Math.min((width() - 136) / b.w, (height() - 144) / b.h), 0.08, 1.06);
      place({ x: b.x + b.w / 2, y: b.y + b.h / 2 }, k, { x: width() / 2 + 12, y: height() / 2 - 16 });
    }
    function focus(id) {
      const p = pos[nodes.findIndex((n) => n.id === id)];
      if (p) place({ x: p.x + W / 2, y: p.y + H / 2 }, Math.max(0.85, view.k));
    }
    function zoom(k, anchor = center()) {
      place(project(anchor), clamp(k, 0.08, 2.5), anchor);
    }
    function port(i, field) {
      const p = pos[i];
      return { x: p.x + (field === 'input' ? -7 : W + 5), y: p.y + portY[field] };
    }
    function line(l) {
      return curve(port(l.i, l.field), port(l.to, 'input'));
    }
    function paintEdges() {
      edges.innerHTML = links
        .map((l) => {
          const active = selectedEdge === l.key;
          const tone = active ? 'active' : l.implicit ? 'quiet' : 'main';
          const title = l.implicit ? '默认顺序' : l.field === 'next' ? '成功跳转' : '异常跳转';
          const d = line(l);
          return (
            '<g data-edge="' +
            l.key +
            '" class="acv-edge acv-' +
            tone +
            (l.field === 'on_error' ? ' acv-error' : '') +
            '"><title>' +
            title +
            '</title><path class="acv-stroke" d="' +
            d +
            '" marker-end="url(#' +
            uid +
            tone +
            ')"/><path class="acv-hit" d="' +
            d +
            '"/></g>'
          );
        })
        .join('');
    }
    function paintCards() {
      const incoming = new Set(links.map((l) => l.to));
      const connected = new Set(links.map((l) => l.key));
      cards.innerHTML = nodes
        .map((n, i) => {
          const on = n.enabled !== false,
            py = n.type === 'python',
            name = esc(n.name || '未命名节点');
          const dot = (field, title, linked) =>
            '<button type="button" class="acv-pin acv-' +
            field +
            (linked ? ' acv-used' : '') +
            '" data-port="' +
            field +
            '" title="' +
            title +
            '" aria-label="' +
            title +
            '"></button>';
          return (
            '<div class="acv-card' +
            (api.selected() === n.id ? ' acv-selected' : '') +
            (!on ? ' acv-off' : '') +
            '" data-node="' +
            i +
            '" style="transform:translate(' +
            pos[i].x +
            'px,' +
            pos[i].y +
            'px)">' +
            '<div class="acv-heading"><span class="acv-type">' +
            svg(py ? 'python' : 'empty') +
            '</span><div class="acv-name"><strong title="' +
            name +
            '">' +
            name +
            '</strong><div><span>#' +
            String(i + 1).padStart(2, '0') +
            '</span>' +
            (py ? 'Python' : '空节点') +
            '</div></div>' +
            button('more', '节点菜单') +
            '</div>' +
            '<div class="acv-body"><button type="button" data-act="toggle" title="' +
            (on ? '停用节点' : '启用节点') +
            '"><i></i>' +
            (on ? '已启用' : '已停用') +
            '</button><div class="acv-outputs"><span>' +
            svg('next') +
            '成功</span><span>' +
            svg('on_error') +
            '异常</span></div></div>' +
            dot('input', '输入', incoming.has(i)) +
            dot('next', '成功 · 拖到目标节点', connected.has(keyOf(i, 'next'))) +
            dot('on_error', '异常 · 拖到目标节点', connected.has(keyOf(i, 'on_error'))) +
            '</div>'
          );
        })
        .join('');
    }
    function tools() {
      el.classList.toggle('acv-hand', hand || space);
      el.classList.toggle('acv-locked', locked);
      for (const [key, on] of [
        ['select', !hand],
        ['hand', hand],
        ['lock', locked],
      ])
        $('[data-act="' + key + '"]').setAttribute('aria-pressed', on);
      const lock = $('[data-act="lock"]');
      lock.innerHTML = svg(locked ? 'lock' : 'unlock');
      lock.title = locked ? '解锁编辑' : '锁定编辑';
      lock.setAttribute('aria-label', lock.title);
      el.querySelectorAll(
        '[data-act="empty"],[data-act="python"],[data-act="layout"],[data-act="toggle"]',
      ).forEach((b) => (b.disabled = locked));
      hint.textContent = wire
        ? wire.field === 'input'
          ? '选择来源输出端口 · Esc 取消'
          : '选择目标节点 · Esc 取消'
        : !nodes.length
          ? '暂无节点'
          : '';
    }
    function refresh() {
      if (controller.signal.aborted) return;
      const next = api.nodes();

      if (context) closeMenu();
      if (gesture?.type === 'drag' && next[gesture.i]?.id !== gesture.id) gesture = null;
      if (wire && next[wire.i]?.id !== wire.id) cancel();
      nodes = next;
      pos = layout(true);
      if (gesture?.type === 'drag' && gesture.moved) pos[gesture.i] = gesture.p;
      const ids = new Map(nodes.map((n, i) => [n.id, i]));
      links = [];
      nodes.forEach((n, i) => {
        for (const field of ['next', 'on_error']) {
          const implicit = n[field] == null && field === 'next';
          const to = implicit ? i + 1 : ids.get(n[field]);
          if (pos[to]) links.push({ i, field, to, implicit, key: keyOf(i, field) });
        }
      });
      if (api.selected() != null || !links.some((l) => l.key === selectedEdge)) selectedEdge = null;
      paintCards();
      paintEdges();
      tools();
      if (initial) fit();
      else paintView();
    }
    function closeMenu() {
      menu.hidden = true;
      context = null;
    }
    function cancel() {
      wire = null;
      preview.removeAttribute('d');
      el.classList.remove('acv-wiring');
      $('.acv-target')?.classList.remove('acv-target');
      $('.acv-start')?.classList.remove('acv-start');
      closeMenu();
      tools();
    }
    function selectEdge(key) {
      api.select(null);
      selectedEdge = key;
      paintEdges();
    }
    function disconnect(key) {
      const l = links.find((item) => item.key === key);
      if (!l || locked) return;
      if (l.implicit) return api.toast('默认顺序随数组排列，拖动成功端口可指定跳转');
      selectedEdge = null;
      api.change(() => {
        nodes[l.i][l.field] = null;
      });
      if (l.field === 'next' && nodes[l.i + 1]) api.toast('已恢复默认顺序');
    }
    function openMenu(p, i, key) {
      cancel();
      context = { i, key, p: project(p) };
      const labels = [];
      if (key) {
        const l = links.find((item) => item.key === key);
        if (!l) return closeMenu();
        labels.push([
          'cut',
          l.implicit ? '默认顺序 · 不可断开' : l.field === 'next' ? '取消成功跳转' : '断开异常连线',
          locked || l.implicit,
        ]);
      } else if (nodes[i]) {
        labels.push(
          ['fit', '居中显示'],
          ['toggle', nodes[i].enabled === false ? '启用节点' : '停用节点', locked],
          ['duplicate', '复制节点', locked],
          ['remove', '删除节点', locked],
        );
      } else
        labels.push(
          ['empty', '新增空节点', locked],
          ['python', '新增 Python 节点', locked],
          ['layout', '自动排版', locked],
          ['fit', '适配画布'],
        );
      menu.innerHTML = labels
        .map(
          ([a, t, d]) =>
            '<button type="button" data-act="' +
            a +
            '"' +
            (d ? ' disabled' : '') +
            '>' +
            svg(a) +
            t +
            '</button>',
        )
        .join('');
      menu.hidden = false;
      menu.style.left = clamp(p.x, 4, width() - menu.offsetWidth - 6) + 'px';
      menu.style.top = clamp(p.y, 4, height() - menu.offsetHeight - 6) + 'px';
    }
    function add(type, at) {
      const p = at || project(center());
      let x = p.x - W / 2,
        y = p.y - H / 2;
      if (api.snap()) {
        x = snap(x);
        y = snap(y);
      }
      // Search the nearest free slot instead of obscuring a node in the middle.
      if (!at) {
        const free = (a, b) => !pos.some((q) => Math.abs(q.x - a) < W + 36 && Math.abs(q.y - b) < H + 32);
        for (let ring = 0; !free(x, y); ring++) {
          const origin = project(center());
          const a = snap(origin.x - W / 2),
            b = snap(origin.y - H / 2);
          const points = [
            [a, b + (ring + 1) * 192],
            [a, b - (ring + 1) * 192],
            [a + (ring + 1) * 320, b],
            [a - (ring + 1) * 320, b],
          ];
          const hit = points.find(([x, y]) => free(x, y));
          if (hit) {
            [x, y] = hit;
            break;
          }
        }
      }
      api.add(type, x, y, pos);
      const px = x * view.k + view.x,
        py = y * view.k + view.y;
      if (px < 60 || py < 10 || px + W * view.k > width() - 10 || py + H * view.k > height() - 50) fit();
    }
    function action(a, ctx) {
      cancel();
      const i = ctx?.i,
        n = nodes[i];
      if (a === 'select' || a === 'hand') {
        hand = a === 'hand';
        tools();
      } else if (a === 'lock') {
        locked = !locked;
        tools();
      } else if (a === 'fit') n ? focus(n.id) : fit();
      else if (a === 'plus') zoom(view.k * 1.2);
      else if (a === 'minus') zoom(view.k / 1.2);
      else if (a === 'reset') zoom(1);
      else if (!locked) {
        if (a === 'empty' || a === 'python') add(a, ctx?.p);
        if (a === 'cut') disconnect(ctx.key);
        if (a === 'toggle' && n)
          api.change(() => {
            n.enabled = n.enabled === false;
          });
        if (a === 'remove' && n) api.remove(n.id);
        if (a === 'duplicate' && n) api.duplicate(n.id);
        if (a === 'layout' && nodes.length) {
          const points = layout(false);
          if (nodes.some((n, i) => n.x !== points[i].x || n.y !== points[i].y))
            api.change(() => nodes.forEach((n, i) => Object.assign(n, points[i])));
          fit();
        }
      }
    }
    function nodeIndex(target) {
      return Number(target?.closest('[data-node]')?.dataset.node);
    }
    function wireTarget(target) {
      const i = nodeIndex(target),
        field = target?.closest('[data-port]')?.dataset.port;
      if (!nodes[i] || i === wire.i) return null;
      if (wire.field === 'input') return field && field !== 'input' ? { i, field, to: wire.i } : null;
      return !field || field === 'input' ? { i: wire.i, field: wire.field, to: i } : null;
    }
    function drawWire(p, target) {
      const l = wireTarget(target);
      $('.acv-target')?.classList.remove('acv-target');
      if (l) target.closest('[data-node]').classList.add('acv-target');
      const origin = port(wire.i, wire.field),
        cursor = project(p);
      if (!l && Math.hypot(cursor.x - origin.x, cursor.y - origin.y) < 16) {
        preview.removeAttribute('d');
        return;
      }
      preview.setAttribute(
        'd',
        l ? line(l) : wire.field === 'input' ? curve(cursor, origin) : curve(origin, cursor),
      );
      preview.setAttribute('marker-end', 'url(#' + uid + 'active)');
      preview.classList.toggle('acv-dashed', (l?.field || wire.field) === 'on_error');
    }
    function finishWire(target) {
      const l = wireTarget(target);
      cancel();
      if (!l || locked) return;
      const id = nodes[l.to].id,
        source = nodes[l.i];
      if (source[l.field] !== id)
        api.change(() => {
          source[l.field] = id;
        });
    }
    function navigate(e) {
      const b = map.getBoundingClientRect();
      place({
        x: (((e.clientX - b.left) * 160) / b.width - mini.x) / mini.k,
        y: (((e.clientY - b.top) * 100) / b.height - mini.y) / mini.k,
      });
    }
    listen(el, 'click', (e) => {
      const btn = e.target.closest('[data-act]');
      if (!btn || gesture || e.ctrlKey) return;
      const i = nodeIndex(btn);
      if (btn.dataset.act === 'more') {
        const box = btn.getBoundingClientRect();
        openMenu(screen({ clientX: box.left, clientY: box.bottom }), i);
      } else action(btn.dataset.act, menu.contains(btn) ? context : { i });
    });
    listen(el, 'contextmenu', (e) => {
      e.preventDefault();
      if (gesture || e.target.closest('.acv-panel,.acv-menu,.acv-map')) return;
      const i = nodeIndex(e.target),
        key = e.target.closest('[data-edge]')?.dataset.edge;
      if (key) selectEdge(key);
      else if (nodes[i]) api.select(nodes[i].id);
      openMenu(screen(e), i, key);
    });
    listen(
      document,
      'pointerdown',
      (e) => {
        if (!el.contains(e.target)) cancel();
      },
      { capture: true },
    );
    listen(el, 'pointerdown', (e) => {
      if (gesture || e.ctrlKey || e.button > 1 || e.target.closest('.acv-menu')) return;
      closeMenu();
      if (e.target.closest('[data-act],.acv-panel') && !(wire && e.target.closest('[data-node]'))) return;
      el.focus({ preventScroll: true });
      e.preventDefault();
      const p = screen(e),
        i = nodeIndex(e.target),
        field = e.target.closest('[data-port]')?.dataset.port;
      const edge = e.target.closest('[data-edge]')?.dataset.edge;
      const begin = (type, data = {}) => {
        gesture = { type, start: p, pointer: e.pointerId, ...data };
        el.setPointerCapture(e.pointerId);
      };
      if (map.contains(e.target)) {
        cancel();
        begin('map');
        navigate(e);
        return;
      }
      if (e.button === 1 || hand || space) {
        cancel();
        begin('pan', { view });
        el.classList.add('acv-panning');
        return;
      }
      if (wire) {
        finishWire(e.target);
        return;
      }
      if (field && !locked) {
        selectedEdge = null;
        paintEdges();
        wire = { i, id: nodes[i].id, field };
        el.classList.add('acv-wiring');
        e.target.closest('[data-port]').classList.add('acv-start');
        begin('wire');
        tools();
        return;
      }
      if (edge) {
        selectEdge(edge);
        return;
      }
      selectedEdge = null;
      if (nodes[i]) {
        if (!locked) begin('drag', { i, id: nodes[i].id, origin: pos[i], before: pos.slice() });
        api.select(nodes[i].id);
      } else {
        begin('pan', { view });
        api.select(null);
      }
    });
    listen(el, 'pointermove', (e) => {
      const g = gesture,
        p = screen(e);
      if (g && e.pointerId !== g.pointer) return;
      if (wire) drawWire(p, document.elementFromPoint(e.clientX, e.clientY));
      if (!g) return;
      const dx = p.x - g.start.x,
        dy = p.y - g.start.y;
      if (!g.moved && Math.hypot(dx, dy) < 3) return;
      g.moved = true;
      if (g.type === 'map') navigate(e);
      if (g.type === 'pan') {
        view = { x: g.view.x + dx, y: g.view.y + dy, k: g.view.k };
        el.classList.add('acv-panning');
        paintView();
      }
      if (g.type === 'drag') {
        const round = api.snap() ? snap : Math.round;
        g.p = { x: round(g.origin.x + dx / view.k), y: round(g.origin.y + dy / view.k) };
        pos[g.i] = g.p;
        cards.children[g.i].style.transform = 'translate(' + g.p.x + 'px,' + g.p.y + 'px)';
        paintEdges();
        paintMap();
      }
    });
    function stop(e, abort = false) {
      const g = gesture;
      if (!g || (e && g.pointer !== e.pointerId)) return;
      gesture = null;
      el.classList.remove('acv-panning');
      if (el.hasPointerCapture(g.pointer)) el.releasePointerCapture(g.pointer);
      if (abort) {
        cancel();
        refresh();
        return;
      }
      if (g.type === 'map') paintMap();
      if (!g.moved) return;
      if (g.type === 'wire' && wire) finishWire(document.elementFromPoint(e.clientX, e.clientY));
      if (g.type === 'drag' && nodes[g.i]?.id === g.id && (g.p.x !== g.origin.x || g.p.y !== g.origin.y)) {
        // Freeze untouched fallback positions in the same undo step so dragging
        // one card cannot cause another to jump into its former slot.
        api.change(() =>
          nodes.forEach((n, i) => {
            if (i === g.i) Object.assign(n, g.p);
            else if (g.before[i] && (!Number.isFinite(n.x) || !Number.isFinite(n.y)))
              Object.assign(n, g.before[i]);
          }),
        );
      }
    }
    listen(el, 'pointerup', (e) => stop(e));
    listen(el, 'pointercancel', (e) => stop(e, true));
    listen(el, 'lostpointercapture', (e) => stop(e, true));
    listen(
      el,
      'wheel',
      (e) => {
        e.preventDefault();
        if (gesture) return;
        closeMenu();
        const p = screen(e);
        zoom(view.k * Math.exp(-clamp(e.deltaY * (e.deltaMode ? 16 : 1), -240, 240) * 0.0016), p);
        if (wire) drawWire(p, document.elementFromPoint(e.clientX, e.clientY));
      },
      { passive: false },
    );
    listen(el, 'keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'Escape') {
        stop(null, true);
        cancel();
        selectedEdge = null;
        paintEdges();
      } else if (gesture || wire) return;
      else if (e.code === 'Space' && !e.target.closest('button')) {
        space = true;
        tools();
      } else if (e.code === 'KeyV') action('select');
      else if (e.code === 'KeyH') action('hand');
      else if (e.code === 'KeyF') fit();
      else if (e.key === 'Delete' || e.key === 'Backspace') {
        if (!locked && !e.repeat) {
          if (selectedEdge) disconnect(selectedEdge);
          else if (api.selected() != null) api.remove(api.selected());
        }
      } else return;
      e.preventDefault();
      e.stopPropagation();
    });
    listen(window, 'keyup', (e) => {
      if (space && e.code === 'Space') {
        space = false;
        tools();
      }
    });
    listen(window, 'blur', () => {
      space = false;
      stop(null, true);
      cancel();
    });
    const observer = new ResizeObserver(() => {
      if (initial) fit();
      else paintMap();
    });
    observer.observe(el);
    refresh();
    return {
      refresh,
      fit,
      focus,
      destroy() {
        controller.abort();
        observer.disconnect();
        el.remove();
      },
    };
  };
})();
