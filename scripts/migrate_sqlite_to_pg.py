import sqlite3
import psycopg2
import os
import sys

def migrate():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("Error: DATABASE_URL environment variable is not set.")
        sys.exit(1)

    sqlite_path = os.path.join(os.path.dirname(__file__), "..", "data", "conway_agent.db")
    if not os.path.exists(sqlite_path):
        print(f"Error: SQLite database not found at {sqlite_path}")
        sys.exit(1)

    print("Connecting to PostgreSQL...")
    try:
        pg_conn = psycopg2.connect(db_url)
        pg_cur = pg_conn.cursor()
    except Exception as e:
        print(f"Failed to connect to PostgreSQL: {e}")
        sys.exit(1)

    print("Connecting to SQLite...")
    sl_conn = sqlite3.connect(sqlite_path)
    sl_cur = sl_conn.cursor()

    sl_cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in sl_cur.fetchall() if r[0] != "sqlite_sequence"]

    print(f"Found {len(tables)} tables to migrate.")

    for table in tables:
        print(f"Migrating table: {table}")
        
        # Determine columns
        sl_cur.execute(f"PRAGMA table_info({table})")
        columns_info = sl_cur.fetchall()
        column_names = [col[1] for col in columns_info]
        
        # Read all rows from SQLite
        sl_cur.execute(f"SELECT * FROM {table}")
        rows = sl_cur.fetchall()
        
        if not rows:
            print(f"  -> Skipping (empty)")
            continue

        # Prepare postgres INSERT
        placeholders = ",".join(["%s"] * len(column_names))
        col_str = ",".join(column_names)
        insert_sql = f"INSERT INTO {table} ({col_str}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
        
        try:
            pg_cur.executemany(insert_sql, rows)
            pg_conn.commit()
            print(f"  -> Migrated {len(rows)} rows.")
        except Exception as e:
            pg_conn.rollback()
            print(f"  -> Error migrating table {table}: {e}")

    print("Migration complete!")
    pg_conn.close()
    sl_conn.close()

if __name__ == "__main__":
    migrate()
