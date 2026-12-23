import hmac

from fastapi import Header, HTTPException

from config import config


def require_operator(x_operator_token: str = Header(default="")) -> None:
    """Protect mutating operator actions. Fail closed when auth is required."""
    if not config.REQUIRE_OPERATOR_AUTH:
        return
    expected = str(config.OPERATOR_TOKEN or "")
    if not expected.strip():
        raise HTTPException(
            status_code=503,
            detail="OPERATOR_TOKEN not configured. Set it in .env before operating the dashboard.",
        )
    # Constant-time comparison: avoids turning the token into a timing oracle.
    received = str(x_operator_token or "").encode("utf-8", errors="ignore")
    expected_bytes = expected.encode("utf-8", errors="ignore")
    if not hmac.compare_digest(received, expected_bytes):
        raise HTTPException(status_code=401, detail="Operator not authenticated.")
