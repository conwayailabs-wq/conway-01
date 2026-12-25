import ast
import os

issues = []
skip_dirs = {'venv', '__pycache__', '.git', 'node_modules', 'archive'}

for root, dirs, files in os.walk('.'):
    dirs[:] = [d for d in dirs if d not in skip_dirs]
    for fname in files:
        if not fname.endswith('.py'):
            continue
        fpath = os.path.join(root, fname)
        try:
            src = open(fpath, encoding='utf-8', errors='ignore').read()
            tree = ast.parse(src)
        except Exception:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    issues.append((fpath, node.lineno, 'BARE_EXCEPT'))
                elif isinstance(node.type, ast.Name) and node.type.id == 'Exception':
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        issues.append((fpath, node.lineno, 'SILENT_EXCEPT_PASS'))

print(f'BUG-4: SILENT EXCEPTION HANDLERS ({len(issues)} found, first 20):')
for f, l, t in issues[:20]:
    clean = f.replace('.\\', '').replace('./', '')
    print(f'  {t} @ {clean}:{l}')
