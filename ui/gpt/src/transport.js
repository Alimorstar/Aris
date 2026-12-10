import { previewTransport } from './preview.js';

export function createTransport(api=globalThis.__TAURI__) {
  if (!api?.core?.invoke) {
    if (globalThis.document?.documentElement.dataset.runtime==='desktop') return {demo:false,async request(){throw Object.assign(new Error('没有检测到桌面通信桥。请用 ArisUI 打开。'),{code:'offline'});},async subscribe(){}};
    return previewTransport();
  }
  return {
    demo:false,
    async request(cmd,args={}) {
      try { return await api.core.invoke('aris_request',{cmd,args}); }
      catch (error) { if (error && typeof error==='object') throw Object.assign(new Error(error.message || '请求失败'),{code:error.code}); throw new Error(String(error)); }
    },
    async subscribe(onEvent,onConnection) {
      await api.event.listen('aris-event', ({payload})=>onEvent(payload));
      await api.event.listen('aris-connection', ({payload})=>onConnection(payload.connected,payload.message));
    }
  };
}
