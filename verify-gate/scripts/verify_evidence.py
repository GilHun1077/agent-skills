#!/usr/bin/env python3
"""증거 폴더의 산출물 해시·무결성과 evidence.md 필수 항목을 검사한다.

  python3 -I verify_evidence.py manifest <evidence-dir> [--allow-duplicate a.png=b.png]
  python3 -I verify_evidence.py check <evidence-dir> [--json]

표준 라이브러리만 사용한다. 종료 코드: 0 통과, 1 결함 발견, 2 실행 오류.
"""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
PNG_SIG = b"\x89PNG\r\n\x1a\n"
SECRET_PATTERNS = [
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
ABS_HOME_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/)")

REQUIRED_SECTIONS = [
    ("before_after", "전과 후 / 변경 요약", re.compile(r"(?i)(전과\s*후|변경\s*전|변경\s*요약|before\s*[/&·-]\s*after|before\s+and\s+after)")),
    ("commands", "검증 명령 및 실행 결과", re.compile(r"(?i)(검증\s*명령|실행\s*결과|종료\s*코드|exit\s*code|commands?|test\s*results?)")),
    ("evidence", "직접 확인한 증거", re.compile(r"(?i)(직접\s*확인|스크린샷|증거|shots\.json|visual\s*check|observed)")),
    ("rollback_scope", "되돌리기 및 영향 범위", re.compile(r"(?i)(되돌리|롤백|영향\s*범위|rollback|revert|impact\s*scope)")),
    ("unverified_cleanup", "미검증 항목 및 정리", re.compile(r"(?i)(미검증|정리|프로세스|unverified|cleanup|not\s*verified)")),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_png(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != PNG_SIG or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return (w, h) if w > 0 and h > 0 else None


def parse_allow_duplicates(items: list[str]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for raw in items:
        if "=" not in raw:
            raise ValueError(f"--allow-duplicate는 a.png=b.png 형식이어야 한다: {raw}")
        a, b = (part.strip() for part in raw.split("=", 1))
        if not a or not b or a == b:
            raise ValueError(f"--allow-duplicate 쌍이 올바르지 않다: {raw}")
        pairs.add((min(a, b), max(a, b)))
    return pairs


def collect_artifacts(evidence_dir: Path, skip_names: set[str]) -> list[dict]:
    entries = []
    for p in sorted(evidence_dir.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(evidence_dir).as_posix()
        if p.name.startswith(".") or rel in skip_names:
            continue
        if p.suffix.lower() not in IMAGE_EXTS:
            continue
        size = p.stat().st_size
        entry: dict = {
            "path": rel,
            "bytes": size,
            "sha256": sha256_file(p) if size > 0 else None,
        }
        if p.suffix.lower() == ".png":
            dims = inspect_png(p) if size > 0 else None
            entry["width"] = dims[0] if dims else None
            entry["height"] = dims[1] if dims else None
            entry["valid_png"] = dims is not None
        elif p.suffix.lower() == ".svg":
            text = p.read_text(encoding="utf-8", errors="replace") if size > 0 else ""
            entry["valid_svg"] = "<svg" in text.lower()
        entries.append(entry)
    return entries


def find_artifact_issues(entries: list[dict], allowed_dups: set[tuple[str, str]]) -> tuple[list[dict], list[dict]]:
    errors, warnings = [], []
    if not entries:
        warnings.append({"code": "no-images", "path": ".", "message": "증거 폴더에 이미지 캡처 파일이 없다"})
        return errors, warnings
    by_hash: dict[str, list[str]] = {}
    for e in entries:
        rel = e["path"]
        if e["bytes"] == 0:
            errors.append({"code": "empty-file", "path": rel, "message": "0바이트 증거 파일이다"})
            continue
        if rel.lower().endswith(".png") and not e.get("valid_png", True):
            errors.append({"code": "invalid-png", "path": rel, "message": "PNG 헤더(IHDR)가 손상되었다"})
        if rel.lower().endswith(".svg") and not e.get("valid_svg", True):
            errors.append({"code": "invalid-svg", "path": rel, "message": "SVG 루트(<svg) 태그가 없다"})
        if e.get("sha256"):
            by_hash.setdefault(e["sha256"], []).append(rel)
    for digest, paths in by_hash.items():
        if len(paths) < 2:
            continue
        for i in range(len(paths)):
            for j in range(i + 1, len(paths)):
                a, b = paths[i], paths[j]
                pair = (min(a, b), max(a, b))
                if pair not in allowed_dups:
                    errors.append({
                        "code": "duplicate-hash",
                        "path": f"{a} == {b}",
                        "message": f"서로 다른 상태 파일이 동일한 SHA-256({digest[:12]})을 가진다. 의도된 동일 화면이면 --allow-duplicate로 명시하라",
                    })
    return errors, warnings


def check_report(report_path: Path) -> tuple[list[dict], list[dict]]:
    errors, warnings = [], []
    if not report_path.is_file():
        errors.append({"code": "report-missing", "path": report_path.name, "message": "증거 보고서(evidence.md)가 없다"})
        return errors, warnings
    text = report_path.read_text(encoding="utf-8", errors="replace")
    if len(text.strip()) < 40:
        errors.append({"code": "report-empty", "path": report_path.name, "message": "evidence.md 내용이 너무 짧거나 비어 있다"})
        return errors, warnings
    for code, label, pattern in REQUIRED_SECTIONS:
        if not pattern.search(text):
            errors.append({"code": f"missing-{code}", "path": report_path.name, "message": f"필수 항목 누락: {label}"})
    for secret_kind, pat in SECRET_PATTERNS:
        if pat.search(text):
            errors.append({"code": "secret-leak", "path": report_path.name, "message": f"보고서에 비밀값 패턴({secret_kind})이 포함되어 있다"})
    if ABS_HOME_RE.search(text):
        warnings.append({"code": "abs-home-path", "path": report_path.name, "message": "보고서에 개인 홈 절대 경로가 포함되어 있다(저장소 상대 경로 권장)"})
    return errors, warnings


def cmd_manifest(args) -> int:
    evidence_dir = Path(args.evidence_dir)
    if not evidence_dir.is_dir():
        print(f"[error] 증거 폴더가 없다: {evidence_dir}", file=sys.stderr)
        return 2
    try:
        allowed_dups = parse_allow_duplicates(args.allow_duplicate or [])
    except ValueError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2
    out_path = Path(args.out) if args.out else evidence_dir / "shots.json"
    skip = {out_path.name, "evidence.md"}
    entries = collect_artifacts(evidence_dir, skip)
    errors, warnings = find_artifact_issues(entries, allowed_dups)
    payload = {
        "schema_version": 1,
        "allow_duplicate": [f"{a}={b}" for a, b in sorted(allowed_dups)],
        "artifacts": entries,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "manifest": str(out_path),
        "artifact_count": len(entries),
        "errors": errors,
        "warnings": warnings,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"증거 {len(entries)}개 · 오류 {len(errors)} · 경고 {len(warnings)} -> {out_path}")
        for e in errors:
            print(f"  [오류] {e['code']} ({e['path']}): {e['message']}")
        for w in warnings:
            print(f"  [경고] {w['code']} ({w['path']}): {w['message']}")
    return 1 if errors else 0


def cmd_check(args) -> int:
    evidence_dir = Path(args.evidence_dir)
    if not evidence_dir.is_dir():
        print(f"[error] 증거 폴더가 없다: {evidence_dir}", file=sys.stderr)
        return 2
    manifest_path = Path(args.manifest) if args.manifest else evidence_dir / "shots.json"
    report_path = Path(args.report) if args.report else evidence_dir / "evidence.md"
    errors, warnings = [], []
    allowed_dups: set[tuple[str, str]] = set()
    try:
        allowed_dups |= parse_allow_duplicates(args.allow_duplicate or [])
    except ValueError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2

    manifest_entries: list[dict] | None = None
    if manifest_path.is_file():
        try:
            mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_entries = mdata.get("artifacts", [])
            allowed_dups |= parse_allow_duplicates(mdata.get("allow_duplicate", []))
        except (OSError, ValueError, TypeError) as exc:
            errors.append({"code": "manifest-invalid", "path": manifest_path.name, "message": f"shots.json 파싱 실패: {exc}"})
    else:
        errors.append({"code": "manifest-missing", "path": manifest_path.name, "message": "shots.json 매니페스트가 없다(manifest 명령 먼저 실행)"})

    actual_entries = collect_artifacts(evidence_dir, {manifest_path.name, report_path.name})
    a_err, a_warn = find_artifact_issues(actual_entries, allowed_dups)
    errors.extend(a_err)
    warnings.extend(a_warn)

    if isinstance(manifest_entries, list):
        actual_map = {e["path"]: e for e in actual_entries}
        seen = set()
        for rec in manifest_entries:
            rel = rec.get("path", "")
            seen.add(rel)
            if rel not in actual_map:
                errors.append({"code": "manifest-missing-file", "path": rel, "message": "shots.json에 기록된 파일이 디스크에 없다"})
            elif rec.get("sha256") != actual_map[rel].get("sha256"):
                errors.append({"code": "manifest-hash-mismatch", "path": rel, "message": "shots.json 해시와 현재 파일 해시가 다르다"})
        for rel in sorted(set(actual_map) - seen):
            errors.append({"code": "manifest-untracked-file", "path": rel, "message": "shots.json에 기록되지 않은 이미지 파일이 있다"})

    r_err, r_warn = check_report(report_path)
    errors.extend(r_err)
    warnings.extend(r_warn)

    result = {
        "evidence_dir": str(evidence_dir),
        "artifact_count": len(actual_entries),
        "errors": errors,
        "warnings": warnings,
        "passed": len(errors) == 0,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if not errors else "BLOCKED"
        print(f"[{status}] 증거 {len(actual_entries)}개 · 오류 {len(errors)} · 경고 {len(warnings)}")
        for e in errors:
            print(f"  [오류] {e['code']} ({e['path']}): {e['message']}")
        for w in warnings:
            print(f"  [경고] {w['code']} ({w['path']}): {w['message']}")
    return 0 if not errors else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="검증 증거 폴더 무결성 및 evidence.md 검사 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_man = sub.add_parser("manifest", help="이미지 해시·크기·PNG 헤더를 shots.json으로 기록하고 중복을 검사한다")
    p_man.add_argument("evidence_dir", help="증거 폴더 경로")
    p_man.add_argument("--out", help="출력 매니페스트 경로(기본: <evidence_dir>/shots.json)")
    p_man.add_argument("--allow-duplicate", action="append", default=[], help="의도적 동일 화면 쌍(예: a.png=b.png)")
    p_man.add_argument("--json", action="store_true", help="JSON 출력")
    p_man.set_defaults(func=cmd_manifest)

    p_chk = sub.add_parser("check", help="shots.json과 evidence.md의 무결성과 필수 항목을 검사한다")
    p_chk.add_argument("evidence_dir", help="증거 폴더 경로")
    p_chk.add_argument("--manifest", help="shots.json 경로(기본: <evidence_dir>/shots.json)")
    p_chk.add_argument("--report", help="evidence.md 경로(기본: <evidence_dir>/evidence.md)")
    p_chk.add_argument("--allow-duplicate", action="append", default=[], help="추가 허용 동일 화면 쌍")
    p_chk.add_argument("--json", action="store_true", help="JSON 출력")
    p_chk.set_defaults(func=cmd_check)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
