/* Aris UI · 链结构操作（任务 / 节点的增删改排 + 选中解析）
 *
 * 从 store.js 拆出来：这些动作只动草稿结构，不碰协议。
 * 规矩照旧（doc/23 §4）：
 *   - 新任务 / 新节点的 id 留空，**由后端补**，前端不自己拼 UUID；
 *   - 删节点时把指向它的 next / on_error 一起清掉，免得存不进去；
 *   - 结构操作会重画界面（emit draft），标量编辑才走 patch(..., {silent:true})。
 */
(function (g) {
  'use strict';

  function create(ctx) {
    var state = ctx.state;
    var emit = ctx.emit;
    var patch = ctx.patch;


    function findTask(draft, taskId) {
      return (draft.tasks || []).filter(function (t) { return t.id === taskId; })[0] || null;
    }

    function findNode(draft, nodeId) {
      var hit = null;
      (draft.tasks || []).forEach(function (t) {
        (t.nodes || []).forEach(function (n) { if (n.id === nodeId) { hit = { task: t, node: n }; } });
      });
      return hit;
    }

    function addTask() {
      patch(function (draft) {
        draft.tasks = draft.tasks || [];
        draft.tasks.push({
          id: '',                                   // 空 id 留给后端补（doc/23 §4）
          name: '任务 ' + (draft.tasks.length + 1),
          preamble: '',
          retry: 0,
          enabled: true,
          nodes: []
        });
      });
      var tasks = state.draft.tasks;
      var index = tasks.length - 1;
      state.selection = { type: 'task', taskId: tasks[index].id, taskIndex: index };
      emit(['selection']);
    }

    function removeTask(taskId) {
      var before = (state.draft.tasks || []).findIndex(function (t) { return t.id === taskId; });
      patch(function (draft) {
        draft.tasks = (draft.tasks || []).filter(function (t) { return t.id !== taskId; });
      });
      var after = (state.draft.tasks || []).length;
      state.selection = { type: 'chain' };
      if (before >= 0 && before < after) {
        state.selection = { type: 'task', taskId: state.draft.tasks[before].id, taskIndex: before };
      }
      emit(['selection']);
    }

    function addNode(taskId) {
      var taskIndex = (state.draft.tasks || []).findIndex(function (t) { return t.id === taskId; });
      patch(function (draft) {
        var task = findTask(draft, taskId) || (draft.tasks || [])[taskIndex];
        if (!task) { return; }
        task.nodes = task.nodes || [];
        task.nodes.push({
          id: '',
          name: '节点 ' + (task.nodes.length + 1),
          code: '',
          next: null,
          on_error: null,
          expose: false,
          on_fail: 'next',
          max_visits: 100,
          enabled: true
        });
      });
      var task = findTask(state.draft, taskId) || (state.draft.tasks || [])[taskIndex];
      if (task && task.nodes.length) {
        var nodeIndex = task.nodes.length - 1;
        state.selection = {
          type: 'node', taskId: task.id, taskIndex: taskIndex,
          nodeId: task.nodes[nodeIndex].id, nodeIndex: nodeIndex
        };
        emit(['selection']);
      }
    }

    function removeNode(taskId, nodeId) {
      var taskIndex = (state.draft.tasks || []).findIndex(function (t) { return t.id === taskId; });
      patch(function (draft) {
        var task = findTask(draft, taskId) || (draft.tasks || [])[taskIndex];
        if (!task) { return; }
        task.nodes = (task.nodes || []).filter(function (n) { return n.id !== nodeId; });
        // 指向被删节点的跳转清掉，免得存不进去
        (draft.tasks || []).forEach(function (t) {
          (t.nodes || []).forEach(function (n) {
            if (n.next === nodeId) { n.next = null; }
            if (n.on_error === nodeId) { n.on_error = null; }
          });
        });
      });
      state.selection = { type: 'task', taskId: taskId, taskIndex: taskIndex };
      emit(['selection']);
    }

    function moveNode(taskId, nodeId, dir) {
      patch(function (draft) {
        var task = findTask(draft, taskId);
        if (!task) { return; }
        var nodes = task.nodes || [];
        var i = nodes.findIndex(function (n) { return n.id === nodeId; });
        var j = i + dir;
        if (i < 0 || j < 0 || j >= nodes.length) { return; }
        var tmp = nodes[i];
        nodes[i] = nodes[j];
        nodes[j] = tmp;
      });
    }

    /** 把 selection 解析成真实的 task / node（新对象还没落盘，id 可能是空的，靠下标兜底）。 */
    function resolveSelection() {
      var draft = state.draft;
      var sel = state.selection || { type: 'chain' };
      if (!draft) { return { task: null, node: null }; }
      var tasks = draft.tasks || [];
      var task = null;
      if (sel.taskId) { task = tasks.filter(function (t) { return t.id === sel.taskId; })[0] || null; }
      if (!task && sel.taskIndex !== undefined) { task = tasks[sel.taskIndex] || null; }
      var node = null;
      if (task && sel.type === 'node') {
        var nodes = task.nodes || [];
        if (sel.nodeId) { node = nodes.filter(function (n) { return n.id === sel.nodeId; })[0] || null; }
        if (!node && sel.nodeIndex !== undefined) { node = nodes[sel.nodeIndex] || null; }
      }
      return { task: task, node: node };
    }

    return {
      findTask: findTask,
      findNode: findNode,
      addTask: addTask,
      removeTask: removeTask,
      addNode: addNode,
      removeNode: removeNode,
      moveNode: moveNode,
      resolveSelection: resolveSelection
    };
  }

  g.ArisStoreStructure = { create: create };
}(window));
