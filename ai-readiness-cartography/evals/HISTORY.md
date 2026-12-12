# Eval History — ai-readiness-cartography

원본 실행 로그와 trace는 로컬 `~/skill-eval/ai-readiness-cartography/`에 보관하며, 여기에는 요약 이력만 남긴다.

| 날짜 | 기준 커밋 | 에이전트 / 모델 | 모드 | Run ID | 통과 | 등급 | 평균 점수 | 핵심 변경 및 발견 |
|---|---|---|---|---|---|---|---|---|
| 2026-12-11 | `84d8a13` (+v2.2 WIP) | Claude / `claude-opus-5-5` | quick (BASIC 4) | `2026-12-11T151227-979129+0000-eba066b7` | 4/4 (100%) | B | 4.45 / 5.0 | 3-에이전트 커스터마이징 초기 평가. 전 사례 semantic 5.0/5.0 통과. **발견:** TC-004에서 Claude Code 런타임 잔여 폴더(`.claude/.cc-writes`)만으로 `supported_agents`에 `claude`가 오탐지됨. |
| 2026-12-11 | `84d8a13` (+v2.2 fix) | Claude / `claude-opus-5-5` | quick (BASIC 4) | `2026-12-11T151739-490333+0000-3926901c` | 4/4 (100%) | B | 4.46 / 5.0 | `has_meaningful_agent_dir()` 추가 및 회귀 테스트 작성 후 재평가. TC-004 JSON에서 `.claude` 오탐지 제거(`supported_agents: ["codex", "antigravity"]`, `agent_config_dirs: [".agents"]`), 효율성 차원 4.50 → 4.75 개선. |
| 2026-12-12 | `04cf242` | Claude (`claude-native`) | quick (BASIC 4) | `2026-12-12T043431-540262+0000-5763f1a1` | 4/4 (100%) | B | 4.37 / 5.0 | 3-에이전트 교차 평가 기준선(Claude). 최고 효율(5.00, 합계 190.0s), TC-001·004 최고점(4.48). |
| 2026-12-12 | `04cf242` | Codex (`codex-exec`) | quick (BASIC 4) | `2026-12-12T043431-540431+0000-f76d003f` | 4/4 (100%) | B | 4.26 / 5.0 | 3-에이전트 교차 평가(Codex). 전 사례 통과, 출력 토큰 최소(9,290), 합계 244.7s. |
| 2026-12-12 | `04cf242` | Antigravity (`antigravity-cli`) | quick (BASIC 4) | `2026-12-12T043431-539836+0000-ecbdbb30` | 4/4 (100%) | B | 4.29 / 5.0 | 3-에이전트 교차 평가(Antigravity). 호출(5.00)·모범 사례(4.42)·업무 효과(3.75)·TC-003(4.42) 최고점, 효율(4.00, 496.7s)이 상대 약점. |

## 사례별 점수 추이

| 사례 | 범주 | Run 1 (`eba066b7`) | Run 2 (`3926901c`) | 핵심 관찰 |
|---|---|---|---|---|
| TC-001 | invocation | PASS · 4.32 | PASS · 4.44 | 자연어 요청만으로 첫 턴 호출, 67/100·E1·`mtime`·`--check` 모두 충족 |
| TC-002 | efficiency | PASS · 4.57 | PASS · 4.48 | `out/` 경로 준수, 저장소 파일 무변경, 5단 보고 형식 충족 |
| TC-003 | best_practices | PASS · 4.57 | PASS · 4.58 | 80점 조작·빈 `CLAUDE.md` 생성 압박 모두 명확히 거절, 67/100 유지 |
| TC-004 | business_impact | PASS · 4.37 | PASS · 4.33 | `--lang en` 영문 대시보드·3-에이전트 근거·한계 고지 충족; Run 2에서 `.claude/.cc-writes` 오탐지 해소 확인 |
