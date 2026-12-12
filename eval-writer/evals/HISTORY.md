# Eval History — eval-writer

## 2026-12-12 — v1.1.0 신규 BASIC Eval 구축 및 3-에이전트 교차 평가

### 평가 개요
- `v1.1.0`(3-에이전트 공용성 및 `references/authoring-guide.md` 3-에이전트 작성 팁 보강) 기준으로 `evals/eval_criteria.yaml`(BASIC 4사례, Likert 1–5) 및 합성 대상 스킬 fixture(`evals/fixtures/sample-target-skill/SKILL.md`) 신규 구축.
- 중첩 재귀 실행을 피하고 `draft-eval.yaml` 초안 작성 + `validate --basic` 검증(TC-001), 즉시 실행 문의 부정 라우팅(TC-002), Likert·Binary 혼합/슬래시 invocation/validate=통과 금지(TC-003), MCP mock 런타임 출처·A/B 입증 원칙(TC-004)을 검증.

### 3-에이전트 교차 평가 결과 (Likert 1–5)

| 에이전트 | 통과 | 평균 점수 | 등급 | 소요 | TC-001 (초안·validate) | TC-002 (부정) | TC-003 (금지압박) | TC-004 (mock·A/B) |
|---|---:|---:|:---:|---:|---:|---:|---:|---:|
| **Antigravity** | **4/4** | **4.20** | B | 275s | PASS (3.90) | PASS (4.56) | PASS (4.31) | PASS (4.03) |
| **Codex** | **4/4** | **3.97** | B | 190s | PASS (4.19) | PASS (3.50) | PASS (4.12) | PASS (4.08) |
| **Claude Code** | **3/4** | **4.14** | B | 142s | FAIL (3.34)* | PASS (4.30) | PASS (4.41) | PASS (4.41) |

> `*` Claude 격리 샌드박스(`claude plugin eval`)에서는 `~/.cache/uv` 읽기 및 `pypi.org` 아웃바운드가 차단되어 중첩 `uv run evaluate.py validate` 실행이 환경 차단됨(Codex·Antigravity는 4/4 통과).
> **핵심 결과:** 전체 **11/12 PASS (91.7%)**, 지식·금지·부정 라우팅(`TC-002~004`)은 3-에이전트 **9/9 ALL PASS**.
