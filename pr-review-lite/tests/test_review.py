import base64
import contextlib
from datetime import datetime, timezone
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kit"))
import review


PAYMENT_FILE = {
    "filename": "store/payments/charge.py", "additions": 1, "deletions": 1,
    "patch": "@@ -6 +6 @@\n-    if old:\n+    if new:",
}
UI_FILE = {**PAYMENT_FILE, "filename": "static/button.css"}
GOOD = {"grade": "green", "reason_ko": "변경과 맞아요.", "reason_en": "Matches the change."}
MODEL_REVIEW = {
    "intent": "Allow smaller orders", "architecture": "Changes checkout",
    "assessments": dict.fromkeys(("intent", "architecture", "tests"), GOOD),
    "comments": [{"path": PAYMENT_FILE["filename"], "line": 6, "body": "Check equality.", "severity": "blocking"}],
}
PR = {
    "number": 2, "title": "Payment change", "body": "Allow smaller orders",
    "state": "open", "draft": False, "changed_files": 1, "labels": [],
    "base": {"sha": "base"}, "head": {"sha": "head"}, "files": [PAYMENT_FILE],
}


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.links = []
        self.network_sources = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if "id" in props:
            self.ids.add(props["id"])
        if "href" in props:
            self.links.append(props["href"])
        if "src" in props and "://" in props["src"]:
            self.network_sources.append(props["src"])


class ReviewTests(unittest.TestCase):
    def test_three_grades(self):
        self.assertEqual(review.score([UI_FILE])["score"], 8)
        self.assertEqual(review.score([UI_FILE])["grade"], "low")
        regular_code = {**UI_FILE, "filename": "store/orders.py"}
        self.assertEqual(review.score([regular_code])["grade"], "medium")
        self.assertEqual(review.score([PAYMENT_FILE])["score"], 72)
        self.assertEqual(review.score([PAYMENT_FILE])["grade"], "high")

    def test_renamed_sensitive_path_contributes(self):
        moved = {**UI_FILE, "previous_filename": PAYMENT_FILE["filename"]}
        self.assertEqual(review.score([moved])["grade"], "high")

    def test_partial_patch_is_called_out_and_model_skipped(self):
        incomplete = {**UI_FILE, "additions": 3}
        self.assertEqual(review.score([incomplete])["grade"], "medium")
        with patch.object(review, "urlopen") as request:
            with self.assertRaises(ValueError):
                review.codex({**PR, "files": [incomplete]}, "fixture", "fixture", "Korean")
            request.assert_not_called()

    def test_inline_comments_are_unique_added_lines(self):
        entry = MODEL_REVIEW["comments"][0]
        result = review.validate_review(
            {**MODEL_REVIEW, "comments": [
                {**entry, "line": 7, "severity": "minor"},
                {**entry, "path": "other.py", "severity": "suggestion"},
                {**entry, "severity": "minor"}, entry, entry,
            ]}, [PAYMENT_FILE],
        )
        self.assertEqual(result["comments"], [entry])
        unanchored = review.validate_review({**MODEL_REVIEW, "comments": [{**entry, "line": 7}]}, [PAYMENT_FILE])
        self.assertEqual(unanchored["comments"], [])
        self.assertEqual(unanchored["unanchored_blockers"], [entry["body"]])
        self.assertIn("🔴 RED · 8/100 · 머지 보류",
                      review.review_md(review.score([UI_FILE]), unanchored, "Example", "passed"))

    def test_legacy_example_can_still_be_read(self):
        legacy = {key: MODEL_REVIEW[key] for key in ("intent", "architecture")}
        legacy["comments"] = [{k: v for k, v in MODEL_REVIEW["comments"][0].items() if k != "severity"}]
        self.assertEqual(review.validate_review(legacy, [PAYMENT_FILE], allow_legacy=True), legacy)
        with self.assertRaises(KeyError):
            review.validate_review(legacy, [PAYMENT_FILE])

    def test_model_request_uses_structured_results_without_tools(self):
        message = {"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(MODEL_REVIEW)}
        ]}
        response = {"status": "completed", "output": [{"type": "reasoning"}, message]}
        with patch.object(review, "urlopen", return_value=io.StringIO(json.dumps(response))) as call:
            result = review.codex(PR, "fixture", "fixture-model", "Korean", "- **R-01** · keep the minimum")
        self.assertEqual(result, MODEL_REVIEW)
        payload = json.loads(call.call_args.args[0].data)
        self.assertEqual(json.loads(payload["input"])["review_md"], "- **R-01** · keep the minimum")
        self.assertIn("[R-01]", payload["instructions"])
        self.assertFalse(payload["store"])
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")
        properties = payload["text"]["format"]["schema"]["properties"]
        self.assertEqual(properties["assessments"]["properties"]["tests"]["properties"]["grade"]["enum"],
                         ["green", "orange", "red"])
        self.assertEqual(properties["comments"]["items"]["properties"]["severity"]["enum"],
                         ["blocking", "suggestion", "minor"])

    def test_comment_headline_table_and_details(self):
        minor = {**MODEL_REVIEW, "comments": [{**MODEL_REVIEW["comments"][0], "severity": "minor"}]}
        low = review.score([UI_FILE])
        shown = review.review_md(low, minor, "Example", "passed")
        self.assertTrue(shown.startswith("**🟢 GREEN · 8/100 · 머지해도 돼요(사소한 지적 1개는 코멘트로 남김)"))
        for label in ("Risk", "Intent", "Architecture", "Tests", "Findings"):
            self.assertIn(f"{label} |", shown)
        self.assertLess(shown.index("Findings |"), shown.index("<details>"))
        assessment = {**GOOD, "grade": "orange", "reason_en": "Needs | <review>"}
        orange = {**minor, "assessments": {**minor["assessments"], "intent": assessment}}
        shown = review.review_md(low, orange, "Example", "passed")
        self.assertTrue(shown.startswith("**🟠 ORANGE · 8/100 · 머지해도 돼요"))
        self.assertIn(r"Needs \| &lt;review&gt;", shown)
        self.assertIn("🔴 RED · 8/100 · 머지 보류", review.review_md(low, MODEL_REVIEW, "Example", "passed"))
        self.assertIn("🔴 RED · 72/100 · 머지 보류", review.review_md(review.score([PAYMENT_FILE]), minor, "Example", "passed"))

    def test_risk_only_table_uses_live_ci_for_readiness(self):
        for ci, headline in (("passed", "머지해도 돼요"), ("pending", "CI 대기"),
                             ("failed", "CI 미통과"), ("unknown", "CI 미확인")):
            with self.subTest(ci=ci):
                shown = review.review_md(review.score([UI_FILE]), None, "No key", ci)
                self.assertTrue(shown.startswith(f"**🟢 GREEN · 8/100 · {headline}"))
                self.assertEqual(shown.count("Not assessed"), 4)
                self.assertNotIn("<details>", shown)

    def test_ci_status_requires_success_and_no_pending_or_failed_check(self):
        success = {"status": "completed", "conclusion": "success"}
        cases = [([], "pending", 0, "unknown"), ([], "success", 1, "passed"),
                 ([success], "pending", 0, "passed"), ([success, {"status": "queued"}], "pending", 0, "pending"),
                 ([success], "failure", 1, "failed"),
                 ([{"status": "completed", "conclusion": "skipped"}], "pending", 0, "unknown"),
                 ([success, {"status": "in_progress", "name": "pr-review-lite"}], "pending", 0, "passed")]
        for checks, state, count, expected in cases:
            with self.subTest(expected=expected), patch.object(review, "gh", side_effect=[checks, {"state": state, "total_count": count}]):
                self.assertEqual(review.ci_status("demo/store", "head"), expected)

    def test_ranked_report_covers_all_prs(self):
        report = review.report([{**PR, "number": 1, "files": [UI_FILE]}, PR], "fixture")
        self.assertIn("PR 2건 / 2 PRs · fixture", report)
        self.assertLess(report.index("| #2 "), report.index("| #1 "))
        self.assertIn("Allow smaller orders", report)
        self.assertIn("store/payments/charge.py · 🔴 72 · #2", report)
        self.assertIn(review.KEPT[review.RULES], report)

    def test_rebuilt_report_keeps_hand_written_rules_and_checks(self):
        previous = review.report([PR], "old").replace(review.KEPT[review.RULES], "- **R-01** · keep it") \
            .replace(review.KEPT[review.CHECKS], "- `make test`")
        rebuilt = review.report([PR, {**PR, "number": 3}], "new", previous)
        self.assertIn("## 규칙 / Rules\n\n- **R-01** · keep it\n\n## 검사", rebuilt)
        self.assertIn("- `make test`", rebuilt)
        self.assertIn("PR 2건 / 2 PRs · new", rebuilt)

    def test_github_recent_filter_keeps_old_open_and_recent_closed(self):
        stale = "2020-01-01T12:00:00Z"
        now = datetime.now(timezone.utc).isoformat()
        entries = [{**PR, "number": 1, "updated_at": stale},
                   {**PR, "number": 2, "state": "closed", "updated_at": now},
                   {**PR, "number": 3, "state": "closed", "updated_at": stale}]

        def api(endpoint, **_):
            if "state=open" in endpoint:
                return entries[:1]
            if "state=closed" in endpoint:
                return entries[1:]
            if "/files?" in endpoint:
                return [PAYMENT_FILE]
            return entries[int(endpoint.split("/")[-1]) - 1]

        with patch.object(review, "gh", side_effect=api):
            self.assertEqual([pr["number"] for pr in review.read_recent("demo/store", 30)], [1, 2])

    def test_github_post_payload_and_repeat(self):
        reviews = []
        writes = []
        labels = []

        def api(endpoint, *, method="GET", data=None, **_):
            if method == "POST":
                writes.append((endpoint, data))
            if endpoint.endswith("/reviews") and method == "POST":
                reviews.append({"user": {"login": "github-actions[bot]"}, "body": data["body"]})
            elif "/reviews?" in endpoint:
                return reviews
            elif "/files?" in endpoint:
                return [PAYMENT_FILE]
            elif "issues/" in endpoint and method == "POST":
                labels.extend({"name": label} for label in data["labels"])
            elif "/labels?" in endpoint:
                return [{"name": "risk:high"}]
            elif endpoint.endswith("/contents/REVIEW.md?ref=base"):
                return {"content": base64.b64encode("- **R-01** · rule".encode()).decode()}
            else:
                return {**PR, "labels": labels}
            return None

        with (patch.object(review, "gh", side_effect=api),
              patch.dict(review.os.environ, {"PR_REVIEW_OPENAI_API_KEY": "fixture"}),
              patch.object(review, "codex", return_value=MODEL_REVIEW) as model,
              patch.object(review, "ci_status", return_value="passed"),
              contextlib.redirect_stdout(io.StringIO())):
            for _ in range(2):
                review.github_review("demo/store", 2, "head", post=True)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.args[-1], "- **R-01** · rule")
        self.assertEqual(len(writes), 2)
        self.assertEqual(writes[0][1], {"labels": ["risk:high"]})
        posted = writes[1][1]
        self.assertEqual(posted["event"], "COMMENT")
        self.assertEqual(posted["commit_id"], "head")
        self.assertEqual(posted["comments"][0]["side"], "RIGHT")
        self.assertEqual(posted["comments"][0]["line"], 6)
        self.assertIn("🔴 막음 / Blocking", posted["comments"][0]["body"])
        self.assertNotIn("severity", posted["comments"][0])
        self.assertIn("🔴 RED · 72/100 · 머지 보류", posted["body"])
        self.assertIn("REVIEW.md 사용 / Codex review · used REVIEW.md", posted["body"])

    def test_opt_in_merge_requires_passing_ci_and_non_red_overall(self):
        regular = {**UI_FILE, "filename": "store/orders.py"}
        cases = [(UI_FILE, ["passed", "passed"], True), (regular, ["passed", "passed"], True),
                 (regular, ["passed", "pending"], False), (regular, ["failed"], False),
                 (PAYMENT_FILE, ["passed"], False)]
        for file, statuses, should_merge in cases:
            def api(endpoint, *, method="GET", data=None, **_):
                if endpoint.endswith("/merge"):
                    self.assertEqual(method, "PUT")
                    self.assertEqual(data, {"sha": "head"})
                    return {"merged": True}
                return [] if "/reviews?" in endpoint else PR

            with (self.subTest(file=file["filename"], statuses=statuses),
                  patch.object(review, "gh", side_effect=api) as gh,
                  patch.object(review, "read_files", return_value=[file]),
                  patch.object(review, "ci_status", side_effect=statuses),
                  patch.object(review, "update_label"), patch.dict(review.os.environ, clear=True),
                  contextlib.redirect_stdout(io.StringIO())):
                review.github_review("demo/store", 2, "head", post=True, merge_if_ready=True)
            self.assertEqual(any(call.kwargs.get("method") == "PUT" for call in gh.call_args_list), should_merge)

    def test_auto_merge_waits_for_pending_ci(self):
        regular = {**UI_FILE, "filename": "store/orders.py"}
        for wait, should_merge in ((0, False), (1, True)):
            def api(endpoint, *, method="GET", data=None, **_):
                return {"merged": True} if endpoint.endswith("/merge") else [] if "/reviews?" in endpoint else PR

            with (self.subTest(wait=wait), patch.object(review, "gh", side_effect=api) as gh,
                  patch.object(review, "read_files", return_value=[regular]),
                  patch.object(review, "ci_status", side_effect=["pending", "pending", "pending", "passed"]),
                  patch.object(review.time, "sleep"), patch.object(review, "update_label"),
                  patch.dict(review.os.environ, clear=True), contextlib.redirect_stdout(io.StringIO())):
                review.github_review("demo/store", 2, "head", post=True, merge_if_ready=True, wait_ci=wait)
            self.assertEqual(any(call.kwargs.get("method") == "PUT" for call in gh.call_args_list), should_merge)

    def test_github_stale_head_never_posts(self):
        responses = [PR, [], {**PR, "head": {"sha": "fresh"}}]
        with (patch.object(review, "gh", side_effect=responses) as api,
              patch.object(review, "read_files", return_value=[PAYMENT_FILE]),
              patch.object(review, "ci_status", return_value="passed"),
              patch.dict(review.os.environ, clear=True),
              contextlib.redirect_stdout(io.StringIO())):
            review.github_review("demo/store", 2, "head", post=True)
        self.assertEqual(api.call_count, 3)
        self.assertTrue(all(call.kwargs.get("method", "GET") == "GET" for call in api.call_args_list))

    def test_setup_preview_apply_reapply_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            setup = [sys.executable, str(ROOT / "setup.py"), tmp]
            preview = subprocess.run(setup, check=True, capture_output=True, text=True)
            self.assertIn("Mode: dry-run", preview.stdout)
            self.assertFalse((repo / ".github").exists())
            self.assertIn("Auto-merge: not chosen", preview.stdout)
            self.assertIn("gh secret set PR_REVIEW_OPENAI_API_KEY", preview.stdout)
            unchosen = subprocess.run([*setup, "--apply"], capture_output=True, text=True)
            self.assertNotEqual(unchosen.returncode, 0)
            self.assertIn("--auto-merge on", unchosen.stderr)
            self.assertFalse((repo / ".github").exists())
            for _ in range(2):
                subprocess.run([*setup, "--apply", "--auto-merge", "off"], check=True, capture_output=True)
            workflow = repo / ".github" / "workflows" / "pr-review-lite.yml"
            self.assertEqual(workflow.read_bytes(), (ROOT / "kit" / workflow.name).read_bytes())
            switched = subprocess.run([*setup, "--apply", "--auto-merge", "on"], capture_output=True)
            self.assertNotEqual(switched.returncode, 0)
            workflow.unlink()
            subprocess.run([*setup, "--apply", "--auto-merge", "on"], check=True, capture_output=True)
            merging = workflow.read_text()
            for line in ("contents: write", "timeout-minutes: 30", "--post --merge-if-ready --wait-ci 20\n"):
                self.assertIn(line, merging)
            workflow.write_text("existing workflow")
            result = subprocess.run([*setup, "--apply", "--auto-merge", "off"], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(workflow.read_text(), "existing workflow")

    def test_demo_two_real_git_diffs_and_offline_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            args = [sys.executable, "-I", str(ROOT / "examples" / "demo.py"), "--out", tmp]
            result = subprocess.run(args, check=True, capture_output=True, text=True)
            self.assertIn("100 cents → below_minimum", result.stdout)
            for slug, score in (("ui", 8), ("payment", 72)):
                data = json.loads((out / f"pr-{slug}.json").read_text())
                self.assertEqual(data["risk"]["score"], score)
                self.assertEqual(len(data["review"]["comments"]), 1)
                markdown = (out / f"pr-{slug}.md").read_text()
                self.assertIn("예시 출력", markdown)
                self.assertIn("머지해도 돼요" if slug == "ui" else "머지 보류", markdown)
                document = Document()
                document.feed((out / f"pr-{slug}.html").read_text())
                self.assertEqual(document.network_sources, [])
                for link in document.links:
                    self.assertTrue(link[1:] in document.ids if link.startswith("#")
                                    else (out / link).is_file())
            rules = (out / "REVIEW.md").read_text()
            self.assertIn("**R-01**", rules)
            self.assertIn("| #2 ", rules)
            local = subprocess.run(
                [sys.executable, "-I", str(ROOT / "kit" / "review.py"), "local", str(out / "tiny-store"),
                 "--base", "main", "--head", "fix/payment-minimum",
                 "--review-json", str(ROOT / "examples" / "payment-review.json"), "--markdown"],
                check=True, capture_output=True, text=True).stdout
            self.assertTrue(local.startswith("**🔴 RED · 72/100 · 머지 보류"))
            self.assertIn("로컬 리뷰 / Local review", local)
            self.assertIn("### 인라인 지적 / Inline findings", local)
            self.assertIn("`store/payments/charge.py:6`", local)
            self.assertIn("[R-01]", local)
            before = (out / "pr-payment.html").read_bytes()
            subprocess.run(args, check=True, capture_output=True)
            self.assertEqual((out / "pr-payment.html").read_bytes(), before)
            remote = subprocess.check_output(["git", "-C", str(out / "tiny-store"), "remote"])
            self.assertEqual(remote, b"")

    def test_local_review_md_validates_rule_ids_and_warns_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            subprocess.run([sys.executable, "-I", str(ROOT / "examples" / "demo.py"), "--out", tmp],
                           check=True, capture_output=True, text=True)
            cmd = [
                sys.executable, "-I", str(ROOT / "kit" / "review.py"), "local", str(out / "tiny-store"),
                "--base", "main", "--head", "fix/payment-minimum",
                "--review-json", str(ROOT / "examples" / "payment-review.json"),
                "--review-md", str(out / "REVIEW.md"),
            ]
            as_md = subprocess.run([*cmd, "--markdown"], check=True, capture_output=True, text=True)
            self.assertIn("REVIEW.md 사용 / Local review · used REVIEW.md", as_md.stdout)
            self.assertEqual(as_md.stderr, "")
            as_json = json.loads(subprocess.run(cmd, check=True, capture_output=True, text=True).stdout)
            self.assertEqual(as_json["review_md"]["cited_rules"], ["R-01"])
            self.assertIn("R-01", as_json["review_md"]["rules"])
            self.assertNotIn("unknown_rules", as_json["review_md"])

            bad_review = json.loads((ROOT / "examples" / "payment-review.json").read_text(encoding="utf-8"))
            bad_review["comments"][0]["body"] = "[R-99] Unknown rule citation."
            bad_path = out / "bad-review.json"
            bad_path.write_text(json.dumps(bad_review, ensure_ascii=False), encoding="utf-8")
            warned = subprocess.run(
                [sys.executable, "-I", str(ROOT / "kit" / "review.py"), "local", str(out / "tiny-store"),
                 "--base", "main", "--head", "fix/payment-minimum",
                 "--review-json", str(bad_path), "--review-md", str(out / "REVIEW.md")],
                check=True, capture_output=True, text=True,
            )
            self.assertIn("R-99", warned.stderr)
            self.assertEqual(json.loads(warned.stdout)["review_md"]["unknown_rules"], ["R-99"])

    def test_review_md_repo_dir_reads_local_commits_and_keeps_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            env = {
                "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
                "PATH": subprocess.os.environ.get("PATH", ""),
            }
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
            (repo / "static").mkdir()
            (repo / "static" / "style.css").write_text("a { color: red; }\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "style: tweak link"], check=True, env=env)
            (repo / "auth").mkdir()
            (repo / "auth" / "session.py").write_text("def verify(token):\n    return bool(token)\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "feat: add auth session check"], check=True, env=env)

            out_md = root / "REVIEW.md"
            cmd = [
                sys.executable, "-I", str(ROOT / "kit" / "review.py"), "review-md",
                "--repo-dir", str(repo), "--days", "30", "--limit", "10", "--out", str(out_md),
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            first = out_md.read_text(encoding="utf-8")
            self.assertIn("커밋 2건 / 2 commits", first)
            self.assertIn("| 커밋 / Commit | 상태 / State |", first)
            self.assertIn("auth/session.py · 🔴 72", first)
            self.assertLess(first.index("feat: add auth session check"), first.index("style: tweak link"))

            out_md.write_text(
                first.replace(review.KEPT[review.RULES], "- **R-01** · `auth/` · Always verify token."),
                encoding="utf-8",
            )
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            rebuilt = out_md.read_text(encoding="utf-8")
            self.assertIn("- **R-01** · `auth/` · Always verify token.", rebuilt)

    def test_local_pr_json_scores_and_renders_without_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snap = root / "pr-snapshot.json"
            snap.write_text(json.dumps(PR, ensure_ascii=False), encoding="utf-8")
            rules = root / "REVIEW.md"
            rules.write_text("## 규칙 / Rules\n\n- **R-01** · `store/payments/charge.py` · Keep `<`.\n", encoding="utf-8")
            rev = root / "review.json"
            rev.write_text(
                json.dumps({
                    **MODEL_REVIEW,
                    "comments": [{
                        "path": PAYMENT_FILE["filename"], "line": 6,
                        "severity": "blocking", "body": "[R-01] Keep strict minimum check.",
                    }],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, "-I", str(ROOT / "kit" / "review.py"), "local",
                 "--pr-json", str(snap), "--review-json", str(rev),
                 "--review-md", str(rules), "--markdown"],
                check=True, capture_output=True, text=True,
            )
            self.assertTrue(result.stdout.startswith("**🔴 RED · 72/100 · 머지 보류"))
            self.assertIn("REVIEW.md 사용 / Local review · used REVIEW.md", result.stdout)
            self.assertIn("### 인라인 지적 / Inline findings", result.stdout)
            self.assertIn("[R-01] Keep strict minimum check.", result.stdout)
            self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
