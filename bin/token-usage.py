#!/usr/bin/env python3
"""Claude Code の会話の記録（transcript の jsonl）から、消費を集計する。

使い方: token-usage.py <transcript.jsonl>...
  記録の置き場は ~/.claude/projects/<cwd を - でつないだ名前>/<session_id>.jsonl

会話ごとに次を出す。
- 応答の回数と、cache_read・cache_write・input・output の合計
- 応答 1 回あたりの context の平均（input・cache_read・cache_creation の合計）
- input の単価を 1 とした換算の費用（cache_read 0.05、cache_write 2（1 時間の TTL）、output 5）
- 要約の回数（auto / manual）
- 応答のきっかけ別の内訳: taskboard の通知（`<!-- taskboard:` で始まる発言）と、それ以外の発言

同じ message.id の行は 1 応答として数え、isSidechain と <synthetic> の行は数えない（hooks/usage-meter.py と同じ規則）。
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter

PRICE = {"read": 0.05, "write": 2.0, "input": 1.0, "output": 5.0}


def prompt_kind(entry: dict) -> str | None:
    """人か taskboard からの発言なら、その種類。ツールの結果だけの行と isMeta の行は None"""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        if not texts:
            return None
        content = "\n".join(texts)
    if not isinstance(content, str):
        return None
    return "通知" if content.lstrip().startswith("<!-- taskboard:") else "発言"


def summarize(path: str) -> dict:
    total = Counter()
    by_kind: Counter = Counter()
    responses_by_kind: Counter = Counter()
    compactions = Counter()
    kind = "発言"
    last_id = None
    last = {}
    with open(path, "rb") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("isSidechain"):
                continue
            if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
                compactions[(entry.get("compactMetadata") or {}).get("trigger") or "unknown"] += 1
                continue
            found = prompt_kind(entry)
            if found:
                kind = found
                continue
            message = entry.get("message") or {}
            usage = message.get("usage")
            if entry.get("type") != "assistant" or message.get("model") == "<synthetic>" or not usage:
                continue
            values = {
                "read": usage.get("cache_read_input_tokens") or 0,
                "write": usage.get("cache_creation_input_tokens") or 0,
                "input": usage.get("input_tokens") or 0,
                "output": usage.get("output_tokens") or 0,
            }
            if message.get("id") == last_id:
                # 同じ応答の後の行は、output が伸びた値を持つ。前の行の分と差し替える
                for key, value in values.items():
                    total[key] += value - last[key]
                    by_kind[(kind, key)] += value - last[key]
                last = values
                continue
            last_id, last = message.get("id"), values
            total["responses"] += 1
            responses_by_kind[kind] += 1
            total["context"] += values["read"] + values["write"] + values["input"]
            for key, value in values.items():
                total[key] += value
                by_kind[(kind, key)] += value
    return {"total": total, "by_kind": by_kind, "responses_by_kind": responses_by_kind, "compactions": compactions}


def cost(values) -> float:
    return sum(values[key] * price for key, price in PRICE.items())


def report(path: str) -> str:
    s = summarize(path)
    t = s["total"]
    n = max(t["responses"], 1)
    lines = [
        f"{os.path.basename(path)[:8]}: 応答 {t['responses']} 回、"
        f"cache_read {t['read'] / 1e6:.0f}M、cache_write {t['write'] / 1e6:.1f}M、"
        f"input {t['input'] / 1e6:.2f}M、output {t['output'] / 1e6:.2f}M、"
        f"context の平均 {t['context'] / n / 1000:.0f}k、換算の費用 {cost(t) / 1e6:.1f}M、"
        f"要約 auto {s['compactions']['auto']} / manual {s['compactions']['manual']}",
    ]
    for kind in ("通知", "発言"):
        count = s["responses_by_kind"][kind]
        if not count:
            continue
        values = {key: s["by_kind"][(kind, key)] for key in PRICE}
        share = values["read"] / max(t["read"], 1) * 100
        lines.append(f"  きっかけ {kind}: 応答 {count} 回、cache_read {values['read'] / 1e6:.0f}M（{share:.0f}%）、換算の費用 {cost(values) / 1e6:.1f}M")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    for path in argv:
        print(report(path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
