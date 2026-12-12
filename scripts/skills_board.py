#!/usr/bin/env python3
"""agent-skills 관제 보드(Herdr skills-board 모드)용 실시간 JSON 스냅숏 수집기.

표준 라이브러리만 사용하며 읽기 전용이다(파일을 수정하지 않는다).

사용:
  python3 -I scripts/skills_board.py --stdout   # Herdr 모드용 JSON 출력
  python3 -I scripts/skills_board.py --print    # 터미널 요약 출력
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "skills-lint" / "scripts"))

import skills_lint  # noqa: E402
import sync_skills  # noqa: E402


def run_git(repo: Path, *args: str) -> str:
    try:
        r = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def parse_frontmatter(path: Path) -> tuple[dict[str, str], int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}, len(lines)
    out: dict[str, str] = {}
    key: str | None = None
    for line in m.group(1).splitlines():
        k = re.match(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$", line)
        if k:
            key = k.group(1)
            val = k.group(2).strip()
            out[key] = "" if re.fullmatch(r"[>|][+-]?", val) else val.strip("'\"")
        elif key and line.startswith((" ", "\t")):
            sub = re.match(r"^\s+version:\s*(.+)$", line)
            if key == "metadata" and sub:
                out["version"] = sub.group(1).strip().strip("'\"")
            else:
                out[key] = (out[key] + " " + line.strip()).strip()
    return out, len(lines)


def parse_history_md(path: Path) -> list[dict[str, str]]:
    """evals/HISTORY.md의 첫 번째 마크다운 요약 표를 파싱한다."""
    if not path.is_file():
        return []
    rows: list[dict[str, str]] = []
    headers: list[str] = []
    in_table = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip().strip("`") for c in line.strip("|").split("|")]
        if not headers:
            headers = cells
            continue
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            in_table = True
            continue
        if in_table and len(cells) >= 5:
            entry = {headers[i]: cells[i] for i in range(min(len(headers), len(cells)))}
            # Normalize column variations between skills
            agent_raw = entry.get("에이전트 / 모델", "")
            agent = (
                "antigravity"
                if "antigravity" in agent_raw.lower()
                else "codex"
                if "codex" in agent_raw.lower()
                else "claude"
                if "claude" in agent_raw.lower()
                else agent_raw
            )
            rows.append(
                {
                    "date": entry.get("날짜", ""),
                    "agent": agent,
                    "agent_label": agent_raw,
                    "run_id": entry.get("Run ID") or entry.get("실행 ID") or "",
                    "passed": entry.get("통과", ""),
                    "grade": entry.get("등급", ""),
                    "score": entry.get("평균 점수") or entry.get("종합 점수") or "",
                    "note": entry.get("핵심 변경 및 발견", ""),
                }
            )
    return rows


def collect_git(repo: Path) -> dict:
    branch = run_git(repo, "branch", "--show-current") or "detached"
    head = run_git(repo, "rev-parse", "--short", "HEAD")
    dirty_raw = run_git(repo, "status", "--short")
    dirty_files = [line for line in dirty_raw.splitlines() if line.strip()]
    ahead_origin = behind_origin = 0
    ab = run_git(repo, "rev-list", "--left-right", "--count", "HEAD...origin/main")
    if ab and len(ab.split()) == 2:
        ahead_origin, behind_origin = map(int, ab.split())
    behind_upstream = 0
    up = run_git(repo, "rev-list", "--count", "HEAD..upstream/main")
    if up.isdigit():
        behind_upstream = int(up)
    log_raw = run_git(
        repo, "log", "-n", "12", "--date=short", "--pretty=format:%h\t%ad\t%s"
    )
    commits = []
    for line in log_raw.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            commits.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
    return {
        "branch": branch,
        "head": head,
        "dirty_count": len(dirty_files),
        "dirty_files": dirty_files[:10],
        "ahead_origin": ahead_origin,
        "behind_origin": behind_origin,
        "behind_upstream": behind_upstream,
        "recent_commits": commits,
    }


def recent_skill_commits(repo: Path, skill_name: str, limit: int = 3) -> list[dict]:
    raw = run_git(
        repo,
        "log",
        f"-n{limit}",
        "--date=short",
        "--pretty=format:%h\t%ad\t%s",
        "--",
        skill_name,
    )
    out = []
    for line in raw.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            out.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
    return out


def build_snapshot(repo_root: Path = ROOT) -> dict:
    roadmap_path = repo_root / "docs" / "SKILLS_ROADMAP.json"
    roadmap = (
        json.loads(roadmap_path.read_text(encoding="utf-8"))
        if roadmap_path.is_file()
        else {}
    )
    skill_meta_map: dict = roadmap.get("skills", {})

    # Live repo lint
    lint_res = skills_lint.lint([str(repo_root)], True, set())
    lint_by_name = {item["name"]: item for item in lint_res.get("items", [])}
    lint_issues = lint_res.get("issues", [])

    # Live 3-agent sync status (dry-run, read-only)
    sync_res = sync_skills.sync(
        repo_root=repo_root,
        agents=["antigravity", "claude", "codex"],
        skill_names=None,
        apply=False,
        replace=False,
        backup=False,
        unlink=False,
        project=None,
        backup_dir=None,
    )
    sync_by_skill: dict[str, dict[str, str]] = {}
    sync_by_agent: dict[str, dict[str, int]] = {
        a: {"ok": 0, "missing": 0, "conflict": 0}
        for a in ("claude", "codex", "antigravity")
    }
    for act in sync_res.get("actions", []):
        ag, sk, st = act["agent"], act["skill"], act["status"]
        sync_by_skill.setdefault(sk, {})[ag] = st
        bucket = "ok" if st == "ok" else "conflict" if st == "conflict" else "missing"
        sync_by_agent[ag][bucket] += 1

    git_info = collect_git(repo_root)

    skills_list = []
    all_eval_runs = []
    evaluated_count = 0
    full_3agent_count = 0
    tested_count = 0

    for skill_md in sorted(repo_root.glob("*/SKILL.md")):
        sdir = skill_md.parent
        name = sdir.name
        fm, line_count = parse_frontmatter(skill_md)
        meta = skill_meta_map.get(name, {})
        lint_item = lint_by_name.get(name, {})

        eval_yaml = sdir / "evals" / "eval_criteria.yaml"
        history_md = sdir / "evals" / "HISTORY.md"
        history_rows = parse_history_md(history_md)
        has_eval = eval_yaml.is_file()
        has_tests = (sdir / "tests").is_dir()
        has_scripts = (sdir / "scripts").is_dir() or (sdir / "kit").is_dir()
        if has_eval:
            evaluated_count += 1
        if has_tests:
            tested_count += 1

        agents_support = meta.get(
            "agents", {"claude": "full", "codex": "full", "antigravity": "full"}
        )
        is_full_3agent = all(
            agents_support.get(a) == "full" for a in ("claude", "codex", "antigravity")
        )
        if is_full_3agent:
            full_3agent_count += 1

        # Latest score per agent from HISTORY.md
        latest_by_agent: dict[str, dict] = {}
        for row in history_rows:
            if row["agent"] in ("claude", "codex", "antigravity"):
                latest_by_agent[row["agent"]] = row
            all_eval_runs.append({"skill": name, **row})

        eval_cases_count = 0
        if has_eval:
            try:
                raw_eval = json.loads(eval_yaml.read_text(encoding="utf-8"))
                eval_cases_count = len(raw_eval.get("test_cases", []))
            except ValueError:
                # YAML fallback: count "- id: TC-" or '"id": "TC-'
                eval_cases_count = len(
                    re.findall(
                        r'id["\']?\s*:\s*["\']?TC-\d+',
                        eval_yaml.read_text(encoding="utf-8", errors="replace"),
                    )
                )

        skills_list.append(
            {
                "name": name,
                "group": meta.get("group", "기타"),
                "tier": meta.get("tier", "A"),
                "lifecycle": meta.get("lifecycle", "유지·진화"),
                "priority": meta.get("priority", "P2"),
                "version": fm.get("version", ""),
                "lines": line_count,
                "desc_chars": lint_item.get("desc_chars", len(fm.get("description", ""))),
                "compatibility": fm.get("compatibility", ""),
                "agents": agents_support,
                "full_3agent": is_full_3agent,
                "sync": sync_by_skill.get(name, {}),
                "has_scripts": has_scripts,
                "has_tests": has_tests,
                "has_eval": has_eval,
                "eval_cases": eval_cases_count,
                "latest_eval_by_agent": latest_by_agent,
                "eval_history_count": len(history_rows),
                "summary": meta.get("summary") or fm.get("description", "")[:140],
                "when_to_use": meta.get("when_to_use", ""),
                "when_not_to_use": meta.get("when_not_to_use", ""),
                "usage_prompt": meta.get("usage_prompt", ""),
                "usage_cli": meta.get("usage_cli", ""),
                "improvements_done": meta.get("improvements_done", []),
                "next_plan": meta.get("next_plan", []),
                "recent_commits": recent_skill_commits(repo_root, name, 3),
            }
        )

    # Sort eval timeline newest first
    all_eval_runs.sort(key=lambda r: (r.get("date", ""), r.get("run_id", "")), reverse=True)

    # Compute priority attention items
    attention = []
    if lint_res["counts"]["error"] or lint_res["counts"]["warning"]:
        attention.append(
            {
                "priority": "P0",
                "level": "high",
                "title": f"skills-lint 문제 {lint_res['counts']['error']}오류 / {lint_res['counts']['warning']}경고",
                "detail": "커밋 전 skills_lint.py --root . --fail-on warning으로 규격 문제를 해결하세요.",
                "tab": "skills",
            }
        )
    sync_issues = sum(
        v["missing"] + v["conflict"] for v in sync_by_agent.values()
    )
    if sync_issues:
        attention.append(
            {
                "priority": "P0",
                "level": "high",
                "title": f"3-에이전트 심볼릭 링크 미동기화 {sync_issues}건",
                "detail": "python3 scripts/sync_skills.py --apply 로 Claude·Codex·Antigravity 링크를 맞추세요.",
                "tab": "overview",
            }
        )
    if git_info["dirty_count"]:
        attention.append(
            {
                "priority": "P1",
                "level": "medium",
                "title": f"미커밋 변경 {git_info['dirty_count']}개 파일",
                "detail": ", ".join(git_info["dirty_files"][:4]),
                "tab": "history",
            }
        )
    if git_info["ahead_origin"]:
        attention.append(
            {
                "priority": "P1",
                "level": "medium",
                "title": f"origin/main 대비 미푸시 커밋 {git_info['ahead_origin']}건",
                "detail": "검증 완료 후 git push origin main 으로 원격 저장소를 최신화하세요.",
                "tab": "history",
            }
        )
    upgrade_needed = [s["name"] for s in skills_list if not s["full_3agent"]]
    if upgrade_needed:
        attention.append(
            {
                "priority": "P1",
                "level": "high",
                "title": f"3-에이전트 완벽 호환 보강 필요 ({len(upgrade_needed)}개)",
                "detail": ", ".join(upgrade_needed) + " — 그룹 B·C 스킬을 Codex/Antigravity까지 확장 또는 은퇴 판정",
                "tab": "skills",
                "filter": "upgrade",
            }
        )
    unevaluated = [s["name"] for s in skills_list if not s["has_eval"]]
    if unevaluated:
        attention.append(
            {
                "priority": "P1",
                "level": "medium",
                "title": f"행동 Eval 미구축 스킬 {len(unevaluated)}/{len(skills_list)}개",
                "detail": "다음 우선 후보: codex-review, workflow-orchestrator, chief-of-staff (eval-writer → 3-에이전트 교차 평가)",
                "tab": "skills",
                "filter": "uneval",
            }
        )
    attention.append(
        {
            "priority": "P2",
            "level": "info",
            "title": "ai-readiness-cartography v2.3 루브릭 보정 후보",
            "detail": "sumi 실측에서 docs/DECISIONS.md · docs/RULES.md · 단수 eval/ 과소평가 확인 → 다음 사이클 개선 후보",
            "tab": "common",
        }
    )
    if git_info["behind_upstream"]:
        attention.append(
            {
                "priority": "P2",
                "level": "info",
                "title": f"Upstream(jha0313/skills_repo) 신규 커밋 {git_info['behind_upstream']}건",
                "detail": "git log HEAD..upstream/main --oneline 으로 유용한 변경사항만 선택 반영하세요.",
                "tab": "history",
            }
        )

    total = len(skills_list)
    total_sync_ok = sum(v["ok"] for v in sync_by_agent.values())
    total_sync_slots = total * 3
    done_common = len(roadmap.get("common_improvements", {}).get("done", []))
    planned_common = len(roadmap.get("common_improvements", {}).get("planned", []))

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "repo_root": str(repo_root),
        "overview": roadmap.get("overview", {}),
        "git": git_info,
        "metrics": {
            "total_skills": total,
            "full_3agent": full_3agent_count,
            "upgrade_needed": len(upgrade_needed),
            "evaluated": evaluated_count,
            "tested": tested_count,
            "lint_errors": lint_res["counts"]["error"],
            "lint_warnings": lint_res["counts"]["warning"],
            "desc_chars_total": lint_res.get("desc_chars_invocable", 0),
            "sync_ok": total_sync_ok,
            "sync_total": total_sync_slots,
            "common_done": done_common,
            "common_total": done_common + planned_common,
        },
        "sync_by_agent": sync_by_agent,
        "lint_issues": lint_issues,
        "attention": attention,
        "skills": skills_list,
        "common_improvements": roadmap.get("common_improvements", {}),
        "new_skill_candidates": roadmap.get("new_skill_candidates", []),
        "eval_timeline": all_eval_runs[:20],
    }


def format_text(data: dict) -> str:
    m = data["metrics"]
    g = data["git"]
    lines = [
        f"Agent Skills 관제 요약 ({data['generated_at']})",
        f"Git: {g['branch']}@{g['head']} (dirty {g['dirty_count']}, ahead {g['ahead_origin']}, upstream behind {g['behind_upstream']})",
        f"스킬: {m['total_skills']}개 | 3-에이전트 완벽호환 {m['full_3agent']}/{m['total_skills']} | Eval {m['evaluated']}/{m['total_skills']} | 동기화 {m['sync_ok']}/{m['sync_total']} | lint {m['lint_errors']}오류/{m['lint_warnings']}경고",
        "",
        "[중요 확인 사항]",
    ]
    for item in data["attention"]:
        lines.append(f"  [{item['priority']}] {item['title']} — {item['detail']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stdout", action="store_true", help="JSON 출력")
    ap.add_argument("--print", dest="do_print", action="store_true", help="요약 텍스트 출력")
    ap.add_argument("--repo-root", type=Path, default=ROOT)
    args = ap.parse_args(argv)

    snap = build_snapshot(args.repo_root.resolve())
    if args.do_print and not args.stdout:
        print(format_text(snap))
    else:
        print(json.dumps(snap, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
