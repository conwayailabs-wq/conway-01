"""Scratch: count conway_debt suppressions in production src files (not tests)."""
import pathlib

root = pathlib.Path(".")
prod_files = [
    p for p in root.rglob("*.py")
    if "__pycache__" not in str(p)
    and ".venv" not in str(p)
    and r"\tests\\" not in str(p).replace("/", "\\")
    and "scratch" not in str(p).replace("\\", "/").split("/")[-2:]
]

total = 0
file_counts = {}
for p in prod_files:
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
        n = txt.count("conway_debt")
        if n:
            file_counts[str(p)] = n
            total += n
    except Exception:
        pass

for f, n in sorted(file_counts.items(), key=lambda x: -x[1]):
    print(f"  {n:3d}  {f}")
print(f"\nTotal occurrences in production code: {total}")
