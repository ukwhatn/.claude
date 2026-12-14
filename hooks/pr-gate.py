#!/usr/bin/env python3
"""自分の PR の作成・更新・Ready・レビュー依頼・push を、提出前の確認（/self-review）の通過の記録で判定する。

指示ファイルは「PR の作成・Ready・レビューの依頼・PR のブランチへの push の前は /self-review を通す」と求める。
この規則をモデルの判断に任せると確認が飛ぶので、この hook で操作のほうを止める。守る相手は確認を忘れた自分で、
わざと迂回する入力ではない。普段の書き方（複数行・前置き・別名のオプション）で漏れないことを優先する。

- record サブコマンド: /self-review が通過を記録する（段 A: 手元の head・base・タイトル・本文、段 B: GitHub 上の PR）
- PreToolUse（Bash・GitHub MCP）: 操作の対象と一致する記録が無ければ deny

| 操作 | 必要な記録 |
|---|---|
| gh pr create / MCP create_pull_request | Draft で作ること、GitHub 上の head の SHA・base・タイトル・本文の A |
| gh pr edit --title/--body/--body-file/--base / MCP update_pull_request の title・body・base | 更新後の内容の A |
| gh pr ready / gh pr edit --add-reviewer / MCP update_pull_request の draft:false・reviewers | GitHub 上の PR の B と、CI が結論に達していること |
| open な自分の PR があるブランチへの git push | push する SHA と PR の base の A。同じ呼び出しで HEAD を変える git の操作を先に置かない |
| 自分の PR の gh pr update-branch / MCP update_pull_request_branch | 常に拒否（base の取り込みはローカルで行い、確認 A を通して push する） |
| gh api での PR の作成・更新・レビュー依頼 | 常に拒否（gh pr を使う） |

他人の PR（dependabot を含む）は対象外。対象か判断できないとき（gh の失敗・解析できないコマンド・hook の例外）は拒否する。
通すと確認の飛んだ PR がそのまま出るため。subagent と dontAsk の会話も例外にしない。settings.json の onFailure: block で、
hook のタイムアウトも拒否として扱う。

対象外（既知の限界）: fork の head（`user:branch`）、push の宛先を設定で変えた push（remote.*.push）、
MCP の push_files・issue_write、Issues API での PR の本文の更新。いずれも自分の PR の作業では使っていない。

記録は ~/.local/state/pr-gate/<owner>/<repo>/<head_sha>.<stage>.json（PR_GATE_STATE_DIR で変えられる）。
gh の実行ファイルは PR_GATE_GH で差し替えられる（テスト用）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

GH = os.environ.get("PR_GATE_GH", "gh")
STATE_DIR = Path(os.environ.get("PR_GATE_STATE_DIR", Path.home() / ".local/state/pr-gate"))
COMMAND_TIMEOUT = 8

# 解析の前に素通しを決める。PR の操作を含まないコマンドで shlex や git を走らせないため
MENTIONS = re.compile(r"\bgh\b[\s\S]*\b(pr|api)\b|\bgit\b[\s\S]*\bpush\b")
# 解析できないコマンドのうち、これに当たるものだけを拒否する。PR の操作を書いただけの文（コミットメッセージ等）を通すため
OPERATION = re.compile(r"\bgh\s+(\S+\s+)*?(pr\s+(create|edit|ready|update-branch)|api)\b|\bgit\b[^\n|;&]*\bpush\b")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")
OPERATORS = {"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"}
# push しても PR の head にならないブランチ。ここへの push で gh を呼ばない（~/.claude の main への直コミットなど）
TRUNK_BRANCHES = {"main", "master", "develop"}
# HEAD を動かす git の操作。同じ呼び出しの後ろの push は、hook が見た HEAD と違うものを送る
HEAD_MOVING_GIT = {"commit", "pull", "rebase", "merge", "cherry-pick", "reset", "am", "revert", "checkout", "switch"}
# Jira の連携が PR 本文の末尾に足す行。記録の後に GitHub 側で足されるので比較から外す
JIRA_LINK_LINE = re.compile(r"^\[[A-Z][A-Z0-9]+-\d+\]: https://[a-z0-9-]+\.atlassian\.net/\S*atlOrigin\S*$")
GH_API_PULLS = re.compile(r"^/?repos/[^/]+/[^/]+/pulls(/\d+(/requested_reviewers)?)?/?$")
GH_GRAPHQL_PR_MUTATION = re.compile(
    r"\b(createPullRequest|updatePullRequest|markPullRequestReadyForReview|requestReviews|requestReviewsByLogin"
    r"|updatePullRequestBranch|convertPullRequestToDraft)\b"
)
MCP_GITHUB = re.compile(r"^mcp__github.*__(create_pull_request|update_pull_request|update_pull_request_branch)$")
PENDING_CHECK_STATES = {"PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "WAITING", "REQUESTED"}
FALSE_VALUES = {"false", "0", "no"}

RECORD_HINT = {
    "A": "`/self-review` の確認 A を通し、`python3 ~/.claude/hooks/pr-gate.py record --stage A --base <base> "
         "--title \"<タイトル>\" --body-file <本文のファイル> --open 0` で記録してから同じ操作をやり直す",
    "B": "`/self-review` の確認 B を通し、`python3 ~/.claude/hooks/pr-gate.py record --stage B "
         "--pr <owner/repo#番号> --open 0` で記録してから同じ操作をやり直す",
}


class Unresolved(Exception):
    """対象の PR・リポジトリ・内容を決められなかった。判定できないので拒否する。"""


@dataclass(frozen=True)
class Repo:
    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class Submission:
    """記録と照らす PR の内容。title・body は None なら照らさない（push は head と base だけを見る）。"""
    repo: Repo
    head_sha: str
    base: str
    title: str | None = None
    body: str | None = None


# ---- 外部コマンド ----

def run(args: list[str], cwd: str | None = None) -> str:
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unresolved(f"`{' '.join(args[:3])}` を実行できない（{error}）") from error
    if done.returncode != 0:
        raise Unresolved(f"`{' '.join(args[:4])}` が失敗した: {done.stderr.strip()[:300]}")
    return done.stdout


def gh_json(args: list[str], cwd: str | None = None):
    return json.loads(run([GH, *args], cwd=cwd))


def git(cwd: str, *args: str) -> str:
    require_dir(cwd)
    return run(["git", "-C", cwd, *args]).strip()


def repo_from_url(url: str) -> Repo | None:
    match = re.search(r"github\.com[^:/]*[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$", url.strip())
    return Repo(match.group(1).lower(), match.group(2).lower()) if match else None


def repo_from_slug(slug: str) -> Repo:
    match = re.fullmatch(r"(?:https://github\.com/)?([^/\s]+)/([^/\s#]+?)(?:\.git)?", slug.strip())
    if not match:
        raise Unresolved(f"リポジトリの指定 `{slug}` を owner/repo として読めない")
    return Repo(match.group(1).lower(), match.group(2).lower())


def repo_of_cwd(cwd: str) -> Repo:
    repo = repo_from_url(git(cwd, "remote", "get-url", "origin"))
    if repo is None:
        raise Unresolved(f"{cwd} の remote `origin` が GitHub のリポジトリを指していない")
    return repo


def self_login() -> str:
    return run([GH, "api", "user", "--jq", ".login"]).strip()


def remote_branch_sha(repo: Repo, branch: str) -> str:
    """GitHub 上のブランチの先頭の SHA。PR はこの SHA で作られる（gh pr create --head は push しない）。"""
    if ":" in branch:
        raise Unresolved(f"fork の head（`{branch}`）は判定できない。base のリポジトリのブランチから作る")
    try:
        return run([GH, "api", f"repos/{repo.slug}/branches/{branch}", "--jq", ".commit.sha"]).strip()
    except Unresolved as error:
        raise Unresolved(f"{repo.slug} にブランチ `{branch}` が無い。push してから PR を作る（{error}）") from error


# ---- 記録 ----

def normalize_body(body: str) -> str:
    lines = [line.rstrip() for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and (not lines[-1] or JIRA_LINK_LINE.match(lines[-1])):
        lines.pop()
    return "\n".join(lines).strip()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def record_path(repo: Repo, head_sha: str, stage: str) -> Path:
    return STATE_DIR / repo.owner / repo.name / f"{head_sha}.{stage}.json"


def save_record(stage: str, submission: Submission, extra: dict) -> Path:
    path = record_path(submission.repo, submission.head_sha, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "stage": stage,
        "repo": submission.repo.slug,
        "head_sha": submission.head_sha,
        "base": submission.base,
        "title_sha": digest(submission.title.strip()),
        "body_sha": digest(normalize_body(submission.body)),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        **extra,
    }
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(entry, ensure_ascii=False, indent=1))
    temp.replace(path)
    return path


def mismatch(stage: str, submission: Submission) -> str | None:
    """記録が submission と合えば None、合わなければ食い違いの説明を返す。"""
    path = record_path(submission.repo, submission.head_sha, stage)
    try:
        entry = json.loads(path.read_text())
    except (OSError, ValueError):
        return f"{submission.repo.slug} の {submission.head_sha[:9]} に確認 {stage} の記録が無い"
    differences = []
    if entry.get("base") != submission.base:
        differences.append(f"base（記録 {entry.get('base')} / 操作 {submission.base}）")
    if submission.title is not None and entry.get("title_sha") != digest(submission.title.strip()):
        differences.append("タイトル")
    if submission.body is not None and entry.get("body_sha") != digest(normalize_body(submission.body)):
        differences.append("本文")
    if differences:
        return f"確認 {stage} の記録（{entry.get('at')}）と {'・'.join(differences)} が違う（記録の後に変えた）"
    return None


def require(stage: str, submission: Submission) -> str | None:
    problem = mismatch(stage, submission)
    return f"{problem}。{RECORD_HINT[stage]}" if problem else None


# ---- GitHub 上の PR ----

PR_FIELDS = "url,author,headRefOid,baseRefName,title,body,statusCheckRollup"


def view_pr(selector: list[str], cwd: str) -> dict:
    return gh_json(["pr", "view", *selector, "--json", PR_FIELDS], cwd=cwd)


def pr_repo(pr: dict) -> Repo:
    match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/\d+", pr.get("url") or "")
    if not match:
        raise Unresolved(f"PR の URL `{pr.get('url')}` からリポジトリを読めない")
    return Repo(match.group(1).lower(), match.group(2).lower())


def is_mine(pr: dict) -> bool:
    return ((pr.get("author") or {}).get("login") or "").lower() == self_login().lower()


def pending_checks(pr: dict) -> list[str]:
    return [str(check.get("name") or check.get("context")) for check in pr.get("statusCheckRollup") or []
            if (check.get("status") or check.get("state") or "").upper() in PENDING_CHECK_STATES]


def remote_submission(pr: dict, title: str | None = None, body: str | None = None, base: str | None = None) -> Submission:
    return Submission(
        repo=pr_repo(pr),
        head_sha=pr["headRefOid"],
        base=base if base is not None else pr["baseRefName"],
        title=title if title is not None else pr.get("title") or "",
        body=body if body is not None else pr.get("body") or "",
    )


def check_conclusions(pr: dict) -> dict[str, list[str]]:
    """CI の結論を workflow 名と job 名ごとに並べる。同じ名前の job が複数あっても上書きしない。"""
    conclusions: dict[str, list[str]] = {}
    for check in pr.get("statusCheckRollup") or []:
        name = f"{check.get('workflowName') or ''}/{check.get('name') or check.get('context')}"
        conclusions.setdefault(name, []).append(str(check.get("conclusion") or check.get("state")))
    return {name: sorted(values) for name, values in conclusions.items()}


def require_ready(pr: dict) -> str | None:
    """Ready・レビュー依頼の判定。B の記録と、CI が結論に達していて、その結論が B を記録したときと同じこと。"""
    pending = pending_checks(pr)
    if pending:
        return f"CI が結論に達していない（{', '.join(pending)}）。結論を確認 B で読んでから Ready・レビュー依頼にする"
    submission = remote_submission(pr)
    problem = require("B", submission)
    if problem:
        return problem
    recorded = json.loads(record_path(submission.repo, submission.head_sha, "B").read_text()).get("checks") or {}
    changed = sorted(name for name, conclusion in check_conclusions(pr).items() if recorded.get(name) != conclusion)
    if changed:
        return f"確認 B の記録の後に CI の結論が変わった（{', '.join(changed)}）。{RECORD_HINT['B']}"
    return None


# ---- Bash のコマンドの解析 ----

def without_heredoc_bodies(command: str) -> str:
    """heredoc の本文の行を外す。本文はコマンドではないので、中の PR の操作の文字列を操作として読まないため。"""
    kept, delimiters = [], []
    for line in command.split("\n"):
        if delimiters:
            if line.strip() == delimiters[0]:
                delimiters.pop(0)
            continue
        kept.append(line)
        delimiters.extend(match.group(2) for match in HEREDOC.finditer(line))
    return "\n".join(kept)


PLACEHOLDER = re.compile("\x01([ud])([A-Za-z_][A-Za-z0-9_]*)\x01")
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\+?=)(.*)", re.DOTALL)
ASSIGNMENT_PREFIXES = {"export", "declare", "local", "readonly", "typeset"}
BLOCK_OPENERS = {"if", "while", "until", "for", "case"}
BLOCK_CLOSERS = {"fi", "done", "esac"}
WORD_BOUNDARY = " \t\n;&|()"


def preprocess(command: str) -> str:
    """引用符の外のコメントとリダイレクトを外し、変数の参照を印に置き換える。

    - `#` がコメントになるのは引用符の外で語の先頭にあるときだけ（shlex は語の途中も外す）
    - `2>&1`・`>file`・`>>"a b"`・`&>/dev/null` は操作の引数ではないので外す。引用符の中の `>` は残す
    - `$NAME`・`${NAME}` は \x01u/dNAME\x01 の印にし（u は引用符の外、d は二重引用符の中）、segment ごとに
      同じ呼び出しの前の代入で解決する。単引用符の中とバックスラッシュつきの `$` は字義どおりに残す
    """
    kept: list[str] = []
    quote, index, length = "", 0, len(command)

    def at_word_start() -> bool:
        return not kept or kept[-1][-1] in WORD_BOUNDARY

    def variable(kind: str) -> bool:
        nonlocal index
        if index + 1 < length and command[index + 1] == "{":
            end = command.find("}", index + 2)
            name = command[index + 2:end] if end > 0 else ""
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                kept.append(f"\x01{kind}{name}\x01")
                index = end + 1
                return True
            return False
        match = re.match(r"[A-Za-z_][A-Za-z0-9_]*", command[index + 1:])
        if not match:
            return False
        kept.append(f"\x01{kind}{match.group(0)}\x01")
        index += 1 + match.end()
        return True

    while index < length:
        char = command[index]
        if quote == "'":
            if char == "'":
                quote = ""
            kept.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < length:
            kept.append(command[index:index + 2])
            index += 2
            continue
        if quote == '"':
            if char == '"':
                quote = ""
            elif char == "$" and variable("d"):
                continue
            kept.append(char)
            index += 1
            continue
        if char in "'\"":
            quote = char
        elif char == "#" and at_word_start():
            while index < length and command[index] != "\n":
                index += 1
            continue
        elif char == "$" and variable("u"):
            continue
        elif char in "<>" or (char == "&" and index + 1 < length and command[index + 1] == ">"):
            start = len(kept)
            while start > 0 and kept[start - 1].isdigit():
                start -= 1
            if start < len(kept) and (start == 0 or kept[start - 1][-1] in WORD_BOUNDARY):
                del kept[start:]  # `2>&1` の 2 のような記述子の番号
            while index < length and command[index] in "<>&":
                index += 1
            while index < length and command[index] in " \t":
                index += 1
            if index < length and command[index] in "'\"":
                closing = command.find(command[index], index + 1)
                index = length if closing < 0 else closing + 1
            else:
                while index < length and command[index] not in WORD_BOUNDARY + "<>":
                    index += 1
            kept.append(" ")
            continue
        kept.append(char)
        index += 1
    return "".join(kept)


def segments(command: str) -> list[tuple[str, list[str]]]:
    """コマンドを演算子で区切り、(直前の演算子, 語の並び) の一覧にする。先頭の演算子は空文字。"""
    command = preprocess(without_heredoc_bodies(command).replace("\\\n", " "))
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError as error:
        if not OPERATION.search(command):
            return []
        raise Unresolved(f"コマンドを解析できない（{error}）。PR の操作は単独のコマンドで実行する") from error
    result: list[tuple[str, list[str]]] = []
    operator, current = "", []
    for token in tokens:
        if token in OPERATORS:
            if current:
                result.append((operator, current))
            operator, current = token, []
        else:
            current.append(token)
    if current:
        result.append((operator, current))
    return result


class Variables:
    """同じ呼び出しの前の、単独の代入（`X=v;`・`export X=v;`）で決まった値。None は値を決められない変数。"""

    def __init__(self) -> None:
        self.values: dict[str, str | None] = {}

    def lookup(self, name: str) -> str:
        if name in self.values:
            value = self.values[name]
        else:
            value = os.environ.get(name)
        if value is None:
            raise Unresolved(f"変数 `${name}` の値を判定の時点で決められない（同じ呼び出しの前の単独の代入だけを見る。"
                             "条件つきの代入・+=・コマンド置換・前置きの代入は使わない）。実際の値を書く")
        return value

    def expand(self, word: str) -> str:
        return PLACEHOLDER.sub(lambda match: self.lookup(match.group(2)), word)

    def resolve(self, words: list[str]) -> list[str]:
        """印を値にする。引用符の外の変数だけの語は、シェルと同じく空白で語に分かれる。"""
        resolved: list[str] = []
        for word in words:
            whole = PLACEHOLDER.fullmatch(word)
            if whole and whole.group(1) == "u":
                resolved.extend(self.lookup(whole.group(2)).split())
            else:
                resolved.append(self.expand(word))
        return resolved

    def assign(self, words: list[str], reliable: bool) -> bool:
        """代入だけの segment なら値を取り込んで True。実行されないことがある代入は値を決められないものにする。"""
        targets = words[1:] if words and words[0] in ASSIGNMENT_PREFIXES else words
        matches = [ASSIGNMENT.fullmatch(word) for word in targets]
        if not targets or not all(matches):
            return False
        before = dict(self.values)
        snapshot = Variables()
        snapshot.values = before
        for match in matches:
            name, operator, rhs = match.groups()
            value: str | None
            if not reliable or operator == "+=" or "`" in rhs or "$(" in rhs:
                value = None
            else:
                try:
                    value = snapshot.expand(rhs)
                except Unresolved:
                    value = None
            self.values[name] = value
        return True


def is_record_call(words: list[str]) -> bool:
    """`python3 ~/.claude/hooks/pr-gate.py record ...` の実行。引数に書いた pr-gate.py・record は数えない。"""
    name = os.path.basename(words[0]) if words else ""
    if name in {"python", "python3"} and len(words) > 2:
        return os.path.basename(words[1]) == "pr-gate.py" and words[2] == "record"
    return name == "pr-gate.py" and len(words) > 1 and words[1] == "record"


def require_dir(cwd: str) -> None:
    if not Path(cwd).is_dir():
        raise Unresolved(f"作業ディレクトリ `{cwd}` は判定の時点では無い（同じ呼び出しの前の操作で作られる）。"
                         "ディレクトリを作る操作と PR の操作を別の呼び出しに分ける")


def strip_prefix(words: list[str]) -> list[str]:
    """env・変数の代入・command などの前置きを外し、コマンド名を basename にした語の並びにする。"""
    index = 0
    while index < len(words):
        word = words[index]
        if word in {"env", "command", "time", "exec", "nohup"} or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", word):
            index += 1
        else:
            break
    rest = words[index:]
    return [os.path.basename(rest[0]), *rest[1:]] if rest else rest


def parse_options(words: list[str], with_value: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """`--x v`・`--x=v`・`-x v`・`-xv` を options に、残りを positional に分ける。値を取らない旗は値に空文字を入れる。"""
    options: dict[str, list[str]] = {}
    positional: list[str] = []
    index = 0
    while index < len(words):
        word = words[index]
        if word.startswith("--") and "=" in word:
            key, value = word.split("=", 1)
            options.setdefault(key, []).append(value)
        elif word.startswith("-") and word != "-" and not word.startswith("--") and len(word) > 2 \
                and word[:2] in with_value:
            options.setdefault(word[:2], []).append(word[2:])
        elif word.startswith("-") and word != "-":
            if word in with_value and index + 1 < len(words):
                options.setdefault(word, []).append(words[index + 1])
                index += 1
            else:
                options.setdefault(word, []).append("")
        else:
            positional.append(word)
        index += 1
    return options, positional


def option(options: dict[str, list[str]], *names: str) -> str | None:
    for name in names:
        if name in options:
            return options[name][-1]
    return None


def flag(options: dict[str, list[str]], *names: str) -> bool:
    """真偽値の旗。`--draft=false` のように値で打ち消した旗は立っていないとみなす。"""
    value = option(options, *names)
    return value is not None and value.lower() not in FALSE_VALUES


def has(options: dict[str, list[str]], *names: str) -> bool:
    return any(name in options for name in names)


def read_file(name: str, cwd: str, what: str) -> str:
    if name == "-":
        raise Unresolved(f"{what}を標準入力から渡すと照合できない。ファイルのパスを渡す")
    path = Path(name).expanduser()
    try:
        return (path if path.is_absolute() else Path(cwd) / path).read_text()
    except (OSError, UnicodeDecodeError) as error:
        raise Unresolved(f"{what}のファイル `{name}` を読めない（{error}）") from error


def read_body(options: dict[str, list[str]], cwd: str) -> str | None:
    body_file = option(options, "--body-file", "-F")
    if body_file is not None:
        return read_file(body_file, cwd, "本文")
    body = option(options, "--body", "-b")
    if body is not None and ("$(" in body or "`" in body):
        raise Unresolved("本文をコマンド置換で渡すと照合できない。--body-file にファイルのパスを渡す")
    return body


def normalize_gh(words: list[str]) -> tuple[list[str], str | None]:
    """`gh -R o/r pr ready 7` の形の、サブコマンドの前の -R・--repo を取り出す。"""
    rest, repo = words[1:], None
    while rest and rest[0].startswith("-"):
        if rest[0] in {"-R", "--repo"} and len(rest) > 1:
            repo, rest = rest[1], rest[2:]
        elif rest[0].startswith("--repo="):
            repo, rest = rest[0].split("=", 1)[1], rest[1:]
        else:
            rest = rest[1:]
    return ["gh", *rest], repo


GH_PR_VALUE_OPTIONS = {
    "-R", "--repo", "-B", "--base", "-H", "--head", "-t", "--title", "-b", "--body", "-F", "--body-file",
    "-r", "--reviewer", "-a", "--assignee", "-l", "--label", "-m", "--milestone", "-p", "--project",
    "-T", "--template", "--add-reviewer", "--remove-reviewer", "--add-assignee", "--remove-assignee",
    "--add-label", "--remove-label", "--add-project", "--remove-project", "--recover", "--attach",
}


def check_gh_pr(words: list[str], cwd: str, global_repo: str | None) -> str | None:
    subcommand = words[2] if len(words) > 2 else ""
    options, positional = parse_options(words[3:], GH_PR_VALUE_OPTIONS)
    repo_flag = option(options, "-R", "--repo") or global_repo
    selector = positional[:1] + (["--repo", repo_flag] if repo_flag else [])
    if not Path(cwd).is_dir():
        if not repo_flag:
            require_dir(cwd)
        cwd = str(Path.home())  # リポジトリは --repo で決まるので、gh は存在する場所から実行する

    if subcommand == "update-branch":
        if not is_mine(view_pr(selector, cwd)):
            return None
        return ("`gh pr update-branch` は使わない。base の取り込みはローカルで行い、"
                "取り込んだ状態で確認 A を通してから push する")

    if subcommand == "create":
        if has(options, "--fill", "-f", "--fill-first", "--fill-verbose", "--web", "-w"):
            return "`gh pr create` の --fill・--web は使わない。タイトルと本文を --title と --body-file で渡す"
        if not flag(options, "--draft", "-d"):
            return "PR は Draft で作る（`gh pr create` に --draft を付ける）。Ready は確認 B の後に `gh pr ready` で行う"
        if has(options, "--reviewer", "-r"):
            return "PR の作成と同時にレビューを依頼しない。確認 B の後に `gh pr edit --add-reviewer` で依頼する"
        base = option(options, "--base", "-B")
        title = option(options, "--title", "-t")
        body = read_body(options, cwd)
        if not base or title is None or body is None:
            return "`gh pr create` には --base・--title・--body-file を明示する（記録と照合するため）"
        repo = repo_from_slug(repo_flag) if repo_flag else repo_of_cwd(cwd)
        head = option(options, "--head", "-H") or git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
        return require("A", Submission(repo, remote_branch_sha(repo, head), base, title, body))

    if subcommand == "ready":
        if flag(options, "--undo"):
            return None
        pr = view_pr(selector, cwd)
        return require_ready(pr) if is_mine(pr) else None

    if subcommand == "edit":
        title = option(options, "--title", "-t")
        body = read_body(options, cwd)
        base = option(options, "--base", "-B")
        reviewers = has(options, "--add-reviewer")
        if title is None and body is None and base is None and not reviewers:
            return None
        pr = view_pr(selector, cwd)
        if not is_mine(pr):
            return None
        if reviewers and (title is not None or body is not None or base is not None):
            return "本文・タイトル・base の更新とレビューの依頼は分けて実行する（依頼は更新後の内容で確認 B を通してから）"
        if reviewers:
            return require_ready(pr)
        return require("A", remote_submission(pr, title=title, body=body, base=base))
    return None


GH_API_VALUE_OPTIONS = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "--input",
                        "-q", "--jq", "-t", "--template", "--hostname", "--cache"}


def check_gh_api(words: list[str], cwd: str) -> str | None:
    options, positional = parse_options(words[2:], GH_API_VALUE_OPTIONS)
    endpoint = re.sub(r"^https://api\.github\.com/", "", positional[0] if positional else "")
    method = (option(options, "-X", "--method") or "").upper()
    writes = method in {"POST", "PATCH", "PUT"} or (
        not method and has(options, "-f", "-F", "--field", "--raw-field", "--input"))
    if endpoint == "graphql":
        fields = " ".join(sum((options.get(name, []) for name in ("-f", "-F", "--field", "--raw-field")), []))
        input_file = option(options, "--input")
        if input_file is not None:
            fields += " " + read_file(input_file, cwd, "GraphQL の入力")
        if GH_GRAPHQL_PR_MUTATION.search(fields):
            return "GraphQL で PR を作成・更新しない。`gh pr create`・`gh pr edit`・`gh pr ready` を使う"
        return None
    if writes and GH_API_PULLS.match(endpoint):
        return "`gh api` で PR を作成・更新しない。`gh pr create`・`gh pr edit`・`gh pr ready` を使う"
    return None


GIT_GLOBAL_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
GIT_PUSH_VALUE_OPTIONS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


def normalize_git(words: list[str], cwd: str) -> tuple[list[str], str]:
    """`git -C dir -c k=v push` の形の、サブコマンドの前のオプションを外し、-C を作業ディレクトリに反映する。"""
    rest = words[1:]
    while rest and rest[0].startswith("-"):
        if rest[0] in GIT_GLOBAL_VALUE_OPTIONS and len(rest) > 1:
            if rest[0] == "-C":
                cwd = str((Path(cwd) / Path(rest[1]).expanduser()).resolve())
            rest = rest[2:]
        else:
            rest = rest[1:]
    return ["git", *rest], cwd


def push_targets(refspecs: list[str], cwd: str) -> list[tuple[str, str]]:
    """push する (ブランチ名, SHA) の並び。削除とタグは含めない。"""
    if not refspecs:
        branch = git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
        return [] if branch == "HEAD" else [(branch, git(cwd, "rev-parse", "HEAD"))]
    targets = []
    for refspec in refspecs:
        source, _, destination = refspec.lstrip("+").partition(":")
        if refspec.lstrip("+") == ":":
            raise Unresolved("`git push <remote> :` は送るブランチを判定できない。ブランチを名指しして push する")
        destination = destination or source
        if not source or source.startswith("refs/tags/") or destination.startswith("refs/tags/"):
            continue
        if destination == "HEAD":
            destination = git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
        destination = destination.removeprefix("refs/heads/")
        targets.append((destination, git(cwd, "rev-parse", f"{source}^{{commit}}")))
    return targets


def check_git_push(words: list[str], cwd: str, head_moved: bool) -> str | None:
    options, positional = parse_options(words[2:], GIT_PUSH_VALUE_OPTIONS)
    if has(options, "--delete", "-d", "--dry-run", "-n"):
        return None
    if has(options, "--all", "--mirror", "--branches"):
        raise Unresolved("`git push --all`・`--mirror` は送るブランチを判定できない。ブランチを名指しして push する")
    refspecs = positional[1:]
    if has(options, "--tags") and not refspecs:
        return None
    remote = positional[0] if positional else "origin"
    require_dir(cwd)
    try:
        url = git(cwd, "remote", "get-url", remote)
    except Unresolved:
        url = remote  # URL を直に書いた push
    repo = repo_from_url(url)
    if repo is None:
        return None
    for branch, sha in push_targets(refspecs, cwd):
        if branch in TRUNK_BRANCHES:
            continue
        prs = gh_json(["pr", "list", "--repo", repo.slug, "--head", branch, "--state", "open",
                       "--json", "number,author,baseRefName"])
        login = self_login().lower() if prs else ""
        for pr in prs:
            if ((pr.get("author") or {}).get("login") or "").lower() != login:
                continue
            if head_moved:
                return (f"{branch} には open な PR #{pr['number']} がある。同じ呼び出しの前の git の操作で HEAD が変わると、"
                        "確認した SHA と送る SHA が食い違う。commit・pull と push を別の呼び出しに分け、確認 A を通してから push する")
            problem = require("A", Submission(repo, sha, pr["baseRefName"]))
            if problem:
                return f"{branch} には open な PR #{pr['number']} がある。{problem}"
    return None


def check_bash(command: str, cwd: str) -> str | None:
    if not MENTIONS.search(command):
        return None
    head_moved = pushed = recorded = False
    variables, depth = Variables(), 0
    for operator, words in segments(command):
        if words[0] in BLOCK_OPENERS:
            depth += 1
        elif words[0] in BLOCK_CLOSERS:
            depth = max(0, depth - 1)
        if variables.assign(words, reliable=operator in {"", ";"} and depth == 0):
            continue
        words = strip_prefix(words)
        if not words:
            continue
        if is_record_call(words):
            recorded = True
            continue
        if words[0] not in {"cd", "gh", "git"}:
            continue
        words = variables.resolve(words)
        if words[0] == "cd" and len(words) >= 2:
            cwd = str((Path(cwd) / Path(words[1]).expanduser()).resolve())
            continue
        reason = None
        if words[0] == "gh":
            words, global_repo = normalize_gh(words)
            if pushed and words[1:3] == ["pr", "create"]:
                reason = ("同じ呼び出しの前の push は、hook の判定の時点ではまだ GitHub に届いていない。"
                          "push を別の呼び出しで済ませてから PR を作る")
            elif len(words) >= 2 and words[1] == "pr":
                reason = check_gh_pr(words, cwd, global_repo)
            elif len(words) >= 2 and words[1] == "api":
                reason = check_gh_api(words, cwd)
        elif words[0] == "git":
            words, git_cwd = normalize_git(words, cwd)
            subcommand = words[1] if len(words) > 1 else ""
            if subcommand == "push":
                reason = check_git_push(words, git_cwd, head_moved)
                pushed = True
            elif subcommand in HEAD_MOVING_GIT and not (subcommand == "checkout" and "--" in words):
                head_moved = True  # `git checkout -- <path>` はファイルを戻すだけで HEAD を動かさない
        if reason:
            if recorded and "確認" in reason:
                reason += ("。同じ呼び出しの前の record は判定の時点では見ていないので、record を別の呼び出しで済ませてから"
                           "同じ操作をやり直す")
            return reason
    return None


# ---- GitHub MCP ----

def check_mcp(tool: str, tool_input: dict) -> str | None:
    action = MCP_GITHUB.match(tool).group(1)
    repo = Repo(str(tool_input.get("owner", "")).lower(), str(tool_input.get("repo", "")).lower())
    if action == "create_pull_request":
        if tool_input.get("draft") is not True:
            return "PR は Draft で作る（draft: true を渡す）。Ready は確認 B の後に行う"
        if tool_input.get("reviewers"):
            return "PR の作成と同時にレビューを依頼しない。確認 B の後に依頼する"
        sha = remote_branch_sha(repo, str(tool_input.get("head", "")))
        return require("A", Submission(repo, sha, str(tool_input.get("base", "")),
                                       str(tool_input.get("title", "")), str(tool_input.get("body", ""))))
    pr = view_pr([str(tool_input.get("pullNumber")), "--repo", repo.slug], cwd=str(Path.home()))
    if not is_mine(pr):
        return None
    if action == "update_pull_request_branch":
        return "`update_pull_request_branch` は使わない。base の取り込みはローカルで行い、確認 A を通してから push する"
    edits = {key: tool_input.get(key) for key in ("title", "body", "base") if tool_input.get(key) is not None}
    review = tool_input.get("draft") is False or bool(tool_input.get("reviewers"))
    if edits and review:
        return "本文・タイトル・base の更新と Ready・レビューの依頼は分けて実行する"
    if review:
        return require_ready(pr)
    if edits:
        return require("A", remote_submission(pr, **edits))
    return None


# ---- エントリポイント ----

def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"{reason}（PR の操作を提出前の確認の記録で判定している: hooks/pr-gate.py）",
        }
    }, ensure_ascii=False))


def hook() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = data.get("tool_name") or ""
    tool_input = data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    try:
        if tool == "Bash":
            reason = check_bash(str(tool_input.get("command", "")), cwd)
        elif MCP_GITHUB.match(tool):
            reason = check_mcp(tool, tool_input)
        else:
            reason = None
    except Unresolved as error:
        reason = f"PR の操作か判定できない: {error}"
    except Exception as error:  # noqa: BLE001 判定の途中で落ちたら通さない（通すと確認の飛んだ操作が出る）
        reason = f"PR の操作の判定で例外が出た（{type(error).__name__}: {error}）"
    if reason:
        deny(reason)
    return 0


def record(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pr-gate.py record")
    parser.add_argument("--stage", choices=["A", "B"], required=True)
    parser.add_argument("--open", type=int, required=True, help="残っている指摘の件数。0 のときだけ記録する")
    parser.add_argument("--base", help="A: PR の base ブランチ")
    parser.add_argument("--title", help="A: PR のタイトル")
    parser.add_argument("--body-file", help="A: PR の本文のファイル")
    parser.add_argument("--pr", help="B: owner/repo#番号 か PR の URL")
    args = parser.parse_args(argv)
    if args.open != 0:
        print(f"指摘が {args.open} 件残っているので記録しない。修正して確認をやり直す", file=sys.stderr)
        return 1
    try:
        if args.stage == "A":
            if not (args.base and args.title is not None and args.body_file):
                parser.error("--stage A には --base・--title・--body-file が要る")
            cwd = os.getcwd()
            submission = Submission(repo_of_cwd(cwd), git(cwd, "rev-parse", "HEAD"), args.base, args.title,
                                    read_file(args.body_file, cwd, "本文"))
            path = save_record("A", submission, {"open": 0})
        else:
            if not args.pr:
                parser.error("--stage B には --pr が要る")
            match = re.fullmatch(r"([^/\s]+/[^/#\s]+)#(\d+)", args.pr)
            selector = [match.group(2), "--repo", match.group(1)] if match else [args.pr]
            pr = view_pr(selector, os.getcwd())
            pending = pending_checks(pr)
            if pending:
                print(f"CI が結論に達していない（{', '.join(pending)}）ので記録しない", file=sys.stderr)
                return 1
            path = save_record("B", remote_submission(pr),
                               {"open": 0, "pr": pr.get("url"), "checks": check_conclusions(pr)})
    except (Unresolved, OSError) as error:
        print(f"記録できない: {error}", file=sys.stderr)
        return 1
    print(f"記録した: {path}")
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        return record(sys.argv[2:])
    return hook()


if __name__ == "__main__":
    sys.exit(main())
