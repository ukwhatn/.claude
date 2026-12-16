# HTML（frames）で作る

目次: 1 選ぶとき / 2 セットアップ / 3 フレームの書き方 / 4 動き / 5 台本 / 6 発表者の画面 / 7 検査と書き出し / 8 1つのファイルで渡す / 9 既知の罠

`templates/frames/` は、1920x1080 の舞台にフレームを順に出す自作のエンジンと、その検査・書き出し・台本の道具。reveal.js を使わない。

## 1. 選ぶとき

- 同じ要素（箱・カード・人・数字）が画面をまたいで変形・移動し、状態の変化を見せる図が主役の登壇
- 内蔵ディスプレイに今と次のスライドと台本、プロジェクターにスライドだけを出したい
- 台本と画面を1つの定義で保守したい（台本の HTML と発表者の画面を同じ定義から作るので、食い違いが起きない）

段階表示が箇条書きの fragment だけで足りるなら、reveal.js（`references/html.md`）で作る。

## 2. セットアップ

```bash
cp -R <このスキルのディレクトリ>/templates/frames/. <デッキのディレクトリ>/
cd <デッキのディレクトリ> && npm install
```

```
<デッキのディレクトリ>/
├── index.html        舞台。frames.js と engine.js を読む
├── frames.js         フレームと台本の定義（デッキごとに書く。見本が入っている）
├── engine.js         FLIP の遷移・?print・?static・?presenter・?mirror（書き換えない）
├── style.css         舞台・印刷・発表者の画面・文字の段・見本の部品。色は :root を書き換える
├── presenter.html    発表者の画面の入口（index.html?presenter へ移る）
├── build_script.mjs  frames.js から台本の HTML（script.html）を作る
├── check.mjs         全フレームのレイアウト検査
└── export.mjs        PDF・PNG・動きの途中・一覧の書き出し
```

## 3. フレームの書き方

- 1フレーム = 1クリック = 1発話。`frame({ html, sec, t, scr, say, go, cut })` で追加する。項目の意味は見本の `frames.js` の冒頭
- 部品は見本のヘルパー（`A`・`BOX`・`CARD`・`TAG`・`WIRE`）で書き、座標は舞台の px で指定する
- 文字はすべて `white-space: nowrap` の段（`.msg`・`.big`・`.mid`・`.lbl`・`.sm`・`.note`）に入れ、改行は句の切れ目に `<br>` で入れる
- 組の間ずっと出す見出し（困りごと N とやったこと）は、組のすべてのフレームに同じ `data-k` で置く。動かないので、聞き手は今どの組の話かを見失わない
- 図を書く前に、その図で示すことを1文でコメントに書く（見本の「図で示すこと」）。1文で書けない図は作らない

## 4. 動き

- `data-k`: 次のフレームの同じ値の要素へ、位置・大きさ・色・不透明度を補間して動く。数字の要素どうしなら `data-count` の値から数える
- `data-shape`: 縦横を別々に伸縮する（箱・カード）。付けない要素は縦横比を保つ（文字が歪まない）
- `data-from="<key>"`: 前のフレームのその要素の位置から出てくる（1つの箱から複数のカードが出るとき）
- `data-in`: 新しく出る要素の出方（`fade`・`rise`・`drop`・`pop`・`grow`・`draw`）。`data-delay` で順をずらす
- 読み上げの条件に当てはまる要素は全部動かす。条件に合わないものを残すなら、残したことが読める文字（「テストが無い」）を添える
- 条件は記号（関門の縦棒など）で表さず、レーンのラベルに文字で書く。説明が必要な記号では、聞き手が絵の意味を推測することになる
- 動きを減らす設定と `?static` では動かずに最終状態を出す。PDF も最終状態

## 5. 台本

持ち時間のある登壇は、台本を frames.js の各フレームに持たせ、`node build_script.mjs` で script.html を作る。発表者の画面も同じ項目を出す。

- `say`: 言うことの箇条書き。セリフの文章にしない
- `t`: 秒数。節ごとの経過時刻と全体の時間は build_script.mjs が合計する
- `scr`: 画面の説明（何が映っているか）
- `go`: 送るときの注意。次のフレームで図が大きく動くなら、何が起きるかを書く
- `cut`: 時間が押したときに削れる内容と秒数。台本の「時間が押したとき」に並ぶ
- `window.DECK.sources`: 数字の出所。台本の末尾の表になる。母数・期間・除いたもの・測った区間を書く

スライドを修正したら、同じ時に同じフレームの台本の項目も修正し、build_script.mjs を再実行する。script.html を手で修正せず、文章に言い換えたり要約したりしない。人に見せる場所（taskboard に結ばれた会話はタスクの文書）には、生成した script.html を載せる。

## 6. 発表者の画面

- 開き方: `presenter.html` を開き、「投影用のスライドを開く」で開いた窓をプロジェクターへ移動して `f` で全画面にする。投影用の窓で `p` を押しても発表者の画面が開く
- 配置: 上の段に枚数・経過時間・投影用の窓のつながり・「台本の全体を開く」「投影用のスライドを開く」、左に今のスライド（投影と同じ動き）、右に次のスライド、下に台本のそのフレームの部分
- 経過時間は `DECK.clockFrom` のページに来たときから数える（前に別の人の枠があるとき、自分の枠の最初のページにする）
- 台本の欄に入りきらないフレームだけ文字を小さくする。今のスライドは画面の高さの半分までにして、縦が狭い窓でも台本の欄を残す

## 7. 検査と書き出し

```bash
node check.mjs                                   # レイアウト検査。問題があれば終了コード 1
node export.mjs shots build/shots 12 13          # 変えたフレームを PNG にして目で見る
node export.mjs sheet build/sheet.png            # 全フレームの一覧
node export.mjs motion build/motion 12           # フレーム 12 から 13 への動きの途中と最後
node export.mjs pdf build/deck.pdf
uv run --with pymupdf python3 <このスキルのディレクトリ>/scripts/verify_pdf.py build/deck.pdf --expect-pages <フレーム数> --allow-fonts NotoSansJP
node build_script.mjs
```

- check.mjs が見るもの: はみ出し、幅あふれ、`<br>` の無い折り返し、文字どうしの重なり、文字が箱の縁をまたぐ重なり（箱の内側に収まるラベルは検出しない）
- 誤検知になる形: inline の span どうしの外枠の重なり、余白のある1行の箱
- check.mjs は図の意味と読み上げとの一致を見ない。変えたフレームは必ず shots で画像にして目で見る

## 8. 1つのファイルで渡す

```bash
uv run --with pillow python3 <このスキルのディレクトリ>/scripts/html_single.py index.html dist/<名前>.html
```

CSS・JS・画像・使う文字の書体を埋め込む。発表者の画面（`?presenter`）も同じファイルで動く。「台本の全体を開く」は script.html を別に読むので、1つのファイルだけを渡す相手には script.html も添える。

## 9. 既知の罠

- 速く送ると前のページへ戻される
  - 原因: 発表者の画面からの指示で動いた窓が、自分の位置を送り返す
  - 対処: engine.js は、指示で動いた窓から送り返さない（`show` の `quiet`）
- 窓どうしの指示が file:// で届かない
  - 原因: BroadcastChannel は file:// でブラウザによって届かない
  - 対処: `window.open` で得た窓の参照へ postMessage でも送る（engine.js の `tell`）
- 発表者の画面でキーが効かなくなる、ボタンがもう一度押される
  - 原因: プレビューの iframe がクリックでフォーカスを取る。押したボタンにフォーカスが残り、スペースと Enter でもう一度押される
  - 対処: iframe は `pointer-events: none`、押したボタンは `blur()` する
- 動きの位置がずれる
  - 原因: 書体を読み終える前に寸法を測った
  - 対処: engine.js は `document.fonts` を読み終えてから始める
- 矢じりの向きが曲線と合わない
  - 原因: 矢じりを別の線分で描いた
  - 対処: SVG の `marker`（`orient="auto"`）で描き、svg を `overflow: visible` にする（見本の `WIRE`）
