(function editor() {
  'use strict';
  const { db, $, $$, esc, btn, icon, opt, toast, dialog, ask, prefs, running } = UI;
  const host = $('#studio'),
    top = $('#edit-top'),
    uid = () => crypto.randomUUID();
  let draft,
    saved,
    tid,
    nid,
    section,
    canvas,
    cm,
    large,
    undo = [],
    redo = [],
    lastEdit = '',
    lastTime = 0,
    busy = false;
  const task = () => draft.tasks.find((t) => t.id === tid),
    node = () => task()?.nodes.find((n) => n.id === nid);
  const unique = (list, stem) => {
    let name = stem,
      i = 1;
    while (list.some((x) => x.name === name)) name = stem + '_' + ++i;
    return name;
  };
  const newTask = () => ({
    id: uid(),
    name: unique(draft.tasks, '新任务'),
    retry: 0,
    enabled: true,
    preamble: '',
    nodes: [],
  });
  const fresh = () => ({
    id: '',
    name: unique(db.chains, '新执行链'),
    enabled: true,
    kind: 'normal',
    schedule: { mode: 'manual', times: [], at: null, every_hours: 0 },
    next_run: null,
    preamble: '',
    tasks: [],
  });
  const dirty = () => draft && (!draft.id || saved !== JSON.stringify(draft));
  const blocked = () => busy || db.readonly;
  function open(c, t, mode) {
    if (db.readonly && !c?.id) return toast('当前只读');
    draft = c ? structuredClone(c) : fresh();
    saved = JSON.stringify(draft);
    undo = [];
    redo = [];
    lastEdit = '';
    if (!c || mode === 'add') draft.tasks.push(newTask());
    if (c?.id && db.readonly && mode === 'add') {
      draft = null;
      return toast('当前只读');
    }
    tid = mode === 'add' ? draft.tasks.at(-1).id : t || draft.tasks[0]?.id;
    if (!task()) tid = draft.tasks[0]?.id;
    nid = mode ? null : task()?.nodes[0]?.id;
    section = !c || mode === 'chain' || !task() ? 'chain' : node() ? 'node' : 'task';
    document.body.dataset.view = 'mindmap';
    window.scrollTo(0, 0);
    top.hidden = host.hidden = false;
    top.innerHTML = `${btn('back', 'back', '返回管理', 'plain')}<button class="crumb clip" data-action="chain" title="执行链设置"></button><span id="editor-status" class="clip"></span><div class="edit-ops">${btn('undo', 'undo', '撤销 (Ctrl+Z)', 'plain')}${btn('redo', 'redo', '重做 (Ctrl+Y)', 'plain')}<i></i>${btn('check', 'check', '检查执行链', 'plain')}${btn('save', 'save', '保存 (Ctrl+S)', 'primary')}</div>`;
    host.className = '';
    host.innerHTML = `<div class="flow-main"><div class="flow-nav"><div id="tasks"></div>${btn('task-add', 'plus', '添加任务', 'plain')}${btn('inspect', 'panel', '切换属性面板', 'plain')}</div><div id="graph" data-doc="canvas"></div><div id="flow-foot"></div></div><aside id="inspector" class="panel"></aside>`;
    if (innerWidth <= 760 && c && mode !== 'chain' && mode !== 'add') host.classList.add('collapsed');
    mount();
    if (location.hash !== '#mindmap') history.pushState(null, '', '#mindmap');
  }
  function mount() {
    canvas?.destroy();
    canvas = null;
    const root = $('#graph');
    root.innerHTML = '';
    if (task())
      canvas = mountCanvas(root, {
        nodes: () => task().nodes,
        selected: () => nid,
        select,
        change,
        add,
        duplicate,
        remove,
        snap: () => prefs.snap,
        minimap: () => prefs.minimap,
        toast,
      });
    else
      root.innerHTML = `<button class="add-first textbtn" data-action="task-add">${icon('plus')}添加任务</button>`;
    refresh();
  }
  function select(id) {
    nid = id;
    section = node() ? 'node' : 'task';
    if (id) host.classList.remove('collapsed');
    else if (innerWidth <= 760) host.classList.add('collapsed');
    refresh();
  }
  function snapshot() {
    return { data: structuredClone(draft), tid, nid, section };
  }
  function remember(key) {
    const now = Date.now();
    if (!key || key !== lastEdit || now - lastTime > 800) {
      undo.push(snapshot());
      if (undo.length > 70) undo.shift();
    }
    lastEdit = key;
    lastTime = now;
    redo = [];
  }
  function change(fn) {
    if (blocked()) {
      canvas?.refresh();
      return toast('暂不可编辑');
    }
    remember();
    const old = tid;
    fn();
    if (old !== tid) mount();
    else refresh();
  }
  function restore(from, to) {
    if (!from.length || blocked()) return;
    to.push(snapshot());
    const old = tid;
    ({ data: draft, tid, nid, section } = from.pop());
    lastEdit = '';
    if (old !== tid) mount();
    else refresh();
  }
  function add(type, x, y, positions) {
    change(() => {
      task().nodes.forEach((n, i) => Object.assign(n, positions[i]));
      const n = {
        id: uid(),
        name: unique(task().nodes, type === 'python' ? 'Python节点' : '空节点'),
        type,
        enabled: true,
        code: type === 'python' ? 'pass' : '',
        next: null,
        on_error: null,
        expose: false,
        on_fail: 'next',
        max_visits: 100,
        x,
        y,
      };
      task().nodes.push(n);
      nid = n.id;
      section = 'node';
      host.classList.remove('collapsed');
    });
  }
  function duplicate(id) {
    change(() => {
      const src = task().nodes.find((n) => n.id === id),
        n = { ...structuredClone(src), id: uid(), name: unique(task().nodes, src.name + '_副本') };
      if (Number.isFinite(src.x)) {
        n.x += 48;
        n.y += 160;
      }
      task().nodes.push(n);
      nid = n.id;
      section = 'node';
      host.classList.remove('collapsed');
    });
    canvas.focus(nid);
  }
  function remove(id) {
    change(() => {
      const t = task();
      t.nodes = t.nodes.filter((n) => n.id !== id);
      for (const n of t.nodes) for (const key of ['next', 'on_error']) if (n[key] === id) n[key] = null;
      if (nid === id) {
        nid = null;
        section = 'task';
      }
    });
  }
  function tabsView() {
    const list = $('#tasks');
    list.innerHTML = draft.tasks
      .map(
        (t, i) =>
          `<button data-action="task" data-index="${i}" class="flow-tab ${t.enabled ? '' : 'off'}" aria-pressed="${t.id === tid}">${icon('task')}<span class="clip">${esc(t.name)}</span><small>${t.nodes.length}</small></button>`,
      )
      .join('');
    const active = $('[aria-pressed=true]', list);
    active?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  function update() {
    if (!draft) return;

    if (!$('#inspector fieldset')) return;

    const run = running(draft),
      other = db.chains.find((c) => c.id === draft.id),
      conflict = draft.id && (!other || other.rev !== draft.rev);
    $('.crumb', top).innerHTML = icon('chain') + `<span class="clip">${esc(draft.name || '未命名')}</span>`;
    $('#editor-status').textContent = !db.connected
      ? '未连接'
      : db.readonly
        ? '只读'
        : busy
          ? '保存中'
          : conflict
            ? '版本已变化'
            : dirty()
              ? '未保存'
              : '已保存';
    for (const [key, off] of [
      ['undo', !undo.length],
      ['redo', !redo.length],
      ['save', !db.connected || !dirty()],
    ])
      $(`[data-action="${key}"]`, top).disabled = blocked() || off;
    $('#flow-foot').innerHTML =
      `<span>${icon('node')}${task()?.nodes.length || 0} 节点</span><span class="legend"><i></i>成功<i></i>异常</span><span class="clip">${run ? '运行中 · 修改下次生效' : db.demo ? '本地演示' : db.connected ? '已连接' : '后端未连接'}</span>`;
    $('#inspector fieldset').disabled = blocked();
    for (const b of $$('[data-action=task-add],[data-action=duplicate],[data-action=delete-item]', host))
      b.disabled = blocked();
    const launch = $('[data-action=launch]', host);
    if (launch) {
      launch.disabled =
        !!run?.stopping ||
        !db.connected ||
        (!run &&
          (dirty() ||
            !draft.enabled ||
            (section !== 'chain' && !task()?.enabled) ||
            (section === 'node' && (!node()?.expose || !node().enabled))));
      launch.innerHTML = icon(run ? 'stop' : 'play');
      launch.title = run ? '停止' : db.demo ? '模拟运行' : '运行';
      launch.setAttribute('aria-label', launch.title);
    }
  }
  function refresh() {
    canvas?.refresh();
    tabsView();
    inspector();
    update();
  }
  const field = (label, key, v, kind = 'text', params = '') =>
    `<label class="field"><span>${label}</span><input type="${kind}" data-field="${key}" value="${esc(v)}" ${params}></label>`;
  const toggle = (label, key, val) =>
    `<label class="switchline">${label}<input role="switch" type="checkbox" data-field="${key}" ${val ? 'checked' : ''}></label>`;
  const drop = (label, key, v, pairs) =>
    `<label class="field"><span>${label}</span><select data-field="${key}">${opt(pairs, v)}</select></label>`;
  const block = (title, body) => `<section class="properties"><h3>${title}</h3>${body}</section>`;
  function codeBlock() {
    return `<section class="properties script-area"><div class="row"><h3>${section === 'node' ? 'Python' : '前置代码'}</h3>${btn('expand', 'expand', '展开代码', 'plain')}</div><div id="source"></div></section>`;
  }
  function chainFields(c) {
    const s = c.schedule;
    return (
      block(
        '基本属性',
        field('名称', 'name', c.name) +
          drop('类别', 'kind', c.kind, [
            ['normal', '常规'],
            ['temp', '临时'],
          ]) +
          toggle('激活', 'enabled', c.enabled),
      ) +
      block(
        '运行计划',
        drop('触发方式', 'mode', s.mode, [
          ['manual', '手动'],
          ['daily', '每日'],
          ['interval', '间隔'],
          ['once', '单次'],
        ]) +
          ({
            daily: field('每日时间', 'times', s.times?.join(', '), 'text', 'placeholder="08:00, 20:00"'),
            interval: field('间隔（小时）', 'every_hours', s.every_hours, 'number', 'min="0.01" step="any"'),
            once: field('本地时间', 'at', s.at?.replace(' ', 'T'), 'datetime-local', 'step="1"'),
          }[s.mode] || ''),
      ) +
      codeBlock()
    );
  }
  function taskFields(t) {
    return (
      block(
        '基本属性',
        field('任务名称', 'name', t.name) +
          field('重试次数', 'retry', t.retry, 'number', 'min="0"') +
          toggle('激活', 'enabled', t.enabled),
      ) +
      block(
        '节点顺序',
        t.nodes
          .map(
            (n, i) =>
              `<button class="menu-item" data-action="jump" data-index="${i}">${icon(n.type === 'python' ? 'python' : 'cube')}<span class="clip">${esc(n.name)}</span>${icon('arrow')}</button>`,
          )
          .join('') || '—',
      ) +
      codeBlock()
    );
  }
  function nodeFields(n) {
    const choices = task().nodes.map((o) => [o.id, o.name]);
    return (
      block(
        '基本属性',
        field('节点名称', 'name', n.name) +
          drop('类型', 'type', n.type, [
            ['empty', '空节点'],
            ['python', 'Python'],
          ]) +
          toggle('激活', 'enabled', n.enabled),
      ) +
      (n.type === 'python' ? codeBlock() : '') +
      block(
        '跳转',
        drop('成功后', 'next', n.next || '', [['', '按顺序'], ...choices]) +
          drop('异常时', 'on_error', n.on_error || '', [['', '无补救'], ...choices]) +
          drop('补救失败', 'on_fail', n.on_fail, [
            ['next', '继续'],
            ['task', '放弃任务'],
          ]),
      ) +
      block(
        '执行',
        field('最多访问', 'max_visits', n.max_visits, 'number', 'min="1"') +
          toggle('可单独运行', 'expose', n.expose),
      )
    );
  }
  const target = () => (section === 'node' ? node() : section === 'task' ? task() : draft);
  const codeKey = () => (section === 'node' ? 'code' : 'preamble');
  function sourceChanged(value) {
    if (blocked() || value === target()[codeKey()]) return;
    remember(section + target().id + 'code');
    target()[codeKey()] = value;
    update();
  }
  function inspector() {
    cm?.destroy();
    cm = null;
    const pane = $('#inspector'),
      prev = pane.dataset.item,
      key = section + target().id,
      pos = pane.scrollTop;
    const list = section === 'task' ? draft.tasks : task()?.nodes || [],
      idx = list.indexOf(target());
    pane.dataset.item = key;
    pane.innerHTML = `<div class="panel-head"><h2>${{ chain: '执行链设置', task: '任务属性', node: '节点属性' }[section]}</h2><div class="acts">${btn('launch', 'play', '运行', 'plain')}${section === 'node' ? btn('duplicate', 'copy', '复制节点', 'plain') : ''}${section !== 'chain' ? btn('delete-item', 'trash', section === 'task' ? '删除任务' : '删除节点', 'plain') : ''}${btn('inspect', 'close', '收起属性', 'plain')}</div></div>
  <div class="prop-crumb"><button data-action="chain" aria-pressed="${section === 'chain'}">执行链</button>${task() ? `${icon('arrow')}<button data-action="task-props" aria-pressed="${section === 'task'}">任务</button>` : ''}${section === 'node' ? `${icon('arrow')}<b>节点</b>` : ''}${idx >= 0 ? `<div class="acts">${btn('earlier', 'up', '前移', 'plain', idx === 0 ? 'disabled' : '')}${btn('later', 'down', '后移', 'plain', idx === list.length - 1 ? 'disabled' : '')}</div>` : ''}</div>
  <fieldset ${db.readonly ? 'disabled' : ''}>${section === 'chain' ? chainFields(draft) : section === 'task' ? taskFields(task()) : nodeFields(node())}</fieldset>`;
    if ($('#source')) cm = pythonEditor($('#source'), target()[codeKey()] || '', sourceChanged, db.readonly);
    pane.scrollTop = prev === key ? pos : 0;
  }
  function modify(t) {
    if (blocked()) return;
    const k = t.dataset.field;
    let v = t.type === 'checkbox' ? t.checked : t.type === 'number' ? t.valueAsNumber : t.value;
    if (t.type === 'number' && !Number.isFinite(v)) return;
    const schedule = ['times', 'mode', 'every_hours', 'at'].includes(k);
    const obj = schedule ? draft.schedule : target();
    if (k === 'times')
      v = v
        .split(/[,，]/)
        .map((x) => x.trim())
        .filter(Boolean);
    if (['next', 'on_error', 'at'].includes(k) && !v) v = null;
    if (v === obj[k]) return;
    if (
      k === 'type' &&
      v === 'empty' &&
      obj.code?.trim() &&
      !confirm('切换为空节点将清除 Python 代码，继续吗？')
    ) {
      t.value = obj.type;
      return;
    }
    remember(section + target().id + k);
    obj[k] = v;
    if (schedule) {
      draft.next_run = null;
      if (k === 'mode') {
        if (v === 'daily' && !obj.times?.length) obj.times = ['08:00'];
        if (v === 'interval' && !obj.every_hours) obj.every_hours = 1;
      }
    }
    if (k === 'type' && v === 'empty') {
      obj.code = '';
    }
    if (k === 'type' && v === 'python' && !obj.code) obj.code = 'pass';
    if (k === 'mode' || k === 'type') inspector();
    if (k === 'name' || k === 'enabled') tabsView();
    canvas?.refresh();
    update();
  }
  host.addEventListener('input', (e) => {
    if (e.target.dataset.field) modify(e.target);
  });
  async function save() {
    if (blocked()) return false;
    if ([draft, ...draft.tasks, ...draft.tasks.flatMap((t) => t.nodes)].some((x) => !x.name?.trim())) {
      toast('名称不能为空');
      return false;
    }
    if (
      draft.tasks.some(
        (t) =>
          t.nodes.some((n) => n.max_visits < 1 || !Number.isInteger(n.max_visits)) ||
          t.retry < 0 ||
          !Number.isInteger(t.retry),
      )
    ) {
      toast('请检查重试与访问次数');
      return false;
    }
    busy = true;
    update();
    host.inert = true;
    try {
      const c = await db.save(draft, !draft.id);
      draft = structuredClone(c);
      saved = JSON.stringify(draft);
      undo = [];
      redo = [];
      UI.select(c, tid);
      refresh();
      toast('已保存');
      return true;
    } catch (e) {
      if (e.code === 'conflict' || e.message.includes('已更改')) {
        const result = await dialog('版本冲突', '<p>执行链已更改，当前草稿未覆盖。</p>', [
          ['stay', '保留草稿'],
          ['copy', '另存副本'],
        ]);
        if (result === 'copy') {
          draft.id = '';
          draft.name += ' 副本';
          refresh();
        }
      } else toast(e.message);
      return false;
    } finally {
      busy = false;
      host.inert = false;
      update();
    }
  }
  async function close() {
    if (busy) return false;
    if (dirty()) {
      const a = await dialog('未保存的更改', `<p>${esc(draft.name)}</p>`, [
        ['cancel', '取消'],
        ['discard', '放弃更改'],
        ['save', '保存'],
      ]);
      if (a !== 'discard' && (a !== 'save' || !(await save()))) return false;
    }
    cm?.destroy();
    cm = null;
    canvas?.destroy();
    canvas = null;
    host.hidden = top.hidden = true;
    host.innerHTML = top.innerHTML = '';
    draft = null;
    document.body.dataset.view = '';
    if (location.hash === '#mindmap') history.replaceState(null, '', location.href.split('#')[0]);
    return true;
  }
  async function action(b) {
    const k = b.dataset.action;
    if (busy) return;
    if (k === 'back') {
      if (await close()) UI.go('manage');
      return;
    }
    if (k === 'inspect') {
      host.classList.toggle('collapsed');
      return;
    }
    if (k === 'task') {
      tid = draft.tasks[+b.dataset.index].id;
      nid = null;
      section = 'task';
      host.classList.remove('collapsed');
      mount();
      return;
    }
    if (k === 'chain' || k === 'task-props') {
      nid = null;
      section = k === 'chain' ? 'chain' : 'task';
      host.classList.remove('collapsed');
      refresh();
      return;
    }
    if (k === 'task-add') {
      change(() => {
        const t = newTask();
        draft.tasks.push(t);
        tid = t.id;
        nid = null;
        section = 'task';
        host.classList.remove('collapsed');
      });
      return;
    }
    if (k === 'earlier' || k === 'later') {
      change(() => {
        const list = section === 'task' ? draft.tasks : task().nodes,
          i = list.indexOf(target());
        list.splice(i + (k === 'earlier' ? -1 : 1), 0, ...list.splice(i, 1));
      });
      return;
    }
    if (k === 'jump') {
      select(task().nodes[+b.dataset.index].id);
      canvas.focus(nid);
      return;
    }
    if (k === 'duplicate') return duplicate(nid);
    if (k === 'delete-item') {
      if (section === 'node') return remove(nid);
      if (await ask('删除任务', task().name, '删除'))
        change(() => {
          draft.tasks = draft.tasks.filter((t) => t.id !== tid);
          tid = draft.tasks[0]?.id;
          nid = null;
          section = tid ? 'task' : 'chain';
        });
      return;
    }
    if (k === 'undo') return restore(undo, redo);
    if (k === 'redo') return restore(redo, undo);
    if (k === 'save') return save();

    if (k === 'check') {
      const r = await db.check(draft);
      return dialog(
        r.errors.length ? '检查未通过' : '检查完成',
        `<pre>${esc([...r.errors, ...r.warnings].join('\n') || '通过')}</pre>`,
      );
    }
    if (k === 'launch') {
      if (running(draft)) return db.stop(draft);
      return db.run(draft, section === 'chain' ? null : task(), section === 'node' ? node() : null);
    }
    if (k === 'expand') {
      const modal = $('#popup');
      modal.classList.add('expanded');
      const done = dialog(target().name, `<div id="expanded-source"></div>`, [
        ['cancel', '取消'],
        ['apply', '完成'],
      ]);
      large = pythonEditor($('#expanded-source'), target()[codeKey()] || '', () => {}, db.readonly);
      large.focus();
      if ((await done) === 'apply') {
        sourceChanged(large.state.doc.toString());
        inspector();
      }
      large.destroy();
      large = null;
      modal.classList.remove('expanded');
    }
  }
  window.addEventListener('beforeunload', (e) => {
    if (dirty()) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
  window.addEventListener('hashchange', async () => {
    if (draft && location.hash !== '#mindmap') {
      if (await close()) UI.go('manage');
      else history.replaceState(null, '', '#mindmap');
    }
  });
  document.addEventListener('keydown', (e) => {
    if (!draft || $('#popup').open || e.isComposing) return;
    const key = e.key.toLowerCase();
    if (e.ctrlKey || e.metaKey) {
      if (key === 's') {
        e.preventDefault();
        save();
      } else if (!e.target.closest('input,textarea,.cm-editor') && ['z', 'y'].includes(key)) {
        e.preventDefault();
        if (key === 'y' || e.shiftKey) restore(redo, undo);
        else restore(undo, redo);
      }
    }
  });
  window.Studio = {
    open,
    close,
    action,
    update,
    get opened() {
      return !!draft;
    },
    section: () => section,
  };
})();
