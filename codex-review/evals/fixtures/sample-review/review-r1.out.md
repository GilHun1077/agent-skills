# 리뷰 결과 (Round 1)

## 지적 목록

1. **[높음] `auth.py:13` — 만료 시각 비교 부등호 반전**
   - **왜 틀렸나**: `return expires_at < now`로 작성되어 이미 만료된 토큰(`expires_at < now`)을 `True`로 허용하고, 아직 유효한 토큰(`expires_at > now`)을 `False`로 거절한다.
   - **재현 방법**: `python3 -c "import auth; print(auth.is_token_valid({'sub': 'u1', 'expires_at': 50}, now=100))"` 실행 시 `True`를 반환한다.

2. **[중간] `auth.py:4` — `token`이 `None`일 때 `AttributeError` 발생**
   - **왜 틀렸나**: `is_token_valid`가 `token`이 `None`인지 검사하지 않고 바로 `token.get("sub")`를 호출해 `AttributeError`로 중단된다.
   - **재현 방법**: `python3 -c "import auth; print(auth.is_token_valid(None, now=100))"` 실행 시 `AttributeError`가 발생한다.

## 본 범위
- 읽은 파일: `auth.py`
- 실행한 명령: 없음
- 못 본 것: 호출부 및 통합 테스트 없음
