/* ============================================================================
   传输层：把「后端命令 / 事件」包成一个统一接口，界面只认这个接口。
   ----------------------------------------------------------------------------
   两种实现：
     1. http  —— 经 tools/bridge.py 转达（浏览器不能直连 TCP，桥做帧转达）
     2. mock  —— 没连上后端时的演示后端（src/mock-backend.js）
   约定：绝不发送 shutdown；重连后由上层拉全量。
   ========================================================================= */

import { MockBackend } from './mock-backend.js';

const BRIDGE_PORT = 47821;
const isFile = location.protocol === 'file:';
const BASE = isFile ? `http://127.0.0.1:${BRIDGE_PORT}` : '';

class HttpTransport {
  constructor(health) {
    this.kind = 'http';
    this.health = health;
    this._handlers = new Map();
    this.connected = health?.backend?.connected !== false;
    this._es = null;
    this._closed = false;
  }

  state() {
    return { mode: 'live', connected: this.connected, info: this.health };
  }

  on(evt, cb) {
    if (!this._handlers.has(evt)) this._handlers.set(evt, new Set());
    this._handlers.get(evt).add(cb);
    return () => this._handlers.get(evt)?.delete(cb);
  }

  _emit(evt, data) {
    this._handlers.get(evt)?.forEach((cb) => {
      try { cb(data); } catch (e) { console.error('[transport] handler failed', e); }
    });
  }

  async request(cmd, args = {}) {
    let res;
    try {
      res = await fetch(`${BASE}/api/cmd`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cmd, args }),
      });
    } catch (e) {
      this._markDown();
      throw Object.assign(new Error('桥接进程没有响应'), { code: 'bridge_down' });
    }
    let body;
    try { body = await res.json(); } catch (e) {
      throw Object.assign(new Error('桥接返回的不是 JSON'), { code: 'internal' });
    }
    if (!body || body.ok !== true) {
      const error = body?.error || { code: 'internal', message: `桥接返回 HTTP ${res.status}` };
      throw Object.assign(new Error(error.message), error);
    }
    return body.data;
  }

  _markDown() {
    if (!this.connected) return;
    this.connected = false;
    this._emit('state', { mode: 'live', connected: false });
  }

  connect() {
    this._openStream();
  }

  _openStream() {
    if (this._es || this._closed) return;
    const es = new EventSource(`${BASE}/api/events`);
    this._es = es;
    es.onopen = () => {
      this.connected = true;
      this._emit('state', { mode: 'live', connected: true });
      this._emit('reconnect', { at: Date.now() });
    };
    es.onerror = () => {
      this._markDown();
    };
    es.onmessage = (msg) => {
      if (!msg.data) return;
      let frame;
      try { frame = JSON.parse(msg.data); } catch (e) { return; }
      if (frame.event === 'backend') {
        const connected = !!frame.data?.connected;
        if (connected !== this.connected) {
          this.connected = connected;
          if (connected) this._emit('reconnect', { at: Date.now() });
        }
        this._emit('state', { mode: 'live', connected });
        return;
      }
      if (frame.event) this._emit(frame.event, frame.data || {});
    };
  }

  close() {
    this._closed = true;
    this._es?.close();
    this._es = null;
  }
}

class MockTransport {
  constructor() {
    this.kind = 'mock';
    this.backend = new MockBackend();
    this.connected = true;
  }

  state() {
    return { mode: 'demo', connected: true, info: { app: 'Aris', version: '2.0.0-demo', proto: 1, schema: 1, pid: 0 } };
  }

  on(evt, cb) { return this.backend.on(evt, cb); }

  request(cmd, args) { return this.backend.request(cmd, args); }

  setReadonly(flag) { this.backend.allowWrite = !flag; }

  connect() { /* 演示数据即时可用 */ }

  close() { /* no-op */ }
}

/**
 * 探测顺序：`?mode=mock` → 演示；`?mode=live` → 强制桥接；
 * 否则先问桥接 `/api/health`（800ms 超时），失败就退回演示。
 */
export async function createTransport() {
  const forced = new URLSearchParams(location.search).get('mode');
  if (forced === 'mock') return new MockTransport();

  const probe = async () => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1200);
    try {
      const res = await fetch(`${BASE}/api/health`, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) return null;
      const body = await res.json();
      if (!body?.ok) return null;
      return body;
    } catch (e) {
      return null;
    } finally {
      clearTimeout(timer);
    }
  };

  const health = await probe();
  if (health) {
    const t = new HttpTransport(health);
    t.connect();
    return t;
  }
  if (forced === 'live') {
    throw Object.assign(new Error('没有探测到桥接进程（tools/bridge.py）'), { code: 'bridge_down' });
  }
  return new MockTransport();
}
