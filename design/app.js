(function app() {
  'use strict';
  const db = ArisBackend,
    $ = (s, r = document) => r.querySelector(s),
    $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (x) =>
    String(x ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
  const paths = {
    back: 'M20 12H4m7-7-7 7 7 7',
    close: 'M6 6l12 12M6 18 18 6',
    save: 'M5 3h12l4 4v14H3V3h2m3 0v7h8V3M7 21v-7h10v7',
    copy: 'M9 9h12v12H9zM6 15H3V3h12v3',
    trash: 'M3 6h18m-13 0V3h8v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
    undo: 'M9 5l-6 6 6 6m-6-6h11a6 6 0 0 1 6 6v2',
    redo: 'M15 5l6 6-6 6m6-6H10a6 6 0 0 0-6 6v2',
    down: 'M6 9l6 6 6-6',
    up: 'M6 15l6-6 6 6',
    code: 'M7 7l-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',
    download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    upload: 'M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5',
    refresh: 'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
    book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
    screen: 'M3 4h18v13H3zM8 21h8m-4-4v4',
    panel: 'M3 4h18v16H3zM14 4v16',
    expand: 'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',
    power: 'M12 3v9m-6-6a9 9 0 1 0 12 0',
    cube: 'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5m-9 5v10',
    pause: 'M8 5v14M16 5v14',
    file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h5',
  };
  const icon = (k) =>
    `<svg class="i" aria-hidden="true" viewBox="0 0 24 24">${paths[k] ? `<path d="${paths[k]}"/>` : `<use href="#i-${k}"/>`}</svg>`;
  const btn = (action, k, label, cls = '', attrs = '') =>
    `<button type="button" class="act-btn ${cls}" data-action="${action}" aria-label="${label}" title="${label}" ${attrs}>${icon(k)}</button>`;
  const glyph = (k) => `<span class="glyph">${icon(k)}</span>`;
  const opt = (pairs, value) =>
    pairs
      .map(
        ([v, label]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(label)}</option>`,
      )
      .join('');
  const empty = (label) => `<div class="blank">${icon('cube')}${esc(label)}</div>`;
  const prefs = { snap: true, minimap: true, motion: 'on' };
  try {
    Object.assign(prefs, JSON.parse(localStorage.getItem('aris-prefs')));
  } catch {}
  // Preserve the meaning of the previous boolean switch, including explicit off.
  if (typeof prefs.motion === 'boolean') prefs.motion = prefs.motion ? 'on' : 'off';
  function applyPrefs() {
    const still = prefs.motion === 'off' || (prefs.motion === 'system' && reducedMotion.matches);
    document.documentElement.classList.toggle('still', still);
    if (still) {
      finishEntrance();
      for (const a of nameEl.getAnimations({ subtree: true })) a.finish();
    }
  }
  reducedMotion.addEventListener('change', applyPrefs);
  applyPrefs();
  let current,
    taskId,
    toastTimer,
    stats = 'history',
    filter = '',
    query = '',
    level = '',
    paused = false;
  const chosen = () => db.chains.find((c) => c.id === current),
    running = (c) => db.running.find((r) => r.id === c?.id);
  function toast(text) {
    const t = $('#toast');
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.hidden = true), 3300);
  }
  const popup = $('#popup');
  function dialog(title, content, actions = [['close', '关闭']]) {
    popup.innerHTML = `<div class="panel-head"><h2>${esc(title)}</h2>${btn('dismiss', 'close', '关闭', 'plain')}</div><div class="dialog-body">${content}</div><footer>${actions.map(([v, t]) => `<button type="button" class="textbtn" data-answer="${v}">${t}</button>`).join('')}</footer>`;
    popup.returnValue = '';
    popup.showModal();
    return new Promise((resolve) =>
      popup.addEventListener('close', () => resolve(popup.returnValue), { once: true }),
    );
  }
  popup.onclick = (e) => {
    const b = e.target.closest('[data-answer]');
    if (b) popup.close(b.dataset.answer);
    else if (e.target.closest('[data-action=dismiss]')) popup.close();
  };
  const ask = async (title, text, action) =>
    (await dialog(title, `<p>${esc(text)}</p>`, [
      ['no', '取消'],
      ['yes', action],
    ])) === 'yes';
  function download(name, data) {
    const url = URL.createObjectURL(new Blob([data], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function go(area) {
    if (area !== 'manage') board.suspend();
    const tab = $('.tab[data-area="' + area + '"]');
    slideTo(tab);
    tabs.forEach((t) =>
      t === tab ? t.setAttribute('aria-current', 'page') : t.removeAttribute('aria-current'),
    );
    touched = true;
    setName(tab.getAttribute('aria-label'));
    document.body.dataset.area = area;
    document.title = 'Aris · ' + curName;
    render();
    enterArea(area);
  }
  const pad = (x) => String(x).padStart(2, '0');
  function date(v, sec = false) {
    const d = new Date(v);
    if (!v || !Number.isFinite(+d)) return '—';
    return (
      `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}` +
      (sec ? ':' + pad(d.getSeconds()) : '')
    );
  }
  const labels = {
    ok: '成功',
    fail: '失败',
    stopped: '已停止',
    abort: '中止',
    run: '运行中',
    stopping: '停止中',
    manual: '手动',
    ready: '就绪',
    idle: '已停用',
  };
  const badge = (key) =>
    `<span class="badge ${Object.hasOwn(labels, key) ? key : 'idle'}"><i></i>${esc(labels[key] || key)}</span>`;
  function state(c) {
    const run = running(c);
    if (run) return run.stopping ? 'stopping' : 'run';
    if (!c.enabled) return 'idle';
    const h = db.history.find((h) => h.id === c.id);
    if (['fail', 'abort'].includes(h?.state)) return h.state;
    return c.schedule.mode === 'manual' ? 'manual' : 'ready';
  }
  function schedule(c) {
    const s = c.schedule;
    return (
      {
        manual: '手动触发',
        daily: '每日 ' + (s.times || []).join(' / '),
        interval: `每 ${s.every_hours} 小时`,
        once: '单次 ' + date(s.at),
      }[s.mode] || s.mode
    );
  }
  const chainGlyph = (c) => glyph(c.kind === 'temp' ? 'bolt' : 'chain');
  function runButton(c, cls = '') {
    const run = running(c);
    return btn(
      'run',
      run ? 'stop' : 'play',
      run ? '停止' : db.demo ? '模拟运行' : '运行',
      cls,
      `data-id="${esc(c.id)}" ${!db.connected || run?.stopping || (!run && !c.enabled) ? 'disabled' : ''}`,
    );
  }
  function overview() {
    const list = [...db.chains].sort(
      (a, b) => (Date.parse(a.next_run) || Infinity) - (Date.parse(b.next_run) || Infinity),
    );
    const next = list.find((c) => c.enabled && c.next_run),
      h = db.history.slice(0, 10),
      n = db.running.length;
    $('.metrics').innerHTML = [
      ['执行链', list.length, `${list.filter((c) => c.enabled).length} 条已启用`, 'chain', 'manage'],
      ['运行中', n, n ? db.running[0].name : '空闲', 'play', 'running'],
      [
        '最近失败',
        h.filter((a) => ['fail', 'abort'].includes(a.state)).length,
        `最近 ${h.length} 次记录`,
        'warn',
        'history',
      ],
      [
        '最近计划',
        next ? date(next.next_run).slice(6) : '—',
        next ? date(next.next_run).slice(0, 5) : '暂无计划',
        'cal',
        'manage',
      ],
    ]
      .map(
        ([title, val, hint, k, a]) =>
          `<button class="card metric rv" data-action="${a}"><span class="metric-name">${title}</span><strong class="metric-value">${val}</strong><span class="metric-hint clip">${esc(hint)}</span>${glyph(k)}</button>`,
      )
      .join('');
    $('#upcoming').innerHTML =
      list
        .map(
          (c) =>
            `<tr data-action="choose" tabindex="0" data-id="${esc(c.id)}"><td><div class="table-name">${chainGlyph(c)}<div><div class="chain-name">${esc(c.name)}</div><div class="chain-meta">${esc(schedule(c))}</div></div></div></td><td class="time">${date(c.next_run)}</td><td>${badge(state(c))}</td><td class="act">${runButton(c, 'plain')}</td></tr>`,
        )
        .join('') || `<tr><td colspan="4">${empty('暂无执行链')}</td></tr>`;
    $('.activity-list').innerHTML =
      [
        ...db.running.map((r) => ({ ...r, time: r.start, state: r.stopping ? 'stopping' : 'run' })),
        ...db.history.slice(0, 12),
      ]
        .map(
          (r) =>
            `<li class="activity-row" tabindex="0" data-action="record" data-id="${esc(r.id)}">${glyph({ ok: 'check', run: 'play', stopped: 'stop' }[r.state] || 'warn')}<div class="cell"><strong>${esc(r.name)}</strong><small>${date(r.time, true)}</small></div>${badge(r.state)}</li>`,
        )
        .join('') || empty('暂无记录');
  }
  const search = $('#search-chains');
  const board = createTaskBoard({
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
  });
  function manage() {
    if (!chosen()) {
      current = db.chains[0]?.id;
      taskId = null;
    }
    board.render(chosen());
  }
  function status() {
    const host = $('.ws-status');
    host.innerHTML = `<section class="panel rv"><div class="panel-head"><div class="segments">${[
      ['running', '运行中'],
      ['history', '运行记录'],
      ['logs', '日志'],
    ]
      .map(
        ([id, name]) =>
          `<button data-action="stat" data-key="${id}" aria-pressed="${id === stats}">${name}</button>`,
      )
      .join(
        '',
      )}</div><div class="filters"><select id="chain-filter" aria-label="筛选执行链">${opt([['', '全部执行链'], ...new Map([...db.chains, ...db.history].map((c) => [c.name, c.name]))], filter)}</select>${
      stats === 'logs'
        ? `<select id="level" aria-label="日志级别">${opt(
            [
              ['', '全部级别'],
              ['info', '信息'],
              ['warn', '警告'],
              ['error', '错误'],
              ['debug', '调试'],
            ],
            level,
          )}</select>`
        : ''
    }<input type="search" aria-label="搜索" placeholder="搜索" id="status-query" value="${esc(query)}">${stats === 'logs' ? btn('pause', paused ? 'play' : 'pause', paused ? '继续' : '暂停滚动') : ''}${btn('refresh', 'refresh', '刷新')}${btn('download', 'download', '导出记录')}</div></div><div id="records"></div></section>`;
    $('#status-query').oninput = (e) => {
      query = e.target.value;
      records();
    };
    $('#chain-filter').onchange = (e) => {
      filter = e.target.value;
      records();
    };
    if ($('#level'))
      $('#level').onchange = (e) => {
        level = e.target.value;
        records();
      };
    records();
  }
  function filtered() {
    return db[stats].filter(
      (r) =>
        (!filter || r.name === filter) &&
        (stats !== 'logs' || !level || r.level === level) &&
        [r.name, r.message, r.task, r.node].join(' ').toLowerCase().includes(query.toLowerCase()),
    );
  }
  function records() {
    const host = $('#records');
    if (!host) return;
    const rows = filtered();
    const old = host.scrollTop;
    host.onscroll = null;
    if (!rows.length) {
      host.innerHTML = empty(stats === 'running' ? '暂无运行中的执行链' : '暂无记录');
      return;
    }
    if (stats === 'logs') {
      host.innerHTML = `<div class="log-lines" style="height:${rows.length * 36}px"></div>`;
      const paint = () => {
        const start = Math.max(0, Math.floor(host.scrollTop / 36) - 3);
        $('.log-lines', host).innerHTML = rows
          .slice(start, start + Math.ceil(host.clientHeight / 36) + 6)
          .map(
            (r, i) =>
              `<button class="log-line" data-action="log-row" data-index="${i + start}" style="top:${(start + i) * 36}px"><time>${date(r.time, true)}</time><b>${esc(r.level.toUpperCase())}</b><span class="clip">${esc(r.name)}</span><span class="clip">${esc(r.message)}</span></button>`,
          )
          .join('');
      };
      host.onscroll = paint;
      host.scrollTop = paused ? old : host.scrollHeight;
      paint();
      return;
    }
    const live = stats === 'running';
    host.innerHTML = `<table class="data-table"><thead><tr>${(live ? ['执行链', '任务 / 节点', '开始时间', '状态', ''] : ['执行链', '开始时间', '耗时', '状态', '详情']).map((x) => `<th>${x}</th>`).join('')}</tr></thead><tbody>${rows.map((r, i) => `<tr data-action="record-detail" data-index="${i}" tabindex="0"><td><b>${esc(r.name)}</b></td>${live ? `<td>${esc([r.task, r.node].filter(Boolean).join(' / ') || '—')}</td><td class="time">${date(r.start, true)}</td><td>${badge(r.stopping ? 'stopping' : 'run')}</td><td>${runButton(r)}</td>` : `<td class="time">${date(r.time, true)}</td><td>${r.duration.toFixed(1)} s</td><td>${badge(r.state)}</td><td><span class="clip">${esc(r.message || '—')}</span></td>`}</tr>`).join('')}</tbody></table>`;
    host.scrollTop = old;
  }
  function settings() {
    const item = (k, title, control) =>
      `<div class="setting">${icon(k)}<span>${title}</span>${control}</div>`;
    const toggle = (k) =>
      `<input type="checkbox" role="switch" aria-label="${{ snap: '网格吸附', minimap: '小地图' }[k]}" data-pref="${k}" ${prefs[k] ? 'checked' : ''}>`;
    const motion =
      '<select data-pref="motion" aria-label="动效">' +
      opt(
        [
          ['on', '开启'],
          ['system', '跟随系统'],
          ['off', '关闭'],
        ],
        prefs.motion,
      ) +
      '</select>';
    $('.ws-settings').innerHTML = `<section class="panel rv"><h2>外观</h2>${item(
      'sun',
      '主题',
      `<select id="color-mode" aria-label="主题">${opt(
        [
          ['light', '亮色'],
          ['dark', '暗色'],
          ['system', '跟随系统'],
        ],
        ArisTheme.mode,
      )}</select>`,
    )}${item('play', '动效', motion)}<h2>画布</h2>${item('grid', '网格吸附', toggle('snap'))}${item('panel', '小地图', toggle('minimap'))}</section><section class="panel rv"><h2>工作台</h2>${item('screen', connectionText(), btn('refresh', 'refresh', '刷新连接', 'plain'))}${item('upload', '导入执行链', btn('import', 'upload', '导入 JSON', 'plain'))}${item('download', '导出执行链', btn('export-all', 'download', '导出全部', 'plain'))}${item('book', '文档', btn('docs', 'arrow', '打开文档', 'plain'))}</section>`;
  }
  const connectionText = () =>
    !db.connected ? '后端未连接' : db.demo ? '本地演示' : db.readonly ? '只读' : '已连接';
  function render() {
    $('#connection').innerHTML = icon(db.demo ? 'cube' : 'screen') + `<span>${connectionText()}</span>`;
    $('#connection').title = connectionText();
    if (window.Studio?.opened) {
      Studio.update();
      return;
    }
    ({ overview, manage, status, settings })[document.body.dataset.area]();
    if (!db.connected) {
      const host = $('.ws-' + document.body.dataset.area);
      if (!$('.disconnected', host))
        host.insertAdjacentHTML(
          'afterbegin',
          `<div class="disconnected panel">${icon('warn')} 后端未连接 ${btn('refresh', 'refresh', '重连')}</div>`,
        );
    } else $$('.disconnected').forEach((n) => n.remove());
  }
  function changed() {
    if (
      db.connected &&
      !Studio.opened &&
      document.body.dataset.area === 'status' &&
      $('#chain-filter') &&
      $('#connection span')
    ) {
      $('#chain-filter').innerHTML = opt(
        [['', '全部执行链'], ...new Map([...db.chains, ...db.history].map((c) => [c.name, c.name]))],
        filter,
      );
      $('#connection span').textContent = connectionText();
    }
    if (
      document.body.dataset.area === 'status' &&
      !window.Studio?.opened &&
      db.connected &&
      $('#records') &&
      !$('.disconnected')
    ) {
      records();
      return;
    }
    render();
  }
  const actions = {
    manage: () => go('manage'),
    choose: (b) => {
      current = b.dataset.id;
      taskId = null;
      search.value = '';
      go('manage');
    },
    pick: (b) => {
      if (current === b.dataset.id) return;
      current = b.dataset.id;
      taskId = null;
      manage();
      board.enterDetail();
    },
    recenter: (b) => board.center(b),
    locate: () => board.locate(),
    search: () => {
      search.hidden = !search.hidden;
      search.value = '';
      if (!search.hidden) search.focus();
      manage();
    },
    run: async (b) => {
      const c = db.chains.find((c) => c.id === b.dataset.id) || { id: b.dataset.id };
      if (running(c)) await db.stop(c);
      else await db.run(c);
    },
    edit: (b) => Studio.open(chosen(), b.dataset.task || taskId),
    'chain-config': () => Studio.open(chosen(), null, 'chain'),
    new: () => Studio.open(),
    'new-task': () => Studio.open(chosen(), null, 'add'),
    more: async () => {
      const c = chosen();
      const a = await dialog(
        c.name,
        [
          ['chain-config', 'sliders', '执行链设置'],
          ['toggle', 'power', c.enabled ? '停用' : '启用'],
          ['copy', 'copy', '复制执行链'],
          ['export', 'download', '导出 JSON'],
          ['delete', 'trash', '删除执行链'],
        ]
          .map(([v, k, t]) => `<button class="menu-item" data-answer="${v}">${icon(k)}${t}</button>`)
          .join(''),
        [],
      );
      if (a === 'toggle') await db.save({ ...c, enabled: !c.enabled });
      if (a === 'copy')
        Studio.open({ ...c, id: '', name: c.name + ' 副本', enabled: false, next_run: null }, null, 'chain');
      if (a === 'chain-config') actions[a]();
      if (a === 'export') download(c.name + '.json', JSON.stringify(c, null, 2));
      if (a === 'delete' && (await ask('删除执行链', c.name, '删除'))) await db.remove(c);
    },
    connection: () => {
      if (!Studio.opened) go('settings');
    },
    refresh: async () => {
      await db.refresh();
      render();
      toast('已刷新');
    },
    record: (b) =>
      showStatus(
        running({ id: b.dataset.id }) ? 'running' : 'history',
        db.chains.find((c) => c.id === b.dataset.id)?.name,
      ),
    history: () => showStatus('history'),
    running: () => showStatus('running'),
    logs: () => showStatus('logs', chosen()?.name),
    stat: (b) => {
      stats = b.dataset.key;
      status();
    },
    pause: () => {
      paused = !paused;
      const b = $('[data-action=pause]');
      b.innerHTML = icon(paused ? 'play' : 'pause');
      b.title = paused ? '继续' : '暂停滚动';
      b.setAttribute('aria-label', b.title);
      if (!paused) records();
    },
    download: () => download(`Aris-${stats}.json`, JSON.stringify(filtered(), null, 2)),
    'record-detail': async (b) => {
      const r = filtered()[b.dataset.index];
      const a = await dialog(
        r.name,
        `<p>${date(r.time || r.start, true)}　${badge(r.state || 'run')}</p><pre>${esc(r.message || [r.task, r.node].filter(Boolean).join(' / '))}</pre>`,
        [
          ['cancel', '关闭'],
          ['logs', '日志'],
        ],
      );
      if (a === 'logs') showStatus('logs', r.name);
    },
    'log-row': (b) => {
      const r = filtered()[b.dataset.index];
      return dialog(
        r.name || r.level,
        `<p>${date(r.time, true)} · ${esc(r.level)}</p><pre>${esc(r.message)}</pre>`,
      );
    },
    'export-all': () => download('Aris.json', JSON.stringify(db.chains, null, 2)),
    import: () => $('#import').click(),
    docs: () => docs('settings'),
  };
  function showStatus(k, name = '') {
    stats = k;
    filter = name;
    query = level = '';
    paused = false;
    go('status');
  }
  function docs(anchor) {
    const manual = $('#embedded-manual');
    if (!db.demo) {
      const done = dialog(
        '工作台文档',
        '<iframe id="reader" title="工作台文档" src="manual.html#' + anchor + '"></iframe>',
      );
      popup.classList.add('expanded');
      done.then(() => popup.classList.remove('expanded'));
      return;
    }
    if (!manual) return window.open('manual.html#' + anchor, '_blank', 'noopener');
    const url = URL.createObjectURL(new Blob([manual.textContent], { type: 'text/html;charset=utf-8' }));
    window.open(url + '#' + anchor, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  const anchors = {
    run: 'run',
    logs: 'logs',
    history: 'history',
    new: 'chain',
    edit: 'canvas',
    'new-task': 'task',
    'chain-config': 'chain',
    search: 'manage',
    import: 'files',
    'export-all': 'files',
    'theme-toggle': 'theme',
    connection: 'connection',
    save: 'save',
    check: 'save',
    undo: 'canvas',
    redo: 'canvas',
  };
  document.addEventListener(
    'click',
    (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const b = e.target.closest('[data-action],.tab,[data-act],#theme-toggle');
      docs(
        anchors[b?.dataset.action || b?.id] ||
          b?.dataset.area ||
          (e.target.closest('.acv-pin,.acv-edge')
            ? 'links'
            : e.target.closest('.acv-card')
              ? 'node'
              : Studio.opened
                ? Studio.section()
                : document.body.dataset.area),
      );
    },
    true,
  );
  document.addEventListener('click', async (e) => {
    if (e.target.closest('button:disabled')) return;
    const b = e.target.closest('[data-action],.tab,#theme-toggle');
    if (!b || b.disabled || b.closest('#popup')) return;
    try {
      if (b.matches('.tab')) {
        if (!Studio.opened && b.dataset.area === document.body.dataset.area) return;
        if (Studio.opened && !(await Studio.close())) return;
        go(b.dataset.area);
        return;
      }
      if (b.id === 'theme-toggle') {
        ArisTheme.set(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
        if ($('#color-mode')) $('#color-mode').value = ArisTheme.mode;
        return;
      }
      if (b.closest('#edit-top,#studio')) await Studio.action(b);
      else if (Object.hasOwn(actions, b.dataset.action)) await actions[b.dataset.action](b);
    } catch (err) {
      toast(err.message);
    }
  });
  search.oninput = manage;
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.target.matches('[tabindex="0"][data-action]')) e.target.click();
  });
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (t.id === 'color-mode') ArisTheme.set(t.value);
    if (t.dataset.pref) {
      prefs[t.dataset.pref] = t.type === 'checkbox' ? t.checked : t.value;
      applyPrefs();
      localStorage.setItem('aris-prefs', JSON.stringify(prefs));
    }
  });
  $('#import').onchange = async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    try {
      const raw = JSON.parse(await file.text());
      const array = Array.isArray(raw) ? raw : [raw];
      if (
        !array.length ||
        array.some(
          (c) =>
            !c?.name ||
            !Array.isArray(c.tasks) ||
            !c.schedule ||
            c.tasks.some((t) => !Array.isArray(t.nodes)),
        )
      )
        throw Error('无效的执行链');
      const which =
        array.length === 1
          ? '0'
          : await dialog(
              '选择执行链',
              array
                .map(
                  (c, i) =>
                    `<button class="menu-item" data-answer="${i}">${icon('chain')}${esc(c.name)}</button>`,
                )
                .join(''),
              [],
            );
      if (!which) return;
      const c = array[+which];
      c.id = '';
      c.enabled = false;
      c.next_run = null;
      // A JSON import always starts as a new, disabled draft. Preserve unknown fields.
      const text = (v) => v == null || typeof v === 'string';
      if (
        typeof c.name !== 'string' ||
        !text(c.preamble) ||
        !['manual', 'interval', 'daily', 'once'].includes(c.schedule.mode) ||
        !Array.isArray(c.schedule.times ?? []) ||
        !text(c.schedule.at)
      )
        throw Error('执行链格式无效');
      c.preamble ??= '';
      c.kind ??= 'normal';
      c.schedule.times ??= [];
      for (const t of c.tasks) {
        if (!text(t.id) || typeof t.name !== 'string' || !text(t.preamble)) throw Error('任务格式无效');
        t.id ||= crypto.randomUUID();
        t.enabled ??= true;
        t.preamble ??= '';
        t.retry ??= 0;
        for (const n of t.nodes) {
          if (
            !text(n.id) ||
            typeof n.name !== 'string' ||
            !text(n.code) ||
            !text(n.next) ||
            !text(n.on_error)
          )
            throw Error('节点格式无效');
          n.id ||= crypto.randomUUID();
          n.enabled ??= true;
          n.code ??= '';
          n.type = n.code ? 'python' : n.type || 'empty';
          n.max_visits ??= 100;
          n.on_fail ??= 'next';
        }
      }
      go('manage');
      Studio.open(c, null, 'chain');
    } catch (err) {
      toast(err.message);
    }
  };
  window.UI = {
    db,
    $,
    $$,
    esc,
    btn,
    icon,
    glyph,
    opt,
    toast,
    dialog,
    ask,
    go,
    download,
    prefs,
    running,
    render,
    select(c, t) {
      current = c.id;
      taskId = t;
      search.value = '';
    },
  };
  document.addEventListener('DOMContentLoaded', async () => {
    try {
      await db.init(changed);
    } catch (e) {
      render();
      toast(e.message);
    }
    if (location.hash === '#manage' || (location.hash === '#mindmap' && db.chains.length)) {
      go('manage');
      if (location.hash === '#mindmap') Studio.open(chosen());
    } else enterArea('overview');
  });
})();
