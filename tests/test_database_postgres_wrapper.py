"""Regression tests for the lightweight PostgreSQL DB wrappers."""

from database import PostgresCursorWrapper


class _FakePgCursor:
    def __init__(self):
        self.rowcount = 2
        self.sql = None
        self.parameters = None

    def execute(self, sql, parameters=None):
        self.sql = sql
        self.parameters = parameters

    def fetchone(self):
        return {"value": 1}

    def fetchall(self):
        return [{"value": 1}]


def test_postgres_cursor_exposes_rowcount_for_guarded_updates():
    raw = _FakePgCursor()
    cursor = PostgresCursorWrapper(raw)

    cursor.execute("UPDATE invoices SET status = ? WHERE invoice_id = ?", ("PAID", "inv-test"))

    assert cursor.rowcount == 2
    assert raw.sql == "UPDATE invoices SET status = %s WHERE invoice_id = %s"
    assert raw.parameters == ("PAID", "inv-test")
