// 使い方（デッキのディレクトリで実行する）:
//   node export.mjs pdf    build/deck.pdf          全フレームの最終状態を 1 ページずつ PDF に
//   node export.mjs shots  build/shots [n ...]     フレームを静止状態で PNG に（目視用）。番号を渡すとそのフレームだけ（変えたフレームの確認）
//   node export.mjs motion build/motion n [n ...]  フレーム n から n+1 への動きの途中と最後を PNG に
//   node export.mjs sheet  build/sheet.png         全フレームを 1 枚に並べた一覧の PNG
import { chromium } from 'playwright-core';
import { pathToFileURL } from 'node:url';
import { mkdirSync, rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

const [mode, out, ...rest] = process.argv.slice(2);
const url = pathToFileURL(resolve('index.html')).href;
const browser = await chromium.launch({ channel: 'chrome' });
const open = async (q, reduce = true) => {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, reducedMotion: reduce ? 'reduce' : 'no-preference' });
  await page.goto(url + q);
  await page.waitForFunction(() => window.__printReady === true || window.__ready === true, null, { timeout: 60000 });
  await page.evaluate(() => document.fonts.ready);
  return page;
};
try {
  if (mode === 'pdf') {
    mkdirSync(dirname(out), { recursive: true });
    const page = await open('?print');
    await page.waitForTimeout(300);
    await page.pdf({ path: out, preferCSSPageSize: true, printBackground: true });
    console.log('pdf', out);
  } else if (mode === 'shots') {
    // 前回の PNG が残ると、消えたフレームの画像を見てしまうので消してから書く（番号の指定が無いとき）
    if (!rest.length) rmSync(out, { recursive: true, force: true });
    mkdirSync(out, { recursive: true });
    const page = await open('?static#1');
    const n = await page.evaluate(() => window.__deck.F.length);
    const list = rest.length ? rest.map(Number) : Array.from({ length: n }, (_, i) => i + 1);
    for (const no of list) {
      await page.evaluate((i) => window.__deck.show(i, false), no - 1);
      await page.waitForTimeout(80);
      await page.screenshot({ path: `${out}/${String(no).padStart(2, '0')}.png` });
    }
    console.log('shots', list.join(','));
  } else if (mode === 'motion') {
    mkdirSync(out, { recursive: true });
    const page = await open('#1', false);
    for (const a of rest.map(Number)) {
      await page.evaluate((i) => window.__deck.show(i - 1, false), a);
      await page.waitForTimeout(300);
      await page.evaluate(() => window.__deck.next());
      await page.waitForTimeout(200);
      await page.screenshot({ path: `${out}/${a}-mid.png` });
      await page.waitForTimeout(1600);
      await page.screenshot({ path: `${out}/${a}-end.png` });
    }
    console.log('motion', rest.join(','));
  } else if (mode === 'sheet') {
    mkdirSync(dirname(out), { recursive: true });
    const page = await open('?print');
    await page.evaluate(() => {
      const ps = [...document.querySelectorAll('.page')];
      ps.forEach((pg, i) => { pg.style.outline = '6px solid #999'; pg.dataset.no = i + 1; });
      const body = document.body;
      document.documentElement.style.height = 'auto'; body.style.height = 'auto';
      body.style.display = 'grid'; body.style.gridTemplateColumns = 'repeat(4, 1920px)'; body.style.gap = '40px'; body.style.zoom = '0.2';
    });
    // 並べたページの範囲だけを切り出す（fullPage は縮める前の大きさで撮るので、外に余白が出る）
    const clip = await page.evaluate(() => {
      const rs = [...document.querySelectorAll('.page')].map((pg) => pg.getBoundingClientRect());
      return { x: 0, y: 0, width: Math.ceil(Math.max(...rs.map((r) => r.right)) + 4), height: Math.ceil(Math.max(...rs.map((r) => r.bottom)) + 4) };
    });
    await page.screenshot({ path: out, clip, fullPage: true });
    console.log('sheet', out);
  } else {
    console.error('mode は pdf・shots・motion・sheet のどれか');
    process.exitCode = 2;
  }
} finally {
  await browser.close();
}
