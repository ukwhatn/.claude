// 全フレームの最終状態で、レイアウトの崩れを検査する。問題があれば終了コード 1。
//   node check.mjs
// 見るもの:
//   はみ出し       文字が舞台（1920x1080）の外に出ている
//   幅あふれ       箱の中身が箱の幅を超えている
//   折り返し       <br> の無い要素が 2 行以上になっている（自動の折り返し）
//   文字の重なり   互いを含まない 2 つの文字の要素が重なっている
//   文字と箱       文字が、その文字を含まない箱（枠か背景のある要素）の縁をまたいでいる。箱の内側に収まる文字（札の上のラベル）は検出しない
// 誤検知になる形: inline の span どうしの外枠の重なり、余白のある 1 行の箱。検査は図の意味と読み上げとの一致を見ないので、変えたフレームは export.mjs の shots で画像にして目で見る
import { chromium } from 'playwright-core';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const b = await chromium.launch({ channel: 'chrome' });
const p = await b.newPage({ viewport: { width: 1920, height: 1080 }, reducedMotion: 'reduce' });
const errs = [];
p.on('pageerror', (e) => errs.push(String(e)));
p.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
await p.goto(pathToFileURL(resolve('index.html')).href + '?print');
await p.waitForFunction(() => window.__printReady, null, { timeout: 60000 });
await p.evaluate(() => document.fonts.ready);
const out = await p.evaluate(() => {
  const res = [];
  const visible = (c) => c && c !== 'transparent' && !/rgba\(.*,\s*0\)$/.test(c);
  document.querySelectorAll('.page').forEach((pg, i) => {
    const no = i + 1;
    const pr = pg.getBoundingClientRect();
    const rel = (e) => { const r = e.getBoundingClientRect(); return { x: r.left - pr.left, y: r.top - pr.top, r: r.right - pr.left, b: r.bottom - pr.top, h: r.height }; };
    const all = [...pg.querySelectorAll('*')].filter((e) => !e.closest('svg') || e.tagName === 'svg');
    const texts = all.filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
      .map((e) => ({ e, t: e.textContent.trim().slice(0, 18), ...rel(e) }));
    const boxes = all.filter((e) => {
      if (e.classList.contains('stage-print') || e.classList.contains('frame')) return false;
      const cs = getComputedStyle(e);
      return (parseFloat(cs.borderTopWidth) > 0 && visible(cs.borderTopColor)) || visible(cs.backgroundColor);
    }).map((e) => ({ e, ...rel(e) }));
    for (const o of texts) {
      const cs = getComputedStyle(o.e);
      if (o.x < -1 || o.y < -1 || o.r > 1921 || o.b > 1081) res.push(`p.${no}: はみ出し「${o.t}」 ${Math.round(o.x)},${Math.round(o.y)}-${Math.round(o.r)},${Math.round(o.b)}`);
      if (cs.display !== 'inline' && o.e.scrollWidth > o.e.clientWidth + 2) res.push(`p.${no}: 幅あふれ「${o.t}」 ${o.e.scrollWidth}>${o.e.clientWidth}`);
      const lh = cs.lineHeight === 'normal' ? parseFloat(cs.fontSize) * 1.6 : parseFloat(cs.lineHeight);
      const pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
      if (cs.display !== 'inline' && !cs.display.includes('flex') && !o.e.querySelector('br') && o.h - pad > lh * 1.5) res.push(`p.${no}: 折り返し「${o.t}」 h=${Math.round(o.h)}`);
    }
    const cross = (P, Q) => [Math.min(P.r, Q.r) - Math.max(P.x, Q.x), Math.min(P.b, Q.b) - Math.max(P.y, Q.y)];
    for (let a = 0; a < texts.length; a++) for (let c = a + 1; c < texts.length; c++) {
      const P = texts[a], Q = texts[c];
      if (P.e.contains(Q.e) || Q.e.contains(P.e)) continue;
      const [w, h] = cross(P, Q);
      if (w > 4 && h > 10) res.push(`p.${no}: 文字の重なり「${P.t}」と「${Q.t}」`);
    }
    for (const T of texts) for (const B of boxes) {
      if (B.e.contains(T.e) || T.e.contains(B.e)) continue;
      const [w, h] = cross(T, B);
      if (w <= 4 || h <= 4) continue;
      const inside = T.x >= B.x - 2 && T.y >= B.y - 2 && T.r <= B.r + 2 && T.b <= B.b + 2;
      if (!inside) res.push(`p.${no}: 文字と箱「${T.t}」が <${B.e.tagName.toLowerCase()} class="${B.e.className.baseVal ?? B.e.className}"> の縁をまたぐ`);
    }
  });
  return { n: document.querySelectorAll('.page').length, res };
});
console.log(`frames ${out.n}`);
console.log(out.res.join('\n') || '検査: 問題なし');
if (errs.length) console.log('errors:\n' + errs.join('\n'));
await b.close();
process.exit(out.res.length || errs.length ? 1 : 0);
