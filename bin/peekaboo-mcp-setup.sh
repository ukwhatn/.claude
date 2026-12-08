#!/bin/bash
# Peekaboo（Mac の画面を操作する MCP）をこの Mac に導入し、Claude Code の user スコープに登録する。
# 冪等: 同じ版が入っていれば取得を飛ばす。MCP の登録は毎回作り直す。
#
# やること:
#   1. GitHub release の CLI とアプリを取得し、SHA-256 と署名の TeamID を検証する
#   2. CLI を ~/.local/lib/peekaboo/<版>/ に置き、~/.local/bin/peekaboo からリンクする
#   3. アプリを /Applications/Peekaboo.app に置く
#   4. MCP を user スコープに登録する（Peekaboo.app の Bridge 経由・ツールの許可リスト）
#
# やらないこと: Peekaboo.app への許可（画面収録・アクセシビリティ・Event Synthesizing）の付与と
# 「Launch at login」の有効化。人の操作なので context/multi-agent-setup.md の手順で頼む
set -eu

# 版を上げるときは、新しい版のソースを確認してから、版と release の checksums.txt の値を差し替える。
# CLI とアプリは同じ版にする（CLI がアプリより新しいと Bridge が操作を拒否する）
VERSION="4.9.10"
CLI_ASSET="peekaboo-macos-arm64.tar.gz"
CLI_SHA256="ebd37b07edc9c6f7f526086ec762ce9f50efd508db713e1c0bf2b36f69714037"
APP_ASSET="Peekaboo-${VERSION}.app.zip"
APP_SHA256="b64078157022720b31d20437a00f699a8082e8932cae65f1b75a2ae06f246f6c"
TEAM_ID="FWJYW4S8P8"
RELEASE_URL="https://github.com/openclaw/Peekaboo/releases/download/v${VERSION}"

# 全 27 ツールから analyze・agent（AI へ送信）、browser（npx を起動）、capture（録画を残す）、
# clipboard（クリップボードを読む）を除く。拒否リストにしないのは、版を上げて増えたツールを公開しないため
ALLOW_TOOLS="image,permissions,sleep,see,inspect_ui,verify_state,click,type,set_value,select_text,action,scroll,press,drag,move,app,window,menu,paste,dock,dialog,space"

CLI_DIR="$HOME/.local/lib/peekaboo/$VERSION"
CLI_LINK="$HOME/.local/bin/peekaboo"
APP_PATH="/Applications/Peekaboo.app"
BRIDGE_SOCKET="$HOME/Library/Application Support/Peekaboo/bridge.sock"

log() { echo "[peekaboo-setup] $*"; }
die() { echo "[peekaboo-setup] ERROR: $*" >&2; exit 1; }

[ "$(uname -m)" = "arm64" ] || die "Apple Silicon の Mac だけを対象にしている（CLI の資産が arm64 のため）"
command -v claude >/dev/null || die "claude が見つからない"

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/peekaboo-setup.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

fetch_verified() {
  local asset="$1" expected="$2" dest="$3" actual
  curl -fsSL -o "$dest" "$RELEASE_URL/$asset" || die "$asset を取得できない"
  actual="$(shasum -a 256 "$dest" | cut -d' ' -f1)"
  [ "$actual" = "$expected" ] || die "$asset の SHA-256 が一致しない（期待 $expected、実際 $actual）"
}

signed_by_team() {
  codesign --verify --strict --deep "$1" 2>/dev/null &&
    [ "$(codesign -dv "$1" 2>&1 | sed -n 's/^TeamIdentifier=//p')" = "$TEAM_ID" ]
}

verify_signature() {
  signed_by_team "$1" || die "$1 の署名を検証できないか、TeamID が $TEAM_ID でない"
}

app_version() {
  /usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$1/Contents/Info.plist" 2>/dev/null || true
}

# --- 1. CLI -------------------------------------------------------------
if [ -x "$CLI_DIR/peekaboo" ] && signed_by_team "$CLI_DIR/peekaboo"; then
  log "CLI $VERSION は導入済み: $CLI_DIR"
else
  fetch_verified "$CLI_ASSET" "$CLI_SHA256" "$WORK_DIR/cli.tar.gz"
  mkdir -p "$WORK_DIR/cli"
  tar -xzf "$WORK_DIR/cli.tar.gz" -C "$WORK_DIR/cli"
  verify_signature "$WORK_DIR/cli/peekaboo-macos-arm64/peekaboo"
  mkdir -p "$(dirname "$CLI_DIR")"
  rm -rf "$CLI_DIR"
  mv "$WORK_DIR/cli/peekaboo-macos-arm64" "$CLI_DIR"
  log "CLI $VERSION を置いた: $CLI_DIR"
fi
if [ -e "$CLI_LINK" ] && [ ! -L "$CLI_LINK" ]; then
  die "$CLI_LINK がシンボリックリンクでない。別の方法で入れた peekaboo を外してから再実行すること"
fi
mkdir -p "$(dirname "$CLI_LINK")"
ln -sfn "$CLI_DIR/peekaboo" "$CLI_LINK"

# --- 2. アプリ ----------------------------------------------------------
installed="$( [ -d "$APP_PATH" ] && app_version "$APP_PATH" || true )"
if [ "$installed" = "$VERSION" ]; then
  verify_signature "$APP_PATH"
  log "Peekaboo.app $VERSION は導入済み"
else
  if pgrep -f "$APP_PATH/Contents/MacOS/" >/dev/null; then
    die "Peekaboo.app（${installed:-版不明}）が起動している。終了してから再実行すること"
  fi
  fetch_verified "$APP_ASSET" "$APP_SHA256" "$WORK_DIR/app.zip"
  mkdir -p "$WORK_DIR/app"
  ditto -x -k "$WORK_DIR/app.zip" "$WORK_DIR/app"
  verify_signature "$WORK_DIR/app/Peekaboo.app"
  spctl --assess --type execute "$WORK_DIR/app/Peekaboo.app" || die "Peekaboo.app が公証を通っていない"
  [ "$(app_version "$WORK_DIR/app/Peekaboo.app")" = "$VERSION" ] || die "取得したアプリの版が $VERSION でない"
  rm -rf "$APP_PATH"
  mv "$WORK_DIR/app/Peekaboo.app" "$APP_PATH"
  log "Peekaboo.app $VERSION を置いた（前の版: ${installed:-なし}）"
fi

# --- 3. MCP の登録 ------------------------------------------------------
# --bridge-socket で Peekaboo.app に固定する。付けないと許可の付与先が MCP を起動したターミナルや
# taskboard の daemon になり、その子プロセス全部に画面収録とアクセシビリティが及ぶ
claude mcp remove peekaboo --scope user >/dev/null 2>&1 || true
claude mcp add peekaboo --scope user -e "PEEKABOO_ALLOW_TOOLS=$ALLOW_TOOLS" -- \
  "$CLI_LINK" mcp serve --bridge-socket "$BRIDGE_SOCKET"
log "MCP を登録した（user スコープ、名前 peekaboo）"
log "次の手順: Peekaboo.app を起動して許可を付与し、Launch at login を有効にする（context/multi-agent-setup.md）"
