# ブラウザ操作（Claude in Chrome / playwright / chrome-devtools）

ブラウザ操作ツール（`mcp__claude-in-chrome__*` / `mcp__playwright__*` / `mcp__chrome-devtools__*`）の使い方と、ブラウザ自動化の構成。マシン固有の実値（browser名 → deviceIdの対応・ポート・プロファイルの場所）は `~/.claude/local/chrome-browser-mapping.md` と `CLAUDE.local.md`（git管理外。存在しない環境もある）。

## Claude in Chrome（browser識別）

Chrome拡張は複数profileの同時接続をサポートするが、Connected browserのnameを永続的に変えるUI / APIは無い（Anthropic側のfeature requestが未実装）。

- `list_connected_browsers` の `name` はconnectedAt順に「Browser 1/2/3」で動的採番される。`switch_browser` のConnect時に入力したnameが反映されることがあるが、他browserの再接続でresetされることがあるため信用しない
- stableな識別子はdeviceIdだけ（マシンごとに固有。Chromeプロファイルのuser dataから生成）
- mappingを確定させたい場合: 該当Chromeを再起動 → `list_connected_browsers` でconnectedAtが更新されたdeviceIdがそのbrowser
- 環境変数（`CLAUDE_CHROME_BROWSER` 等）/ `settings.json` での事前指定は未サポート
- **最初のタブを開く前に、どのChromeを操作するかを確定させる**。接続済みのbrowserが1つに絞れているときはエラーが出ず、既定のbrowserで通知なく操作が進むため、意図と違うChromeを操作していることに気付けない。`list_connected_browsers` でdeviceIdを確認し、`select_browser({deviceId})` で明示してから操作を始める。ユーザーはbrowserをマシン名・プロファイル名で指すので、名前 → deviceIdの対応は `local/chrome-browser-mapping.md` をReadする
- `computer` ツール等が「Multiple Chrome browsers are connected」エラーになったら、`list_connected_browsers` → `select_browser({deviceId})` で選ぶか、`switch_browser` で対象ChromeのConnectボタンをユーザーにclickしてもらう

## ブラウザ操作MCP（複数セッションでの共有）

普段使いのブラウザを複数セッションから同時に操作する場合、MCPサーバをセッションごとに起こさない。stdioで起こすと、拡張ブリッジ方式では拡張が同時に1接続しか保持しないため後から繋いだセッションが先のセッションを切断し、CDP直結方式では接続ごとにブラウザ側の承認ダイアログが出る。

使うブラウザ経路は3つに限る: Claude in Chrome（普段使いのChromeを拡張経由で操作）、playwright（自動化専用Chromeを常駐サーバ経由で操作）、chrome-devtools（同じ自動化専用ChromeにCDPで繋いで計測）。ユーザーが起動したブラウザへCDPで繋ぐ構成（chrome-devtools-mcpの `--autoConnect`、playwrightの `--cdp-endpoint` 等）は置かない。接続ごとにブラウザ側の承認ダイアログが出るため。サーバ自身にブラウザを起動させれば承認経路を通らない。

新規PCでのセットアップは `bin/playwright-mcp-setup.sh` を実行するだけ（冪等）。LaunchAgentの生成・配置、CDPポートを開けるplaywright設定の生成、`~/.claude.json` の `mcpServers.playwright`（HTTP）と `mcpServers.chrome-devtools`（`npx chrome-devtools-mcp --browserUrl http://127.0.0.1:<CDPポート>`）の設定、nodeバージョンの確認、`bin/playwright-mcp-extensions.txt` に並べた拡張の導入までを行う。サイトへのログインは、下の「自動化Chromeでのログイン」の `browser-login` で行う。

構成は「サーバ1本を常駐させ、各セッションはHTTPクライアントとして接続する」。playwright-mcpの場合:

- 常駐: `~/.claude/bin/playwright-mcp-server.sh`（LaunchAgent。ラベルとログパスはセットアップスクリプトが決める）
- 自動化専用Chromeは Chrome Beta で動かす（セットアップスクリプトが brew で入れる。無いマシンでは普段使いと同じChromeで動く）。macOSはアプリをbundle IDで1つに扱うので、普段使いと同じ `Google Chrome.app` で起動すると、Dockやリンクから開いたChromeが自動化側に吸われる
  - playwrightはタブを作るときに背景の指定を付けないので、Chromeはタブのたびに前面に出て、仮想デスクトップも移る。`bin/playwright-mcp-background-tabs.cjs` を `NODE_OPTIONS` の `--require` で読み込ませ、タブの作成に `background: true` を付けている。playwrightの更新で書き換える箇所が無くなると、サーバのログに `[background-tabs] pattern not found` が出て、前面に出る動作に戻る。タブの選択（`browser_tabs` の select）は playwright-mcp が明示的に前面に出すので、今も前面に出る
  - 安定版で使っていたプロファイルをBetaで開くと、Betaはcookieを読めずに空にする。切り替えるときは、プロファイルの写しを安定版で開いてcookieをCDPで読み出し、Betaに書き込む。Googleアカウントのcookieは、移したあとの再起動で消えるマシン（手元のMac）と残るマシン（studio）があった。移したあとにアカウント選択画面と `myaccount.google.com/u/<n>/` の遷移先でログイン状態を確認し、切れていれば `browser-login` で入り直す
- 接続: MCP設定は `{"type":"http","url":"http://127.0.0.1:8931/mcp"}`
- サーバ自身が `--user-data-dir`（自動化専用のuser-data-dir）でブラウザを起動し、`--shared-browser-context` で全クライアントに同一コンテキストを共有させる。起動フラグの追加は `--config` の `browser.launchOptions.args` で渡す
- **自動化ドライバに普段使いのブラウザプロファイルを開かせない**。ドライバはブラウザ起動時に既定でモックの資格情報ストア（`--use-mock-keychain` / `--password-store=basic`）と `--disable-extensions` を付ける。OSキーチェーン由来の鍵で暗号化されたcookieとアカウントトークンは復号できなくなってcookieストアが再作成され、拡張は無効化されたうえで未参照ディレクトリが削除される。ブックマークと履歴は暗号化されていないため残るので、被害が部分的にしか見えず、プロファイルが壊れたことに気付きにくい
- 自動化専用Chromeでは拡張が動く。playwright-mcpは `--disable-extensions` を既定の起動引数から外している
  - 拡張は `bin/playwright-mcp-extensions.txt` にChromeウェブストアのIDを書き、セットアップスクリプトで入れる。外部拡張の設定を置き、起動後に `chrome.management.setEnabled` で有効にするので、人の操作もVNCも使わない
  - playwright設定の `ignoreDefaultArgs` で `--disable-default-apps` と `--disable-background-networking` を外している。この2つが付いていると、Chromeは外部拡張の設定を読まず、拡張のダウンロードと更新もしない
  - ストアに無い拡張（手元で開発している拡張など）は、そのマシンだけの一覧 `~/.claude/local/playwright-mcp-unpacked-extensions.txt`（git管理外）にディレクトリのパスを書く。ブランド版のChromeは `--load-extension` を受け付けないので、`--enable-unsafe-extension-debugging` を付けて起動し、CDPの `Extensions.loadUnpacked` で読み込む。読み込んだ拡張は再起動で消えるので、`bin/playwright-mcp-pin.py` がブラウザの起動を検知するたびに読み込む（最大で約1分遅れる）
  - 1Password拡張は入れない。解除した拡張は個人アカウント全体を読めるので、無認証のCDPポートに繋がるすべてのクライアントから読める状態になる。ページの `navigator.credentials` も置き換えるので、`browser-login` の仮想認証器より先にパスキーの要求を受け取る
- 接続クライアントが0になるとブラウザが閉じられるため、常駐クライアント（`bin/playwright-mcp-pin.py`）が接続を1本保持し続けてブラウザを閉じさせない
- 永続プロファイルは同時に1インスタンスからしか開けない。サーバ起動前にブラウザが起動しているとprofile lockで失敗する
- 共有コンテキストの弱点: 応答しないタブが1枚あると、タブ一覧の取得が返らず全セッションの操作がブロックされる。タブ操作が応答しなくなったら、まず応答しないタブがあるかを確認する（未コミットのタブ・プリレンダーされたタブが該当し得る）

同一コンテキストを共有するため、タブは自分のものだけを触る:

- 操作の開始時に自分のタブを新規に開き、以後は自分のcurrent tabに対してのみ操作する
- `browser_tabs` のindex指定でselect / closeしない（indexは他セッションのタブ開閉でずれるため、ユーザーの既存タブや他セッションのタブを誤って閉じてしまう）。自分のタブを閉じるときはindexを省く（current tabが閉じる）
- タブ一覧にはユーザーの実タブが全て見える。読み取った内容を無関係な文脈で持ち出さない

## 自動化Chromeでのログイン（browser-login）

ログイン画面が出たら、ユーザーにVNCでのログインを頼む前に `bin/browser-login` を使う。ヘルパーが1Passwordのvault（`0_Primary`）の値を入力欄に入れ、エージェントには状態だけを返す。エージェントはID・パスワード・TOTP・秘密鍵を受け取らないので、`browser_type` や `browser_fill_form` に値を書かない。

サービスアカウントは組み込みのPersonal vaultを読めないので、自動化に使うLogin項目はサービスアカウントが読める `0_Primary` に置く（2026-11-25 に専用vault `Z_Automation` から移設した）。ログインが失敗し続けるときは、ユーザーに項目の値が古くないかを確認してもらう。

ヘルパーはvaultを名前でなくIDで参照する。`login` と `items` は、サービスアカウントが読めるvaultが1つだけであることを確認してそのIDを使い、2つ以上なら `vault-not-unique` で止まる。`enroll-passkey` は、Login項目が属するvaultのIDを使う。vaultの改名はアカウントの全マシンに同時に効くので、名前で参照すると改名のたびに全マシンで失敗する。

1. 自分のタブで、titleの末尾に目印を付ける（目印は英数字・`-`・`_` の4〜64文字。ほかのセッションと重ならない値にする）。Googleのログイン画面のように遷移のたびにtitleを書き換えるサイトでは目印が消えるので、ヘルパーを起動する直前と `tab-not-found` が出たときに付け直す

   ```js
   // browser_evaluate
   () => { document.title += ' [browser-login:<目印>]' }
   ```

2. ヘルパーを背景で起動する（Bashの `run_in_background`）。項目IDは `browser-login items`（vaultのLogin項目のID・題・URLだけを出す）で調べる。サービスアカウントのトークンが無いマシンでは使えない

   ```sh
   ~/.claude/bin/browser-login login --tab-mark <目印> --item <項目ID> [--timeout 120]
   ```

   同じサービスの項目が複数あるときは、題から選ばない。別のアカウントで入ると、ログインは通っても権限の無い画面で止まる。入るアカウントが作業の前提（画面に出る組織・所有者など）から分かれば、ユーザー本人の `op` で項目のユーザー名をその値と照合し、一致した件数だけを見る（値は出力しない）。分からなければ、どの項目かをユーザーに問う

   ```sh
   op item get <項目ID> --format json | jq -r '.fields[] | select(.purpose=="USERNAME") | .value' | grep -c -x -F '<アカウント>'
   ```

3. 画面の操作（次へ・ログイン・パスキーでログイン のクリック）は自分で行う。ヘルパーは、ID・パスワード・TOTPの欄が出るたびに1回ずつ値を入れ、パスキーの要求には仮想認証器で応答する。状態は標準出力に1行1つのJSONで出る
   - **ヘルパーを起動してから止めるまでは、スナップショットを作るツール（`browser_click`・`browser_navigate`・`browser_snapshot`・`browser_find` など）を使わない。** playwrightのスナップショットは、パスワード欄に入った値を伏せずに書き出し、`.playwright-mcp/` のファイルにも残す。クリックと遷移は `browser_evaluate`（ボタンを文言で探して `click()`、遷移は `location.href`）で行い、画面は `browser_take_screenshot` で確認する（パスワードは伏せ字で写る）
     - ヘルパーが動いている間は、PreToolUse hook（`hooks/browser-login-guard.py`）が、playwrightとchrome-devtoolsのツールのうちスナップショットを返さないもの以外を拒否する。動いているかは、実行記録（`~/.local/state/browser-login/run-*.json`）のpidが生きているかで判定する
     - ヘルパーは終了するとき（stop・パスキーの認証・時間切れ・例外・SIGINTのどれでも。SIGKILLを除く）、パスワードとTOTPの欄（1桁ずつの欄の組を含む）に残った値を空にする。ログインが進まないまま止めたあとにスナップショットを取っても、値は写らない
   - OTPを1桁ずつの欄（`maxLength=1` の欄が並び、サイトのJSが隠れた本当の欄へ値を写す形）で受ける画面では、ヘルパーはTOTPの欄（`autocomplete=one-time-code` かOTP系の名前の欄）から、同じまとまりの1桁の欄をDOM順に集め、1桁ずつfocusとオリジンを確認して入力する。組への入力全体をTOTPの1回と数える。隠れた本当の欄には入力しない（ヘルパーは見えている欄だけを対象にし、桁の欄に入力された値はサイトのJSが本当の欄へ写すため）。1桁ずつの欄の組は入力後のスクリーンショットにコードが平文で写るので、画面の確認は送信の後にする
   - このマシン用のパスキーが無いときも、ヘルパーは空の仮想認証器を入れる。サイトのパスキーの要求はすぐ失敗するので、サイトの「別の方法を試す」からパスワードに進む（仮想認証器が無いと、Chrome自体のパスキーのダイアログが出て、要求が保留のまま残る）
4. 画面でログインの完了を確認したら、`browser-login stop --tab-mark <目印>` で終了させる。パスキーで認証したときと時間切れのときは、ヘルパーが自分で終了する

状態と、そのときにすること:

- `filled`（`field` が `username` / `password` / `totp`）: 値を入れた。次のボタンを押す。1桁ずつの欄の組に入力したときは `boxes` に欄の数が出る
- `passkey-ready` / `passkey-asserted`: このマシン用のパスキーを入れた / 認証した
- `origin-mismatch`: 入力欄のオリジンが、項目のURLのホストともそのサブドメインとも一致しないので入れなかった。タブがそのサービスのページから転送されて来た、項目のURLと同じ登録ドメインのログインのホスト（`<サービス>.com` の項目に対する `login.<サービス>.com` など）なら、`browser-login stop` で終了させ、下の「項目のURLを追加する」でそのオリジンを追加してからログインし直す。それ以外のオリジンには値を入力せず、ユーザーに伝える
- `fill-skipped`: 欄を見つけたが入力の直前に確認できなかった
- `fill-abandoned`（`reason` が `digit-count-mismatch` / `digit-focus-lost`）: 1桁ずつの欄の組で、欄の数とコードの桁数が合わない / 入力の途中で次の桁の欄をfocusできなかったので、入力を中止した（入力済みの桁は空にした）。このヘルパーはTOTPを再入力しないので、送信せずに `browser-login stop` で止め、画面の欄の形を添えてユーザーに伝える
- `already-running` / `busy`: 同じタブで別のヘルパーが動いている / このマシンで同じパスキーを使うログインが動いている。終わるのを待つ
- `tab-not-found` / `tab-ambiguous`: 目印の付いたタブが無い / 2つ以上ある
- `token-missing` / `token-permissions` / `vault-not-unique` / `item-not-found` / `rate-limited`: ユーザーに伝えて止まる。再試行しない
- `timeout`: 入れた欄は `filled` に出る。メールやSMSの確認コード、CAPTCHA、端末の管理状態を確認するSSOで止まっているなら、ユーザーに頼む

パスキーはマシンごとに自動化専用のものを登録する（1Passwordに保存したパスキーは秘密鍵を書き出せないため）。登録は手元のMacで、ユーザー本人の `op` を使って行う（1Passwordの承認が出る）。

```sh
~/.claude/bin/browser-login enroll-passkey --tab-mark <目印> --item <項目ID> --for-host <マシンのLocalHostName>
```

起動したらサイトのパスキー追加の操作をする。トークンを置いたマシンの台数分、`--for-host` を変えて繰り返す。マシン名は各マシンの `scutil --get LocalHostName` の値。

### 項目のURLを追加する

ユーザー本人の `op`（1Passwordのアプリの承認が出ることがある）で、項目のURLにログインのオリジンを追加する。1Password CLI のJSONでの書き換えは項目に保存したパスキーを削除し、CLIからはパスキーの有無が見えないので、追加したら項目の題と追加したURLを報告し、パスキーが削除されていれば項目の履歴から戻せることを添える。

```sh
id=<項目ID>; origin=https://<ホスト>
# 追加した後のURLを見る（書き換えない）
op item get "$id" --format json | jq --arg o "$origin" '.urls += [{"href": $o}]' | op item edit "$id" --dry-run --format json | jq '[.urls[].href]'
op item get "$id" --format json | jq --arg o "$origin" '.urls += [{"href": $o}]' | op item edit "$id" --format json >/dev/null
~/.claude/bin/browser-login items | grep "$id"
```

### Apple Accountの確認コード（このMacに許可の画面が出るとき）

Appleの2ファクタ認証は、同じApple AccountでサインインしているMacに許可の画面を表示し、許可するとそこに確認コードを表示する。作業しているMacがそのApple Accountでサインインしていれば、ユーザーに頼まずに次の手順で入力する。許可とコードの画面はユーザーの画面を塞ぐので、画面が出たらほかの調べものを挟まずに続けて行う。始める前に、許可の画面が出ても押さずに待つことと、1分たって残っていれば自分で入力してよいことをユーザーに伝える。Peekabooの使い方は `context/mac-ui-automation.md`。

1. `browser-login` でIDとパスワードを入力し、サインインのボタンを押す。ボタンは値を入力した直後と送信中に無効になり、無効のときに押しても届かないので、`disabled` が外れてから押す。押した後に無効に変われば送れている（2ファクタ認証の画面が出るまで20秒ほどかかることがある）
2. 2ファクタ認証の画面（確認コードの6つの欄）が出たら `browser-login stop` で停止する。パスワードの欄はもう無いので、停止した後はスナップショットを作るツールも使用できる
3. 許可とコードの画面はOSのプロセス `FollowUpUI` が表示する。窓の番号を取得して読み、「許可する」を押す

   ```sh
   ~/.claude/bin/mac-windows --pid "$(pgrep -x FollowUpUI)"
   B="$HOME/Library/Application Support/Peekaboo/bridge.sock"
   # data.snapshot_id と、ボタンの data.ui_elements[].id を読む
   ~/.local/bin/peekaboo see --window-id <窓の番号> --tree --no-screenshot --json --bridge-socket "$B"
   ~/.local/bin/peekaboo click --on <「許可する」のid> --snapshot <snapshot_id> --window-id <窓の番号> --json --bridge-socket "$B"
   ```

4. 許可すると、コードの画面が別の窓で表示される（`mac-windows` で番号を取得し直して読む）。コードは1桁ずつ空白で区切った文字で出るので、空白を除いた6桁を使う
5. 6つの欄（`maxLength` が無く、aria-labelに「確認コード」を含む）に1桁ずつ入力する。`browser_evaluate` で各欄に値を設定して `input` イベントを送ると受け付けられ、6桁目で送信されて「このブラウザを信頼しますか？」に進む
6. `pgrep -x FollowUpUI` でコードの画面が残っていないかを確認し、残っていれば読み直した新しいsnapshotで「完了」を押す

### CLIのブラウザ認可（gcloudなど）

CLIが localhost に受け口を立ててブラウザで認可させるログイン（`gcloud auth login`・`gcloud auth application-default login` など）も、ユーザーに頼む前に自動化Chromeで行う。受け口が localhost なので、CLIと自動化Chromeが同じマシンにあるときだけ使用できる。

1. CLIをブラウザを開かせずに背景で起動し、出力をファイルに保存する。gcloudは `BROWSER=/usr/bin/true gcloud auth login <アカウント> --launch-browser` にする（`--no-launch-browser` は localhost の受け口を使わず、コードを貼り戻す方式になるため）
2. 出力に出た認可のURLを自分のタブで開く。Googleの再認証は上の `browser-login` で行う（このマシン用のパスキーが無ければ「別の方法を試す」からパスワードへ進む）
3. 同意の画面で許可すると受け口に戻り、CLIが終了する。CLI側で認証が通ったことを確認する（gcloudは `gcloud auth print-access-token`。application-default は `gcloud auth application-default print-access-token`）。出力を保存したファイルは削除し、タブを閉じる

## playwrightとchrome-devtoolsの使い分け

- 操作・状態いじり・テスト生成はplaywright（cookie / localStorage / sessionStorageのCRUD、storage stateの保存、リクエストのモックとオフライン化、ロケータ生成）
- 計測はchrome-devtools（performance traceとCore Web Vitals、Lighthouse、heap snapshotによるリーク調査、CPU・ネットワークのスロットリング）
- navigate / click / snapshot / console / network一覧はどちらでもできる。常用しているサーバ側で済ませる
- playwrightの `browser_run_code_unsafe` は、実行したコードをツールの出力に表示する（`filename` で渡しても表示する）。秘密の値を含むコードは渡さず、Cookieはアプリ側の手順など値が出力に出ない経路で入れる。`filename` はワークスペースの下（allowed roots）しか読まない
- chrome-devtoolsはstdio専用でHTTP transportを持たないため、サーバ1本を複数セッションで共有できない（セッションごとにプロセスが立ち、同一エンドポイントに複数プロセスが接続するとCDPセッションが競合する）。計測が必要になったときだけ使い、常用しない
- 両者は同じ自動化ブラウザを共有する（セットアップスクリプトの既定構成）。ブラウザに `--remote-debugging-port` を開けておき、chrome-devtoolsは `--browserUrl` でそこへ繋ぐ。自動化用のuser-data-dirは既定パス外なので古典的なremote debuggingが使え、承認ダイアログも出ない（承認を要求するのはブラウザ内から有効化する新方式のみ）。引き換えに、そのポートは無認証で開くので、ログイン状態を持つ自動化ブラウザをローカルの任意プロセスが操作できる
