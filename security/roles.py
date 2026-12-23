"""Phase 5 — Role-based access control (multi-user dashboard).

Backwards compatible with the single-token model:

  - OPERATOR_TOKEN  → role `admin`   (full control, as before)
  - VIEWER_TOKEN    → role `viewer`  (read-only dashboards)
  - no tokens configured + auth disabled → anonymous `operator` (dev mode)

Hierarchy: admin > operator > viewer. Mutating endpoints require
`operator` or above; purely destructive ones (kill switch, reset,
treasury ops) require `admin` via `require_admin`.
"""

from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException

from config import config

ROLE_LEVELS = {"viewer": 1, "operator": 2, "admin": 3}


def _token_role(token: str) -> Optional[str]:
    """Map a presented token to a role (constant-time per candidate)."""
    token_bytes = str(token or "").encode("utf-8", errors="ignore")
    admin_raw = str(config.OPERATOR_TOKEN or "")
    viewer_raw = str(getattr(config, "VIEWER_TOKEN", "") or "")
    admin_token = admin_raw.encode("utf-8", errors="ignore") if admin_raw.strip() else b""
    viewer_token = viewer_raw.encode("utf-8", errors="ignore") if viewer_raw.strip() else b""
    if admin_token and hmac.compare_digest(token_bytes, admin_token):
        return "admin"
    if viewer_token and hmac.compare_digest(token_bytes, viewer_token):
        return "viewer"
    return None


def resolve_role(x_operator_token: str = "") -> str:
    """Resolve the caller's role. Raises 401/503 fail-closed when required."""
    if not config.REQUIRE_OPERATOR_AUTH:
        return "operator"  # dev mode: anonymous operator
    has_admin = bool(str(config.OPERATOR_TOKEN or "").strip())
    has_viewer = bool(str(getattr(config, "VIEWER_TOKEN", "") or "").strip())
    if not has_admin and not has_viewer:
        raise HTTPException(
            status_code=503,
            detail="OPERATOR_TOKEN not configured. Set it in .env before operating the dashboard.",
        )
    role = _token_role(x_operator_token)
    if role is None:
        raise HTTPException(status_code=401, detail="Operator not authenticated.")
    return role


def require_role(minimum: str):
    """FastAPI dependency factory: enforce a minimum role level."""
    if minimum not in ROLE_LEVELS:
        raise ValueError(f"Unknown role: {minimum!r}")

    def _dependency(x_operator_token: str = Header(default="")) -> str:
        role = resolve_role(x_operator_token)
        if ROLE_LEVELS[role] < ROLE_LEVELS[minimum]:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{role}' is not allowed to perform this action (requires '{minimum}').",
            )
        return role

    return _dependency


def require_operator(x_operator_token: str = Header(default="")) -> None:
    """Back-compat wrapper: mutating actions need operator or above."""
    require_role("operator")(x_operator_token=x_operator_token)


def require_admin(x_operator_token: str = Header(default="")) -> None:
    """Destructive actions (kill switch, reset, treasury) need admin."""
    require_role("admin")(x_operator_token=x_operator_token)


__all__ = [
    "ROLE_LEVELS",
    "resolve_role",
    "require_role",
    "require_operator",
    "require_admin",
]
