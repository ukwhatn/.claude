---
name: create-draft-pr
description: PR を Draft で作成する。変更をローカルで動かして確認し、画面が変わるならスクリーンショットを gh の --attach で貼り、PR テンプレートを全セクション埋め、/self-review の提出前の確認（作成前に A、Ready の前に B）を通し、出した後は CI・レビュー・マージを見張る（taskboard に結ばれたセッションは taskboard の通知を待ち、それ以外は Monitor）。PR 作成の依頼時、実装が一段落して PR 化する時、/create-draft-pr 実行時に使用（gh pr create を直接実行しない）。引数でベースブランチを指定できる。境界: 個別レビューコメントへの対応は pr-comment、PR 全体のレビューは pr-review、複数 PR 規模の計画は plan-feature-prs。
allowed-tools: Bash(git:*), Bash(gh:*), Read, Write
---

# /create-draft-pr

PR を作成する。人のレビュアーが付けそうな指摘を PR を作る前に修正し（`/self-review`）、テンプレートの節を削らずに、レビュアーが聞く問いに本文で先に答えるのが本スキルの主眼。

## 引数

- ベースブランチ名（省略時: PJ CLAUDE.md の BASE_BRANCH）

PR は必ず Draft で作る。Ready は確認 B を通した後に行う（`hooks/pr-gate.py` が Draft でない作成を拒否する）。

## 実行手順

### 1. 現在の状態確認

```bash
git branch --show-current
git status --short
git log <base-branch>..HEAD --oneline
git diff <base-branch> --stat
```

未コミット変更が残っていれば `/commit` を先に実行する（品質チェックもそこで通す）。

### 2. PR テンプレートの確認

```bash
cat .github/PULL_REQUEST_TEMPLATE.md 2>/dev/null || cat .github/pull_request_template.md 2>/dev/null
ls .github/PULL_REQUEST_TEMPLATE/ 2>/dev/null
```

テンプレートがあれば、すべてのセクションを埋め、テンプレートの HTML コメントの指示（読み手の想定・「出す前に」など）に従う。タイトルの規約（`.github/workflows/` のタイトル検査）も読む。レビュアーが記入を前提にした項目が欠けると差し戻しの原因になるので、セクションは削除しない。該当なしのセクションも見出しを残して「特になし」と1行書く。テンプレート内の HTML コメント（`<!-- ... -->`）は削除する。

### 3. 変更内容の確認

```bash
git diff <base-branch> --name-only
git diff <base-branch>
```

### 4. 動作確認とスクリーンショット

PR を作る前に、変更をローカルで実際に通す。lint・typecheck・test の通過は挙動の保証にならないため。

- **すべての差分**: 変更を実際に通す確認（実行・テスト・起動のどれか）をローカルで行う。変更した関数・コマンド・エンドポイントを、変えた入力で呼ぶ
- **画面・UI・挙動が変わる差分**（コンポーネント・テンプレート・CSS・ルーティング・API の応答形式を含む）: ローカルで起動し、変えた操作を画面で通す。ブラウザ操作ツールを使う前に `context/browser-automation.md` を Read する
- **画面が変わる差分**: 変更後の画面のスクリーンショットを撮り、手順6の「テスト方法」に `![<説明>](./<file>.png)` で置く。手順8で同じパスを `--attach` に渡す（挙動と失敗時の扱いは `context/github-cli-notes.md`「画像・動画の添付」）
- **確認できなかった範囲**（ローカルで起動できない外部連携など）は、何を確認できなかったかと理由を「テスト方法」に1行書く

### 5. 本文に書くことを決める

字数ではなく、レビュアーが聞く問いに本文で先に答えているかで測る。人の指摘の多くは「なぜこの方式か」「ほかの案は」「何が残るか」「この語は何か」の形で来る。

- 理由・採らなかった案・既知の限界・範囲を狭めたこと・残っていることは本文に書く（テンプレートに「意図」「残っていること」の節があればそこに書く）
- 計画・会話・メモリで作った呼び名を持ち込まない。本文の外を指すときはリンクか定義を添える
- 作業の経過（やった順、途中で捨てた実装）とテスト実行数の羅列は書かない

### 6. PR 本文の作成

テンプレートがあればその節に従う。無ければ `/writing-prose` スキルを実行して、その GitHub 向けガイド（PR 概要欄）の固定見出しで書く。手順4で通した操作と結果、スクリーンショット（`![<説明>](./<file>.png)`）は検証の節に置く。箇条書きは体言止め・常体、地の文は敬体。パス・関数・設定値・コマンドは `` ` `` で囲む。事実は断定、推測・提案だけぼかす。

チェックリストは、依存追加・スキーマ変更・環境変数・migration の有無を diff で確認してから `[x]` を付ける（確認せずに付けると、レビュアーがその項目を見なくなる）。補足を書くのは2ケースだけ:

- `[ ]` のまま残すとき（理由と後追いの合意を1行）
- 該当ありでレビュアーが判断に迷うとき（1行）

1つの箇条書きに複数の論点を詰め込まない。What+Why+詳細が1文に連なって長くなる場合は文を分割し、設定値・理由・根拠はネストした箇条書きに移す。項目が多く雑多になったら `###` 小見出しでグループ化する。

### 7. 削る（AI の書きすぎを落とす）

書き終えたら、以下を上から順に検索して削除する。いずれもレビュアーの判断材料にならず、本文を長くするだけ。

| 削除するもの | 代わりに |
|---|---|
| テスト実行結果の数値羅列（「N suites / M tests green」） | 「関連テストgreenを確認」1行、または実行コマンド1行 |
| やったこと各項目にぶら下げた2〜4行の解説 | 1項目1行。非自明な1点だけネスト1行 |
| チェックリスト各項目への長い根拠説明 | `[x]` のみ（例外は手順6の2ケース） |
| 「〜することが可能です」「〜に関しまして」等の硬い言い回し | 「〜できます」「〜について」 |
| 概要内の背景説明・まとめの再説明 | 概要は1〜2文。背景は動機に1回だけ |
| セクション末尾の要約・結び | 書かない |

**完了基準**: 上表の該当がゼロで、手順5で決めた問いへの答えが本文に残っている。

### 7-2. 提出前の確認 A

`/self-review` の確認 A を通し、通過を記録する（`hooks/pr-gate.py` が手順8の作成の前に記録を見る）。

### 8. PR 作成

本文はファイルに書き出して `--body-file` で渡す（heredoc だとバッククォートのエスケープが本文に混入することがある）。ブランチの push は、作成とは別の呼び出しで先に済ませる（hook が GitHub 上の head で照合するため）。

```bash
gh pr create --draft \
  --base <base-branch> \
  --title "<タイトル>" \
  --assignee @me \
  --body-file <scratchpad>/pr-body.md \
  --attach ./<file>.png   # 手順4でスクリーンショットを撮ったときだけ。複数なら繰り返す
```

- `--assignee @me` を付ける（未アサインの PR はレビュー担当・追跡の割り当てから漏れるため）
- reviewer が CODEOWNERS 等で自動付与される repo では `--reviewer` を指定しない
- 別ディレクトリ・worktree から実行するときは `--repo <owner>/<repo>` を付ける
- `--attach` が非0で終わったら、失敗したファイルを `gh pr edit <n> --attach` で再送する

### 9. CI と conflict の確認

CI の結果と conflict の有無を自分で確認してから報告する。走行中なら完了まで監視し、失敗・conflict があれば指摘を待たずに原因調査に入る。

```bash
gh pr view <n> --json mergeable,mergeStateStatus,statusCheckRollup
```

**完了基準**: CI が結論（success / failure）に達しており、`mergeable` を確認済み。走行中のまま報告していない。

CI が結論に達したら `/self-review` の確認 B を通して記録し、Ready とレビューの依頼を行う（hook が記録を見る）。

### 10. レビュー待ち・マージ待ちの監視

PR を出したら、PR の状態を見張る。Draft でも見張る（ready にされた後のレビューと CI の再実行を検出するため）。

taskboard に結ばれたセッションでは、Monitor も `watch_create` も張らない。PR がタスクにリンクされていれば、CI の結論・レビュー・コメント・conflict・マージ・クローズを taskboard が lead に通知するので、届いた通知に下の表の「各イベントでやること」を当てる。リンクされたかは `task_get` で確認し、されていなければ `task_update` で追加する（ブランチの PR はターンの終わりに自動でリンクされる）。タグへの反映や ready のような決めた動きで別の手順を始めるときだけ、`watch_create` に `events` か `tag_pattern` を付けて張る。

taskboard に結ばれていないセッションは、Monitor で見張る。

監視するのは CI の結論・レビューの到着・変更要求・マージ（またはクローズ）。状態が変わるたびに1行出し、gh が失敗したときも行を出す（沈黙は成功ではなく、監視が死んでいるのと区別できない）。

```bash
prev=""
while true; do
  cur=$(gh pr view <n> --repo <owner>/<repo> \
    --json state,reviewDecision,mergeStateStatus,statusCheckRollup,reviews \
    --jq '[.state, (.reviewDecision // "" | if . == "" then "NO_DECISION" else . end), .mergeStateStatus,
           "reviews=\(.reviews | length)",
           "checks=" + ([.statusCheckRollup[] | if (.conclusion // "") != "" then .conclusion elif .status then .status else .state end]
                        | group_by(.) | map("\(.[0]):\(length)") | join(","))] | join(" ")' 2>&1) \
    || cur="ERROR $(echo "$cur" | head -1)"
  [ "$cur" != "$prev" ] && echo "$cur"
  prev=$cur
  case "$cur" in MERGED*|CLOSED*) break ;; esac
  sleep 60
done
```

Monitor には `timeout_ms` を上限（1800000）で渡す。期限で切れた通知が来たら、PR が開いている限り同じコマンドで張り直す。

各イベントでやること:

| イベント | やること |
|---|---|
| checks に `FAILURE`・`ERROR`・`TIMED_OUT` が出た | ログを読んで原因を修正し、同じブランチへ push する（出した PR の承認に含まれる）。本文を最終の diff から書き直したファイルで確認 A を通して記録し、push してから同じファイルで `gh pr edit --body-file` し、確認 B を通す |
| `reviews=` が増えた・`CHANGES_REQUESTED` になった | 付いたコメントを読み、`/pr-comment` スキルで対応と返信案を作る。返信の投稿はユーザーの承認を得てから |
| `mergeStateStatus` が `DIRTY` になった | base をローカルで取り込んで conflict を解消し、確認 A を通して push する（`gh pr update-branch` は使わない） |
| `MERGED` | worktree を削除し、ブランチを `git branch -d` で削除し、taskboard の作業項目を `done` にする（列は daemon が進める）。片付けたものを報告に並べる |
| `CLOSED`（マージなし） | 片付けずにユーザーへ報告する |
| `ERROR` 行 | 認証切れ・ネットワークなど原因を確認し、修正してから張り直す |

worktree・ブランチを削除する前に `context/worktree-guide.md` を Read する。

### 11. 結果の報告

次を各1行で報告する:

- PR の URL、base、Draft か
- 確認 A・B の結果（修正した指摘、本文に理由を書いた指摘、ユーザーの判断に回した指摘）
- CI と conflict の状態
- 手順4で確認した操作と、確認できなかった範囲
- 監視を仕込んだことと、起きる条件

---

## PR を分ける条件

条件は AGENTS.md「コミット・ブランチ・PR」が真実源（常駐する側に置くのは、分けるかの判断が本スキルの発動より前に起きるため）。

## PR の型

- **同期 PR**（同一変更を複数ブランチへ入れる）: タイトル先頭に宛先を置き（`[to main]` / `[to develop]` 等）、本文はメイン PR へのリンク1行で足りる。差分（conflict 解消・追加変更）が入ったときだけ、その差分を書く。メイン PR 側の末尾に「同時マージ依頼」を太字で置く
- **スタック PR**（他 PR をベースにする）: 概要直後に blockquote でベース PR と、分けた理由（上の条件のどれか）を1行
- **複数 repo にまたがる変更**: 概要直後に相手側 PR を相互リンクし、マージ順・デプロイ順の前後関係があれば1行添える
- **テンプレートのない repo**: 概要 / やったこと / 影響範囲 / テスト方法 の見出し程度に留める
- **運用作業を伴う PR**（マージ後に手動適用が必要等）: 冒頭に GitHub alert で明示する
  ```
  > [!IMPORTANT]
  > マージ後に <適用作業> を実施します
  ```

## PJ 固有の運用ルール

hotfix 等で複数のベースブランチへ PR を作る運用（sync PR 等）や、リリース PR の作成手順が PJ 固有で定義されている場合は、PJ 側のスキル・ドキュメントの指示を優先する。テンプレートの必須セクション・チェックリストの解釈も PJ 側の規定が優先する。マージを人が行う PJ では、手順10の `MERGED` は人のマージを待って起きる。
