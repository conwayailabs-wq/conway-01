import subprocess, sys, glob, os
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Find the verify/demo runner test file
cands = [f for f in glob.glob('tests/test_*.py') if 'verify' in f or ('demo' in f and 'runner' in f)]
print("CANDIDATES:", cands)

# Search NO_APPROVAL_PENDING in tests
for f in glob.glob('tests/test_*.py'):
    t = open(f, encoding='utf-8', errors='ignore').read()
    if 'NO_APPROVAL_PENDING' in t:
        print("HITS:", f)

r = subprocess.run([sys.executable, '-m', 'pytest', 'tests/test_auto_executor.py', '-q', '--tb=short'],
                   capture_output=True, text=True, timeout=600)
out = r.stdout[-4000:]
open('_dbg_fail.txt', 'w', encoding='utf-8').write(out)
print(out[-2000:])
