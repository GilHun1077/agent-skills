# verify-gate

구현·버그 수정 작업을 "완료"라고 보고하기 전에 거치는 3-에이전트 공용 검증·증거 관문 스킬이다.

## 포함 도구

- `scripts/verify_evidence.py` (Python 3.11+ 표준 라이브러리만):
  - `manifest <dir>`: 증거 폴더의 이미지·산출물 목록, 크기, SHA-256, PNG 해상도를 `shots.json`에 기록하고 0바이트·손상 PNG·미허용 중복 해시를 검사한다.
  - `check <dir>`: `shots.json` 무결성, `evidence.md` 필수 섹션 5종, 비밀값 패턴 및 개인 홈 절대 경로 유출 여부를 검사한다. 종료 코드 `0`(통과) / `1`(결함 발견) / `2`(실행 오류).

## 사용 예시

```bash
# 1. 증거 폴더 매니페스트 생성 및 중복·손상 점검
python3 -I verify-gate/scripts/verify_evidence.py manifest ./evidence --allow-duplicate 03-done.png=04-reload.png

# 2. 매니페스트와 evidence.md 종합 검사
python3 -I verify-gate/scripts/verify_evidence.py check ./evidence
```

## 테스트

```bash
python3 -I verify-gate/tests/run_tests.py
```
