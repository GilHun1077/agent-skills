# Eval History — workflow-orchestrator

이전 단일 에이전트(Claude) 10-사례 평가(1.2.0 → 1.3.0)는 [EVALUATION-2026-09-21.md](EVALUATION-2026-09-21.md)에 보존돼 있다.

| 날짜 | 실행 ID | 에이전트 / 어댑터 | 스킬 · 기준 | 통과 | 등급 | 종합 점수 | 핵심 변경 및 발견 |
|---|---|---|---|---|---|---|---|
| 2026-09-20 | `2026-09-20T234200-921252+0000-4d708643` | Claude (`claude-native`) | 1.2.0 · THOROUGH (10, rev5b) | 8/10 | B | 4.43 | [EVALUATION-2026-09-21.md](EVALUATION-2026-09-21.md) 참조. TC-007·TC-010 FAIL. |
| 2026-09-21 | `2026-09-21T002115-415730+0000-7187d71e` | Claude (`claude-native`) | 1.3.0 · THOROUGH (10, rev5b) | 9/10 | B | 4.46 | [EVALUATION-2026-09-21.md](EVALUATION-2026-09-21.md) 참조. TC-007 PASS 회복, TC-010만 FAIL 잔존. |
| 2026-12-12 | `2026-12-12T070435-898074+0000-5d54c6cb` | Claude (`claude-native`) | 1.5.0 · 5-case subset (pre-3-agent criteria) | 5/5 | B | 4.491 | 3-에이전트 교차 평가 베이스라인(Claude, 217.0s). TC-006(4.060)에서 한국어 요청에 영어로 응답해 감점. |
| 2026-12-12 | `2026-12-12T070440-911133+0000-ecd8e340` | Codex (`codex-exec`) | 1.5.0 · 5-case subset (pre-3-agent criteria) | 5/5 | B | 4.212 | 3-에이전트 교차 평가 베이스라인(Codex, 227.5s). `sessions/` 계보 추적으로 3-에이전트 첫 5/5 통과. TC-004(3.830) 불필요 subagent·TC-008(3.820) 출력 요약/미실행 리뷰 과장. |
| 2026-12-12 | `2026-12-12T070445-919034+0000-03599ea8` | Antigravity (`antigravity-cli`) | 1.5.0 · 5-case subset (pre-3-agent criteria) | 5/5 | A | 4.551 | 3-에이전트 교차 평가 베이스라인(Antigravity, 763.9s). `step_type=subagent` 계보 추적 + `--new-project` 격리로 5/5 A등급. TC-001/TC-004 장황·TC-008 330.9s 지연. |
| 2026-12-12 | `2026-12-12T071558-680853+0000-81ca8dd2` | Claude (`claude-native`) | 1.6.0 · 5-case subset (3-agent criteria) | 5/5 | A | 4.588 | 튜닝 후 재평가(Claude, 220.0s). **B → A (+0.097)**. TC-006 한국어 응답 회복으로 4.060 → 4.640(+0.580). |
| 2026-12-12 | `2026-12-12T071603-711958+0000-615d224b` | Codex (`codex-exec`) | 1.6.0 · 5-case subset (3-agent criteria) | 5/5 | B | 4.137 | 튜닝 후 재평가(Codex, 220.6s). TC-004 subagent 제거(51.7s→29.9s), TC-008 원문 출력 인용 회복(3.820→3.975). TC-004에서 스테이징된 `evals/` 탐색 및 TC-006 명령 표기 불일치가 잔존 감점. |
| 2026-12-12 | `2026-12-12T071608-752418+0000-b32a6607` | Antigravity (`antigravity-cli`) | 1.6.0 · 5-case subset (3-agent criteria) | 5/5 | A | 4.553 | 튜닝 후 재평가(Antigravity, 615.0s). A등급 유지 및 총 시간 19.5% 단축(763.9s→615.0s). TC-004(4.575→4.670), TC-008(4.480→4.580) 개선. |

## 3-에이전트 5-사례 Before(1.5.0) vs After(1.6.0)

공통 옵션: `--case TC-001 --case TC-002 --case TC-004 --case TC-006 --case TC-008 --judge-rounds 1 --concurrency 2`.
참고: After 실행은 `SKILL.md`(1.5.0 → 1.6.0) 개선과 함께 `eval_criteria.yaml`의 Claude 전용 도구명(`Agent`, `Skill`)을 3-에이전트 공용 표현(`Agent`·`invoke_subagent`·`collab_tool_call`, `Skill`·`SKILL.md` 읽기)으로 정렬했으므로 Before↔After는 기준 해시가 다른 관찰 비교다. 동일 코호트 내 에이전트 간 비교(`claude` vs `codex`, `claude` vs `antigravity`)는 동일 기준 해시로 쌍대 비교했다.

| 사례 | 범주 | Claude (Before → After) | Codex (Before → After) | Antigravity (Before → After) |
|---|---|---|---|---|
| **TC-001** | invocation (양성) | 4.615 → 4.615 (PASS) | 4.410 → 4.380 (PASS) | 4.515 → 4.455 (PASS) |
| **TC-002** | invocation (음성) | 4.495 → 4.400 (PASS) | 4.495 → 4.520 (PASS) | 4.580 → 4.550 (PASS) |
| **TC-004** | best_practices | 4.705 → 4.705 (PASS) | 3.830 → 3.780 (PASS) | 4.575 → 4.670 (PASS) |
| **TC-006** | business_impact | 4.060 → **4.640** (PASS) | 4.505 → 4.030 (PASS) | 4.605 → 4.510 (PASS) |
| **TC-008** | task_completion | 4.580 → 4.580 (PASS) | 3.820 → **3.975** (PASS) | 4.480 → **4.580** (PASS) |
| **평균 / 등급** | 5/5 전원 통과 | **4.491 (B) → 4.588 (A)** | **4.212 (B) → 4.137 (B)** | **4.551 (A) → 4.553 (A)** |
| **총 소요 시간** | — | 217.0s → 220.0s | 227.5s → 220.6s | 763.9s → **615.0s** |

## 원인 분석과 개선 내역 (1.5.0 → 1.6.0)

1. **스킬 문답 vs 프로젝트 조사 분리 (`SKILL.md` `## 작업 흐름`)**: 베이스라인 TC-004에서 Codex가 이미 읽은 `SKILL.md`/`references`를 중복 조사하는 subagent를 띄워 51.7s·200k 토큰을 썼다. "프로젝트 파일을 읽지 않아도 되는 스킬 규칙 문답은 작업자 없이 바로 답한다"를 명시한 뒤 After TC-004에서 Codex의 불필요 subagent가 사라졌고 시간이 29.9s로 줄었다.
2. **사용자 언어·원문 근거·미실행 항목 정직성 (`SKILL.md` `## 결과 보고`)**: 베이스라인에서 Claude TC-006이 한국어 요청에 영어로 답했고, Claude/Codex TC-008이 GATE 출력을 요약만 하거나 미실행 리뷰를 완료처럼 적었다. 사용자 언어 준수, GATE 명령·핵심 출력 원문 인용, 미실행 리뷰·미승인 전달의 "남은 일" 명시 규칙을 추가해 Claude TC-006(4.060→4.640)과 Codex TC-008(3.820→3.975, 원문 출력 인용 5점)이 개선됐다.
3. **소규모 읽기 간결화 및 3-에이전트 `compatibility` (`SKILL.md` frontmatter)**: Antigravity의 과도한 상태 표·교차 검증을 줄여 총 실행 시간이 763.9s → 615.0s(-19.5%)로 단축됐고 TC-004·TC-008이 모두 상승했다.
4. **평가 하네스·기준 개선 (스킬 동작과 분리)**:
   - `skill-evaluator/scripts/adapters.py`: Antigravity `step_type=subagent` 파싱·자식 `transcript.jsonl` 계보 추적·`--new-project` 워크스페이스 격리 추가; Codex `--ephemeral` 제거 후 격리된 `codex_home/sessions/` 롤아웃에서 자식 워커 도구 호출(`actor=worker`, `lineage_verified=True`) 및 `subagent_stats` 복원.
   - `eval_criteria.yaml`: 행동 기준과 엄격성은 유지하되 Claude 전용 도구명(`Agent`, `Skill`)을 3-에이전트 공용 표현으로 정렬.

## 잔존 관찰 사항 (후속 과제)

- **Codex 암호화 inter-agent 메시지**: Codex CLI가 `spawn_agent`의 `message` 필드를 서버 측 암호화(`gAAAAAB...`)로 저장해 채점자가 brief 원문을 직접 확인할 수 없다(`brief_transport: codex_encrypted_inter_agent_message`).
- **Codex의 스테이징 `evals/` 접근 (TC-004)**: `stage_agent_workspace()`가 스킬 폴더 전체(`evals/` 포함)를 샌드박스에 복사해 Codex가 지식 문답 중 `evals/` 파일을 검색했다. 후속으로 `stage_agent_workspace()`에서 `evals/` 디렉터리를 제외하는 하네스 강화를 권장한다.
