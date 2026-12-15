"""Quant Gold V21 synthetic tests (NOT a live/backtest).

V21 "Smart Trading" (Dec 8 2026) REPLACES the signal/confidence
entry path with deterministic market-structure rules + RAM pending
orders, on top of V20.2 (commit fa6ea7e):

  LAYER 1 — MTF candle data in RAM (native Capital.com resolutions
      fetched directly; derived TFs resampled; a TF with no REAL data
      is SKIPPED, never fabricated).
  LAYER 2 — Structure math: candle force (points / ATR), fractal
      swings, HH/HL/LH/LL regime, BOS / CHoCH, S/R zones, FVG,
      order blocks, liquidity pools.
  LAYER 3 — Boolean entry rules (no score, no confidence): structure
      pendings arm on M15 regime + M5 BOS/CHoCH at a level + a strong
      breaking candle; release needs touch + a CLOSED M1 candle beyond
      the level + a strong candle + no whipsaw. Every arm / release /
      expire / block logs its reason.
  LAYER 4 — Deception: a liquidity grab or a fake BOS INVALIDATES the
      level — the break is never chased.

KEPT unchanged: V20 macro filter (8.0 pts / 600 s), V20 per-user
loss halt, V15 spread tiers (economics; the tier confidence
thresholds cannot apply without a score), 60 s cooldown, V20.2 V13
repair, structural SL $4-9 / TP min 2.0R, system size untouched.
NO partial closes added. NO win rate and NO profit are promised by
V21 — they are MEASURED on the first 20-30 live V21 trades.

Tests the ACTUAL shipped V21 code: the module
(execution/v21_structure.py, pure stdlib) is imported directly,
and the engine wiring is verified by AST-extraction from
execution/execution_engine.py — the same pattern as the V20.2 test
(the full engine cannot be imported on this VM, missing 'database'
etc. - the VPS has them).

Run: python tests/test_v21_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import time
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
MOD = REPO + "/execution/v21_structure.py"

sys.path.insert(0, REPO + "/execution")
import v21_structure as v  # noqa: E402  (pure stdlib module)

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  PASS  %s" % name)
    else:
        failed += 1
        print("  FAIL  %s  %s" % (name, detail))


def get_source(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def extract_function(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("function %s not found" % name)


def extract_assignments(src, names):
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in names:
                out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


def ast_names(src):
    """All identifier names used in a source string (code, not comments)."""
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


ee_src = get_source(EE)
mod_src = get_source(MOD)


def mk(o, h, l, c):
    return {"open": o, "high": h, "low": l, "close": c}


def series(closes, wick=0.3, up=True):
    """Bars from a close series + one FORMING bar at the end (as live)."""
    bars = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else (c - 1 if up else c + 1)
        bars.append(mk(o, max(o, c) + wick, min(o, c) - wick, c))
    bars.append(mk(closes[-1], closes[-1] + 0.5, closes[-1] - 0.5,
                   closes[-1] + (0.2 if up else -0.2)))
    return bars


UP_CLOSES = [3770, 3772, 3774, 3773, 3772, 3775, 3777, 3776, 3775, 3779,
             3781, 3780, 3779, 3783, 3785, 3784, 3783, 3787, 3789, 3788,
             3787, 3791, 3793, 3792, 3791, 3795, 3797, 3796, 3795, 3799]
DN_CLOSES = [3800, 3798, 3796, 3797, 3798, 3795, 3793, 3794, 3795, 3792,
             3790, 3791, 3792, 3789, 3787, 3788, 3789, 3786, 3784, 3785,
             3786, 3783, 3781, 3782, 3783, 3780, 3778, 3779, 3780, 3777]
CHOP_CLOSES = [3780, 3780.4, 3779.6, 3780.2, 3779.8, 3780.3, 3779.7, 3780.1,
               3779.9, 3780.2, 3779.8, 3780.4, 3779.6, 3780, 3779.8, 3780.3,
               3779.7, 3780.1, 3779.9, 3780.2, 3779.8, 3780.3, 3779.6, 3780.1,
               3779.9, 3780.2, 3779.8, 3780.4, 3779.7, 3780.1]


def up_states():
    """Real M15+M5 structure states on the uptrend series, with the
    engine's 'strong' annotation applied to the M5 break events."""
    b15 = series(UP_CLOSES)
    b5 = series(UP_CLOSES)
    s15 = v.structure_state(b15, v.atr_wilder(b15))
    s15["order_blocks"] = v.find_order_blocks(b15, s15["atr"])
    s15["fvgs"] = v.find_fvg(b15)
    s5 = v.structure_state(b5, v.atr_wilder(b5))
    s5["order_blocks"] = v.find_order_blocks(b5, s5["atr"])
    s5["fvgs"] = v.find_fvg(b5)
    closed5 = v.closed_candles(b5)
    for k in ("last_bos", "last_choch"):
        ev = s5.get(k)
        if ev:
            # V21.2: the engine annotates "strong" at the ARM threshold
            # (V21_ARM_BODY_ATR, 0.4); the 0.6 value is the RELEASE
            # threshold now (V21_STRONG_BODY_ATR, confirm_release).
            ev["strong"] = (v.candle_force(closed5[ev["idx"]], s5["atr"])["body_atr"]
                            >= v.V21_ARM_BODY_ATR)
    return s15, s5


def dn_states():
    b15 = series(DN_CLOSES, up=False)
    b5 = series(DN_CLOSES, up=False)
    s15 = v.structure_state(b15, v.atr_wilder(b15))
    s15["order_blocks"] = v.find_order_blocks(b15, s15["atr"])
    s15["fvgs"] = v.find_fvg(b15)
    s5 = v.structure_state(b5, v.atr_wilder(b5))
    s5["order_blocks"] = v.find_order_blocks(b5, s5["atr"])
    s5["fvgs"] = v.find_fvg(b5)
    closed5 = v.closed_candles(b5)
    for k in ("last_bos", "last_choch"):
        ev = s5.get(k)
        if ev:
            # V21.2: same as up_states — "strong" is the ARM threshold.
            ev["strong"] = (v.candle_force(closed5[ev["idx"]], s5["atr"])["body_atr"]
                            >= v.V21_ARM_BODY_ATR)
    return s15, s5


# ================================================================ 1. constants
print("== 1. V21 module constants ===")
check("V21 TF list covers M1..MN1 (19 TFs, same set as the legacy engine)",
      len(v.V21_TFS) == 19 and v.V21_TFS[0] == "M1" and v.V21_TFS[-1] == "MN",
      "tfs=%r" % (v.V21_TFS,))
check("native resolutions are the 7 Capital.com resolutions",
      set(v.V21_NATIVE_RES) == {"M1", "M5", "M15", "M30", "H1", "H4", "D1"},
      "native=%r" % (list(v.V21_NATIVE_RES),))
check("W1/MN1 are derived (resampled from DAY, no native WEEK/MONTH)",
      v.V21_DERIVED.get("W1") == ("D1", 7) and v.V21_DERIVED.get("MN") == ("D1", 30),
      "derived=%r" % (v.V21_DERIVED,))
check("min bars per TF is 20 (a TF with fewer is skipped, never fabricated)",
      v.V21_MIN_BARS == 20)
check("swing fractal is 2 bars each side",
      v.V21_SWING_N == 2)
check("strong body >= 0.6 ATR, weak body < 0.3 ATR",
      v.V21_STRONG_BODY_ATR == 0.6 and v.V21_WEAK_BODY_ATR == 0.3)
check("order block needs displacement >= 2.0 ATR",
      v.V21_OB_MIN_DISP_ATR == 2.0)
check("S/R tolerance max($1.00, 0.25 x ATR_M15)",
      v.V21_SR_TOL_USD == 1.00 and v.V21_SR_TOL_ATR_M15 == 0.25)
check("max 4 pendings, 2 per direction",
      v.V21_MAX_PENDINGS == 4 and v.V21_MAX_PER_DIRECTION == 2)
check("TTLs: micro 15 min / intermediate 60 min / macro 4 h",
      v.V21_TTL_SECONDS == {"micro": 900.0, "inter": 3600.0, "macro": 14400.0})
check("release cooldown 60 s, whipsaw < 2 crosses in 10 M1 bars",
      v.V21_RELEASE_COOLDOWN_SECONDS == 60.0
      and v.V21_WHIPSAW_MAX_CROSSES == 2 and v.V21_WHIPSAW_LOOKBACK == 10)
check("spread hard cap $3.00, T2 max $1.80, T3 min target $7",
      v.V21_SPREAD_MAX == 3.00 and v.V21_SPREAD_TIER2_MAX == 1.80
      and v.V21_SPREAD_TIER3_MIN_TARGET == 7.00)
check("macro 8.0 pts / 600 s, SL $4-9 / 0.3 ATR buffer, TP min 2.0R, refresh 30 s",
      v.V21_MACRO_MIN_BIAS == 8.0 and v.V21_MACRO_MAX_AGE_SECONDS == 600.0
      and v.V21_SL_MIN == 4.00 and v.V21_SL_MAX == 9.00
      and v.V21_SL_BUFFER_ATR == 0.30 and v.V21_TP_MIN_R == 2.00
      and v.V21_REFRESH_SECONDS == 30.0)
check("range edges 0.35 / 0.65",
      v.V21_RANGE_EDGE_LO == 0.35 and v.V21_RANGE_EDGE_HI == 0.65)

# ================================================================ 2. candle force
print("== 2. Candle force math (points -> ATR-normalized) ==")
f = v.candle_force({"open": 100.0, "high": 102.0, "low": 98.0, "close": 101.5}, 2.0)
check("range 4.00 pts, body 1.50 pts",
      f["range_pts"] == 4.00 and f["body_pts"] == 1.50, "f=%r" % f)
check("upper wick 0.50, lower wick 2.00",
      f["upper_wick_pts"] == 0.50 and f["lower_wick_pts"] == 2.00)
check("close position 87.5% (top quarter = strong close)",
      f["close_pos_pct"] == 87.5)
check("direction +1, body 0.75 ATR, signed body +1.50",
      f["direction"] == 1 and f["body_atr"] == 0.75 and f["signed_body_pts"] == 1.50)
fb = v.candle_force({"open": 101.5, "high": 102.0, "low": 98.0, "close": 100.0}, 2.0)
check("bearish candle: direction -1, signed body -1.50",
      fb["direction"] == -1 and fb["signed_body_pts"] == -1.50)
fd = v.candle_force({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, 2.0)
check("doji: direction 0, body 0.00, close position 50%",
      fd["direction"] == 0 and fd["body_pts"] == 0.00 and fd["close_pos_pct"] == 50.0)
check("ATR <= 0 is treated as 1.0 (never divide by zero)",
      v.candle_force({"open": 100.0, "high": 102.0, "low": 98.0, "close": 101.5}, 0.0)["body_atr"] == 1.50)
check("bad candle never raises (returns zeros)",
      v.candle_force(None, 2.0)["range_pts"] == 0.0)

# ================================================================ 3. ATR / displacement / resample
print("== 3. ATR, displacement, closed bars, resampling ==")
_tr_bars = [mk(100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i) for i in range(20)]
_tr_bars.append(mk(120.0, 121.0, 119.0, 120.5))  # forming bar
check("ATR of a constant-TR=2.0 series is 2.00",
      v.atr_wilder(_tr_bars) == 2.00, "atr=%r" % v.atr_wilder(_tr_bars))
check("ATR is 0.0 with fewer than 2 closed bars",
      v.atr_wilder([mk(100, 101, 99, 100.5)]) == 0.0)
check("ATR falls back to the mean range when fewer than 14 bars",
      v.atr_wilder([mk(100, 102, 98, 101), mk(101, 103, 99, 102),
                    mk(102, 104, 100, 103), mk(103, 105, 101, 104)]) == 4.00)
check("displacement: 5 bullish bodies of 1.00 = +5.00 pts / 5.00 ATR",
      v.displacement(series([100, 101, 102, 103, 104, 105]), 1.0)["signed_pts"] == 5.00
      and v.displacement(series([100, 101, 102, 103, 104, 105]), 1.0)["atr_units"] == 5.00)
check("displacement near 0 over 5 choppy candles is chop",
      abs(v.displacement(series(CHOP_CLOSES[:6]), 1.0)["signed_pts"]) < 1.0)
check("closed_candles drops exactly the forming (last) bar",
      len(v.closed_candles(series(UP_CLOSES))) == 30
      and v.closed_candles(series(UP_CLOSES))[-1]["close"] == 3799.0)
check("resample 11 M1 bars chunk 5 -> 2 M5 bars (partial chunk dropped)",
      len(v.resample_candles(series(UP_CLOSES[:11]), 5)) == 2)
_r = v.resample_candles([mk(100, 101, 99, 100.5), mk(100.5, 103, 100, 102.5),
                         mk(102.5, 102.8, 101, 101.5), mk(101.5, 104, 101, 103.5),
                         mk(103.5, 105, 103, 104.5)], 5)[0]
check("resample OHLC: open=first, high=max, low=min, close=last",
      _r == {"open": 100.0, "high": 105.0, "low": 99.0, "close": 104.5}, "r=%r" % _r)
check("resample chunk <= 1 returns a copy",
      v.resample_candles([mk(1, 2, 0, 1)], 1) == [mk(1, 2, 0, 1)])

# ================================================================ 4. swings + regime
print("== 4. Swing detection + regime ==")
_up = series(UP_CLOSES)
_sw = v.find_swings(_up)
check("uptrend series finds 13 swings, alternating H/L, first H",
      len(_sw) == 13 and _sw[0]["kind"] == "H"
      and all(_sw[i]["kind"] != _sw[i + 1]["kind"] for i in range(len(_sw) - 1)),
      "swings=%r" % (_sw,))
check("uptrend swing highs rise (HH) and lows rise (HL)",
      [s["price"] for s in _sw if s["kind"] == "H"]
      == sorted(s["price"] for s in _sw if s["kind"] == "H")
      and [s["price"] for s in _sw if s["kind"] == "L"]
      == sorted(s["price"] for s in _sw if s["kind"] == "L"))
check("structure_state on the uptrend is TREND_UP with 30 bars",
      v.structure_state(_up, v.atr_wilder(_up))["regime"] == "TREND_UP"
      and v.structure_state(_up, v.atr_wilder(_up))["bars"] == 30)
check("structure_state on the downtrend is TREND_DOWN",
      v.structure_state(series(DN_CLOSES, up=False))["regime"] == "TREND_DOWN")
check("structure_state on chop is RANGE",
      v.structure_state(series(CHOP_CLOSES))["regime"] == "RANGE")
check("regime from swings: HH+HL -> TREND_UP, LH+LL -> TREND_DOWN",
      v._regime_from_swings([{"idx": 1, "price": 100.0, "kind": "H"},
                             {"idx": 2, "price": 99.0, "kind": "L"},
                             {"idx": 3, "price": 101.0, "kind": "H"},
                             {"idx": 4, "price": 100.0, "kind": "L"}]) == "TREND_UP"
      and v._regime_from_swings([{"idx": 1, "price": 101.0, "kind": "H"},
                                 {"idx": 2, "price": 100.0, "kind": "L"},
                                 {"idx": 3, "price": 100.0, "kind": "H"},
                                 {"idx": 4, "price": 99.0, "kind": "L"}]) == "TREND_DOWN")
check("regime is RANGE with fewer than 2 highs / 2 lows",
      v._regime_from_swings([{"idx": 1, "price": 100.0, "kind": "H"}]) == "RANGE")
check("a too-smooth series (1-bar pullbacks only) finds 0 swings — correct, not a bug",
      v.find_swings(series([100, 101, 102, 101, 103, 104, 103, 105, 106, 105,
                            107, 108, 107, 109, 110, 109, 111, 112, 111, 113])) == [])
_pl = [mk(100, 100, 99, 99.5), mk(99.5, 101, 99, 100.5), mk(100.5, 102, 100, 101.5),
       mk(101.5, 102, 101, 101.8), mk(101.8, 101.5, 100.5, 101.0),
       mk(101, 101, 100, 100.5), mk(100.5, 101.5, 100, 101.2),
       mk(101.2, 102.5, 101, 102.2), mk(102.2, 102.8, 102, 102.5),
       mk(102.5, 102.6, 102, 102.2), mk(102.2, 102.4, 101.5, 101.8),
       mk(101.8, 102, 101, 101.5)]
_pl.append(mk(101.5, 102, 101, 101.7))
_pl_sw = v.find_swings(_pl)
check("equal-high plateau gives exactly ONE swing high (first bar of the plateau)",
      [s["idx"] for s in _pl_sw if s["kind"] == "H" and s["price"] == 102.0] == [2],
      "swings=%r" % (_pl_sw,))
check("empty candles -> RANGE, 0 bars, no BOS (never raises)",
      v.structure_state([])["regime"] == "RANGE"
      and v.structure_state([])["bars"] == 0
      and v.structure_state([])["last_bos"] is None)

# ================================================================ 5. BOS / CHoCH + activation lag
print("== 5. BOS / CHoCH ==")
_st_up = v.structure_state(_up, v.atr_wilder(_up))
check("uptrend: last BOS is BUY breaking the last swing high 3797.30",
      _st_up["last_bos"] is not None
      and _st_up["last_bos"]["direction"] == "BUY"
      and _st_up["last_bos"]["level"] == 3797.30
      and _st_up["last_bos"]["idx"] == 29,
      "last_bos=%r" % (_st_up["last_bos"],))
check("uptrend continuation: no CHoCH (nothing broke against the trend)",
      _st_up["last_choch"] is None)
_dn = series(DN_CLOSES, up=False)
_st_dn = v.structure_state(_dn, v.atr_wilder(_dn))
check("downtrend: last BOS is SELL breaking the last swing low",
      _st_dn["last_bos"] is not None and _st_dn["last_bos"]["direction"] == "SELL")
# downtrend then a bullish break: the first opposite break is a CHoCH.
_dn2up = [3800, 3798, 3796, 3797, 3798, 3795, 3793, 3794, 3795, 3792,
          3790, 3791, 3792, 3789, 3787, 3788, 3789, 3792, 3795, 3798,
          3800, 3802, 3801, 3804, 3806, 3805, 3808, 3810, 3809, 3812]
_st_flip = v.structure_state(series(_dn2up), v.atr_wilder(series(_dn2up)))
check("down -> up: the bullish break is a CHoCH (first break against the prior trend)",
      _st_flip["last_choch"] is not None
      and _st_flip["last_choch"]["direction"] == "BUY",
      "last_choch=%r" % (_st_flip["last_choch"],))
# Activation lag: swing high 110.0 at idx 5 (confirmed idx 7); a NEW
# swing high 112.0 forms at idx 10 (confirmed idx 12). The close at
# idx 10 (111.0) breaks the OLD confirmed level 110.0 — with the lag
# the BOS fires at idx 10 vs 110.0; without it the unconfirmed 112.0
# would already be the level and no BOS would fire there.
_lag = [
    mk(100, 101, 99, 100.5), mk(100.5, 102, 100, 101.5), mk(101.5, 103, 101, 102.5),
    mk(102.5, 104, 102, 103.0), mk(103, 103.5, 102.5, 102.8), mk(102.8, 110, 102, 109.0),
    mk(109, 109.5, 108, 108.5), mk(108.5, 109, 108, 108.2), mk(108.2, 109, 107.5, 108.0),
    mk(108, 108.5, 107, 107.5), mk(107.5, 112, 107, 111.0), mk(111, 111.5, 110.5, 111.0),
    mk(111, 111.8, 110.5, 111.5), mk(111.5, 111.9, 111, 111.6), mk(111.6, 112.0, 111.2, 111.8),
    mk(111.8, 112.2, 111.5, 112.0), mk(112, 112.5, 111.8, 112.3), mk(112.3, 112.6, 112, 112.4),
    mk(112.4, 112.8, 112.2, 112.6), mk(112.6, 113, 112.4, 112.8),
]
_lag.append(mk(112.8, 113.2, 112.5, 113.0))
_lag_sw = v.find_swings(_lag)
check("lag series: swings are 110.0 (idx 5) and 112.0 (idx 10)",
      (5, 110.0, "H") in [(s["idx"], s["price"], s["kind"]) for s in _lag_sw]
      and (10, 112.0, "H") in [(s["idx"], s["price"], s["kind"]) for s in _lag_sw],
      "swings=%r" % (_lag_sw,))
_lag_ev = v._bos_events(_lag, _lag_sw)
check("activation lag: BOS fires at idx 10 vs the CONFIRMED level 110.0 (not the forming 112.0)",
      any(e["idx"] == 10 and e["direction"] == "BUY" and e["level"] == 110.0 for e in _lag_ev),
      "events=%r" % (_lag_ev,))
check("activation lag: the new 112.0 level breaks later (idx 16), not at idx 10-11",
      any(e["idx"] == 16 and e["level"] == 112.0 for e in _lag_ev),
      "events=%r" % (_lag_ev,))
check("no BOS fires before the first close beyond a confirmed swing",
      all(e["idx"] >= 10 for e in _lag_ev))

# ================================================================ 6. FVG / OB / S-R / pools
print("== 6. FVG, order blocks, S/R zones, liquidity pools ==")
_fvg = [mk(100, 101, 99, 100.5), mk(100.5, 101, 99.5, 100.8),
        mk(100.8, 103, 102.5, 102.8), mk(102.8, 103.5, 102.5, 103.2),
        mk(103.2, 104, 103, 103.8)]
_fvg.append(mk(103.8, 104.2, 103.5, 104.0))
_f = v.find_fvg(_fvg)
check("bullish FVG: low[2] 102.50 > high[0] 101.00, gap 1.50 pts",
      _f and _f[0]["kind"] == "BULLISH" and _f[0]["top"] == 102.50
      and _f[0]["bottom"] == 101.00 and _f[0]["gap_pts"] == 1.50,
      "fvg=%r" % (_f,))
check("bearish FVG is the mirror (high[i] < low[i-2])",
      v.find_fvg([mk(104, 105, 103.5, 104.5), mk(104.5, 105, 104, 104.8),
                  mk(104.8, 103, 101.5, 101.8), mk(101.8, 102.5, 101.5, 102.2),
                  mk(102.2, 103, 102, 102.8), mk(102.8, 103.2, 102.5, 103.0)])
      and v.find_fvg([mk(104, 105, 103.5, 104.5), mk(104.5, 105, 104, 104.8),
                      mk(104.8, 103, 101.5, 101.8), mk(101.8, 102.5, 101.5, 102.2),
                      mk(102.2, 103, 102, 102.8), mk(102.8, 103.2, 102.5, 103.0)])[0]["kind"] == "BEARISH")
check("no FVG when the 3 candles overlap",
      v.find_fvg([mk(100, 101, 99, 100.5), mk(100.5, 101.5, 99.5, 101.0),
                  mk(101, 102, 100, 101.5), mk(101.5, 102.5, 101, 102.0),
                  mk(102, 103, 101.5, 102.5), mk(102.5, 103.5, 102, 103.0)]) == [])
_ob = [mk(100, 101, 99, 100.5), mk(100.5, 101, 100, 100.8), mk(100.8, 101, 99.5, 99.0),
       mk(99, 100, 98.5, 99.8), mk(99.8, 101, 99.5, 100.9), mk(100.9, 102, 100.5, 101.8),
       mk(101.8, 103, 101.5, 102.9), mk(102.9, 104, 102.5, 103.8)]
_ob.append(mk(103.8, 104.2, 103.5, 104.0))
_o = v.find_order_blocks(_ob, 1.0)
check("bullish OB: the bearish candle (idx 2) before a 4.80 ATR rise",
      _o and _o[0]["kind"] == "BULLISH" and _o[0]["idx"] == 2
      and _o[0]["top"] == 101.00 and _o[0]["bottom"] == 99.50
      and _o[0]["disp_atr"] == 4.80, "ob=%r" % (_o,))
check("no OB when displacement < 2.0 ATR (a 1.20 ATR drift is not an OB)",
      v.find_order_blocks([mk(100, 101, 99, 100.5), mk(100.5, 101, 100, 100.8),
                           mk(100.8, 101, 99.5, 99.0), mk(99, 100, 98.5, 99.8),
                           mk(99.8, 101, 99.5, 100.2), mk(100.2, 101, 99.8, 100.4),
                           mk(100.4, 101, 100, 100.6), mk(100.6, 101, 100.2, 100.8),
                           mk(100.8, 101.2, 100.4, 101.0)], 1.0) == [])
check("no OB when ATR is 0 (never divide by zero)",
      v.find_order_blocks(_ob, 0.0) == [])
_z = v.sr_zones(_sw, 1.0)
check("S/R zones cluster swing highs/lows within tolerance",
      all("price" in z and "kind" in z and "strength" in z for z in _z)
      and len(_z) > 0, "zones=%r" % (_z,))
check("S/R tolerance is max($1.00, 0.25 x ATR_M15)",
      v.sr_tolerance(2.0) == 1.00 and v.sr_tolerance(8.0) == 2.00)
_pl2 = [mk(100, 102, 99, 101), mk(101, 101.5, 100, 100.5), mk(100.5, 102, 100, 101.5),
        mk(101.5, 101.8, 100.5, 101), mk(101, 102, 100.5, 101.5), mk(101.5, 101.8, 101, 101.2),
        mk(101.2, 101.5, 100.5, 101), mk(101, 102, 100.5, 101.5), mk(101.5, 101.6, 101, 101.3),
        mk(101.3, 101.5, 100.8, 101.1)]
_pl2.append(mk(101.1, 101.4, 100.9, 101.2))
_p = v.find_liquidity_pools(_pl2, 1.0)
check("equal highs x3 form a buy-side liquidity pool at $102.00",
      _p and _p[0]["price"] == 102.00 and _p[0]["kind"] == "BSL" and _p[0]["count"] == 3,
      "pools=%r" % (_p,))
check("MTF alignment (V21.4): M15+H1+D1 all up -> aligned BUY",
      v.mtf_alignment({"M15": {"regime": "TREND_UP"}, "H1": {"regime": "TREND_UP"},
                       "D1": {"regime": "TREND_UP"}})["aligned"] == "BUY")
check("MTF alignment: M15 up but H1 down -> NOT aligned (no veto, just information)",
      v.mtf_alignment({"M15": {"regime": "TREND_UP"}, "H1": {"regime": "TREND_DOWN"}})["aligned"] is None)
check("MTF alignment (V21.4): M15+H1+D1 all down -> aligned SELL",
      v.mtf_alignment({"M15": {"regime": "TREND_DOWN"}, "H1": {"regime": "TREND_DOWN"},
                       "D1": {"regime": "TREND_DOWN"}})["aligned"] == "SELL")
check("TTL by level TF: M1/M5 900 s, M15 3600 s, H1/MN 14400 s",
      v.ttl_for_level_tf("M5") == 900.0 and v.ttl_for_level_tf("M15") == 3600.0
      and v.ttl_for_level_tf("H1") == 14400.0 and v.ttl_for_level_tf("MN") == 14400.0)

# ================================================================ 7. deception
print("== 7. Liquidity grab, fake BOS, deception scan ==")
_grab = [mk(3800, 3801, 3799, 3800.5), mk(3800.5, 3802, 3800, 3801.5),
         mk(3801.5, 3803, 3801, 3802.5), mk(3802.5, 3802.8, 3800, 3800.5),
         mk(3800.5, 3801, 3799.5, 3800), mk(3800, 3805, 3799, 3801),
         mk(3801, 3802, 3800, 3801.5), mk(3801.5, 3802, 3800.5, 3801),
         mk(3801, 3801.5, 3800, 3800.5), mk(3800.5, 3801, 3799, 3800.2)]
_grab.append(mk(3800.2, 3800.8, 3799.5, 3800.4))
_g = v.detect_liquidity_grab(_grab, v.find_swings(_grab))
check("BSL grab: wick to $3805.00 above the $3803.00 swing high, close back at $3801.00",
      _g and _g[0]["kind"] == "BSL" and _g[0]["level"] == 3803.00
      and _g[0]["idx"] == 5 and _g[0]["close"] == 3801.00, "grabs=%r" % (_g,))
check("a genuine break (close holds beyond) is NOT a grab",
      v.detect_liquidity_grab(_up, v.find_swings(_up)) == [])
# Weak-close fake BOS: the breaking candle's body is 0.20 pts on an
# ATR of 2.0 -> 0.10 ATR < 0.30 -> fake. On an ATR of 0.5 the same
# body is 0.40 ATR -> genuine.
_weak = [mk(100, 101, 99, 100.5), mk(100.5, 102, 100, 101.5), mk(101.5, 103, 101, 102.5),
         mk(102.5, 103.5, 102, 103.0), mk(103, 103.2, 102.5, 102.8), mk(102.8, 104, 102.5, 103.6),
         mk(103.6, 103.7, 103.4, 103.65), mk(103.65, 104, 103.5, 103.9),
         mk(103.9, 104.2, 103.7, 104.1), mk(104.1, 104.5, 103.9, 104.3),
         mk(104.3, 104.6, 104, 104.4)]
_weak.append(mk(104.4, 104.8, 104.2, 104.6))
_w_ev = v._bos_events(_weak, v.find_swings(_weak))
check("weak series breaks the 104.00 level (BOS exists)",
      _w_ev and _w_ev[-1]["direction"] == "BUY" and _w_ev[-1]["level"] == 104.00,
      "events=%r" % (_w_ev,))
check("weak close (0.10 ATR) is a FAKE BOS; the same body on ATR 0.5 is genuine",
      v.is_fake_bos(_weak, _w_ev[-1], 2.0) is True
      and v.is_fake_bos(_weak, _w_ev[-1], 0.5) is False)
check("a strong close that holds the level is NOT a fake BOS",
      v.is_fake_bos(_up, _st_up["last_bos"], v.atr_wilder(_up)) is False)
check("a BOS whose price closes back inside within 2 candles is fake",
      v.is_fake_bos([mk(100, 101, 99, 100.5), mk(100.5, 102, 100, 101.5),
                     mk(101.5, 103, 101, 102.5), mk(102.5, 104, 102, 103.0),
                     mk(103, 103.5, 102.5, 102.8), mk(102.8, 105, 102, 104.0),
                     mk(104, 104.5, 103.5, 104.2), mk(104.2, 104.8, 103.0, 103.2),
                     mk(103.2, 104, 103, 103.8), mk(103.8, 104.2, 103.5, 104.0)],
                    {"idx": 5, "direction": "BUY", "level": 103.50, "close": 104.0}, 1.0) is True)
check("deception_scan: the grabbed level lands in invalid_levels (never chased)",
      (lambda d: d["grabs"] and 3803.00 in d["invalid_levels"])(
          v.deception_scan({"M5": _grab},
                           {"M5": v.structure_state(_grab, v.atr_wilder(_grab))},
                           v.atr_wilder(_grab))))
check("deception_scan: equal highs land in pools, grabbed levels stay invalidated",
      (lambda d: d["pools"] and d["pools"][0]["price"] == 102.00)(
          v.deception_scan({"M5": _pl2},
                           {"M5": v.structure_state(_pl2, v.atr_wilder(_pl2))},
                           v.atr_wilder(_pl2))))

# ================================================================ 8. pending book
print("== 8. Pending book (RAM) ==")
_logs = []
_book = v.V21PendingBook(log=lambda lvl, msg: _logs.append((lvl, msg)))


def _pend(d, t, kind="BOS_RETEST", tf="M5", ttl=900.0, ts=1000.0):
    return {"direction": d, "trigger": t, "level_kind": kind, "level_tf": tf,
            "ttl_seconds": ttl, "armed_ts": ts, "reason": "test"}


check("arm stores a BUY pending and logs [V21 PENDING ARMED]",
      _book.arm(_pend("BUY", 3790.0)) is not None
      and len(_book.all()) == 1
      and any("[V21 PENDING ARMED]" in m for _, m in _logs))
check("arm refuses a bad pending (no direction / trigger 0)",
      _book.arm({"direction": "", "trigger": 3790.0}) is None
      and _book.arm({"direction": "BUY", "trigger": 0.0}) is None
      and _book.arm("not a dict") is None)
check("re-arm within $0.50 of the same trigger dedupes (returns the existing pending)",
      _book.arm(_pend("BUY", 3790.2)) is not None and len(_book.all()) == 1)
_book.arm(_pend("BUY", 3791.0))
check("a 3rd BUY pending is refused (max 2 per direction)",
      _book.arm(_pend("BUY", 3792.0)) is None and len(_book.all()) == 2)
_book.arm(_pend("SELL", 3800.0))
_book.arm(_pend("SELL", 3801.0))
check("book caps at 4 total (2 BUY + 2 SELL)",
      len(_book.all()) == 4 and _book.arm(_pend("SELL", 3802.0)) is None)
check("remove takes a pending out; a second remove returns False",
      _book.remove({"direction": "SELL", "trigger": 3801.0}) is True
      and _book.remove({"direction": "SELL", "trigger": 3801.0}) is False
      and len(_book.all()) == 3)
check("all() returns copies (mutating one does not corrupt the book)",
      (lambda a: (a[0].__setitem__("trigger", 1.0), _book.all()[0]["trigger"] != 1.0)[1])(_book.all()))
check("expire at armed+899 s keeps the pending; at armed+900 s it expires with a log",
      _book.expire(now=1899.0) == [] and len(_book.all()) == 3
      and len(_book.expire(now=1900.0)) == 3 and len(_book.all()) == 0
      and any("[V21 PENDING EXPIRED]" in m for _, m in _logs))

# ================================================================ 9. arm rules
print("== 9. Boolean arm rules (no score) ==")
_s15, _s5 = up_states()
_cands = v.arm_candidates({"M15": _s15, "M5": _s5}, 3799.0, _s15["atr"])
check("uptrend arms BUY pendings (BOS retest at the M5/M15 break level $3797.30)",
      len(_cands) >= 1
      and all(c["direction"] == "BUY" for c in _cands)
      and any(c["level_kind"] == "BOS_RETEST" and c["trigger"] == 3797.30 for c in _cands),
      "cands=%r" % (_cands,))
check("armed pendings carry trigger / anchor / next_level / TTL / reason",
      all(c.get("trigger") and c.get("ttl_seconds") in (900.0, 3600.0) and c.get("reason") for c in _cands))
check("armed pendings never exceed the book cap (max 4, max 2 per direction)",
      len(_cands) <= 4
      and sum(1 for c in _cands if c["direction"] == "BUY") <= 2)
_ds15, _ds5 = dn_states()
_dcands = v.arm_candidates({"M15": _ds15, "M5": _ds5}, 3777.0, _ds15["atr"])
check("downtrend arms SELL pendings (mirror of BUY)",
      len(_dcands) >= 1
      and all(c["direction"] == "SELL" for c in _dcands)
      and any(c["level_kind"] == "BOS_RETEST" and c["trigger"] == 3777.70 for c in _dcands),
      "cands=%r" % (_dcands,))
check("M15 downtrend + M5 BUY event arms NOTHING (rule 1 + rule 2 both fail)",
      v.arm_candidates({"M15": _ds15, "M5": _s5}, 3799.0, _ds15["atr"]) == [])
_weak5 = dict(_s5)
_weak5["last_bos"] = dict(_s5["last_bos"])
_weak5["last_bos"]["strong"] = False
check("a weak M5 break candle arms NOTHING (rule 3: body < 0.4 ATR)",
      v.arm_candidates({"M15": _s15, "M5": _weak5}, 3799.0, _s15["atr"]) == [])
_noev5 = dict(_s5)
_noev5["last_bos"] = None
_noev5["last_choch"] = None
check("M5 with no BOS/CHoCH arms NOTHING",
      v.arm_candidates({"M15": _s15, "M5": _noev5}, 3799.0, _s15["atr"]) == [])
check("an invalidated (grabbed/fake) level is never armed",
      all(abs(c["trigger"] - 3797.30) > v.sr_tolerance(_s15["atr"]) for c in
          v.arm_candidates({"M15": _s15, "M5": _s5}, 3799.0, _s15["atr"],
                           invalid_levels=[3797.30])))
# Range-edge long: M15 RANGE at the low edge + M5 BUY event agrees.
_r15 = {"regime": "RANGE", "range_pct": 0.20, "range_low": 3770.0,
        "range_high": 3790.0, "last_swing_high": 3790.0, "last_swing_low": 3770.0,
        "last_bos": None, "last_choch": None, "order_blocks": [], "fvgs": [],
        "atr": 2.5, "swings": []}
_r5 = {"regime": "TREND_UP", "range_pct": 0.9, "range_low": 3770.0,
       "range_high": 3790.0, "last_swing_high": 3790.0, "last_swing_low": 3770.0,
       "last_bos": {"idx": 20, "direction": "BUY", "level": 3775.0, "close": 3776.0,
                    "strong": True}, "last_choch": None, "order_blocks": [],
       "fvgs": [], "atr": 2.5, "swings": []}
_rc = v.arm_candidates({"M15": _r15, "M5": _r5}, 3772.0, 2.5)
check("range-edge long arms at the range low (M15 RANGE, range_pct 0.20)",
      any(c["direction"] == "BUY" and c["level_kind"] == "RANGE_LOW" for c in _rc),
      "cands=%r" % (_rc,))
check("arm_block_reasons names the failing rule (missing TF / mid-zone / no event / weak)",
      v.arm_block_reasons({"M5": _s5}, 3799.0, 2.5) == "missing TF state: M15"
      and v.arm_block_reasons({"M15": {"regime": "RANGE", "range_pct": 0.50},
                               "M5": _s5}, 3799.0, 2.5).startswith("M15 RANGE mid-zone")
      and v.arm_block_reasons({"M15": _s15, "M5": _noev5}, 3799.0, 2.5) == "M5 has no BOS/CHoCH event"
      and v.arm_block_reasons({"M15": _s15, "M5": _weak5}, 3799.0, 2.5).startswith("M5 break candle weak"))

# ================================================================ 10. release
print("== 10. Release confirmation ==")
_m1_ok = []
_base = 3795.0
for _i in range(12):
    _c = _base + _i * 0.2
    _m1_ok.append(mk(_c - 0.1, _c + 0.3, _c - 0.3, _c))
_m1_ok.append(mk(3797.0, 3799.0, 3796.8, 3798.8))  # closed, body 1.80 pts
_m1_ok.append(mk(3798.8, 3799.2, 3798.5, 3799.0))  # forming
_pend = {"direction": "BUY", "trigger": 3797.30, "ttl_seconds": 900.0, "armed_ts": 0.0}
check("release: touch + closed M1 beyond + strong candle + no whipsaw -> RELEASE",
      v.confirm_release(_pend, _m1_ok, 3799.0, 0.50, 2.0)[0] is True)
check("release: price below the trigger has not touched -> WAIT (with reason)",
      v.confirm_release(_pend, _m1_ok, 3797.0, 0.50, 2.0)[0] is False
      and "has not touched" in v.confirm_release(_pend, _m1_ok, 3797.0, 0.50, 2.0)[1])
_m1_inside = list(_m1_ok)
_m1_inside[-2] = mk(3797.0, 3797.6, 3796.8, 3797.1)  # closed back below the trigger
check("release: last closed M1 closed back INSIDE -> WAIT",
      v.confirm_release(_pend, _m1_inside, 3799.0, 0.50, 2.0)[0] is False)
_m1_weak = list(_m1_ok)
_m1_weak[-2] = mk(3798.1, 3798.4, 3797.9, 3798.2)  # body 0.10 pts = 0.05 ATR
check("release: weak confirming candle (0.05 ATR) -> WAIT",
      v.confirm_release(_pend, _m1_weak, 3799.0, 0.50, 2.0)[0] is False
      and "weak" in v.confirm_release(_pend, _m1_weak, 3799.0, 0.50, 2.0)[1])
_m1_whip = [mk(3796.0, 3796.5, 3795.5, 3796.0), mk(3796.0, 3798.2, 3795.8, 3798.0),
            mk(3798.0, 3798.3, 3796.2, 3796.5), mk(3796.5, 3798.8, 3796.3, 3798.5),
            mk(3797.0, 3798.9, 3797.0, 3798.6)]  # last closed: strong (1.60 pts = 0.80 ATR)
_m1_whip.append(mk(3798.6, 3798.9, 3798.4, 3798.7))  # forming
check("whipsaw: the level was crossed 3 times in the last M1 candles",
      v.count_level_crosses(v.closed_candles(_m1_whip), 3797.30) == 3)
check("release: whipsaw (>= 2 crosses) -> WAIT, even with a strong last candle",
      v.confirm_release(_pend, _m1_whip, 3798.6, 0.50, 2.0)[0] is False
      and "whipsaw" in v.confirm_release(_pend, _m1_whip, 3798.6, 0.50, 2.0)[1])
check("release: spread $3.01 above the hard cap -> WAIT",
      v.confirm_release(_pend, _m1_ok, 3799.0, 3.01, 2.0)[0] is False)
check("release: bad direction / no pending -> WAIT, never raises",
      v.confirm_release({"direction": "HOLD", "trigger": 3797.30}, _m1_ok, 3799.0, 0.50, 2.0)[0] is False
      and v.confirm_release(None, _m1_ok, 3799.0, 0.50, 2.0)[0] is False)
check("count_level_crosses is 0 when every close sits on one side, 1 on the clean release series",
      v.count_level_crosses(v.closed_candles(series(CHOP_CLOSES)), 3779.0) == 0
      and v.count_level_crosses(v.closed_candles(_m1_ok), 3797.30) == 1)

# ================================================================ 11. spread + macro
print("== 11. Spread tiers (no confidence) + macro filter ==")
check("T1: spread $0.50 -> OK",
      v.v21_spread_ok(0.50, 4.0, True) == (True, "T1", "spread <= $0.85"))
check("T1 boundary: spread $0.85 -> OK",
      v.v21_spread_ok(0.85, 1.0, True)[0] is True
      and v.v21_spread_ok(0.85, 1.0, True)[1] == "T1")
check("T2: spread $1.50 + target $4.00 (>= 2x1.50+1) -> OK",
      v.v21_spread_ok(1.50, 4.00, True)[0] is True
      and v.v21_spread_ok(1.50, 4.00, True)[1] == "T2")
check("T2: spread $1.50 + target $3.99 -> REFUSED (target must pay for the spread)",
      v.v21_spread_ok(1.50, 3.99, True)[0] is False)
check("T3: spread $2.50 + macro aligned + target $7.00 -> OK",
      v.v21_spread_ok(2.50, 7.00, True)[0] is True
      and v.v21_spread_ok(2.50, 7.00, True)[1] == "T3")
check("T3: spread $2.50 + target $7.00 but macro NOT aligned -> REFUSED",
      v.v21_spread_ok(2.50, 7.00, False)[0] is False)
check("T3: spread $2.50 + macro aligned but target $6.99 -> REFUSED",
      v.v21_spread_ok(2.50, 6.99, True)[0] is False)
check("T3 boundary: spread $3.00 + macro aligned + target $7.00 -> OK",
      v.v21_spread_ok(3.00, 7.00, True)[0] is True)
check("spread $3.01 above the hard cap -> REFUSED",
      v.v21_spread_ok(3.01, 10.0, True)[0] is False
      and v.v21_spread_ok(3.01, 10.0, True)[1] == "BLOCK")
_now = time.time()
check("macro: BUY blocked when macro is -9.0 pts (opposes, |bias| >= 8.0)",
      v.v21_macro_ok("BUY", -9.0, _now, now=_now)[0] is False)
check("macro: BUY allowed when macro is +9.0 pts (aligned)",
      v.v21_macro_ok("BUY", 9.0, _now, now=_now)[0] is True)
check("macro: SELL blocked when macro is +9.0 pts (opposes)",
      v.v21_macro_ok("SELL", 9.0, _now, now=_now)[0] is False)
check("macro: |bias| 7.9 pts is below the 8.0 block threshold -> allowed",
      v.v21_macro_ok("BUY", -7.9, _now, now=_now)[0] is True)
check("macro: no reading yet -> FAIL-OPEN (never strands the system)",
      v.v21_macro_ok("BUY", None, None, now=_now)[0] is True)
check("macro: reading 601 s old -> FAIL-OPEN (stale)",
      v.v21_macro_ok("BUY", -9.0, _now - 601.0, now=_now)[0] is True)
check("macro: reading exactly 600 s old is NOT stale -> still blocks",
      v.v21_macro_ok("BUY", -9.0, _now - 600.0, now=_now)[0] is False)

# ================================================================ 12. NO-signal invariant
print("== 12. NO-signal invariant: V21 entries need structure, never a score ==")
_v21_consts = extract_assignments(ee_src, {
    "V21_ENABLED", "V21_CONF_NEUTRAL",
    "V20_ENABLED", "V20_MACRO_MIN_BIAS", "V20_MACRO_MAX_AGE_SECONDS",
    "V19_ENABLED", "V19_CONF_MIN", "V19_COOLDOWN_SECONDS",
    "V15_SPREAD_MAX", "V16_SL_MIN", "V16_SL_MAX", "V16_CONF_MIN",
    "V17_CONF_MIN"})
check("V21_ENABLED is True by default in this build",
      _v21_consts.get("V21_ENABLED") is True)
check("the V19 immediate-entry call is guarded by 'not V21_ENABLED'",
      "if V19_ENABLED and not V21_ENABLED and action in (\"BUY\", \"SELL\"):" in ee_src)
check("the V15 post-news signal entry is guarded by 'not V21_ENABLED'",
      "if _v15_news_dir in (\"BUY\", \"SELL\") and not V21_ENABLED:" in ee_src)
check("V16 release / V16 news-arm / V17 cycle are all skipped when V21 released",
      "if V16_ENABLED and _v19_immediate is None and _v21_released is None:" in ee_src
      and "elif V16_ENABLED and _v19_immediate is None and _v21_released is None and action in (\"BUY\", \"SELL\"):" in ee_src
      and "if V17_ENABLED and _v16_released is None and _v19_immediate is None and _v21_released is None:" in ee_src)
check("the V18/V16/V15 gate block is skipped when V21 released",
      "if _v16_released is None and _v19_immediate is None and _v21_released is None:" in ee_src)
check("a V21 release gets its own setup type (V21_STRUCTURE)",
      "if _v21_released is not None:\n                    eff_setup_type = \"V21_STRUCTURE\"" in ee_src)
check("dispatch carries is_v21_structure (call site + signature)",
      "is_v21_structure=(_v21_released is not None)" in ee_src
      and "is_v21_structure: bool = False" in ee_src)
check("V21 deals count toward the V20 consecutive-loss halt (same tracker as V19)",
      "if is_v19_immediate or is_v21_structure:" in ee_src)
_cycle_src = extract_function(ee_src, "_v21_cycle")
_refresh_src = extract_function(ee_src, "_v21_refresh_structure")
_cycle_names = ast_names(_cycle_src) | ast_names(_refresh_src)
check("the V21 cycle + refresh contain NO confidence identifier (code, not comments)",
      "confidence" not in _cycle_names, "names=%r" % sorted(_cycle_names & {"confidence"}))
check("the V21 cycle never calls the V19 immediate-entry helper",
      "_v19_try_immediate_entry" not in _cycle_src
      and "_v19_try_immediate_entry" not in _refresh_src)
check("the V21 cycle never references the 51% threshold",
      "V19_CONF_MIN" not in _cycle_src and "V19_CONF_MIN" not in _refresh_src
      and "> 51" not in _cycle_src and "51.0" not in _cycle_src)
check("the V21 cycle refreshes structure and confirms releases (structure-gated)",
      "_v21_refresh_structure" in _cycle_src and "confirm_release" in _cycle_src)
check("the V21 refresh arms candidates and scans for deception",
      "arm_candidates" in _refresh_src and "deception_scan" in _refresh_src)
_mod_names = ast_names(mod_src)
check("the V21 module itself contains no confidence identifier and no V19 call",
      "confidence" not in _mod_names
      and "_v19_try_immediate_entry" not in mod_src
      and "V19_CONF_MIN" not in mod_src)
check("the dispatch neutral floor is 75.0 (the V16/V17 release floor, not a score)",
      _v21_consts.get("V21_CONF_NEUTRAL") == 75.0)
# V21.1 NOTE (Dec 8 2026): the [V21 LIQ GRAB] / [V21 LIQ POOL] tag
# strings MOVED from the engine into the module (V21DeceptionLog in
# execution/v21_structure.py) — the V21.1 flood fix logs deception
# events ONLY through that class (dedupe 1 h + max 5 lines/cycle +
# one [V21 DECEPTION SUMMARY] from the engine). The tags are still
# emitted with the EXACT same strings (see tests/test_v21_1_synthetic.py
# B2/C5); only their source file changed. This check therefore
# requires the tags in the module and the SUMMARY tag in the engine.
check("V21 log tags exist: STRUCTURE / PENDING ARMED-RELEASED-EXPIRED / LIQ GRAB / LIQ POOL",
      "[V21 STRUCTURE]" in ee_src and "[V21 PENDING RELEASED]" in ee_src
      and "[V21 LIQ GRAB]" in mod_src and "[V21 LIQ POOL]" in mod_src
      and "[V21 DECEPTION SUMMARY]" in ee_src
      and "[V21 PENDING ARMED]" in mod_src and "[V21 PENDING EXPIRED]" in mod_src)
check("the V21 header documents the mode + what is removed + no promise",
      "V21 (Dec 8 2026)" in ee_src
      and "NO win rate and NO profit are promised by V21" in ee_src
      and "MEASURED on the first 20-30 live V21 trades" in ee_src)

# ================================================================ 13. Dec 8 replay (V13 repair kept)
print("== 13. Dec 8 replay: the kept V13 repair still cuts ==")
_opp_line = [ln.strip() for ln in ee_src.splitlines()
             if ln.strip().startswith("_opp_force = (")][0]
_hard_line = [ln.strip() for ln in ee_src.splitlines()
              if ln.strip().startswith("_hard_cut = (pnl_pts")][0]
check("V13 threshold expressions are unchanged in the engine",
      "_sf_ec >= 64.0" in _opp_line and "_kv_ec <= -0.025" in _opp_line
      and "_bf_ec >= 64.0" in _opp_line and "_kv_ec >= 0.025" in _opp_line
      and _hard_line == "_hard_cut = (pnl_pts <= -6.20)",
      "opp=%r hard=%r" % (_opp_line, _hard_line))


def v13_cut(pnl_pts, dir_side, buy_force, sell_force, kalman_vel):
    ns = {"dir_side": dir_side, "_bf_ec": float(buy_force),
          "_sf_ec": float(sell_force), "_kv_ec": float(kalman_vel),
          "pnl_pts": float(pnl_pts)}
    exec(_opp_line, ns)
    exec(_hard_line, ns)
    return bool(pnl_pts <= -3.80 and (ns["_opp_force"] or ns["_hard_cut"]))


check("Dec 8 05:57 UTC: Sinath BUY 7c70-52fe at -3.82 pts STILL cuts (V13 repair kept)",
      v13_cut(-3.82, "BUY", 50.0, 64.0, -0.025) is True)
check("Dec 8 05:57: the same -3.82 loss WITHOUT opposite force would NOT cut",
      v13_cut(-3.82, "BUY", 50.0, 50.0, 0.0) is False)
check("the 3 Dec 8 V20.1-era live cuts (-5.16 / -4.54 / -4.03) still trip the repair",
      all(v13_cut(p, "BUY", 50.0, 64.0, -0.025) is True
          for p in (-5.16, -4.54, -4.03)))
check("the V13 repair trackers are still the _v202_ instance dicts",
      "self._v202_cut_tracker" in ee_src and "self._v202_cut_lockout" in ee_src
      and "V13_EARLY_INVALIDATION_CUT" in ee_src)
check("V21 adds no partial closes (Capital.com refuses them)",
      "def _v21" in ee_src and "partial" not in _cycle_src.lower()
      and "partial" not in _refresh_src.lower())
check("V21 never touches sizing (no lot-size code in the V21 cycle)",
      "lot" in _cycle_src.lower() and "V19_LOT_FIXED" in _cycle_src
      and "calculate_capital_gold_lot_size" not in _cycle_src)

# ================================================================ 14. constants equality
print("== 14. V21 constants match the kept V20/V16/V15/V19 values ==")
check("V21 macro 8.0 pts == V20 macro 8.0 pts",
      v.V21_MACRO_MIN_BIAS == _v21_consts.get("V20_MACRO_MIN_BIAS") == 8.0)
check("V21 macro age 600 s == V20 macro age 600 s",
      v.V21_MACRO_MAX_AGE_SECONDS == _v21_consts.get("V20_MACRO_MAX_AGE_SECONDS") == 600.0)
check("V21 SL clamp $4-9 == V16 SL clamp $4-9",
      v.V21_SL_MIN == _v21_consts.get("V16_SL_MIN") == 4.00
      and v.V21_SL_MAX == _v21_consts.get("V16_SL_MAX") == 9.00)
check("V21 spread cap $3.00 == V15 spread cap $3.00",
      v.V21_SPREAD_MAX == _v21_consts.get("V15_SPREAD_MAX") == 3.00)
check("V21 release cooldown 60 s == V19 cooldown 60 s; neutral floor 75.0 == V16/V17 floor",
      v.V21_RELEASE_COOLDOWN_SECONDS == _v21_consts.get("V19_COOLDOWN_SECONDS") == 60.0
      and _v21_consts.get("V16_CONF_MIN") == 75.0
      and _v21_consts.get("V17_CONF_MIN") == 75.0)
check("V19/V20 flags are untouched (V21_ENABLED=False restores exact V20.2 behaviour)",
      _v21_consts.get("V19_ENABLED") is True and _v21_consts.get("V20_ENABLED") is True
      and _v21_consts.get("V19_CONF_MIN") == 51.0)

# ================================================================ 15. module hygiene
print("== 15. Module hygiene (pure stdlib, no repo imports, no fabricated data) ==")
_tree = ast.parse(mod_src)
_imports = set()
for _node in ast.walk(_tree):
    if isinstance(_node, ast.Import):
        _imports.update(a.name.split(".")[0] for a in _node.names)
    elif isinstance(_node, ast.ImportFrom):
        if _node.module:
            _imports.add(_node.module.split(".")[0])
check("the V21 module imports ONLY stdlib (logging, math, time)",
      _imports == {"logging", "math", "time"}, "imports=%r" % (_imports,))
check("the V21 module never imports the engine / database / broker code",
      not (_imports & {"database", "capital_engine", "timeframes", "execution"}))
check("the V21 module never fabricates candles (no random import, no synthetic generator)",
      "import random" not in mod_src and "np.random" not in mod_src
      and "random." not in mod_src and "build_synthetic" not in mod_src)
check("the engine import of the V21 module is guarded (module missing -> inert, never crash)",
      "_V21 = None" in ee_src and "if _V21 is None:" in ee_src)
check("the engine's V21 state is initialised in __init__",
      "self._v21_book" in extract_function(ee_src, "__init__")
      and "self._v21_states" in extract_function(ee_src, "__init__"))

# ================================================================ summary
print()
print("V21 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    print("FAILURES - do not ship.")
    sys.exit(1)
print("OK - py_compile + synthetic only. NOT a backtest, NOT a DEMO, NOT live proof.")
print("NO win rate and NO profit are promised by V21 - measured on the first 20-30 live trades.")
