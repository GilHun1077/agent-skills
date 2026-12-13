#!/usr/bin/env python3
"""표준 라이브러리 unittest. 네트워크 없음, 임시 폴더만 쓴다.   python3 -I tests/run_tests.py"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCORE = ROOT / "scripts" / "score.py"
FILL = ROOT / "scripts" / "fill_template.py"
DAY = 86400
T0 = 1_700_000_000


def load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = mod
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    return mod


score = load(SCORE)
fill = load(FILL)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name).resolve() / "acme-web"
        self.repo.mkdir()

    def write(self, rel: str, text: str = "x = 1\n", mtime: int | None = None) -> Path:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        if mtime:
            os.utime(p, (mtime, mtime))
        return p

    def git(self, *args: str, when: int | None = None, cwd: Path | None = None):
        env = {"PATH": os.environ["PATH"], "HOME": self._tmp.name, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "user", "GIT_AUTHOR_EMAIL": "user@example.com",
               "GIT_COMMITTER_NAME": "user", "GIT_COMMITTER_EMAIL": "user@example.com"}
        if when:
            env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{when} +0000"
        subprocess.run(["git", *args], cwd=cwd or self.repo, env=env, check=True, capture_output=True)

    def commit(self, rel: str, text: str, when: int):
        self.write(rel, text)
        self.git("add", rel)
        self.git("commit", "-q", "-m", "c", when=when)

    def cats(self, lang: str = "ko"):
        return score.build_report(self.repo, lang).categories


class PathRegex(Base):
    def test_extensions_are_not_truncated(self):
        for ref in ("src/app/page.tsx", "x/b.jsx", "lib/a.json", "a/b.ts", "a/b.js", "a/b.md", "./x.py"):
            self.assertEqual(score.find_path_refs(f"see `{ref}` here"), {ref})

    def test_longer_extension_is_not_cut_into_a_known_one(self):
        self.assertEqual(score.find_path_refs("data/rows.tsv data/app.jsonl"), set())

    def test_dot_and_hyphen_dirs_keep_their_first_segment(self):
        for ref in (".github/workflows/ci.yml", "my-app/src/main.py", "../shared/x.md"):
            self.assertEqual(score.find_path_refs(f"({ref})"), {ref})

    def test_urls_home_and_placeholders_are_not_repo_paths(self):
        text = "https://example.com/org/repo/blob/main/docs/a.md ~/.config/x.toml $HOME/a/b.json <dir>/a/b.py"
        self.assertEqual(score.find_path_refs(text), set())

    def test_existing_tsx_is_not_reported(self):
        self.write("src/app/page.tsx")
        self.write("AGENTS.md", "main file: src/app/page.tsx, gone: src/app/gone.tsx\n")
        e = self.cats()["E"].evidence
        self.assertEqual((e["ref_total"], e["broken_refs"]), (2, ["AGENTS.md: src/app/gone.tsx"]))

    def test_ref_relative_to_an_ancestor_dir(self):
        self.write("packages/ui/src/button.ts")
        self.write("packages/ui/docs/README.md", "see src/button.ts and ../src/button.ts\n")
        self.assertEqual(self.cats()["E"].evidence["ref_broken"], 0)


class Evidence(Base):
    def test_every_broken_ref_is_kept(self):
        """후보마다 판정하려면 근거 JSON에 하나도 빠지지 않아야 한다."""
        self.write("CLAUDE.md", "".join(f"`src/gone/f{i}.py`\n" for i in range(51)))
        e = self.cats()["E"].evidence
        self.assertEqual((e["ref_broken"], len(e["broken_refs"])), (51, 51))

    def test_installed_dependencies_are_not_the_projects_own_checks(self):
        self.write("src/app.py")
        self.write(".venv/lib/demo/pyproject.toml")
        self.write("node_modules/demo/pyproject.toml")
        self.assertEqual(self.cats()["E"].sub_scores["E3_TaskValidation"], 0)
        self.write("services/api/pyproject.toml")
        self.assertEqual(self.cats()["E"].sub_scores["E3_TaskValidation"], 2)

    def test_virtualenvs_and_installed_packages_are_not_explored(self):
        self.write("src/app.py")
        self.write("CLAUDE.md", "# demo\n")
        before = score.build_report(self.repo, "ko")
        for d in (".tox/py312/lib/python3.12/site-packages", ".nox/t/lib", "vendor/site-packages",
                  "env/lib", "my-tools/lib", "packages/py-env/lib", "node_modules"):
            self.write(f"{d}/demo/pyproject.toml")
            self.write(f"{d}/demo/mod.py")
            self.write(f"{d}/demo/README.md", "`src/none.py`\n")
            self.write(f"{d}/demo/agent-results.json", "{}")
        for d in ("env", "my-tools", "packages/py-env"):   # 이름이 무엇이든 가상환경
            self.write(f"{d}/pyvenv.cfg", "home = /usr/bin\n")
        after = score.build_report(self.repo, "ko")
        for k, c in before.categories.items():
            self.assertEqual((after.categories[k].score, after.categories[k].evidence), (c.score, c.evidence), k)
        self.assertEqual(after.meta["modules_total"], before.meta["modules_total"])
        self.assertEqual(after.meta["context_files_total"], before.meta["context_files_total"])

    def test_folder_named_env_without_pyvenv_cfg_is_explored(self):
        self.write("env/service/pyproject.toml")
        self.assertEqual(self.cats()["E"].sub_scores["E3_TaskValidation"], 2)

    def test_checkout_location_does_not_change_the_score(self):
        totals = []
        for parent in ("plain", ".cache", "build"):
            self.repo = Path(self._tmp.name).resolve() / parent / "demo"
            self.write("agent-results.json", "{}")
            self.write("node_modules/x/agent-results.json", "{}")
            self.write("src/app.py")
            report = score.build_report(self.repo, "ko")
            self.assertEqual(report.categories["G"].evidence["metric_files"], ["agent-results.json"], parent)
            totals.append(report.total)
        self.assertEqual(len(set(totals)), 1, totals)


class RootContext(Base):
    def score_with(self, name: str) -> tuple[int, int, object]:
        self.write("app/main.py")
        p = self.write(name, "# Guide\n")
        r = score.build_report(self.repo)
        p.unlink()
        return r.total, r.categories["A"].score, r.categories["A"].evidence["root_context"]

    def test_agents_only_scores_like_claude_only(self):
        a, c = self.score_with("AGENTS.md"), self.score_with("CLAUDE.md")
        self.assertEqual(a[:2], c[:2])
        self.assertEqual((a[2], c[2]), ("AGENTS.md", "CLAUDE.md"))

    def test_agents_only_is_not_penalised(self):
        self.write("AGENTS.md", "# Guide\n")
        self.write("app/main.py")
        self.write("app/AGENTS.md", "# App\n")
        a = self.cats()["A"]
        self.assertEqual((a.score, a.findings), (15, []))

    def test_symlinked_pair_is_counted_once(self):
        self.write("AGENTS.md", "see app/gone.py\n")
        (self.repo / "CLAUDE.md").symlink_to("AGENTS.md")
        r = score.build_report(self.repo)
        self.assertEqual(r.meta["context_files_total"], 1)
        self.assertEqual(r.categories["E"].evidence["ref_broken"], 1)


class EmptyRepo(Base):
    def test_empty_repo(self):
        r = score.build_report(self.repo)
        a = r.categories["A"]
        self.assertEqual((a.score, a.evidence["core_modules"], r.meta["modules_total"]), (0, 0, 0))
        self.assertNotIn("0개:", " ".join(a.findings))
        self.assertEqual(r.grade, "AI-Hostile")
        self.assertEqual(fill.auto_values(score.serialize(r))["COVERED_MODULES"], "0")

    def test_missing_path_is_an_error(self):
        r = subprocess.run([sys.executable, "-I", str(SCORE), str(self.repo / "nope")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class SingleApp(Base):
    def rels(self):
        return [m.rel for m in score.find_core_modules(self.repo)]

    def test_domains_are_modules_and_src_keeps_the_rest(self):
        for d in ("cart", "login"):
            self.write(f"src/features/{d}/index.ts")
        self.write("src/lib/util.ts")
        self.assertEqual(self.rels(), ["src", "src/features/cart", "src/features/login"])
        self.assertEqual(score.find_core_modules(self.repo)[0].code_files, 1)

    def test_src_is_not_a_module_when_only_domains_hold_code(self):
        for d in ("cart", "login"):
            self.write(f"src/domains/{d}/index.ts")
        self.assertEqual(self.rels(), ["src/domains/cart", "src/domains/login"])

    def test_one_code_domain_is_not_expanded(self):
        self.write("src/modules/cart/index.ts")
        self.write("src/modules/assets/logo.txt")
        self.assertEqual(self.rels(), ["src"])

    def test_domains_inherit_the_src_guide(self):
        """src 안내 하나로 잘 적은 저장소가 도메인 인식 때문에 깎이지 않는다."""
        for d in ("cart", "login", "search"):
            self.write(f"src/features/{d}/index.ts")
        self.write("src/AGENTS.md", "# Purpose\n# Patterns\n# Dependencies\nNote: x\n")
        cats = self.cats()
        self.assertEqual((cats["A"].evidence["coverage_ratio"], cats["C"].score), (1.0, 16))

    def test_domain_docs_raise_coverage(self):
        self.write("AGENTS.md", "# Guide\n")
        for d in ("cart", "login", "search"):
            self.write(f"src/features/{d}/index.ts")
        self.assertEqual(self.cats()["A"].score, 0)
        for d in ("cart", "login", "search"):
            self.write(f"src/features/{d}/AGENTS.md", "# D\n")
        self.assertEqual(self.cats()["A"].score, 15)


class Freshness(Base):
    def f(self):
        return self.cats()["F"]

    def test_git_commit_time_wins_over_mtime(self):
        """clone하면 파일 시각은 모두 같다. 커밋 시각으로는 낡았다."""
        self.git("init", "-q")
        self.commit("app/AGENTS.md", "# A\n", T0)
        self.commit("app/sub/main.py", "x = 1\n", T0 + 60 * DAY)
        for p in ("app/AGENTS.md", "app/sub/main.py"):
            os.utime(self.repo / p, (T0, T0))
        e = self.f().evidence
        self.assertEqual((e["time_basis"], e["drifted_modules"]), ("git", 1))

    def test_old_mtime_alone_is_not_drift_in_git(self):
        self.git("init", "-q")
        self.commit("app/AGENTS.md", "# A\n", T0)
        self.commit("app/main.py", "x = 1\n", T0 + DAY)
        os.utime(self.repo / "app/AGENTS.md", (T0 - 400 * DAY, T0 - 400 * DAY))
        e = self.f().evidence
        self.assertEqual((e["time_basis"], e["drifted_modules"]), ("git", 0))

    def test_without_git_uses_mtime_and_says_so(self):
        self.write("app/AGENTS.md", "# A\n", mtime=T0)
        self.write("app/main.py", mtime=T0 + 60 * DAY)
        f = self.f()
        self.assertEqual((f.evidence["time_basis"], f.evidence["drifted_modules"]), ("mtime", 1))
        self.assertTrue(any("mtime" in x for x in f.findings))

    def test_symlinked_guide_uses_the_target_commit(self):
        self.git("init", "-q")
        (self.repo / "app").mkdir()
        (self.repo / "app/CLAUDE.md").symlink_to("AGENTS.md")
        self.git("add", "app/CLAUDE.md")
        self.git("commit", "-q", "-m", "c", when=T0)
        self.commit("app/main.py", "x = 1\n", T0 + 60 * DAY)
        self.commit("app/AGENTS.md", "# A\n", T0 + 60 * DAY)
        e = self.f().evidence
        self.assertEqual((e["time_basis"], e["drifted_modules"]), ("git", 0))

    def test_uncommitted_module_is_marked(self):
        self.git("init", "-q")
        self.commit("app/AGENTS.md", "# A\n", T0)
        self.commit("app/main.py", "x = 1\n", T0)
        self.write("new/AGENTS.md", "# N\n")
        self.write("new/main.py")
        self.assertEqual(self.f().evidence["time_basis"], "git+mtime")

    def test_shallow_clone_is_not_judged(self):
        self.git("init", "-q")
        self.commit("app/AGENTS.md", "# A\n", T0)
        self.commit("app/main.py", "x = 1\n", T0 + 60 * DAY)
        dst = Path(self._tmp.name) / "shallow"
        self.git("clone", "-q", "--depth", "1", self.repo.as_uri(), str(dst), cwd=Path(self._tmp.name))
        f = score.build_report(dst).categories["F"]
        self.assertEqual((f.evidence["time_basis"], f.score), ("shallow", 3))


class Lang(Base):
    def run_cli(self, lang: str | None):
        out = self.repo.parent / f"{lang}.json"
        cmd = [sys.executable, "-I", str(SCORE), str(self.repo), "--json", str(out)] + (["--lang", lang] if lang else [])
        r = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return r.stdout, json.loads(out.read_text(encoding="utf-8"))

    def test_english_output_has_no_korean_and_same_scores(self):
        self.write("app/main.py", "x = 1\n" * 600)
        self.write("README.md", "see app/gone.py\n" * 120)
        en_out, en = self.run_cli("en")
        ko_out, ko = self.run_cli(None)
        self.assertIsNone(re.search("[가-힣]", en_out + json.dumps(en, ensure_ascii=False)))
        self.assertIsNotNone(re.search("[가-힣]", ko_out))
        self.assertEqual((ko["meta"]["lang"], en["meta"]["lang"]), ("ko", "en"))
        self.assertEqual({k: c["score"] for k, c in en["categories"].items()},
                         {k: c["score"] for k, c in ko["categories"].items()})
        self.assertIsNone(re.search("[가-힣]", "".join(v for v in fill.auto_values(en).values())))

    def test_json_keeps_no_absolute_path(self):
        self.write("app/main.py")
        _, data = self.run_cli("ko")
        self.assertNotIn(str(self.repo.parent), json.dumps(data))

    def test_messages_have_the_same_fields_in_both_languages(self):
        fields = lambda s: sorted({f for _, f, _, _ in string.Formatter().parse(s) if f})
        for key, (ko, en) in score.MSG.items():
            self.assertEqual(fields(ko), fields(en), key)
            self.assertIsNone(re.search("[가-힣]", en), key)


class Actions(Base):
    def test_effort_is_bounded_and_label_matches_hours(self):
        for i in range(40):
            self.write(f"app/f{i}.py", "x = 1\n" * 501)
        for a in score.build_report(self.repo).actions:
            self.assertEqual(a.effort, score.effort_label(a.effort_hours))
            self.assertLessEqual(a.effort_hours, 10)


class Template(Base):
    TEXT = (ROOT / "assets" / "template.html").read_text(encoding="utf-8")
    SLOTS = set(fill.RE_SLOT.findall(TEXT))

    def skill_table(self) -> dict[str, set[str]]:
        by = {"스크립트": set(), "나": set()}
        for line in (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) == 3 and cells[1] in by:
                for name in re.findall(r"\{\{([A-Z_*]+)\}\}", cells[0]):
                    by[cells[1]] |= {f"{k}{name[1:]}" for k in "ABCDEFG"} if name.startswith("X_") else {name}
        return by

    def test_skill_table_matches_template_one_to_one(self):
        by = self.skill_table()
        auto = (by["스크립트"] - {"T_*"}) | {s for s in self.SLOTS if s.startswith("T_")}
        self.assertEqual(auto | by["나"], self.SLOTS)
        self.assertEqual(auto & by["나"], set())

    def test_script_fills_exactly_the_slots_the_table_gives_it(self):
        values = set(fill.auto_values(score.serialize(score.build_report(self.repo))))
        self.assertEqual(self.SLOTS - values, self.skill_table()["나"])
        self.assertEqual(values - self.SLOTS, set())

    def test_template_holds_no_concrete_data(self):
        body = self.TEXT[self.TEXT.index("<body>"):]
        self.assertIsNone(re.search(r"20\d\d-\d\d-\d\d", body))
        self.assertIsNone(re.search(r"[\w/]+\.(?:tsx?|jsx?|py|sql|go|rs)\b", body))
        self.assertIsNone(re.search(r"\b(?:feat|fix|main|master)/", body))
        self.assertIsNone(re.search("[가-힣]", self.TEXT))

    def test_fill_then_check(self):
        self.write("app/main.py")
        data, out = self.repo.parent / "s.json", self.repo.parent / "map.html"
        data.write_text(json.dumps(score.serialize(score.build_report(self.repo, "en"))), encoding="utf-8")
        run = lambda *a: subprocess.run([sys.executable, "-I", str(FILL), *map(str, a)], capture_output=True, text=True)
        self.assertEqual(run(data, "-o", out).returncode, 0)
        r = run("--check", out)
        self.assertEqual(r.returncode, 1)
        self.assertIn("남은 자리 10개", r.stdout)
        out.write_text(fill.RE_SLOT.sub("ok", out.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertEqual(run("--check", out).returncode, 0)

    def test_check_catches_misspelled_slots(self):
        self.assertEqual(fill.remaining("a\n{{score desc}} {{A_NOTE"), [(2, "{{score desc}}"), (2, "{{A_NOTE")])

    def test_refuses_to_write_the_template_itself(self):
        data = self.repo.parent / "s.json"
        data.write_text(json.dumps(score.serialize(score.build_report(self.repo))), encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(FILL), str(data), "-o", str(fill.TEMPLATE)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(fill.TEMPLATE.read_text(encoding="utf-8"), self.TEXT)

    def test_values_are_escaped(self):
        data = score.serialize(score.build_report(self.repo))
        data["meta"]["repo"] = "<b>x</b>"
        self.assertEqual(fill.auto_values(data)["REPO_NAME"], "&lt;b&gt;x&lt;/b&gt;")


class ThreeAgentSupport(Base):
    def test_gemini_only_scores_like_agents_and_claude(self):
        self.write("app/main.py")
        totals = {}
        roots = {}
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            p = self.write(name, "# Guide\n")
            r = score.build_report(self.repo)
            totals[name] = (r.total, r.categories["A"].score)
            roots[name] = r.categories["A"].evidence["root_context"]
            p.unlink()
        self.assertEqual(totals["GEMINI.md"], totals["CLAUDE.md"])
        self.assertEqual(totals["GEMINI.md"], totals["AGENTS.md"])
        self.assertEqual(roots["GEMINI.md"], "GEMINI.md")

    def test_agents_rules_and_codex_instructions_are_scored_and_checked(self):
        self.write("app/main.py")
        self.write("GEMINI.md", "# Guide\n")
        self.write(".agents/rules/style.md", "# Rules\nNote: see `app/main.py` and `app/missing.py`\n")
        self.write(".agents/skills/demo/SKILL.md", "---\nname: demo\ndescription: x\n---\n")
        self.write(".codex/instructions.md", "# Codex\nNote: use `app/main.py`\n")
        r = score.build_report(self.repo)
        self.assertEqual(r.meta["context_files_total"], 3)
        self.assertEqual(r.categories["A"].evidence["supported_agents"], ["codex", "antigravity"])
        self.assertEqual(r.categories["A"].evidence["agent_rule_files"], 2)
        self.assertEqual(r.categories["A"].evidence["agent_skill_dirs"], 1)
        self.assertEqual(r.extras["agent_configs"]["skill_dirs"], [".agents/skills/demo"])
        self.assertEqual(r.categories["C"].sub_scores["C_Q5_TribalStore"], 4)
        self.assertTrue(r.categories["C"].evidence["agent_rules"])
        self.assertEqual(r.categories["E"].evidence["broken_refs"], [".agents/rules/style.md: app/missing.py"])

    def test_empty_agent_rule_file_does_not_earn_tribal_store_points(self):
        self.write("app/main.py")
        self.write(".agents/rules/empty.md", "")
        c = self.cats()["C"]
        self.assertEqual(c.sub_scores["C_Q5_TribalStore"], 0)
        self.assertFalse(c.evidence["agent_rules"])

    def test_symlinked_rule_across_agents_and_claude_counted_once(self):
        self.write("app/main.py")
        self.write(".agents/rules/shared.md", "see `app/gone.py`\n")
        (self.repo / ".claude" / "rules").mkdir(parents=True)
        (self.repo / ".claude" / "rules" / "shared.md").symlink_to("../../.agents/rules/shared.md")
        r = score.build_report(self.repo)
        self.assertEqual(r.meta["context_files_total"], 1)
        self.assertEqual(r.categories["E"].evidence["ref_broken"], 1)

    def test_three_agent_ci_and_telemetry_detection(self):
        self.write("app/main.py")
        self.write("GEMINI.md", "# Guide\nAntigravity session logs enabled.\n")
        self.write(".github/workflows/check.yml", "name: check-agents\nrun: python3 check_agents.py\n")
        cats = self.cats()
        self.assertTrue(cats["F"].evidence["ctx_validation_workflow"])
        self.assertTrue(cats["G"].evidence["telemetry_hint"])

    def test_runtime_only_claude_dir_does_not_count_as_claude_support(self):
        self.write("app/main.py")
        self.write("AGENTS.md", "# Guide\n")
        self.write(".claude/.cc-writes/tmp.txt", "scratch\n")
        r = score.build_report(self.repo)
        self.assertEqual(r.categories["A"].evidence["supported_agents"], ["codex", "antigravity"])
        self.assertEqual(r.categories["A"].evidence["agent_config_dirs"], [])


class CentralDocCalibration(Base):
    def test_central_decisions_and_rules_earn_tribal_store_points(self):
        self.write("app/main.py")
        self.write("docs/DECISIONS.md", "# Decisions\nUse stdlib only.\n")
        self.write("docs/RULES.md", "# Rules\nNever skip tests.\n")
        c = self.cats()["C"]
        self.assertEqual(c.sub_scores["C_Q5_TribalStore"], 4)
        self.assertTrue(c.evidence["tribal_store"])
        self.assertEqual(c.evidence["central_docs"], ["docs/DECISIONS.md", "docs/RULES.md"])

    def test_empty_central_doc_does_not_earn_tribal_store_points(self):
        self.write("app/main.py")
        self.write("docs/DECISIONS.md", "")
        c = self.cats()["C"]
        self.assertEqual(c.sub_scores["C_Q5_TribalStore"], 0)
        self.assertEqual(c.evidence["central_docs"], [])

    def test_nested_architecture_doc_and_mermaid_counted_while_archive_ignored(self):
        self.write("app/main.py")
        self.write("docs/archive-v0/02-architecture.md", "# Old\n```mermaid\ngraph TD\nA-->B\n```\n")
        d_archive = self.cats()["D"]
        self.assertFalse(d_archive.evidence["architecture_doc"])
        self.assertFalse(d_archive.evidence["mermaid_diagrams"])
        self.write("docs/replan/04-architecture.md", "# Arch\n```mermaid\ngraph LR\nA-->B\n```\n")
        d_active = self.cats()["D"]
        self.assertTrue(d_active.evidence["architecture_doc"])
        self.assertEqual(d_active.evidence["architecture_docs"], ["docs/replan/04-architecture.md"])
        self.assertTrue(d_active.evidence["mermaid_diagrams"])
        self.assertEqual(d_active.score, 9)

    def test_singular_eval_dir_counts_in_e4_and_g(self):
        self.write("app/main.py")
        self.write("eval/cases.json", "[]\n")
        cats = self.cats()
        self.assertEqual(cats["E"].sub_scores["E4_PromptTests"], 2)
        self.assertTrue(cats["E"].evidence["evals_dir"])
        self.assertEqual(cats["G"].score, 3)
        self.assertEqual(cats["G"].evidence["eval_dirs"], ["eval"])

    def test_review_md_counts_in_e2_capped_at_four(self):
        self.write("app/main.py")
        self.write("REVIEW.md", "# Review Rules\n- R-01: keep diffs small\n")
        e1 = self.cats()["E"]
        self.assertEqual(e1.sub_scores["E2_CriticReview"], 2)
        self.assertTrue(e1.evidence["review_md"])
        self.write(".github/CODEOWNERS", "* @team\n")
        self.write(".github/PULL_REQUEST_TEMPLATE.md", "## Summary\n")
        e2 = self.cats()["E"]
        self.assertEqual(e2.sub_scores["E2_CriticReview"], 4)

    def test_empty_repo_stays_zero_in_v23(self):
        r = score.build_report(self.repo)
        self.assertEqual(r.meta["rubric_version"], "v2.3-100pt")
        self.assertEqual((r.total, r.grade), (2, "AI-Hostile"))  # E1 neutral 2/5 only

    def test_sql_migrations_excluded_from_large_code_files(self):
        self.write("db/supabase/migrations/20261213_big.sql", "SELECT 1;\n" * 600)
        self.write("lib/large.ts", "export const x = 1;\n" * 400)
        large = [str(p.relative_to(self.repo)) for p, _ in score.find_large_files(self.repo, threshold=300)]
        self.assertEqual(large, ["lib/large.ts"])


class SkillFile(unittest.TestCase):
    def test_frontmatter_and_length(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        head = text.split("---")[1]
        self.assertIn(f"name: {ROOT.name}\n", head)
        self.assertLessEqual(len(re.search(r"^description: (.+)$", head, re.M).group(1)), 350)
        self.assertLessEqual(len(text.splitlines()), 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
