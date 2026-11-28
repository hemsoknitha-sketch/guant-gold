#!/usr/bin/env python3
"""
Auto-resolve missing local imports for E:\Quant Gold (Read-Only copy from ANGKOR QUANT)
ស្កេនរាល់ .py ក្នុង E:\Quant Gold ហើយ Copy តែ helper modules ដែលខ្វះចូល E:\Quant Gold\shared\
ដោយទប់ស្កាត់មិនឱ្យទាញយកកូដ Crypto/MEV ចាស់ៗមកឡើយ។
"""
import ast
import shutil
from collections import deque
from pathlib import Path

SOURCE_ROOT = Path(r"E:\AI CODE PYTHON\ANGKOR QUANT")
TARGET_ROOT = Path(r"E:\Quant Gold")
SHARED_DIR = TARGET_ROOT / "shared"

# បញ្ជី Crypto/MEV monoliths ដែលហាមទាញចូល Quant Gold ជាដាច់ខាត
BLOCKED_CRYPTO_MODULES = {
    "bot_thread",
    "scheduler_tasks",
    "bybit_engine",
    "binance_oi_funding_radar",
    "btc_lead_guard",
    "auto_arb_engine",
    "cross_exchange_arb_engine",
    "funding_harvester_engine",
    "pre_pump_engine",
    "flash_crash_sniper_engine",
    "onchain_whale_radar",
    "flash_loan_mev_engine",
    "keeper_relayer",
    "hyper_trade_engine",
    "infinity_matrix_engine",
    "csx_engine",
    "gtc_pamm_engine",
    "perpetual_wealth_engine",
    "buffett_academy_engine",
}


def extract_imports(py_file: Path) -> set[str]:
    mods = set()
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                mods.add(node.module.split(".")[0])
    return mods


def main():
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    init_f = SHARED_DIR / "__init__.py"
    if not init_f.exists():
        init_f.write_text("# Shared helper modules for Quant Gold\n", encoding="utf-8")

    # ប្រមូល .py ទាំងអស់ដែលមានក្នុង SOURCE_ROOT (root + Quant Gold/)
    source_py = {}
    for p in SOURCE_ROOT.glob("*.py"):
        source_py[p.stem] = p
    qg_src = SOURCE_ROOT / "Quant Gold"
    if qg_src.exists():
        for p in qg_src.glob("*.py"):
            source_py.setdefault(p.stem, p)

    # ប្រមូល .py ទាំងអស់ដែលមានរួចហើយក្នុង E:\Quant Gold (មិនរាប់ .venv)
    existing_mods = {}
    seed_files = []
    for p in TARGET_ROOT.rglob("*.py"):
        if ".venv" in p.parts or "__pycache__" in p.parts:
            continue
        existing_mods[p.stem] = p
        seed_files.append(p)

    visited = set()
    queue = deque(seed_files)
    copied_now = []
    blocked_refs = {}

    while queue:
        cur = queue.popleft()
        if cur in visited:
            continue
        visited.add(cur)

        for mod in extract_imports(cur):
            if mod in existing_mods:
                continue
            if mod in BLOCKED_CRYPTO_MODULES:
                blocked_refs.setdefault(mod, set()).add(str(cur.relative_to(TARGET_ROOT)))
                continue
            if mod in source_py:
                src_file = source_py[mod]
                dst_file = SHARED_DIR / src_file.name
                shutil.copy2(src_file, dst_file)  # READ-ONLY Copy
                existing_mods[mod] = dst_file
                copied_now.append(src_file.name)
                queue.append(dst_file)
                print(f"[AUTO-COPY] {src_file.name}  -->  shared/{src_file.name}")

    print("\n" + "=" * 68)
    print(f"SYNC DONE! Copied {len(copied_now)} missing helper modules into shared/")
    if blocked_refs:
        print("Note: Skipped old crypto modules (soft/optional references):")
        for mod, callers in sorted(blocked_refs.items()):
            print(f"  [BLOCKED] {mod} (referenced in: {', '.join(sorted(callers))})")
    print("=" * 68)


if __name__ == "__main__":
    main()