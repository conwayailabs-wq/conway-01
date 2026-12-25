import pathlib
import re

targets = ["wallet.py"] + [
    str(p) for p in sorted(pathlib.Path("tests").glob("test_phase19*.py"))
]
for f in targets:
    try:
        text = pathlib.Path(f).read_text(encoding="utf-8")
    except OSError:
        continue
    for i, line in enumerate(text.splitlines(), 1):
        if re.search(r"[\u00c0-\u00ff\u0100-\u024f]", line):
            print(f"{f}:{i}: {line.strip()[:110]}")
