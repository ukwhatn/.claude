#!/usr/bin/env python3
"""PostToolUse / UserPromptSubmit hook: 会話の消費を数え、閾値を越えたら context に知らせる。

AGENTS.md「応答の回数と、応答のたびに読み直す context を増やさない」の計測側。会話は自分の消費を知らないまま続くため、
- cache_read の累計が READ_STEP を越えるたびに、累計・応答の回数・平均の context を知らせる
- 要約の後の最初の応答の context が、会話の最初の応答より RESTART_EXCESS 以上大きければ、新しい会話へ移る提案を促す

拒否はしない。subagent の中（agent_id がある）と、入力・記録が読めないときは何もしない。
集計の規則（同じ message.id の行は 1 応答、isSidechain と <synthetic> の行は数えない）は bin/token-usage.py と同じ。
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from typing import Iterator

READ_STEP = 100_000_000
RESTART_EXCESS = 50_000


def state_path(session_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id) or "unknown"
    directory = os.path.join(tempfile.gettempdir(), "claude-usage-meter")
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, safe + ".json")


@contextmanager
def session_state(session_id: str) -> Iterator[dict]:
    """並列に走る PostToolUse が同じ行を二重に数えないよう、読んでから書くまでロックする"""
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


def response_usage(line: bytes) -> tuple[str, int, int] | None:
    """応答の行なら (message.id, cache_read, context)。context は input・cache_read・cache_creation の合計"""
    if b'"assistant"' not in line or b'"usage"' not in line:
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    message = entry.get("message") or {}
    usage = message.get("usage")
    if entry.get("type") != "assistant" or entry.get("isSidechain") or message.get("model") == "<synthetic>" or not usage:
        return None
    read = usage.get("cache_read_input_tokens") or 0
    context = read + (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
    return str(message.get("id")), read, context


def is_compact_boundary(line: bytes) -> bool:
    if b'"compact_boundary"' not in line:
        return False
    try:
        entry = json.loads(line)
    except ValueError:
        return False
    return entry.get("type") == "system" and entry.get("subtype") == "compact_boundary"


def advance(transcript_path: str, state: dict) -> int | None:
    """前回の位置から書き終わった行までを数えて state を進める。要約の後の最初の応答の context を返す。
    初めて数える会話は過去の要約を今のことのように知らせないよう、None を返す"""
    after_compact: int | None = None
    with open(transcript_path, "rb") as f:
        offset = state.get("offset")
        first_scan = not isinstance(offset, int) or offset > f.seek(0, os.SEEK_END)
        if first_scan:
            state.clear()
            offset = 0
        f.seek(offset)
        for line in f:
            if not line.endswith(b"\n"):
                break
            offset += len(line)
            if is_compact_boundary(line):
                state["compacted"] = True
                continue
            found = response_usage(line)
            if found is None:
                continue
            message_id, read, context = found
            if message_id == state.get("last_id"):
                state["read"] = state.get("read", 0) + read - state.get("last_read", 0)
                state["last_read"] = read
                continue
            state["responses"] = state.get("responses", 0) + 1
            state["read"] = state.get("read", 0) + read
            state["context"] = state.get("context", 0) + context
            state["last_id"], state["last_read"] = message_id, read
            if context:
                state.setdefault("first_context", context)
            if state.pop("compacted", False):
                after_compact = context
    state["offset"] = offset
    return None if first_scan else after_compact


def notices(state: dict, after_compact: int | None) -> list[str]:
    found = []
    step = state.get("read", 0) // READ_STEP
    if step > state.get("step", 0):
        state["step"] = step
        average = state["context"] // max(state["responses"], 1)
        found.append(
            f"この会話の cache_read の累計が {step * READ_STEP // 1_000_000}M トークンを越えた"
            f"（応答 {state['responses']} 回、応答 1 回あたりの context の平均 {average // 1000}k）。"
            "委譲先の会話なら lead への次の報告に、利用者と話している会話なら次の報告に、1 行で記載する。"
        )
    first = state.get("first_context")
    if after_compact is not None and first is not None and after_compact - first >= RESTART_EXCESS:
        found.append(
            f"要約の後の context が {after_compact // 1000}k ある（この会話の最初の応答は {first // 1000}k）。"
            "新しい会話に移ると、以降の応答 1 回ごとにこの差を読まずに済む。作業の区切りで、"
            "`/session-restart` で新しい会話へ移ることを、委譲先の会話なら lead に、それ以外は利用者に提案する。"
        )
    return found


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    session_id = payload.get("session_id") or ""
    transcript_path = payload.get("transcript_path") or ""
    event = payload.get("hook_event_name") or ""
    if payload.get("agent_id") or not session_id or not os.path.isfile(transcript_path):
        return
    try:
        with session_state(session_id) as state:
            found = notices(state, advance(transcript_path, state))
    except OSError:
        return
    if found and event in ("PostToolUse", "UserPromptSubmit"):
        json.dump(
            {"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n".join(found)}},
            sys.stdout,
            ensure_ascii=False,
        )


if __name__ == "__main__":
    main()
