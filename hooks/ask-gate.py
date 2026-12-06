#!/usr/bin/env python3
"""人に手作業を頼む前と、人に問いを出す前に、会話ごとに1回だけ差し戻す。

AGENTS.md「進め方の既定」（手作業を頼む前に自分でできる手段を探す）と「確認が必要なもの」
（人に問うのは確認必須カテゴリと外に出る作用だけ）の強制側。散文の規則だけでは、自分でできる作業を
頼む依頼と、答えで次の行動が変わらない問いが出続けたため。

- taskboard の work_add・work_update で blocker_kind が manual: 手作業の依頼
- taskboard の ask_user と、questions を付けた doc_publish: 人への問い

種類ごとに会話で1回目だけ deny し、2回目は通す（確認したうえで出し直す呼び出しを止めないため）。
subagent の中（agent_id がある）、permission_mode が dontAsk の会話、入力が読めないときは止めない。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile

REASONS = {
    "manual": (
        "人に手作業を頼む前に、自分で行える手段で済ませられないかを確認する。"
        "PJ と親ディレクトリの .env 類、このマシンの CLAUDE.local.md、使える CLI・MCP、自動化用のブラウザを見る。"
        "人にしかできない操作（ログイン・承認・物理的な作業）なら、同じ呼び出しをもう一度行う"
        "（この確認は会話ごとに1回だけ）。"
    ),
    "question": (
        "人に問う前に、問いごとに次の2つを確認する。答えによって自分の次の行動が変わるか。"
        "AGENTS.md「確認が必要なもの」の節（緩和しない安全項目と計画の承認を含む）に当たるか、ユーザーしか持たない事実が必要か。"
        "どちらかに当たらない問いは、中長期の最適で自分で判断し、判断したことを報告に1行書く。"
        "残った問いだけで、同じ呼び出しをもう一度行う（この確認は会話ごとに1回だけ）。"
    ),
}


BUILTIN_ASK = (
    "AskUserQuestion は使わない。人への問いは文書を経由する（context/decision-docs.md）。"
    "taskboard に結ばれた会話は、前提（背景・判断材料・trade-off・推奨）を書いた文書を doc_publish で載せ、"
    "questions と本文の印 <!-- ask: q1 --> で問う。計画書・設計書のように判断の材料が載っている文書があれば、その文書に付ける。"
    "lead・常設のタスクのように問いが続けて出る会話は、質問専用の文書 questions.md を使い回し、"
    "問うたびに未回答の問いも全部入れて同じ名前で publish し直す（同じ文書に新しく質問を載せると、前の未回答の質問は取り下げられるため）。"
    "taskboard に結ばれていない会話は、メモリディレクトリに判断の文書を書き、返答にそのパスと決めてほしいことを書く。"
)


def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))


def kind_of(tool: str, args: dict) -> str | None:
    name = tool.rsplit("__", 1)[-1]
    if name in ("work_add", "work_update") and args.get("blocker_kind") == "manual":
        return "manual"
    if name == "ask_user" or (name == "doc_publish" and args.get("questions")):
        return "question"
    return None


def marker_path(session_id: str, kind: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id) or "unknown"
    directory = os.path.join(tempfile.gettempdir(), "claude-ask-gate")
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, f"{safe}-{kind}")


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return
    tool = data.get("tool_name") or ""
    if tool == "AskUserQuestion":
        deny(BUILTIN_ASK)
        return
    if data.get("agent_id") or data.get("permission_mode") == "dontAsk":
        return
    args = data.get("tool_input") or {}
    if not tool.startswith("mcp__taskboard__") or not isinstance(args, dict):
        return
    kind = kind_of(tool, args)
    session_id = data.get("session_id") or ""
    if kind is None or not session_id:
        return
    path = marker_path(session_id, kind)
    if os.path.exists(path):
        return
    with open(path, "w", encoding="utf-8"):
        pass
    deny(REASONS[kind])


if __name__ == "__main__":
    main()
