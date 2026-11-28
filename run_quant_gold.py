"""
Quant Gold 24/5 Pure Real-Time Institutional Standalone Launcher (v3)
- ដំណើរការតែក្នុងម៉ោងទីផ្សារ Gold ពិភពលោក 24/5 ប៉ុណ្ណោះ (America/New_York Auto-DST)
- បិទទាំងស្រុង 100% ពេលទីផ្សារបិទសម្រាកប្រចាំថ្ងៃ (17:00-18:00 NY) និងចុងសប្តាហ៍ (សុក្រ 17:00 NY -> អាទិត្យ 18:00 NY)
- គ្មាន Heartbeat គ្មាន Polling គ្មានសាររំខានណាមួយពេលទីផ្សារបិទឡើយ។
"""
import os
import signal
import sys
import threading
import time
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

try:
    from dotenv import load_dotenv
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)
except Exception:
    pass

from gold_market_clock import get_gold_market_state


def _start_market_close_watchdog():
    """
    Watchdog ស្ងាត់ៗរៀងរាល់ 20 វិនាទី:
    ភ្លាមៗដែលទីផ្សារមាសឈានដល់ម៉ោងបិទសម្រាកប្រចាំថ្ងៃ (17:00 NY) ឬបិទចុងសប្តាហ៍ (សុក្រ 17:00 NY)
    វានឹងបញ្ជាឱ្យ Quant Gold បិទខ្លួនឯងទាំងស្រុងដោយសុវត្ថិភាព (Exit Code 0 -> គ្មានដំណើរការរំខាន)។
    """
    def _watch():
        while True:
            time.sleep(20)
            st = get_gold_market_state()
            if not st.is_open:
                print(
                    f"🛑 [GOLD 24/5 HARD STOP] Global Spot Gold market CLOSED ({st.status_code} | {st.ny_time_str}). "
                    f"Shutting down Quant Gold completely until next market open...",
                    flush=True,
                )
                try:
                    os.kill(os.getpid(), signal.SIGTERM)
                except Exception:
                    os._exit(0)
                time.sleep(8)
                os._exit(0)

    t = threading.Thread(target=_watch, name="Gold24x5HardStopWatchdog", daemon=True)
    t.start()


if __name__ == "__main__":
    allow_closed = os.getenv("ALLOW_RUN_WHEN_MARKET_CLOSED", "false").lower() in ("1", "true", "yes")
    state = get_gold_market_state()

    if (not state.is_open) and (not allow_closed):
        print(
            f"💤 [QUANT GOLD 24/5 HARD OFF] Global Gold Market is CLOSED ({state.status_code} | NY: {state.ny_time_str}). "
            f"Exiting cleanly (Exit 0). Zero background polling, zero disturbance.",
            flush=True,
        )
        sys.exit(0)

    print(
        f"🟢 [QUANT GOLD 24/5 ACTIVE] Market OPEN ({state.session_name} | NY: {state.ny_time_str})",
        flush=True,
    )
    if not allow_closed:
        _start_market_close_watchdog()

    import standalone_runner
    if hasattr(standalone_runner, "main"):
        standalone_runner.main()