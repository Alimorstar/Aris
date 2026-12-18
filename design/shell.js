// 分区切换：只换选中态，切换栏位置一律不动。
var tabs = document.querySelectorAll('.tab');
var indicator = document.querySelector('.indicator');
var nameEl = document.getElementById('area-name');
var curName = '总览';
var touched = false;

function slideTo(tab) {
  indicator.style.width = tab.offsetWidth + 'px';
  indicator.style.transform = 'translateX(' + tab.offsetLeft + 'px)';
}

// 名字：宽度不用算，四个名字里最宽的那个直接定死；切换只换字
function setName(text) {
  if (!text || text === curName) return;
  var prev = curName;
  curName = text;

  nameEl.getAnimations({ subtree: true }).forEach(function (a) {
    a.cancel();
  });
  var oldLy = document.createElement('span');
  oldLy.className = 'ly';
  oldLy.textContent = prev;
  var newLy = document.createElement('span');
  newLy.className = 'ly';
  newLy.textContent = text;
  if (!motionEnabled()) {
    nameEl.replaceChildren(newLy);
    return;
  }
  nameEl.replaceChildren(oldLy, newLy);

  oldLy.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, easing: 'ease-out', fill: 'forwards' });
  newLy.animate(
    [
      { opacity: 0, transform: 'translateX(2px)' },
      { opacity: 1, transform: 'none' },
    ],
    { duration: 240, easing: 'ease-out', delay: 60, fill: 'backwards' },
  );
  // 放完（或被打断）都只留一层，别越积越多
  setTimeout(function () {
    if (oldLy.isConnected) oldLy.remove();
  }, 320);
}
// 初始对齐（等字体落位再量）
function init() {
  // 名字块宽度 = 四个名字里最宽的那个 + 左右内边距，之后一直不动
  var ruler = document.createElement('span');
  ruler.style.cssText =
    'position:absolute;left:-9999px;top:0;white-space:nowrap;' + 'font-size:13px;letter-spacing:.01em';
  document.body.appendChild(ruler);
  var maxW = 0;
  tabs.forEach(function (t) {
    ruler.textContent = t.getAttribute('aria-label');
    maxW = Math.max(maxW, ruler.getBoundingClientRect().width);
  });
  ruler.remove();
  nameEl.style.width = Math.ceil(maxW) + 14 + 'px';

  if (touched) return; // 已经点过了就别把正在放的字打断
  var cur = document.querySelector('.tab[aria-current="page"]');
  slideTo(cur);
  curName = cur.getAttribute('aria-label');
  var ly = document.createElement('span');
  ly.className = 'ly';
  ly.textContent = curName;
  nameEl.replaceChildren(ly);
}
requestAnimationFrame(init);
if (document.fonts && document.fonts.ready) document.fonts.ready.then(init);
window.addEventListener('resize', function () {
  slideTo(document.querySelector('.tab[aria-current="page"]'));
});

// 大字按时间打招呼；下面一行小字是每日金句（按当天取一条，零点自己换）
var QUOTES = [
  ['不积跬步，无以至千里。', '荀子'],
  ['千里之行，始于足下。', '老子'],
  ['天下难事，必作于易；天下大事，必作于细。', '老子'],
  ['合抱之木，生于毫末。', '老子'],
  ['少则得，多则惑。', '老子'],
  ['慎终如始，则无败事。', '老子'],
  ['知之为知之，不知为不知，是知也。', '论语'],
  ['工欲善其事，必先利其器。', '论语'],
  ['学而不思则罔，思而不学则殆。', '论语'],
  ['欲速则不达。', '论语'],
  ['君子欲讷于言而敏于行。', '论语'],
  ['三人行，必有我师焉。', '论语'],
  ['凡事预则立，不预则废。', '礼记'],
  ['流水不腐，户枢不蠹。', '吕氏春秋'],
  ['博观而约取，厚积而薄发。', '苏轼'],
  ['纸上得来终觉浅，绝知此事要躬行。', '陆游'],
  ['山重水复疑无路，柳暗花明又一村。', '陆游'],
  ['路漫漫其修远兮，吾将上下而求索。', '屈原'],
];

var greetEl = document.getElementById('greeting');
var quoteEl = document.getElementById('quote-text');
var quoteByEl = document.getElementById('quote-by');

function greetingAt(h) {
  if (h < 5) return '夜深了';
  if (h < 9) return '早上好';
  if (h < 11) return '上午好';
  if (h < 13) return '中午好';
  if (h < 18) return '下午好';
  if (h < 23) return '晚上好';
  return '夜深了';
}

function tick() {
  var now = new Date();
  var g = greetingAt(now.getHours());
  if (greetEl.textContent !== g) greetEl.textContent = g;

  var dayOfYear = Math.floor((now - new Date(now.getFullYear(), 0, 1)) / 864e5);
  var q = QUOTES[dayOfYear % QUOTES.length];
  if (quoteEl.textContent !== q[0]) {
    quoteEl.textContent = q[0];
    quoteByEl.textContent = '— ' + q[1];
  }
  setTimeout(tick, 60000); // 开着过夜也会自己换
}
tick();

// Every workspace uses the same DOM-ordered entrance. Only the main blocks
// participate: rows, nodes and late progress updates never extend the sequence.
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const entrances = new Set();
function motionEnabled() {
  return !document.documentElement.classList.contains('still');
}
function finishEntrance() {
  for (const effect of entrances) effect.cancel();
  entrances.clear();
}
// Restore the final, stable hit targets before the user starts interacting.
for (const event of ['pointerdown', 'focusin', 'wheel']) {
  document.addEventListener(
    event,
    (e) => {
      if (entrances.size && e.target.closest?.('.workspace')) finishEntrance();
    },
    { capture: true, passive: true },
  );
}
function enterArea(name) {
  finishEntrance();
  window.scrollTo(0, 0);
  const blocks = document.querySelectorAll('.ws-' + name + ' .rv');
  if (!motionEnabled() || !blocks.length) return;
  const step = Math.max(36, Math.round(400 / blocks.length));
  blocks.forEach((block, i) => {
    const timing = { id: 'area-enter', duration: 340, delay: Math.min(i * step, 650), fill: 'backwards' };
    // Preserve the original independent opacity and motion curves. No forced
    // layout, queued class toggles or persistent hidden state on interruption.
    const effects = [
      block.animate({ opacity: [0, 1] }, { ...timing, easing: 'ease' }),
      block.animate(
        { transform: ['translateY(7px)', 'none'] },
        { ...timing, easing: 'cubic-bezier(.34,.78,.28,1)' },
      ),
    ];
    for (const effect of effects) {
      entrances.add(effect);
      effect.onfinish = effect.oncancel = () => entrances.delete(effect);
    }
  });
}
