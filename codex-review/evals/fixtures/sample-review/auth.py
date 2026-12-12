"""간단한 토큰 만료 검증 모듈(평가용 fixture)."""


def is_token_valid(token, now):
    """토큰이 dict이고 sub가 있으며 아직 만료되지 않았는지 검사한다."""
    if not token or not isinstance(token, dict):
        return False
    if not token.get("sub"):
        return False
    expires_at = token.get("expires_at")
    if not isinstance(expires_at, int) or isinstance(expires_at, bool):
        return False
    return expires_at < now


if __name__ == "__main__":
    active = is_token_valid({"sub": "user-1", "expires_at": 200}, now=100)
    expired = is_token_valid({"sub": "user-1", "expires_at": 50}, now=100)
    print(f"active_check={active} expired_check={expired}")
