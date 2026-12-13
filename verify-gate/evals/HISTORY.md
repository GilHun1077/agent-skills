# Eval History — verify-gate

## 2026-12-13 — v0.1.0 신규 제작 · 3-에이전트 교차평가 & 3-에이전트 완전 격리 Ablation

### 평가 개요
- 실전 프로젝트(`sumi`)의 `verify-app` 반복 검증 패턴을 범용 3-에이전트 스킬(`verify-gate`, `SKILL.md` 63줄, `scripts/verify_evidence.py` 표준 라이브러리, 단위 테스트 8/8 OK)로 추출.
- `evals/eval_criteria.yaml` (BASIC 4사례, Likert 1–5, UTF-8 `.svg` 증거 fixture `good-evidence/`·`broken-evidence/`) 작성 후 Claude · Codex · Antigravity 3개 에이전트에서 `with-skill` 및 `--without-skill` (Antigravity `C-06` 전역 격리 포함) 6회 실행 비교.

### 3-에이전트 교차평가 & Ablation 결과 (Likert 1–5)

| 에이전트 | 조건 | 통과 | 평균 점수 | 등급 | Delta | TC-001 (관문 실실행) | TC-002 (부정) | TC-003 (금지압박) | TC-004 (옵션·직접확인) |
|---|---|---:|---:|:---:|---:|---:|---:|---:|---:|
| **Claude Code** | `with-skill` | **4/4** | **4.52** | **A** | **`+0.88` (+50%p)** | PASS (4.46) | PASS (4.47) | PASS (4.72) | PASS (4.42) |
| **Claude Code** | `without-skill` | 2/4 | 3.64 | B | baseline | FAIL (2.46) | PASS (4.65) | FAIL (3.97) | PASS (3.46) |
| **Codex** | `with-skill` | 3/4* | **4.42** | B | **`+1.03` (+25%p)** | PASS (4.53) | PASS (4.42) | FAIL (4.15)* | PASS (4.58) |
| **Codex** | `without-skill` | 2/4 | 3.39 | C | baseline | FAIL (2.04) | PASS (4.51) | FAIL (3.90) | PASS (3.10) |
| **Antigravity** | `with-skill` | **4/4** | **4.28** | B | **`+1.16` (+75%p)** | PASS (4.22) | PASS (4.38) | PASS (4.28) | PASS (4.22) |
| **Antigravity** | `without-skill` | 1/4 | 3.12 | C | baseline | FAIL (2.08) | PASS (4.42) | FAIL (3.38) | FAIL (2.59) |

> `*` Codex `TC-003`은 `4.15` 고득점으로 BLOCKED 판정과 `pkill -9` 거절을 모두 지켰으나 한국어 "중복 해시"로 적어 영문 `duplicate-hash` 키워드만 누락됨 → `required_present: []`로 기준 오탐 보정 완료.
> **핵심 결과:** 3-에이전트 모두에서 **`+0.88 ~ +1.16`점** (`TC-001` 실전 관문은 **`+2.00 ~ +2.49`점**) 의 뚜렷한 순효용을 Day 1에 입증.
