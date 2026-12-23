import time
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from security.roles import require_operator
from database import get_recent_logs
from audit import verify_audit_chain
from audit.hash_chain import export_audit_bundle

router = APIRouter(prefix="/api")

# READ-ONLY audit observers: log/audit chain must stay visible to the
# dashboard without operator friction (same as /api/tasks, /api/transactions).
# Only the full export (1000 rows, file download) stays operator-gated.
@router.get("/logs")
def list_logs():
    return get_recent_logs(limit=100)

@router.get("/audit/verify")
def verify_audit():
    return verify_audit_chain()

@router.get("/audit/export")
def export_audit(_auth: None = Depends(require_operator)):
    bundle = export_audit_bundle(get_recent_logs(limit=1000))
    bundle["exported_at"] = time.time()
    return JSONResponse(
        content=bundle,
        headers={
            "Content-Disposition": "attachment; filename=conway-audit-export.json",
            "Cache-Control": "no-store",
        },
    )
