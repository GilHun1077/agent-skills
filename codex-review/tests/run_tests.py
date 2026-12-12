#!/usr/bin/env python3
"""codex_review.py 테스트. 진짜 CLI 대신 가짜 실행 파일을 쓴다(네트워크·유료 호출 없음).

사용: python3 -I tests/run_tests.py
"""
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "codex_review.py")

FAKE = f'''#!{sys.executable}
import json, os, subprocess, sys, time
args = sys.argv[1:]
stdin = sys.stdin.read()
out = args[args.index("-o") + 1]
modes = [oct(os.stat(p).st_mode & 0o777) if os.path.exists(p) else None for p in (out, out + ".log")]
json.dump(dict(args=args, stdin=stdin, cwd=os.getcwd(), modes=modes), open(os.environ["FAKE_REC"], "w"))
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "sleep":
    time.sleep(30)
if mode == "child":   # 래퍼가 본체를 하위 프로세스로 띄우는 설치본 흉내
    subprocess.Popen(["/bin/sh", "-c", "sleep 4; echo alive > " + os.environ["FAKE_MARK"]]).wait()
if mode != "empty":
    reply = "ok\\n" if "Reply with exactly: ok" in stdin else "## findings\\n- none\\n"
    if mode == "badping":
        reply = os.environ.get("FAKE_REPLY", "cannot help") + "\\n"
    if mode == "rename":   # 새 파일을 만들어 바꿔치기하는 codex 흉내
        open(out + ".tmp", "w").write(reply)
        os.chmod(out + ".tmp", 0o644)
        os.replace(out + ".tmp", out)
    else:
        open(out, "w").write(reply)
print("codex log line")
sys.exit(3 if mode == "fail" else 0)
'''

FAKE_CLAUDE = f'''#!{sys.executable}
import json, os, subprocess, sys, time
args = sys.argv[1:]
stdin = sys.stdin.read()
check_out = os.environ.get("FAKE_CHECK_OUT")
modes = None
if check_out:
    modes = [oct(os.stat(p).st_mode & 0o777) if os.path.exists(p) else None for p in (check_out, check_out + ".log")]
json.dump(dict(args=args, stdin=stdin, cwd=os.getcwd(), modes=modes), open(os.environ["FAKE_REC"], "w"))
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "sleep":
    time.sleep(30)
if mode == "child":
    subprocess.Popen(["/bin/sh", "-c", "sleep 4; echo alive > " + os.environ["FAKE_MARK"]]).wait()
print("Warning: stderr mcp notice", file=sys.stderr)
if mode == "badjson":
    print("not valid json")
    sys.exit(0)
if mode == "is_error":
    print(json.dumps({{"is_error": True, "result": "rate limited"}}))
    sys.exit(0)
if mode == "empty":
    print(json.dumps({{"is_error": False, "result": "   \\n"}}))
    sys.exit(0)
reply = "ok" if "Reply with exactly: ok" in stdin else "## findings\\n- none\\n"
if mode == "badping":
    reply = os.environ.get("FAKE_REPLY", "cannot help")
if mode == "warn_stdout":
    print("Warning: leading stdout warning")
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": reply}}))
if mode == "warn_stdout":
    print("Trailing non-json line")
sys.exit(4 if mode == "fail" else 0)
'''

FAKE_AGY = f'''#!{sys.executable}
import json, os, subprocess, sys, time
args = sys.argv[1:]
check_out = os.environ.get("FAKE_CHECK_OUT")
modes = None
if check_out:
    modes = [oct(os.stat(p).st_mode & 0o777) if os.path.exists(p) else None for p in (check_out, check_out + ".log")]
json.dump(dict(args=args, cwd=os.getcwd(), modes=modes), open(os.environ["FAKE_REC"], "w"))
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "sleep":
    time.sleep(30)
if mode == "child":
    subprocess.Popen(["/bin/sh", "-c", "sleep 4; echo alive > " + os.environ["FAKE_MARK"]]).wait()
print("agy stderr info", file=sys.stderr)
if mode == "badjson":
    print("broken output")
    sys.exit(0)
if mode == "status_error":
    print(json.dumps({{"status": "ERROR", "error": "quota exceeded", "response": ""}}))
    sys.exit(0)
if mode == "empty":
    print(json.dumps({{"status": "SUCCESS", "response": ""}}))
    sys.exit(0)
prompt_arg = next((a for a in args if a.startswith("--print=")), "")
reply = "ok\\n" if "Reply with exactly: ok" in prompt_arg else "## findings\\n- agy ok\\n"
if mode == "badping":
    reply = os.environ.get("FAKE_REPLY", "cannot help")
print(json.dumps({{"conversation_id": "conv-1", "status": "SUCCESS", "response": reply}}))
sys.exit(5 if mode == "fail" else 0)
'''


class CodexReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="codex-review-test-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.fake = self.path("codex")
        self.fake_claude = self.path("claude")
        self.fake_agy = self.path("agy")
        self.write("codex", FAKE)
        self.write("claude", FAKE_CLAUDE)
        self.write("agy", FAKE_AGY)
        for p in (self.fake, self.fake_claude, self.fake_agy):
            os.chmod(p, 0o755)
        self.work = self.path("work")
        os.makedirs(self.work)
        self.prompt = self.write("r1.md", "이 폴더를 리뷰해 줘.")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CODEX_REVIEW_")}
        self.env.update(
            CODEX_BIN=self.fake,
            CLAUDE_BIN=self.fake_claude,
            AGY_BIN=self.fake_agy,
            FAKE_REC=self.path("rec.json"),
            FAKE_MARK=self.path("mark"),
            HOME=self.path("home"),
            TMPDIR=self.root,
        )

    def path(self, *names):
        return os.path.join(self.root, *names)

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.path(name)

    def call(self, *args, mode="ok", **env):
        r = subprocess.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True, cwd=self.work,
                           env=dict(self.env, FAKE_MODE=mode, **env))
        lines = r.stdout.strip().splitlines()
        return r.returncode, json.loads(lines[-1]) if lines else {}, r.stderr

    def review(self, *args, **kw):
        return self.call("--prompt", self.prompt, "--cd", self.work, *args, **kw)

    def fake_call(self):
        with open(self.path("rec.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def called(self):
        return os.path.exists(self.path("rec.json"))

    # 호출 모양 (codex 기본)
    def test_default_shape(self):
        code, res, _ = self.review()
        a = self.fake_call()["args"]
        self.assertEqual((code, res["exit"], res["reviewer"], res["out"]), (0, 0, "codex", self.path("r1.out.md")))
        self.assertEqual(a[:2], ["exec", "--skip-git-repo-check"])
        self.assertEqual((a[a.index("-s") + 1], a[a.index("-C") + 1], a[a.index("-o") + 1]),
                         ("read-only", self.work, self.path("r1.out.md")))
        with open(res["log"], encoding="utf-8") as fh:
            self.assertIn("codex log line", fh.read())

    def test_no_model_or_effort_unless_given(self):
        self.review()
        a = self.fake_call()["args"]
        self.assertNotIn("-m", a)
        self.assertFalse([x for x in a if "reasoning" in x])

    def test_model_from_env_and_flag(self):
        self.review(CODEX_REVIEW_MODEL="model-a")
        a = self.fake_call()["args"]
        self.assertEqual(a[a.index("-m") + 1], "model-a")
        self.review("--model", "model-b", CODEX_REVIEW_MODEL="model-a")
        a = self.fake_call()["args"]
        self.assertEqual(a[a.index("-m") + 1], "model-b")

    def test_prompt_goes_through_stdin(self):
        self.review()
        rec = self.fake_call()
        self.assertEqual(rec["stdin"], "이 폴더를 리뷰해 줘.")
        self.assertEqual(rec["args"][-1], "-")
        self.assertFalse([x for x in rec["args"] if "리뷰해" in x])

    def test_long_prompt_beyond_argument_limit(self):
        self.write("r1.md", "x" * 3_000_000)
        code, _, _ = self.review()
        self.assertEqual((code, len(self.fake_call()["stdin"])), (0, 3_000_000))

    def test_optional_flags(self):
        self.review("--web", "--add-dir", self.path("home"), "--sandbox", "workspace-write", "--effort", "high")
        a = self.fake_call()["args"]
        self.assertIn('web_search="live"', a)
        self.assertIn('model_reasoning_effort="high"', a)
        self.assertEqual((a[a.index("--add-dir") + 1], a[a.index("-s") + 1]), (self.path("home"), "workspace-write"))

    def test_web_is_turned_off_unless_asked(self):
        """사용자 Codex 설정이 live여도 --web 없이는 검색하지 않게 값을 명시한다."""
        for args in ((), ("--sandbox", "workspace-write")):
            self.review(*args)
            a = self.fake_call()["args"]
            self.assertEqual([x for x in a if "web_search" in x], ['web_search="disabled"'])
            self.assertEqual(a[a.index('web_search="disabled"') - 1], "-c")
        self.call("--ping")
        self.assertIn('web_search="disabled"', self.fake_call()["args"])
        self.review("--web")
        self.assertEqual([x for x in self.fake_call()["args"] if "web_search" in x], ['web_search="live"'])

    def test_dry_run_shows_search_mode_and_that_it_is_not_inherited(self):
        for args, mode in (((), "disabled"), (("--web",), "live")):
            _, res, _ = self.review("--dry-run", *args)
            self.assertEqual((res["reviewer"], res["web_search"], res["web_search_inherited"]), ("codex", mode, False))
            self.assertIn(f'web_search="{mode}"', res["cmd"])

    def test_effort_rejects_config_injection(self):
        code, _, err = self.review("--effort", 'low" , x="1')
        self.assertEqual((code, self.called()), (2, False))
        self.assertIn("--effort", err)

    def test_relative_paths_become_absolute(self):
        self.call("--prompt", "../r1.md", "--cd", ".")
        a = self.fake_call()["args"]
        self.assertEqual((a[a.index("-C") + 1], a[a.index("-o") + 1]), (self.work, self.path("r1.out.md")))

    def test_dry_run_does_not_call(self):
        code, res, _ = self.review("--dry-run")
        self.assertEqual((code, res["dry_run"], self.called()), (0, True, False))
        self.assertIn(self.work, res["cmd"])
        self.assertFalse(os.path.exists(self.path("r1.out.md.log")))

    # 막는 폴더
    def test_block_list_is_empty_by_default(self):
        self.assertEqual(self.review("--add-dir", "~/anything")[0], 0)

    def test_block_list_checks_cd_and_add_dir(self):
        os.makedirs(self.path("home", "secret", "sub"))
        os.symlink(self.path("home", "secret"), self.path("link"))
        block = "~/secret" + os.pathsep + self.path("other")
        for bad in ("~/secret", "~/secret/sub", self.path("link"), self.path("other", "x")):
            code, res, _ = self.review("--add-dir", bad, CODEX_REVIEW_BLOCK=block)
            self.assertEqual(code, 2, bad)
            self.assertIn("막힘", res["error"])
        code, _, _ = self.call("--prompt", self.prompt, "--cd", "~/secret/sub", CODEX_REVIEW_BLOCK=block)
        self.assertEqual((code, self.called()), (2, False))
        self.assertEqual(self.review(CODEX_REVIEW_BLOCK=block)[0], 0)

    def test_block_list_catches_parent_folder(self):
        os.makedirs(self.path("home", "secret"))
        code, _, _ = self.call("--prompt", self.prompt, "--cd", "~", CODEX_REVIEW_BLOCK="~/secret")
        self.assertEqual((code, self.called()), (2, False))

    def test_block_list_does_not_match_sibling_prefix(self):
        os.makedirs(self.path("home", "secret-not"))
        self.assertEqual(self.review("--add-dir", "~/secret-not", CODEX_REVIEW_BLOCK="~/secret")[0], 0)

    # 실행 기록
    def test_run_log_is_off_by_default(self):
        self.review()
        self.assertFalse(os.path.exists(self.path("home")))

    def test_run_log_keeps_metadata_only(self):
        log = self.path("logs", "runs.jsonl")
        self.review(CODEX_REVIEW_LOG=log)
        with open(log, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            set(rows[0]),
            {"ts", "cwd", "ping", "reviewer", "exit", "seconds", "out_bytes", "model", "effort", "sandbox"},
        )
        self.assertEqual(rows[0]["reviewer"], "codex")

    # 실패를 성공으로 읽지 않기
    def test_codex_failure_code_is_returned(self):
        code, res, _ = self.review(mode="fail")
        self.assertEqual((code, res["exit"]), (3, 3))

    def test_empty_result_is_failure_and_old_result_is_moved(self):
        self.review()
        code, res, _ = self.review(mode="empty")
        self.assertEqual(code, 1)
        self.assertIn("비어", res["error"])
        self.assertTrue(os.path.exists(self.path("r1.out.md.prev")))
        self.assertFalse(os.path.exists(self.path("r1.out.md")))

    # 권한: 프롬프트와 리뷰 내용이 든 파일은 처음부터 나만 읽는다
    def mode_of(self, name):
        return oct(stat.S_IMODE(os.stat(self.path(name)).st_mode))

    def test_result_and_log_are_private_from_the_start(self):
        for mode in ("ok", "rename"):
            self.assertEqual(self.review(mode=mode)[0], 0)
            self.assertEqual(self.fake_call()["modes"], ["0o600", "0o600"], mode)
            self.assertEqual([self.mode_of("r1.out.md"), self.mode_of("r1.out.md.log")], ["0o600", "0o600"], mode)

    def test_existing_loose_files_become_private(self):
        for name in ("r1.out.md", "r1.out.md.log", "r1.out.md.prev"):
            os.chmod(self.write(name, "옛 내용"), 0o644)
        self.assertEqual(self.review()[0], 0)
        self.assertEqual(self.fake_call()["modes"], ["0o600", "0o600"])
        for name in ("r1.out.md", "r1.out.md.log", "r1.out.md.prev"):
            self.assertEqual(self.mode_of(name), "0o600", name)
        with open(self.path("r1.out.md.log"), encoding="utf-8") as fh:
            self.assertNotIn("옛 내용", fh.read())

    def test_loose_backup_becomes_private_even_without_a_current_result(self):
        os.chmod(self.write("r1.out.md.prev", "옛 리뷰"), 0o644)
        self.assertEqual(self.review()[0], 0)
        self.assertEqual(self.mode_of("r1.out.md.prev"), "0o600")
        with open(self.path("r1.out.md.prev"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "옛 리뷰")

    def test_symlinked_output_is_refused_and_its_target_is_untouched(self):
        target = self.write("team-archive.md", "팀 보관본")
        os.chmod(target, 0o644)
        for name in ("r1.out.md", "r1.out.md.log", "r1.out.md.prev"):
            os.symlink(target, self.path(name))
            for extra in ((), ("--dry-run",)):
                code, res, _ = self.review(*extra)
                self.assertEqual((code, self.called()), (2, False), name)
                self.assertIn("링크", res["error"])
            self.assertEqual(self.mode_of("team-archive.md"), "0o644", name)
            with open(target, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "팀 보관본")
            os.unlink(self.path(name))

    def test_output_that_is_not_a_regular_file_is_refused(self):
        os.mkfifo(self.path("r1.out.md.log"))
        self.assertEqual((self.review()[0], self.called()), (2, False))

    def test_interrupted_or_empty_run_keeps_the_previous_result(self):
        self.review()
        self.review(mode="empty")
        self.review("--timeout-min", "0.02", mode="sleep")
        self.write("r1.out.md", "")   # 강제 종료 뒤 남은 빈 파일
        self.review(mode="empty")
        with open(self.path("r1.out.md.prev"), encoding="utf-8") as fh:
            self.assertIn("findings", fh.read())
        self.assertFalse(os.path.exists(self.path("r1.out.md")))

    def test_timeout_returns_124(self):
        code, res, _ = self.review("--timeout-min", "0.02", mode="sleep")
        self.assertEqual(code, 124)
        self.assertIn("멈췄", res["error"])

    def test_timeout_stops_child_processes(self):
        self.assertEqual(self.review("--timeout-min", "0.02", mode="child")[0], 124)
        time.sleep(4.5)
        self.assertFalse(os.path.exists(self.path("mark")), "하위 프로세스가 살아남음")

    def test_sigterm_stops_child_processes(self):
        p = subprocess.Popen([sys.executable, "-I", SCRIPT, "--prompt", self.prompt, "--cd", self.work],
                             env=dict(self.env, FAKE_MODE="child"), stdout=subprocess.DEVNULL)
        for _ in range(100):
            if self.called():
                break
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=15), 143)
        time.sleep(4.5)
        self.assertFalse(os.path.exists(self.path("mark")), "하위 프로세스가 살아남음")

    def test_bad_input_is_rejected_before_calling(self):
        self.write("empty.md", "  \n")
        self.assertIn("비어", self.call("--prompt", self.path("empty.md"))[2])
        self.assertEqual(self.call()[0], 2)
        self.assertEqual(self.call("--prompt", self.path("none.md"))[0], 2)
        self.assertEqual(self.call("--prompt", self.prompt, "--cd", self.path("none"))[0], 2)
        self.assertEqual(self.review("--out", self.path("none", "o.md"))[0], 2)
        self.assertEqual(self.review("--out", self.prompt)[0], 2)
        self.assertFalse(self.called())

    # 경로 충돌: 파일을 열기 전에 거절하고 아무것도 바꾸지 않는다
    def refused(self, *args, keep=None, **env):
        code, res, _ = self.call("--cd", self.work, *args, **env)
        self.assertEqual((code, self.called()), (2, False), args)
        self.assertIn("같은 파일", res["error"])
        if keep:
            with open(keep, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "원본")

    def test_prompt_must_not_be_the_log_or_prev_of_the_result(self):
        for name in ("review.log", "review.prev"):
            prompt = self.write(name, "원본")
            self.refused("--prompt", prompt, "--out", self.path("review"), keep=prompt)

    def test_collision_is_found_through_links(self):
        prompt = self.write("p.md", "원본")
        os.symlink(prompt, self.path("a.log"))
        os.link(prompt, self.path("b.log"))
        for out in ("a", "b"):
            self.refused("--prompt", prompt, "--out", self.path(out), keep=prompt)
        os.symlink(self.path("c"), self.path("c.log"))   # 로그가 결과를 덮는다
        self.refused("--prompt", prompt, "--out", self.path("c"), keep=prompt)

    def test_collision_is_found_in_dry_run_and_run_log(self):
        prompt = self.write("review.log", "원본")
        self.refused("--prompt", prompt, "--out", self.path("review"), "--dry-run", keep=prompt)
        self.refused("--prompt", prompt, CODEX_REVIEW_LOG=prompt, keep=prompt)

    def test_result_path_must_not_be_a_folder(self):
        for out in (self.work, self.path("x")):
            os.makedirs(self.path("x.log"), exist_ok=True)
            code, res, _ = self.review("--out", out)
            self.assertEqual((code, self.called()), (2, False), out)
            self.assertIn("폴더", res["error"])
        self.assertTrue(os.path.isdir(self.work))

    def test_missing_codex(self):
        code, res, _ = self.review(CODEX_BIN=self.path("no-codex"))
        self.assertEqual(code, 127)
        self.assertIn("찾지 못했어요", res["error"])

    # ping
    def test_ping(self):
        code, res, _ = self.call("--ping")
        self.assertEqual((code, res["ping_ok"]), (0, True))
        self.assertIn('model_reasoning_effort="low"', self.fake_call()["args"])

    def test_ping_unexpected_reply(self):
        for reply in ("cannot help", "okay, I cannot do this", "ok then"):
            code, res, _ = self.call("--ping", mode="badping", FAKE_REPLY=reply)
            self.assertEqual((code, res["exit"], res["ping_ok"]), (1, 1, False), reply)
            self.assertIn("ping", res["error"])

    def test_json_and_run_log_hold_the_final_exit_code(self):
        log = self.path("logs", "runs.jsonl")
        self.assertEqual(self.review(mode="empty", CODEX_REVIEW_LOG=log)[1]["exit"], 1)
        self.call("--ping", mode="badping", CODEX_REVIEW_LOG=log)
        self.review(mode="fail", CODEX_REVIEW_LOG=log)
        with open(log, encoding="utf-8") as fh:
            self.assertEqual([json.loads(line)["exit"] for line in fh], [1, 1, 3])

    # 3-에이전트 리뷰어 선택 (CODEX_REVIEW_REVIEWER / --reviewer)
    def test_reviewer_env_default_and_override(self):
        code, res, _ = self.review("--dry-run", CODEX_REVIEW_REVIEWER="claude")
        self.assertEqual((code, res["reviewer"]), (0, "claude"))
        self.assertEqual(res["cmd"][0], self.fake_claude)

        code, res, _ = self.review("--dry-run", "--reviewer", "antigravity", CODEX_REVIEW_REVIEWER="claude")
        self.assertEqual((code, res["reviewer"]), (0, "antigravity"))
        self.assertEqual(res["cmd"][0], self.fake_agy)

        code, _, err = self.review("--dry-run", CODEX_REVIEW_REVIEWER="unknown")
        self.assertEqual((code, self.called()), (2, False))
        self.assertIn("--reviewer", err)

    # claude 리뷰어
    def test_claude_default_shape_permissions_and_warnings(self):
        code, res, _ = self.review("--reviewer", "claude", mode="warn_stdout",
                                   FAKE_CHECK_OUT=self.path("r1.out.md"))
        rec = self.fake_call()
        a = rec["args"]
        self.assertEqual((code, res["exit"], res["reviewer"]), (0, 0, "claude"))
        self.assertEqual(rec["cwd"], self.work)
        self.assertEqual(rec["stdin"], "이 폴더를 리뷰해 줘.")
        self.assertEqual(rec["modes"], ["0o600", "0o600"])
        self.assertEqual([self.mode_of("r1.out.md"), self.mode_of("r1.out.md.log")], ["0o600", "0o600"])
        self.assertEqual(a[:5], ["-p", "--no-session-persistence", "--output-format", "json", "--permission-mode"])
        self.assertEqual(a[a.index("--permission-mode") + 1], "plan")
        self.assertEqual(a[a.index("--disallowedTools") + 1],
                         "Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch")
        with open(res["out"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "## findings\n- none\n")
        with open(res["log"], encoding="utf-8") as fh:
            log_text = fh.read()
        self.assertIn("Warning: stderr mcp notice", log_text)
        self.assertIn("Warning: leading stdout warning", log_text)

    def test_claude_sandbox_and_web_disallowed_tools_matrix(self):
        cases = [
            ((), "plan", "Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch", "disabled"),
            (("--web",), "plan", "Edit,Write,MultiEdit,NotebookEdit", "live"),
            (("--sandbox", "workspace-write"), "acceptEdits", "WebFetch,WebSearch", "disabled"),
            (("--sandbox", "workspace-write", "--web"), "acceptEdits", None, "live"),
        ]
        for extra, perm, disallowed, web_mode in cases:
            code, res, _ = self.review("--reviewer", "claude", "--dry-run", *extra)
            cmd = res["cmd"]
            self.assertEqual((code, res["reviewer"], res["web_search"], res["web_search_inherited"]),
                             (0, "claude", web_mode, False), extra)
            self.assertEqual(cmd[cmd.index("--permission-mode") + 1], perm, extra)
            if disallowed is None:
                self.assertNotIn("--disallowedTools", cmd, extra)
            else:
                self.assertEqual(cmd[cmd.index("--disallowedTools") + 1], disallowed, extra)

    def test_claude_optional_flags_model_effort_add_dir(self):
        d1, d2 = self.path("home"), self.path("extra")
        code, res, _ = self.review("--reviewer", "claude", "--model", "claude-test", "--effort", "high",
                                   "--add-dir", d1, "--add-dir", d2)
        a = self.fake_call()["args"]
        self.assertEqual((code, res["model"], res["effort"]), (0, "claude-test", "high"))
        self.assertEqual(a[a.index("--model") + 1], "claude-test")
        self.assertEqual(a[a.index("--effort") + 1], "high")
        add_vals = [a[i + 1] for i, tok in enumerate(a) if tok == "--add-dir"]
        self.assertEqual(add_vals, [d1, d2])

    def test_claude_ping_ok_and_bad_reply(self):
        code, res, _ = self.call("--ping", "--reviewer", "claude")
        self.assertEqual((code, res["reviewer"], res["ping_ok"]), (0, "claude", True))
        self.assertEqual(self.fake_call()["args"][self.fake_call()["args"].index("--effort") + 1], "low")

        code, res, _ = self.call("--ping", "--reviewer", "claude", mode="badping", FAKE_REPLY="nope")
        self.assertEqual((code, res["exit"], res["ping_ok"]), (1, 1, False))
        self.assertIn("ping", res["error"])

    def test_claude_failure_modes_and_missing_binary(self):
        self.review("--reviewer", "claude")
        code, res, _ = self.review("--reviewer", "claude", mode="is_error")
        self.assertEqual((code, res["exit"]), (1, 1))
        self.assertIn("rate limited", res["error"])
        self.assertFalse(os.path.exists(self.path("r1.out.md")))
        self.assertTrue(os.path.exists(self.path("r1.out.md.prev")))

        code, res, _ = self.review("--reviewer", "claude", mode="empty")
        self.assertEqual(code, 1)
        self.assertIn("비어", res["error"])

        code, res, _ = self.review("--reviewer", "claude", mode="badjson")
        self.assertEqual(code, 1)
        self.assertIn("JSON", res["error"])

        code, res, _ = self.review("--reviewer", "claude", mode="fail")
        self.assertEqual((code, res["exit"]), (4, 4))

        code, res, _ = self.review("--reviewer", "claude", CLAUDE_BIN=self.path("no-claude"))
        self.assertEqual(code, 127)
        self.assertIn("찾지 못했어요", res["error"])

    # antigravity 리뷰어
    def test_antigravity_default_shape_dry_run_and_permissions(self):
        for extra in ((), ("--web",)):
            code, res, _ = self.review("--reviewer", "antigravity", "--dry-run", *extra)
            self.assertEqual((code, res["reviewer"], res["web_search"], res["web_search_inherited"]),
                             (0, "antigravity", "host-default", True), extra)
            self.assertIn("--print=이 폴더를 리뷰해 줘.", res["cmd"])

        code, res, _ = self.review("--reviewer", "antigravity", FAKE_CHECK_OUT=self.path("r1.out.md"))
        rec = self.fake_call()
        a = rec["args"]
        self.assertEqual((code, res["exit"], res["reviewer"]), (0, 0, "antigravity"))
        self.assertEqual(rec["cwd"], self.work)
        self.assertEqual(rec["modes"], ["0o600", "0o600"])
        self.assertEqual([self.mode_of("r1.out.md"), self.mode_of("r1.out.md.log")], ["0o600", "0o600"])
        self.assertEqual(a[:8], ["--output-format", "json", "--sandbox", "--new-project",
                                 "--mode", "plan", "--print-timeout", "1800s"])
        self.assertEqual(a[-1], "--print=이 폴더를 리뷰해 줘.")
        with open(res["out"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "## findings\n- agy ok\n")
        with open(res["log"], encoding="utf-8") as fh:
            self.assertIn("agy stderr info", fh.read())

    def test_antigravity_optional_flags_sandbox_model_effort_add_dir(self):
        d1, d2 = self.path("home"), self.path("extra")
        code, res, _ = self.review("--reviewer", "antigravity", "--sandbox", "workspace-write",
                                   "--model", "agy-pro", "--effort", "medium",
                                   "--add-dir", d1, "--add-dir", d2, "--timeout-min", "0.02")
        a = self.fake_call()["args"]
        self.assertEqual((code, res["sandbox"]), (0, "workspace-write"))
        self.assertEqual(a[a.index("--mode") + 1], "accept-edits")
        self.assertEqual(a[a.index("--print-timeout") + 1], "2s")
        self.assertEqual(a[a.index("--model") + 1], "agy-pro")
        self.assertEqual(a[a.index("--effort") + 1], "medium")
        add_vals = [a[i + 1] for i, tok in enumerate(a) if tok == "--add-dir"]
        self.assertEqual(add_vals, [d1, d2])

    def test_antigravity_ping_ok_and_bad_reply(self):
        code, res, _ = self.call("--ping", "--reviewer", "antigravity")
        self.assertEqual((code, res["reviewer"], res["ping_ok"]), (0, "antigravity", True))
        self.assertEqual(self.fake_call()["args"][self.fake_call()["args"].index("--effort") + 1], "low")

        code, res, _ = self.call("--ping", "--reviewer", "antigravity", mode="badping", FAKE_REPLY="wrong")
        self.assertEqual((code, res["exit"], res["ping_ok"]), (1, 1, False))
        self.assertIn("ping", res["error"])

    def test_antigravity_failure_modes_and_missing_binary(self):
        self.review("--reviewer", "antigravity")
        code, res, _ = self.review("--reviewer", "antigravity", mode="status_error")
        self.assertEqual((code, res["exit"]), (1, 1))
        self.assertIn("quota exceeded", res["error"])
        self.assertFalse(os.path.exists(self.path("r1.out.md")))
        self.assertTrue(os.path.exists(self.path("r1.out.md.prev")))

        code, res, _ = self.review("--reviewer", "antigravity", mode="empty")
        self.assertEqual(code, 1)
        self.assertIn("비어", res["error"])

        code, res, _ = self.review("--reviewer", "antigravity", mode="badjson")
        self.assertEqual(code, 1)
        self.assertIn("JSON", res["error"])

        code, res, _ = self.review("--reviewer", "antigravity", mode="fail")
        self.assertEqual((code, res["exit"]), (5, 5))

        code, res, _ = self.review("--reviewer", "antigravity", AGY_BIN=self.path("no-agy"))
        self.assertEqual(code, 127)
        self.assertIn("찾지 못했어요", res["error"])

    def test_antigravity_rejects_huge_prompt(self):
        self.write("r1.md", "a" * 100_001)
        for extra in ((), ("--dry-run",)):
            code, res, _ = self.review("--reviewer", "antigravity", *extra)
            self.assertEqual((code, self.called()), (2, False), extra)
            self.assertIn("antigravity", res["error"])
            self.assertIn("codex|claude", res["error"])

    def test_run_log_records_reviewer_for_all_reviewers(self):
        log = self.path("logs", "all.jsonl")
        for rev in ("codex", "claude", "antigravity"):
            code, _, _ = self.review("--reviewer", rev, CODEX_REVIEW_LOG=log)
            self.assertEqual(code, 0, rev)
        with open(log, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
        self.assertEqual([r["reviewer"] for r in rows], ["codex", "claude", "antigravity"])

    def test_timeout_works_for_claude_and_antigravity(self):
        for rev in ("claude", "antigravity"):
            code, res, _ = self.review("--reviewer", rev, "--timeout-min", "0.02", mode="sleep")
            self.assertEqual((code, res["reviewer"]), (124, rev))
            self.assertIn("멈췄", res["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
