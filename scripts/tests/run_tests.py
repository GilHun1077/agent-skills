#!/usr/bin/env python3
"""scripts/sync_skills.py 단위 테스트 (임시 홈/저장소만 사용, 실제 홈 폴더 미접근)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "sync_skills.py"


class SyncSkillsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="sync-skills-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.repo = self.tmp / "repo"
        self.home.mkdir()
        self.repo.mkdir()
        for name in ("alpha", "beta"):
            d = self.repo / name
            d.mkdir()
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: test\n---\n", encoding="utf-8")

    def run_sync(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--repo-root", str(self.repo), *args],
            capture_output=True,
            text=True,
            env=dict(os.environ, HOME=str(self.home)),
        )

    def test_dry_run_makes_no_changes(self) -> None:
        r = self.run_sync("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["mode"], "dry-run")
        self.assertEqual(data["counts"]["would_link"], 6)
        self.assertFalse((self.home / ".agents/skills").exists())
        self.assertFalse((self.home / ".claude/skills").exists())
        self.assertFalse((self.home / ".codex/skills").exists())

    def test_apply_and_idempotent_second_run(self) -> None:
        r1 = self.run_sync("--apply", "--json")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertEqual(d1["counts"]["linked"], 6)
        for root in (".agents/skills", ".claude/skills", ".codex/skills"):
            for name in ("alpha", "beta"):
                link = self.home / root / name
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), (self.repo / name).resolve())

        r2 = self.run_sync("--apply", "--json")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertEqual(d2["counts"], {"ok": 6})

    def test_conflict_protection_and_replace_with_backup(self) -> None:
        existing = self.home / ".claude/skills/alpha"
        existing.mkdir(parents=True)
        (existing / "custom.txt").write_text("keep-me", encoding="utf-8")

        r_dry = self.run_sync("--agents", "claude", "--skills", "alpha", "--json")
        self.assertEqual(r_dry.returncode, 1)
        self.assertEqual(json.loads(r_dry.stdout)["counts"]["conflict"], 1)

        backup_dir = self.tmp / "backups"
        r_rep = self.run_sync(
            "--agents", "claude", "--skills", "alpha",
            "--apply", "--replace", "--backup", "--backup-dir", str(backup_dir), "--json",
        )
        self.assertEqual(r_rep.returncode, 0, r_rep.stderr)
        data = json.loads(r_rep.stdout)
        self.assertEqual(data["counts"]["replaced"], 1)
        self.assertTrue(existing.is_symlink())
        self.assertEqual((backup_dir / "claude/alpha/custom.txt").read_text(encoding="utf-8"), "keep-me")

    def test_unlink_only_removes_repo_links(self) -> None:
        self.run_sync("--agents", "claude", "--apply")
        other_src = self.tmp / "other-skill"
        other_src.mkdir()
        os.symlink(other_src, self.home / ".claude/skills/gamma")

        r = self.run_sync("--agents", "claude", "--unlink", "--apply", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["counts"]["unlinked"], 2)
        self.assertFalse((self.home / ".claude/skills/alpha").exists())
        self.assertTrue((self.home / ".claude/skills/gamma").is_symlink())

    def test_project_mode_deduplicates_agents_dir(self) -> None:
        proj = self.tmp / "my-proj"
        proj.mkdir()
        r = self.run_sync("--project", str(proj), "--skills", "alpha", "--apply", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        # antigravity and codex share .agents/skills, claude uses .claude/skills -> 2 links
        self.assertEqual(data["counts"]["linked"], 2)
        self.assertTrue((proj / ".agents/skills/alpha").is_symlink())
        self.assertTrue((proj / ".claude/skills/alpha").is_symlink())


class SkillsBoardTest(unittest.TestCase):
    def test_board_snapshot_outputs_valid_json(self) -> None:
        repo_root = HERE.parent.parent
        board_script = HERE.parent / "skills_board.py"
        r = subprocess.run(
            [sys.executable, "-I", str(board_script), "--stdout", "--repo-root", str(repo_root)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["metrics"]["total_skills"], len(data["skills"]))
        self.assertGreaterEqual(data["metrics"]["total_skills"], 12)
        self.assertGreaterEqual(data["metrics"]["evaluated"], 2)
        names = {s["name"] for s in data["skills"]}
        self.assertIn("ai-readiness-cartography", names)
        self.assertIn("pr-review-lite", names)
        self.assertIn("skill-evaluator", names)
        self.assertIn("verify-gate", names)
        self.assertIsInstance(data["attention"], list)
        self.assertTrue(data["eval_timeline"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
