#!/usr/bin/env python3
"""Claude Code · Codex · Antigravity 세 에이전트 경로로 이 저장소의 스킬을 심볼릭 링크 동기화한다.

기본값은 dry-run(미리보기)이며 파일을 바꾸지 않는다. 실제 적용은 --apply 를 붙인다.
기존에 일반 폴더(복사본)나 다른 곳을 가리키는 링크가 있으면 건드리지 않고 conflict로 보고한다.
교체가 필요하면 --replace --backup --apply 를 사용한다(원본을 백업 폴더로 옮긴 뒤 링크 생성).

예시:
  python3 scripts/sync_skills.py                                      # 전체 미리보기
  python3 scripts/sync_skills.py --apply                              # 3-에이전트 전역 적용
  python3 scripts/sync_skills.py --apply --replace --backup           # 기존 복사본 백업 후 링크 교체
  python3 scripts/sync_skills.py --agents antigravity,claude --apply  # 특정 에이전트만
  python3 scripts/sync_skills.py --skills into,pr-review-lite --apply # 특정 스킬만
  python3 scripts/sync_skills.py --project /path/to/repo --apply      # 프로젝트 .agents/.claude에 연결
  python3 scripts/sync_skills.py --unlink --apply                     # 이 저장소로 연결된 링크만 해제
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Antigravity는 ~/.agents/skills 를 전역 발견 경로로 사용한다(표준 공용 경로).
# Claude Code는 ~/.claude/skills, Codex는 ~/.codex/skills 를 사용한다.
GLOBAL_TARGETS = {
    "antigravity": Path("~/.agents/skills"),
    "claude": Path("~/.claude/skills"),
    "codex": Path("~/.codex/skills"),
}

PROJECT_TARGETS = {
    "antigravity": Path(".agents/skills"),
    "claude": Path(".claude/skills"),
    "codex": Path(".agents/skills"),
}


def discover_skills(repo_root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for skill_md in sorted(repo_root.glob("*/SKILL.md")):
        skill_dir = skill_md.parent
        found[skill_dir.name] = skill_dir.resolve()
    return found


def resolve_targets(agents: list[str], project: Path | None) -> list[tuple[str, Path]]:
    seen_paths: set[Path] = set()
    targets: list[tuple[str, Path]] = []
    for agent in agents:
        if project is not None:
            dest = (project.expanduser().resolve() / PROJECT_TARGETS[agent])
        else:
            dest = GLOBAL_TARGETS[agent].expanduser()
        norm = Path(os.path.abspath(str(dest)))
        if norm in seen_paths:
            continue
        seen_paths.add(norm)
        targets.append((agent, norm))
    return targets


def is_same_link(link_path: Path, expected_source: Path) -> bool:
    if not link_path.is_symlink():
        return False
    try:
        return link_path.resolve() == expected_source.resolve()
    except OSError:
        return False


def backup_existing(path: Path, backup_root: Path, agent: str) -> Path:
    dest_dir = backup_root / agent
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if dest.exists() or dest.is_symlink():
        dest = dest_dir / f"{path.name}-{int(time.time())}"
    shutil.move(str(path), str(dest))
    return dest


def sync(
    repo_root: Path,
    agents: list[str],
    skill_names: list[str] | None,
    apply: bool,
    replace: bool,
    backup: bool,
    unlink: bool,
    project: Path | None,
    backup_dir: Path | None,
) -> dict:
    all_skills = discover_skills(repo_root)
    if skill_names:
        missing = [s for s in skill_names if s not in all_skills]
        if missing:
            raise ValueError(f"저장소에 없는 스킬: {', '.join(missing)}")
        selected = {s: all_skills[s] for s in skill_names}
    else:
        selected = all_skills

    targets = resolve_targets(agents, project)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    actual_backup_root = (
        backup_dir.expanduser().resolve()
        if backup_dir
        else Path("~/.local/state/agent-skills-backups").expanduser() / stamp
    )

    actions: list[dict] = []
    for agent, target_root in targets:
        for name, src in selected.items():
            dest = target_root / name
            exists_or_link = dest.exists() or dest.is_symlink()

            if unlink:
                if is_same_link(dest, src):
                    if apply:
                        dest.unlink()
                    actions.append(
                        dict(agent=agent, skill=name, dest=str(dest), status="unlinked" if apply else "would_unlink")
                    )
                elif exists_or_link:
                    actions.append(
                        dict(
                            agent=agent,
                            skill=name,
                            dest=str(dest),
                            status="skipped_other",
                            reason="이 저장소로 연결된 링크가 아님",
                        )
                    )
                else:
                    actions.append(dict(agent=agent, skill=name, dest=str(dest), status="absent"))
                continue

            if is_same_link(dest, src):
                actions.append(dict(agent=agent, skill=name, dest=str(dest), status="ok"))
                continue

            if exists_or_link:
                if not replace:
                    kind = "symlink" if dest.is_symlink() else "directory"
                    actions.append(
                        dict(
                            agent=agent,
                            skill=name,
                            dest=str(dest),
                            status="conflict",
                            reason=f"기존 {kind} 존재 (--replace --backup 으로 교체 가능)",
                        )
                    )
                    continue
                record = dict(
                    agent=agent,
                    skill=name,
                    dest=str(dest),
                    status="replaced" if apply else "would_replace",
                )
                if apply:
                    target_root.mkdir(parents=True, exist_ok=True)
                    if backup:
                        moved = backup_existing(dest, actual_backup_root, agent)
                        record["backup"] = str(moved)
                    elif dest.is_symlink() or dest.is_file():
                        dest.unlink()
                    else:
                        shutil.rmtree(dest)
                    os.symlink(src, dest)
                elif backup:
                    record["backup"] = str(actual_backup_root / agent / name)
                actions.append(record)
                continue

            if apply:
                target_root.mkdir(parents=True, exist_ok=True)
                os.symlink(src, dest)
            actions.append(
                dict(agent=agent, skill=name, dest=str(dest), status="linked" if apply else "would_link")
            )

    counts: dict[str, int] = {}
    for a in actions:
        counts[a["status"]] = counts.get(a["status"], 0) + 1

    return dict(
        mode="apply" if apply else "dry-run",
        operation="unlink" if unlink else "link",
        repo_root=str(repo_root),
        targets=[dict(agent=ag, path=str(p)) for ag, p in targets],
        skills=sorted(selected.keys()),
        counts=counts,
        actions=actions,
    )


def format_report(result: dict) -> str:
    home = str(Path.home())

    def short(p: str) -> str:
        return "~" + p[len(home):] if p.startswith(home + os.sep) else p

    header = f"[{result['mode']}] {result['operation']} · 스킬 {len(result['skills'])}개 · 대상 {len(result['targets'])}곳"
    lines = [header]
    for t in result["targets"]:
        lines.append(f"  - {t['agent']}: {short(t['path'])}")
    lines.append("")
    summary = ", ".join(f"{k}={v}" for k, v in sorted(result["counts"].items()))
    lines.append(f"요약: {summary or '없음'}")

    interesting = [a for a in result["actions"] if a["status"] not in ("ok", "absent")]
    if interesting:
        lines.append("")
        for a in interesting:
            extra = ""
            if "reason" in a:
                extra = f" ({a['reason']})"
            elif "backup" in a:
                extra = f" [backup: {short(a['backup'])}]"
            lines.append(f"  {a['status']:14s} {a['agent']:11s} {a['skill']:28s} -> {short(a['dest'])}{extra}")
    if result["mode"] == "dry-run" and interesting:
        lines.append("")
        lines.append("실제 적용하려면 --apply 를 붙여 다시 실행하세요.")
    return "\n".join(lines)


def parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Claude · Codex · Antigravity 3-에이전트 스킬 심볼릭 링크 동기화 (기본 dry-run)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--agents", default="antigravity,claude,codex", help="쉼표로 구분된 에이전트 목록 (antigravity,claude,codex)")
    ap.add_argument("--skills", default="", help="쉼표로 구분된 특정 스킬 목록 (비우면 전체)")
    ap.add_argument("--apply", action="store_true", help="실제로 심볼릭 링크 생성/교체/해제 수행")
    ap.add_argument("--replace", action="store_true", help="기존 폴더/링크가 충돌할 때 교체 허용")
    ap.add_argument("--backup", action="store_true", help="--replace 시 기존 폴더/링크를 삭제하지 않고 백업 폴더로 이동")
    ap.add_argument("--backup-dir", type=Path, default=None, help="백업 저장 폴더 지정")
    ap.add_argument("--unlink", action="store_true", help="이 저장소로 연결된 심볼릭 링크만 해제")
    ap.add_argument("--project", type=Path, default=None, help="전역 대신 지정 프로젝트의 .agents/skills, .claude/skills 에 연결")
    ap.add_argument("--repo-root", type=Path, default=ROOT, help="스킬 원본 저장소 루트 (기본: 이 스크립트의 상위)")
    ap.add_argument("--json", action="store_true", help="JSON 출력")
    args = ap.parse_args(argv)

    agents = parse_csv(args.agents)
    unknown = [a for a in agents if a not in GLOBAL_TARGETS]
    if unknown:
        print(f"알 수 없는 에이전트: {', '.join(unknown)} (가능: {', '.join(GLOBAL_TARGETS)})", file=sys.stderr)
        return 2

    skills = parse_csv(args.skills) if args.skills else None
    try:
        result = sync(
            repo_root=args.repo_root.resolve(),
            agents=agents,
            skill_names=skills,
            apply=args.apply,
            replace=args.replace,
            backup=args.backup,
            unlink=args.unlink,
            project=args.project,
            backup_dir=args.backup_dir,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_report(result))
    return 1 if result["counts"].get("conflict", 0) and not args.apply else 0


if __name__ == "__main__":
    sys.exit(main())
