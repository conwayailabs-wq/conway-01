import os
import sqlite3
import tempfile
from database import init_db, get_db, get_db_file

def main():
    _fd, _TEST_DB_PATH = tempfile.mkstemp(prefix="conway_agent_test_", suffix=".db")
    os.close(_fd)
    os.environ["CONWAY_DB_PATH"] = _TEST_DB_PATH

    print("CONWAY_DB_PATH initially:", os.environ.get("CONWAY_DB_PATH"))
    print("get_db_file() initially:", get_db_file())
    
    init_db()
    
    with get_db() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        print("Tables after init_db:", tables)

if __name__ == "__main__":
    main()
