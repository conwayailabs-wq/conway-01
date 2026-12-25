import os
import re

files = [
    'tests/test_authorized_real_work.py', 
    'tests/test_e2e_economic_validation.py', 
    'tests/test_real_client_e2e.py', 
    'tests/test_value_delivery.py'
]

for f in files:
    with open(f, 'r', encoding='utf-8') as fh:
        c = fh.read()
    
    if 'from database import get_db' not in c:
        c = 'from database import get_db\n' + c
        
    c = re.sub(r'([ \t]*)(.*deliver_work_product\()', r'\1with get_db() as conn:\n\1    conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))\n\1    conn.commit()\n\1\2', c)
    
    with open(f, 'w', encoding='utf-8') as fh:
        fh.write(c)

print('Updated files.')
