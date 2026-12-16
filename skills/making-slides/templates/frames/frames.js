/* フレームの定義（見本）。1 フレーム = 1 クリック。同じ data-k の要素はフレームをまたいで動く（engine.js）。
   各フレームに台本の項目を持たせる。台本の HTML（node build_script.mjs）と発表者の画面は、どちらもここから作る。
     html: 画面（文字列か、文字列を返す関数）
     sec:  節の始まりのフレームにだけ付ける { title, tag, kind }。kind は 'p'（困りごと）か 's'（やったこと）
     t:    秒数
     scr:  画面の説明（台本で、何が映っているかを 1 句で）
     say:  言うことの箇条書き（文章に書き直さない。HTML を書ける）
     go:   送るときの注意。次のフレームで図が大きく動くなら、何が起きるかを書く
     cut:  時間が押したときに削れる内容と、削れる秒数 */
(() => {
  const F = [];
  const frame = (o) => F.push(o);

  // ---------- 部品 ----------
  const px = (v) => (v == null ? '' : `${v}px`);
  const st = (x, y, w, h, extra = '') => `left:${px(x)};top:${px(y)};${w != null ? `width:${px(w)};` : ''}${h != null ? `height:${px(h)};` : ''}${extra}`;
  // 絶対配置の要素。k を付けると、次のフレームの同じ k の要素へ動く
  const A = (k, cls, style, inner = '', attrs = '') => `<div class="a ${cls}"${k ? ` data-k="${k}"` : ''} style="${style}"${attrs ? ' ' + attrs : ''}>${inner}</div>`;
  const TAG = (text, cls = '') => `<span class="tag ${cls}">${text}</span>`;
  // data-shape を付けた要素は、縦横を別々に伸縮して動く（箱・カード）。付けない要素は縦横比を保つ（文字）
  const BOX = (k, x, y, w, h, label) => `<div class="box" data-k="${k}" data-shape style="${st(x, y, w, h)}"><div class="bl">${label}</div></div>`;
  const CARD = (k, x, y, cls = '', attrs = '') => `<div class="card ${cls}" data-k="${k}" data-shape style="${st(x, y)}"${attrs ? ' ' + attrs : ''}></div>`;
  // 矢印。矢じりは marker で描き、線の終わりの向きに合わせる
  const WIRE = (id, d, color = 'var(--ink)') => `<svg class="wire" style="${st(0, 0, 1920, 1080)}" viewBox="0 0 1920 1080">
    <defs><marker id="${id}" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="4.5" markerHeight="4.5" orient="auto"><path d="M0 0 L10 5 L0 10 z" style="fill:${color}"/></marker></defs>
    <path d="${d}" style="fill:none;stroke:${color};stroke-width:6" marker-end="url(#${id})"/></svg>`;

  // 困りごとと、やったこと。左上の見出しは組の間ずっと出しておく（今どの組の話かを聞き手が見失わないため）
  const P = [null, ['確認を待つ時間が長い', '人が確認するものを絞る']];
  const HP = (n, sol = false) => A('hp' + n, '', st(120, 60), TAG(`困りごと${n}`, 'warn'), 'data-in="rise"')
    + A('hpt' + n, 'mid', st(340, 53), P[n][0], 'data-in="rise" data-delay="80"')
    + (sol ? A('hs' + n, '', st(120, 140), TAG('やったこと', 'ok'), 'data-in="rise"') + A('hst' + n, 'mid', st(340, 133), P[n][1], 'data-in="rise" data-delay="80"') : '');

  // ---------- 表紙 ----------
  frame({
    html: () => `${A('title', 'msg', st(160, 330), '資料の題を<br>句の切れ目で改行する', 'data-in="rise"')}
      ${A('name', 'lbl', st(160, 720), '話し手の名前')}`,
    sec: { title: '導入' }, t: 5, scr: '表紙', say: ['題を読む'],
  });

  // ---------- 困りごと 1 ----------
  // 数字には、何から何までを測ったかを画面に書く。母数と除いたものは台本の出所に書く
  frame({
    html: () => `${HP(1)}
      ${A('n1', 'num', st(160, 300) + 'font-size:220px', '<span data-k="n1v" data-count="29">29</span>%', 'data-in="pop"')}
      ${A('n1l', 'lbl', st(160, 560), '確認を頼んでから終わるまで<br>1 週間以上かかったもの')}
      ${A('n1s', 'note', st(160, 700), '<期間> の <件数> 件。自動で作られたものを除く')}`,
    sec: { title: '確認を待つ時間が長い', tag: '困りごと1', kind: 'p' }, t: 15, scr: '29% と、測った区間',
    say: ['1 日以内に終わるものもある', 'でも 3 件に 1 件近く（29%）は 1 週間以上'], go: '左上の札は残り、レーンの図に変わる',
  });

  // ---------- やったこと 1: 条件を文字で書いたレーンへ振り分ける ----------
  // 図で示すこと（1 文）: 条件に合うものだけが人のレーンに残り、残りは AI のレーンへ移る
  const cards = [0, 1, 2, 3, 4, 5];
  const risky = new Set([1, 4]);
  const lanes = (split) => `
    <div class="lane" style="${st(700, 300, 1100, 220)}"></div>${A('ln-h', 'lbl', st(730, 320), 'お金・権限に触れる → 人が確認する')}
    <div class="lane" style="${st(700, 600, 1100, 220)}"></div>${A('ln-a', 'lbl', st(730, 620), 'それ以外 → AI が確認する')}
    ${BOX('sort', 160, 470, 360, 200, '振り分け')}
    ${WIRE('w1', 'M520 540 C 600 540, 620 420, 690 420')}${WIRE('w2', 'M520 600 C 600 600, 620 720, 690 720')}
    ${cards.map((i) => {
      // 読み上げの条件に当てはまるものは全部動かす。一部だけ動かすと、絵が言っている条件と合わない
      if (!split) return CARD('c' + i, 200 + (i % 3) * 100, 700 + Math.floor(i / 3) * 70, '', `data-in="drop" data-delay="${i * 60}"`);
      const top = risky.has(i), j = cards.filter((c) => risky.has(c) === top).indexOf(i);
      return CARD('c' + i, 760 + j * 100, top ? 420 : 720, top ? 'ng' : 'ok');
    }).join('')}`;
  frame({
    html: () => `${HP(1, true)}${lanes(false)}`,
    sec: { title: '人が確認するものを絞る', tag: 'やったこと', kind: 's' }, t: 12, scr: '振り分けの箱と 2 つのレーン',
    say: ['お金・権限に触れるものは必ず人が確認する', 'それ以外は AI が確認する'], go: 'カードが条件どおりに 2 つのレーンへ分かれる',
  });
  frame({
    html: () => `${HP(1, true)}${lanes(true)}`,
    t: 10, scr: 'カードが 2 つのレーンに分かれた', say: ['人のレーンに残るのは 6 件のうち 2 件'],
    cut: ['この枚の説明は省き、前の枚の「それ以外は AI」で送る', 8],
  });

  // ---------- まとめ ----------
  frame({
    html: () => `${A('sum-h', 'mid', st(120, 64), '資料全体の主張を句で書く')}
      ${A('sm-p1', '', st(120, 254), TAG('困りごと1', 'warn'), 'data-in="rise"')}${A('sm-pt1', 'lbl', st(340, 250), P[1][0], 'data-in="rise"')}
      ${A('sm-s1', 'lbl', st(1060, 250) + 'color:var(--accent-ink)', P[1][1], 'data-in="rise" data-delay="60"')}`,
    sec: { title: 'まとめ' }, t: 15, scr: '困りごととやったことの組', say: ['確認を待つ時間が長い → 人が確認するものを絞った'],
  });

  // デッキ全体の項目。台本の HTML の冒頭・時間が押したとき・数字の出所に出る
  window.DECK = {
    title: '資料の題',
    clockFrom: 1, // 経過時間を数え始めるページ。前に別の人の枠があるなら、自分の枠の最初のページにする
    sources: [['29%', '<期間> に終わった <件数> 件。確認を頼んだ時点から終わるまで。自動で作られたものを除く']],
  };
  window.FRAMES = F;
})();
