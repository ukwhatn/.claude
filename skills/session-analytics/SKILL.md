---
name: session-analytics
description: セッションログ（~/.claude/projects の jsonl）を横断分析する。集計モード（既定）は skill 発火・tool 頻度・軌道修正シグナル・compaction・未発火 skill を定量集計し、mining モードはユーザー発話を全件マイニングして訂正の規則化と繰り返し指示の既定化の提案を作る。手動起動専用。境界: 単一セッションの振り返りは update-inst、実データを見ない静的監査は instructions-audit。
argument-hint: "[mining] [--since YYYY-MM-DD] [--project SUBSTR]"
disable-model-invocation: true
allowed-tools: Bash(uv run:*), Bash(python3:*), Read
---

# Session Analytics

## モード

| 引数 | モード | 手順 |
|---|---|---|
| なし | 集計: カウンタを出して示唆を抽出する | 本ファイル |
| `mining` | 発話マイニング: ユーザー発話を全件読み、指示ファイルの修正提案を作る | [references/directive-mining.md](references/directive-mining.md) をReadして従う |

両方回すと、定量シグナル（中断・権限拒否の件数）と発話の内容を突き合わせられる。以下は集計モードの手順。

`~/.claude/projects/**/*.jsonl`（Claude Codeの全セッション生ログ）を横断集計し、ハーネス（AGENTS.md/context/skills）の改善点を見つけるためのデータを提供する。

## 既存設定との関係

- **update-inst**: 本skillは統計と示唆を出すだけで、指示ファイルへの反映は行わない（適用は`/update-inst`・`/instructions-audit`に委ねる）
- **findmem**: メモリディレクトリ(`.local/memory/`, `.local/issues/`)のテキスト検索。本skillはそれとは別データソース（生セッションログ）を扱う
- **メモリディレクトリ**: 分析結果を保存する場合は@context/memory-file-formats.mdの既存構造（`${MEMORY_DIR}/memory/YYMMDD_<context>/`）に従う

## ワークフロー

### Step 1: 実行

```bash
uv run ~/.claude/skills/session-analytics/scripts/analyze_sessions.py [オプション]
```

主なオプション（すべて任意）:

| オプション | 用途 |
|---|---|
| `--since YYYY-MM-DD` | このmtime以降に更新されたセッションファイルのみ対象 |
| `--project SUBSTR` | プロジェクトディレクトリ名の部分一致フィルタ（大小無視） |
| `--top-n N` | 各ランキングの表示件数（既定15） |
| `--json-out PATH` | 集計結果全体をJSONで書き出す（追加分析・時系列比較用） |
| `--skills-dir DIR`（複数指定可） | 未発火skill棚卸しの比較対象。既定は`~/.claude/skills`。project-levelも見たい場合は`--skills-dir ./.claude/skills`を追加指定 |

依存パッケージはゼロ（stdlibのみ）。全セッション（600MB級）でも数秒で完走する。

**完了基準**: コマンドが正常終了し、標準出力にレポートセクション（プロジェクト別/Skill発火/Tool使用頻度/Agent tool/軌道修正シグナル/AskUserQuestion/Compaction/system event/permission mode/Skill棚卸し）が全て表示されている。

### Step 2: 数値の解釈（このskillの本体価値）

生の集計値をそのまま報告せず、以下の観点で異常値・示唆を抽出する:

1. **Skill発火の偏り**: 上位数件に極端に集中していないか。長期間(数ヶ月)未発火のskillは、`git log --diff-filter=A --format=%ad -- skills/<name>/SKILL.md`で追加日を確認し、「観測期間が短いだけ」か「本当に死蔵している」かを切り分ける
2. **AskUserQuestion の呼び出し**: 人への問いは文書を経由する（AGENTS.md「確認が必要なもの」）ので、選択肢の設計の改善には使わない。観測期間に AskUserQuestion の呼び出しがあれば（`hooks/ask-gate.py` が拒否する）、その会話をサンプリングし、どの指示ファイル・スキルが会話の中での問いを促したかを確認する
3. **権限拒否(has been denied)**: 対象コマンドのパターンを`grep`でサンプル抽出し、「事前確認してから提案する」フローが徹底されているか、「実行してdenyで弾かれてから気づく」フローが常態化していないかを確認する
4. **tool別エラー率**: 特定tool（EnterWorktree/ExitWorktree等）のエラー率が突出している場合、該当guideのtroubleshooting不足を疑う
5. **Compaction**: 平均preTokensが極端に大きい会話は、文脈を大きくした原因（大きなツール出力、長いファイルの全文の読み込み）をサンプリングして確認する
6. **未発火skill棚卸し**: 「観測期間内に一度も呼ばれていない」skillは、description(発火条件)の弱さ・実需の欠如・他の指示ファイル(workflow-rules.md等)が同機能を直書きで代替してしまっている自己矛盾、のいずれかを疑い個別に確認する

**完了基準**: 上記6観点それぞれについて「該当あり(具体的数値付き)」か「該当なし」かが判定済みである。

### Step 3: 報告

過程（集計コマンドと生データ）と結論（示唆）を分けて提示する。示唆は「観測された事実→考えられる原因→改善候補」の順で書き、改善候補の適用自体はユーザー確認を経てから行う（本skill単体でAGENTS.md/context/skillsを書き換えない）。

**完了基準**: 各示唆に、それを裏付ける具体的な集計数値（件数・割合）が紐づいている。

## 使用例

```bash
# 直近2週間・全プロジェクトのサマリ
uv run ~/.claude/skills/session-analytics/scripts/analyze_sessions.py --since YYYY-MM-DD

# 特定プロジェクトに絞って詳細JSONも保存
uv run ~/.claude/skills/session-analytics/scripts/analyze_sessions.py \
  --project <PJ名> --json-out <scratchpad>/analysis.json
```

出力例（抜粋）:
```
--- ユーザー軌道修正シグナル ---
  中断([Request interrupted by user]): 243件
      直前のtool=Bash: 106件
      直前のtool=AskUserQuestion: 38件
  権限拒否 (has been denied): 35件
      tool=Bash: 35件
```
→ 「中断243件のうち106件は直前のtool=Bash」「権限拒否35件は全てBashのgit破壊的操作」のように、母数となる他の集計値（Tool使用頻度の呼び出し数など）と突き合わせて解釈する。

## Gotchas

- ログの`type`別意味: `assistant`のtool_use内`name`が実際のtool呼び出し（`Skill`は`input.skill`にskill名）。中断は`"[Request interrupted by user]"`または`"...for tool use]"`というテキストで表れる。権限拒否は`tool_result.is_error=true`かつcontentに`has been denied`
- サブエージェント（Agent tool経由）のログは`<project>/<session-id>/subagents/*.jsonl`に別ファイルとして存在する。メインセッションだけ見たい集計と、委譲先も含めた実働量を見る集計は目的に応じて使い分ける（レポートは両方出力する）
- `--project`はディレクトリ名（`-Users-xxx-workspace-yyy`形式、パス区切りが`-`に変換されたもの）に対する部分一致。worktree配下のセッションは別ディレクトリとしてカウントされる点に注意
- JSON出力は生カウンタのダンプであり文章化されていない。示唆抽出はStep 2を必ず自分で行うこと（スクリプトは決定論的集計のみを担当し、解釈はモデルの役割）
