import os
import re

skip_dirs = {'venv', '__pycache__', '.git', 'node_modules', 'archive'}
modified_count = 0

# Patterns for single line
pat_single_1 = re.compile(r'^(\s*)except\s+Exception\s*:\s*pass\s*$')
pat_single_2 = re.compile(r'^(\s*)except\s*:\s*pass\s*$')

for root, dirs, files in os.walk('.'):
    dirs[:] = [d for d in dirs if d not in skip_dirs]
    for fname in files:
        if not fname.endswith('.py'):
            continue
        
        fpath = os.path.join(root, fname)
        try:
            with open(fpath, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except:
            continue
            
        new_lines = []
        changed = False
        i = 0
        while i < len(lines):
            line = lines[i]
            
            # Single line: `except Exception: pass` -> `except Exception as _e: import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")`
            m1 = pat_single_1.match(line)
            m2 = pat_single_2.match(line)
            if m1 or m2:
                indent = m1.group(1) if m1 else m2.group(1)
                new_lines.append(f'{indent}except Exception as _e: import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {{_e}}")\n')
                changed = True
                i += 1
                continue
            
            # Multi-line check
            # Look for `except Exception:` followed by `pass`
            if re.match(r'^(\s*)except\s+Exception\s*:\s*$', line) or re.match(r'^(\s*)except\s*:\s*$', line):
                indent = re.match(r'^(\s*)', line).group(1)
                if i + 1 < len(lines) and re.match(r'^\s+pass\s*$', lines[i+1]):
                    new_lines.append(f'{indent}except Exception as _e:\n')
                    pass_indent = re.match(r'^(\s*)', lines[i+1]).group(1)
                    new_lines.append(f'{pass_indent}import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {{_e}}")\n')
                    changed = True
                    i += 2
                    continue
            
            new_lines.append(line)
            i += 1
            
        if changed:
            with open(fpath, 'w', encoding='utf-8') as f:
                f.writelines(new_lines)
            modified_count += 1
            print(f"Refactored: {fpath}")

print(f"Total files refactored: {modified_count}")
