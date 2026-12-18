'use strict';
function createTaskBoard({
  db,
  $,
  esc,
  icon,
  btn,
  badge,
  state,
  schedule,
  date,
  runButton,
  empty,
  chainGlyph,
  search,
}) {
  const list = $('#chain-list'),
    host = $('#detail-layer'),
    maps = new WeakMap();
  const cross =
    '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/></svg>';
  let chain,
    prevList,
    prevHeader,
    prevRun,
    prevGraph,
    live,
    drag,
    serial = 0,
    cards = [];
  // In-page chain selection is separate from the shared workspace entrance.
  let detailMotion;
  function cancelMotion() {
    detailMotion?.cancel();
    detailMotion = null;
  }
  reducedMotion.addEventListener('change', () => {
    if (!motionEnabled()) cancelMotion();
  });
  function enterDetail() {
    finishEntrance();
    cancelMotion();
    if (!motionEnabled()) return;
    detailMotion = host.animate(
      [
        { opacity: 0.66, transform: 'translateY(5px)' },
        { opacity: 1, transform: 'none' },
      ],
      { id: 'manage-detail', duration: 140, easing: 'cubic-bezier(.2,.74,.28,1)' },
    );
  }
  function suspend() {
    cancelMotion();
    endDrag();
  }
  const lazy = new IntersectionObserver(
    (entries) => {
      for (const e of entries) if (e.isIntersecting && e.target.isConnected) draw(e.target);
    },
    { rootMargin: '250px' },
  );
  function sidebar(c) {
    const term = search.value.trim().toLowerCase();
    const rows = db.chains.filter(
      (c) =>
        !term ||
        c.name.toLowerCase().includes(term) ||
        c.tasks.some((t) => t.name.toLowerCase().includes(term)),
    );
    const key = JSON.stringify([
      c?.id,
      term,
      rows.map((x) => [x.id, x.name, x.kind, x.tasks.length, state(x)]),
    ]);
    if (key === prevList) return;
    const switched = c?.id !== chain?.id;
    prevList = key;
    $('#chain-count').textContent = rows.length;
    list.innerHTML =
      rows
        .map(
          (x) =>
            `<button class="chain-pick" data-id="${esc(x.id)}" data-action="pick" aria-pressed="${x.id === c?.id}">${chainGlyph(x)}<span class="pick-name"><b class="clip">${esc(x.name)}</b><small>${x.tasks.length} 个任务</small></span>${badge(state(x))}</button>`,
        )
        .join('') || empty(term ? '无匹配的执行链' : '暂无执行链');
    if (switched) {
      const item = $('.chain-pick[aria-pressed=true]', list);
      if (item)
        requestAnimationFrame(() => {
          if (!item.isConnected) return;
          const a = item.getBoundingClientRect(),
            b = list.getBoundingClientRect();
          if (a.left < b.left || a.right > b.right) list.scrollLeft += a.left - b.left - 8;
          if (a.top < b.top || a.bottom > b.bottom) list.scrollTop += a.top - b.top - 8;
        });
    }
  }
  function build(c) {
    lazy.disconnect();
    cards = [];
    live = null;
    prevRun = prevHeader = null;
    if (!c) {
      host.innerHTML = `<div class="panel no-selection">${empty('暂无执行链')}${btn('new', 'plus', '新建执行链', 'primary')}</div>`;
      return;
    }
    host.innerHTML = `<section class="panel chain-summary"><div class="summary-title"><h2 class="clip">${esc(c.name)}</h2><span class="summary-state"></span><div class="summary-actions acts"></div></div>
 <div class="summary-meta"><span>${icon('cal')}<span class="clip">${esc(schedule(c))}</span></span><span>${icon('clock')}${date(c.next_run)}</span><button data-action="chain-config" title="执行链设置与前置代码">${icon('code')}前置代码</button></div></section>
 <div class="task-bar"><h3>任务</h3><span>${c.tasks.length}</span>${btn('new-task', 'plus', '新建任务', 'plain')}<button data-action="locate" class="current-place" title="定位当前节点" hidden>${cross}<span class="clip" aria-live="polite"></span></button></div>
 <div id="task-stack">${c.tasks.map((t, i) => `<article class="panel task-card${t.enabled === false ? ' task-muted' : ''}"><div class="map-heading"><span class="task-number">${String(i + 1).padStart(2, '0')}</span><h3 class="clip">${esc(t.name)}</h3><small>${t.enabled === false ? '已停用 · ' : ''}${t.nodes.length} 节点</small><div class="map-tools"><button class="act-btn plain" title="复位视图" aria-label="复位视图" data-action="recenter" ${t.nodes.length ? '' : 'disabled'}>${cross}</button>${btn('edit', 'pen', '编辑任务', 'plain', `data-task="${esc(t.id)}"`)}</div></div><div class="mini-stage" tabindex="0" role="group" aria-label="${esc(t.name)} · 只读节点图"></div></article>`).join('') || `<div class="panel">${empty('暂无任务')}</div>`}</div>`;
    cards = [...host.querySelectorAll('.task-card')];
    cards.forEach((card, i) => {
      const area = $('.mini-stage', card);
      maps.set(area, { area, task: c.tasks[i], x: 0, y: 0, active: -1 });
      if (i < 3) draw(area);
      else lazy.observe(area);
    });
  }
  function wire(a, b, offset) {
    const x = a.x + 22,
      y = a.y + offset,
      u = b.x - 24,
      v = b.y,
      k = (u - x) * 0.49;
    if (u - x >= 22) return `M${x} ${y}C${x + k} ${y} ${u - k} ${v} ${u} ${v}`;
    const mid = Math.abs(v - y) < 75 ? Math.max(v, y) + 40 : (v + y) / 2;
    return `M${x} ${y}C${x + 30} ${y} ${x + 30} ${mid} ${x} ${mid}H${u}C${u - 28} ${mid} ${u - 28} ${v} ${u} ${v}`;
  }
  // Only the local viewport moves. No editor, form or writable node references on the map.
  function draw(area) {
    lazy.unobserve(area);
    const m = maps.get(area);
    if (!m || m.world) return m;
    const nodes = m.task.nodes;
    if (!nodes.length) {
      area.classList.add('no-nodes');
      area.textContent = '暂无节点';
      return m;
    }
    const positions = arisNodeLayout(nodes).map(({ x, y }) => ({ x: x * 0.45, y: y * 0.375 }));
    const xs = positions.map((p) => p.x),
      ys = positions.map((p) => p.y);
    const left = Math.min(...xs),
      top = Math.min(...ys),
      width = Math.max(...xs) - left,
      height = Math.max(...ys) - top;
    const points = positions.map((p) => ({ x: p.x - left - width / 2, y: p.y - top - height / 2 }));
    const ids = new Map(nodes.map((n, i) => [n.id, i])),
      marker = 'mini-arrow-' + ++serial,
      strokes = [];
    nodes.forEach((n, i) => {
      for (const field of ['next', 'on_error']) {
        const to = field === 'next' && n.next == null ? i + 1 : ids.get(n[field]);
        if (!points[to]) continue;
        const error = field === 'on_error',
          d = wire(points[i], points[to], n.on_error ? (error ? 7 : -7) : 0);
        strokes.push(
          `<path class="mini-link${error ? ' alternate' : ''}" d="${d}" marker-end="url(#${marker})"/>`,
        );
      }
    });
    area.style.setProperty('--map-height', Math.min(246, Math.max(122, height + 98)) + 'px');
    area.innerHTML = `<div class="mini-world"><svg class="mini-wires" width="1" height="1" aria-hidden="true"><defs><marker id="${marker}" markerWidth="6" markerHeight="7" refX="5" refY="3.5" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0L6 3.5 0 7 1.4 3.5Z"/></marker></defs>${strokes.join('')}</svg>${nodes.map((n, i) => `<span class="map-node${n.enabled === false ? ' muted-node' : ''}" role="img" aria-label="${esc(n.name)}" data-index="${i}" style="left:${points[i].x}px;top:${points[i].y}px">${icon(n.type === 'python' ? 'python' : 'cube')}</span>`).join('')}</div><div class="map-tip" hidden></div>`;
    Object.assign(m, {
      world: $('.mini-world', area),
      points,
      icons: area.querySelectorAll('.map-node'),
      limitX: width / 2 + 55,
      limitY: height / 2 + 30,
    });
    return m;
  }
  function pan(m, x, y) {
    if (!m?.world) return;
    m.x = Math.max(-m.limitX, Math.min(x, m.limitX));
    m.y = Math.max(-m.limitY, Math.min(y, m.limitY));
    m.world.style.transform = `translate3d(${m.x}px,${m.y}px,0)`;
    m.area.style.backgroundPosition = `calc(50% + ${m.x}px) calc(50% + ${m.y}px)`;
    $('.map-tip', m.area).hidden = true;
  }
  function center(button) {
    pan(draw($('.mini-stage', button.closest('.task-card'))), 0, 0);
  }
  function endDrag() {
    if (!drag) return;
    const { area, pointer } = drag;
    drag = null;
    area.classList.remove('panning');
    if (area.hasPointerCapture(pointer)) area.releasePointerCapture(pointer);
  }
  host.addEventListener('pointerdown', (e) => {
    const area = e.target.closest('.mini-stage');
    if (!area || e.button !== 0 || e.ctrlKey || drag) return;
    const m = draw(area);
    if (!m.world) return;
    // Keep the map fixed relative to the pointer during a drag.
    cancelMotion();
    area.focus({ preventScroll: true });
    area.setPointerCapture(e.pointerId);
    area.classList.add('panning');
    $('.map-tip', area).hidden = true;
    drag = { area, m, x: e.clientX - m.x, y: e.clientY - m.y, pointer: e.pointerId };
    e.preventDefault();
  });
  host.addEventListener('pointermove', (e) => {
    if (drag?.pointer === e.pointerId) pan(drag.m, e.clientX - drag.x, e.clientY - drag.y);
  });
  for (const event of ['pointerup', 'pointercancel', 'lostpointercapture'])
    host.addEventListener(event, (e) => {
      if (drag?.pointer === e.pointerId) endDrag();
    });
  host.addEventListener('keydown', (e) => {
    const area = e.target.closest('.mini-stage');
    if (!area) return;
    const m = draw(area);
    const delta = { ArrowUp: [0, 32], ArrowDown: [0, -32], ArrowLeft: [48, 0], ArrowRight: [-48, 0] }[e.key];
    if (delta) {
      e.preventDefault();
      pan(m, m.x + delta[0], m.y + delta[1]);
    } else if (e.key === 'Home') {
      e.preventDefault();
      pan(m, 0, 0);
    }
  });
  host.addEventListener('pointerover', (e) => {
    const el = e.target.closest('.map-node');
    if (!el || drag) return;
    const area = el.closest('.mini-stage'),
      m = maps.get(area),
      i = Number(el.dataset.index),
      n = m.task.nodes[i],
      tip = $('.map-tip', area);
    tip.textContent = n.name + (n.enabled === false ? ' · 已停用' : '');
    tip.hidden = false;
    const w = area.clientWidth,
      h = area.clientHeight,
      y = h / 2 + m.points[i].y + m.y;
    tip.style.left =
      Math.min(w - tip.offsetWidth - 5, Math.max(5, w / 2 + m.points[i].x + m.x - tip.offsetWidth / 2)) +
      'px';
    tip.style.top = (y < 58 ? y + 26 : y - 55) + 'px';
  });
  host.addEventListener('pointerout', (e) => {
    const node = e.target.closest('.map-node');
    if (node) $('.map-tip', node.closest('.mini-stage')).hidden = true;
  });
  function locate() {
    if (!live) return;
    const p = live.points?.[live.active];
    if (p) pan(live, -p.x, -p.y);
    live.area.scrollIntoView({ block: 'nearest' });
  }
  const findIndex = (items, id, name) =>
    id ? items.findIndex((x) => x.id === id) : name ? items.findIndex((x) => x.name === name) : -1;
  function progress() {
    const r = db.connected && db.running.find((r) => r.id === chain.id);
    const key = JSON.stringify([!!r, r?.start, r?.taskId, r?.nodeId, r?.task, r?.node, r?.stopping]);
    if (key === prevRun) return;
    prevRun = key;
    if (live) {
      live.icons?.[live.active]?.classList.remove('executing');
      live.area.closest('.task-card').classList.remove('executing-task');
      live.active = -1;
      live = null;
    }
    const button = $('[data-action=locate]', host);
    button.hidden = !r;
    if (!r) return;
    const ti = findIndex(chain.tasks, r.taskId, r.task),
      t = chain.tasks[ti],
      ni = t ? findIndex(t.nodes, r.nodeId, r.node) : -1;
    $('span', button).textContent =
      [r.task || t?.name, r.node || t?.nodes[ni]?.name].filter(Boolean).join(' / ') || '运行中';
    button.disabled = !t;
    if (!t) return;
    const card = cards[ti];
    card.classList.add('executing-task');
    const m = (live = draw($('.mini-stage', card)));
    m.active = ni;
    if (ni < 0) return;
    m.icons[ni].classList.add('executing');
    // Respect manual panning unless the next node is outside the viewport.
    if (drag?.m !== m) {
      const p = m.points[ni];
      if (
        Math.abs(m.x + p.x) > m.area.clientWidth / 2 - 28 ||
        Math.abs(m.y + p.y) > m.area.clientHeight / 2 - 28
      )
        pan(m, -p.x, -p.y);
    }
  }
  function render(c) {
    $('#btn-new').disabled = db.readonly || !db.connected;
    sidebar(c);
    if (chain !== c || !host.hasChildNodes()) {
      // Rebuild only when the data feeding the previews changes.
      // Backend rescans can replace objects without changing the graph or revision.
      const tag = c
        ? JSON.stringify([
            c.id,
            c.name,
            c.enabled,
            c.schedule,
            c.next_run,
            c.tasks.map((t) => [
              t.id,
              t.name,
              t.enabled,
              t.nodes.map((n) => [n.id, n.name, n.type, n.enabled, n.next, n.on_error, n.x, n.y]),
            ]),
          ])
        : 'empty';
      chain = c;
      if (prevGraph !== tag) {
        endDrag();
        prevGraph = tag;
        build(c);
      }
    }
    if (!c) return;
    const key = JSON.stringify([state(c), db.connected, db.readonly, c.enabled]);
    if (key !== prevHeader) {
      prevHeader = key;
      $('.summary-state', host).innerHTML = badge(state(c));
      $('.summary-actions', host).innerHTML =
        runButton(c, 'primary') +
        btn('edit', 'pen', '编辑') +
        btn('logs', 'log', '日志') +
        btn('more', 'dots', '更多');
      $('[data-action=new-task]', host).disabled = db.readonly || !db.connected;
    }
    progress();
  }
  return { render, center, locate, suspend, enterDetail };
}
