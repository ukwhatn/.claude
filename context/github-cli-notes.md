# GitHub CLI・集計の注意

`gh` での画像添付・大量ページの取得・PRの状態の報告と、多バイト文字列の集計で外しやすい点。

## 画像・動画の添付

- **PR・issueの本文やコメントに画像・動画を貼るときは、ブラウザでアップロードせず `gh` の `--attach` を使う**（gh v2.99.0以降の `gh pr create` / `gh pr edit` / `gh pr comment` / `gh issue create` / `gh issue edit` / `gh issue comment`）。ブラウザ操作ツールのプロファイルはGitHubにログインしていないことがあり、アップロードできない。`gh --version` が古ければ先に更新する
  - 本文に `![alt](./shot.png)` と書いて `--body-file` と一緒に `--attach ./shot.png` を渡すと、その参照がアップロード先のURLに置き換わる。本文フラグなしで渡すと既存本文の末尾に追記される
  - 一部の添付だけ失敗しても成功分で更新され、exit codeは非0になる。exit codeを見て、失敗したファイルを再送する

## 組織の SAML SSO で拒否されたとき

`gh` が「Resource protected by organization SAML enforcement」（403）を返したら、会話ごとに手順を考えず、次の手順だけを使う。手順が会話ごとに変わると、ユーザーは効かない操作を何度も繰り返すことになる。

1. 自分でログインを起動する。Claude Code のサンドボックスの中では Keychain にトークンを書き込めないので、サンドボックスの外（`dangerouslyDisableSandbox`）で、背景実行にする
   ```bash
   gh auth login -h github.com -p https -w -s project,read:org,repo,workflow,gist --skip-ssh-key > /tmp/gh-login.log 2>&1 < /dev/null
   ```
2. `/tmp/gh-login.log` からワンタイムコードを読み、ユーザーには次の2つだけを頼む
   - https://github.com/login/device を開き、コードを入力する
   - 承認画面で対象の組織に ✓ が付いていることを確認して「Authorize」を押す
3. ログインの終了の通知が届いたら、拒否された `gh` のコマンドを再実行して通ることを確認する

次の手順は効かないので、ユーザーに示さない。

- 組織の SSO のページ（`/orgs/<組織>/sso`）を開いて認可してもらう。ブラウザのセッションが認可されても、`gh` の OAuth トークンには付かないことがある
- ユーザーに `! gh auth refresh` を実行してもらう。サンドボックスの中で動き、Keychain に新しいトークンを書けずにログインが無効になる

## 取得

- **`gh api --paginate` は大量ページで接続リセットが起きてもexit 0を返し、取得結果が警告なく欠損する**。数千件規模の取得はページ単位で取得し、失敗ページのみリトライする方式にし、取得件数を期待値と突き合わせる

## PRの状態の報告

- PRの状態を棚卸しして報告するときは、未レビュー / approve済み未マージ / 修正済みでre-review未依頼 の3分類で出す。レビュー依頼は個人宛のみを対象とし、チーム宛は除外する
- PRの承認判定は人間レビュワーのApproveのみで行う。`gh pr view` の `reviewDecision` はbotのApproveを含むため、そのまま「承認済み」と報告しない（内訳: `gh api repos/<owner>/<repo>/pulls/<n>/reviews --jq '.[] | "\(.user.login) type=\(.user.type) \(.state)"'`）

## 集計

- **多バイト文字列の集計に `sort | uniq -c` を使わない**（ロケール依存の照合で異なる文字列が統合され、カテゴリ数が実際より少なく出る）。集計はPython等の明示的なカウントで行い、チャンク別と全体の集計が矛盾しないか突き合わせる
