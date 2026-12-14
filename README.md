# Agent User Settings（Claude Code / Codex 共用）

user-level 設定ファイル集。プロジェクト横断で使うワークフロー・スキル・グローバル指示を定義し、**Claude Code と OpenAI Codex CLI の両方から利用する**。

## 使い方

```bash
git clone <this-repo> ~/.claude
```

## 構成

```
~/.claude/
├── AGENTS.md              # グローバル指示の実体（両ツール共通）
├── CLAUDE.md              # AGENTS.md への互換 symlink
├── CLAUDE.local.md        # マシン固有設定（git管理外）
├── output-styles/         # 応答形式の真実源（Claude Code: system prompt 末尾に追記される）
├── context/               # エージェント向け詳細ガイド
├── skills/                # 自動トリガースキル（Agent Skills 形式・両ツール共用）
├── hooks/                 # SessionStart 等のフックスクリプト
├── templates/project/     # プロジェクト初期化テンプレート
├── vendor/                # 取り込んだ外部 skill の台帳と、取り込み時の改変パッチ
├── .github/workflows/     # 取り込んだ外部 skill の上流更新を週次で検出する
└── settings.json          # 権限・環境変数・hooks・モデル
```

### context/ の役割

共通の指示は AGENTS.md に集約する。context/ は必要時の参照用。ツール固有の手順は tool-claude-code.md と tool-codex.md、委譲は delegation.md、判断の文書は decision-docs.md にある。

### skills/

一覧と発動条件は各 `SKILL.md` の frontmatter を参照（Claude Code では `/help` で確認できる）。

主要なもの: `commit` / `create-draft-pr`（コミット・PR）、`writing-code`（実装原則）、`systematic-debugging`（根本原因調査）、`self-review` / `pr-review` / `codebase-review`（レビュー）、`design-feature`（要件定義）、`update-inst` / `instructions-audit`（本リポジトリ自体の保守）、`designing-ui` / `writing-ui-text`（画面の型の選択と文言）。

`skills/yomiyasu/`・`skills/humanizer/`・`skills/shadcn/`・`skills/unslop/`・`skills/modern-web-guidance/` は外部リポジトリから取り込んだもの。出典・改変・更新手順は `NOTICE.md`、台帳は `vendor/manifest.json`。上流の更新は `bin/vendor-check.py` が検出し、GitHub Actions が週次で実行して issue を立てる。

## 作業と記録

通常は調査・実装・検証を直接進める。taskboard では進捗は作業項目、必要な計画・引き継ぎはタスクの文書で管理する。既存のローカル記録は明示的な検索依頼で findmem から参照できる。

Claude Code は settings.json で自動要約の窓を 600,000 に設定する。放置中の要約は taskboard 側の制御で、ここに別のタイマーは置かない。使用量の集計には bin/token-usage.py を使える。文章とスキルのチェック用 hook は配布用に保持し、ローカルの settings.json には登録しない。

## Codex CLI との共有

- **グローバル指示**: `~/.codex/AGENTS.md` → `~/.claude/AGENTS.md` の symlink。Codex 固有の読み替え（`@`参照の解決・ツール対応表）は `context/tool-codex.md` に集約
- **skills**: `~/.agents/skills` → `~/.claude/skills` の symlink。Claude Code 固有機構に依存するスキルは本文の「環境要件」節に代替手順を記載
- **PJ CLAUDE.md の直読み**: `~/.codex/config.toml` に `project_doc_fallback_filenames = ["CLAUDE.md"]` を設定
- 記述規約: スキル・context 本文はツール中立の語彙で書き、ツール固有機能は「（Claude Code: X、Codex: Y）」の括弧書きで併記する

## プロジェクト設定

新規プロジェクトでは 組み込みの `/init` を実行するか、`templates/project/CLAUDE.md` をコピーする。

## ライセンス

MIT
