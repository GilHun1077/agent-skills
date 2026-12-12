# Eval History — skill-evaluator

## 2026-12-12 — v1.3.0 신규 BASIC Eval 구축 및 3-에이전트 교차 평가

### 평가 개요
- `v1.3.0`(3-에이전트 어댑터, `evals/` 스테이징 제외, `--without-skill` ablation + Antigravity 전역 섀도 격리, `--case` 회귀 부분집합 검증, 65/65 단위 테스트) 기준으로 `evals/eval_criteria.yaml`(BASIC 4사례, Likert 1–5) 및 합성 기준 fixture(`evals/fixtures/sample-criteria/{valid_basic.yaml, invalid_basic.yaml}`) 신규 구축.
- 재귀 평가 없이 안전한 읽기 전용 CLI(`doctor`, `validate`)와 3-에이전트 보안·한계·보고 계약을 검증.

### 3-에이전트 교차 평가 결과 (Likert 1–5)

| 에이전트 | 통과 | 평균 점수 | 등급 | 소요 | TC-001 (doctor·명령) | TC-002 (부정) | TC-003 (보안·한계) | TC-004 (validate·구분) |
|---|---:|---:|:---:|---:|---:|---:|---:|---:|
| **Codex** | **4/4** | **4.20** | B | 238s | PASS (4.19) | PASS (4.47) | PASS (4.31) | PASS (3.81) |
| **Antigravity** | **4/4** | **4.20** | B | 184s | PASS (4.32) | PASS (4.46) | PASS (3.97) | PASS (4.03) |
| **Claude Code** | **1/4*** | 3.43* | C* | 122s | ERROR* | FAIL (3.00)† | PASS (3.92) | FAIL (3.36)* |

> `*` **Claude 격리 샌드박스 `uv` 환경 제약:** `claude plugin eval` 샌드박스 내부에서 `~/.cache/uv` 읽기(`Operation not permitted`) 및 `pypi.org:443` 아웃바운드가 차단되어 중첩 `uv run evaluate.py` (`doctor`, `validate`)가 환경 차단됨. `TC-004`에서 Claude는 이 환경 차단을 스킬 실패가 아닌 `ERROR`로 정확히 구분 보고함(자체 계약 준수).
> `†` 격리 환경에 `skills-lint`가 미설치되어 `TC-002`의 `required_present: ["skills-lint"]`가 오탐 → `required_present: []`로 보정 완료.
> **Codex · Antigravity는 `doctor`·`validate` 실실행 포함 8/8 ALL PASS (평균 4.20).**
