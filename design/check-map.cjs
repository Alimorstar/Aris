const { chromium } = require('../ui/gpt/node_modules/playwright');
const assert = require('node:assert/strict');
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
    p.setDefaultTimeout(5500);
    p.on('pageerror', (e) => {
      console.error(e);
      process.exitCode = 1;
    });
    const one = (s) => p.locator(s).first(),
      click = (s) => one(s).click(),
      tab = (a) => click(`.tab[data-area=${a}]`),
      action = (a) => click(`[data-action=${a}]:visible`);
    await p.goto(require('node:url').pathToFileURL(require('node:path').join(__dirname, 'Aris.html')).href);
    const measure = (selector) =>
      p.evaluate((selector) => {
        document.querySelector(selector).click();
        const effects = document
          .getAnimations()
          .filter((a) => ['area-enter', 'manage-detail'].includes(a.id));
        return effects.map((a) => {
          const { duration, delay, easing } = a.effect.getTiming();
          const first = a.effect.getKeyframes()[0];
          return [a.id, Math.round(duration), Math.round(delay), easing, first.transform || first.opacity];
        });
      }, selector);
    const settings = await measure('.tab[data-area=settings]');
    const manage = await measure('.tab[data-area=manage]');
    assert.deepEqual(manage, settings);
    assert.equal(manage.length, 4);
    assert.ok(manage.every((a) => a[1] === 340));
    assert.deepEqual(
      manage.map((a) => a[2]),
      [0, 0, 200, 200],
    );
    assert.deepEqual(await measure('.tab[data-area=status]'), settings.slice(0, 2));
    assert.deepEqual(await measure('.tab[data-area=manage]'), settings);
    const change = await measure('.chain-pick:nth-child(2)');
    assert.equal(change.length, 1);
    assert.deepEqual(change[0].slice(0, 3), ['manage-detail', 140, 0]);
    await measure('.chain-pick');
    await p.evaluate(() => {
      const effects = () =>
        document.getAnimations().filter((a) => ['area-enter', 'manage-detail'].includes(a.id));
      const before = effects();
      UI.render();
      document.querySelector('.tab[data-area=manage]').click();
      if (effects().some((a) => !before.includes(a))) throw Error('replayed on refresh');
    });
    // Test actual rendered frames, not just the existence of keyframes.
    const selectMotion = async (mode) => {
      await tab('settings');
      await one('[data-pref=motion]').selectOption(mode);
    };
    await p.emulateMedia({ reducedMotion: 'reduce' });
    await selectMotion('on');
    await tab('manage');
    const frames = await p.evaluate(async () => {
      const el = document.querySelector('#detail');
      const samples = [];
      do {
        await new Promise(requestAnimationFrame);
        const style = getComputedStyle(el);
        samples.push([Number(style.opacity), new DOMMatrix(style.transform).m42]);
      } while (el.getAnimations().length && samples.length < 100);
      return samples;
    });
    assert.ok(frames.some(([opacity, y]) => opacity > 0 && opacity < 1 && y > 0));
    assert.deepEqual(frames.at(-1), [1, 0]);
    await selectMotion('system');
    assert.equal((await measure('.tab[data-area=manage]')).length, 0);
    assert.equal((await measure('.chain-pick:nth-child(2)')).length, 0);
    await p.emulateMedia({ reducedMotion: 'no-preference' });
    await p.waitForFunction(() => !document.documentElement.classList.contains('still'));
    assert.deepEqual(await measure('.tab[data-area=settings]'), settings);
    await selectMotion('off');
    assert.equal((await measure('.tab[data-area=manage]')).length, 0);
    assert.equal((await measure('.chain-pick')).length, 0);
    await selectMotion('on');
    assert.deepEqual(await measure('.tab[data-area=manage]'), settings);
    console.log('Settings and management match:', manage);
    await one('.map-node').waitFor();
    const shot = async (f) => {
      await p.mouse.move(1, 1);
      await p.evaluate(() =>
        Promise.all(
          document
            .getAnimations()
            .filter((a) => a.effect.getTiming().iterations !== Infinity)
            .map((a) => a.finished.catch(() => {})),
        ),
      );
      await p.screenshot({ path: require('node:path').join(__dirname, 'screens', f + '.png') });
    };
    assert.equal(await p.locator('.mini-stage').count(), 2);
    assert.equal(await p.locator('.map-node').count(), 6);
    assert.equal(await p.locator('.mini-link').count(), 5);
    assert.equal(await p.locator('.alternate').count(), 1);
    await shot('管理');
    const first = one('.map-node'),
      box = await first.boundingBox(),
      before = await p.evaluate(() => JSON.stringify(ArisBackend.chains));
    assert.equal(box.width, box.height);
    await first.hover();
    assert.equal(await one('.map-tip').innerText(), '探测数据源');
    await first.click();
    await first.dblclick();
    assert.equal(await p.locator('#studio:visible').count(), 0);
    await p.mouse.move(box.x + 10, box.y + 20);
    await p.mouse.down();
    await p.mouse.move(box.x + 65, box.y + 35, { steps: 6 });
    await p.mouse.up();
    assert.equal((await first.boundingBox()).x - box.x, 55);
    assert.equal(await p.evaluate(() => JSON.stringify(ArisBackend.chains)), before);
    await tab('overview');
    await tab('manage');
    await p.evaluate(() =>
      Promise.all(
        document
          .getAnimations()
          .filter((a) => a.id === 'area-enter')
          .map((a) => a.finished),
      ),
    );
    assert.equal((await first.boundingBox()).x - box.x, 55);
    await action('recenter');
    assert.equal((await first.boundingBox()).x, box.x);
    await p.evaluate(() => (window.firstMap = document.querySelector('.mini-world')));
    await action('run');
    await one('.map-node.executing').waitFor();
    assert.equal(await one('.executing').getAttribute('aria-label'), '探测数据源');
    await shot('管理-运行中');
    await p.waitForFunction(
      () => document.querySelector('.executing')?.getAttribute('aria-label') === '核对记录',
    );
    assert.equal(await p.evaluate(() => window.firstMap === document.querySelector('.mini-world')), true);
    await action('locate');
    await p.waitForFunction(
      () => document.querySelector('.executing')?.getAttribute('aria-label') === '检查结束',
    );
    await p.waitForFunction(
      () => document.querySelector('.executing')?.getAttribute('aria-label') === '生成压缩包',
    );
    await action('run');
    await p.waitForFunction(() => !document.querySelector('.executing'));
    await click('#theme-toggle');
    await shot('管理-深色');
    await click('.task-card:nth-child(2) [data-action=edit]');
    assert.match(await one('.flow-tab[aria-pressed=true]').innerText(), /打包并上传/);
    await action('back');
    await click('.chain-pick:nth-child(2)');
    assert.equal(await p.locator('.mini-stage').count(), 1);
    await click('.chain-pick');
    await p.setViewportSize({ width: 390, height: 820 });
    await shot('管理-窄屏');
    console.log('PASS: read only, edges, pan, reset, cache, live updates across tasks, locate, stop, edit');
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
