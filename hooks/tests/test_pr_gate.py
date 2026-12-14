#!/usr/bin/env python3
"""~/.claude/hooks/pr-gate.py の許可と拒否を、一時の git リポジトリと偽の gh で確かめる。

実行: python3 ~/.claude/hooks/tests/test_pr_gate.py   （失敗があれば終了コード 1）
gh は外部境界なので PR_GATE_GH で偽物に差し替える。偽物は FAKE_GH_STATE の JSON を読んで応答する。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "pr-gate.py"
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
state = json.load(open(os.environ["FAKE_GH_STATE"]))
args = sys.argv[1:]
state.setdefault("calls", []).append(args)
json.dump(state, open(os.environ["FAKE_GH_STATE"], "w"))
if state.get("fail"):
    print("HTTP 404", file=sys.stderr); sys.exit(1)
if args[:2] == ["api", "user"]:
    print(state["login"])
elif args[:2] == ["pr", "view"]:
    if args[2].isdigit() and args[2] != str(state["pr"]["number"]):
        print("no pull requests found", file=sys.stderr); sys.exit(1)
    print(json.dumps(state["pr"]))
elif args[:2] == ["pr", "list"]:
    print(json.dumps(state.get("prs", [])))
elif args[0] == "api" and "/branches/" in args[1]:
    print(state["branch_sha"])
else:
    print("unexpected: " + " ".join(args), file=sys.stderr); sys.exit(2)
'''

failures: list[str] = []


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Env:
    def __init__(self, root: Path):
        self.root = root
        self.repo = root / "repo"
        self.repo.mkdir()
        sh(self.repo, "git", "init", "-q", "-b", "feature/x")
        sh(self.repo, "git", "config", "user.email", "t@example.com")
        sh(self.repo, "git", "config", "user.name", "t")
        sh(self.repo, "git", "config", "commit.gpgsign", "false")
        sh(self.repo, "git", "remote", "add", "origin", "git@github.com:DAS-dena/Sample.git")
        (self.repo / "a.txt").write_text("1\n")
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-q", "-m", "init")
        self.body = root / "body.md"
        self.body.write_text("## 概要\r\nやったこと  \n")
        fake = root / "gh"
        fake.write_text(FAKE_GH)
        fake.chmod(0o755)
        self.state = root / "gh.json"
        self.env = {**os.environ, "PR_GATE_GH": str(fake), "PR_GATE_STATE_DIR": str(root / "state"),
                    "FAKE_GH_STATE": str(self.state)}
        self.set_gh(login="me")

    @property
    def head(self) -> str:
        return sh(self.repo, "git", "rev-parse", "HEAD")

    def set_gh(self, **state) -> None:
        self.state.write_text(json.dumps(state))

    def gh_calls(self) -> list:
        return json.loads(self.state.read_text()).get("calls", [])

    def commit(self) -> None:
        (self.repo / "a.txt").write_text(self.head + "\n")
        sh(self.repo, "git", "commit", "-q", "-am", "next")

    def hook(self, tool: str, tool_input: dict) -> str | None:
        data = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "cwd": str(self.repo), "session_id": "s"}
        done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True,
                              text=True, env=self.env)
        if done.returncode != 0:
            raise AssertionError(f"hook crashed: {done.stderr}")
        if not done.stdout.strip():
            return None
        output = json.loads(done.stdout)["hookSpecificOutput"]
        if output.get("hookEventName") != "PreToolUse" or output.get("permissionDecision") != "deny":
            raise AssertionError(f"hook の出力が拒否の形でない: {output}")
        return output["permissionDecisionReason"]

    def bash(self, command: str) -> str | None:
        return self.hook("Bash", {"command": command})

    def record(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HOOK), "record", *args], cwd=self.repo, capture_output=True,
                              text=True, env=self.env)


def expect(name: str, reason: str | None, denied: bool, contains: str = "") -> None:
    if denied != (reason is not None) or (denied and contains and contains not in reason):
        failures.append(f"{name}: denied={reason is not None} reason={reason!r}")
    else:
        print(f"ok  {name}")


def remote_pr(env: Env, body: str, **extra) -> dict:
    return {"number": 7, "url": "https://github.com/DAS-dena/Sample/pull/7", "author": {"login": "me"},
            "headRefOid": env.head, "baseRefName": "develop", "title": "feat: x", "body": body,
            "isDraft": True, "statusCheckRollup": [], **extra}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        env = Env(Path(tmp))
        create = f'gh pr create --draft --base develop --title "feat: x" --body-file {env.body}'
        record_a = ("--stage", "A", "--base", "develop", "--title", "feat: x", "--body-file", str(env.body), "--open", "0")

        expect("PR と無関係なコマンドは通す", env.bash("ls -la"), False)
        expect("コミットメッセージに書いた PR の操作は通す",
               env.bash('git commit -m "gh pr create を直す"'), False)
        expect("heredoc の本文の PR の操作は通す",
               env.bash("cat > /tmp/x.sh <<'EOF'\ngh pr create --base develop\nEOF"), False)
        expect("区切りに - を含む heredoc の本文の PR の操作も通す",
               env.bash("cat > /tmp/x.md <<'END-MSG'\ngh pr ready 7\nEND-MSG"), False)
        expect("Draft でない作成は拒否", env.bash(create.replace("--draft ", "")), True, "Draft")
        expect("--draft=false の作成は拒否", env.bash(create.replace("--draft ", "--draft=false ")), True, "Draft")
        expect("--fill は拒否", env.bash("gh pr create --draft --fill"), True, "--fill")
        expect("作成と同時のレビュー依頼は拒否", env.bash(create + " --reviewer someone"), True, "レビュー")
        expect("--base の無い作成は拒否", env.bash(f'gh pr create --draft --title t --body-file {env.body}'), True,
               "--base")
        expect("本文のコマンド置換は拒否", env.bash('gh pr create --draft --base develop --title t --body "$(cat b)"'),
               True, "コマンド置換")
        env.set_gh(login="me", branch_sha=env.head)
        expect("記録の無い作成は拒否", env.bash(create), True, "記録が無い")

        done = env.record(*record_a[:-1], "2")
        expect("指摘が残っていれば記録しない", "refused" if done.returncode else None, True)
        done = env.record(*record_a)
        expect("A を記録できる", done.stderr or None, False)
        expect("記録と一致する作成は通す", env.bash(create), False)
        env.record("--stage", "A", "--base", "develop", "--title", "fix #12", "--body-file", str(env.body), "--open", "0")
        expect("タイトルの # はコメントにしない",
               env.bash(f'gh pr create --draft --base develop --title "fix #12" --body-file {env.body} # 作成'), False)
        env.record(*record_a)
        expect("バックスラッシュで改行した作成も通す",
               env.bash(f'gh pr create --draft \\\n  --base develop \\\n  --title "feat: x" \\\n  --body-file {env.body}'),
               False)
        expect("cd してからの作成も同じリポジトリで判定する",
               env.hook("Bash", {"command": f"cd {env.repo} && {create}"}), False)
        expect("base が違えば拒否", env.bash(create.replace("develop", "main")), True, "base")
        expect("タイトルが違えば拒否", env.bash(create.replace("feat: x", "feat: y")), True, "タイトル")
        other_body = env.root / "other.md"
        other_body.write_text("## 概要\n別の本文\n")
        expect("本文が違えば拒否", env.bash(create.replace(str(env.body), str(other_body))), True, "本文")
        binary_body = env.root / "binary.md"
        binary_body.write_bytes(b"\xff\xfe\x00broken")
        expect("UTF-8 でない本文は拒否", env.bash(create.replace(str(env.body), str(binary_body))), True, "読めない")
        env.set_gh(login="me", branch_sha="1" * 40)
        expect("GitHub 上の head が記録と違えば拒否（未 push の commit）", env.bash(create), True, "記録が無い")
        expect("fork の head は拒否", env.bash(create + " --head me:feature/x"), True, "fork")
        env.set_gh(login="me", branch_sha=env.head)
        env.commit()
        env.set_gh(login="me", branch_sha=env.head)
        expect("記録の後にコミットしたら拒否", env.bash(create), True, "記録が無い")

        # push
        open_pr = [{"number": 7, "author": {"login": "me"}, "baseRefName": "develop"}]
        env.set_gh(login="me", prs=open_pr)
        expect("自分の open な PR のブランチへの記録の無い push は拒否", env.bash("git push origin HEAD"), True, "#7")
        expect("git -c を前に置いた push も判定する", env.bash("git -c core.quotepath=false push origin HEAD"), True, "#7")
        expect("--tags とブランチを一緒に送る push も判定する", env.bash("git push origin HEAD --tags"), True, "#7")
        expect("--all の push は拒否", env.bash("git push --all origin"), True, "名指し")
        expect("`:` の push は拒否", env.bash("git push origin :"), True, "名指し")
        env.record(*record_a)
        expect("記録した SHA の push は通す", env.bash("git push"), False)
        expect("git -C での push も判定する", env.hook("Bash", {"command": f"git -C {env.repo} push -u origin feature/x"}),
               False)
        expect("コメント付きの push は通す", env.bash("git push origin HEAD # CI fix"), False)
        expect("ファイルを戻す checkout の後の push は通す", env.bash("git checkout -- a.txt && git push origin HEAD"), False)
        env.set_gh(login="me", prs=open_pr, branch_sha=env.head)
        expect("同じ呼び出しで push してからの作成は拒否", env.bash(f"git push -u origin HEAD && {create}"), True,
               "別の呼び出し")
        env.set_gh(login="me", prs=open_pr)
        expect("同じ呼び出しで commit してからの push は拒否",
               env.bash("git commit --allow-empty -m x && git push origin HEAD"), True, "別の呼び出し")
        expect("同じ呼び出しで pull してからの push は拒否",
               env.bash("git pull --rebase --autostash && git push"), True, "別の呼び出し")
        env.set_gh(login="me", prs=[{"number": 8, "author": {"login": "app/dependabot"}, "baseRefName": "develop"}])
        env.commit()
        expect("他人の PR のブランチへの push は通す", env.bash("git push origin feature/x"), False)
        env.set_gh(login="me", prs=[])
        expect("PR の無いブランチへの push は通す", env.bash("git push origin feature/x"), False)
        env.set_gh(fail=True)
        expect("main への push は gh を呼ばずに通す", env.bash("git push origin HEAD:main"), False)
        expect("commit してからの main への push も通す", env.bash("git commit -am x && git push origin HEAD:main"), False)
        expect("main への push で gh を呼んでいない", None if not env.gh_calls() else "called", False)
        expect("gh が失敗したら拒否", env.bash("git push origin feature/x"), True, "判定できない")
        expect("タグだけの push は通す", env.bash("git push origin --tags"), False)

        # ready・edit
        env.commit()
        jira_body = "## 概要\nやったこと\n\n[DASDEV-12]: https://dena0.atlassian.net/browse/DASDEV-12?atlOrigin=abc"
        env.set_gh(login="me", pr=remote_pr(env, jira_body))
        expect("B の無い Ready は拒否", env.bash("gh pr ready 7"), True, "確認 B")
        expect("-R を前に置いた Ready も判定する", env.bash("gh -R DAS-dena/Sample pr ready 7"), True, "確認 B")
        expect("絶対パスの gh の Ready も判定する", env.bash("/opt/homebrew/bin/gh pr ready 7"), True, "確認 B")
        expect("--undo=false の Ready は判定する", env.bash("gh pr ready 7 --undo=false"), True, "確認 B")
        expect("B の無いレビュー依頼は拒否", env.bash("gh pr edit 7 --add-reviewer someone"), True, "確認 B")
        expect("本文の更新とレビュー依頼の同時実行は拒否",
               env.bash(f"gh pr edit 7 --body-file {env.body} --add-reviewer someone"), True, "分けて")
        expect("A の無い本文の更新は拒否", env.bash(f"gh pr edit 7 --body-file {other_body}"), True, "確認 A")
        expect("短いオプションに続けて書いた本文の更新も判定する", env.bash("gh pr edit 7 -bnew-body"), True, "確認 A")
        env.record(*record_a)
        expect("A と一致する本文の更新は通す", env.bash(f"gh pr edit 7 --body-file {env.body}"), False)
        expect("Jira が足した行と改行・行末の空白の差は本文の違いにしない",
               env.bash('gh pr edit 7 --title "feat: x"'), False)
        env.set_gh(login="me", pr=remote_pr(env, "## 概要\nやったこと\n\n[DASDEV-12]: https://evil.invalid/?atlOrigin=2"))
        expect("Atlassian 以外への Jira 風の行は本文の違いにする", env.bash('gh pr edit 7 --title "feat: x"'), True, "本文")
        env.set_gh(login="me", pr=remote_pr(env, jira_body))
        expect("ラベルだけの更新は通す", env.bash("gh pr edit 7 --add-label bug"), False)
        expect("添付だけの更新は通す", env.bash("gh pr edit 7 --attach ./shot.png"), False)
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=[
            {"name": "test", "status": "IN_PROGRESS", "conclusion": ""}]))
        done = env.record("--stage", "B", "--pr", "DAS-dena/Sample#7", "--open", "0")
        expect("CI が終わっていなければ B を記録しない", "refused" if done.returncode else None, True)
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=[
            {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]))
        done = env.record("--stage", "B", "--pr", "DAS-dena/Sample#7", "--open", "0")
        expect("B を記録できる", done.stderr or None, False)
        expect("B と一致する Ready は通す", env.bash("gh pr ready 7"), False)
        expect("B と一致するレビュー依頼は通す", env.bash("gh pr edit 7 --add-reviewer someone"), False)
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=[
            {"name": "test", "status": "IN_PROGRESS", "conclusion": ""}]))
        expect("B の後に CI が走り直したら Ready は拒否", env.bash("gh pr ready 7"), True, "結論")
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=[
            {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE"}]))
        expect("B の後に CI の結論が変わったら Ready は拒否", env.bash("gh pr ready 7"), True, "結論が変わった")
        same_name = [{"name": "test", "workflowName": "unit", "status": "COMPLETED", "conclusion": "SUCCESS"},
                     {"name": "test", "workflowName": "integration", "status": "COMPLETED", "conclusion": "SUCCESS"}]
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=same_name))
        env.record("--stage", "B", "--pr", "DAS-dena/Sample#7", "--open", "0")
        expect("同名の job が複数でも B と一致する Ready は通す", env.bash("gh pr ready 7"), False)
        env.set_gh(login="me", pr=remote_pr(env, jira_body, statusCheckRollup=[
            {**same_name[0], "conclusion": "FAILURE"}, same_name[1]]))
        expect("同名の job の片方の結論が変わったら Ready は拒否", env.bash("gh pr ready 7"), True, "結論が変わった")
        env.set_gh(login="me", pr=remote_pr(env, jira_body + "\n追記"))
        expect("B の後に本文を変えたら Ready は拒否", env.bash("gh pr ready 7"), True, "本文")
        env.set_gh(login="me", pr={**remote_pr(env, ""), "number": 9, "author": {"login": "app/dependabot"}})
        expect("他人の PR の Ready は通す", env.bash("gh pr ready 9"), False)
        expect("他人の PR の update-branch は通す", env.bash("gh pr update-branch 9"), False)
        expect("Draft に戻すのは通す", env.bash("gh pr ready 7 --undo"), False)

        # gh api
        env.set_gh(login="me", pr=remote_pr(env, jira_body))
        expect("自分の PR の update-branch は拒否", env.bash("gh pr update-branch 7"), True, "update-branch")
        expect("gh api での PR の更新は拒否", env.bash("gh api -X PATCH repos/DAS-dena/Sample/pulls/7 -f body=x"), True,
               "gh api")
        expect("絶対 URL の gh api での PR の更新も拒否",
               env.bash("gh api -X PATCH https://api.github.com/repos/DAS-dena/Sample/pulls/7 -f body=x"), True, "gh api")
        expect("gh api でのレビュー依頼は拒否",
               env.bash("gh api repos/DAS-dena/Sample/pulls/7/requested_reviewers -f 'reviewers[]=a'"), True, "gh api")
        expect("gh api での PR への返信は通す",
               env.bash("gh api repos/DAS-dena/Sample/pulls/7/comments/1/replies -f body=x"), False)
        expect("gh api での PR の読み取りは通す", env.bash("gh api repos/DAS-dena/Sample/pulls/7"), False)
        expect("GraphQL の Ready は拒否",
               env.bash("gh api graphql -f query='mutation { markPullRequestReadyForReview(input:{}) { clientMutationId } }'"),
               True, "GraphQL")
        expect("GraphQL の requestReviewsByLogin は拒否",
               env.bash("gh api graphql -f query='mutation { requestReviewsByLogin(input:{}) { clientMutationId } }'"),
               True, "GraphQL")
        query_file = env.root / "viewer.json"
        query_file.write_text('{"query":"query { viewer { login } }"}')
        expect("--input の読み取りの GraphQL は通す", env.bash(f"gh api graphql --input {query_file}"), False)
        mutation_file = env.root / "ready.json"
        mutation_file.write_text('{"query":"mutation { markPullRequestReadyForReview(input:{}) { clientMutationId } }"}')
        expect("--input の Ready の GraphQL は拒否", env.bash(f"gh api graphql --input {mutation_file}"), True, "GraphQL")

        # MCP
        mcp_create = {"owner": "DAS-dena", "repo": "Sample", "head": "feature/x", "base": "develop",
                      "title": "feat: x", "body": env.body.read_text()}
        env.set_gh(login="me", branch_sha=env.head)
        expect("MCP の Draft でない作成は拒否", env.hook("mcp__github-dena__create_pull_request", mcp_create), True,
               "Draft")
        expect("MCP の記録と一致する作成は通す",
               env.hook("mcp__github-dena__create_pull_request", {**mcp_create, "draft": True}), False)
        env.set_gh(login="me", branch_sha="0" * 40)
        expect("MCP の記録の無い head の作成は拒否",
               env.hook("mcp__github-personal__create_pull_request", {**mcp_create, "draft": True}), True, "記録が無い")
        env.set_gh(login="me", pr=remote_pr(env, jira_body + "\n追記"))
        expect("MCP の B の無い Ready は拒否",
               env.hook("mcp__github-dena__update_pull_request",
                        {"owner": "DAS-dena", "repo": "Sample", "pullNumber": 7, "draft": False}), True, "確認 B")
        expect("下線を含む名前の MCP の Ready も判定する",
               env.hook("mcp__github_test__update_pull_request",
                        {"owner": "DAS-dena", "repo": "Sample", "pullNumber": 7, "draft": False}), True, "確認 B")
        expect("MCP の update_pull_request_branch は拒否",
               env.hook("mcp__github-dena__update_pull_request_branch",
                        {"owner": "DAS-dena", "repo": "Sample", "pullNumber": 7}), True, "update_pull_request_branch")
        expect("ほかの MCP の tool は通す", env.hook("mcp__github-dena__get_me", {}), False)

        # リダイレクト
        env.commit()
        env.set_gh(login="me", prs=open_pr)
        expect("2>&1 を付けた記録の無い push は拒否", env.bash("git push -u origin feature/x 2>&1 | tail -3"), True, "#7")
        expect("2>/dev/null を付けた記録の無い push は拒否", env.bash("git push origin HEAD 2>/dev/null"), True, "#7")
        expect("&>/dev/null を付けた記録の無い push は拒否", env.bash("git push origin HEAD &>/dev/null"), True, "#7")
        expect("> ファイル 2>&1 を付けた記録の無い push は拒否",
               env.bash("git push origin HEAD > /tmp/push.log 2>&1"), True, "#7")
        expect(">&2 を付けた記録の無い push は拒否", env.bash("git push origin HEAD >&2"), True, "#7")
        expect("引用符で囲んだリダイレクト先の記録の無い push は拒否", env.bash('git push origin HEAD >>"/tmp/a b.log"'),
               True, "#7")
        env.record(*record_a)
        expect("2>&1 を付けた記録した SHA の push は通す", env.bash("git push -u origin feature/x 2>&1 | tail -3"), False)
        expect("2>/dev/null を付けた push は通す", env.bash("git push origin HEAD 2>/dev/null"), False)
        expect("&>/dev/null を付けた push は通す", env.bash("git push origin HEAD &>/dev/null"), False)
        expect("> ファイル 2>&1 を付けた push は通す", env.bash("git push origin HEAD > /tmp/push.log 2>&1"), False)
        expect(">&2 を付けた push は通す", env.bash("git push origin HEAD >&2"), False)
        expect("引用符で囲んだリダイレクト先も外す", env.bash('git push origin HEAD >>"/tmp/a b.log"'), False)
        env.set_gh(login="me", pr=remote_pr(env, jira_body))
        expect("2>&1 を付けた B の無い Ready は拒否", env.bash("gh pr ready 7 2>&1"), True, "確認 B")
        env.record("--stage", "A", "--base", "develop", "--title", "a > b", "--body-file", str(env.body), "--open", "0")
        env.set_gh(login="me", branch_sha=env.head)
        expect("引用符の中の > は外さない",
               env.bash(f'gh pr create --draft --base develop --title "a > b" --body-file {env.body} 2>&1'), False)

        # 判定の時点で無い作業ディレクトリ
        env.record(*record_a)
        env.set_gh(login="me", pr=remote_pr(env, jira_body), prs=open_pr)
        missing = env.root / "not-yet" / "wt"
        expect("無い cwd でも --repo 付きの A と一致する更新は通す",
               env.bash(f"cd {missing} && gh pr edit 7 --repo DAS-dena/Sample --body-file {env.body}"), False)
        expect("無い cwd でも --repo 付きの A と違う更新は拒否",
               env.bash(f"cd {missing} && gh pr edit 7 --repo DAS-dena/Sample --body-file {other_body}"), True, "確認 A")
        expect("無い cwd でも --repo 付きの B の無い Ready は拒否",
               env.bash(f"cd {missing} && gh pr ready 7 --repo DAS-dena/Sample"), True, "確認 B")
        expect("無い cwd での --repo の無い更新は拒否",
               env.bash(f"cd {missing} && gh pr edit 7 --body-file {env.body}"), True, "判定の時点では無い")
        expect("無い cwd での push は拒否", env.bash(f"cd {missing} && git push origin HEAD"), True, "判定の時点では無い")

        # 同じ呼び出しで代入した変数
        expect("代入した変数の本文の A と一致する更新は通す",
               env.bash(f"PRG_B={env.body}; gh pr edit 7 --body-file $PRG_B"), False)
        expect("引用符で囲んだ変数も展開する", env.bash(f'PRG_B={env.body}; gh pr edit 7 --body-file "$PRG_B"'), False)
        expect("${} の変数も展開する", env.bash(f"PRG_B={env.body} && gh pr edit 7 --body-file ${{PRG_B}}"), False)
        expect("export した変数も展開する", env.bash(f"export PRG_B={env.body}; gh pr edit 7 --body-file $PRG_B"), False)
        expect("変数を使った代入も展開する",
               env.bash(f"PRG_D={env.root}; PRG_B=$PRG_D/body.md; gh pr edit 7 --body-file $PRG_B"), False)
        expect("代入した変数の本文が A と違えば拒否",
               env.bash(f"PRG_B={other_body}; gh pr edit 7 --body-file $PRG_B"), True, "確認 A")
        expect("未定義の変数の本文は拒否", env.bash("gh pr edit 7 --body-file $PRG_UNDEFINED"), True, "変数")
        expect("前置きの代入は同じコマンドの引数に効かない",
               env.bash(f"PRG_B={env.body} gh pr edit 7 --body-file $PRG_B"), True, "変数")
        expect("コマンド置換を代入した変数は拒否", env.bash("PRG_B=`mktemp`; gh pr edit 7 --body-file $PRG_B"), True,
               "変数")
        expect("単引用符の中の変数は展開しない", env.bash("PRG_T='feat: x'; gh pr edit 7 --title '$PRG_T'"), True, "タイトル")
        expect("\\$ の変数は展開しない", env.bash("PRG_T='feat: x'; gh pr edit 7 --title \\$PRG_T"), True, "タイトル")
        expect("実行されないことがある代入の後の変数は拒否",
               env.bash(f'PRG_B={other_body}; test -f "$PRG_B" || PRG_B={env.body}; gh pr edit 7 --body-file "$PRG_B"'),
               True, "変数")
        expect("export の右辺は同じ export の前の代入を見ない",
               env.bash('PRG_A=other; export PRG_A="feat: x" PRG_T=$PRG_A; gh pr edit 7 --title "$PRG_T"'), True,
               "タイトル")
        expect("実行されない複数行の if の中の代入は使わない",
               env.bash('PRG_T=other\nif false; then\n  PRG_T="feat: x"\nfi\ngh pr edit 7 --title "$PRG_T"'), True)
        expect("+= で更新した変数は前の値で照合しない",
               env.bash('PRG_T="feat: x"; PRG_T+=" more"; gh pr edit 7 --title "$PRG_T"'), True)
        expect("引用符の無い変数は語に分かれる（--title feat: と PR x になる）",
               env.bash('PRG_T="feat: x"; gh pr edit --title $PRG_T'), True)
        expect("引用した変数の後に続けた文字を変数名に含めない",
               env.bash('PRG_T=other; PRG_Tsuffix="feat: x"; gh pr edit 7 --title "$PRG_T"suffix'), True)

        # 同じ呼び出しの record
        record_cmd = f"python3 {HOOK} record --stage A --base develop --title 'feat: x' --open 0 --body-file"
        expect("同じ呼び出しで record してからの記録の無い更新は、別の呼び出しを求めて拒否",
               env.bash(f"{record_cmd} {other_body} && gh pr edit 7 --body-file {other_body}"), True, "別の呼び出し")
        expect("同じ呼び出しで record してからでも、既に記録と一致する更新は通す",
               env.bash(f"{record_cmd} {env.body} && gh pr edit 7 --body-file {env.body}"), False)
        env.set_gh(login="me", branch_sha=env.head)
        expect("引数の pr-gate.py と record は record の実行とみなさない",
               env.bash("gh pr create --head feature/x --base develop --title pr-gate.py --body record"), True, "Draft")

        # 引用符の中の演算子の文字と $
        env.set_gh(login="me", pr=remote_pr(env, ""))
        empty_body = env.root / "empty.md"
        empty_body.write_text("")
        env.record("--stage", "A", "--base", "develop", "--title", "feat: x", "--body-file", str(empty_body), "--open", "0")
        expect("引用符の中の ); は演算子にしない（本文とレビュー依頼の同時実行）",
               env.bash("gh pr edit 7 --body ');' --add-reviewer someone"), True)
        env.record("--stage", "A", "--base", "develop", "--title", "fix $PATH", "--body-file", str(empty_body), "--open",
                   "0")
        expect("単引用符の中の $ は字義どおりに照合する", env.bash("gh pr edit 7 --title 'fix $PATH'"), False)

    for failure in failures:
        print(f"NG  {failure}")
    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
