"""Final Portuguese scan across all tracked text files."""
import pathlib
import re
import subprocess

# Portuguese markers (accented + common unaccented words)
PT_WORDS = re.compile(
    r"\b(não|nao|está|esta|são|sao|então|entao|após|apos|também|tambem|pela|pelo|"
    r"carteira|saldo|transaç|transaca|informe|informativo|falha|erro de|inválido|invalido|"
    r"obrigatório|obrigatorio|permitido|proibido|aprovad|rejeitad|bloquead|"
    r"conflito|idempotência|idempotencia|assinatura|quantia|valor deve|maior que|"
    r"négativ|negativ|positiv|endereço|endereco|pubkey inválida|chave|"
    r"verificad|confirmad|registrad|enfileirad|aguardando|pendente)\b",
    re.IGNORECASE,
)

result = subprocess.run(["git", "ls-files"], capture_output=True, text=True)
files = [f for f in result.stdout.splitlines() if f.endswith((".py", ".js", ".html", ".md", ".yml", ".cfg", ".txt", ".json", ".rc"))]

# Whitelist: words that are legit English or part of identifiers
WHITELIST = re.compile(
    r"(pela\b|pelo\b)"  # only flag when standalone; check below
    , re.IGNORECASE)

SAFE_EN = {
    "esta", "pela", "pelo",  # ambiguous: drop standalone flags unless in PT phrase
}

hits = {}
for f in files:
    try:
        text = pathlib.Path(f).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        continue
    for i, line in enumerate(text.splitlines(), 1):
        m = PT_WORDS.search(line)
        if m and m.group(0).lower() not in SAFE_EN:
            hits.setdefault(f, []).append((i, line.strip()[:110]))

if not hits:
    print("CLEAN: 0 Portuguese hits across", len(files), "tracked files")
else:
    total = sum(len(v) for v in hits.values())
    print(f"{total} hits in {len(hits)} files:")
    for f, lines in sorted(hits.items()):
        print(f"--- {f}")
        for i, l in lines[:6]:
            print(f"  {i}: {l}")
