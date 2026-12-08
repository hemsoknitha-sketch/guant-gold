"""Quant Gold V19 synthetic tests (NOT a live/backtest).

V19 is the "51% IMMEDIATE ENTRY" release on top of V18 (Sinath's order,
Dec 7 2026): a Buy/Sell signal with confidence STRICTLY > 51% and clean
technical health opens a MARKET position immediately, instead of being
blocked by the Conviction Gate (78%) / M15 Structure / Anti-Top-Bottom
/ V17 confluence gate and watched while the profit runs away.

"51%" is the SIGNAL CONFIDENCE percentage in the logs (e.g. 77.2%) -
NOT the V17 confluence score (which sits at -5/+20; a >51 confluence
score would be STRICTER than 35, the opposite of the order).

Tests the ACTUAL shipped V19 engine code by AST-extracting the V19/V18
/V16/V15 functions and constants from the working copy and executing
them with stubs - the same pattern as the V16/V17/V18 tests (the full
engine cannot be imported on this VM, missing 'database' etc. - the
VPS has them).

Run: python tests/test_v19_synthetic.py  (from the repo root)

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
    lg = logging.getLogger("test_v19_%d" % (int(time.time() * 1000) % 100000))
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
# At price 3758.0: m15_hi6 = 3760.6, fib_res 3762.0, ols_upper 3765.0,
# pole_hi 3757.2 (below price, excluded for BUY).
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
    strftime/gmtime delegate to the real clock (used by the day rollover)."""
    def __init__(self, now):
        self.now = float(now)

    def time(self):
        return self.now

    def strftime(self, fmt, t=None):
        return time.strftime(fmt, t)

    def gmtime(self, ts=None):
        return time.gmtime(ts)


def base_sd(spread=0.50, ws=5.0, **kw):
    sd = {"current_price": 3758.0, "spread": spread, "atr_m15": 6.5,
          "atr_h1": 14.0, "mtf_summary": {"weighted_score": ws},
          "tradingview_summary": {"fibonacci": {"fib_618": 3762.0, "fib_382": 3752.0},
                                  "ols_channel": {"upper": 3765.0, "lower": 3745.0}}}
    sd.update(kw)
    return sd


# ================================================================ 1. constants
print("== 1. V19 constants + V15/V16/V17/V18 thresholds UNCHANGED ==")
consts = extract_assignments(ee_src, {
    "V19_ENABLED", "V19_CONF_MIN", "V19_COOLDOWN_SECONDS",
    "V19_LOT_FIXED", "V19_MAX_OPEN_POSITIONS",
    "V18_ENABLED", "V18_HEARTBEAT_SECONDS", "V18_LOG_DEDUPE_SECONDS",
    "V17_ENABLED", "V17_SCORE_MIN", "V17_CLUSTER_MIN_TOOLS",
    "V17_TP_MIN_R", "V17_CONF_MIN", "V17_PENDING_TTL_SECONDS",
    "V17_LOT_FIXED",
    "V16_ENABLED", "V16_CONF_MIN", "V16_SL_MIN", "V16_SL_MAX",
    "V16_SL_ATR_M15_MULT", "V16_SL_ATR_H1_MULT",
    "V16_TP_MIN_R", "V16_PENDING_TTL_SECONDS",
    "V15_ENABLED", "V15_SPREAD_MAX", "V15_SPREAD_TIER2_MAX",
    "V15_SPREAD_TIER2_CONF", "V15_SPREAD_TIER3_CONF",
    "V15_SPREAD_TIER3_MIN_TARGET", "V15_WIN_FLOOR_PTS",
    "V15_WIN_FLOOR_USD", "V15_PYRAMID_MAX_LAYERS",
})
check("V19_ENABLED is True", consts.get("V19_ENABLED") is True)
check("V19 conf gate is STRICTLY > 51.0", consts.get("V19_CONF_MIN") == 51.0)
check("V19 cooldown 60s per direction", consts.get("V19_COOLDOWN_SECONDS") == 60.0)
check("V19 fixed lot 0.01", consts.get("V19_LOT_FIXED") == 0.01)
check("V19 max open positions 5", consts.get("V19_MAX_OPEN_POSITIONS") == 5)
check("V18 heartbeat still 60s", consts.get("V18_HEARTBEAT_SECONDS") == 60.0)
check("V17 score gate still 35 (NOT loosened)", consts.get("V17_SCORE_MIN") == 35.0)
check("V17 cluster still >=3 tools", consts.get("V17_CLUSTER_MIN_TOOLS") == 3)
check("V17 TP min still 2.0R", consts.get("V17_TP_MIN_R") == 2.00)
check("V17 conf min still 75", consts.get("V17_CONF_MIN") == 75.0)
check("V17 TTL still 900s", consts.get("V17_PENDING_TTL_SECONDS") == 900.0)
check("V17 lot fixed still 0.01", consts.get("V17_LOT_FIXED") == 0.01)
check("V16 SL clamp still $4-9", consts.get("V16_SL_MIN") == 4.0 and consts.get("V16_SL_MAX") == 9.0)
check("V16 TP min still 2.0R", consts.get("V16_TP_MIN_R") == 2.00)
check("V15 spread cap still $3.00", consts.get("V15_SPREAD_MAX") == 3.00)
check("V15 tier2 conf still 80", consts.get("V15_SPREAD_TIER2_CONF") == 80.0)
check("V15 tier3 conf still 90", consts.get("V15_SPREAD_TIER3_CONF") == 90.0)
check("V15 pyramid max still 3 layers", consts.get("V15_PYRAMID_MAX_LAYERS") == 3)

# ================================================================ 2. source presence
print("== 2. Source presence: tags, cycle wiring, V19 switch ==")
check("log tag [V19 IMMEDIATE ENTRY] present", "[V19 IMMEDIATE ENTRY]" in ee_src)
check("log tag [V19 BLOCK REMOVED] present", "[V19 BLOCK REMOVED]" in ee_src)
check("log tag [V19 HEALTH BLOCK] present", "[V19 HEALTH BLOCK]" in ee_src)
check("log tag [V19 COOLDOWN] present", "[V19 COOLDOWN]" in ee_src)
check("51% is signal confidence, not confluence score (comment)",
      "NOT the V17 confluence" in ee_src and "signal confidence" in ee_src.lower())
check("V19 helper signature", "def _v19_try_immediate_entry(self, direction, signal_data, current_price, confidence)" in ee_src)
check("cycle calls V19 before V16",
      ee_src.index("self._v19_try_immediate_entry(") < ee_src.index("# V16: Super Smart Pending Orders"))
# V21: the guards gained a `_v21_released is None` conjunct (a V21
# release occupies the slot exactly like a V19 entry). The V19
# condition itself is unchanged: when V19 opened, V16/V17/gate are
# still skipped (the added conjunct cannot re-enable them).
check("V16 release skipped when V19 opened", "if V16_ENABLED and _v19_immediate is None and _v21_released is None:" in ee_src)
check("V16 news arm skipped when V19 opened", "elif V16_ENABLED and _v19_immediate is None and _v21_released is None and action in" in ee_src)
check("V17 cycle skipped when V19 opened", "if V17_ENABLED and _v16_released is None and _v19_immediate is None and _v21_released is None:" in ee_src)
check("V19 occupies slot in heartbeat diag", "V19_immediate_occupies_slot" in ee_src)
check("gate block skipped when V19 opened", "if _v16_released is None and _v19_immediate is None and _v21_released is None:" in ee_src)
check("heartbeat shows v19_today + last_v19", "v19_today=%d" in ee_src and "last_v19=%s" in ee_src)
check("V19_ENABLED=False guard in helper", "if not V19_ENABLED:\n            return None" in ee_src)
check("strictly-greater conf check", "if conf <= V19_CONF_MIN:" in ee_src)
check("spread hard cap $3.00 via V15 tiers", "self._v15_spread_tier(spread, conf, _macro_aligned, tp_dist)" in ee_src)
check("V19 name-collision note (V19.0 news catalyst is unrelated)",
      "V19.0" in ee_src and "predates this release numbering" in ee_src)

# ================================================================ 3. exec harness
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v19")}
ns.update({"Tuple": tuple, "Optional": type(None), "Dict": dict, "Any": object, "List": list})
ns.update(consts)
ns["_v17_matrix_module"] = lambda: None  # Kelly falls back to fixed 0.01
for _fn in ("_v19_try_immediate_entry", "_v19_record_entry",
            "_v18_deduped_log", "_v18_heartbeat",
            "_v15_spread_tier", "_v16_structural_levels", "_v17_kelly_lot",
            "_v16_sl_distance", "_v16_tp_price"):
    exec(extract_function(ee_src, _fn), ns)


class _Stub:
    pass


def bind(fn_name, stub):
    return types.MethodType(ns[fn_name], stub)


def make_stub(handler, mtf=None, open_trades=None):
    st = _Stub()
    st.mtf_engine = mtf if mtf is not None else _FakeMTF(M15_DF, H1_DF)
    st._open_trades = list(open_trades or [])
    st.get_active_gold_trades_list = lambda: list(st._open_trades)
    for _fn in ("_v19_try_immediate_entry", "_v19_record_entry",
                "_v18_deduped_log", "_v18_heartbeat",
                "_v15_spread_tier", "_v16_structural_levels", "_v17_kelly_lot"):
        setattr(st, _fn, bind(_fn, st))
    return st


def has_tag(records, tag):
    return any(tag in r for r in records)


# ================================================================ 4. conf gate
print("== 3. Confidence gate: STRICTLY > 51% (signal confidence %) ==")
lg, h = fresh_logger()
ns["logger"] = lg
ns["V19_ENABLED"] = True
ns["V18_ENABLED"] = True
st = make_stub(h)
# sl_dist = max(6.5*1.0, 14.0*0.6) = 8.4 -> BUY SL 3749.60, TP fallback 3774.80 (2.0R)
e = st._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 52.0)
check("conf 52% opens", e is not None and e["direction"] == "BUY", str(e))
check("entry price = signal price", e is not None and e["entry"] == 3758.0)
check("SL dist $8.40 (structural, in $4-9 clamp)", e is not None and abs((3758.0 - e["sl"]) - 8.40) < 0.01, str(e))
check("SL below entry for BUY", e is not None and e["sl"] == 3749.60, str(e))
check("TP is >= 2.0R (16.80 pts)", e is not None and abs((e["tp"] - 3758.0) - 16.80) < 0.01, str(e))
check("TP2/TP3 extend TP1 (0.5x / 1.0x step)", e is not None and e["tp2"] == 3783.20 and e["tp3"] == 3791.60, str(e))
check("lot is fixed 0.01", e is not None and e["lot"] == 0.01, str(e))
check("entry logs [V19 IMMEDIATE ENTRY]", has_tag(h.records, "[V19 IMMEDIATE ENTRY]"))
check("entry logs [V19 BLOCK REMOVED] (all bypassed gates)",
      has_tag(h.records, "[V19 BLOCK REMOVED]") and any("Conviction Gate" in r and "M15 Structure" in r for r in h.records))

lg2, h2 = fresh_logger()
ns["logger"] = lg2
st2 = make_stub(h2)
check("conf 51% does NOT open (strictly greater)", st2._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 51.0) is None)
check("conf 50% does not open", st2._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 50.0) is None)
check("no V19 entry tag at conf <= 51%", not has_tag(h2.records, "[V19 IMMEDIATE ENTRY]"))
check("conf 51.5% opens", st2._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 51.5) is not None)
check("HOLD action never opens", st2._v19_try_immediate_entry("HOLD", base_sd(), 3758.0, 99.0) is None)

# SELL mirror
lg3, h3 = fresh_logger()
ns["logger"] = lg3
st3 = make_stub(h3)
es = st3._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 77.2)
check("SELL 77.2% opens (the Dec 7 blocked-signal case)", es is not None and es["direction"] == "SELL", str(es))
check("SELL SL above entry (3758 + 8.40)", es is not None and es["sl"] == 3766.40, str(es))
check("SELL TP below entry by 2.0R", es is not None and abs((3758.0 - es["tp"]) - 16.80) < 0.01, str(es))

# ================================================================ 5. health / spread
print("== 4. Health: spread tiers + sane market data ==")
lg4, h4 = fresh_logger()
ns["logger"] = lg4
st4 = make_stub(h4)
# spread $3.01: hard cap -> health block, no entry
check("spread $3.01 blocks (hard cap)", st4._v19_try_immediate_entry("BUY", base_sd(spread=3.01), 3758.0, 95.0) is None)
check("spread $3.01 logs [V19 HEALTH BLOCK]", has_tag(h4.records, "[V19 HEALTH BLOCK]"))
# spread $3.00, conf 95%, macro aligned (ws +5), TP 16.8 >= $7 -> T3 allows
e3 = st4._v19_try_immediate_entry("BUY", base_sd(spread=3.00), 3758.0, 95.0)
check("spread $3.00 allows at conf 95% + macro + TP>=$7 (T3)", e3 is not None, str(e3))
# spread $3.00, conf 52% -> T3 needs 90% -> health block
check("spread $3.00 + conf 52% blocks (T3 needs 90%)",
      st4._v19_try_immediate_entry("SELL", base_sd(spread=3.00, ws=-5.0), 3758.0, 52.0) is None)
# (clear the BUY cooldown from the T3 entry above so the T2 BUY checks
# below test the spread tier, not the cooldown)
st4._v19_last_entry_ts = {}
# spread $1.50, conf 52% -> T2 needs 80% -> health block (falls to pendings)
check("spread $1.50 + conf 52% blocks (T2 needs 80%)",
      st4._v19_try_immediate_entry("BUY", base_sd(spread=1.50), 3758.0, 52.0) is None)
# spread $1.50, conf 85%, TP 16.8 >= 2*1.5+1=4 -> T2 allows
e2 = st4._v19_try_immediate_entry("BUY", base_sd(spread=1.50), 3758.0, 85.0)
check("spread $1.50 + conf 85% + TP>=2xspread+$1 allows (T2)", e2 is not None, str(e2))
st4._v19_last_entry_ts = {}
# invalid market data
check("price $100 blocks (insane price)", st4._v19_try_immediate_entry("BUY", base_sd(), 100.0, 90.0) is None)
check("price $0 blocks", st4._v19_try_immediate_entry("BUY", base_sd(), 0.0, 90.0) is None)
check("invalid price logs [V19 HEALTH BLOCK]", has_tag(h4.records, "[V19 HEALTH BLOCK]"))

# ================================================================ 6. SL clamp + TP fallback
print("== 5. SL clamp $4-9 + TP always >= 2.0R ==")
lg5, h5 = fresh_logger()
ns["logger"] = lg5
st5 = make_stub(h5)
# huge ATRs -> SL dist clamps to $9.00
e_big = st5._v19_try_immediate_entry("BUY", base_sd(atr_m15=30.0, atr_h1=40.0), 3758.0, 80.0)
check("huge ATR -> SL dist clamped to $9.00", e_big is not None and abs((3758.0 - e_big["sl"]) - 9.00) < 0.01, str(e_big))
check("huge ATR -> TP dist $18.00 (2.0R)", e_big is not None and abs((e_big["tp"] - 3758.0) - 18.00) < 0.01, str(e_big))
# tiny ATRs -> SL dist clamps to $4.00
e_small = st5._v19_try_immediate_entry("SELL", base_sd(ws=-5.0, atr_m15=0.5, atr_h1=0.5), 3758.0, 80.0)
check("tiny ATR -> SL dist clamped to $4.00", e_small is not None and abs((e_small["sl"] - 3758.0) - 4.00) < 0.01, str(e_small))
check("tiny ATR -> TP dist $8.00 (2.0R)", e_small is not None and abs((3758.0 - e_small["tp"]) - 8.00) < 0.01, str(e_small))
# no structure levels at all (empty MTF + no fib/ols) -> fixed 2.0R fallback, never blocks on TP
st5b = make_stub(h5, mtf=_FakeMTF(None, None))
e_nolvl = st5b._v19_try_immediate_entry("BUY", {"current_price": 3758.0, "spread": 0.50,
                                                "atr_m15": 6.5, "atr_h1": 14.0,
                                                "mtf_summary": {"weighted_score": 5.0}}, 3758.0, 80.0)
check("no structure levels -> TP still 2.0R fallback (never blocks)",
      e_nolvl is not None and abs((e_nolvl["tp"] - 3758.0) - 16.80) < 0.01, str(e_nolvl))

# ================================================================ 7. cooldown + caps
print("== 6. Anti-spam: 60s cooldown per direction + position caps ==")
lg6, h6 = fresh_logger()
ns["logger"] = lg6
clock = _FakeClock(1700000000.0)
ns["time"] = clock
st6 = make_stub(h6)
e_first = st6._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 80.0)
check("first BUY entry opens", e_first is not None)
check("second BUY within 60s blocked (cooldown)",
      st6._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 90.0) is None)
check("second BUY at same price within 60s blocked (duplicate event)",
      st6._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 90.0) is None)
check("cooldown logs [V19 COOLDOWN]", has_tag(h6.records, "[V19 COOLDOWN]"))
check("opposite direction within 60s still allowed (per-direction cooldown)",
      st6._v19_try_immediate_entry("SELL", base_sd(ws=-5.0), 3758.0, 90.0) is not None)
clock.now += 61.0
check("BUY allowed again after 61s", st6._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 90.0) is not None)
ns["time"] = time
# position caps
lg7, h7 = fresh_logger()
ns["logger"] = lg7
st7 = make_stub(h7, open_trades=[{"direction": "BUY"}] * 5)
check("5 open positions blocks with [V19 COOLDOWN]",
      st7._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 90.0) is None and has_tag(h7.records, "[V19 COOLDOWN]"))
st7b = make_stub(h7, open_trades=[{"direction": "BUY"}] * 4)
check("4 open positions still allows entry",
      st7b._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 90.0) is not None)

# ================================================================ 8. heartbeat + record
print("== 7. Heartbeat shows v19_today + last_v19; day rollover ==")
lg8, h8 = fresh_logger()
ns["logger"] = lg8
ns["V18_ENABLED"] = True
st8 = make_stub(h8)
st8._v18_heartbeat({"score": 20.0, "direction": "NEUTRAL", "valid": True, "clusters": 1,
                    "best_price": 0.0, "best_tools": [], "h1_direction": "NEUTRAL",
                    "h1_agree": None, "armed": False, "released": False,
                    "fail": "score +20.0 < 35"})
check("heartbeat with no V19 entries shows last_v19=none",
      len(h8.records) == 1 and "last_v19=none" in h8.records[0] and "v19_today=0" in h8.records[0],
      str(h8.records))
st8._v19_entries_today = 3
st8._v19_last_entry = {"direction": "SELL", "price": 3759.15, "ts": 1700000000.0}
st8._v18_last_heartbeat_ts = 0.0
st8._v18_heartbeat({"score": -5.0, "direction": "SELL", "valid": True, "clusters": 0,
                    "best_price": 0.0, "best_tools": [], "h1_direction": "NEUTRAL",
                    "h1_agree": None, "armed": False, "released": False,
                    "fail": "score -5.0 < 35"})
check("heartbeat shows v19_today=3", len(h8.records) == 2 and "v19_today=3" in h8.records[1], str(h8.records))
check("heartbeat shows last_v19=SELL@3759.15",
      len(h8.records) == 2 and "last_v19=SELL@$3759.15" in h8.records[1], str(h8.records))
# day rollover: yesterday's count resets to 1 on a new entry
st8._v19_entries_day = "2000-01-01"
st8._v19_entries_today = 7
st8._v19_record_entry("BUY", 3758.0, time.time())
check("day rollover resets today's count to 1", st8._v19_entries_today == 1, str(st8._v19_entries_today))
check("record keeps last entry for heartbeat",
      isinstance(getattr(st8, "_v19_last_entry", None), dict) and st8._v19_last_entry.get("direction") == "BUY")

# ================================================================ 9. V19 off = exact V18
print("== 8. V19_ENABLED=False = exact V18 behaviour ==")
lg9, h9 = fresh_logger()
ns["logger"] = lg9
ns["V19_ENABLED"] = False
st9 = make_stub(h9)
check("V19 off -> no immediate entry even at conf 99%",
      st9._v19_try_immediate_entry("BUY", base_sd(), 3758.0, 99.0) is None)
check("V19 off -> no V19 tags at all",
      not any("[V19 " in r for r in h9.records), str(h9.records))
ns["V19_ENABLED"] = True

# ================================================================ summary
print()
print(f"RESULT: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("OK: synthetic test passed")
