// frames.js の台本の項目（sec・t・scr・say・go・cut）と window.DECK から、台本の HTML（script.html）を作る。
// スライドを直したら、同じ時に frames.js の台本の項目も直し、このスクリプトを実行する。script.html は手で直さない。
//   node build_script.mjs [出力先。既定は script.html]
import { readFileSync, writeFileSync } from 'node:fs';
import vm from 'node:vm';

const out = process.argv[2] || 'script.html';
const win = {};
vm.runInNewContext(readFileSync('frames.js', 'utf8'), { window: win });
const F = win.FRAMES, D = win.DECK || {};
const from = Math.max(0, (D.clockFrom || 1) - 1);
const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

// 節ごとにまとめ、節の終わりの経過時刻（clockFrom のページから数える）を付ける
const secs = [];
let acc = 0;
F.forEach((f, i) => {
  if (f.sec || !secs.length) secs.push({ ...(f.sec || { title: '' }), frames: [], end: 0 });
  const s = secs[secs.length - 1];
  s.frames.push(i);
  if (i >= from) acc += f.t || 0;
  s.end = acc;
});
const total = acc;
const missing = F.map((f, i) => (i >= from && !f.t ? i + 1 : null)).filter(Boolean);

const fr = (i) => {
  const f = F[i];
  const say = (f.say || []).map((l) => `<li>${l}</li>`).join('');
  const go = i + 1 < F.length ? `<span class="go">▶ 送る${f.go ? `（${esc(f.go)}）` : ''}</span>` : '';
  return `<div class="f${i < from ? ' sub' : ''}"><div class="no">${i + 1}${f.t ? `<small>${f.t} 秒</small>` : ''}</div><div>${f.scr ? `<div class="scr">${esc(f.scr)}</div>` : ''}${say ? `<ul>${say}</ul>` : ''}${go}</div></div>`;
};
const cuts = F.map((f, i) => (f.cut ? `<li>p.${i + 1}: ${esc(f.cut[0])}（−${f.cut[1]} 秒）</li>` : '')).filter(Boolean);
const src = (D.sources || []).map(([n, s]) => `<tr><td>${esc(n)}</td><td>${esc(s)}</td></tr>`).join('');

const html = `<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(D.title || '')}（台本）</title>
<style>
:root { --bg:#f7f7f5; --card:#fff; --ink:#1f1f1f; --sub:#5f6368; --rule:#d9dcdf; --p:#d6044e; --p-t:#fbdde8; --s:#0b6f6b; --s-t:#d5f0ee; --go:#b45000; }
@media (prefers-color-scheme: dark) { :root { --bg:#15171a; --card:#1d2024; --ink:#e6e8eb; --sub:#a0a7b0; --rule:#33383e; --p:#f87191; --p-t:#3d1a26; --s:#5fd3cb; --s-t:#123533; --go:#f0a060; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font-family:"Noto Sans JP",system-ui,sans-serif; line-height:1.65; font-size:15px; }
main { max-width:880px; margin:0 auto; padding:28px 16px 64px; }
h1 { font-size:22px; margin:0 0 4px; }
.lead { color:var(--sub); margin:0 0 16px; }
h2 { font-size:17px; margin:28px 0 8px; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
h2 .t { font-size:13px; font-weight:700; padding:2px 10px; border-radius:8px; background:var(--rule); }
h2 .p { background:var(--p-t); color:var(--p); }
h2 .s { background:var(--s-t); color:var(--s); }
h2 .clock { margin-left:auto; font-size:13px; color:var(--sub); font-weight:400; }
.f { background:var(--card); border:1px solid var(--rule); border-radius:10px; padding:10px 14px; margin:6px 0; display:grid; grid-template-columns:64px 1fr; gap:4px 12px; }
.f.sub { border-style:dashed; }
.f .no { font-weight:700; font-size:14px; }
.f .no small { display:block; color:var(--sub); font-weight:400; font-size:12px; }
.f .scr { color:var(--sub); font-size:13px; }
.f ul { margin:2px 0 0; padding-left:18px; }
.go { display:inline-block; margin-top:4px; font-size:12px; font-weight:700; color:var(--go); }
table { border-collapse:collapse; width:100%; background:var(--card); font-size:14px; }
th, td { border:1px solid var(--rule); padding:6px 10px; text-align:left; vertical-align:top; }
</style>
</head>
<body>
<main>
<h1>${esc(D.title || '')}（台本）</h1>
<p class="lead">p.${from + 1} から最後まで約 ${clock(total)}。1 枚 = 1 クリック。番号は PDF のページ番号と同じ。各枚の「▶ 送る」で次へ進む</p>
${secs.map((s) => `<h2>${s.tag ? `<span class="t ${s.kind || ''}">${esc(s.tag)}</span>` : ''}${esc(s.title)} <span class="clock">${s.frames[s.frames.length - 1] >= from ? `〜${clock(s.end)}` : `p.${s.frames[0] + 1}〜${s.frames[s.frames.length - 1] + 1}`}</span></h2>
${s.frames.map(fr).join('\n')}`).join('\n')}
${cuts.length ? `<h2>時間が押したとき</h2>\n<ul>\n${cuts.join('\n')}\n</ul>` : ''}
${src ? `<h2>数字の出所</h2>\n<table>\n<tr><th>数字</th><th>出所</th></tr>\n${src}\n</table>` : ''}
</main>
</body>
</html>
`;
writeFileSync(out, html);
console.log(`${out}: ${F.length} 枚、p.${from + 1} から ${clock(total)}`);
if (missing.length) console.log(`秒数の無いページ: ${missing.join(', ')}`);
