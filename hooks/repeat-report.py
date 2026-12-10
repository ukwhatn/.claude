#!/usr/bin/env python3
"""UserPromptSubmit hook: ユーザーが同じ不具合を再報告した発言に、理想の振る舞いの時系列から組み立て直す手順を指す注意を追加する。

同じ箇所で修正を重ねている会話は、自分が詰まっていることに気づかないまま次の修正案を提示する。
詰まりの合図はモデルの自己判定でなくユーザーの再報告の語で取る。誤検出しても注意が 1 回入るだけで、
作業は中断しない。貼り付け（<pasted_content>）・コードの塊・引用（> の行）の中の語は数えない。
subagent（agent_id がある）では出力しない。
"""
from __future__ import annotations

import json
import re
import sys

# ユーザーの文の先頭からこの字数だけを見る（長い依頼文の途中の語で誤検出しないため）
SCAN_CHARS = 600

STRIP = [
    re.compile(r"<pasted_content\b.*?</pasted_content>", re.S),
    re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M),
    re.compile(r"^>.*$", re.M),
]
REPORT = re.compile(
    r"(直|治)って(い)?ない|(直|治)ってなく|(直|治)らない"
    r"|解決して(い)?ない|変わって(い)?ない|改善して(い)?ない"
    r"|まだ(.{0,12}?)(出る|出て|起きる|起きて|残って|おかしい|ダメ|だめ|再現)"
    r"|また同じ|同じ(エラー|問題|不具合|症状|ところ|箇所)|相変わらず|再発"
)


def user_text(prompt: str) -> str:
    for pattern in STRIP:
        prompt = pattern.sub(" ", prompt)
    return prompt[:SCAN_CHARS]


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    if payload.get("agent_id"):
        return
    match = REPORT.search(user_text(str(payload.get("prompt") or "")))
    if not match:
        return
    context = (
        f"ユーザーの発言に再報告の語（「{match.group(0)}」）がある。同じ不具合の再報告なら、次の修正案を提示する前に "
        "`/systematic-debugging` を発動し、「振る舞いの不具合」の手順（理想の振る舞いの時系列 → 今との差分 → "
        "差分を生む実装箇所 → 原因 → 方針で差分がどう解消されるか → 実装と時系列での確認）で組み立て直す。"
        "同じ不具合の再報告でなければ、この注意は無視する。"
    )
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}},
        sys.stdout,
        ensure_ascii=False,
    )


if __name__ == "__main__":
    main()
