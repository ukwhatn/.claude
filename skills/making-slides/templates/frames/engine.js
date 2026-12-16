/* フレームの列を 1920x1080 の舞台で順に見せる。frames.js が window.FRAMES と window.DECK を定義する。
   同じ data-k を持つ要素はフレームをまたいで同じ物として扱い、前の位置・大きさ・色から動かす（FLIP）。
   data-from="<key>" は「前のフレームのその要素から来た」物として、その位置から動かす。data-in は新しく出る要素の出方（fade・rise・drop・pop・grow・draw）。
   ?print は全フレームを静止状態で縦に並べる（PDF 用）。?static はフレームを動きなしで出す（確認用）。
   ?presenter は発表者の画面（今のスライド・次のスライド・台本・経過時間）。「投影用のスライドを開く」で開いた窓と同じページを出す。
   ?mirror は発表者の画面に埋め込む表示専用のスライド（親から postMessage で受けたページを出すだけ）。
   窓どうしは window.open の参照への postMessage でつなぐ（file:// でも届く）。BroadcastChannel にも同じものを送る。 */
(() => {
  const W = 1920, H = 1080;
  const D = 400, EASE = 'cubic-bezier(.22,1,.36,1)';
  const params = new URLSearchParams(location.search);
  const PRINT = params.has('print');
  const STATIC = params.has('static');
  const MIRROR = params.has('mirror');
  const REDUCED = STATIC || matchMedia('(prefers-reduced-motion: reduce)').matches;
  const F = window.FRAMES;
  const stage = document.getElementById('stage');
  let cur = -1, curEl = null, ghosts = [], scale = 1, pvWin = null;
  const chan = 'BroadcastChannel' in window ? new BroadcastChannel('deck:' + location.pathname) : null;

  const html = (fr) => (typeof fr.html === 'function' ? fr.html() : fr.html);

  // 相手の窓へ送る。BroadcastChannel と窓の参照の両方で送るので、受け側は同じページへの指示を無視する
  function tell(msg, wins) {
    if (chan) chan.postMessage(msg);
    for (const w of wins) { try { if (w && w !== window && !w.closed) w.postMessage(msg, '*'); } catch (_) {} }
  }

  function fit() {
    if (PRINT) return;
    scale = Math.min(innerWidth / W, innerHeight / H);
    stage.style.transform = `translate(-50%,-50%) scale(${scale})`;
  }

  function build(i) {
    const el = document.createElement('div');
    el.className = 'frame ' + (F[i].cls || '');
    el.innerHTML = html(F[i]);
    return el;
  }

  function snapshot(root) {
    const m = new Map();
    if (!root) return m;
    for (const el of root.querySelectorAll('[data-k]')) {
      const cs = getComputedStyle(el);
      m.set(el.dataset.k, { r: el.getBoundingClientRect(), c: cs.color, bg: cs.backgroundColor, bc: cs.borderColor, op: cs.opacity, el });
    }
    return m;
  }

  function settle() {
    for (const a of document.getAnimations()) { try { a.finish(); } catch (_) {} }
    for (const g of ghosts) g.remove();
    ghosts = [];
  }

  function flip(node, s, delay) {
    const r = node.getBoundingClientRect();
    if (!r.width && !r.height) return;
    const dx = (s.r.left - r.left) / scale, dy = (s.r.top - r.top) / scale;
    const shape = node.dataset.shape !== undefined;
    const sx = r.width ? s.r.width / r.width : 1, sy = r.height ? s.r.height / r.height : 1;
    const tf = shape ? `translate(${dx}px,${dy}px) scale(${sx},${sy})` : `translate(${dx}px,${dy}px) scale(${sy})`;
    const cs = getComputedStyle(node);
    node.animate([
      { transformOrigin: '0 0', transform: tf, color: s.c, backgroundColor: s.bg, borderColor: s.bc, opacity: s.op },
      { transformOrigin: '0 0', transform: 'none', color: cs.color, backgroundColor: cs.backgroundColor, borderColor: cs.borderColor, opacity: cs.opacity },
    ], { duration: D, easing: EASE, delay, fill: 'backwards' });
    countUp(node, s.el, delay);
  }

  // 数字の要素どうしが対応したら、前の値から数える
  function countUp(node, old, delay) {
    const to = Number(node.dataset.count), from = Number(old && old.dataset.count);
    if (!Number.isFinite(to) || !Number.isFinite(from) || to === from) return;
    const dec = (node.dataset.count.split('.')[1] || '').length;
    const fmt = (v) => v.toFixed(dec);
    const final = node.textContent;
    const t0 = performance.now() + delay;
    node.textContent = fmt(from);
    const tick = (now) => {
      const t = Math.min(Math.max((now - t0) / D, 0), 1);
      const e = 1 - Math.pow(1 - t, 3);
      node.textContent = t >= 1 ? final : fmt(from + (to - from) * e);
      if (t < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  function enter(node) {
    const delay = 120 + Number(node.dataset.delay || 0);
    const how = node.dataset.in || 'fade';
    const k = {
      fade: [{ opacity: 0 }, { opacity: 1 }],
      rise: [{ opacity: 0, transform: 'translateY(28px)' }, { opacity: 1, transform: 'none' }],
      drop: [{ opacity: 0, transform: 'translateY(-60px)' }, { opacity: 1, transform: 'none' }],
      pop: [{ opacity: 0, transform: 'scale(.6)' }, { opacity: 1, transform: 'none' }],
      grow: [{ transformOrigin: '50% 100%', transform: 'scaleY(0)' }, { transformOrigin: '50% 100%', transform: 'none' }],
      draw: [{ transformOrigin: '0 50%', transform: 'scaleX(0)' }, { transformOrigin: '0 50%', transform: 'none' }],
    }[how] || [{ opacity: 0 }, { opacity: 1 }];
    node.animate(k, { duration: how === 'fade' ? 260 : 420, delay, easing: EASE, fill: 'backwards' });
  }

  function animateIn(el, snap) {
    const matched = new Set();
    const walk = (node) => {
      for (const ch of node.children) {
        const k = ch.dataset.k;
        if (k !== undefined) {
          const s = snap.get(k);
          const delay = Number(ch.dataset.delay || 0);
          if (s) { matched.add(k); flip(ch, s, delay); }
          else if (ch.dataset.from && snap.get(ch.dataset.from)) flip(ch, snap.get(ch.dataset.from), delay);
          else enter(ch);
        } else if (ch.querySelector('[data-k]')) walk(ch);
        else enter(ch);
      }
    };
    walk(el);
    return matched;
  }

  // quiet: 発表者の画面からの指示で動いたときは送り返さない（送り返すと、速く送ったときに戻される）
  function show(i, animate, quiet) {
    i = Math.max(0, Math.min(F.length - 1, i));
    settle();
    const snap = animate && !REDUCED ? snapshot(curEl) : null;
    const el = build(i);
    stage.appendChild(el);
    const old = curEl;
    curEl = el; cur = i;
    if (snap && old) {
      const matched = animateIn(el, snap);
      for (const [k, s] of snap) if (matched.has(k)) s.el.style.visibility = 'hidden';
      ghosts.push(old);
      old.style.pointerEvents = 'none';
      old.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 180, easing: 'ease-out', fill: 'forwards' })
        .onfinish = () => { old.remove(); ghosts = ghosts.filter((x) => x !== old); };
    } else if (old) old.remove();
    document.getElementById('idx').textContent = `${i + 1} / ${F.length}`;
    if (location.hash !== '#' + (i + 1)) history.replaceState(null, '', '#' + (i + 1));
    if (!quiet && !MIRROR) tell({ type: 'at', i }, [window.opener, pvWin]);
  }

  const next = () => show(cur + 1, true);
  const prev = () => show(cur - 1, false);

  function presenter() {
    pvWin = window.open(location.pathname + '?presenter' + location.hash, 'deck-presenter', 'width=1280,height=800');
  }

  function bindKeys() {
    addEventListener('keydown', (e) => {
      const k = e.key;
      if (['ArrowRight', ' ', 'PageDown', 'Enter', 'ArrowDown'].includes(k)) { e.preventDefault(); next(); }
      else if (['ArrowLeft', 'PageUp', 'Backspace', 'ArrowUp'].includes(k)) { e.preventDefault(); prev(); }
      else if (k === 'Home') show(0, false);
      else if (k === 'End') show(F.length - 1, false);
      else if (k === 'f') { document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen(); }
      else if (k === 'p') presenter();
    });
    stage.addEventListener('click', (e) => {
      const r = stage.getBoundingClientRect();
      e.clientX < r.left + r.width / 3 ? prev() : next();
    });
    const onMsg = (d) => { if (d && d.type === 'go' && d.i !== cur) show(d.i, d.i === cur + 1, true); };
    if (chan) chan.onmessage = (m) => onMsg(m.data);
    addEventListener('message', (m) => onMsg(m.data));
  }

  function startPrint() {
    document.body.classList.add('print');
    for (let i = 0; i < F.length; i++) {
      const page = document.createElement('div');
      page.className = 'page';
      const st = document.createElement('div');
      st.className = 'stage-print';
      st.appendChild(build(i));
      page.appendChild(st);
      document.body.appendChild(page);
    }
    stage.remove();
    document.getElementById('hud').remove();
    window.__printReady = true;
  }

  function startPresenter() {
    document.body.className = 'presenter';
    const src = (q, n) => `${location.pathname}?${q}#${n + 1}`;
    let at = Math.max(0, Math.min(F.length - 1, (parseInt(location.hash.slice(1), 10) || 1) - 1));
    let aud = null, t0 = null, fs = 32;
    document.body.innerHTML = `<div class="pv">
  <div class="pv-top">
    <span id="pvIdx"></span>
    <span class="pv-time">経過 <b id="pvTime">--:--</b></span>
    <button id="pvReset" type="button">経過を 0 に戻す</button>
    <span class="pv-sp"></span>
    <span id="pvLink" class="pv-link"></span>
    <button type="button" onclick="this.blur(); window.open('script.html', 'deck-script')">台本の全体を開く</button>
    <button id="pvOpen" type="button">投影用のスライドを開く</button>
  </div>
  <div class="pv-main">
    <div class="pv-cur"><iframe id="pvCur" tabindex="-1" src="${src('mirror', at)}"></iframe></div>
    <div class="pv-side">
      <div class="pv-lbl">次のスライド</div>
      <div class="pv-nextbox"><iframe id="pvNext" tabindex="-1" src="${src('mirror&static', Math.min(at + 1, F.length - 1))}"></iframe><div class="pv-end" id="pvEnd">最後のスライドです</div></div>
      <div class="pv-help">→・スペース: 次へ　←: 前へ　＋・−: 文字の大きさ<br>投影用の窓を外部ディスプレイへ移し、その窓で f を押すと全画面になります。どちらの窓で送っても、もう一方が追いかけます。</div>
    </div>
  </div>
  <div class="pv-notes" id="pvNotes"></div>
</div>`;
    const $ = (id) => document.getElementById(id);
    const DECK = window.DECK || {};
    // 経過時間を数え始めるページ（1 始まり）。前に別の人の枠（会社紹介など）があるときに、自分の枠の最初のページを指す
    const clockFrom = Math.max(0, (DECK.clockFrom || 1) - 1);
    // 各ページが属する節（frames.js の sec を持つページから、次の sec までの間）
    const secOf = [];
    F.forEach((f, i) => { secOf[i] = f.sec || (i ? secOf[i - 1] : null); });
    const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
    // 台本の欄に入りきらない枚は、入るまで文字を小さくする（＋・−で決めた大きさが上限）
    const fitNotes = () => {
      const n = $('pvNotes');
      let s = fs;
      n.style.fontSize = s + 'px';
      while (n.scrollHeight > n.clientHeight && s > 18) { s -= 2; n.style.fontSize = s + 'px'; }
      n.scrollTop = 0;
    };
    addEventListener('resize', fitNotes);
    const render = (anim) => {
      $('pvIdx').textContent = `${at + 1} / ${F.length}`;
      // 台本は frames.js の各ページの t・scr・say・go を、台本の HTML（build_script.mjs）と同じ形で出す。文章に言い換えない
      const f = F[at], sec = secOf[at];
      $('pvNotes').innerHTML = `<div class="pv-sec">${sec ? `${sec.tag ? `<span class="t ${sec.kind || ''}">${esc(sec.tag)}</span>` : ''}${esc(sec.title)}` : ''}<span class="pv-no">p.${at + 1}${f.t ? '・' + f.t + ' 秒' : ''}</span></div>`
        + `<div class="pv-body">${f.scr ? `<div class="scr">${esc(f.scr)}</div>` : ''}${(f.say || []).length ? `<ul>${f.say.map((l) => `<li>${l}</li>`).join('')}</ul>` : ''}${at + 1 < F.length ? `<span class="go">▶ 送る${f.go ? `（${esc(f.go)}）` : ''}</span>` : ''}</div>`;
      fitNotes();
      $('pvCur').contentWindow.postMessage({ type: 'show', i: at, anim }, '*');
      const hasNext = at + 1 < F.length;
      $('pvNext').style.visibility = hasNext ? 'visible' : 'hidden';
      $('pvEnd').style.display = hasNext ? 'none' : 'flex';
      if (hasNext) $('pvNext').contentWindow.postMessage({ type: 'show', i: at + 1, anim: false }, '*');
      if (t0 === null && at >= clockFrom) t0 = Date.now();
      history.replaceState(null, '', '#' + (at + 1));
    };
    const go = (i, anim) => {
      i = Math.max(0, Math.min(F.length - 1, i));
      if (i === at) return;
      at = i;
      render(anim);
      tell({ type: 'go', i }, [aud, window.opener]);
    };
    const onMsg = (d) => {
      if (!d) return;
      if (d.type === 'at' && d.i !== at) { const anim = d.i === at + 1; at = d.i; render(anim); }
      else if (d.type === 'mirror-ready') render(false);
    };
    if (chan) chan.onmessage = (m) => onMsg(m.data);
    addEventListener('message', (m) => onMsg(m.data));
    $('pvReset').onclick = (e) => { e.currentTarget.blur(); t0 = Date.now(); };
    $('pvOpen').onclick = (e) => {
      e.currentTarget.blur();
      aud = window.open(src('', at).replace('?#', '#'), 'deck-audience', 'popup,width=1280,height=720');
    };
    setInterval(() => {
      if (t0 !== null) {
        const s = Math.floor((Date.now() - t0) / 1000);
        $('pvTime').textContent = `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
      }
      const live = [aud, window.opener].some((w) => { try { return w && !w.closed; } catch (_) { return false; } });
      $('pvLink').textContent = live ? '投影用の窓: つながっています' : '投影用の窓: 開いていません';
      $('pvLink').classList.toggle('live', live);
    }, 500);
    addEventListener('keydown', (e) => {
      const k = e.key;
      if (['ArrowRight', ' ', 'PageDown', 'Enter', 'ArrowDown'].includes(k)) { e.preventDefault(); go(at + 1, true); }
      else if (['ArrowLeft', 'PageUp', 'Backspace', 'ArrowUp'].includes(k)) { e.preventDefault(); go(at - 1, false); }
      else if (k === 'Home') go(0, false);
      else if (k === 'End') go(F.length - 1, false);
      else if (k === '+' || k === '=' || k === '-') { fs = Math.max(20, Math.min(56, fs + (k === '-' ? -4 : 4))); fitNotes(); }
    });
    render(false);
  }

  function startMirror() {
    document.body.classList.add('mirror');
    fit();
    addEventListener('resize', fit);
    const h = parseInt(location.hash.slice(1), 10);
    show(isNaN(h) ? 0 : h - 1, false, true);
    addEventListener('message', (m) => { const d = m.data; if (d && d.type === 'show' && (d.i !== cur || !d.anim)) show(d.i, d.anim, true); });
    try { parent.postMessage({ type: 'mirror-ready' }, '*'); } catch (_) {}
  }

  function start() {
    if (params.has('presenter')) return startPresenter();
    if (PRINT) return startPrint();
    if (MIRROR) return startMirror();
    fit();
    addEventListener('resize', fit);
    bindKeys();
    const h = parseInt(location.hash.slice(1), 10);
    show(isNaN(h) ? 0 : h - 1, false);
    addEventListener('hashchange', () => { const n = parseInt(location.hash.slice(1), 10) - 1; if (!isNaN(n) && n !== cur) show(n, false); });
    window.__deck = { F, show, next, prev, get cur() { return cur; } };
    window.__ready = true;
  }

  // 寸法を測る前に書体を読み終える（読み込みの途中で測ると、代わりの書体の寸法で動く）
  (document.fonts ? Promise.all([...document.fonts].map((f) => f.load().catch(() => {}))).then(() => document.fonts.ready) : Promise.resolve()).then(start);
})();
