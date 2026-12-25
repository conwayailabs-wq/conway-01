"""Temp debug: run demo flow like test_api does and inspect tx statuses."""
import sys
sys.path.insert(0, ".")
import os
os.environ["TESTING"] = "1"

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
r = client.post("/api/demo/run")
print("HTTP:", r.status_code)
body = r.json()
print("status:", body.get("status"))
print("pending_approvals:", body.get("pending_approvals"))
print("task result keys:", body.get("task"))

from database.connection import get_db
with get_db() as conn:
    rows = conn.execute("SELECT id, tx_type, amount, status FROM transactions ORDER BY rowid DESC LIMIT 10").fetchall()
    for t in rows:
        print(dict(t))
