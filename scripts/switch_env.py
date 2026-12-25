"""
Switch entre ambientes de forma segura.
"""

import sys
import shutil
import time
from pathlib import Path

PROFILES = ["mock", "devnet", "mainnet_safe", "mainnet_autonomous"]

def switch_environment(target_profile: str):
    """Troca para o ambiente target."""
    if target_profile not in PROFILES:
        print(f"❌ Profile inválido. Opções: {PROFILES}")
        sys.exit(1)
        
    project_root = Path(__file__).parent.parent
    env_file = project_root / ".env"
    backup_file = project_root / f".env.backup.{int(time.time())}"
    
    # Backup do .env atual
    if env_file.exists():
        shutil.copy(env_file, backup_file)
        print(f"✅ Backup: {backup_file.name}")
    
    # Gerar novo .env do profile
    sys.path.append(str(project_root))
    from config_profiles import generate_env_file
    generate_env_file(target_profile, str(env_file))
    print(f"✅ Ambiente trocado para: {target_profile}")
    print(f"⚠️  REINICIE o servidor: python main.py")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python scripts/switch_env.py [mock|devnet|mainnet_safe|mainnet_autonomous]")
        sys.exit(1)
    switch_environment(sys.argv[1])
