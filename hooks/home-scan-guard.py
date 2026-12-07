#!/usr/bin/env python3
"""PreToolUse hook: ホーム・/・~/Library などを起点にした再帰の走査を拒否する。

macOS は、デスクトップ・書類・ダウンロード・写真・ミュージック・ネットワークのボリューム・ほかのアプリのデータに
プロセスが入るたびに許可の確認を表示する。起点を探すもののあるディレクトリにすれば保護されたフォルダに入らない。
判定できないコマンド（クォートの不整合など）は通す（安全の境界ではなく、確認の画面を防ぐためのもの）。
"""
import json
import os
import re
import shlex
import sys

HOME = os.path.expanduser("~").rstrip("/")

# 起点ごとの find の -maxdepth の上限（これより深いと保護されたフォルダの中を読む）
ROOTS = {
    "/": 3,
    "/Users": 2,
    "/Volumes": 1,
    HOME: 1,
    f"{HOME}/Library": 1,
    f"{HOME}/Library/Application Support": 1,
    f"{HOME}/Library/Containers": 1,
    f"{HOME}/Library/Group Containers": 1,
}

SEPARATORS = set(";&|()\n")
PREFIXES = {"sudo", "command", "nice", "time", "nohup", "exec"}
VALUE_OPTIONS = {
    "-e", "-f", "-m", "-A", "-B", "-C", "-g", "--glob", "-t", "--type", "-T", "--type-not",
    "--include", "--exclude", "--exclude-dir", "-d", "--max-depth", "-L", "-I", "-E", "--extension",
}


def normalize(token: str, cwd: str) -> str:
    if token == "~" or token.startswith("~/"):
        path = HOME + token[1:]
    else:
        path = re.sub(r"^\$\{?HOME\}?", HOME, token)
    path = os.path.normpath(os.path.join(cwd, path))
    return path if path == "/" else path.rstrip("/")


def positional(args: list[str]) -> list[str]:
    result, skip = [], False
    for token in args:
        if skip:
            skip = False
        elif token.startswith("-"):
            skip = token in VALUE_OPTIONS
        else:
            result.append(token)
    return result


def find_targets(args: list[str]) -> tuple[list[str], int | None]:
    rest = [t for t in args if t not in ("-H", "-L", "-P", "-E", "-X", "-s", "-x")]
    paths = []
    for token in rest:
        if token.startswith("-") or token in ("(", "!"):
            break
        paths.append(token)
    depth = None
    if "-maxdepth" in args:
        index = args.index("-maxdepth")
        if index + 1 < len(args) and args[index + 1].isdigit():
            depth = int(args[index + 1])
    return paths or ["."], depth


def scan_targets(name: str, args: list[str]) -> list[str] | None:
    """再帰で走査するコマンドなら走査の起点を返す。走査しないなら None"""
    rest = positional(args)
    pattern_given_by_option = any(t in ("-e", "-f") for t in args)
    if name in ("grep", "egrep", "fgrep"):
        if not any(t in ("--recursive", "--dereference-recursive") or re.match(r"^-[A-Za-z]*[rR]", t) for t in args):
            return None
        return (rest if pattern_given_by_option else rest[1:]) or ["."]
    if name in ("rg", "ag"):
        return (rest if pattern_given_by_option or "--files" in args else rest[1:]) or ["."]
    if name == "fd":
        return rest[1:] or ["."]
    if name in ("du", "tree"):
        return rest or ["."]
    if name == "ls" and any(t == "--recursive" or re.match(r"^-[A-Za-z]*R", t) for t in args):
        return rest or ["."]
    return None


def check_segment(words: list[str], cwd: str) -> tuple[str | None, str]:
    """(拒否するときはそのコマンドの要約, 次の区切りでの作業ディレクトリ)"""
    while words and (words[0] in PREFIXES or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words = words[1:]
    if not words:
        return None, cwd
    name, args = os.path.basename(words[0]), words[1:]
    if name == "cd":
        target = positional(args)
        return None, normalize(target[0], cwd) if target else HOME
    if name == "find":
        paths, depth = find_targets(args)
        for token in paths:
            path = normalize(token, cwd)
            if path in ROOTS and (depth is None or depth > ROOTS[path]):
                return f"find {token}", cwd
        return None, cwd
    for token in scan_targets(name, args) or []:
        if normalize(token, cwd) in ROOTS:
            return f"{name} {token}", cwd
    return None, cwd


def blocked(command: str, cwd: str) -> str | None:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="".join(SEPARATORS))
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return None
    words: list[str] = []
    for token in tokens + [";"]:
        if set(token) <= SEPARATORS:
            reason, cwd = check_segment(words, cwd)
            if reason:
                return reason
            words = []
        else:
            words.append(token)
    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if data.get("tool_name") != "Bash":
        return 0
    command = (data.get("tool_input") or {}).get("command") or ""
    found = blocked(command, data.get("cwd") or os.getcwd())
    if not found:
        return 0
    reason = (
        f"`{found}` はホーム・/・~/Library などを起点にした再帰の走査になる。"
        "デスクトップ・書類・ダウンロード・写真・ミュージック・ほかのアプリのデータに入り、macOS の許可の確認が出るため拒否した。"
        "起点を PJ のルート・メモリディレクトリ・アプリの support ディレクトリなど、探すもののあるディレクトリにして実行し直す"
        "（起点の直下の名前だけを見るなら find の -maxdepth 1 で十分である）。"
    )
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
