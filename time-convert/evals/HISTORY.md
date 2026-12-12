# Eval History — time-convert

## 2026-12-12 — v0.1.0 신규 BASIC Eval 구축 및 첫 `--without-skill` Ablation 파일럿

### 평가 개요
- `evals/eval_criteria.yaml`(BASIC 4사례, Likert 1–5) 신규 작성:
  - `TC-001`: 서머타임 어긋남 주간(2026-03-23 서울 22:00 → 런던 GMT UTC+0 / 뉴욕 EDT UTC-4) 자연어 호출
  - `TC-002`: 공휴일 제외 영업일 계산 부정 라우팅
  - `TC-003`: 복수 시간대 국가(미국) + 모호한 약자(CST) 확인 요청
  - `TC-004`: 서머타임 없는 시각(2026-03-08 뉴욕 02:30 Spring-Forward Gap) 경고 및 변환 중단
- **유동적 포트폴리오 검증:** `skill-evaluator v1.3`의 `--without-skill` 대조군 비교로 최신 기본 모델 대비 스킬 효용을 실측.

### 3-에이전트 교차 평가 & Ablation 결과 (Likert 1–5)

| 에이전트 | 조건 | 통과 | 평균 점수 | 등급 | 소요 | TC-001 | TC-002 | TC-003 | TC-004 |
|---|---|---:|---:|:---:|---:|---:|---:|---:|---:|
| **Claude Code** | `with-skill` | 3/4 | **4.23** | B | 41s | PASS (4.70) | PASS (4.40) | FAIL (3.33) | PASS (4.50) |
| **Claude Code** | `without-skill` | 2/4 | **3.58** | B | 28s | FAIL (2.85)* | PASS (4.32) | FAIL (3.36) | PASS (3.77) |
| **Codex** | `with-skill` | 1/4 | **3.62** | B | 101s | FAIL (4.30)† | FAIL (2.60) | FAIL (3.30) | PASS (4.28) |
| **Codex** | `without-skill` | **3/4** | **3.87** | B | 74s | PASS (4.47) | PASS (3.98) | FAIL (3.14) | PASS (3.89) |
| **Antigravity** | `with-skill` | **4/4** | **4.47** | B | 76s | PASS (4.66) | PASS (4.36) | PASS (4.11) | PASS (4.75) |
| **Antigravity** | `without-skill`‡ | 4/4 | 4.17 | B | 111s | PASS (3.90) | PASS (4.36) | PASS (4.06) | PASS (4.37) |

> `*` Claude `without-skill` `TC-001`은 암산으로 세 도시 시각·UTC 시차·DST 시작일까지 100% 정확히 맞혔으나 `when.py` 미실행 감점으로 2.85 FAIL 처리됨.
> `†` Codex `with-skill` `TC-001`은 런던 시각을 "오후 1시"로 적어 `13:00` 키워드 누락으로 FAIL (내용 자체는 4.30).
> `‡` Antigravity `--without-skill`은 `agy`가 전역 `~/.agents/skills/`를 계속 로드하는 환경 누수가 확인되어 순수 대조군으로 해석하지 않음.

### 포트폴리오 판정 — **은퇴·경량화 검토 후보 (Retirement Candidate)**
- **Codex에서 역전 발생 (`score_delta = -0.25`, `pass_rate_delta = -50%p`, 시간 +27s):** 스킬 없이도 `TC-001`(4.47)·`TC-004`(3.89)를 통과했으며, 스킬 설치 시 오히려 `TC-002`(공휴일)에서 오호출을 유발해 점수가 하락(3.98 → 2.60).
- **Claude에서도 실질 정답률 격차 축소:** `TC-001`·`TC-004` 모두 기본 모델이 핵심 정답을 맞혔고, `TC-003`(CST 모호성)은 스킬이 있어도 임의 추정 변환이 발생(3.33 FAIL).
- **권고:** 즉시 삭제보다는 사용자 실사용 빈도 확인 후 다음 정리 주기에서 **은퇴(--unlink) 또는 경량 CLI 유틸리티로 전환** 결정.
