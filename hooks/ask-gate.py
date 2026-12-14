#!/usr/bin/env python3
"""判断の依頼を会話中の選択肢から文書へ案内する。"""
import json
import sys

try:
    event = json.load(sys.stdin)
except ValueError:
    sys.exit(0)

if isinstance(event, dict) and event.get("tool_name") == "AskUserQuestion":
    json.dump({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "taskboard では前提と推奨を doc_publish の questions で問う。"
            "それ以外は必要な判断を返答で簡潔に聞く。"
        ),
    }}, sys.stdout, ensure_ascii=False)
