"""Quant Gold V21.2 synthetic tests (NOT a live/backtest).

V21.2 "Super Smart" (Dec 9 2026) is the ARM FIX + A/B TIERING release
on top of V21.1 (live, commit 855a18b). Live Dec 8-9, V21.1 armed ZERO
pendings in ~18.5 h (817 [V21 NO ARM] lines over Dec 8 09:38 ->
Dec 9 ~04:11 UTC):

  408 (50%)  "no level within tolerance of the M5 event"
  339 (41%)  "M5 break candle weak (body < 0.6 ATR)"
   70 (9%)   "M15 RANGE mid-zone (range_pct 0.36-0.49, no edge)"

V21.2 fixes the two big blockers and adds setup tiering:

  Fix (1) — Rule 2 keys off the M5 event OF THE CANDIDATE'S
      DIRECTION (most recent BOS/CHoCH in that direction), not one
      global last event. V21 armed nothing whenever the single last
      event ran counter to the M15 regime — even with a valid
      same-direction event present. That direction conflict, not a
      missing level, was the main blocker (the old log label hid it).
  Fix (2) — the level/event match tolerance is the ARM tolerance
      (max($2.00, 0.50 x ATR_M15)), double the V21 S/R tolerance
      (max($1.00, 0.25 x ATR_M15)), which sr_tolerance() keeps.
  Fix (3) — the ARM displacement threshold is 0.4 ATR (was 0.6).
      The RELEASE confirmation still needs 0.6 ATR on the M1 candle
      (V21_STRONG_BODY_ATR, used by confirm_release). A pending arms
      more easily but still only releases on a strong M1 close.
  Tiering — A = BOS retest + on-level M5 BOS/CHoCH + M15 trend
      aligned; B = order block / FVG / range-edge retest without the
      on-level BOS event (or a BOS retest armed on a range edge).
      A ranks before a nearer B when choosing the max 4 pendings
      (2 per direction); B TTL is 2/3 of A (micro 600 s, inter
      2400 s, macro 9600 s). Release gates are IDENTICAL for A/B.

UNCHANGED (asserted in section 4): deception invalidation, spread
tiers + $3 cap, macro filter (8.0/600 s), V20 loss halt, 60 s
cooldown, V20.2 V13 repair, no-signal invariant, M15 RANGE mid-zone
(no arm), V19 immediate + V15 post-news gated off in V21 mode,
legacy path KEPT as fallback (NOT gated off), system size untouched,
SL clamp $4-9, TP min 2.0R. NO SL-cap tightening, NO news-window
rule, NO DB persistence of pendings.

Tests the ACTUAL shipped V21.2 code: the module
(execution/v21_structure.py, pure stdlib) is imported directly,
and the engine wiring is verified by AST-extraction from
execution/execution_engine.py — the same pattern as the V21/V21.1
tests (the full engine cannot be imported on this VM, missing
'database' etc. - the VPS has them).

Run: python tests/test_v21_2_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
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


def up_states():
    """Real M15+M5 structure states on the uptrend series, with the
    engine's 'strong' annotation applied at the V21.2 ARM threshold
    (0.4 ATR) — the engine annotates there now, not at 0.6."""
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
            ev["strong"] = (v.candle_force(closed5[ev["idx"]], s5["atr"])["body_atr"]
                            >= v.V21_ARM_BODY_ATR)
    return s15, s5


def _ev(idx, direction, level, strong=True):
    return {"idx": idx, "direction": direction, "level": level,
            "close": level, "strong": strong}


def _base15(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5):
    return {"regime": regime, "range_pct": pct, "range_low": rl,
            "range_high": rh, "last_swing_high": rh or 3790.0,
            "last_swing_low": rl or 3770.0, "last_bos": None,
            "last_choch": None, "order_blocks": [], "fvgs": [],
            "atr": atr, "swings": []}


def _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
           bos=None, choch=None, obs=None, fvgs=None):
    return {"regime": regime, "range_pct": pct, "range_low": rl,
            "range_high": rh, "last_swing_high": rh or 3790.0,
            "last_swing_low": rl or 3770.0, "last_bos": bos,
            "last_choch": choch, "order_blocks": obs or [],
            "fvgs": fvgs or [], "atr": atr, "swings": []}


def _m1_series(final_body, final_open):
    """12 rising closed M1 candles from ~3795.0, then one closed
    candle beyond the 3797.30 trigger with the given body, then a
    forming bar (as live). Level crossings of 3797.30: exactly 1."""
    out = []
    base = 3795.0
    for i in range(12):
        c = base + i * 0.2
        out.append(mk(c - 0.1, c + 0.3, c - 0.3, c))
    out.append(mk(final_open, final_open + final_body + 0.2,
                  final_open - 0.2, final_open + final_body))
    out.append(mk(final_open + final_body, final_open + final_body + 0.4,
                  final_open + final_body - 0.3,
                  final_open + final_body + 0.2))
    return out


# ================================================================ 1. V21.2 constants
print("== 1. V21.2 constants: arm threshold 0.4, arm tolerance $2.00/0.50x, B TTLs ==")
check("arm displacement threshold is 0.4 ATR (V21 was 0.6)",
      v.V21_ARM_BODY_ATR == 0.4)
check("release confirmation threshold is STILL 0.6 ATR; weak stays 0.3 ATR",
      v.V21_STRONG_BODY_ATR == 0.6 and v.V21_WEAK_BODY_ATR == 0.3)
check("arm tolerance constants are $2.00 and 0.50x ATR_M15 (double the S/R values)",
      v.V21_ARM_TOL_USD == 2.00 and v.V21_ARM_TOL_ATR_M15 == 0.50)
check("arm_tolerance: ATR 2.5 -> $2.00, ATR 8.0 -> $4.00, ATR 0 -> $2.00",
      v.arm_tolerance(2.5) == 2.00 and v.arm_tolerance(8.0) == 4.00
      and v.arm_tolerance(0.0) == 2.00)
check("S/R tolerance is UNCHANGED (max $1.00, 0.25x ATR_M15)",
      v.sr_tolerance(2.0) == 1.00 and v.sr_tolerance(8.0) == 2.00)
check("A-tier TTLs are UNCHANGED (micro 900 s, inter 3600 s, macro 14400 s)",
      v.V21_TTL_SECONDS == {"micro": 900.0, "inter": 3600.0, "macro": 14400.0})
check("B-tier TTLs are 2/3 of A (micro 600 s, inter 2400 s, macro 9600 s)",
      v.V21_TTL_SECONDS_B == {"micro": 600.0, "inter": 2400.0, "macro": 9600.0})
check("ttl_for_level_tf: default tier is A; B is shorter; unknown tier falls back to A",
      v.ttl_for_level_tf("M5") == 900.0 and v.ttl_for_level_tf("M15") == 3600.0
      and v.ttl_for_level_tf("H1") == 14400.0
      and v.ttl_for_level_tf("M5", "B") == 600.0
      and v.ttl_for_level_tf("M15", "B") == 2400.0
      and v.ttl_for_level_tf("H1", "B") == 9600.0
      and v.ttl_for_level_tf("M5", "X") == 900.0)

# ================================================================ 2. Arm fix — Dec 8-9 replay
print("== 2. Arm fix: the 408 + 339 live blockers ==")
# 408-case: M15 TREND_DOWN; the LAST M5 event is a BUY (counter-trend)
# but an earlier strong SELL CHoCH exists. V21 keyed everything off
# the single BUY event and armed NOTHING. V21.2 must arm the SELL.
_mix15 = _base15(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5)
_mix5 = _base5(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5,
               bos=_ev(29, "BUY", 3785.0, True),
               choch=_ev(25, "SELL", 3777.70, True))
_mix_cands = v.arm_candidates({"M15": _mix15, "M5": _mix5}, 3778.0, 2.5)
check("408-case: counter-trend last event + strong SELL CHoCH -> SELL BOS retest arms",
      any(c["direction"] == "SELL" and c["level_kind"] == "BOS_RETEST"
          and c["trigger"] == 3777.70 for c in _mix_cands),
      "cands=%r" % (_mix_cands,))
check("408-case: the armed SELL retest is tier A (BOS retest + M15 trend aligned)",
      any(c["trigger"] == 3777.70 and c["tier"] == "A" for c in _mix_cands))
# Control: the same states with NO SELL event at all arm nothing —
# proving the fix is the per-direction lookup, not a looser rule.
_mix5_no_sell = _base5(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5,
                       bos=_ev(29, "BUY", 3785.0, True), choch=None)
check("408-control: M15 downtrend + M5 BUY event only -> STILL arms nothing",
      v.arm_candidates({"M15": _mix15, "M5": _mix5_no_sell}, 3778.0, 2.5) == [])
check("408-control: the reason names the direction conflict, not a missing level",
      "BUY" in v.arm_block_reasons({"M15": _mix15, "M5": _mix5_no_sell}, 3778.0, 2.5)
      and "TREND_DOWN" in v.arm_block_reasons({"M15": _mix15, "M5": _mix5_no_sell}, 3778.0, 2.5)
      and "no level within tolerance" not in v.arm_block_reasons(
          {"M15": _mix15, "M5": _mix5_no_sell}, 3778.0, 2.5))
# Tolerance: a BULLISH order block whose mid sits $1.50 from the BUY
# event level — inside the ARM tolerance ($2.00) but outside the old
# S/R tolerance ($1.00). V21.2 arms it; V21 would not.
_ob15 = _base15(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5)
_ob5 = _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
              bos=_ev(20, "BUY", 3790.0, True),
              obs=[{"top": 3792.0, "bottom": 3791.0, "kind": "BULLISH"}])
_ob_cands = v.arm_candidates({"M15": _ob15, "M5": _ob5}, 3795.0, 2.5)
check("tolerance: OB $1.50 from the event level arms (inside arm tol $2.00, outside old $1.00)",
      1.50 > v.sr_tolerance(2.5) and 1.50 <= v.arm_tolerance(2.5)
      and any(c["level_kind"] == "ORDER_BLOCK" and c["trigger"] == 3791.50
              for c in _ob_cands),
      "cands=%r" % (_ob_cands,))
_ob5_far = _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
                  bos=_ev(20, "BUY", 3790.0, True),
                  obs=[{"top": 3793.0, "bottom": 3792.0, "kind": "BULLISH"}])
_ob_far_cands = v.arm_candidates({"M15": _ob15, "M5": _ob5_far}, 3795.0, 2.5)
check("tolerance: OB $2.50 from the event level does NOT arm (outside arm tol — discipline kept)",
      not any(c["level_kind"] == "ORDER_BLOCK" for c in _ob_far_cands)
      and any(c["level_kind"] == "BOS_RETEST" for c in _ob_far_cands))
# 339-case: the Dec 9 03:43 blocker — a 0.5 ATR breaking candle.
# It is strong at the 0.4 arm threshold and weak at the 0.6 release one.
check("339-case: a 0.5 ATR body is strong for ARMING (0.4) but weak for RELEASE (0.6)",
      round(v.candle_force(mk(100, 101, 99, 101.0), 2.0)["body_atr"], 2) == 0.50
      and 0.50 >= v.V21_ARM_BODY_ATR and 0.50 < v.V21_STRONG_BODY_ATR)
_wk15 = _base15(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5)
_wk5_strong = _base5(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5,
                     bos=_ev(29, "SELL", 3777.70, True))
_wk5_weak = _base5(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5,
                   bos=_ev(29, "SELL", 3777.70, False))
check("339-case: the 0.5 ATR SELL event arms when annotated strong (0.4 rule)",
      any(c["direction"] == "SELL" and c["trigger"] == 3777.70
          for c in v.arm_candidates({"M15": _wk15, "M5": _wk5_strong}, 3778.0, 2.5)))
check("339-case: the same event annotated weak arms NOTHING (rule 3 still bites below 0.4)",
      v.arm_candidates({"M15": _wk15, "M5": _wk5_weak}, 3778.0, 2.5) == [])
# 70-case: M15 RANGE mid-zone is UNCHANGED (no arm by design).
_mid15 = _base15(regime="RANGE", pct=0.45, rl=3760.0, rh=3790.0, atr=2.5)
_mid5 = _base5(regime="RANGE", pct=0.45, rl=3760.0, rh=3790.0, atr=2.5,
               bos=_ev(29, "BUY", 3785.0, True))
check("70-case: M15 RANGE mid-zone (range_pct 0.45) STILL arms nothing",
      v.arm_candidates({"M15": _mid15, "M5": _mid5}, 3778.0, 2.5) == []
      and v.arm_block_reasons({"M15": _mid15, "M5": _mid5}, 3778.0, 2.5).startswith(
          "M15 RANGE mid-zone"))
# Unchanged basics: no event / missing TF / invalidation.
_noev5 = _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
                bos=None, choch=None)
check("unchanged: M5 with no BOS/CHoCH arms NOTHING",
      v.arm_candidates({"M15": _ob15, "M5": _noev5}, 3795.0, 2.5) == [])
check("unchanged: missing M15 or M5 state arms NOTHING",
      v.arm_candidates({}, 3795.0, 2.5) == []
      and v.arm_candidates({"M15": _ob15}, 3795.0, 2.5) == [])
check("unchanged: an invalidated (grabbed/fake) level is never armed",
      all(abs(c["trigger"] - 3790.0) > v.sr_tolerance(2.5) for c in
          v.arm_candidates({"M15": _ob15, "M5": _ob5}, 3795.0, 2.5,
                           invalid_levels=[3790.0])))
# Invalidation + reason: the event level is grabbed, so nothing arms
# and the reason must name the level-match case (the engine only
# consults arm_block_reasons when arm_candidates returned []).
_inv15 = _base15(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5)
_inv5 = _base5(regime="TREND_DOWN", pct=0.40, rl=0.0, rh=0.0, atr=2.5,
               bos=_ev(29, "SELL", 3777.70, True))
check("invalidation: grabbed SELL level arms nothing; reason names the level-match case",
      v.arm_candidates({"M15": _inv15, "M5": _inv5}, 3778.0, 2.5,
                       invalid_levels=[3777.70]) == []
      and v.arm_block_reasons({"M15": _inv15, "M5": _inv5}, 3778.0, 2.5)
      == "no level within arm tolerance of the M5 SELL event")
# Weak check looks at ALL events, not just the last one: a weak last
# BUY event next to a strong SELL event is a direction story, not a
# weak-candle story — and with M15 TREND_UP + that SELL event, the
# reason must name the conflict (arm_candidates returns [] here:
# BUY is weak, SELL fails Rule 1).
_mixw5 = _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
                bos=_ev(29, "BUY", 3790.0, False),
                choch=_ev(25, "SELL", 3777.70, True))
_mixw15 = _base15(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5)
check("weak check is per-direction: weak last event + strong other-direction event -> conflict reason, not weak",
      v.arm_candidates({"M15": _mixw15, "M5": _mixw5}, 3795.0, 2.5) == []
      and "M5 break candle weak" not in v.arm_block_reasons(
          {"M15": _mixw15, "M5": _mixw5}, 3795.0, 2.5)
      and "SELL" in v.arm_block_reasons({"M15": _mixw15, "M5": _mixw5}, 3795.0, 2.5))
check("weak check still fires when NO event is strong (both weak)",
      v.arm_block_reasons({"M15": _wk15, "M5": _wk5_weak}, 3778.0, 2.5).startswith(
          "M5 break candle weak")
      and "0.4" in v.arm_block_reasons({"M15": _wk15, "M5": _wk5_weak}, 3778.0, 2.5))

# ================================================================ 3. A/B tiering
print("== 3. A/B tiering: A ranks first, B waits less, release identical ==")
_s15, _s5 = up_states()
_up_cands = v.arm_candidates({"M15": _s15, "M5": _s5}, 3799.0, _s15["atr"])
check("tier A: uptrend BOS retests are tier A (BOS retest + M15 trend aligned)",
      any(c["level_kind"] == "BOS_RETEST" and c["tier"] == "A" for c in _up_cands)
      and all(c["tier"] == "A" for c in _up_cands if c["level_kind"] == "BOS_RETEST"))
check("tier A: the M5 retest gets TTL 900 s, the M15 retest 3600 s",
      sorted(c["ttl_seconds"] for c in _up_cands
             if c["level_kind"] == "BOS_RETEST") == [900.0, 3600.0],
      "cands=%r" % (_up_cands,))
check("tier B: an order block in an uptrend is tier B with the shorter TTL (600 s)",
      any(c["level_kind"] == "ORDER_BLOCK" and c["tier"] == "B"
          and c["ttl_seconds"] == 600.0 for c in _ob_cands),
      "cands=%r" % (_ob_cands,))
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
check("tier B: range-edge arms are ALL tier B (no trend alignment)",
      len(_rc) >= 1 and all(c["tier"] == "B" for c in _rc)
      and any(c["level_kind"] == "RANGE_LOW" for c in _rc),
      "cands=%r" % (_rc,))
check("tier B: the M15 range-low pending waits 2400 s (B inter), not 3600 s",
      any(c["level_kind"] == "RANGE_LOW" and c["ttl_seconds"] == 2400.0 for c in _rc))
# Ranking: a FARTHER A level must beat a NEARER B level for the same slot.
_rk15 = _base15(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5)
_rk5 = _base5(regime="TREND_UP", pct=0.5, rl=0.0, rh=0.0, atr=2.5,
              bos=_ev(20, "BUY", 3792.0, True),
              obs=[{"top": 3794.0, "bottom": 3793.0, "kind": "BULLISH"},
                   {"top": 3793.5, "bottom": 3792.5, "kind": "BULLISH"}])
_rk_cands = v.arm_candidates({"M15": _rk15, "M5": _rk5}, 3795.0, 2.5)
check("ranking: a farther A ($3792.00) beats nearer B levels for the 2 BUY slots",
      [c["trigger"] for c in _rk_cands] == [3792.0, 3793.5]
      and _rk_cands[0]["tier"] == "A" and _rk_cands[1]["tier"] == "B",
      "cands=%r" % (_rk_cands,))
check("ranking: the second-nearest B ($3793.00) loses its slot to the farther A",
      3793.0 not in [c["trigger"] for c in _rk_cands]
      and len(_rk_cands) == 2)
check("ranking: every armed pending carries a tier, and the reason names it",
      all(c.get("tier") in ("A", "B")
          and ("tier %s" % c["tier"]) in c.get("reason", "")
          for c in _rk_cands + _up_cands + _ob_cands))
# Release is IDENTICAL for A and B (no stricter gates for B).
_m1_ok = _m1_series(1.80, 3797.0)
_pend_a = {"direction": "BUY", "trigger": 3797.30, "tier": "A",
           "level_kind": "BOS_RETEST"}
_pend_b = {"direction": "BUY", "trigger": 3797.30, "tier": "B",
           "level_kind": "ORDER_BLOCK"}
check("release identical: A and B release on the same strong M1 close",
      v.confirm_release(_pend_a, _m1_ok, 3799.0, 0.50, 2.0)[0] is True
      and v.confirm_release(_pend_b, _m1_ok, 3799.0, 0.50, 2.0)[0] is True)
_m1_half = _m1_series(1.00, 3798.0)  # last closed body 1.00 pts = 0.50 ATR
check("release identical: A and B BOTH wait on a 0.50 ATR M1 candle (release still 0.6)",
      v.confirm_release(_pend_a, _m1_half, 3799.0, 0.50, 2.0)[0] is False
      and v.confirm_release(_pend_b, _m1_half, 3799.0, 0.50, 2.0)[0] is False
      and "weak" in v.confirm_release(_pend_a, _m1_half, 3799.0, 0.50, 2.0)[1])
_m1_strong07 = _m1_series(1.40, 3797.6)  # last closed body 1.40 pts = 0.70 ATR
check("release: a 0.70 ATR M1 candle DOES release (above the 0.6 release threshold)",
      v.confirm_release(_pend_a, _m1_strong07, 3799.0, 0.50, 2.0)[0] is True)
# The pending book logs the tier (and still accepts dicts without one).
_logs = []
_book = v.V21PendingBook(log=lambda lvl, msg: _logs.append((lvl, msg)))
_book.arm({"direction": "BUY", "trigger": 3790.0, "level_kind": "BOS_RETEST",
           "level_tf": "M5", "tier": "A", "ttl_seconds": 900.0,
           "armed_ts": 1000.0, "reason": "test A"})
_book.arm({"direction": "BUY", "trigger": 3795.0, "level_kind": "ORDER_BLOCK",
           "level_tf": "M5", "tier": "B", "ttl_seconds": 600.0,
           "armed_ts": 1000.0, "reason": "test B"})
_book.arm({"direction": "SELL", "trigger": 3800.0, "level_kind": "BOS_RETEST",
           "level_tf": "M5", "ttl_seconds": 900.0,
           "armed_ts": 1000.0, "reason": "test no-tier"})
check("book: [V21 PENDING ARMED] logs the tier (A, B, and '?' when absent)",
      any("tier A" in m for _, m in _logs)
      and any("tier B" in m for _, m in _logs)
      and any("tier ?" in m for _, m in _logs)
      and len(_book.all()) == 3)

# ================================================================ 4. Guards intact
print("== 4. Guards intact: release, spread, macro, V13, no-signal, size, hygiene ==")
check("release: spread $3.01 above the hard cap -> WAIT (unchanged)",
      v.confirm_release(_pend_a, _m1_ok, 3799.0, 3.01, 2.0)[0] is False)
_now = time.time()
check("macro: BUY blocked at -9.0, SELL blocked at +9.0, |7.9| allowed (unchanged)",
      v.v21_macro_ok("BUY", -9.0, _now, now=_now)[0] is False
      and v.v21_macro_ok("SELL", 9.0, _now, now=_now)[0] is False
      and v.v21_macro_ok("BUY", -7.9, _now, now=_now)[0] is True)
_opp_line = [ln.strip() for ln in ee_src.splitlines()
             if ln.strip().startswith("_opp_force = (")][0]
_hard_line = [ln.strip() for ln in ee_src.splitlines()
              if ln.strip().startswith("_hard_cut = (pnl_pts")][0]
check("V13 repair thresholds are UNCHANGED in the engine",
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


check("V13 replay: Dec 8 05:57 UTC -3.82 pts STILL cuts; without opposite force it does NOT",
      v13_cut(-3.82, "BUY", 50.0, 64.0, -0.025) is True
      and v13_cut(-3.82, "BUY", 50.0, 50.0, 0.0) is False)
check("V13 trackers are still the _v202_ instance dicts",
      "self._v202_cut_tracker" in ee_src and "self._v202_cut_lockout" in ee_src
      and "V13_EARLY_INVALIDATION_CUT" in ee_src)
_cycle_src = extract_function(ee_src, "_v21_cycle")
_refresh_src = extract_function(ee_src, "_v21_refresh_structure")
_cycle_names = ast_names(_cycle_src) | ast_names(_refresh_src)
check("engine: the M5 'strong' annotation uses the ARM threshold (0.4)",
      "V21_ARM_BODY_ATR" in _refresh_src)
check("engine: the V21 cycle + refresh contain NO confidence identifier",
      "confidence" not in _cycle_names, "names=%r" % sorted(_cycle_names & {"confidence"}))
check("engine: the V21 cycle never references the 51% threshold",
      "V19_CONF_MIN" not in _cycle_src and "V19_CONF_MIN" not in _refresh_src
      and "> 51" not in _cycle_src and "51.0" not in _cycle_src)
check("legacy path KEPT as fallback: V19 + V15 signal guards are unchanged (NOT gated off)",
      "if V19_ENABLED and not V21_ENABLED and action in (\"BUY\", \"SELL\"):" in ee_src
      and "if _v15_news_dir in (\"BUY\", \"SELL\") and not V21_ENABLED:" in ee_src)
check("size untouched: no lot-size code in the V21 cycle/refresh; V19_LOT_FIXED still the release lot",
      "calculate_capital_gold_lot_size" not in _cycle_src
      and "calculate_capital_gold_lot_size" not in _refresh_src
      and "V19_LOT_FIXED" in _cycle_src)
_grab = [mk(3800, 3801, 3799, 3800.5), mk(3800.5, 3802, 3800, 3801.5),
         mk(3801.5, 3803, 3801, 3802.5), mk(3802.5, 3802.8, 3800, 3800.5),
         mk(3800.5, 3801, 3799.5, 3800), mk(3800, 3805, 3799, 3801),
         mk(3801, 3802, 3800, 3801.5), mk(3801.5, 3802, 3800.5, 3801),
         mk(3801, 3801.5, 3800, 3800.5), mk(3800.5, 3801, 3799, 3800.2)]
_grab.append(mk(3800.2, 3800.8, 3799.5, 3800.4))
check("deception unchanged: the grabbed level still lands in invalid_levels",
      (lambda d: d["grabs"] and 3803.00 in d["invalid_levels"])(
          v.deception_scan({"M5": _grab},
                           {"M5": v.structure_state(_grab, v.atr_wilder(_grab))},
                           v.atr_wilder(_grab))))
_tree = ast.parse(mod_src)
_imports = set()
for _node in ast.walk(_tree):
    if isinstance(_node, ast.Import):
        _imports.update(a.name.split(".")[0] for a in _node.names)
    elif isinstance(_node, ast.ImportFrom):
        if _node.module:
            _imports.add(_node.module.split(".")[0])
check("module hygiene: the V21 module still imports ONLY stdlib (logging, math, time)",
      _imports == {"logging", "math", "time"}, "imports=%r" % (_imports,))
check("engine V21.2 note present; the V21 header strings are intact",
      "V21.2 (Dec 9 2026)" in ee_src and "V21_ARM_BODY_ATR" in ee_src
      and "V21 (Dec 8 2026)" in ee_src
      and "NO win rate and NO profit are promised by V21" in ee_src)
check("release confirmation still uses the 0.6 threshold in the module source",
      "V21_STRONG_BODY_ATR" in extract_function(mod_src, "confirm_release"))

# ================================================================ 5. Dec 8-9 histogram replay
print("== 5. Dec 8-9 histogram replay (408 / 339 / 70) ==")
check("histogram replay: direction-conflict arms (408), 0.5 ATR candle arms (339), mid-zone does not (70)",
      any(c["direction"] == "SELL" and c["trigger"] == 3777.70 for c in _mix_cands)
      and any(c["direction"] == "SELL" and c["trigger"] == 3777.70
              for c in v.arm_candidates({"M15": _wk15, "M5": _wk5_strong}, 3778.0, 2.5))
      and v.arm_candidates({"M15": _mid15, "M5": _mid5}, 3778.0, 2.5) == [],
      "mix=%r wk=%r mid=%r" % (
          _mix_cands,
          v.arm_candidates({"M15": _wk15, "M5": _wk5_strong}, 3778.0, 2.5),
          v.arm_candidates({"M15": _mid15, "M5": _mid5}, 3778.0, 2.5)))

# ================================================================ summary
print()
print("V21.2 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    print("FAILURES - do not ship.")
    sys.exit(1)
print("OK - py_compile + synthetic only. NOT a backtest, NOT a DEMO, NOT live proof.")
print("NO win rate and NO profit are promised by V21.2 - measured on the first 20-30 live trades.")
