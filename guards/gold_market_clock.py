"""
Global Spot Gold (XAUUSD / COMEX / Capital.com) Real-Time 24/5 Market Clock
ប្រើម៉ោង America/New_York (Auto-DST 365 ថ្ងៃ):
  - បើកទីផ្សារ: អាទិត្យ 18:00 NY -> សុក្រ 17:00 NY
  - បិទសម្រាកប្រចាំថ្ងៃ: 17:00 - 18:00 NY (ច័ន្ទ - ព្រហស្បតិ៍)
  - បិទចុងសប្តាហ៍: សុក្រ 17:00 NY -> អាទិត្យ 18:00 NY
  - បិទថ្ងៃបុណ្យធំមាសពិភពលោក: Dec 25, Jan 1
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Dict, Any

try:
    from zoneinfo import ZoneInfo
    NY_TZ = ZoneInfo("America/New_York")
except Exception:
    NY_TZ = timezone.utc


@dataclass
class GoldMarketState:
    is_open: bool
    status_code: str              # OPEN | DAILY_MAINTENANCE_BREAK | WEEKEND_CLOSED | GLOBAL_GOLD_HOLIDAY
    session_name: str             # ASIA | LONDON | LONDON_NY_OVERLAP | NEW_YORK | CLOSED
    is_session_transition: bool   # True ក្នុងអំឡុង 15 នាទីដំបូងនៃការផ្លាស់ប្តូរម៉ោងទីផ្សារសំខាន់ៗ
    transition_label: str         # ឈ្មោះចំណុចផ្លាស់ប្តូរម៉ោងទីផ្សារ
    ny_time_str: str


def _detect_session_and_transition(ny_dt: datetime) -> tuple[str, bool, str]:
    """
    កំណត់ Session មាសពិភពលោក និងចំណុចផ្លាស់ប្តូរម៉ោងទីផ្សារសំខាន់ៗ (Liquidity Handover Windows)
    ដែលតែងមាន Stop Hunt / Liquidity Sweep មុនបង្កើត Trend ពិតប្រាកដ។
    """
    h = ny_dt.hour
    m = ny_dt.minute
    hm = h * 60 + m

    # 1. ចំណុចផ្លាស់ប្តូរម៉ោងទីផ្សារសំខាន់ៗ (គិតតាម America/New_York Auto-DST)
    transitions = [
        (18 * 60, 18 * 60 + 20, "GOLD_DAILY_REOPEN_HANDOVER"),        # 18:00-18:20 NY (Daily/Weekly Open)
        (19 * 60, 19 * 60 + 15, "TOKYO_ASIA_OPEN_HANDOVER"),          # 19:00-19:15 NY (Tokyo Open)
        (2 * 60,  2 * 60 + 15,  "FRANKFURT_PRE_LONDON_HANDOVER"),     # 02:00-02:15 NY (Frankfurt Open)
        (3 * 60,  3 * 60 + 20,  "LONDON_OPEN_LIQUIDITY_HANDOVER"),    # 03:00-03:20 NY (London Open)
        (8 * 60,  8 * 60 + 25,  "NY_OPEN_COMEX_HANDOVER"),            # 08:00-08:25 NY (COMEX / NY Open + 8:30 News Prep)
        (9 * 60 + 25, 9 * 60 + 45, "NYSE_EQUITY_OPEN_HANDOVER"),      # 09:25-09:45 NY (US Cash Open)
        (10 * 60 + 25, 10 * 60 + 40, "LONDON_AM_PM_FIX_HANDOVER"),    # 10:25-10:40 NY (LBMA PM Gold Fix)
        (11 * 60 + 50, 12 * 60 + 10, "LONDON_CLOSE_HANDOVER"),        # 11:50-12:10 NY (London Close Rebalance)
    ]

    trans_active = False
    trans_label = "NONE"
    for start_m, end_m, label in transitions:
        if start_m <= hm < end_m:
            trans_active = True
            trans_label = label
            break

    # 2. ឈ្មោះ Session បច្ចុប្បន្ន
    if 8 <= h < 12:
        sess = "LONDON_NY_OVERLAP"
    elif 3 <= h < 8:
        sess = "LONDON"
    elif 12 <= h < 17:
        sess = "NEW_YORK"
    else:
        sess = "ASIA_SYDNEY_TOKYO"

    return sess, trans_active, trans_label


def get_gold_market_state(now_utc: Optional[datetime] = None) -> GoldMarketState:
    now_utc = now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    ny_dt = now_utc.astimezone(NY_TZ)
    ny_str = ny_dt.strftime("%Y-%m-%d %H:%M:%S %Z")

    # ថ្ងៃបុណ្យធំដែលទីផ្សារ Spot Gold សកលបិទទាំងស្រុង
    if (ny_dt.month == 12 and ny_dt.day == 25) or (ny_dt.month == 1 and ny_dt.day == 1):
        return GoldMarketState(False, "GLOBAL_GOLD_HOLIDAY", "CLOSED", False, "NONE", ny_str)

    wd = ny_dt.weekday()  # Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
    h = ny_dt.hour

    # ថ្ងៃសៅរ៍: បិទទាំងស្រុង 24 ម៉ោង
    if wd == 5:
        return GoldMarketState(False, "WEEKEND_CLOSED", "CLOSED", False, "NONE", ny_str)

    # ថ្ងៃអាទិត្យ: បិទរហូតដល់ 18:00 NY
    if wd == 6 and h < 18:
        return GoldMarketState(False, "WEEKEND_CLOSED", "CLOSED", False, "NONE", ny_str)

    # ថ្ងៃសុក្រ: បិទចុងសប្ដាហ៍ចាប់ពី 17:00 NY
    if wd == 4 and h >= 17:
        return GoldMarketState(False, "WEEKEND_CLOSED", "CLOSED", False, "NONE", ny_str)

    # ច័ន្ទ - ព្រហស្បតិ៍: បិទសម្រាកប្រចាំថ្ងៃ 17:00 - 18:00 NY (1 ម៉ោងពេញ)
    if wd in (0, 1, 2, 3) and h == 17:
        return GoldMarketState(False, "DAILY_MAINTENANCE_BREAK", "CLOSED", False, "NONE", ny_str)

    sess, is_trans, trans_label = _detect_session_and_transition(ny_dt)
    return GoldMarketState(True, "OPEN", sess, is_trans, trans_label, ny_str)


def is_gold_market_open(now_utc: Optional[datetime] = None) -> bool:
    return get_gold_market_state(now_utc).is_open

# ===== V15 (2026-12-04): session regime profile (short-vs-hold) =====
def get_v15_session_profile(now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """V15: session -> scalp-vs-hold profile for the engine.

    Asia / chop sessions = SCALP (partial 50% at +1.50 pts / +$1.00, never
    chase a runner). London / London-NY overlap / New York = HOLD (partial
    50% at +2.50 pts / +$1.50, runner to $3-5+). Falls back to the
    hour-based NY mapping if the clock state cannot be read.
    """
    try:
        st = get_gold_market_state(now_utc)
        session = str(getattr(st, "session_name", "") or "ASIA_SYDNEY_TOKYO")
    except Exception:
        session = "ASIA_SYDNEY_TOKYO"
    if session in ("LONDON_NY_OVERLAP", "LONDON", "NEW_YORK"):
        return {"session": session, "mode": "HOLD", "partial1_pts": 2.50, "partial1_usd": 1.50, "hold_target_pts": 5.00}
    return {"session": session, "mode": "SCALP", "partial1_pts": 1.50, "partial1_usd": 1.00, "hold_target_pts": 2.00}

# ===== V16 (2026-12-04): market hours never block a pending release =====
def get_v16_release_window(now_utc=None) -> Dict[str, Any]:
    """V16: session / market-hour state for a pending release.

    A pending release is NEVER blocked by the session or the market
    clock. The clock still reports the session (for the V15 regime
    short-vs-hold profile), but release is gated only by spread +
    structure confirmation + the hard safeties (spread <= $3.00,
    lot cap, margin rules, V15 rescue cut).
    """
    try:
        st = get_gold_market_state(now_utc)
        session = str(getattr(st, "session_name", "") or "UNKNOWN")
        is_open = bool(getattr(st, "is_open", True))
    except Exception:
        session, is_open = "UNKNOWN", True
    return {"session": session, "is_open": is_open, "release_allowed": True,
            "reason": "V16: session/market-hour blocks removed for pending release"}

