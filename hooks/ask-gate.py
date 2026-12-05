#!/usr/bin/env python3
"""人に手作業を頼む前と、人に問いを出す前に、会話ごとに1回だけ差し戻す。

AGENTS.md「進め方の既定」（手作業を頼む前に自分でできる手段を探す）と「確認が必要なもの」
（人に問うのは確認必須カテゴリと外に出る作用だけ）の強制側。散文の規則だけでは、自分でできる作業を
頼む依頼と、答えで次の行動が変わらない問いが出続けたため。

- taskboard の work_add・work_update で blocker_kind が manual: 手作業の依頼
- taskboard の ask_user と、questions を付けた doc_publish: 人への問い

種類ごとに会話で1回目だけ deny し、2回目は通す（確認したうえで出し直す呼び出しを止めないため）。
subagent の中（agent_id がある）、permission_mode が dontAsk の会話、入力が読めないときは止めない。

lead が預かる案件では、lead の会話だけがユーザーに問う（skills/lead/SKILL.md「ユーザーに判断を頼む」）。
~/.claude/local/lead-tasks.json の lead_tasks に挙げたタスクと同じ案件の、ほかのタスクの会話は
すべて委譲先として扱い、ユーザーへの直接の問い・文案の承認・手作業の依頼を毎回 deny する
（委譲先の会話の問いはユーザーの目に入らず、届いても lead の会話に集約されないため）。
daemon に繋がらない・taskboard の会話でないときは、委譲先の判定をしない。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import urllib.request

LEAD_TASKS_FILE = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "local", "lead-tasks.json")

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
DELEGATE_REASON = (
    "この会話は lead（タスク #{lead}）が預かる委譲先なので、ユーザーに直接問わない。"
    "ユーザーは lead の会話しか見ない。判断・送る文面・手作業の依頼は、推奨と根拠を添えて"
    "ターンの最後の返事で lead に送る。推奨がはっきりした設計の選択は、問わずに推奨どおり進めて報告に1行書く。"
    "成果物を doc_publish で載せるのは記録としてだけにし、questions と drafts を付けない。"
)


def kind_of(tool: str, args: dict) -> str | None:
    name = tool.rsplit("__", 1)[-1]
    if name in ("work_add", "work_update") and args.get("blocker_kind") == "manual":
        return "manual"
    if name == "ask_user" or (name == "doc_publish" and args.get("questions")):
        return "question"
    return None


def asks_user_directly(tool: str, args: dict) -> bool:
    """ユーザーの受信箱か会話の画面に、ユーザーの応答を待つ項目を出す呼び出し。"""
    if tool == "AskUserQuestion":
        return True
    name = tool.rsplit("__", 1)[-1] if tool.startswith("mcp__taskboard__") else ""
    if name in ("ask_user", "review_request"):
        return True
    if name == "doc_publish":
        return bool(args.get("questions") or args.get("drafts"))
    return kind_of(tool, args) == "manual"


def daemon_get(path: str) -> dict:
    support = os.environ.get("TASKBOARD_SUPPORT_DIR") or os.path.expanduser("~/Library/Application Support/taskboard")
    with open(os.path.join(support, "token"), encoding="utf-8") as f:
        token = f.read().strip()
    port = os.environ.get("TASKBOARD_DAEMON_PORT") or "5780"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.load(response)


def holding_lead(conversation_id: str) -> int | None:
    """この会話を委譲先として預かる lead のタスク番号。委譲先でなければ None。"""
    try:
        with open(LEAD_TASKS_FILE, encoding="utf-8") as f:
            lead_tasks = {int(n) for n in json.load(f).get("lead_tasks", [])}
    except (OSError, ValueError, TypeError):
        return None
    if not lead_tasks:
        return None
    state = daemon_get("/v1/state")
    conversation = next((c for c in state.get("conversations", []) if c.get("id") == conversation_id), None)
    task_number = (conversation or {}).get("taskNumber")
    if task_number is None or task_number in lead_tasks:
        return None
    board_of = {t.get("number"): t.get("boardID") for t in state.get("tasks", [])}
    board = board_of.get(task_number)
    return next((lead for lead in sorted(lead_tasks) if board and board_of.get(lead) == board), None)


def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))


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
    if data.get("agent_id") or data.get("permission_mode") == "dontAsk":
        return
    tool = data.get("tool_name") or ""
    args = data.get("tool_input") or {}
    if not isinstance(args, dict):
        return
    conversation_id = os.environ.get("TASKBOARD_CONVERSATION_ID")
    if conversation_id and asks_user_directly(tool, args):
        try:
            lead = holding_lead(conversation_id)
        except (OSError, ValueError, KeyError):
            lead = None
        if lead is not None:
            deny(DELEGATE_REASON.format(lead=lead))
            return
    if not tool.startswith("mcp__taskboard__"):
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
