import difflib

c1 = open('evidence/onchain.txt', encoding='utf-16').readlines()
c2 = open('evidence/onchain_rpc2.txt', encoding='utf-16').readlines()

print("Comparando onchain.txt vs onchain_rpc2.txt...")
diff = list(difflib.unified_diff(c1, c2, fromfile='onchain.txt', tofile='onchain_rpc2.txt'))
print(f"Total diff lines: {len(diff)}")
for line in diff[:40]:
    print(line, end="")
if len(diff) > 40:
    print(f"\n... e mais {len(diff)-40} linhas de diferenca.")

