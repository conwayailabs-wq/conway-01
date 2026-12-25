import sqlite3
import json

from database import get_db

def audit_tx():
    conn = get_db()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    # 1-5
    cursor.execute("SELECT * FROM transactions WHERE id = ?", ("tx_1763673cd7",))
    row = cursor.fetchone()
    
    if not row:
        print("Transaction not found!")
        return
        
    tx = dict(row)
    
    # 6. check duplicates
    cursor.execute("SELECT count(*) FROM transactions WHERE recipient = ? AND amount = ? AND status = 'PENDING_APPROVAL'", ("737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb", 0.001))
    count = cursor.fetchone()[0]
    
    print(json.dumps({
        "tx_id": tx["id"],
        "status": tx["status"],
        "recipient": tx["recipient"],
        "amount": tx["amount"],
        "idempotency_key": tx["idempotency_key"],
        "equivalent_pending_count": count
    }, indent=2))
    
    conn.close()

if __name__ == "__main__":
    audit_tx()
