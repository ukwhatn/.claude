#!/usr/bin/env python3
"""UserPromptSubmit / PostToolUse / Stop hook: settings.json の language を再提示し、英語で書いた応答を書き直させる。

Claude Code は言語指定をセッション開始時と compaction 直後にしか差し込まない。応答の英語は直前の自分の
英語の文に合わせて広がるので、書いた英語をツールの実行ごとに見つけて書き直させる（一般的な注意を
定期的に出すだけでは、英語の率が変わらなかった）。

- UserPromptSubmit: 言語の指定を毎回出す
- PostToolUse: 会話の記録のうち、まだ調べていない応答の文に英語の段落があれば、引用して書き直しを指示する
- Stop: 同じく調べ、英語の段落があれば 1 回だけ差し戻す。差し戻しがこの会話で 2 回目以降なら、
  /session-restart で新しい会話へ移る提案も求める（書き直させても英語に戻る会話があるため）。
  差し戻した後の Stop（stop_hook_active）では差し戻さない

ツールの直前の文は、ツールの実行後もまだ記録に書かれていないことがある。調べた位置を会話ごとに残し、
遅れて書かれた文は次のツールの実行後か Stop で調べる。英語の段落は、英字が日本語の字の RATIO 倍を超え、
MIN_LATIN 字以上ある段落（コードの塊・行内のコード・URL・パス・HTML コメントは数えない）。
language が日本語でない設定と subagent（agent_id がある）では、記録を調べない。
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from typing import BinaryIO, Iterator

MIN_LATIN = 40
RATIO = 3
# 初めて調べる会話で、最後の人の発言を探す範囲（記録の末尾からのバイト数）
PROMPT_SEARCH_BYTES = 4 * 1024 * 1024
# Stop の last_assistant_message のうち、まだ記録に無かったものを覚えておく数。後から記録に書かれたときに二重に数えないため
SEEN_LIMIT = 20

FENCE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M)
STRIP = [
    re.compile(r"`[^`\n]*`"),
    re.compile(r"<!--.*?-->", re.S),
    re.compile(r"https?://\S+"),
    re.compile(r"\]\([^)]*\)"),
    re.compile(r"(?:~|\.{0,2})/[\w./@+-]+"),
]
LATIN = re.compile(r"[A-Za-z]")
JAPANESE = re.compile(r"[぀-ヿ㐀-鿿ｦ-ﾟ]")


def is_japanese(language: str | None) -> bool:
    return bool(language) and (language.lower().startswith("ja") or "日本" in language)


def english_paragraphs(text: str) -> list[str]:
    """英字が日本語の字の RATIO 倍を超え、MIN_LATIN 字以上ある段落（コード・URL・パスを除いて数える）"""
    text = FENCE.sub("", text)
    for pattern in STRIP:
        text = pattern.sub(" ", text)
    found = []
    for paragraph in re.split(r"\n\s*\n", text):
        latin = len(LATIN.findall(paragraph))
        if latin >= MIN_LATIN and latin > RATIO * len(JAPANESE.findall(paragraph)):
            found.append(paragraph.strip())
    return found


def load_language() -> str | None:
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as f:
            return json.load(f).get("language")
    except (OSError, ValueError):
        return None


def state_path(session_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id) or "unknown"
    directory = os.path.join(tempfile.gettempdir(), "claude-language-reminder")
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, safe + ".json")


@contextmanager
def session_state(session_id: str) -> Iterator[dict]:
    """会話ごとの状態（調べた位置・記録の外で調べた文・差し戻しの回数）。

    並列に走る PostToolUse が同じ段落を重ねて指摘しないよう、読んでから書くまでロックする。
    """
    path = state_path(session_id)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        yield state
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(temporary, path)


def is_prompt(entry: dict) -> bool:
    """人の発言の行（ツールの結果だけの行と、Skill の本文のような isMeta の行を除く）"""
    content = (entry.get("message") or {}).get("content")
    return entry.get("type") == "user" and not entry.get("isMeta") and (
        isinstance(content, str)
        or (isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in content))
    )


def last_prompt_end(f: BinaryIO, size: int) -> int:
    """最後の人の発言の行の末尾の位置。初めて調べる会話は、前のターンまでを調べ直さずにこのターンから調べる"""
    start = max(0, size - PROMPT_SEARCH_BYTES)
    f.seek(start)
    if start:
        start += len(f.readline())
    position = end = start
    for line in f:
        position += len(line)
        if b'"type":"user"' not in line:
            continue
        try:
            if is_prompt(json.loads(line)):
                end = position
        except ValueError:
            continue
    return end


def unread_texts(transcript_path: str, state: dict) -> list[str]:
    """記録のうち、前回調べた位置より後に書かれた応答の文。位置は書き終わった行の末尾まで進める"""
    with open(transcript_path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        offset = state.get("offset")
        if not isinstance(offset, int) or offset > size:
            offset = last_prompt_end(f, size)
        f.seek(offset)
        written = f.read()
    complete = written[: written.rfind(b"\n") + 1]
    state["offset"] = offset + len(complete)
    texts: list[str] = []
    for line in complete.splitlines():
        if b'"type":"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") == "assistant" and isinstance(content, list):
            texts += [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return texts


def digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def unchecked_english(payload: dict, state: dict, last_message: str = "") -> list[str]:
    """まだ調べていない応答の文にある英語の段落。last_message は、記録にまだ無ければ記録の外から調べる"""
    seen: list[str] = [d for d in state.get("seen") or [] if isinstance(d, str)]
    texts = [text for text in unread_texts(payload["transcript_path"], state) if digest(text) not in seen]
    if last_message and last_message not in texts and digest(last_message) not in seen:
        texts.append(last_message)
        seen.append(digest(last_message))
    state["seen"] = seen[-SEEN_LIMIT:]
    return [paragraph for text in texts for paragraph in english_paragraphs(text)]


def quote(found: list[str]) -> str:
    head = found[0][:80].replace("\n", " ")
    return f"英語で書いた段落が {len(found)} 個ある（「{head}…」）"


def after_tool(payload: dict, state: dict) -> None:
    found = unchecked_english(payload, state)
    if not found:
        return
    context = (
        f"直前の応答に{quote(found)}。応答・報告は日本語で書く決まりなので、"
        "次に書く文でその段落の内容を日本語で書き直し、以降も日本語で書く（コード・識別子・引用は原文のまま）。"
    )
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}},
        sys.stdout,
        ensure_ascii=False,
    )


def stop_gate(payload: dict, state: dict) -> None:
    # 差し戻した後の Stop でも、書き直しの前の文を後から指摘しないように位置は進める
    found = unchecked_english(payload, state, payload.get("last_assistant_message") or "")
    if payload.get("stop_hook_active") or not found:
        return
    blocks = int(state.get("blocks") or 0) + 1
    state["blocks"] = blocks
    reason = (
        f"このターンの返答に{quote(found)}。"
        "応答・報告は日本語で書く決まりなので、英語で書いた部分の内容を日本語で書き直して、もう一度返答する"
        "（コード・識別子・引用は原文のまま）。"
    )
    if blocks >= 2:
        reason += (
            f"この会話の言語の差し戻しは {blocks} 回目なので、書き直した返答の先頭で、"
            "`/session-restart` で新しい会話へ移ることを提案する（対象の会話かは同スキルの手順 1 で判定する）。"
        )
    json.dump({"decision": "block", "reason": reason}, sys.stdout, ensure_ascii=False)


def remind(language: str | None) -> None:
    if not language:
        return
    context = (
        f"応答・報告・質問は{language}で書く。ツールを何度も実行した後のターン末の報告も同じ。"
        "英語のツール結果・要約・通知が続いていても言語を切り替えない（コード・識別子・引用は原文のまま）。"
    )
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}},
        sys.stdout,
        ensure_ascii=False,
    )


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        payload = {}
    event = payload.get("hook_event_name") or "UserPromptSubmit"
    language = load_language()
    if event == "UserPromptSubmit":
        remind(language)
        return
    session_id = str(payload.get("session_id") or "")
    if payload.get("agent_id") or not session_id or not payload.get("transcript_path") or not is_japanese(language):
        return
    check = {"PostToolUse": after_tool, "Stop": stop_gate}.get(event)
    if check is None:
        return
    try:
        with session_state(session_id) as state:
            check(payload, state)
    except OSError:
        return


if __name__ == "__main__":
    main()
