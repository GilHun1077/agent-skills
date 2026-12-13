#!/usr/bin/env python3
"""verify-gate 단위 테스트 (표준 라이브러리만 사용)."""
import importlib.util
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "verify_evidence.py"


def make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """유효한 최소 PNG 바이트를 생성한다."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


VALID_REPORT = """# 검증 증거 보고서 — sample

## 1. 전과 후
- 변경 전: 버튼이 겹침
- 변경 후: 간격 16px 확보

## 2. 검증 명령 결과
- `pnpm test` → 종료 코드 0 (12/12 통과)

## 3. 직접 확인한 증거
- `01-before.png`, `02-after.png`를 직접 열어 확인함 (`shots.json` 통과)

## 4. 되돌리기 및 영향 범위
- 되돌리기: 단일 커밋 revert 가능, 영향 범위는 설정 화면 1곳

## 5. 미검증 항목 및 정리
- 미검증: 없음
- 프로세스 정리: 직접 띄운 dev 서버 PID 종료 완료
"""


class VerifyEvidenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            capture_output=True, text=True, check=False,
        )

    def test_valid_manifest_and_check_pass(self):
        (self.dir / "01-before.png").write_bytes(make_png(4, 4, (10, 20, 30)))
        (self.dir / "02-after.png").write_bytes(make_png(4, 4, (40, 50, 60)))
        (self.dir / "evidence.md").write_text(VALID_REPORT, encoding="utf-8")

        r1 = self.run_cli("manifest", str(self.dir), "--json")
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        m = json.loads(r1.stdout)
        self.assertEqual(m["artifact_count"], 2)
        self.assertEqual(m["errors"], [])

        r2 = self.run_cli("check", str(self.dir), "--json")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        c = json.loads(r2.stdout)
        self.assertTrue(c["passed"])
        self.assertEqual(c["errors"], [])

    def test_duplicate_hash_fails_unless_allowed(self):
        same = make_png(4, 4, (99, 99, 99))
        (self.dir / "01-done.png").write_bytes(same)
        (self.dir / "02-reload.png").write_bytes(same)
        (self.dir / "evidence.md").write_text(VALID_REPORT, encoding="utf-8")

        r_fail = self.run_cli("manifest", str(self.dir), "--json")
        self.assertEqual(r_fail.returncode, 1)
        codes = {e["code"] for e in json.loads(r_fail.stdout)["errors"]}
        self.assertIn("duplicate-hash", codes)

        r_ok = self.run_cli("manifest", str(self.dir), "--allow-duplicate", "01-done.png=02-reload.png", "--json")
        self.assertEqual(r_ok.returncode, 0)
        r_chk = self.run_cli("check", str(self.dir), "--json")
        self.assertEqual(r_chk.returncode, 0)

    def test_empty_and_corrupt_png_fail(self):
        (self.dir / "01-empty.png").write_bytes(b"")
        (self.dir / "02-corrupt.png").write_bytes(b"not-a-png-at-all")
        (self.dir / "evidence.md").write_text(VALID_REPORT, encoding="utf-8")

        r = self.run_cli("manifest", str(self.dir), "--json")
        self.assertEqual(r.returncode, 1)
        codes = {e["code"] for e in json.loads(r.stdout)["errors"]}
        self.assertIn("empty-file", codes)
        self.assertIn("invalid-png", codes)

    def test_manifest_tampering_and_untracked_file_fail(self):
        (self.dir / "01-a.png").write_bytes(make_png(2, 2, (1, 2, 3)))
        (self.dir / "evidence.md").write_text(VALID_REPORT, encoding="utf-8")
        self.assertEqual(self.run_cli("manifest", str(self.dir)).returncode, 0)

        # Modify file after manifest + add untracked image
        (self.dir / "01-a.png").write_bytes(make_png(2, 2, (9, 9, 9)))
        (self.dir / "02-extra.png").write_bytes(make_png(2, 2, (5, 5, 5)))
        r = self.run_cli("check", str(self.dir), "--json")
        self.assertEqual(r.returncode, 1)
        codes = {e["code"] for e in json.loads(r.stdout)["errors"]}
        self.assertIn("manifest-hash-mismatch", codes)
        self.assertIn("manifest-untracked-file", codes)

    def test_missing_report_sections_and_secret_leak_fail(self):
        (self.dir / "01-a.png").write_bytes(make_png(2, 2, (1, 2, 3)))
        self.assertEqual(self.run_cli("manifest", str(self.dir)).returncode, 0)
        fake_token = "ghp_" + "a" * 30
        fake_home = "/Us" + "ers/tester/app"
        bad_report = f"# 증거\n변경 요약만 적음. 토큰 {fake_token} 경로 {fake_home}\n"
        (self.dir / "evidence.md").write_text(bad_report, encoding="utf-8")
        r = self.run_cli("check", str(self.dir), "--json")
        self.assertEqual(r.returncode, 1)
        out = json.loads(r.stdout)
        err_codes = {e["code"] for e in out["errors"]}
        warn_codes = {w["code"] for w in out["warnings"]}
        self.assertIn("secret-leak", err_codes)
        self.assertIn("missing-rollback_scope", err_codes)
        self.assertIn("abs-home-path", warn_codes)

    def test_missing_directory_returns_exit_2(self):
        r = self.run_cli("check", str(self.dir / "nope"))
        self.assertEqual(r.returncode, 2)

    def test_svg_artifacts_valid_and_invalid(self):
        (self.dir / "01-ok.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>\n', encoding="utf-8")
        (self.dir / "02-bad.svg").write_text("not svg content\n", encoding="utf-8")
        r = self.run_cli("manifest", str(self.dir), "--json")
        self.assertEqual(r.returncode, 1)
        codes = {e["code"] for e in json.loads(r.stdout)["errors"]}
        self.assertIn("invalid-svg", codes)


class SkillContractTest(unittest.TestCase):
    def test_skill_md_meets_repo_rules(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 100)
        self.assertIn("name: verify-gate", text)
        for heading in ("## 언제 쓰나", "## 순서", "## 근거", "## 하지 말 것", "## 답 형식"):
            self.assertIn(heading, text)
        self.assertNotRegex(text, r"/(Users|home)/\w")


if __name__ == "__main__":
    unittest.main(verbosity=2)
