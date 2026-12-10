const drawings = {
  brand: '<path d="m5 17 6-10 3 5 2-3 4 8"/><path d="M7.4 13h9.5"/>',
  grid: '<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.2"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1.2"/><rect x="3.5" y="14" width="6.5" height="6.5" rx="1.2"/><rect x="14" y="14" width="6.5" height="6.5" rx="1.2"/>',
  route: '<circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h8a3 3 0 0 1 0 6H9a3 3 0 0 0 0 6h8"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
  terminal: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m7 9 3 3-3 3m6 0h4"/>',
  settings: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2" fill="var(--surface)"/><circle cx="15" cy="12" r="2" fill="var(--surface)"/><circle cx="10" cy="18" r="2" fill="var(--surface)"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  moon: '<path d="M20.6 14.1A8.5 8.5 0 0 1 9.9 3.4 8.5 8.5 0 1 0 20.6 14.1Z"/>',
  refresh: '<path d="M20 10a8 8 0 0 0-13.7-4L4 8m0-5v5h5m-5 6a8 8 0 0 0 13.7 4l2.3-2m0 5v-5h-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', play: '<path d="m8 5 11 7-11 7V5Z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>', check: '<path d="m5 12 4 4L19 6"/>',
  calendar: '<rect x="4" y="6" width="16" height="15" rx="2"/><path d="M8 3v6m8-6v6M4 11h16"/>',
  activity: '<path d="M3 12h4l3-7 4 14 3-7h4"/>', arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
  layers: '<path d="m12 4 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 17l9 5 9-5"/>',
  pencil: '<path d="m14 5 5 5M4 20l1-5L16 4a2 2 0 0 1 3 0l1 1a2 2 0 0 1 0 3L9 19l-5 1Z"/>',
  inbox: '<path d="M4 13h5l2 3h2l2-3h5M4 13l2-7h12l2 7v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-5Z"/>',
  zap: '<path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z"/>',
  eye: '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.5"/>',
  back: '<path d="M20 12H5m6-6-6 6 6 6"/>'
};
export const icon = name => '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (drawings[name] || '') + '</svg>';
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
export const scheduleName = {manual:'手动触发',daily:'每日定时',interval:'固定间隔',once:'指定时间'};
export const levelName = {debug:'调试',info:'信息',warn:'警告',warning:'警告',error:'错误',critical:'严重'};
export function time(value, full=false) {
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(value || NaN);
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('zh-CN', { ...(full ? {month:'2-digit',day:'2-digit'} : {}), hour:'2-digit',minute:'2-digit', ...(full ? {second:'2-digit'} : {}),hour12:false }).format(date);
}
export function duration(ms) {
  if (!Number.isFinite(ms)) return '—';
  return ms >= 60000 ? (ms / 60000).toFixed(1) + ' 分' : ms >= 1000 ? (ms / 1000).toFixed(1) + ' 秒' : Math.round(ms) + ' 毫秒';
}
export function badge(state, label='') {
  const names = {running:'运行中',ready:'待命',disabled:'已停用',ok:'成功',fail:'失败',abort:'已中止',stopped:'已停止',stopping:'停止中',error:'错误',warn:'警告',warning:'警告',info:'信息',debug:'调试',critical:'严重'};
  const tones = {running:'accent',ready:'neutral',disabled:'neutral',ok:'success',fail:'danger',abort:'danger',stopped:'neutral',stopping:'warning',error:'danger',warn:'warning',warning:'warning',info:'accent',debug:'neutral',critical:'danger'};
  return '<span class="badge tone-' + (tones[state] || 'neutral') + '"><i></i>' + esc(label || names[state] || state || '未知') + '</span>';
}
export const action = (text, ico, name, variant='', extra='') => '<button class="btn '+variant+'" type="button" data-action="'+name+'" '+extra+'>'+(ico?icon(ico):'')+'<span>'+text+'</span></button>';
export const blank = (title, text, symbol='inbox', cta='') => '<div class="empty"><span class="glyph">'+icon(symbol)+'</span><strong>'+esc(title)+'</strong><p>'+esc(text)+'</p>'+cta+'</div>';
export const diagram = '<svg class="hero-diagram" viewBox="0 0 320 164" fill="none" aria-hidden="true"><defs><pattern id="diagram-grid" width="12" height="12" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="currentColor" opacity=".24"/></pattern></defs><rect class="diagram-dots" x="8" y="4" width="304" height="154" rx="16" fill="url(#diagram-grid)"/><path d="M70 82h55q14 0 14-14V54q0-14 14-14h14m-97 42h55q14 0 14 14v14q0 14 14 14h14m58-84h15q14 0 14 14v14q0 14 14 14h17m-60 42h15q14 0 14-14V96q0-14 14-14h17" stroke="currentColor" stroke-width="2" opacity=".66"/><g class="diagram-box"><rect x="25" y="58" width="46" height="48" rx="11"/><rect x="165" y="22" width="62" height="36" rx="9"/><rect x="165" y="106" width="62" height="36" rx="9"/><rect x="276" y="66" width="32" height="32" rx="8"/></g><g stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m43 73 14 9-14 9V73Zm140-33h5m6 0h17m-28 84h5m6 0h17m75-42 4 4 8-8"/><circle cx="139" cy="82" r="3" fill="currentColor" stroke="none"/></g></svg>';
