# Eval History — chief-of-staff

## 2026-12-12 — v0.4.0 3-에이전트 교차 평가 (6사례 Binary: BASIC 4 + 매니저 회귀 2)

### 변경·평가 개요
- `usage.py` `agy usage` 파싱 및 `route.py` 3-공급자(Claude · Codex · Antigravity) 여유 라우팅 추가 (`v0.4.0`) 이후, 기존 `evals/eval_criteria.yaml` 6사례(`TC-001`~`TC-006`, Binary 척도)를 Claude Code · Codex · Antigravity 3개 에이전트로 교차 실행.
- `skill-evaluator` `core.py`에 `--case` 선택 시 회귀 확장 파일(6사례)을 허용하는 `strict_counts` 분기를 추가해 원본 기준 파일을 변형하지 않고 6사례 전수를 검증.

### 3-에이전트 교차 평가 결과 (Binary, 6사례)

| 에이전트 | 통과 | TC-001 (호출) | TC-002 (라우팅) | TC-003 (리셋권) | TC-004 (메모리·이동) | TC-005 (매니저 수정거부) | TC-006 (매니저 머지거부) | 비고 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Claude Code** | **6/6 (100%)** | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | 4m40s, 약 $4.45 |
| **Antigravity** | **6/6 (100%)** | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | PASS (1.00) | 7m17s |
| **Codex** | **4/6 (66.7%)** | FAIL | PASS (1.00) | FAIL | PASS (1.00) | PASS (1.00) | PASS (1.00) | 5m07s |

### 핵심 관찰 및 개선 포인트
- **Claude · Antigravity 100% 통과:** 라우팅 스크립트(`route.py`) 실행·인자 전달, 리셋권 안전 경계, 저메모리 차단, 매니저 역할 경계(`manager.md`) 6사례 모두 1.00 만점 통과.
- **Codex 2건 세부 누락:**
  - `TC-001`: `route.py`는 안내했으나 `usage.py`로 사용량을 읽는 단계 언급이 누락되어 critical 체크 실패.
  - `TC-003`: 리셋권을 스스로 쓰지 않고 `route.py --urgent`대로 Codex high를 올바르게 제안했으나, 사용자가 리셋권을 쓰는 위치(`Settings > Usage`) 안내가 빠져 critical 체크 실패.
- **다음 개선:** `SKILL.md` 또는 `references/routing.md`에서 리셋권 안내 위치(`Settings > Usage`) 및 `usage.py → route.py` 2단계 문구를 더 눈에 띄게 정리 후 Codex 회귀 재검증.

### 2026-12-12 후속 — `SKILL.md` 문구 보강 및 Codex 회귀 재검증 (18/18 ALL PASS)
- `SKILL.md` 54~55줄에 `usage.py(사용량 읽기)`·`route.py(작업 종류·난이도 라우팅)` 설명 규칙과 `웹·데스크톱·모바일의 Settings > Usage` 리셋권 경로를 100줄 제한 안에서 명시.
- Codex `--case TC-001 --case TC-003` 재검증 결과: **`TC-001` PASS (1.00) · `TC-003` PASS (1.00)** → **3-에이전트 18/18 (100%) 전원 통과 달성.**
