"""Quant Gold 24/5 Institutional Standalone Launcher"""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
for sub in ("", "core", "guards", "macro_intel", "quant_math", "ai_brain", "execution", "bot", "shared"):
    p = str(BASE_DIR / sub) if sub else str(BASE_DIR)
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("QUANT_GOLD_HOME", str(BASE_DIR))
os.environ.setdefault("QUANT_GOLD_MODELS_DIR", str(BASE_DIR / "models_vault"))
os.environ.setdefault("QUANT_GOLD_DATA_DIR", str(BASE_DIR / "data"))
os.environ.setdefault("QUANT_GOLD_DB_PATH", str(BASE_DIR / "data" / "bot_database.db"))
os.chdir(BASE_DIR)

# ផ្ទុក .env ពី E:\Quant Gold\.env បើមាន
try:
    from dotenv import load_dotenv
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)
except Exception:
    pass

if __name__ == "__main__":
    import standalone_runner
    if hasattr(standalone_runner, "main"):
        standalone_runner.main()