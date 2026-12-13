# agent-skills — Shared Skills for Claude, Codex & Antigravity

[한국어](README.md) · [Continuous Eval Workflow](docs/EVAL_WORKFLOW.md) · [Changelog](CHANGELOG.md) · MIT · Upstream: [jha0313/skills_repo](https://github.com/jha0313/skills_repo)

When you hand work to an AI agent, three jobs stay with you: **understanding it, verifying it, and choosing what to look at next.** This fork maintains personal custom skills compatible across **Claude Code**, **Codex**, and **Antigravity**, continuously improved through real-project field testing and automated evaluations.

## Sync Across All 3 Agents

```bash
python3 scripts/sync_skills.py            # dry-run preview
python3 scripts/sync_skills.py --apply    # symlink into ~/.agents/skills, ~/.claude/skills, ~/.codex/skills
```

Or install via `npx skills`:

```bash
npx skills add GilHun1077/agent-skills
```

Claude Code plugin: `/plugin marketplace add GilHun1077/agent-skills` → `/plugin install agent-skills@agent-skills`

| Group | Skill | What it does |
|---|---|---|
| Understand | [into](into/README.md) | Skeletons only: best reading order for a PR, repo, design doc, paper, thread, skill or curriculum at three depths, plus quiz / shorts / longform outputs |
| Delegate | [chief-of-staff](chief-of-staff/README.md) | One session manages multiple projects, routes tasks to workers, and surfaces the top items needing attention |
| Delegate | [workflow-orchestrator](workflow-orchestrator/README.md) | Runs one task end to end through delegated research, planning, building, verification and review |
| Verify | [codex-review](codex-review/README.md) | Sends a review to another vendor's model and acts only on confirmed findings |
| Verify | [pr-review-lite](pr-review-lite/README.md) | Builds a `REVIEW.md` of repository rules, reviews a local branch against it, or installs per-PR GitHub Actions review |
| Verify | [skill-evaluator](skill-evaluator/README.md) | Runs a skill in isolated sessions and grades each case with cited evidence |
| Verify | [eval-writer](eval-writer/README.md) | Writes reproducible evaluation criteria (`eval_criteria.yaml`) before changing a skill |
| Verify | [skills-lint](skills-lint/README.md) | Finds spec violations, trigger overlaps, broken links, and stale paths across Claude/Codex/Antigravity skill roots |
| Verify | [verify-gate](verify-gate/README.md) | Pre-completion verification gate enforcing automated checks, screenshot hash/manifest integrity (`verify_evidence.py`), and process cleanup |
| Tidy up | [time-convert](time-convert/README.md) | Time zones, weekdays and time left, computed by a script |
| Tidy up | [disk-cleanup-analyzer](disk-cleanup-analyzer/README.md) | macOS disk usage report that protects AI session folders |
| Tidy up | [improve-token-efficiency](improve-token-efficiency/README.md) | Tokens and cost per project from session logs |
| Prepare a repo | [ai-readiness-cartography](ai-readiness-cartography/README.md) | Scores how ready a repository is for agents and draws a map (`--lang en`) |
