#!/usr/bin/env python3
"""taskboard に載せる markdown の文書の形（最初の画面と図）を、doc_publish の前に数える。

context/decision-docs.md「最初の画面と図」の強制側。文字だけが同じ厚みで続く文書は、読み手が
どこを読めば判断できるかを探すことになるため、次に当たる文書を1回だけ deny して理由を返す。
同じ本文の2回目は通す（図にできる関係が無い文書もあるため）。

- 質問（questions）を付けたのに、冒頭から LEAD_LINES 行の中に表（「決めること」）が無い・本文に印が無い・2 つ以上の印が材料を挟まずに続けて並ぶ（印はそれぞれの問いの節の末尾に置く）
- 本文が VISUAL_LINES 行を超えるのに、mermaid・表・画像が1つも無い
- 本文が FOLD_LINES 行を超えるのに、<details> の折りたたみが無い

HTML の文書、送る文面（drafts）か修正の提示（changes）だけの文書、subagent の中（agent_id がある）は数えない。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile

LEAD_LINES = 25
VISUAL_LINES = 30
FOLD_LINES = 80
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
IMAGE = re.compile(r"!\[[^\]]*\]\(|<img\b", re.I)
ASK = re.compile(r"<!--\s*ask:")
FENCE = re.compile(r"^\s*(```|~~~)\s*([\w-]*)")


def body_of(tool_input: dict, cwd: str) -> str | None:
    if tool_input.get("format") == "html":
        return None
    path = tool_input.get("path")
    if isinstance(path, str):
        if path.lower().endswith((".html", ".htm")):
            return None
        try:
            with open(os.path.join(cwd, os.path.expanduser(path)), encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None
    content = tool_input.get("content")
    if isinstance(content, str) and not content.lstrip().startswith("<"):
        return content
    return None


def shape(text: str) -> dict:
    """本文の行（空行と、mermaid 以外のコードの塊の中を除く）と、図・表・折りたたみ・最初の質問の印の位置"""
    lines, fence, mermaid = [], None, False
    first_ask, has_table, lead_table, clustered, previous_ask = None, False, False, False, False
    for raw in text.splitlines():
        match = FENCE.match(raw)
        if match:
            if fence is None:
                fence = match.group(2) or "plain"
                mermaid = mermaid or fence == "mermaid"
            else:
                fence = None
            continue
        if fence is not None or not raw.strip():
            continue
        is_ask = ASK.search(raw) is not None
        if is_ask:
            if first_ask is None:
                first_ask = len(lines)
            clustered = clustered or previous_ask
        previous_ask = is_ask
        if TABLE_RULE.match(raw):
            has_table = True
            lead_table = lead_table or len(lines) <= LEAD_LINES
        lines.append(raw)
    return {
        "lines": len(lines),
        "visual": mermaid or has_table or IMAGE.search(text) is not None,
        "folded": re.search(r"<details\b", text, re.I) is not None,
        "first_ask": first_ask,
        "lead_table": lead_table,
        "clustered": clustered,
    }


def findings(tool_input: dict, text: str) -> list[str]:
    s = shape(text)
    found = []
    if tool_input.get("questions"):
        if s["first_ask"] is None:
            found.append("質問を付けたのに本文に印（<!-- ask: q1 -->）が無く、回答の欄が本文の末尾に出る")
        if not s["lead_table"]:
            found.append(f"冒頭から {LEAD_LINES} 行の中に「決めること」の表（問い・推奨・決めると変わること）が無く、開いた最初の画面で何を決めるかが読めない")
        if s["clustered"]:
            found.append("質問の印が材料を挟まずに続けて並んでいる。印は冒頭に集めず、それぞれの問いの材料を書いた節の末尾に置く")
    if s["lines"] > VISUAL_LINES and not s["visual"]:
        found.append(f"本文が {s['lines']} 行あるのに mermaid・表・画像が無い。流れ・構成・画面の配置・3つ以上の属性の比較は図か表にする")
    if s["lines"] > FOLD_LINES and not s["folded"]:
        found.append(f"本文が {s['lines']} 行あるのに折りたたみが無い。読まなくても判断できる材料（経緯・調べた手順・数値の出所・却下した案）は <details><summary>題</summary> に入れる")
    return found


def first_denial(session_id: str, text: str) -> bool:
    directory = os.path.join(tempfile.gettempdir(), "claude-doc-shape", re.sub(r"[^A-Za-z0-9_-]", "_", session_id))
    os.makedirs(directory, exist_ok=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        os.close(os.open(os.path.join(directory, digest), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if data.get("agent_id") or not (data.get("tool_name") or "").endswith("__doc_publish"):
        return
    tool_input = data.get("tool_input") or {}
    if (tool_input.get("drafts") or tool_input.get("changes")) and not tool_input.get("questions"):
        return
    text = body_of(tool_input, data.get("cwd") or os.getcwd())
    if not text:
        return
    found = findings(tool_input, text)
    if not found or not first_denial(data.get("session_id") or "unknown", text):
        return
    reason = (
        "文書の形が context/decision-docs.md「最初の画面と図」から外れている。\n"
        + "\n".join(f"- {f}" for f in found)
        + "\n冒頭に推奨の1文と「決めること」の表を置き、質問の印はそれぞれの問いの節の末尾に置き、図にできる関係は mermaid・表・画像にして出し直す。"
        "図にできる関係が無い文書なら、同じ本文のまま再実行すれば通る。"
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
