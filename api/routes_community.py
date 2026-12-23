"""Community API — stats, top viewers, holder leaderboard.

Read-only endpoints for the dashboard. Never signs, never broadcasts.
"""
from fastapi import APIRouter

from skills.community.manager import get_stats

router = APIRouter()


@router.get("/api/community/stats")
def community_stats():
    """Community stats snapshot."""
    try:
        return {"ok": True, "stats": get_stats()}
    except Exception:
        return {"ok": False, "stats": {}, "error": "stats_unavailable"}
