const { chromium } = require('../ui/gpt/node_modules/playwright');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const { resolve } = require('node:path');
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-gpu'] });
  try {
    const ctx = await browser.newContext({ viewport: { width: 1320, height: 850 }, acceptDownloads: true });
    const page = await ctx.newPage();
    page.setDefaultTimeout(4500);
    page.on('pageerror', (e) => {
      console.error('PAGE', e);
      process.exitCode = 1;
    });
    page.on('console', (m) => {
      if (m.type() === 'error') console.log(m.text());
    });
    const $ = (q) => page.locator(q).first(),
      click = (q) => $(q).click(),
      action = (k) => click('[data-action="' + k + '"]:visible'),
      tab = (k) => click('.tab[data-area="' + k + '"]'),
      field = (k) => $('[data-field=' + k + ']');
    const dest = pathToFileURL(resolve(__dirname, process.argv[2] || 'Aris.html')).href;
    await page.goto(dest);
    await $('#upcoming tr').waitFor();
    await tab('manage');
    await action('edit');
    await $('.acv-card').waitFor();
    const drag = async (a, b) => {
      const p = await $(a).boundingBox(),
        q = await $(b).boundingBox();
      await page.mouse.move(p.x + p.width / 2, p.y + p.height / 2);
      await page.mouse.down();
      await page.mouse.move(q.x + q.width / 2, q.y + q.height / 2, { steps: 10 });
      await page.mouse.up();
    };
    await drag('[data-node="0"] [data-port=on_error]', '[data-node="3"] [data-port=input]');
    assert.equal(await field('on_error').evaluate((x) => x.selectedOptions[0].textContent), '检查结束');
    await action('undo');
    assert.equal(await field('on_error').evaluate((x) => x.selectedOptions[0].textContent), '标记异常');
    await action('expand');
    await $('#expanded-source .cm-content').fill('print(123)');
    await click('[data-answer=apply]');
    await action('back');
    await click('[data-answer=cancel]');
    await action('save');
    await action('back');
    await tab('manage');
    await action('edit');
    assert.match(await $('#source').innerText(), /print\(123\)/);
    await action('back');
    await action('new');
    await field('name').fill('自动化测试');
    await field('mode').selectOption('daily');
    await field('times').fill('08:45, 12:30');
    await click('[data-act=python]');
    await field('name').fill('校验');
    await action('save');
    await action('back');
    await action('run');
    await tab('status');
    await click('[data-key=running]');
    await action('run');
    await page.waitForFunction(() => !ArisBackend.running.length);
    await tab('settings');
    const download = page.waitForEvent('download');
    await action('export-all');
    const json = JSON.parse(require('node:fs').readFileSync(await (await download).path(), 'utf8'));
    assert.equal(json.length, 5);
    assert.ok(json.at(-1).next_run);
    await $('#import').setInputFiles({
      name: 'copy.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(json.at(-1))),
    });
    await field('name').waitFor();
    assert.equal(await field('enabled').isChecked(), false);
    await action('back');
    await click('[data-answer=discard]');
    const docs = ctx.waitForEvent('page', { timeout: 4500 });
    await $('.tab[data-area=manage]').click({ modifiers: ['Control'] });
    const manual = await docs;
    await manual.waitForLoadState();
    assert.equal(await manual.locator('section:target').getAttribute('id'), 'manage');
    await manual.close();
    for (const width of [1200, 830, 640, 390]) {
      await page.setViewportSize({ width, height: 780 });
      for (const k of ['overview', 'status', 'settings', 'manage']) {
        await tab(k);
        assert.ok(
          await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
          k + width,
        );
      }
      await action('edit');
      await $('.acv').waitFor();
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        'editor' + width,
      );
      await action('back');
    }
    console.log('PASS', dest, 'wiring undo Python save stop schedule import/export help 4 widths');
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
