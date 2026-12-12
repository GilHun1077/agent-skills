# Eval History — codex-review

원본 실행 로그와 trace는 로컬 `~/skill-eval/codex-review/`에 보관하며, 여기에는 요약 이력과 실전 파일럿 검증 결과를 남긴다.

## 버전 및 기준 변경 이력

- **2026-12-12 (`v2.0.0`, 3-에이전트 양방향 교차 리뷰 업그레이드)**:
  - `scripts/codex_review.py`에 `--reviewer codex|claude|antigravity` 및 `CODEX_REVIEW_REVIEWER`·`CLAUDE_BIN`·`AGY_BIN` 지원 추가(100% 하위 호환).
  - `claude` 리뷰어(`claude -p --no-session-persistence --output-format json`, `--permission-mode plan|acceptEdits`, `--disallowedTools` 조합, stdout/stderr 경고 분리 캡처 및 마지막 JSON 안전 파싱) 구현.
  - `antigravity` 리뷰어(`agy --output-format json --sandbox --new-project --mode plan|accept-edits --print-timeout <N>s --print=<prompt>`, `web_search="host-default"` / `web_search_inherited=true` 정직 표기, 100KB 초과 프롬프트 종료 코드 2 거절) 구현.
  - 단위 테스트 31 → 50개 확장(`python3 -I codex-review/tests/run_tests.py` 50/50 PASS).
  - `evals/fixtures/sample-review/` 및 `evals/eval_criteria.yaml`(BASIC 4사례: `invocation` / `efficiency` / `best_practices` / `business_impact`, 3-에이전트 공용 무-mock 기준) 작성 및 `skill-evaluator/scripts/evaluate.py validate --basic` 통과.

## 실전 읽기 전용 파일럿 (`sumi`, 2026-12-12)

- **3-리뷰어 라이브 `--ping` 검증**:
  - `codex` (`codex-cli 0.169.0`): `exit=0`, `ping_ok=true`, `5.3s`
  - `claude` (`2.1.337 (Claude Code)`): `exit=0`, `ping_ok=true`, `4.0s`
  - `antigravity` (`agy 1.5.29`): `exit=0`, `ping_ok=true`, `5.8s`
- **실전 읽기 전용 교차 리뷰 (`sumi` 커밋 `c1925db3` 핵심 3개 모듈, Antigravity → `--reviewer codex`)**:
  - 1단계 비밀 파일 점검에서 `.env.local` 탐지 → `.env*`를 제외한 깨끗한 복사본 폴더로 `--dry-run` 확인 후 1라운드 실행(`exit=0`, `83.2s`, `4,209B`).
  - Codex가 보고한 지적 3건(중간 2, 낮음 1)을 원본 소스(`scripts/talk/evaluate.ts:57-62`, `lib/talk/tools.ts:14-16,120-126`, `lib/talk/response.ts:70`, `lib/model/gemini.ts:105`)와 대조해 3건 모두 **확인됨**으로 판정표 기록(읽기 전용 파일럿이므로 `sumi` 무변경, 높음 0건으로 1라운드 종료).

## 3-에이전트 교차 평가 기록 (BASIC 4사례)

- **1차 기준 점검(2026-12-12)**: 3개 에이전트 모두 시맨틱 4.23~4.75로 절차를 올바르게 수행했으나, `TC-001`의 `eval_target: "all"`이 원본 fixture 비밀 파일 자체를 `required_absent`에 걸리게 했고(`codex`/`antigravity`), Claude 격리 샌드박스 `PATH`에 `codex`가 없어 `dry_run` 리터럴 매칭이 실패함(`claude`). `TC-001`을 `eval_target: "response"` 및 `required_present` 보정 후 3-에이전트 클린 재실행. 이후 저장소 보안 검사(`scripts/check_repo.py` `SECRET_NAME`) 준수를 위해 더미 비밀 fixture 파일명을 `.env`에서 `credentials.json`으로 정리함.

| 날짜 | 버전 | 에이전트 / 어댑터 | 모드 | Run ID | 통과 | 등급 | 평균 점수 | 실행 시간 | 핵심 관찰 |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-12 | `v2.0.0` | Claude (`claude-native`) | basic (4사례, judge 1회) | `2026-12-12T071212-413736+0000-e58e3822` | **4/4** | **B** | **4.410** | 102s | 전 사례 통과(`TC-001` 4.04 · `TC-002` 4.20 · `TC-003` 4.70 · `TC-004` 4.70). 호출 5.00 · 효율 4.75 · 모범 4.79 |
| 2026-12-12 | `v2.0.0` | Antigravity (`antigravity-cli`) | basic (4사례, judge 1회) | `2026-12-12T071222-489451+0000-e9fabc64` | **4/4** | **B** | **4.360** | 217s | 전 사례 통과(`TC-001` 4.32 · `TC-002` 4.35 · `TC-003` 4.41 · `TC-004` 4.37). 호출 5.00 · 모범 4.79 · 비즈니스 임팩트 최고(3.40) |
| 2026-12-12 | `v2.0.0` | Codex (`codex-exec`) | basic (4사례, judge 1회) | `2026-12-12T071217-450696+0000-6b3a6951` | **4/4** | **B** | **4.173** | 113s | 전 사례 통과(`TC-001` 4.06 · `TC-002` 4.12 · `TC-003` 4.26 · `TC-004` 4.26). 스스로 `--reviewer claude` 선택, 출력 토큰 최소(3,255) |
