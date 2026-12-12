# 지속적 스킬 평가(Eval) & 진화 워크플로우

이 저장소의 스킬은 한 번 만들고 끝내지 않는다. **실전 프로젝트 적용 → 실패 수집 → 정량 Eval → 개선 → 회귀 검증**의 닫힌 루프로 능력을 계속 끌어올린다.

## 1. 4단계 유지보수 루프

```text
[1] 정적 관문 (매 커밋)
    check_repo.py --tests + skills_lint.py --root . --fail-on error
            │
            ▼
[2] 실전 프로젝트 적용 (Field Test)
    실제 프로젝트에 1개 스킬씩 적용 (Claude · Codex · Antigravity)
    └─ 오동작 발견 시 프롬프트·맥락·실패 이유 기록
            │
            ▼
[3] 회귀 사례화 & 베이스라인 측정 (Eval Gate)
    eval-writer로 <스킬>/evals/eval_criteria.yaml에 회귀 사례 추가
    └─ 수정 전: uv run skill-evaluator/scripts/evaluate.py <스킬> --criteria ... --quick --yes
            │
            ▼
[4] 개선 & 전후 비교 기록 (Evolve)
    스킬 수정 → 동일 기준으로 재평가 → compare_report.py 전후 비교
    └─ 통과/개선 확인 후 <스킬>/evals/HISTORY.md에 요약 기록 및 커밋
```

## 2. 명령어 치트시트

### A. 환경 점검 (최초 1회)
```bash
uv run skill-evaluator/scripts/evaluate.py doctor
```

### B. 정적 검증 (커밋 전 필수)
```bash
python3 scripts/check_repo.py --tests
python3 skills-lint/scripts/skills_lint.py --root . --fail-on error
```

### C. 평가 기준 초안 생성 및 검토 (`eval-writer` / `prepare`)
```bash
# 사례만 생성하고 멈춘다 (비용 절감 + 사람이 먼저 검토)
uv run skill-evaluator/scripts/evaluate.py <스킬명>

# 기존 기준 스키마 검증 (유료 모델 호출 없음)
uv run skill-evaluator/scripts/evaluate.py validate <스킬명>/evals/eval_criteria.yaml
```

### D. 빠른 반복 Eval & 3-에이전트 비교 (`--quick`: 사례 4개, 채점 1회)
```bash
# Claude / Codex / Antigravity 각각 동일 기준으로 평가
uv run skill-evaluator/scripts/evaluate.py <스킬명> \
  --criteria <스킬명>/evals/eval_criteria.yaml \
  --agent claude --quick --yes

uv run skill-evaluator/scripts/evaluate.py <스킬명> \
  --criteria <스킬명>/evals/eval_criteria.yaml \
  --agent codex --quick --yes

uv run skill-evaluator/scripts/evaluate.py <스킬명> \
  --criteria <스킬명>/evals/eval_criteria.yaml \
  --agent antigravity --quick --yes

# 에이전트 간 비교 HTML 생성
uv run skill-evaluator/scripts/evaluate.py compare RUN_CLAUDE RUN_CODEX --output compare-claude-codex.html
```

### E. 배포/대규모 수정 전후 정밀 비교 (`--rigorous`: 사례 10개, 채점 3회 중앙값)
```bash
uv run skill-evaluator/scripts/evaluate.py <스킬명> \
  --criteria <스킬명>/evals/eval_criteria.yaml \
  --rigorous --yes

# 전후 보고서 비교
uv run skill-evaluator/scripts/compare_report.py \
  ~/skill-eval/<스킬명>/<before-run-id>/summary.json \
  ~/skill-eval/<스킬명>/<after-run-id>/summary.json
```

> 주의: 스킬 실행에 파일 쓰기/편집/명령 실행이 필요할 때만 `--allow-tool Write`, `--allow-tool Edit`, `--allow-tool Bash`를 명시적으로 부여한다.

## 3. 실전 실패 → 회귀 Eval 사례 추가 규칙

실제 프로젝트에서 아래 유형의 문제가 나오면, 스킬 본문을 고치기 전에 먼저 `<스킬>/evals/eval_criteria.yaml`에 사례를 1개 추가한다:

1. **미트리거 (False Negative)**: 써야 하는 자연어 요청인데 스킬이 안 켜짐 → `invocation` 양성 사례 추가
2. **오트리거 (False Positive)**: 쓰면 안 되는 요청인데 스킬이 켜짐 → `invocation` 음성 사례 추가
3. **절차·관문 누락**: 확인 단계나 스크립트 실행을 건너뛰고 추정으로 답함 → `critical` 루브릭 항목 추가
4. **에이전트 간 불일치**: Claude에서는 통과했는데 Codex나 Antigravity에서 깨짐 → 중립화 수정 후 3-에이전트 스모크 체크에 기록

## 4. 이력 기록 템플릿 (`<스킬>/evals/HISTORY.md`)

원본 실행 로그와 대용량 trace는 `~/skill-eval/`(로컬)에 남기고, git 저장소에는 요약 이력만 유지한다(비밀값·개인 경로 제외).

```markdown
# Eval History — <skill-name>

| 날짜 | 커밋 | 에이전트 / 모델 | 기준 버전 | 통과 | 등급 | 핵심 변경 및 발견 |
|---|---|---|---|---|---|---|
| YYYY-MM-DD | `abc1234` | Claude / <model> | quick (4) | 3/4 | C | 초기 베이스라인: TC-003 절차 누락 |
| YYYY-MM-DD | `def5678` | Claude / <model> | quick (4) | 4/4 | A | 완료 기준 문구 보강 후 전 사례 통과 |
```

## 5. 스킬 포트폴리오 수명주기 (유동적 추가 · 개선 · 은퇴)

스킬은 한 번 넣으면 평생 유지하는 자산이 아니다. 에이전트 모델과 기본 도구가 발전하면 예전에는 필요했던 스킬이 오히려 컨텍스트만 차지할 수 있다. 정기 평가와 실전 체감에 따라 모든 스킬을 아래 4가지 상태로 유동적으로 결정한다:

| 판정 | 기준 (Eval / Ablation / 실전 근거) | 실행 |
|---|---|---|
| **유지·진화 (Keep & Evolve)** | 스킬을 켰을 때 기본 에이전트 대비 품질·신뢰성·속도 향상이 뚜렷함 | 실전 실패 사례를 `eval_criteria.yaml`에 추가하며 지속 개선 |
| **전환·재설계 (Transform)** | 방향은 유효하지만 구조가 낡았거나 특정 에이전트에 묶여 있음 | 3-에이전트 구조로 재작성하거나 다른 스킬과 통합·분리 |
| **신규 추가 (Add)** | 반복되는 실전 병목이나 새 워크플로우가 확인됨 | 작은 스펙 + 초기 `eval_criteria.yaml`과 함께 신규 폴더로 추가 |
| **은퇴·삭제 (Retire / Prune)** | 기본 에이전트 단독 실행(without-skill)과 차이가 없거나 더 이상 쓰지 않음 | `--unlink`로 링크 해제 후 폴더·메타데이터 정리(`CHANGELOG.md`에 사유 기록) |

## 6. 3-에이전트 완벽 동기화 & 개선 로드맵

- **현재 (Tier 1 + Tier 2 완료)**:
  - 12개 활성 스킬 전체를 `scripts/sync_skills.py --apply`로 Claude · Codex · Antigravity에 단일 원본 심볼릭 링크 연결.
  - 정적 검사(`check_repo.py` + `skills-lint`)는 3-에이전트 경로와 규격을 모두 검증(`오류 0 · 경고 0`).
  - 행동 평가(`skill-evaluator`)는 `--agent claude|codex|antigravity` 3개 어댑터를 모두 지원해 동일 `eval_criteria.yaml`로 3-에이전트 실행 및 `compare` 비교 채점이 가능하다(독립 채점은 Claude 사용, Bash/MCP mock은 현재 Claude 전용).
- **그룹 B·C 남은 3-에이전트 고도화 대상**:
  - `workflow-orchestrator`: 3-에이전트 서브에이전트 위임 패턴 실전 검증 및 튜닝.
  - `codex-review`: 현재 에이전트에 따라 다른 제공사 모델을 부르는 양방향 교차 리뷰로 확장.
  - `chief-of-staff`: Antigravity 워커 라우팅 및 기존 프로젝트 운영 패턴 통합.
  - `improve-token-efficiency` / `disk-cleanup-analyzer`: Codex·Antigravity 세션 로그 및 작업 폴더 판정 확장(또는 실전 효용 평가 후 유지/은퇴 판단).

## 7. 첫 번째 파일럿 커스터마이징 계획

1. **`ai-readiness-cartography`**
   - 커스터마이징: `.agents/`(Antigravity) 및 멀티에이전트 규칙 감지를 채점 루브릭·스크립트에 반영.
   - 실전 적용: 실제 구현 프로젝트 저장소에 적용해 점수·지도 생성 → 개선 항목 도출.
   - Eval: `eval-writer`로 `eval_criteria.yaml` 작성 → 수정 전후 `skill-evaluator --quick` 비교 및 `evals/HISTORY.md` 시작.
2. **`pr-review-lite`**
   - 커스터마이징: Next.js/TypeScript/Supabase 기반 프로젝트용 `REVIEW.md` 규칙 작성 흐름 다듬기 + 3-에이전트 로컬 리뷰 검증.
   - 실전 적용: 실제 구현 프로젝트에 `REVIEW.md` 생성 및 로컬 브랜치 리뷰 실행.
   - Eval: 실제 PR/브랜치에서 놓친 규칙 위반을 회귀 사례로 축적.
