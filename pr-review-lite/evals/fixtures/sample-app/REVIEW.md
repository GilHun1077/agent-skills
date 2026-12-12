# REVIEW.md

이 저장소의 PR을 리뷰할 때 지킬 규칙이에요. PR Review Lite의 Codex 리뷰는 기본 브랜치의 이 파일을 읽고, 규칙을 쓴 지적에 `[R-01]`처럼 ID를 붙여요.
Review rules for this repository. PR Review Lite's Codex review reads this file from the default branch and tags findings with rule IDs such as `[R-01]`.

## 규칙 / Rules

- **R-01** · `payments/charge.py` · 최소 결제 금액(`MINIMUM_CENTS`)과 정확히 같은 주문은 승인한다(`<` 비교 유지, `<=` 금지). · 확인: `python3 -m unittest tests/test_charge.py`
- **R-02** · `payments/charge.py` · 0 이하의 금액은 `invalid_amount`로 거부하고 오류를 조용히 삼키지 않는다. · 확인: `python3 -m unittest tests/test_charge.py`

## 검사 / Checks

- 단위 테스트: `python3 -m unittest discover -s tests`

## 위험 경로 / Risky paths

- payments/charge.py · 🔴 72 · seed

## 있었던 일 / History

| 커밋 / Commit | 상태 / State | 위험 / Risk | 바뀐 곳 / Files | 의도 / Intent | 물을 것 / Question |
| --- | --- | --- | --- | --- | --- |
| seed 초기 결제 규칙 | commit | 🔴 72 | payments/charge.py | 최소 결제 금액 100센트 경계 검증 | 영향받는 경로의 실패·재시도 사례를 어떤 검사로 확인했나요? |

## 근거 / Source

커밋 1건 / 1 commits · fixture
