#!/usr/bin/env python3
"""pr-gate.py の判定を、一時の git リポジトリと偽の gh で確かめる。実行: python3 hooks/tests/test_pr_gate.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "pr-gate.py"
SLUG = "example-org/sample"
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
state = json.load(open(os.environ["FAKE_GH_STATE"]))
args = sys.argv[1:]
if state.get("down"): sys.exit("network error")
if args[:2] == ["api", "user"]: print("me")
elif args[0] == "api" and "/branches/" in args[1]:
    sha = state["branches"].get(args[1].split("/branches/")[1])
    print(sha) if sha else sys.exit("Not Found")
elif args[:2] == ["pr", "view"]:
    print(json.dumps(state["pr"])) if args[2] in ("7", state["pr"]["url"], "--json", "--repo") else sys.exit("no PR")
elif args[:2] == ["pr", "list"]:
    pr = state["pr"]
    print(json.dumps([{**pr, "number": 7}] if state["open"] and args[args.index("--head") + 1] == "feature" else []))
else: sys.exit("unexpected " + " ".join(args))
"""


class PrGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.repo, self.other = root / "repo", root / "other"
        for path in (self.repo, self.other):
            path.mkdir()
            self.git(path, "init", "-q", "-b", "feature")
            self.git(path, "remote", "add", "origin", f"git@github.com:{SLUG}.git")
            self.git(path, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(self.other, "checkout", "-q", "-b", "no-pr")
        self.sha = self.git(self.repo, "rev-parse", "HEAD")
        self.body = root / "body.md"
        self.body.write_text("本文\n")
        gh = root / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.state = {"branches": {"feature": self.sha}, "open": True, "pr": {
            "url": f"https://github.com/{SLUG}/pull/7", "author": {"login": "me"}, "headRefOid": self.sha,
            "baseRefName": "main", "title": "題", "body": "本文",
            "statusCheckRollup": [{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]}}
        self.env = {**os.environ, "PR_GATE_GH": str(gh), "PR_GATE_STATE_DIR": str(root / "state"),
                    "FAKE_GH_STATE": str(root / "gh.json")}
        self.create = f"gh pr create --draft --base main --title 題 --body-file {self.body}"

    def git(self, cwd, *args):
        config = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", *config, "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()

    def call(self, *args, stdin=""):
        Path(self.env["FAKE_GH_STATE"]).write_text(json.dumps(self.state))
        return subprocess.run([sys.executable, str(HOOK), *args], input=stdin, capture_output=True, text=True,
                              env=self.env, cwd=self.repo)

    def record(self, stage):
        what = ["--pr", f"{SLUG}#7"] if stage == "B" else ["--base", "origin/main", "--title", "題", "--body-file", str(self.body)]
        done = self.call("record", "--stage", stage, *what, "--open", "0")
        self.assertEqual(done.returncode, 0, done.stderr)

    def tool(self, name, tool_input, cwd=None):
        done = self.call(stdin=json.dumps({"tool_name": name, "tool_input": tool_input, "cwd": str(cwd or self.repo)}))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        output = json.loads(done.stdout) if done.stdout else {}
        self.assertNotIn("systemMessage", output)
        return output.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    def denied(self, command, *words, cwd=None):
        reason = self.tool("Bash", {"command": command}, cwd)
        self.assertTrue(reason, f"通した: {command}")
        for word in words:
            self.assertIn(word, reason, command)

    def passed(self, command, cwd=None):
        self.assertEqual(self.tool("Bash", {"command": command}, cwd), "", command)

    def test_読み取りと無関係なコマンドは展開があっても通す(self):
        for command in (
            f"GH_TOKEN=$(gh auth token) gh api repos/{SLUG}/pulls/7 --jq '.title'",
            f"export T=$(gh auth token); gh api 'repos/{SLUG}/issues?state=all'; echo \"$T\"",
            "for n in 1 2; do gh pr view $n --json title; gh pr checks \"$n\"; done",
            "git commit -m 'gh pr ready と git push の説明'",
            "cat <<'EOF' > x.md\ngh pr ready 7\ngit push origin feature\nEOF",
            "echo \"gh pr create は it's\" 'unclosed",
            "git stash push -m \"$X\"", "gh pr create --help", "git push --dry-run",
            f"gh api -X POST repos/{SLUG}/pulls/7/comments/1/replies -f body=x",
        ):
            self.passed(command)

    def test_対象を決められない操作は通す(self):
        for command in ("gh pr ready $N", "gh pr ready \"$(cat n)\"", "git push origin $(git branch --show-current)",
                        "gh -R \"$R\" pr ready 7", "gh pr create $ARGS", "gh pr create --title $(cat t) --draft",
                        "cd \"$D\" && git push", "git -C \"$D\" push", "cd /nonexistent && git push",
                        "git checkout feature && git push", "true && cd ../other && git push"):
            self.passed(command)

    def test_記録の無い作成は書き方によらず拒否する(self):
        for command in (self.create, f"cd {self.repo} && {self.create}", self.create.replace(" --", " \\\n  --"),
                        "gh pr create --draft --base main --title 題 --body \"$(cat <<'EOF'\n本文\nEOF\n)\"",
                        "gh pr create --draft --base \"$B\" --title \"$T\" --body-file \"$F\"",
                        f"git push -u origin feature && {self.create}", f"if true; then {self.create}; fi",
                        f"X=$(date); {self.create} 2>&1 | tail -1"):
            self.denied(command, "確認 A の記録が無い")

    def test_記録のある作成は通し_食い違いは拒否する(self):
        self.record("A")
        self.passed(self.create)
        self.passed("gh pr create --draft --base main --title 題 --body \"$(cat body.md)\"")
        self.denied(self.create.replace("題", "別の題"), "タイトル")
        self.denied(self.create.replace("main", "develop"), "base")
        self.body.write_text("変えた本文")
        self.denied(self.create, "本文")
        self.passed(f"printf x > {self.body}; {self.create}")

    def test_Draft_でない作成は拒否する(self):
        self.record("A")
        self.denied(self.create.replace(" --draft", ""), "Draft")
        self.denied("gh pr create --title \"$T\" --body \"$B\"", "Draft")
        self.denied(self.create.replace("--draft", "--draft=false"), "Draft")
        self.denied("gh pr create --draft --fill", "--fill")
        self.denied(self.create + " --reviewer a", "レビュー")

    def test_open_な_PR_があるブランチへの_push(self):
        pushes = ("git push", "git push origin feature", "git push origin HEAD:refs/heads/feature",
                  f"git -C {self.repo} push -f", f"cd {self.other}; cd {self.repo} && git push")
        for command in pushes:
            self.denied(command, "PR #7", "確認 A の記録が無い")
        self.record("A")
        for command in pushes:
            self.passed(command)
        self.denied("git add -A && git commit -m \"$M\" && git push", "新しいコミット")
        self.passed(f"git -C {self.other} commit -m x; git push")
        self.passed("git push", cwd=self.other)
        self.passed("git push origin feature:main")
        self.passed("git push origin :feature")

    def test_同じ呼び出しで記録した操作は通す(self):
        record = f"python3 ~/.claude/hooks/pr-gate.py record --stage A --base main --title 題 --body-file {self.body} --open 0"
        self.passed(f"{record} && {self.create}")
        self.denied(f"echo pr-gate.py record; {self.create}", "確認 A")

    def test_Ready_とレビュー依頼(self):
        commands = ("gh pr ready 7", f"gh pr ready 7 -R {SLUG}", f"gh -R {SLUG} pr ready 7", f"gh pr -R{SLUG} ready 7",
                    f"gh pr ready https://github.com/{SLUG}/pull/7", "gh pr edit 7 --add-reviewer a")
        for command in commands:
            self.denied(command, "確認 B の記録が無い")
        self.record("B")
        for command in commands:
            self.passed(command)
        check = self.state["pr"]["statusCheckRollup"]
        check.append({"context": "bot", "state": "SUCCESS"})
        self.passed("gh pr ready 7")
        check[0]["conclusion"] = "FAILURE"
        self.denied("gh pr ready 7", "CI が失敗した")
        check[0].update(status="IN_PROGRESS", conclusion="")
        self.denied("gh pr ready 7", "結論に達していない")
        self.passed("gh pr ready 7 --undo")

    def test_本文とタイトルの更新(self):
        edit = f"gh pr edit 7 --body-file {self.body}"
        self.denied(edit, "確認 A")
        self.denied("gh pr edit 7 --body \"$B\"", "確認 A の記録が無い")
        self.passed("gh pr edit 7 --add-label x")
        self.record("A")
        self.passed(edit)
        self.passed("gh pr edit 7 --body \"$B\"")
        self.denied("gh pr edit 7 --title 別", "タイトル")
        self.denied(edit + " --add-reviewer a", "分けて")

    def test_他人の_PR_と_gh_の失敗は通す(self):
        self.state["pr"]["author"]["login"] = "someone"
        for command in ("gh pr ready 7", "gh pr edit 7 --title x", "gh pr update-branch 7", "git push"):
            self.passed(command)
        self.state["down"] = True
        for command in ("gh pr ready 7", self.create, "git push"):
            self.passed(command)

    def test_常に拒否する操作(self):
        self.denied("gh pr update-branch 7", "ローカル")
        for command in (f"gh api -X PATCH repos/{SLUG}/pulls/7 -f body=x", "gh api -X PATCH \"repos/$R/pulls/$N\" -f title=x",
                        f"gh api repos/{SLUG}/pulls/7/requested_reviewers -f 'reviewers[]=a'"):
            self.denied(command, "gh api")
        self.denied("gh api graphql -f query='mutation { markPullRequestReadyForReview(input: {}) { x } }'", "GraphQL")

    def test_1_つ目を判定できなくても_2_つ目は判定する(self):
        self.denied("gh pr ready $N; gh pr ready 7", "確認 B")

    def test_MCP(self):
        prefix = "mcp__github-x__"
        base = {"owner": "example-org", "repo": "Sample"}
        create = {**base, "head": "feature", "base": "main", "title": "題", "body": "本文"}
        update = {**base, "pullNumber": 7}
        self.assertIn("Draft", self.tool(prefix + "create_pull_request", create))
        self.assertIn("確認 A", self.tool(prefix + "create_pull_request", {**create, "draft": True}))
        self.assertIn("確認 B", self.tool(prefix + "update_pull_request", {**update, "draft": False}))
        self.assertIn("ローカル", self.tool(prefix + "update_pull_request_branch", update))
        self.record("A")
        self.record("B")
        self.assertEqual("", self.tool(prefix + "create_pull_request", {**create, "draft": True}))
        self.assertEqual("", self.tool(prefix + "update_pull_request", {**update, "draft": False}))
        self.assertIn("タイトル", self.tool(prefix + "update_pull_request", {**update, "title": "別"}))
        self.assertEqual("", self.tool(prefix + "get_me", {}))


if __name__ == "__main__":
    unittest.main()
