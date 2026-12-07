"""Quant Gold V20 synthetic tests (NOT a live/backtest).

V20 is the "Macro Direction Filter + Loss Halt" release on top of V19
(Dec 7 2026, after the evening audit). Two changes ONLY:

(a) MACRO DIRECTION FILTER (V19 immediate-entry path only): a V19
    entry is blocked when the latest macro catalyst bias opposes the
    signal direction AND abs(bias) >= 8.0 pts. Blocked entries fall
    through to the V16/V17 pending logic (open nothing). No macro
    reading yet, or a reading older than 10 min, FAILS OPEN (entry
    allowed). Dec 7 evening: macro SELL -10.5/-9.4/-11.6/STRONG_SELL
    -14.1 while V19 opened 5 BUYs in a row (73.7/78.8/73.6/80.9/71.1%)
    - with the filter all 5 would have been blocked (backward-looking
    estimate: save ~$5.93 net; the macro is sometimes wrong - morning
    Dec 7 it read STRONG_BUY +10.9..+20.3 while price later fell - so
    the filter trades FEWER, more direction-aligned entries; it is
    not magic).

(b) CODE-ENFORCED CONSECUTIVE-LOSS HALT (per user): V19-origin deals
    are tracked per user from dispatch (order ref) through broker
    re-map to broker deal id. At the broker-sync close hook each V19
    deal's close is counted ONCE (deduped per deal id - the live log
    re-reports the same closed deal ~every 10 s). A V19 win (pnl > 0)
    resets the counter to 0; a V19 loss (pnl <= 0) adds 1. At 2
    consecutive V19 losses the user halts: dispatch skips ALL new
    entries for that user until UTC midnight. Management of open
    positions (flip closes, rescue, partials, SL/TP, sync closes) is
    NEVER blocked. Manual/adopted trades never count.

Tests the ACTUAL shipped V20 engine code by AST-extracting the
V20/V19/V18/V16/V15 functions and constants from the working copy
and executing them with stubs - the same pattern as the V19 tests
(the full engine cannot be imported on this VM, missing 'database'
etc. - the VPS has them).

Run: python tests/test_v20_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import time
import types
from pathlib import Path

import numpy as np
import pandas as pd

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def get_source(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def extract_function(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError(f"function {name} not found")


def extract_assignments(src, names):
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in names:
                out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


ee_src = get_source(EE)


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage())


def fresh_logger():
    lg = logging.getLogger("test_v20_%d" % (int(time.time() * 1000) % 100000))
    lg.setLevel(logging.DEBUG)
    lg.handlers = []
    lg.propagate = False
    h = _ListHandler()
    lg.addHandler(h)
    return lg, h


def df_from_closes(closes, spread=1.2, vol=150):
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "open": closes - 0.3, "high": closes + spread,
        "low": closes - spread, "close": closes,
        "volume": np.full(len(closes), vol, dtype=float)})


# M15 closes rising 3745.0 -> 3760.2 (20 bars); H1 closes 3720 -> 3758.
M15_DF = df_from_closes([3745.0 + i * 0.8 for i in range(20)])
H1_DF = df_from_closes([3720.0 + i * 2.0 for i in range(20)])


class _FakeMTF:
    def __init__(self, m15=None, h1=None):
        self._m15 = m15
        self._h1 = h1

    def get_timeframe_df(self, tf):
        return {"M15": self._m15, "H1": self._h1}.get(tf)


class _FakeClock:
    """Controllable clock: time() moves only when the test moves it;
    gmtime() returns a FIXED UTC day (settable) so the UTC-midnight
    rollover can be tested without waiting a day."""
    def __init__(self, now, day=None):
        self.now = float(now)
        self.day = day if day is not None else time.gmtime(now)

    def time(self):
        return self.now

    def strftime(self, fmt, t=None):
        return time.strftime(fmt, t if t is not None else self.day)

    def gmtime(self, ts=None):
        if ts is None:
            return self.day
        return time.gmtime(ts)


def base_sd(spread=0.50, ws=5.0, **kw):
    sd = {"current_price": 3758.0, "spread": spread, "atr_m15": 6.5,
          "atr_h1": 14.0, "mtf_summary": {"weighted_score": ws},
          "tradingview_summary": {"fibonacci": {"fib_618": 3762.0, "fib_382": 3752.0},
                                  "ols_channel": {"upper": 3765.0, "lower": 3745.0}}}
    sd.update(kw)
    return sd


# ================================================================ 1. constants
print("== 1. V20 constants + V19/V15 thresholds UNCHANGED ==")
consts = extract_assignments(ee_src, {
    "V20_ENABLED", "V20_MACRO_MIN_BIAS", "V20_MACRO_MAX_AGE_SECONDS",
    "V20_LOSS_HALT_COUNT",
    "V19_ENABLED", "V19_CONF_MIN", "V19_COOLDOWN_SECONDS",
    "V19_LOT_FIXED", "V19_MAX_OPEN_POSITIONS",
    "V18_ENABLED", "V18_HEARTBEAT_SECONDS", "V18_LOG_DEDUPE_SECONDS",
    "V17_ENABLED", "V17_SCORE_MIN", "V17_CLUSTER_MIN_TOOLS",
    "V17_TP_MIN_R", "V17_CONF_MIN", "V17_PENDING_TTL_SECONDS",
    "V17_LOT_FIXED",
    "V16_ENABLED", "V16_CONF_MIN", "V16_SL_MIN", "V16_SL_MAX",
    "V16_TP_MIN_R", "V16_PENDING_TTL_SECONDS",
    "V15_ENABLED", "V15_SPREAD_MAX", "V15_SPREAD_TIER2_MAX",
    "V15_SPREAD_TIER2_CONF", "V15_SPREAD_TIER3_CONF",
    "V15_SPREAD_TIER3_MIN_TARGET", "V15_WIN_FLOOR_PTS",
    "V15_WIN_FLOOR_USD", "V15_PYRAMID_MAX_LAYERS",
})
check("V20_ENABLED is True", consts.get("V20_ENABLED") is True)
check("V20 macro min bias is 8.0 pts", consts.get("V20_MACRO_MIN_BIAS") == 8.0)
check("V20 macro max age is 600s (10 min)", consts.get("V20_MACRO_MAX_AGE_SECONDS") == 600.0)
check("V20 loss halt count is 2", consts.get("V20_LOSS_HALT_COUNT") == 2)
check("V19_ENABLED is True", consts.get("V19_ENABLED") is True)
check("V19 conf gate is STRICTLY > 51.0", consts.get("V19_CONF_MIN") == 51.0)
check("V19 cooldown 60s per direction", consts.get("V19_COOLDOWN_SECONDS") == 60.0)
check("V19 fixed lot 0.01", consts.get("V19_LOT_FIXED") == 0.01)
check("V19 max open positions 5", consts.get("V19_MAX_OPEN_POSITIONS") == 5)
check("V17 score gate still 35 (NOT loosened)", consts.get("V17_SCORE_MIN") == 35.0)
check("V17 cluster still >=3 tools", consts.get("V17_CLUSTER_MIN_TOOLS") == 3)
check("V16 SL clamp still $4-9", consts.get("V16_SL_MIN") == 4.0 and consts.get("V16_SL_MAX") == 9.0)
check("V15 spread cap still $3.00", consts.get("V15_SPREAD_MAX") == 3.00)
check("V15 tier2 conf still 80", consts.get("V15_SPREAD_TIER2_CONF") == 80.0)
check("V15 tier3 conf still 90", consts.get("V15_SPREAD_TIER3_CONF") == 90.0)
check("V15 pyramid max still 3 layers", consts.get("V15_PYRAMID_MAX_LAYERS") == 3)

# ================================================================ 2. source presence
print("== 2. Source presence: V20 tags, helpers, wiring ==")
check("log tag [V20 MACRO BLOCK] present", "[V20 MACRO BLOCK]" in ee_src)
check("log tag [V20 MACRO FAIL-OPEN] present", "[V20 MACRO FAIL-OPEN]" in ee_src)
check("log tag [V20 LOSS HALT] present", "[V20 LOSS HALT]" in ee_src)
check("V20 macro check helper exists", "def _v20_macro_check(self, direction, confidence, price)" in ee_src)
check("V20 record-close helper exists", "def _v20_record_close(self, user_id, deal_id, pnl)" in ee_src)
check("V20 is-halted helper exists", "def _v20_is_halted(self, user_id)" in ee_src)
check("V20 can-enter gate exists", "def _v20_user_can_enter(self, user_id)" in ee_src)
check("V20 deal tracking helpers exist",
      "def _v20_note_v19_deal(self, user_id, deal_ref)" in ee_src
      and "def _v20_migrate_v19_deal(self, user_id, old_ref, new_deal_id)" in ee_src)
check("macro reading stored at catalyst computation",
      "self._v20_macro_score = float(_m_sc)" in ee_src and "self._v20_macro_ts = time.time()" in ee_src)
check("V19 helper calls the macro check (guarded, fails open)",
      "_v20_macro_check(direction, conf, price)" in ee_src
      and "_v20_macro_ok = True" in ee_src)
check("dispatch takes is_v19_immediate", "is_v19_immediate: bool = False" in ee_src)
check("cycle passes is_v19_immediate to dispatch", "is_v19_immediate=(_v19_immediate is not None)" in ee_src)
check("dispatch gates new orders on the halt", "if not self._v20_user_can_enter(cid):" in ee_src)
check("dispatch records V19 deal refs", "self._v20_note_v19_deal(cid, str(deal_id))" in ee_src)
check("broker-sync re-map migrates V19 refs", "self._v20_migrate_v19_deal(cid, deal_key, bp_deal)" in ee_src)
check("broker-sync close hook counts V19 closes", "self._v20_record_close(cid, deal_id, upl)" in ee_src)
check("halt gate is only in dispatch (management never consults it)",
      ee_src.count("_v20_user_can_enter(") == 2 and ee_src.count("_v20_is_halted(") == 2,
      "user_can_enter refs=%d is_halted refs=%d" % (ee_src.count("_v20_user_can_enter("), ee_src.count("_v20_is_halted(")))
# The broker-sync close branch (from "confirmed closed" to Step 2)
# counts V19 closes but never gates on the halt: closes are
# management, and a halted user's open positions must still close.
_hook = ee_src.split("confirmed closed on Capital.com broker")[1].split("# Step 2: Entry price sanity")[0]
check("close hook counts V19 closes but never gates on the halt",
      "_v20_record_close(cid, deal_id, upl)" in _hook
      and "_v20_user_can_enter" not in _hook and "_v20_is_halted" not in _hook,
      "hook region chars=%d" % len(_hook))

# ================================================================ 3. exec harness
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v20")}
ns.update({"Tuple": tuple, "Optional": type(None), "Dict": dict, "Any": object, "List": list})
ns.update(consts)
ns["_v17_matrix_module"] = lambda: None  # Kelly falls back to fixed 0.01
for _fn in ("_v20_today_utc", "_v20_loss_state_for", "_v20_is_halted",
            "_v20_user_can_enter", "_v20_note_v19_deal",
            "_v20_migrate_v19_deal", "_v20_record_close", "_v20_macro_check",
            "_v19_try_immediate_entry", "_v19_record_entry",
            "_v18_deduped_log", "_v18_heartbeat",
            "_v15_spread_tier", "_v16_structural_levels", "_v17_kelly_lot",
            "_v16_sl_distance", "_v16_tp_price"):
    exec(extract_function(ee_src, _fn), ns)


class _Stub:
    pass


def bind(fn_name, stub):
    return types.MethodType(ns[fn_name], stub)


_V20_FNS = ("_v20_today_utc", "_v20_loss_state_for", "_v20_is_halted",
            "_v20_user_can_enter", "_v20_note_v19_deal",
            "_v20_migrate_v19_deal", "_v20_record_close", "_v20_macro_check",
            "_v19_try_immediate_entry", "_v19_record_entry",
            "_v18_deduped_log", "_v18_heartbeat",
            "_v15_spread_tier", "_v16_structural_levels", "_v17_kelly_lot")


def make_stub(handler, mtf=None, open_trades=None):
    st = _Stub()
    st.mtf_engine = mtf if mtf is not None else _FakeMTF(M15_DF, H1_DF)
    st._open_trades = list(open_trades or [])
    st.get_active_gold_trades_list = lambda: list(st._open_trades)
    for _fn in _V20_FNS:
        setattr(st, _fn, bind(_fn, st))
    return st


def has_tag(records, tag):
    return any(tag in r for r in records)


def tag_count(records, tag):
    return sum(1 for r in records if tag in r)


# ================================================================ 4. macro filter
print("== 3. Macro filter blocks opposite BUY at -9.4/-10.5/-14.1 ==")
ns["V20_ENABLED"] = True
ns["V18_ENABLED"] = True


def macro_case(score, age_s=0.0, now=None):
    """Fresh stub + logger with a stored macro reading of `score` pts,
    `age_s` seconds old. Returns (stub, handler)."""
    lg, h = fresh_logger()
    ns["logger"] = lg
    st = make_stub(h)
    _now = float(now if now is not None else time.time())
    st._v20_macro_score = float(score)
    st._v20_macro_bias = "SELL" if score < 0 else ("BUY" if score > 0 else "NEUTRAL")
    st._v20_macro_ts = _now - float(age_s)
    return st, h


# Dec 7 evening BUY confs, macro SELL -10.5: all three blocked.
st, h = macro_case(-10.5)
check("BUY 73.7% blocked at macro -10.5", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is None)
check("BUY 78.8% blocked at macro -10.5", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 78.8) is None)
check("BUY 71.1% blocked at macro -10.5", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 71.1) is None)
check("block logs [V20 MACRO BLOCK] with macro SELL -10.5 pts",
      has_tag(h.records, "[V20 MACRO BLOCK]") and any("macro SELL -10.5 pts opposes" in r for r in h.records),
      str(h.records))

st, h = macro_case(-9.4)
check("BUY 73.6% blocked at macro -9.4", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.6) is None)
st, h = macro_case(-14.1)
check("BUY 80.9% blocked at macro STRONG_SELL -14.1", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 80.9) is None)
check("no entry tag on macro block", not has_tag(h.records, "[V19 IMMEDIATE ENTRY]"))

# Dec 7 evening replay: all 5 BUYs blocked at -10.5, then at -9.4.
for _sc in (-10.5, -9.4):
    st, h = macro_case(_sc)
    _all_blocked = all(
        st._v19_try_immediate_entry("BUY", base_sd(), 3771.42 + i, _c) is None
        for i, _c in enumerate((73.7, 78.8, 73.6, 80.9, 71.1)))
    check("Dec 7 evening replay: all 5 BUYs blocked at macro %+.1f" % _sc, _all_blocked)

# Weak / aligned macro allows.
st, h = macro_case(-3.0)
check("BUY allowed at weak opposing macro -3.0 (< 8.0)", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is not None)
st._v19_last_entry_ts = {}
st, h = macro_case(3.3)
check("BUY allowed at weak macro +3.3", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is not None)
st, h = macro_case(-10.5)
check("SELL allowed at aligned macro -10.5", st._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 77.2) is not None)
st, h = macro_case(10.5)
check("BUY allowed at aligned macro +10.5", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is not None)
st, h = macro_case(10.5)
check("SELL blocked at opposing macro +10.5", st._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 77.2) is None)
check("SELL block names macro BUY +10.5 pts",
      any("macro BUY +10.5 pts opposes" in r for r in h.records), str(h.records))

# Threshold boundary: exactly 8.0 blocks, 7.9 allows.
st, h = macro_case(-8.0)
check("BUY blocked at exactly -8.0 (boundary >= 8.0)", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is None)
st, h = macro_case(-7.9)
check("BUY allowed at -7.9 (just below threshold)", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is not None)
st, h = macro_case(8.0)
check("SELL blocked at exactly +8.0", st._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 77.2) is None)

# ================================================================ 5. fail-open
print("== 4. Fail-open: no reading / stale reading allows entry ==")
lg, h = fresh_logger()
ns["logger"] = lg
st = make_stub(h)  # no macro attributes at all
e = st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7)
check("no macro reading: BUY allowed (fail-open)", e is not None, str(e))
check("no macro reading logs [V20 MACRO FAIL-OPEN]", has_tag(h.records, "[V20 MACRO FAIL-OPEN]"))
check("fail-open still logs the V19 entry", has_tag(h.records, "[V19 IMMEDIATE ENTRY]"))

st, h = macro_case(-14.1, age_s=601.0)
e = st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7)
check("stale macro (601s old): BUY allowed (fail-open)", e is not None, str(e))
check("stale macro logs [V20 MACRO FAIL-OPEN]", has_tag(h.records, "[V20 MACRO FAIL-OPEN]"))
st, h = macro_case(-14.1, age_s=599.0)
check("fresh macro (599s old): BUY still blocked", st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7) is None)

# ================================================================ 6. loss halt
print("== 5. Loss halt: 2 consecutive V19 losses halt one user ==")
DAY1 = time.struct_time((2026, 12, 7, 0, 0, 0, 0, 0, 0))
DAY2 = time.struct_time((2026, 12, 8, 0, 0, 0, 0, 0, 0))
clock = _FakeClock(1700000000.0, day=DAY1)
ns["time"] = clock
lg, h = fresh_logger()
ns["logger"] = lg
st = make_stub(h)
U = 859271875
V = 1744387717

check("fresh user can enter", st._v20_user_can_enter(U) is True)
check("fresh user not halted", st._v20_is_halted(U) is False)

# Loss 1: V19 deal #1 closes -$2.06.
st._v20_note_v19_deal(U, "o_111")
st._v20_record_close(U, "o_111", -2.06)
check("after 1 V19 loss: counter=1, not halted",
      st._v20_loss_state_for(U)["losses"] == 1 and not st._v20_is_halted(U))
check("after 1 V19 loss: user can still enter", st._v20_user_can_enter(U) is True)
check("no halt tag after 1 loss", not has_tag(h.records, "[V20 LOSS HALT]"))

# The same deal re-reported (live log re-reports ~every 10s): must NOT count twice.
st._v20_record_close(U, "o_111", -2.06)
check("re-reported close of same deal does NOT double-count",
      st._v20_loss_state_for(U)["losses"] == 1)

# Loss 2: V19 deal #2 closes -$2.21 -> halt.
st._v20_note_v19_deal(U, "o_222")
st._v20_record_close(U, "o_222", -2.21)
check("after 2nd V19 loss: counter=2, halted",
      st._v20_loss_state_for(U)["losses"] == 2 and st._v20_is_halted(U))
check("halted user cannot enter", st._v20_user_can_enter(U) is False)
check("halt logs [V20 LOSS HALT] once with 2 consecutive losses",
      tag_count(h.records, "[V20 LOSS HALT]") == 1
      and any("2 consecutive V19 losses" in r and "halted until UTC midnight" in r for r in h.records),
      str(h.records))

# A third V19 loss (pre-halt position) does NOT re-log the halt.
st._v20_note_v19_deal(U, "o_333")
st._v20_record_close(U, "o_333", -2.24)
check("3rd loss while halted does not re-log the halt",
      tag_count(h.records, "[V20 LOSS HALT]") == 1)

# Other user unaffected.
check("other user unaffected by the halt", st._v20_user_can_enter(V) is True)
check("other user counter is 0", st._v20_loss_state_for(V)["losses"] == 0)
st._v20_note_v19_deal(V, "o_999")
st._v20_record_close(V, "o_999", -5.00)
check("other user's own loss counts only for them",
      st._v20_loss_state_for(V)["losses"] == 1 and st._v20_is_halted(V) is False)

# Manual / adopted / non-V19 closes never count.
st._v20_record_close(U, "manual-deal-1", -2.24)
st._v20_record_close(U, "manual-deal-2", -10.00)
check("manual closes never count (counter still 3, no new halt)",
      st._v20_loss_state_for(U)["losses"] == 3 and tag_count(h.records, "[V20 LOSS HALT]") == 1)

# A V19 win resets the counter and lifts the halt.
st._v20_note_v19_deal(U, "o_444")
st._v20_record_close(U, "o_444", 0.21)
check("V19 win resets counter to 0 and lifts halt",
      st._v20_loss_state_for(U)["losses"] == 0 and not st._v20_is_halted(U)
      and st._v20_user_can_enter(U) is True)
check("win-after-halt logs the lift",
      any("halt lifted after V19 win" in r for r in h.records), str(h.records))

# A single loss after a win does not halt (consecutive counter).
st._v20_note_v19_deal(U, "o_555")
st._v20_record_close(U, "o_555", -1.00)
check("loss after win: counter=1, not halted",
      st._v20_loss_state_for(U)["losses"] == 1 and not st._v20_is_halted(U))

# UTC midnight resets the halt.
st._v20_note_v19_deal(U, "o_666")
st._v20_record_close(U, "o_666", -1.50)
check("2nd consecutive loss re-halts", st._v20_is_halted(U) is True)
clock.day = DAY2
clock.now += 86400.0
check("UTC midnight: halt auto-resets", st._v20_is_halted(U) is False)
check("UTC midnight: counter resets to 0", st._v20_loss_state_for(U)["losses"] == 0)
check("UTC midnight: user can enter again", st._v20_user_can_enter(U) is True)

# Re-map migration: order ref -> broker deal id stays V19-origin.
st._v20_note_v19_deal(U, "o_abc")
st._v20_migrate_v19_deal(U, "o_abc", "00000000-7c66-7d26-0302-8ce3000154c4")
st._v20_record_close(U, "00000000-7c66-7d26-0302-8ce3000154c4", -2.24)
check("migrated broker deal id still counts as V19 loss",
      st._v20_loss_state_for(U)["losses"] == 1)
st._v20_record_close(U, "o_abc", -2.24)
check("old order ref no longer counts after migration",
      st._v20_loss_state_for(U)["losses"] == 1)
ns["time"] = time

# ================================================================ 7. V19 intact
print("== 6. V19 behaviour intact under V20 (aligned macro) ==")
lg, h = fresh_logger()
ns["logger"] = lg
st = make_stub(h)
st._v20_macro_score = 10.5
st._v20_macro_bias = "BUY"
st._v20_macro_ts = time.time()
e = st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7)
check("BUY 73.7% opens with aligned macro +10.5", e is not None and e["direction"] == "BUY", str(e))
check("aligned entry still logs [V19 IMMEDIATE ENTRY]", has_tag(h.records, "[V19 IMMEDIATE ENTRY]"))
check("aligned entry has no [V20 MACRO BLOCK]", not has_tag(h.records, "[V20 MACRO BLOCK]"))
st._v19_last_entry_ts = {}
st._v20_macro_score = -10.5
st._v20_macro_bias = "SELL"
st._v20_macro_ts = time.time()
es = st._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 77.2)
check("SELL 77.2% opens with aligned macro -10.5", es is not None and es["direction"] == "SELL", str(es))
check("conf 51% still does not open (V19 gate unchanged)",
      st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 51.0) is None)

# ================================================================ 8. V20 off
print("== 7. V20_ENABLED=False = exact V19 behaviour ==")
lg, h = fresh_logger()
ns["logger"] = lg
ns["V20_ENABLED"] = False
st = make_stub(h)
st._v20_macro_score = -14.1
st._v20_macro_bias = "STRONG_SELL"
st._v20_macro_ts = time.time()
e = st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 73.7)
check("V20 off: BUY opens despite macro -14.1 (filter skipped)", e is not None, str(e))
check("V20 off: no [V20 MACRO BLOCK] tag", not has_tag(h.records, "[V20 MACRO BLOCK]"))
check("V20 off: no [V20 MACRO FAIL-OPEN] tag", not has_tag(h.records, "[V20 MACRO FAIL-OPEN]"))
st._v20_note_v19_deal(U, "o_off1")
st._v20_record_close(U, "o_off1", -2.06)
st._v20_note_v19_deal(U, "o_off2")
st._v20_record_close(U, "o_off2", -2.21)
check("V20 off: losses are not counted", st._v20_loss_state_for(U)["losses"] == 0)
check("V20 off: user never halts", st._v20_is_halted(U) is False)
check("V20 off: user can always enter", st._v20_user_can_enter(U) is True)
check("V20 off: no [V20 LOSS HALT] tag", not has_tag(h.records, "[V20 LOSS HALT]"))
ns["V20_ENABLED"] = True

# ================================================================ summary
print()
print(f"RESULT: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("OK: synthetic test passed")
