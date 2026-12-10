/* Aris UI · 传输层（三种通道，一套接口）
 *
 *   tauri —— 正式形态：网络请求全在 Rust 侧（doc/23 §2），WebView 只 invoke。
 *   http  —— 开发形态：ui/tools/dev_bridge.py 把后端的 TCP 帧桥成 HTTP + SSE，
 *            浏览器直连真后端调试用（不参与打包）。
 *   mock  —— 演示形态：shared/mock-backend.js，内存数据，双击 index.html 就能看。
 *
 * 统一接口：
 *   connect()            → Promise<{info, mode, readonly?}>   连上后第一件事是拉全量
 *   call(cmd, args)      → Promise<data>，失败 reject({code, message})
 *   onEvent(cb)          → (name, data) => void，返回取消订阅函数
 *   onConnection(cb)     → ({state, detail, mode}) => void，state: connecting/connected/offline
 *
 * 硬规矩（doc/23）：前端**不发 shutdown**、**不自己去拉后端**、不假设只有自己一个客户端。
 */
(function (g) {
  'use strict';

  function detect() {
    var q = /[?&]transport=([a-z]+)/.exec(g.location.search || '');
    if (q && q[1]) { return q[1]; }
    if (g.__TAURI__ && g.__TAURI__.core && typeof g.__TAURI__.core.invoke === 'function') {
      return 'tauri';
    }
    if (g.location.protocol === 'http:' || g.location.protocol === 'https:') { return 'http'; }
    return 'mock';
  }

  function normalizeError(e) {
    if (e && e.code) { return { code: e.code, message: e.message || String(e.code) }; }
    if (typeof e === 'string') { return { code: 'internal', message: e }; }
    if (e && e.message) { return { code: 'internal', message: e.message }; }
    return { code: 'internal', message: '未知错误' };
  }

  function hub(mode) {
    var eventCbs = [];
    var connCbs = [];
    var conn = { state: 'connecting', detail: '', mode: mode || '' };
    return {
      emitEvent: function (name, data) {
        eventCbs.slice().forEach(function (cb) {
          try { cb(name, data); } catch (e) { if (g.console) { g.console.error(e); } }
        });
      },
      setConn: function (state, detail) {
        conn = { state: state, detail: detail || '', mode: conn.mode || mode || '' };
        connCbs.slice().forEach(function (cb) {
          try { cb(conn); } catch (e) { if (g.console) { g.console.error(e); } }
        });
      },
      getConn: function () { return conn; },
      onEvent: function (cb) {
        eventCbs.push(cb);
        return function () { eventCbs = eventCbs.filter(function (x) { return x !== cb; }); };
      },
      onConnection: function (cb) {
        connCbs.push(cb);
        cb(conn);
        return function () { connCbs = connCbs.filter(function (x) { return x !== cb; }); };
      }
    };
  }

  /* ------------------------------------------------------------------ mock */

  function createMock(opt) {
    opt = opt || {};
    var backend = g.ArisMock.create(opt);
    var h = hub('mock');
    h.setConn('connecting', '正在连接模拟后端…');
    backend.onEvent(function (name, data) { h.emitEvent(name, data); });
    return {
      mode: 'mock',
      connect: function () {
        return backend.call('ping', {}).then(function (info) {
          h.setConn('connected', '模拟后端 · 数据在内存里');
          if (opt.demo !== false) { backend.demoKick(); }   // 演示：连上后自动跑一次
          return { info: info, mode: 'mock', readonly: false };
        });
      },
      call: function (cmd, args) { return backend.call(cmd, args).catch(function (e) { throw normalizeError(e); }); },
      onEvent: h.onEvent,
      onConnection: h.onConnection,
      close: function () {}
    };
  }

  /* ------------------------------------------------------------------ http（dev_bridge） */

  function createHttp(opt) {
    opt = opt || {};
    var base = opt.base || '';
    var h = hub('http');
    var es = null;

    function openStream() {
      if (es) { try { es.close(); } catch (e) { /* ignore */ } }
      es = new g.EventSource(base + '/events');
      es.onopen = function () { h.setConn('connected', '已连接 dev_bridge'); };
      es.onmessage = function (ev) {
        var payload;
        try { payload = JSON.parse(ev.data); } catch (e) { return; }
        if (payload && payload.event) { h.emitEvent(payload.event, payload.data); }
      };
      es.onerror = function () {
        h.setConn('offline', '事件流断开，后端可能停了 —— 正在重试');
      };
    }

    return {
      mode: 'http',
      connect: function () {
        h.setConn('connecting', '正在连接 dev_bridge…');
        return fetch(base + '/info', { cache: 'no-store' })
          .then(function (r) { return r.json(); })
          .then(function (info) {
            h.setConn('connected', '真后端 · 端口 ' + (info.port || '?') + ' · dev_bridge');
            openStream();
            return { info: info, mode: 'http', readonly: info.allow_write === false };
          })
          .catch(function (e) {
            h.setConn('offline', '连不上 dev_bridge（' + normalizeError(e).message + '）');
            throw normalizeError(e);
          });
      },
      call: function (cmd, args) {
        return fetch(base + '/rpc', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ cmd: cmd, args: args || {} })
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (res && res.ok) { return res.data; }
          throw normalizeError(res && res.error ? res.error : { code: 'internal', message: '后端没给出错误信息' });
        }).catch(function (e) { throw normalizeError(e); });
      },
      onEvent: h.onEvent,
      onConnection: h.onConnection,
      close: function () { if (es) { es.close(); es = null; } }
    };
  }

  /* ------------------------------------------------------------------ tauri */

  function createTauri() {
    var t = g.__TAURI__;
    var h = hub('tauri');
    var unlistenEvent = null;
    var unlistenConn = null;

    function bind() {
      if (!unlistenEvent && t.event && t.event.listen) {
        t.event.listen('aris-event', function (e) {
          var p = e && e.payload ? e.payload : {};
          if (p.event) { h.emitEvent(p.event, p.data || {}); }
        });
        unlistenEvent = true;
      }
      if (!unlistenConn && t.event && t.event.listen) {
        t.event.listen('aris-connection', function (e) {
          var p = e && e.payload ? e.payload : {};
          h.setConn(p.state || 'offline', p.detail || '');
        });
        unlistenConn = true;
      }
    }

    return {
      mode: 'tauri',
      connect: function () {
        h.setConn('connecting', '正在连接后端…');
        bind();
        return t.core.invoke('aris_connect').then(function (res) {
          var info = (res && res.info) ? res.info : res;
          h.setConn('connected', '后端 v' + (info && info.version ? info.version : '?') + ' · 端口 ' + ((res && res.port) || '?'));
          return { info: info, mode: 'tauri', readonly: !!(res && res.readonly) };
        }).catch(function (e) {
          var err = normalizeError(e);
          h.setConn('offline', '后端未运行：' + err.message);
          throw err;
        });
      },
      call: function (cmd, args) {
        return t.core.invoke('aris_request', { cmd: cmd, args: args || {} })
          .catch(function (e) { throw normalizeError(e); });
      },
      onEvent: h.onEvent,
      onConnection: h.onConnection,
      close: function () {}
    };
  }

  function create(mode, opt) {
    var m = mode || detect();
    if (m === 'tauri') { return createTauri(); }
    if (m === 'http') { return createHttp(opt); }
    return createMock(opt);
  }

  g.ArisTransport = { create: create, detect: detect, normalizeError: normalizeError };
}(window));
