import sqlite3
import glob
import os

db_dir = '.'
if os.path.exists('data'):
    for f in glob.glob('data/*.db'):
        print('Found DB in data:', f)
        db_path = f
        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in c.fetchall()]
            print(f'  {db_path}: {tables}')
        except Exception as e:
            print(f'  {db_path}: Error {e}')

for db_path in glob.glob('*.db'):
    try:
        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in c.fetchall()]
        print(f'{db_path}: {tables}')
    except Exception as e:
        print(f'{db_path}: Error {e}')
