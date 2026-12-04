"""Quant Gold V16 synthetic tests (NOT a live/backtest).

Tests the ACTUAL shipped V16 code text by AST-extracting the V16
functions and constants from the working copy and executing them with
stubs. The full engine cannot be imported on this VM (missing
'cryptography' etc. - the VPS has them), so these tests verify the
rule logic, not the whole import graph.

Run: python tests/test_v16_synthetic.py  (from the repo root)

V16 lesson (V15.1 bug): the repo path is computed from THIS file's own
location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import time
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
CE = REPO + "/shared/capital_engine.py"
ECG = REPO + "/guards/economic_calendar_guard.py"
GMC = REPO + "/guards/gold_market_clock.py"
HARV = REPO + "/macro_intel/post_news_scalp_harvester.py"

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
ecg_src = get_source(ECG)
gmc_src = get_source(GMC)
harv_src = get_source(HARV)

# ---- shared exec namespace for the extracted V16 code ----
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v16")}
ns.update({"Tuple": tuple, "Optional": type(None), "Dict": dict, "Any": object, "List": list})
consts = extract_assignments(ee_src, {
    "V15_ENABLED", "V15_SPREAD_MAX", "V15_SPREAD_TIER2_MAX",
    "V15_SPREAD_TIER2_CONF", "V15_SPREAD_TIER3_CONF",
    "V15_SPREAD_TIER3_MIN_TARGET", "V15_WIN_FLOOR_PTS", "V15_WIN_FLOOR_USD",
    "V15_PYRAMID_MAX_LAYERS", "V15_FLIP_MAX_SECONDS",
    "V16_ENABLED", "V16_CONF_MIN", "V16_SL_MIN", "V16_SL_MAX",
    "V16_SL_ATR_M15_MULT", "V16_SL_ATR_H1_MULT", "V16_SL_BUFFER_ATR",
    "V16_TP_MIN_R", "V16_PENDING_TTL_SECONDS", "V16_PENDING_BUFFER_PTS",
    "V16_WHIPSAW_MAX_FRAC", "V16_NEWS_ARM_MINUTES", "V16_PENDING_MAX",
})
ns.update(consts)
for _fn in ("_v16_sl_distance", "_v16_tp_price", "_v16_pending_expired"):
    exec(extract_function(ee_src, _fn), ns)
for _fn in ("_v15_spread_tier", "_v16_structural_levels", "_v16_kalman_velocity",
            "_v16_compute_pending", "_v16_confirm_release", "_v16_arm_pending",
            "_v16_try_release_pending", "_v16_news_arm_window"):
    exec(extract_function(ee_src, _fn), ns)


class _Iloc:
    def __init__(self, row):
        self._row = row

    def __getitem__(self, idx):
        return self._row


class _FakeDF:
    def __init__(self, row):
        self._row = row

    def __len__(self):
        return 1

    @property
    def iloc(self):
        return _Iloc(self._row)


class _FakeMTF:
    def __init__(self, m5_row=None):
        self._m5 = m5_row

    def get_timeframe_df(self, tf):
        if tf == "M5" and self._m5 is not None:
            return _FakeDF(self._m5)
        return None


class FakeEngine:
    """Minimal engine carrying the extracted V16 methods."""

    def __init__(self, m5_row=None):
        self.mtf_engine = _FakeMTF(m5_row)
        self._v16_pending = {}

    _v15_spread_tier = ns["_v15_spread_tier"]
    _v16_structural_levels = ns["_v16_structural_levels"]
    _v16_kalman_velocity = ns["_v16_kalman_velocity"]
    _v16_compute_pending = ns["_v16_compute_pending"]
    _v16_confirm_release = ns["_v16_confirm_release"]
    _v16_arm_pending = ns["_v16_arm_pending"]
    _v16_try_release_pending = ns["_v16_try_release_pending"]
    _v16_news_arm_window = ns["_v16_news_arm_window"]


def sd(price, hi6=0.0, lo6=0.0, fib_res=0.0, fib_sup=0.0, ols_u=0.0, ols_l=0.0,
       atr_m15=6.5, atr_h1=14.0, kalman=None, ws=0.0):
    d = {"current_price": price, "atr_m15": atr_m15, "atr_h1": atr_h1,
         "m15_hi6": hi6, "m15_lo6": lo6,
         "mtf_summary": {"weighted_score": ws},
         "tradingview_summary": {"fibonacci": {"fib_618": fib_res, "fib_382": fib_sup},
                                 "ols_channel": {"upper": ols_u, "lower": ols_l}}}
    if kalman is not None:
        d["kalman_velocity"] = kalman
    return d


def m5(o, c, h, l):
    return {"open": o, "close": c, "high": h, "low": l}


print("== 1. V16 constants + V15 protections still present ==")
check("V16_ENABLED is True", consts.get("V16_ENABLED") is True)
check("V16 SL clamp $4-9", consts.get("V16_SL_MIN") == 4.00 and consts.get("V16_SL_MAX") == 9.00)
check("V16 release confidence 75% (live threshold, not 78% gate)", consts.get("V16_CONF_MIN") == 75.0)
check("V16 TP minimum 2.0R", consts.get("V16_TP_MIN_R") == 2.00)
check("V16 pending TTL 900s (15 min)", consts.get("V16_PENDING_TTL_SECONDS") == 900.0)
check("V16 trigger buffer 2.00 pts", consts.get("V16_PENDING_BUFFER_PTS") == 2.00)
check("V16 whipsaw max 50%", consts.get("V16_WHIPSAW_MAX_FRAC") == 0.50)
check("V16 max 2 pendings in RAM (one per direction)", consts.get("V16_PENDING_MAX") == 2)
check("V15 still enabled, spread cap $3.00", consts.get("V15_ENABLED") is True and consts.get("V15_SPREAD_MAX") == 3.00)
check("V15 win floor / pyramid / flip still present in source",
      "V15_WIN_FLOOR_USD" in ee_src and "V15_PYRAMID_MAX_LAYERS" in ee_src
      and "V15 RESCUE CUT" in ee_src and "V15_FLIP_MAX_SECONDS" in ee_src)

print("== 2. Structural SL distance (clamp $4-9) ==")
_sl = ns["_v16_sl_distance"]
check("ATR 6.5/14 -> max(6.5, 8.4) = 8.40", _sl(6.5, 14.0) == 8.40, str(_sl(6.5, 14.0)))
check("ATR 2/3 -> floor $4.00", _sl(2.0, 3.0) == 4.00)
check("ATR 20/20 -> cap $9.00", _sl(20.0, 20.0) == 9.00)
check("ATR 5/5 -> $5.00", _sl(5.0, 5.0) == 5.00)
check("ATR 0/0 -> floor $4.00", _sl(0.0, 0.0) == 4.00)
check("ATR 8/10 -> max(8, 6) = 8.00", _sl(8.0, 10.0) == 8.00)

print("== 3. Structural TP (next level, min 2.0R) ==")
_tp = ns["_v16_tp_price"]
check("BUY level beyond trigger, dist >= 2R -> uses level", _tp("BUY", 3660.0, 8.0, 3680.0) == 3680.0)
check("BUY level too close (dist < 2R) -> 2R", _tp("BUY", 3660.0, 8.0, 3668.0) == 3676.0)
check("BUY no level -> 2R", _tp("BUY", 3660.0, 8.0, 0.0) == 3676.0)
check("SELL level beyond trigger, dist >= 2R -> uses level", _tp("SELL", 3640.0, 8.0, 3620.0) == 3620.0)
check("SELL level too close -> 2R", _tp("SELL", 3640.0, 8.0, 3632.0) == 3624.0)
check("SELL no level -> 2R", _tp("SELL", 3640.0, 8.0, 0.0) == 3624.0)

print("== 4. Pending expiry ==")
_exp = ns["_v16_pending_expired"]
check("fresh pending not expired", _exp({"ts": time.time()}, time.time()) is False)
check("old pending expired", _exp({"ts": time.time() - 901.0}, time.time()) is True)
check("malformed pending expired", _exp({}, time.time()) is True and _exp(None, time.time()) is True)

print("== 5. Compute pending BUY ==")
eng = FakeEngine()
p = eng._v16_compute_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, atr_m15=6.5, atr_h1=14.0))
check("BUY trigger = nearest level above + 2.00", p is not None and p["trigger"] == 3660.17, str(p))
check("BUY SL dist clamped $4-9", p is not None and 4.00 <= p["sl_dist"] <= 9.00, str(p))
check("BUY SL below trigger", p is not None and p["sl"] < p["trigger"], str(p))
check("BUY TP >= 2.0R", p is not None and p["rr"] >= 2.00, str(p))
check("BUY TP is a structure level or 2R fallback", p is not None and p["tp"] > p["trigger"], str(p))
p2 = eng._v16_compute_pending("BUY", 3650.0, sd(3650.0))
check("BUY no levels -> trigger price+2, SL $4-9, TP 2R", p2 is not None and p2["trigger"] == 3652.0 and 4.00 <= p2["sl_dist"] <= 9.00 and p2["rr"] >= 2.0, str(p2))

print("== 6. Compute pending SELL ==")
p = eng._v16_compute_pending("SELL", 3650.0, sd(3650.0, lo6=3641.07, hi6=3660.0, fib_sup=3635.0, ols_l=3630.0, atr_m15=6.5, atr_h1=14.0))
check("SELL trigger = nearest level below - 2.00", p is not None and p["trigger"] == 3639.07, str(p))
check("SELL SL dist clamped $4-9", p is not None and 4.00 <= p["sl_dist"] <= 9.00, str(p))
check("SELL SL above trigger", p is not None and p["sl"] > p["trigger"], str(p))
check("SELL TP >= 2.0R", p is not None and p["rr"] >= 2.00, str(p))
check("bad direction -> None", eng._v16_compute_pending("HOLD", 3650.0, sd(3650.0)) is None)

print("== 7. Confirm release gating ==")
eng = FakeEngine()
pend_buy = {"direction": "BUY", "trigger": 3660.17, "sl": 3651.77, "tp": 3676.17, "sl_dist": 8.40, "tp_dist": 16.0, "rr": 1.90}
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 0.50, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01)
check("BUY touch + M5 close up + Kalman + -> released", ok is True, why)
ok, why = eng._v16_confirm_release(pend_buy, 3659.00, 0.50, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01)
check("BUY price has not touched trigger -> no release", ok is False, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 0.50, m5(3661.0, 3658.0, 3662.0, 3657.0), 0.01)
check("BUY M5 candle closed down -> no release", ok is False, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 0.50, m5(3655.0, 3661.0, 3670.0, 3654.0), 0.01)
check("BUY whipsaw (upper wick 9/16 > 50%) -> no release", ok is False, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 0.50, m5(3658.0, 3661.0, 3662.0, 3657.0), -0.02)
check("BUY Kalman negative -> no release", ok is False, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 3.01, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01)
check("spread $3.01 > hard cap -> no release", ok is False, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 3.00, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01)
check("spread $3.00 exactly -> release allowed", ok is True, why)
pend_sell = {"direction": "SELL", "trigger": 3639.07, "sl": 3647.47, "tp": 3623.07, "sl_dist": 8.40, "tp_dist": 16.0, "rr": 1.90}
ok, why = eng._v16_confirm_release(pend_sell, 3638.50, 0.50, m5(3642.0, 3638.0, 3643.0, 3637.0), -0.01)
check("SELL touch + M5 close down + Kalman - -> released", ok is True, why)
ok, why = eng._v16_confirm_release(pend_buy, 3660.50, 0.50, None, None)
check("no M5 candle + no Kalman -> release on touch alone", ok is True, why)

print("== 8. Arm pending in RAM ==")
eng = FakeEngine()
a = eng._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0), 82.0, "test")
check("BUY armed and stored in RAM", a is not None and eng._v16_pending.get("BUY") is a, str(eng._v16_pending))
b = eng._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0), 82.0, "test")
check("same trigger re-armed -> deduped (same object)", b is a)
c = eng._v16_arm_pending("SELL", 3650.0, sd(3650.0, lo6=3641.07, hi6=3660.0, fib_sup=3635.0, ols_l=3630.0), 88.0, "test")
check("SELL armed alongside BUY (max 2 in RAM)", c is not None and len(eng._v16_pending) == 2)
check("armed pending carries SL/TP/RR", a["sl"] < a["trigger"] < a["tp"] and a["rr"] >= 2.0, str(a))

print("== 9. Try release pending (end-to-end in RAM) ==")
eng = FakeEngine(m5_row={"open": 3658.0, "close": 3661.0, "high": 3662.0, "low": 3657.0})
eng._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, kalman=0.01, ws=5.0), 82.0, "test")
rel, why = eng._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3660.50, 0.50, 82.0)
check("armed BUY releases on touch + confirm", rel is not None and rel["direction"] == "BUY", why)
check("released pending removed from RAM", len(eng._v16_pending) == 0)
eng2 = FakeEngine(m5_row={"open": 3658.0, "close": 3661.0, "high": 3662.0, "low": 3657.0})
eng2._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, kalman=0.01, ws=5.0), 82.0, "test")
rel, why = eng2._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3655.00, 0.50, 82.0)
check("price below trigger -> stays armed", rel is None and len(eng2._v16_pending) == 1, why)
eng3 = FakeEngine()
eng3._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0), 82.0, "test")
eng3._v16_pending["BUY"]["ts"] = time.time() - 901.0
rel, why = eng3._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3660.50, 0.50, 82.0)
check("expired pending cancelled + removed", rel is None and len(eng3._v16_pending) == 0, why)
eng4 = FakeEngine(m5_row={"open": 3658.0, "close": 3661.0, "high": 3662.0, "low": 3657.0})
eng4._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, kalman=0.01, ws=5.0), 82.0, "test")
rel, why = eng4._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3660.50, 3.50, 82.0)
check("spread $3.50 at release -> NOT released, stays armed", rel is None and len(eng4._v16_pending) == 1, why)
eng5 = FakeEngine(m5_row={"open": 3658.0, "close": 3661.0, "high": 3662.0, "low": 3657.0})
eng5._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, kalman=0.01, ws=5.0), 82.0, "test")
rel, why = eng5._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3660.50, 1.80, 82.0)
check("spread $1.80 tier2 + conf 82 + target >= 2*spread+1 -> released", rel is not None, why)
eng6 = FakeEngine(m5_row={"open": 3658.0, "close": 3661.0, "high": 3662.0, "low": 3657.0})
eng6._v16_arm_pending("BUY", 3650.0, sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0, kalman=0.01, ws=5.0), 75.0, "test")
rel, why = eng6._v16_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3660.50, 1.80, 75.0)
check("spread $1.80 tier2 + conf 75 (<80) -> NOT released", rel is None and len(eng6._v16_pending) == 1, why)

print("== 10. Source presence: tags, bypass gating, guards ==")
for _tag in ("V16 PENDING ARMED", "V16 PENDING RELEASED", "V16 PENDING CANCELLED",
             "V16 NEWS ARM", "V16 SL/TP", "V16 BLOCK REMOVED"):
    check(f"log tag [{_tag}] present", _tag in ee_src)
check("bypasses guarded by V16_ENABLED (>=5 checks)", ee_src.count("if V16_ENABLED") >= 5, str(ee_src.count("if V16_ENABLED")))
check("V16_ENABLED=False reverts: release returns early when off",
      "if not V16_ENABLED or not isinstance(store, dict)" in ee_src)
check("news-arm helper in guard", "def get_v16_news_arm_window" in ecg_src)
check("harvester pending_release param + freeze bypass", "pending_release" in harv_src and "V16 BLOCK REMOVED" in harv_src)
check("harvester freeze still present for ordinary scalps", "TOXIC_ZONE_ACTIVE" in harv_src)
check("clock release window helper", "def get_v16_release_window" in gmc_src and "release_allowed" in gmc_src)
check("V15 rescue cut + pyramid + partials untouched", "V15 RESCUE CUT" in ee_src and "V15 PYRAMID BLOCKED" in ee_src and "V15 EXHAUSTION PARTIAL 50%" in ee_src)

print("== 11. Dec-4 NFP replay (13:30 VPS, $3637 -> $3712) ==")
eng = FakeEngine(m5_row={"open": 3658.0, "close": 3666.0, "high": 3668.0, "low": 3657.0})
# BUY signal @ $3654 was blocked by M15 Structure ("Below M15 6-bar High $3658.17").
# V16 arms a pending at that structure level instead of discarding it.
a = eng._v16_arm_pending("BUY", 3654.0, sd(3654.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0, ols_u=3670.0), 82.6, "m15-structure")
check("NFP: BUY pending armed at M15 high + 2.00", a is not None and a["trigger"] == 3660.17, str(a))
rel, why = eng._v16_try_release_pending(sd(3654.0, kalman=0.02, ws=6.9), 3660.50, 1.80, 82.6)
check("NFP: pending releases on breakout touch + M5 close + Kalman", rel is not None and rel["direction"] == "BUY", why)
check("NFP: released SL $4-9, TP >= 2R (not the old $10.50-22)", rel is not None and 4.00 <= rel["sl_dist"] <= 9.00 and rel["rr"] >= 2.0, str(rel))
# SELL side: the old system kept signalling SELL into the spike; V16 arms
# the SELL pending too, but it only releases on a confirmed down-move.
eng2 = FakeEngine()
b = eng2._v16_arm_pending("SELL", 3655.0, sd(3655.0, lo6=3641.07, hi6=3660.0, fib_sup=3635.0, ols_l=3630.0), 88.0, "m15-structure")
check("NFP: SELL pending also armed (OCO-style), not market-ordered", b is not None and b["trigger"] == 3639.07, str(b))
rel, why = eng2._v16_try_release_pending(sd(3655.0, kalman=0.02, ws=6.9), 3660.50, 0.50, 88.0)
check("NFP: SELL pending does NOT release while price rises", rel is None and len(eng2._v16_pending) == 1, why)

print()
print(f"RESULT: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
