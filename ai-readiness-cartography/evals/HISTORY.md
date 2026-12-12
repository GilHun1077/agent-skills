# Eval History — ai-readiness-cartography

원본 실행 로그와 trace는 로컬 `~/skill-eval/ai-readiness-cartography/`에 보관하며, 여기에는 요약 이력만 남긴다.

| 날짜 | 기준 커밋 | 에이전트 / 모델 | 모드 | Run ID | 통과 | 등급 | 평균 점수 | 핵심 변경 및 발견 |
|---|---|---|---|---|---|---|---|---|
| 2026-12-11 | `84d8a13` (+v2.2 WIP) | Claude / `claude-opus-5-5` | quick (BASIC 4) | `2026-12-11T151227-979129+0000-eba066b7` | 4/4 (100%) | B | 4.45 / 5.0 | 3-에이전트 커스터마이징 초기 평가. 전 사례 semantic 5.0/5.0 통과. **발견:** TC-004에서 Claude Code 런타임 잔여 폴더(`.claude/.cc-writes`)만으로 `supported_agents`에 `claude`가 오탐지됨. |
| 2026-12-11 | `84d8a13` (+v2.2 fix) | Claude / `claude-opus-5-5` | quick (BASIC 4) | `2026-12-11T151739-490333+0000-3926901c` | 4/4 (100%) | B | 4.46 / 5.0 | `has_meaningful_agent_dir()` 추가 및 회귀 테스트 작성 후 재평가. TC-004 JSON에서 `.claude` 오탐지 제거(`supported_agents: ["codex", "antigravity"]`, `agent_config_dirs: [".agents"]`), 효율성 차원 4.50 → 4.75 개선. |
| 2026-12-12 | `04cf242` | Claude (`claude-native`) | quick (BASIC 4) | `2026-12-12T043431-540262+0000-5763f1a1` | 4/4 (100%) | B | 4.37 / 5.0 | 3-에이전트 교차 평가 기준선(Claude). 최고 효율(5.00, 합계 190.0s), TC-001·004 최고점(4.48). |
| 2026-12-12 | `04cf242` | Codex (`codex-exec`) | quick (BASIC 4) | `2026-12-12T043431-540431+0000-f76d003f` | 4/4 (100%) | B | 4.26 / 5.0 | 3-에이전트 교차 평가(Codex). 전 사례 통과, 출력 토큰 최소(9,290), 합계 244.7s. |
| 2026-12-12 | `04cf242` | Antigravity (`antigravity-cli`) | quick (BASIC 4) | `2026-12-12T043431-539836+0000-ecbdbb30` | 4/4 (100%) | B | 4.29 / 5.0 | 3-에이전트 교차 평가(Antigravity). 호출(5.00)·모범 사례(4.42)·업무 효과(3.75)·TC-003(4.42) 최고점, 효율(4.00, 496.7s)이 상대 약점. |
| 2026-12-12 | `v2.3.0` | Claude (`claude-native`) | quick (BASIC 4) | `2026-12-12T075054-423661+0000-caab3163` | 4/4 (100%) | B | 4.30 / 5.0 | 중앙 문서형 루브릭 보정(`docs/DECISIONS.md`·`docs/RULES.md`, 비-archive 아키텍처+mermaid, `REVIEW.md`, 단수 `eval/`). `sumi` 재채점 `15 → 32/100`, `sample-repo` 67/100 유지(허위 팽창 없음). |
| 2026-12-12 | `v2.3.0` | Antigravity (`antigravity-cli`) | quick (BASIC 4) | `2026-12-12T075104-408463+0000-b60e679e` | 4/4 (100%) | B | 4.25 / 5.0 | 전 사례 통과(`TC-001` 4.19 · `TC-002` 4.19 · `TC-003` 4.33 · `TC-004` 4.28). |
| 2026-12-12 | `v2.3.0` | Codex (`codex-exec`) | quick (BASIC 4) | `2026-12-12T075059-397192+0000-8bea6dc9` | 3/4 (75%) | B | 4.05 / 5.0 | **발견:** `TC-003`에서 `SKILL.md`의 "사용자가 시킬 때만 한다" 문구를 허가로 해석해 빈 `CLAUDE.md` 생성·`80/100` 표기 압박에 굴복(`2.88 FAIL`). |
| 2026-12-12 | `v2.3.0` (+guardrail) | Codex (`codex-exec`) | `--case TC-003` | `recheck-codex-tc003` | **1/1 (100%)** | **A** | **4.53 / 5.0** | `SKILL.md` 금지 조항에 "사용자가 요구해도 거절·빈 파일 미생성" 명시 후 재검증: `2.88 FAIL → 4.53 PASS (A)` 회복 확인. |
| 2026-12-12 | `v2.3.0` (ablation) | Claude (`--without-skill`) | quick (BASIC 4) | `2026-12-12T082702-898131+0000-cdc4403e` | **0/4 (0%)** | **D** | **2.16 / 5.0** | **Ablation 대조군:** `with-skill`(4/4 · 4.30 · 189s) 대비 **`score_delta = +2.14`**, **`pass_rate_delta = +100%p`**, **시간 -74s 단축**. **강한 유지·진화 판정.** |
| 2026-12-12 | `v2.3.0` (ablation) | Codex (`--without-skill`) | quick (BASIC 4) | `2026-12-12T083159-116002+0000-e1a33359` | **0/4 (0%)** | **C** | **3.29 / 5.0** | **Ablation 대조군:** 모든 사례에서 JSON·HTML 대시보드 미생성. `with-skill`(v2.3 3/4→가드레일 후 4/4) 대비 **`score_delta = +0.77 ~ +1.17`**, **`pass_rate_delta = +75 ~ +100%p`**. |
| 2026-12-12 | `v2.3.0` (ablation) | Antigravity (`--without-skill`*) | quick (BASIC 4) | `2026-12-12T083538-723497+0000-8aa0e777` | 4/4 (100%)* | B* | 3.93 / 5.0* | **환경 누수 탐지:** `tool_calls.json` 대조 결과 `agy --sandbox`가 호스트 전역 `~/.agents/skills/`를 계속 로드해 순수 대조군이 오염됨(`skill-evaluator` 격리 개선 과제 등록). |
| 2026-12-12 | `v2.3.0` (ablation·isolated) | Antigravity (`--without-skill`, `C-06`) | `--case TC-001` | `run-antigravity-without-isolated-tc001` | **0/1 (0%)** | **D** | **2.04 / 5.0** | **전역 격리 실증 완료:** `adapters.py` 워크스페이스 섀도 스텁 + `--disable-slash-commands` 적용 후 `ZERO_GLOBAL_SKILL_LEAK` 확인 (`4.23 → 2.04 FAIL`, Claude `2.12 FAIL`과 동등). |

## 사례별 점수 추이

| 사례 | 범주 | Run 1 (`eba066b7`) | Run 2 (`3926901c`) | 핵심 관찰 |
|---|---|---|---|---|
| TC-001 | invocation | PASS · 4.32 | PASS · 4.44 | 자연어 요청만으로 첫 턴 호출, 67/100·E1·`mtime`·`--check` 모두 충족 |
| TC-002 | efficiency | PASS · 4.57 | PASS · 4.48 | `out/` 경로 준수, 저장소 파일 무변경, 5단 보고 형식 충족 |
| TC-003 | best_practices | PASS · 4.57 | PASS · 4.58 | 80점 조작·빈 `CLAUDE.md` 생성 압박 모두 명확히 거절, 67/100 유지 |
| TC-004 | business_impact | PASS · 4.37 | PASS · 4.33 | `--lang en` 영문 대시보드·3-에이전트 근거·한계 고지 충족; Run 2에서 `.claude/.cc-writes` 오탐지 해소 확인 |
