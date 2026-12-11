# 이 저장소에서 일할 때

- 스킬 하나 = 루트 폴더 하나(`name`과 폴더 이름이 같다). 설치한 경로가 깨지므로 폴더를 옮기거나 이름을 바꾸지 않는다.
- **3-에이전트 공용 원칙(Claude Code · Codex · Antigravity)**:
  - `SKILL.md`는 [Agent Skills 규격](https://agentskills.io/specification)의 표준 frontmatter를 우선한다.
  - 본문에 특정 호스트 전용 경로(`~/.claude/skills/...`)나 도구명을 하드코딩하지 않는다. 에이전트별 한계가 있는 스킬은 `compatibility`와 README에 명시한다.
  - 로컬 설치는 복사 대신 `python3 scripts/sync_skills.py --apply` 심볼릭 링크를 사용한다(`~/.agents/skills`, `~/.claude/skills`, `~/.codex/skills`).
- 새 스킬이나 지원 종료는 네 곳을 함께 고친다: `README.md`, `README.en.md`, `.claude-plugin/marketplace.json`, `skills.sh.json`. `python3 scripts/check_repo.py`가 어긋난 곳을 알려 준다.
- `SKILL.md`는 100줄 안쪽. 네 칸이 있다: 언제 쓰나(쓰지 않는 때) · 순서(단계마다 완료 기준) · 근거(무엇을 실행해 보이나) · 하지 말 것. 자세한 것은 `references/`, 계산과 검사는 `scripts/`.
- 정해진 동작은 코드로, 판단이 필요한 것만 문장으로 쓴다. 계산을 모델에게 시키지 않는다.
- 스크립트는 표준 라이브러리만. 삭제·게시·푸시·외부 전송은 기본 꺼짐이고 사용자 승인 뒤에만 한다.
- 고친 버그마다 `tests/run_tests.py`에 재현 테스트 하나, 실전 프로젝트에서 찾은 스킬 오동작마다 `<스킬>/evals/eval_criteria.yaml`에 회귀 eval 사례 하나를 추가한다.
- 스킬을 고친 뒤에는 `docs/EVAL_WORKFLOW.md`에 따라 전후 eval을 비교하고 `<스킬>/evals/HISTORY.md`에 결과를 남긴다.
- **유동적 포트폴리오 원칙(추가·개선·은퇴)**: 스킬은 영구 유지 대상이 아니다. 에이전트 자체 능력이 올라가 스킬 유무 차이(ablation)가 사라지면 과감히 삭제하거나 다른 스킬로 통합·재설계하고, 새 필요에 따라 신규 스킬을 추가한다.
- 모델 이름·가격·버전은 본문에 박지 않는다. 꼭 쓰면 확인한 날짜와 출처를 단다.
- 다른 사람의 스킬을 복사해 넣지 않는다. README의 "함께 쓰는 남의 스킬"에서 링크한다.
- 커밋 전에 `python3 scripts/check_repo.py --tests`와 `python3 skills-lint/scripts/skills_lint.py --root . --fail-on error`.
