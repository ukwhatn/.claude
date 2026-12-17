# Mac のアプリの画面操作（peekaboo の MCP）

`mcp__peekaboo__*` のツールで Mac のアプリを操作するときの注意。導入・許可・更新の手順は `context/multi-agent-setup.md` の Peekaboo の節。

## 前提

- ツールは起動時の一覧に出ないので、ToolSearch（`select:mcp__peekaboo__see` など）で読み込んでから呼び出す
- MCP は Peekaboo.app の Bridge 経由でだけ動く。ToolSearch で見つからない・接続に失敗するときは、`claude mcp get peekaboo` の状態と、Peekaboo.app が起動しているか（`pgrep -x Peekaboo`）を確認する
- 操作は background のみで、新しいアプリを起動できない。対象のアプリが起動していなければ、`open -g -a <アプリ名>` で前面に表示せずに起動してから操作する

## 対象の指定

- `window` の `list` で `window_id` を取得し、`see` には `window_id` を渡す
- `see` の `app_target` に英語のアプリ名を渡すと、表示名が日本語のアプリ（「計算機」など）では `inconsistent response evidence: application selector` で拒否される。`refusal_reason` が `runtime_incompatible`、`escalation` が `update_runtime` と返るが、版の不一致ではない。`app_target` を使うなら表示名か `PID:<pid>` を渡す
- OS のプロセスがその場で表示する確認の画面（層が 0 でない窓。Apple Account の許可の画面など）は、`window` の `list` が一覧から省き（層が 0 でない窓を省くと CLI の help にある）、MCP の `see` も対象にできない（`PID:` は `targetNotFound`、`window_id` は `applicationName contradicts`）。`bin/mac-windows --pid <pid>` で窓の番号を取得し、CLI を Bridge で使う: 読むのは `peekaboo see --window-id <番号> --tree --no-screenshot --json --bridge-socket <Bridge>`、押すのは `peekaboo click --on <要素ID> --snapshot <snapshot_id> --window-id <番号> --json --bridge-socket <Bridge>`。Bridge のパスは `~/Library/Application Support/Peekaboo/bridge.sock`

## クリックと確認

- 要素の指定: `see` が返した要素 ID（`elem_N`）を `click` の `on` に渡す。要素 ID と snapshot は MCP サーバーのプロセスの中にだけ保存されるので、MCP を再起動した後は `see` から取り直す
- 座標の指定: `window_id` を指定した `see` の `_meta.coordinate_context.reference_id` を `coordinate_reference` に、スクリーンショット上の座標を `coords` に渡し、`coordinate_space` を `image_pixels` にする
- background のクリックは、操作が届いても `isError: true`・`state: dispatched_unverified` を返す。失敗と判断して再試行すると 2 回押すことになるので、再試行の前に `see` で状態が変わったかを確認する
- `dialog` の `click` は、ダイアログとして扱われない窓では `No dialog matched the selected target` で失敗する。そのときは `see` の要素 ID を `click` の `on` に、同じ `see` の snapshot と合わせて渡す（前の snapshot の ID は画面が替わると通らない）
- CLI の `--no-auto-focus` は前面の操作（`--foreground`）でしか受け付けず、付けると `VALIDATION_ERROR` で押せない。背景の操作はもともと前面に表示しないので付けない
- 前面のアプリを確認するときは `lsappinfo front` を使う。`osascript` で System Events に問い合わせると、自動化の許可のダイアログが利用者の画面に表示され、作業を遮る
