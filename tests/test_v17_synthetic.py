"""Quant Gold V17 synthetic tests (NOT a live/backtest).

Tests (a) the cleaned TV matrix module directly (it is pure
numpy/pandas, so it CAN be imported here), and (b) the ACTUAL shipped
V17 engine code by AST-extracting the V17 functions and constants from
the working copy and executing them with stubs - the same pattern as
the V16 test (the full engine cannot be imported on this VM, missing
'cryptography' etc. - the VPS has them).

Run: python tests/test_v17_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
MATRIX = REPO + "/core/tv_confluence_matrix.py"

sys.path.insert(0, REPO + "/core")
import tv_confluence_matrix as tvm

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
mx_src = get_source(MATRIX)

# ---------------------------------------------------------------- matrix
def df_from_closes(closes, spread=1.2, vol=150):
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "open": closes - 0.3, "high": closes + spread,
        "low": closes - spread, "close": closes,
        "volume": np.full(len(closes), vol, dtype=float)})


def build_turn_series(turns, bars_per_leg=5):
    """Interpolate linearly between turning-point prices."""
    vals = []
    for k in range(len(turns) - 1):
        a, b = turns[k], turns[k + 1]
        for j in range(bars_per_leg):
            vals.append(a + (b - a) * j / bars_per_leg)
    vals.append(turns[-1])
    return np.asarray(vals, dtype=float)


print("== 1. Matrix: invalid fallback returns NO fake levels (gap #15) ==")
mx = tvm.TradingViewConfluenceMatrix()
tiny = df_from_closes(np.linspace(3650, 3652, 5))
r = mx.compute_confluence(tiny, 3651.0, None)
check("insufficient data -> valid False", r.get("valid") is False)
check("insufficient data -> no clusters", r.get("clusters") == [])
check("insufficient data -> no fake 4000.0 price anywhere",
      "4000" not in str(r))
check("insufficient data -> score 0, direction NEUTRAL",
      r.get("score") == 0.0 and r.get("direction") == "NEUTRAL")

print("== 2. Matrix: win rate is NOT fabricated (gap #5) ==")
np.random.seed(3)
n = 120
base = 3650 + np.cumsum(np.random.randn(n) * 0.8)
base[:40] -= np.linspace(0, 12, 40)
df = df_from_closes(base)
dfh = df.iloc[::4].reset_index(drop=True)
mx2 = tvm.TradingViewConfluenceMatrix()
r2 = mx2.compute_confluence(df, float(base[-1]), dfh)
check("estimated_win_rate is None (uncalibrated)", r2.get("estimated_win_rate") is None)
check("win-rate note says UNCALIBRATED", "UNCALIBRATED" in str(r2.get("estimated_win_rate_note")))
check("no 94.5% fabrication in the cleaned module", "94.5" not in mx_src)
check("ATR-scaled cluster tolerance = max(1.0, 0.25*ATR)",
      abs(r2.get("cluster_tol", 0) - max(1.0, 0.25 * r2.get("atr_m15", 0))) < 0.01,
      str(r2.get("cluster_tol")))
check("H1 is wired: h1_direction present", r2.get("h1_direction") in ("BUY", "SELL", "NEUTRAL"))

print("== 3. Matrix: Golden Pocket is direction-aware (gap #2) ==")
bull = build_turn_series([3640, 3680, 3660, 3690, 3675, 3700])
df_bull = df_from_closes(bull)
rb = tvm.TradingViewConfluenceMatrix().compute_confluence(df_bull, float(bull[-1]), None)
check("bull swing detected (low early, high late)", rb.get("is_bull_swing") is True)
bear = build_turn_series([3700, 3660, 3680, 3640, 3660, 3620])
df_bear = df_from_closes(bear)
rc = tvm.TradingViewConfluenceMatrix().compute_confluence(df_bear, float(bear[-1]), None)
check("bear swing detected (high early, low late)", rc.get("is_bull_swing") is False)
check("bear pocket sits ABOVE the swing low (resistance, not support)",
      rc["fibonacci"]["golden_pocket_low"] > float(np.min(df_bear["low"].values[-30:])),
      str(rc["fibonacci"]))
check("bull pocket sits BELOW the swing high",
      rb["fibonacci"]["golden_pocket_high"] < float(np.max(df_bull["high"].values[-30:])),
      str(rb["fibonacci"]))

print("== 4. Matrix: pitchfork uses REAL swing pivots (gap #3) ==")
wavy = build_turn_series([3650, 3670, 3655, 3680, 3660, 3690, 3670, 3700])
pf = tvm.compute_pitchfork_from_pivots(
    df_from_closes(wavy)["high"].values, df_from_closes(wavy)["low"].values,
    float(len(wavy)), window=5)
check("wavy data -> pitchfork valid with real pivots", pf.get("valid") is True)
check("pitchfork pivots are real swing pivots (3 of them)", len(pf.get("pivots", [])) == 3)
flat = df_from_closes(np.linspace(3650, 3651, 10))
pf2 = tvm.compute_pitchfork_from_pivots(
    flat["high"].values, flat["low"].values, 10.0, window=5)
check("too few bars -> pitchfork invalid, never fake", pf2.get("valid") is False)

print("== 5. Matrix: harmonic bearish branch CAN fire now (gap #4) ==")
# Bearish Gartley: X=3700 H, A=3660 L, B=3684.7 H, C=3669.4 L, D~3691.4
s_bear = build_turn_series([3680, 3700, 3660, 3684.7, 3669.4, 3691.4])
df_hb = df_from_closes(s_bear)
hb = tvm.detect_harmonic_xabcd_patterns(
    df_hb["high"].values, df_hb["low"].values, df_hb["close"].values)
check("bearish Gartley fires", hb.get("pattern_name") == "BEARISH_GARTLEY", str(hb))
check("bearish bias is SELL", hb.get("bias") == "SELL")
check("bearish PRZ is above A (correct sign)", hb.get("prz_price", 0) > 3660, str(hb))
s_bull = build_turn_series([3680, 3660, 3700, 3675.3, 3690.6, 3668.6])
df_hu = df_from_closes(s_bull)
hu = tvm.detect_harmonic_xabcd_patterns(
    df_hu["high"].values, df_hu["low"].values, df_hu["close"].values)
check("bullish Gartley fires", hu.get("pattern_name") == "BULLISH_GARTLEY", str(hu))
check("bullish bias is BUY", hu.get("bias") == "BUY")
check("bullish PRZ is below A (correct sign)", hu.get("prz_price", 0) < 3700, str(hu))
np.random.seed(11)
rnd = df_from_closes(3650 + np.cumsum(np.random.randn(60) * 2.0))
hr = tvm.detect_harmonic_xabcd_patterns(
    rnd["high"].values, rnd["low"].values, rnd["close"].values)
check("random data -> no fake pattern (prz 0.0 when none)",
      (not hr.get("has_pattern")) and hr.get("prz_price") == 0.0, str(hr))
check("only Gartley/Bat are pattern names (no Butterfly/Crab/Cypher)",
      '"BUTTERFLY_' not in mx_src and '"CRAB' not in mx_src and '"CYPHER' not in mx_src)
check("Bat 0.886 ratio present in code", "0.886" in mx_src)

print("== 6. Matrix: OLS R-squared gate (gap #13) ==")
trend = df_from_closes(np.linspace(3600, 3700, 60) + np.random.randn(60) * 0.5)
ols_t = tvm.compute_ols_regression_channel(trend["close"].values[-40:])
check("strong trend -> OLS valid (R2 >= 0.30)", ols_t.get("ols_valid") is True, str(ols_t.get("r_squared")))
noise = df_from_closes(3650 + np.random.randn(60) * 8.0)
ols_n = tvm.compute_ols_regression_channel(noise["close"].values[-40:])
check("pure noise -> OLS invalid (R2 < 0.30)", ols_n.get("ols_valid") is False, str(ols_n.get("r_squared")))
rn = tvm.TradingViewConfluenceMatrix().compute_confluence(noise, float(noise["close"].values[-1]), None)
check("noise confluence notes OLS ignored", any("OLS_IGNORED_LOW_R2" in x for x in rn.get("reasons", [])))

print("== 7. Matrix: zero-weight tools + weak Fourier (gaps #6-8) ==")
g = tvm.compute_gann_angles(3650.0, 0.0, 40.0, scale_pts_per_bar=6.5)
check("Gann carries score_weight 0.0", g.get("score_weight") == 0.0)
c = tvm.compute_fibonacci_circles(0.0, 3650.0, 10.0, 3670.0, 40.0, 3660.0, scale_p_per_t=2.0)
check("Fib circles carry score_weight 0.0", c.get("score_weight") == 0.0)
sp = tvm.compute_fibonacci_spiral(0.0, 3650.0, 40.0, 3660.0, scale_p=2.0)
check("Fib spiral carries score_weight 0.0", sp.get("score_weight") == 0.0)
fc = tvm.compute_fourier_time_cycles(np.linspace(3650, 3660, 20))
check("Fourier on 20 bars -> unreliable flag", fc.get("reliable") is False)

print("== 8. Matrix: magnet snap actually used (gap #12) ==")
grid = [3640.10, 3641.55, 3650.00, 3660.25]
check("snap picks nearest real OHLC level", tvm.snap_to_market_grid(3641.70, grid) == 3641.55)
check("snap with empty grid returns the target", tvm.snap_to_market_grid(3641.70, []) == 3641.70)

print("== 9. Matrix: cluster rule >= 3 independent tools ==")
two_tools = [{"price": 3650.0, "tool": "POC", "direction": "BOTH"},
             {"price": 3650.40, "tool": "AVWAP", "direction": "BOTH"}]
check("2 tools agreeing -> NO cluster", tvm.find_confluence_clusters(two_tools, tol=1.50) == [])
three_tools = two_tools + [{"price": 3650.20, "tool": "FIB_618", "direction": "BOTH"}]
cl = tvm.find_confluence_clusters(three_tools, tol=1.50)
check("3 tools agreeing -> 1 cluster", len(cl) == 1, str(cl))
check("cluster price is the median of members",
      cl and abs(cl[0]["price"] - 3650.20) < 0.01, str(cl))
check("same tool twice does NOT count as 2 tools",
      tvm.find_confluence_clusters(
          [{"price": 3650.0, "tool": "POC", "direction": "BOTH"},
           {"price": 3650.10, "tool": "POC", "direction": "BOTH"},
           {"price": 3650.20, "tool": "AVWAP", "direction": "BOTH"}], tol=1.50) == [])
check("tight-range data forms a real cluster (>=3 tools)",
      len(r2.get("clusters", [])) >= 1, str(r2.get("clusters")))

print("== 10. Matrix: Kelly + RRR implemented (gap #1) ==")
check("Kelly 60% win, 2:1 payoff, quarter-Kelly = 0.10",
      tvm.kelly_fraction(0.6, 2.0, 1.0) == 0.10, str(tvm.kelly_fraction(0.6, 2.0, 1.0)))
check("Kelly no edge (40% win, 1:2) = 0.0", tvm.kelly_fraction(0.4, 1.0, 2.0) == 0.0)
check("Kelly invalid inputs = 0.0", tvm.kelly_fraction(None, 2.0, 1.0) == 0.0)
check("Kelly lot: <20 DEMO trades -> fixed 0.01",
      tvm.kelly_lot(30.0, None, None, None, 0, 6.0) == 0.01)
check("Kelly lot: 25 trades, edge -> 0.01..0.10",
      0.01 <= tvm.kelly_lot(1000.0, 0.6, 2.0, 1.0, 25, 6.0) <= 0.10,
      str(tvm.kelly_lot(1000.0, 0.6, 2.0, 1.0, 25, 6.0)))
check("RRR 3650/3644/3662 = 2.0", tvm.compute_rrr(3650, 3644, 3662) == 2.0)
check("RRR SL == entry -> 0.0", tvm.compute_rrr(3650, 3650, 3662) == 0.0)

print("== 11. Matrix: H1 agreement (gap #10) ==")
mxx = tvm.TradingViewConfluenceMatrix()
check("H1 invalid/neutral -> does not block (no data != disagreement)",
      mxx.h1_agrees({"h1_valid": False, "h1_direction": "NEUTRAL"}, "BUY") is True)
check("H1 BUY agrees with BUY",
      mxx.h1_agrees({"h1_valid": True, "h1_direction": "BUY"}, "BUY") is True)
check("H1 BUY blocks SELL",
      mxx.h1_agrees({"h1_valid": True, "h1_direction": "BUY"}, "SELL") is False)
check("H1 SELL blocks BUY",
      mxx.h1_agrees({"h1_valid": True, "h1_direction": "SELL"}, "BUY") is False)

# ---------------------------------------------------------------- engine
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v17")}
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
    "V17_ENABLED", "V17_CONF_MIN", "V17_SCORE_MIN", "V17_CLUSTER_MIN_TOOLS",
    "V17_PENDING_TTL_SECONDS", "V17_PENDING_MAX", "V17_NEWS_SPREAD_MAX",
    "V17_TP_MIN_R", "V17_KELLY_MIN_TRADES", "V17_LOT_FIXED", "V17_LOT_MAX",
})
ns.update(consts)
for _fn in ("_v16_sl_distance", "_v16_tp_price", "_v16_pending_expired"):
    exec(extract_function(ee_src, _fn), ns)
for _fn in ("_v15_spread_tier", "_v16_structural_levels", "_v16_kalman_velocity",
            "_v16_compute_pending", "_v16_confirm_release", "_v16_arm_pending",
            "_v16_try_release_pending", "_v16_news_arm_window",
            "_v17_confluence", "_v17_kelly_lot", "_v17_compute_pending",
            "_v17_arm_pending", "_v17_confirm_release",
            "_v17_try_release_pending", "_v17_cycle"):
    exec(extract_function(ee_src, _fn), ns)


class _FakeMatrix:
    @staticmethod
    def h1_agrees(conf, direction):
        if not isinstance(conf, dict) or not conf.get("h1_valid"):
            return True
        return str(conf.get("h1_direction", "NEUTRAL")).upper() == str(direction).upper()


ns["_v17_matrix_module"] = lambda: {"matrix": _FakeMatrix(),
                                   "compute_rrr": tvm.compute_rrr}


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
    """Minimal engine carrying the extracted V16+V17 methods."""

    def __init__(self, m5_row=None, canned=None):
        self.mtf_engine = _FakeMTF(m5_row)
        self._v16_pending = {}
        self._v17_pending = {}
        self._v17_demo_stats = {}
        self._canned = canned  # (conf, clusters) returned by _v17_confluence

    def _v17_confluence(self, signal_data):
        return self._canned if self._canned is not None else (None, [])

    def _v17_kelly_lot(self, signal_data, sl_dist):
        return 0.01

    _v15_spread_tier = ns["_v15_spread_tier"]
    _v16_structural_levels = ns["_v16_structural_levels"]
    _v16_kalman_velocity = ns["_v16_kalman_velocity"]
    _v16_compute_pending = ns["_v16_compute_pending"]
    _v16_confirm_release = ns["_v16_confirm_release"]
    _v16_arm_pending = ns["_v16_arm_pending"]
    _v16_try_release_pending = ns["_v16_try_release_pending"]
    _v16_news_arm_window = ns["_v16_news_arm_window"]
    _v17_compute_pending = ns["_v17_compute_pending"]
    _v17_arm_pending = ns["_v17_arm_pending"]
    _v17_confirm_release = ns["_v17_confirm_release"]
    _v17_try_release_pending = ns["_v17_try_release_pending"]
    _v17_cycle = ns["_v17_cycle"]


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


def cluster(price, tools=("POC", "FIB_618", "AVWAP")):
    return {"price": price, "tools": list(tools), "tool_count": len(tools),
            "members": [], "spread": 0.5}


def conf(score, h1="BUY", h1_valid=True, ext1618=3670.0):
    return {"valid": True, "score": score, "direction": "BUY" if score >= 35 else ("SELL" if score <= -35 else "NEUTRAL"),
            "h1_direction": h1, "h1_valid": h1_valid,
            "fibonacci": {"ext_1618": ext1618}}


print("== 12. V17 constants + V15/V16 protections still present ==")
check("V17_ENABLED is True", consts.get("V17_ENABLED") is True)
check("V17 score gate 35", consts.get("V17_SCORE_MIN") == 35.0)
check("V17 cluster needs >= 3 tools", consts.get("V17_CLUSTER_MIN_TOOLS") == 3)
check("V17 pending TTL 900s (15 min)", consts.get("V17_PENDING_TTL_SECONDS") == 900.0)
check("V17 max 2 pendings in RAM", consts.get("V17_PENDING_MAX") == 2)
check("V17 news spread cap $1.80", consts.get("V17_NEWS_SPREAD_MAX") == 1.80)
check("V17 TP minimum 2.0R", consts.get("V17_TP_MIN_R") == 2.00)
check("V17 Kelly needs 20 DEMO trades, fixed lot 0.01, cap 0.10",
      consts.get("V17_KELLY_MIN_TRADES") == 20 and consts.get("V17_LOT_FIXED") == 0.01
      and consts.get("V17_LOT_MAX") == 0.10)
check("V16 + V15 constants untouched",
      consts.get("V16_ENABLED") is True and consts.get("V15_ENABLED") is True
      and consts.get("V15_SPREAD_MAX") == 3.00)
check("V15 rescue cut + pyramid + partials untouched in source",
      "V15 RESCUE CUT" in ee_src and "V15 PYRAMID BLOCKED" in ee_src
      and "V15 EXHAUSTION PARTIAL 50%" in ee_src)
check("V16 pending path untouched in source",
      "V16 PENDING RELEASED" in ee_src and "V16 PENDING ARMED" in ee_src)

print("== 13. V17 compute pending: BUY LIMIT from a cluster below price ==")
canned = (conf(60.0), [cluster(3640.0), cluster(3655.0)])
eng = FakeEngine(canned=canned)
p = eng._v17_compute_pending("BUY", cluster(3640.0), 3650.0,
                             sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                                fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0),
                             conf(60.0))
check("BUY cluster below price -> LIMIT kind", p is not None and p["kind"] == "LIMIT", str(p))
check("BUY LIMIT trigger = cluster price (snapped)", p is not None and p["trigger"] == 3640.0, str(p))
check("BUY SL dist clamped $4-9", p is not None and 4.00 <= p["sl_dist"] <= 9.00, str(p))
check("BUY SL is the invalidation level", p is not None and p["invalidation"] == p["sl"], str(p))
check("BUY TP = next cluster, RR >= 2.0", p is not None and p["tp"] == 3655.0 and p["rr"] >= 2.0, str(p))
check("BUY pending carries cluster tools + score + lot",
      p is not None and p["cluster_tool_count"] >= 3 and p["score"] == 60.0 and p["lot"] == 0.01, str(p))

print("== 14. V17 compute pending: SELL STOP + no-TP rule ==")
canned_s = (conf(-60.0, h1="SELL", ext1618=3620.0),
            [cluster(3641.0), cluster(3620.0)])
eng = FakeEngine(canned=canned_s)
p = eng._v17_compute_pending("SELL", cluster(3641.0), 3650.0,
                             sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                                fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0),
                             conf(-60.0, h1="SELL", ext1618=3620.0))
check("SELL cluster below price -> STOP kind", p is not None and p["kind"] == "STOP", str(p))
check("SELL STOP trigger = cluster - 2.00", p is not None and p["trigger"] == 3639.0, str(p))
check("SELL SL above trigger, dist $4-9", p is not None and p["sl"] > p["trigger"] and 4.00 <= p["sl_dist"] <= 9.00, str(p))
check("SELL TP = next cluster below, RR >= 2.0", p is not None and p["tp"] == 3620.0 and p["rr"] >= 2.0, str(p))
canned_bad = (conf(60.0, ext1618=3645.0), [cluster(3640.0)])
eng = FakeEngine(canned=canned_bad)
p = eng._v17_compute_pending("BUY", cluster(3640.0), 3650.0,
                             sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                                fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0),
                             conf(60.0, ext1618=3645.0))
check("no TP level gives >= 2.0R -> NO arm (None)", p is None, str(p))
check("bad direction -> None",
      eng._v17_compute_pending("HOLD", cluster(3640.0), 3650.0, sd(3650.0), conf(60.0)) is None)

print("== 15. V17 release gate: score + H1 + RRR + news spread ==")
pend_buy = {"direction": "BUY", "kind": "LIMIT", "trigger": 3640.0, "sl": 3633.05,
            "tp": 3655.0, "tp2": 3670.0, "sl_dist": 6.95, "tp_dist": 15.0,
            "rr": 2.16, "score": 60.0, "invalidation": 3633.05, "lot": 0.01}
eng = FakeEngine()
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), False)
check("BUY LIMIT pullback + M5 up + Kalman + score 60 + H1 BUY -> release", ok is True, why)
ok, why = eng._v17_confirm_release(pend_buy, 3650.00, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), False)
check("BUY LIMIT price never pulled back -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(20.0), False)
check("score +20 < +35 -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0, h1="SELL"), False)
check("H1 SELL disagrees with BUY -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0, h1_valid=False), False)
check("H1 invalid -> does not block", ok is True, why)
low_rr = dict(pend_buy, rr=1.50)
ok, why = eng._v17_confirm_release(low_rr, 3639.50, 0.50, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), False)
check("RRR 1.50 < 2.0 -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 1.90, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), True)
check("news path spread $1.90 > $1.80 -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 1.80, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), True)
check("news path spread $1.80 exactly -> release", ok is True, why)
pend_stop = {"direction": "BUY", "kind": "STOP", "trigger": 3660.17, "sl": 3651.77,
             "tp": 3676.17, "tp2": 3680.0, "sl_dist": 8.40, "tp_dist": 16.0,
             "rr": 2.10, "score": 60.0, "invalidation": 3651.77, "lot": 0.01}
ok, why = eng._v17_confirm_release(pend_stop, 3660.50, 0.50, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01, conf(60.0), False)
check("BUY STOP breakout touch + M5 up -> release", ok is True, why)
ok, why = eng._v17_confirm_release(pend_stop, 3659.00, 0.50, m5(3658.0, 3661.0, 3662.0, 3657.0), 0.01, conf(60.0), False)
check("BUY STOP price below trigger -> no release", ok is False, why)
ok, why = eng._v17_confirm_release(pend_buy, 3639.50, 3.01, m5(3638.0, 3641.0, 3642.0, 3637.0), 0.01, conf(60.0), False)
check("spread $3.01 > hard cap -> no release", ok is False, why)

print("== 16. V17 arm + invalidation + release end-to-end ==")
eng = FakeEngine(m5_row={"open": 3638.0, "close": 3641.0, "high": 3642.0, "low": 3637.0},
                 canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
a = eng._v17_arm_pending("BUY", cluster(3640.0), 3650.0,
                         sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                            fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.01, ws=5.0),
                         conf(60.0), "cluster-cycle")
check("BUY cluster pending armed in RAM", a is not None and eng._v17_pending.get("BUY") is a, str(eng._v17_pending))
rel, why = eng._v17_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3639.50, 0.50, 82.0, conf(60.0))
check("armed BUY LIMIT releases on pullback + confirm", rel is not None and rel["direction"] == "BUY", why)
check("released pending removed from RAM", len(eng._v17_pending) == 0)
eng = FakeEngine(m5_row={"open": 3638.0, "close": 3641.0, "high": 3642.0, "low": 3637.0},
                 canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
eng._v17_arm_pending("BUY", cluster(3640.0), 3650.0,
                     sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                        fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.01, ws=5.0),
                     conf(60.0), "cluster-cycle")
rel, why = eng._v17_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3632.00, 0.50, 82.0, conf(60.0))
check("price below invalidation $3633.05 -> CANCELLED, not released",
      rel is None and len(eng._v17_pending) == 0, why)
eng = FakeEngine(m5_row={"open": 3638.0, "close": 3641.0, "high": 3642.0, "low": 3637.0},
                 canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
eng._v17_arm_pending("BUY", cluster(3640.0), 3650.0,
                     sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                        fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.01, ws=5.0),
                     conf(60.0), "cluster-cycle")
rel, why = eng._v17_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3639.50, 0.50, 82.0, conf(-60.0, h1="SELL"))
check("confluence flipped to -60 -> CANCELLED, not released",
      rel is None and len(eng._v17_pending) == 0, why)
eng = FakeEngine(canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
eng._v17_arm_pending("BUY", cluster(3640.0), 3650.0,
                     sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                        fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0),
                     conf(60.0), "cluster-cycle")
eng._v17_pending["BUY"]["ts"] = time.time() - 901.0
rel, why = eng._v17_try_release_pending(sd(3650.0, kalman=0.01, ws=5.0), 3639.50, 0.50, 82.0, conf(60.0))
check("expired (15 min TTL) -> CANCELLED, not released",
      rel is None and len(eng._v17_pending) == 0, why)

print("== 17. V17 cycle: arm from clusters, then release ==")
eng = FakeEngine(m5_row={"open": 3638.0, "close": 3641.0, "high": 3642.0, "low": 3637.0},
                 canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
out = eng._v17_cycle(sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                         fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.01, ws=5.0),
                     3650.0, 0.50, 82.0)
check("cycle arms BUY LIMIT from the cluster below price",
      out is None and "BUY" in eng._v17_pending
      and eng._v17_pending["BUY"]["trigger"] == 3640.0, str(eng._v17_pending))
out = eng._v17_cycle(sd(3650.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                         fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.01, ws=5.0),
                     3639.50, 0.50, 82.0)
check("next cycle releases it on pullback + confirm",
      out is not None and out["direction"] == "BUY" and len(eng._v17_pending) == 0, str(out))
eng = FakeEngine(canned=(conf(0.0), [cluster(3640.0), cluster(3655.0)]))
out = eng._v17_cycle(sd(3650.0), 3650.0, 0.50, 82.0)
check("neutral score (0) -> nothing armed", out is None and len(eng._v17_pending) == 0)
eng = FakeEngine(canned=(None, []))
out = eng._v17_cycle(sd(3650.0), 3650.0, 0.50, 82.0)
check("no confluence data -> cycle does nothing (V16 continues)",
      out is None and len(eng._v17_pending) == 0)

print("== 18. V17_ENABLED=False = exact V16 behaviour ==")
ns["V17_ENABLED"] = False
eng = FakeEngine(canned=(conf(60.0), [cluster(3640.0), cluster(3655.0)]))
a = eng._v17_arm_pending("BUY", cluster(3640.0), 3650.0, sd(3650.0), conf(60.0), "test")
check("V17 off -> arm returns None", a is None)
out = eng._v17_cycle(sd(3650.0), 3650.0, 0.50, 82.0)
check("V17 off -> cycle returns None, nothing armed",
      out is None and len(eng._v17_pending) == 0)
ns["V17_ENABLED"] = True
check("V17 off switch is a real code guard (not just a comment)",
      "if not V17_ENABLED:" in ee_src and ee_src.count("if not V17_ENABLED") >= 2)

print("== 19. Source presence: tags, module, NFP replay ==")
for _tag in ("V17 CLUSTER", "V17 PENDING ARMED", "V17 PENDING RELEASED",
             "V17 PENDING CANCELLED", "V17 CONFLUENCE"):
    check(f"log tag [{_tag}] present", _tag in ee_src)
check("engine imports the cleaned matrix lazily", "_v17_matrix_module" in ee_src
      and "tv_confluence_matrix" in ee_src)
check("matrix module exists in core/", Path(MATRIX).exists())
check("cycle hook calls _v17_cycle after the V16 block",
      "_v17_cycle(" in ee_src and "_v16_released is None" in ee_src)
# NFP Dec-4 replay: BUY cluster armed at $3660.17 area, SELL never releases up.
eng = FakeEngine(m5_row={"open": 3658.0, "close": 3666.0, "high": 3668.0, "low": 3657.0},
                 canned=(conf(60.0), [cluster(3658.17), cluster(3680.0)]))
out = eng._v17_cycle(sd(3654.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                         fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.02, ws=6.9),
                     3654.0, 1.80, 82.6)
check("NFP replay: BUY STOP armed above the M15-high cluster",
      out is None and "BUY" in eng._v17_pending
      and eng._v17_pending["BUY"]["trigger"] == 3660.17, str(eng._v17_pending))
out = eng._v17_cycle(sd(3654.0, hi6=3658.17, lo6=3640.0, fib_res=3665.0,
                         fib_sup=3635.0, ols_u=3670.0, ols_l=3630.0, kalman=0.02, ws=6.9),
                     3660.50, 1.80, 82.6)
check("NFP replay: BUY STOP releases on breakout at spread $1.80",
      out is not None and out["direction"] == "BUY", str(out))

print()
print(f"RESULT: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
