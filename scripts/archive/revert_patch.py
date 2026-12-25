import os
import re

files = [
    'tests/test_authorized_real_work.py', 
    'tests/test_e2e_economic_validation.py', 
    'tests/test_real_client_e2e.py', 
    'tests/test_value_delivery.py'
]

pattern = r'([ \t]*)with get_db\(\) as conn:\n[ \t]*conn\.execute\(\"UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = \?\", \(task_id,\)\)\n[ \t]*conn\.commit\(\)\n([ \t]*)(.*deliver_work_product\()'

for f in files:
    with open(f, 'r', encoding='utf-8') as fh:
        c = fh.read()
    
    c = re.sub(pattern, r'\2\3', c)
    
    with open(f, 'w', encoding='utf-8') as fh:
        fh.write(c)

print('Reverted files.')
