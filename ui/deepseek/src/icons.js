/* ============================================================================
   图标：全部内联 SVG，描边式，24 格网格，1.75 描边，圆角端点。
   规则见 design/gui-spec.md §5：不引入图标字体、不用 emoji 当图标。
   ========================================================================= */

const PATHS = {
  chain:
    '<path d="M9.5 14.5 6.8 17.2a3.6 3.6 0 0 1-5.1-5.1l2.7-2.7"/>' +
    '<path d="M14.5 9.5l2.7-2.7a3.6 3.6 0 0 1 5.1 5.1l-2.7 2.7"/>' +
    '<path d="M8.6 15.4 15.4 8.6"/>',
  flow:
    '<rect x="3" y="3.5" width="7" height="5.5" rx="1.6"/>' +
    '<rect x="14" y="15" width="7" height="5.5" rx="1.6"/>' +
    '<path d="M6.5 9v4.2a2 2 0 0 0 2 2H14"/>',
  play: '<path d="M8 5.4v13.2l10.5-6.6z" fill="currentColor" stroke="none"/>',
  pause:
    '<rect x="7" y="5" width="3.4" height="14" rx="1.2" fill="currentColor" stroke="none"/>' +
    '<rect x="13.6" y="5" width="3.4" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
  stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="2.2" fill="currentColor" stroke="none"/>',
  save:
    '<path d="M5 4.5h9.6L19 8.9V19a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 19V6A1.5 1.5 0 0 1 6 4.5z"/>' +
    '<path d="M8 4.5v4.2h6.4V4.5"/><path d="M8 20v-5.6h8V20"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  trash:
    '<path d="M4.5 7h15"/><path d="M9.5 7V4.8h5V7"/>' +
    '<path d="M6.5 7l.8 11.6a1.6 1.6 0 0 0 1.6 1.4h6.2a1.6 1.6 0 0 0 1.6-1.4L17.5 7"/>' +
    '<path d="M10.2 11v5.4M13.8 11v5.4"/>',
  refresh:
    '<path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4.4V10h-5.6"/>',
  search: '<circle cx="10.6" cy="10.6" r="6.1"/><path d="M15.2 15.2 20 20"/>',
  chevronDown: '<path d="M6 9.5 12 15.5 18 9.5"/>',
  chevronRight: '<path d="M9.5 6 15.5 12 9.5 18"/>',
  check: '<path d="M4.8 12.6 9.5 17.3 19.2 6.7"/>',
  alert:
    '<path d="M12 4.4 21 19.6H3z"/><path d="M12 9.6v4.2"/>' +
    '<circle cx="12" cy="16.8" r=".9" fill="currentColor" stroke="none"/>',
  info: '<circle cx="12" cy="12" r="8.4"/><path d="M12 11v5.2"/><circle cx="12" cy="8" r=".9" fill="currentColor" stroke="none"/>',
  plug:
    '<path d="M9 3.5v5M15 3.5v5"/><path d="M6.5 8.5h11v3.2a5.5 5.5 0 0 1-11 0z"/>' +
    '<path d="M12 17.2v3.3"/>',
  terminal: '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="M7 9.5l3 2.6-3 2.6"/><path d="M12.4 15h4.2"/>',
  clock: '<circle cx="12" cy="12" r="8.4"/><path d="M12 7.4V12l3.4 2"/>',
  calendar:
    '<rect x="3.5" y="5" width="17" height="15.5" rx="2.2"/><path d="M3.5 9.6h17"/>' +
    '<path d="M8 3v3.4M16 3v3.4"/>',
  repeat: '<path d="M4.5 9.6A4 4 0 0 1 8.5 5.6H18"/><path d="M15.4 2.8 18.4 5.6 15.4 8.4"/><path d="M19.5 14.4a4 4 0 0 1-4 4H6"/><path d="M8.6 21.2 5.6 18.4 8.6 15.6"/>',
  task:
    '<rect x="3.6" y="3.6" width="16.8" height="16.8" rx="3"/><path d="M8 12h8M8 8.2h8M8 15.8h4.6"/>',
  node:
    '<rect x="8.4" y="8.4" width="7.2" height="7.2" rx="1.6"/>' +
    '<path d="M12 3.4v5M12 15.6v5M3.4 12h5M15.6 12h5"/>',
  folder:
    '<path d="M3.6 7.2A1.8 1.8 0 0 1 5.4 5.4h3.7l2 2.4h7.5a1.8 1.8 0 0 1 1.8 1.8v7.6a1.8 1.8 0 0 1-1.8 1.8H5.4a1.8 1.8 0 0 1-1.8-1.8z"/>',
  settings:
    '<circle cx="12" cy="12" r="3"/>' +
    '<path d="M19.4 14.6a1.7 1.7 0 0 0 .4 1.9l.1.1a2 2 0 1 1-2.9 2.9l-.1-.1a1.7 1.7 0 0 0-2.9 1.2v.2a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-2.9-1.2l-.1.1a2 2 0 1 1-2.9-2.9l.1-.1a1.7 1.7 0 0 0-1.2-2.9h-.2a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.2-2.9l-.1-.1a2 2 0 1 1 2.9-2.9l.1.1a1.7 1.7 0 0 0 2.9-1.2v-.2a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.9 2.9l-.1.1a1.7 1.7 0 0 0 1.2 2.9h.2a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.6 1z"/>',
  close: '<path d="M6.4 6.4 17.6 17.6M17.6 6.4 6.4 17.6"/>',
  more: '<circle cx="5.5" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.1" fill="currentColor" stroke="none"/>',
  arrowRight: '<path d="M4.4 12h15.2"/><path d="M14.2 6.6 19.6 12l-5.4 5.4"/>',
  cornerRight:
    '<path d="M5 5v6.4a2.6 2.6 0 0 0 2.6 2.6h11.2"/>' +
    '<path d="M14.4 9.6 18.8 14l-4.4 4.4"/>',
  copy:
    '<rect x="8.4" y="8.4" width="11.6" height="11.6" rx="2"/>' +
    '<path d="M15.6 8.4V6.2A2.2 2.2 0 0 0 13.4 4H6.2A2.2 2.2 0 0 0 4 6.2v7.2A2.2 2.2 0 0 0 6.2 15.6h2.2"/>',
  code: '<path d="M9 7 4.4 12 9 17"/><path d="M15 7l4.6 5-4.6 5"/>',
  eye:
    '<path d="M2.6 12S6 5.9 12 5.9 21.4 12 21.4 12 18 18.1 12 18.1 2.6 12 2.6 12z"/>' +
    '<circle cx="12" cy="12" r="2.8"/>',
  timer: '<circle cx="12" cy="13.4" r="7.6"/><path d="M12 9.6v3.8l2.4 1.6"/><path d="M9.4 3.4h5.2"/>',
  layers: '<path d="M12 3.4 3.6 7.8 12 12.2l8.4-4.4z"/><path d="M3.6 12.6 12 17l8.4-4.4"/>',
  dot: '<circle cx="12" cy="12" r="3.4" fill="currentColor" stroke="none"/>',
  offline:
    '<path d="M4 4l16 16"/><path d="M8.4 15.6a5 5 0 0 1 7.1-.3"/><path d="M5 12.2a10 10 0 0 1 4.2-2.4"/><path d="M14.9 9.6A10 10 0 0 1 19 12.2"/><circle cx="12" cy="18.6" r="1" fill="currentColor" stroke="none"/>',
  sliders:
    '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/>' +
    '<circle cx="16" cy="7" r="2.2"/><circle cx="8" cy="17" r="2.2"/>',
  kv:
    '<path d="M4.5 5.5h15v13h-15z"/>' +
    '<path d="M4.5 10h15M9.5 10v8.5"/>',
  undo: '<path d="M4.4 9.6h9.4a5.2 5.2 0 0 1 0 10.4H8"/><path d="M8.2 5 4 9.6 8.2 14"/>',
  expand: '<path d="M4 9V4h5M20 15v5h-5"/><path d="M4 4l5.4 5.4M20 20l-5.4-5.4"/>',
  history: '<path d="M3.6 12a8.4 8.4 0 1 0 2.5-6"/><path d="M3.4 4.4v4.8h4.8"/><path d="M12 8.2V12l3 1.8"/>',
  filter: '<path d="M3.8 5.6h16.4l-6.4 7.6v5.4l-3.6 1.8v-7.2z"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  pencil: '<path d="M4.4 19.6h4.2L19.4 8.8a2.1 2.1 0 0 0-3-3L5.6 16.7z"/><path d="M14.4 6.6l3 3"/>',
  link: '<path d="M10.6 13.4a4 4 0 0 0 5.7 0l2.4-2.4a4 4 0 1 0-5.7-5.7l-1.2 1.2"/><path d="M13.4 10.6a4 4 0 0 0-5.7 0l-2.4 2.4a4 4 0 1 0 5.7 5.7l1.2-1.2"/>',
};

export const ICON_NAMES = Object.keys(PATHS);

/**
 * 生成一个内联 SVG 图标。
 * @param {string} name PATHS 的键
 * @param {number} size 视觉尺寸（默认 18，DS 里统一 16 / 18 / 20 三档）
 * @param {string} extraClass 追加的 class
 */
export function icon(name, size = 18, extraClass = '') {
  const body = PATHS[name];
  if (!body) return '';
  return (
    `<svg class="ico ${extraClass}" width="${size}" height="${size}" viewBox="0 0 24 24" ` +
    `fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" ` +
    `stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`
  );
}

export function iconEl(name, size = 18, extraClass = '') {
  const box = document.createElement('span');
  box.className = 'ico-wrap';
  box.innerHTML = icon(name, size, extraClass);
  return box.firstElementChild || box;
}
