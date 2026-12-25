"""
FIX: Remove duplicate keys from .secrets/.env
Keeps the LAST value for each key (which is what dotenv uses).
"""
import os
import shutil
from pathlib import Path

env_path = Path('.secrets/.env')
backup_path = Path('.secrets/.env.bak')

# Backup first
shutil.copy(env_path, backup_path)
print(f'Backup saved to {backup_path}')

lines = env_path.read_text(encoding='utf-8').splitlines(keepends=True)

# Two-pass: find last occurrence of each key
last_line = {}  # key -> index of last occurrence
for i, line in enumerate(lines):
    stripped = line.strip()
    if stripped and not stripped.startswith('#') and '=' in stripped:
        k = stripped.split('=')[0].strip()
        last_line[k] = i

# Build output: skip duplicate lines that are NOT the last occurrence
seen = set()
output_lines = []
for i, line in enumerate(lines):
    stripped = line.strip()
    if stripped and not stripped.startswith('#') and '=' in stripped:
        k = stripped.split('=')[0].strip()
        if k in last_line:
            if i < last_line[k]:
                # This is a duplicate, skip it
                print(f'  REMOVED dup key {k} (line {i+1})')
                continue
            else:
                seen.add(k)
    output_lines.append(line)

env_path.write_text(''.join(output_lines), encoding='utf-8')
print(f'\nDone. {len(lines)} -> {len(output_lines)} lines. Removed {len(lines)-len(output_lines)} duplicate lines.')
