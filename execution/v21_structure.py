# -*- coding: utf-8 -*-
"""
Quant Gold V21 — MTF Market-Structure Engine ("Smart Trading")
================================================================
A deterministic, score-free structure engine. Entries come ONLY from
clear market structure computed in RAM — NO signal, NO confidence
percentage, NO confidence threshold anywhere in this module.

FOUR LAYERS
  1. MTF DATA (RAM): candle arrays for M1..MN. Native Capital.com
     resolutions are fetched by the ENGINE (see V21_NATIVE_RES);
     the rest are resampled from the nearest native base (see
     V21_DERIVED). A timeframe with no REAL candle data is SKIPPED
     with a log line — never fabricated. NOTE: this module NEVER
     builds synthetic candles (the legacy 19-TF engine falls back
     to random synthetic data when the broker is unreachable; V21
     refuses that path entirely).
  2. STRUCTURE MATH (per TF): candle force in points (range / body /
     wicks / close position, ATR-normalized), fractal swings (2 bars
     each side), HH/HL/LH/LL regime, BOS / CHoCH, S/R zones, FVG,
     order blocks, liquidity pools.
  3. ENTRY RULES (Boolean, no score): a pending arms IFF every
     listed condition holds (see arm_candidates). Release needs a
     price touch AND a CLOSED M1 candle beyond the level AND a
     strong candle AND no whipsaw. Every arm / release / expire /
     block is logged with its reason.
  4. DECEPTION DETECTION: liquidity grab (wick beyond a swing
     extreme, close back inside) and fake BOS (weak break close, or
     price back inside within 2 candles) invalidate the level —
     the break is NOT chased.

HONEST LIMITS (read before trusting this module)
  - Capital.com CFD provides NO order book, NO real volume, NO
    delta. "Force" here is a PRICE-DERIVED PROXY (candle points
    normalized by ATR), NOT a measurement of real institutional
    orders. Deception detection sees the FOOTPRINT (the price
    pattern after the fact), not real Smart Money orders.
  - BOS / CHoCH are lagging by definition: a break is confirmed
    only AFTER price closes beyond the swing.
  - In a ranging (choppy) market structure still whipsaws; the
    regime / range-edge filter is what keeps the engine out of
    mid-range. No win rate and no profit are promised anywhere in
    this file. Performance is MEASURED on live trades (first
    20-30 V21 trades), never assumed.
  - Candle dicts are plain dicts {"open","high","low","close"}
    (optionally "ts"), oldest first. The LAST element is the
    FORMING bar (Capital.com's latest bar is in progress); the
    last CLOSED bar is the second-to-last element. All structure
    math uses CLOSED bars only (see closed_candles()).

This module imports NOTHING from the repo (stdlib only) so it can
be unit-tested standalone. The engine (execution_engine.py) fetches
candles, calls these functions, and owns spread / macro / halt /
cooldown guards.

V21.1 (Dec 8 2026) — log flood + stale levels, TRADING UNCHANGED:
  - Deception logging is deduped + summarized (V21DeceptionLog):
    an already-logged (kind, tf, side, level) event logs NOTHING
    new for 1 h; at most 5 individual lines per cycle; one
    [V21 DECEPTION SUMMARY] line per cycle carries the counts.
    ONLY the logging changes — which levels are invalidated and
    which pendings arm/release is identical to V21.
  - deception_scan evaluates RECENT swings only (last 100 candles
    of the TF AND within max(3x ATR(TF), $15.00) of the price).
    Stale levels (H4 $3637.40 / D1 $3689.38 at price ~$3775 live)
    produce NO lines and NO levels.
  - W1/MN data extension DEFERRED: the broker DAY fetch returns
    ~30 bars per call and the wrapper has no from/to pagination,
    so W1 (>= 140 D1 bars) and MN (>= 600 D1 bars) cannot be built
    safely here. Effective V21 range is M1..D1; W1/MN stay SKIPPED.

V21.2 (Dec 9 2026) — arm fix + A/B tiering ("Super Smart"):
  Live Dec 8-9, V21.1 armed ZERO pendings in ~18.5 h (817
  [V21 NO ARM] lines): 408 "no level within tolerance of the M5
  event" + 339 "M5 break candle weak (body < 0.6 ATR)" + 70
  "M15 RANGE mid-zone". V21.2 fixes the two big blockers:
  - Rule 2 keys off the M5 event OF THE CANDIDATE'S DIRECTION
    (most recent BOS/CHoCH in that direction), not one global
    last event. V21 armed nothing whenever the single last event
    ran counter to the M15 regime — a direction conflict the old
    log label hid as a "missing level".
  - The level/event match tolerance is the ARM tolerance
    (max($2.00, 0.50 x ATR_M15)), double the V21 S/R tolerance.
  - The ARM displacement threshold is 0.4 ATR (was 0.6). The
    RELEASE confirmation still needs 0.6 ATR on the M1 candle.
  - A/B tiering: A = BOS retest + on-level M5 BOS/CHoCH + M15
    trend aligned; B = OB / FVG / range-edge retest without the
    on-level BOS event. A ranks before nearer B when choosing the
    max 4 pendings; B TTL is 2/3 of A (micro 600 s, inter 2400 s,
    macro 9600 s). Release gates are IDENTICAL for A and B.
  UNCHANGED: deception invalidation, spread tiers + $3 cap, macro
  filter, loss halt, cooldown, V13 early cut, no-signal invariant,
  M15 RANGE mid-zone (no arm), V19 immediate + V15 post-news gated
  off in V21 mode, legacy path kept as fallback, size untouched.
  NO win rate and NO profit are promised by V21.2 either — the arm
  fix must produce arms that trade WITH structure edge, not just
  more arms. Measured on the first 20-30 live V21.2 trades.

V21.3 (Dec 9 2026) — "One Brain" (unified decision authority):
  Live Dec 9, V21.2 armed + released for the FIRST time (07:45:29
  BUY RANGE_LOW $3736.24 tier B; 07:49:08 released @ $3768.65) — but
  the release CHASED $32 above the trigger (0.4R, SL $36 away) and
  the SAME pending re-released 4x (07:49-07:52, 0.4R -> 0.3R), and
  V16 armed a counter-trend SELL while V21 armed BUY. V21.3 fixes
  the cooperation, not the structure math:
  - Rule 1: one decision authority — legacy / V16 / V17 new entries
    only when their direction == the V21 aligned direction.
  - Rule 2: shared invalidation — V21-invalidated levels bind ALL
    paths (directed entries, 1 h TTL).
  - Rule 3: a flip needs the authority to have turned AND a recent
    M15 CHoCH in the new direction (V21ChoCHTracker).
  - Rule 4: release proximity (no chase beyond the arm tolerance),
    R:R >= 2.0 at the ACTUAL release price, pending consumed on
    release (no re-release until its TTL expires).
  - Rule 5: flip fix — 10 min min hold, guards apply to flips,
    invalidated target refused, 30 min flip cooldown, R:R >= 1.5.
  - Rule 6: R:R >= 2.0 at the actual entry price on ALL new entries.
  - Rule 7: no forced trades (implemented by Rules 1+4).
  - Rule 8: size floor 0.25 oz per layer when live avail > $10
    (engine-side; see execution_engine.apply_size_floor).
  UNCHANGED: arm rules + A/B tiering + TTLs, deception detection +
  dedupe, spread tiers + $3 cap, macro filter (8.0), loss halt,
  60 s cooldown, V13 early cut, mid-zone block, TF SKIP, V17
  internals, pyramid rules, partial-close behaviour. NO win rate
  and NO profit are promised by V21.3 either.
"""

import logging
import math
import time

logger = logging.getLogger("QUANT_GOLD_V21")

# ---------------------------------------------------------------------------
# Constants (single source of truth for V21; the engine reads them from
# here — do not duplicate the numbers in execution_engine.py).
# ---------------------------------------------------------------------------

# Timeframes V21 reads, M1 up to monthly.
V21_TFS = ["M1", "M2", "M3", "M4", "M5", "M10", "M15", "M20", "M30",
           "M45", "H1", "H2", "H3", "H4", "H6", "H8", "D1", "W1", "MN"]

# Native Capital.com resolutions (shared/capital_engine.py
# get_historical_prices): MINUTE, MINUTE_5, MINUTE_15, MINUTE_30,
# HOUR, HOUR_4, DAY. WEEK / MONTH do NOT exist natively.
V21_NATIVE_RES = {
    "M1": "MINUTE",
    "M5": "MINUTE_5",
    "M15": "MINUTE_15",
    "M30": "MINUTE_30",
    "H1": "HOUR",
    "H4": "HOUR_4",
    "D1": "DAY",
}

# Derived timeframes: (base TF, chunk size in base bars).
# Resampling is OHLC-correct (open=first, high=max, low=min,
# close=last) — the same rule as core/timeframes.resample_ohlcv.
V21_DERIVED = {
    "M2": ("M1", 2), "M3": ("M1", 3), "M4": ("M1", 4),
    "M10": ("M1", 10), "M20": ("M1", 20), "M45": ("M1", 45),
    "H2": ("H1", 2), "H3": ("H1", 3), "H6": ("H1", 6), "H8": ("H1", 8),
    "W1": ("D1", 7), "MN": ("D1", 30),
}

# How many bars to fetch per native resolution (enough to derive the
# higher TFs and still have >= V21_MIN_BARS bars left).
V21_FETCH_BARS = {
    "MINUTE": 1000, "MINUTE_5": 400, "MINUTE_15": 300,
    "MINUTE_30": 200, "HOUR": 200, "HOUR_4": 120, "DAY": 250,
}

# A TF needs at least this many bars to produce a structure read
# (ATR(14) needs 15; swings need ~10; below this the TF is SKIPPED).
V21_MIN_BARS = 20

# Fractal swing: N bars each side must be lower (high) / higher (low).
V21_SWING_N = 2

# Candle-force thresholds, in units of the TF's ATR.
V21_STRONG_BODY_ATR = 0.6   # displacement / confirmation candle
V21_WEAK_BODY_ATR = 0.3     # below this a break close is "weak" (fake BOS)
V21_OB_MIN_DISP_ATR = 2.0   # order block needs >= 2.0 ATR displacement

# V21.2 (Dec 9 2026) — arm thresholds. The ARM displacement
# threshold is 0.4 ATR (the breaking candle that ARMS a pending);
# the RELEASE confirmation threshold stays 0.6 ATR
# (V21_STRONG_BODY_ATR, used by confirm_release for the M1 candle).
# A pending arms more easily, but still only RELEASES on a strong
# M1 close beyond the trigger. Live Dec 8-9: 339/817 NO ARM cycles
# were "M5 break candle weak (body < 0.6 ATR)".
V21_ARM_BODY_ATR = 0.4      # arm displacement threshold (was 0.6 in V21)
# V21.2 arm level/event match tolerance: max($2.00, 0.50 x ATR_M15) —
# DOUBLE the V21 S/R tolerance (max($1.00, 0.25 x ATR_M15)), which
# sr_tolerance() keeps for level clustering. Live Dec 8-9: 408/817
# NO ARM cycles were "no level within tolerance of the M5 event".
V21_ARM_TOL_USD = 2.00
V21_ARM_TOL_ATR_M15 = 0.50

# S/R cluster tolerance (same convention as V17): max($1.00, 0.25 x ATR_M15).
V21_SR_TOL_USD = 1.00
V21_SR_TOL_ATR_M15 = 0.25

# Range-edge definition: range_pct < 0.35 (near the low) or > 0.65
# (near the high). The middle 35%-65% is the chop zone: NO arm there.
V21_RANGE_EDGE_LO = 0.35
V21_RANGE_EDGE_HI = 0.65

# Pending book limits.
V21_MAX_PENDINGS = 4        # total
V21_MAX_PER_DIRECTION = 2

# Pending TTL by level timeframe (seconds).
#   M1..M10 levels: 15 min.  M15..M45 levels: 60 min.  H1 and up: 4 h.
V21_TTL_SECONDS = {"micro": 900.0, "inter": 3600.0, "macro": 14400.0}

# V21.2 B-tier TTLs: 2/3 of the A-tier TTLs (B = the weaker setup, so
# it waits less long). A keeps the V21 TTLs exactly (micro 900 s,
# inter 3600 s, macro 14400 s). B: micro 600 s, inter 2400 s,
# macro 9600 s. Release gates are IDENTICAL for A and B.
V21_TTL_SECONDS_B = {"micro": 600.0, "inter": 2400.0, "macro": 9600.0}

# Release: at most one V21 release per direction per 60 s.
V21_RELEASE_COOLDOWN_SECONDS = 60.0

# Release whipsaw: the level must not have been crossed this many
# times in the last V21_WHIPSAW_LOOKBACK closed M1 candles.
V21_WHIPSAW_MAX_CROSSES = 2
V21_WHIPSAW_LOOKBACK = 10

# Spread tiers (V15 economics, WITHOUT the confidence component —
# V21 has no confidence score, so the tier's confidence thresholds
# cannot apply; the target-distance requirement is kept in full).
#   T1 <= $0.85: always.  T2 $0.85-1.80: target >= 2x spread + $1.
#   T3 $1.80-3.00: macro aligned AND target >= $7.  Above $3.00: never.
V21_SPREAD_MAX = 3.00
V21_SPREAD_TIER2_MAX = 1.80
V21_SPREAD_TIER3_MIN_TARGET = 7.00

# Macro filter (SAME numbers as V20 — the test asserts equality):
# block when the macro bias opposes the direction AND |bias| >= 8.0;
# a reading older than 600 s (or missing) FAILS OPEN.
V21_MACRO_MIN_BIAS = 8.0
V21_MACRO_MAX_AGE_SECONDS = 600.0

# SL / TP conventions (SAME numbers as V16 — the test asserts equality):
# SL distance = max(1.0x ATR_M15, 0.6x ATR_H1), clamped $4-9;
# SL sits 0.3x ATR beyond the swing; TP = next structure level, min 2.0R.
V21_SL_MIN = 4.00
V21_SL_MAX = 9.00
V21_SL_BUFFER_ATR = 0.30
V21_TP_MIN_R = 2.00

# V21.3 (Dec 9 2026) — "One Brain" constants. A confirming M15 CHoCH
# stays valid for 1 h (same TTL as the deception-log dedupe); the
# release R:R gate reuses V21_TP_MIN_R (2.0) above.
V21_CHOCH_CONFIRM_MAX_AGE_SECONDS = 3600.0

# Structure refresh throttle (seconds) — the broker candle cache is
# 30 s, so refreshing faster would only re-read the same bars.
V21_REFRESH_SECONDS = 30.0

# ---------------------------------------------------------------------------
# V21.1 constants (Dec 8 2026, live evidence: 1,168 LIQ GRAB lines in
# one journal window + stale H4/D1 levels ~$100 from price).
# ---------------------------------------------------------------------------

# Deception log volume: the V21 per-key 60 s throttle cannot bound
# total volume — every historical swing is a DISTINCT key, so a
# 1,000-bar M1 history yields ~150 distinct grab keys per cycle.
# V21.1 dedupes by (kind, tf, side, level) with a 1 h TTL and caps
# individual lines at 5 per cycle; the rest is one summary line.
V21_DECEPTION_LOG_TTL_SECONDS = 3600.0
V21_DECEPTION_MAX_LINES_PER_CYCLE = 5

# Recent swings only: a swing is "live" only when it formed within
# the last V21_SWING_LOOKBACK_BARS closed candles of its TF AND its
# level sits within max(V21_SWING_MAX_DIST_ATR x ATR(TF),
# V21_SWING_MAX_DIST_USD) of the current price. Older / farther
# swings are stale (Dec 8 live: H4 SELL $3637.40, D1 BUY $3689.38
# at price ~$3775) and must produce NO lines and NO levels.
V21_SWING_LOOKBACK_BARS = 100
V21_SWING_MAX_DIST_ATR = 3.0
V21_SWING_MAX_DIST_USD = 15.00

# W1/MN data (V21.1 audit): the broker DAY fetch returns ~30 bars
# per call (V21 asked for 250; W1 resampled to 4 bars live), and
# get_historical_prices has NO from/to pagination — so W1 (needs
# >= 140 D1 bars) and MN (needs >= 600 D1 bars) cannot be built
# safely without a large shared-code change. V21.1 DEFERS the W1/MN
# extension: the [V21 TF SKIP] path stays, and the effective V21
# range is M1..D1 (documented in the README).


# ---------------------------------------------------------------------------
# Layer 2a — candle force primitive
# ---------------------------------------------------------------------------

def candle_force(candle, atr):
    """Force of ONE candle, in points, ATR-normalized.

    Returns a dict with the candle's exact measurements — no score,
    no judgement, just data:
      range_pts / body_pts / upper_wick_pts / lower_wick_pts:
          lengths in price points ($).
      close_pos_pct: where the close sits inside the range (0 = low,
          100 = high). A close in the outer 25% + a large body is a
          strong candle; a close near 50% with long wicks is noise.
      direction: +1 (close > open), -1 (close < open), 0 (doji).
      body_atr: |body| / ATR — comparable across TFs and volatility.
      signed_body_pts: +body when bullish, -body when bearish.
    `atr` <= 0 is treated as 1.0 (never divide by zero, never crash).
    """
    try:
        o = float(candle.get("open", 0.0) or 0.0)
        h = float(candle.get("high", 0.0) or 0.0)
        l = float(candle.get("low", 0.0) or 0.0)
        c = float(candle.get("close", 0.0) or 0.0)
    except Exception:
        return {"range_pts": 0.0, "body_pts": 0.0, "upper_wick_pts": 0.0,
                "lower_wick_pts": 0.0, "close_pos_pct": 50.0, "direction": 0,
                "body_atr": 0.0, "signed_body_pts": 0.0}
    rng = max(0.0, h - l)
    body = abs(c - o)
    upper = max(0.0, h - max(o, c))
    lower = max(0.0, min(o, c) - l)
    close_pos = ((c - l) / rng * 100.0) if rng > 0 else 50.0
    direction = 1 if c > o else (-1 if c < o else 0)
    try:
        a = float(atr or 0.0)
    except Exception:
        a = 0.0
    if a <= 0:
        a = 1.0
    return {
        "range_pts": round(rng, 2),
        "body_pts": round(body, 2),
        "upper_wick_pts": round(upper, 2),
        "lower_wick_pts": round(lower, 2),
        "close_pos_pct": round(close_pos, 1),
        "direction": direction,
        "body_atr": round(body / a, 3),
        "signed_body_pts": round(body if direction >= 0 else -body, 2),
    }


def displacement(candles, atr, lookback=5):
    """Signed displacement over the last `lookback` CLOSED candles:
    the sum of signed body points (bullish bodies add, bearish
    bodies subtract), in points and in ATR units. A displacement
    >= 2.0 ATR in one direction is a strong move (order-block
    territory); a displacement near 0 over 5 candles is chop."""
    closed = closed_candles(candles)
    if not closed:
        return {"signed_pts": 0.0, "atr_units": 0.0, "bars": 0}
    try:
        a = float(atr or 0.0)
    except Exception:
        a = 0.0
    if a <= 0:
        a = 1.0
    seg = closed[-lookback:]
    total = 0.0
    for c in seg:
        f = candle_force(c, a)
        total += f["signed_body_pts"]
    return {"signed_pts": round(total, 2),
            "atr_units": round(total / a, 2),
            "bars": len(seg)}


def atr_wilder(candles, period=14):
    """Wilder's ATR(period) over CLOSED candles (true range, smoothed).
    Returns 0.0 when fewer than 2 closed bars exist. Falls back to
    the mean range when fewer than `period` bars exist (never a
    fabricated 1.50 default — the caller must handle 0.0)."""
    closed = closed_candles(candles)
    if len(closed) < 2:
        return 0.0
    trs = []
    for i in range(1, len(closed)):
        try:
            h = float(closed[i].get("high", 0.0) or 0.0)
            l = float(closed[i].get("low", 0.0) or 0.0)
            pc = float(closed[i - 1].get("close", 0.0) or 0.0)
        except Exception:
            continue
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    if len(trs) < period:
        return round(sum(trs) / len(trs), 2)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return round(atr, 2)


def closed_candles(candles):
    """All bars EXCEPT the last one. Capital.com's latest bar is the
    FORMING bar (its close moves with the live tick); the last CLOSED
    bar is the second-to-last element. Structure math uses closed
    bars only — a forming bar can never confirm a BOS, a swing, or
    a release. Returns [] when fewer than 2 bars exist."""
    if not isinstance(candles, list) or len(candles) < 2:
        return []
    return list(candles[:-1])


def resample_candles(candles, chunk):
    """Resample a candle list into a higher TF by grouping `chunk`
    consecutive bars (OHLC-correct: open=first, high=max, low=min,
    close=last). Drops a trailing partial chunk. Pure-python mirror
    of core/timeframes.resample_ohlcv (used only when that helper
    cannot be imported)."""
    if not isinstance(candles, list) or chunk <= 1 or len(candles) < chunk:
        return list(candles) if isinstance(candles, list) else []
    out = []
    n = (len(candles) // chunk) * chunk
    for i in range(0, n, chunk):
        seg = candles[i:i + chunk]
        try:
            out.append({
                "open": float(seg[0].get("open", 0.0) or 0.0),
                "high": max(float(c.get("high", 0.0) or 0.0) for c in seg),
                "low": min(float(c.get("low", 0.0) or 0.0) for c in seg),
                "close": float(seg[-1].get("close", 0.0) or 0.0),
            })
        except Exception:
            continue
    return out


# ---------------------------------------------------------------------------
# Layer 2b — swings, regime, BOS / CHoCH
# ---------------------------------------------------------------------------

def find_swings(candles, n=V21_SWING_N):
    """Fractal swings over CLOSED candles: a swing high is a bar whose
    high is the MAXIMUM of the window [i-n, i+n] AND strictly greater
    than the immediately preceding bar's high (so the FIRST bar of
    an equal-high plateau is the swing, never a duplicate); a swing
    low is the window MINIMUM and strictly lower than the preceding
    bar's low. Returns [{"idx","price","kind"}] in chronological
    order ("H"/"L")."""
    closed = closed_candles(candles)
    swings = []
    if len(closed) < 2 * n + 1:
        return swings
    try:
        highs = [float(c.get("high", 0.0) or 0.0) for c in closed]
        lows = [float(c.get("low", 0.0) or 0.0) for c in closed]
    except Exception:
        return swings
    for i in range(n, len(closed) - n):
        hi = highs[i]
        lo = lows[i]
        win_hi = max(highs[i - n:i + n + 1])
        win_lo = min(lows[i - n:i + n + 1])
        if hi >= win_hi and hi > highs[i - 1]:
            swings.append({"idx": i, "price": round(hi, 2), "kind": "H"})
        if lo <= win_lo and lo < lows[i - 1]:
            swings.append({"idx": i, "price": round(lo, 2), "kind": "L"})
    swings.sort(key=lambda s: s["idx"])
    return swings


def _regime_from_swings(swings):
    """Regime from swing highs/lows: last two highs HH + last two
    lows HL -> TREND_UP; LH + LL -> TREND_DOWN; anything else (or
    fewer than 2 highs / 2 lows) -> RANGE. Pure swing logic — no
    indicator, no score."""
    highs = [s["price"] for s in swings if s["kind"] == "H"]
    lows = [s["price"] for s in swings if s["kind"] == "L"]
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1] > highs[-2]
        hl = lows[-1] > lows[-2]
        lh = highs[-1] < highs[-2]
        ll = lows[-1] < lows[-2]
        if hh and hl:
            return "TREND_UP"
        if lh and ll:
            return "TREND_DOWN"
    return "RANGE"


def _bos_events(candles, swings, n=V21_SWING_N):
    """Break-of-structure events over CLOSED candles, in order.

    Walk the candles; keep the running last swing high/low. A swing
    becomes the active level only once it is CONFIRMED — i.e. N bars
    after it formed (a fractal needs N bars on each side) — so the
    scan never uses a swing before its confirmation bar. A close
    above the running swing high is a bullish BOS (the level broken
    + the breaking candle's index); a close below the running swing
    low is a bearish BOS. The broken level becomes the retest level.
    Returns [{"idx","direction","level","close"}]."""
    closed = closed_candles(candles)
    events = []
    if not closed or not swings:
        return events
    try:
        closes = [float(c.get("close", 0.0) or 0.0) for c in closed]
    except Exception:
        return events
    swing_by_idx = {}
    for s in swings:
        swing_by_idx.setdefault(int(s["idx"]), []).append(s)
    last_h = None
    last_l = None
    for i in range(len(closed)):
        # a swing at idx j is confirmed at bar j+n: activate it then
        for s in swing_by_idx.get(i - n, []):
            if s["kind"] == "H":
                last_h = float(s["price"])
            else:
                last_l = float(s["price"])
        if last_h is not None and closes[i] > last_h:
            events.append({"idx": i, "direction": "BUY", "level": last_h,
                           "close": round(closes[i], 2)})
            last_h = None  # broken; the next swing high becomes the level
        elif last_l is not None and closes[i] < last_l:
            events.append({"idx": i, "direction": "SELL", "level": last_l,
                           "close": round(closes[i], 2)})
            last_l = None
    return events


def structure_state(candles, atr=None, n=V21_SWING_N):
    """Full structure read for ONE timeframe, over CLOSED candles.

    Returns a dict (never raises; empty candles -> regime RANGE with
    everything None/0). Fields:
      regime: TREND_UP / TREND_DOWN / RANGE
      swings / last_swing_high / last_swing_low
      last_bos / last_choch: the most recent BOS / CHoCH event, or None.
          CHoCH = a BOS whose direction opposes the regime that
          preceded it (computed from swings strictly before the BOS).
      range_high / range_low / range_pct: 30-bar dealing range and
          where the last close sits in it (0 = low, 1 = high).
      atr: the ATR used (computed here when not given).
    """
    out = {"regime": "RANGE", "swings": [], "last_swing_high": None,
           "last_swing_low": None, "last_bos": None, "last_choch": None,
           "range_high": None, "range_low": None, "range_pct": 0.5,
           "atr": 0.0, "bars": 0}
    closed = closed_candles(candles)
    if not closed:
        return out
    out["bars"] = len(closed)
    try:
        a = float(atr) if atr else atr_wilder(candles)
    except Exception:
        a = 0.0
    out["atr"] = round(a or 0.0, 2)
    swings = find_swings(candles, n=n)
    out["swings"] = swings
    highs = [s["price"] for s in swings if s["kind"] == "H"]
    lows = [s["price"] for s in swings if s["kind"] == "L"]
    out["last_swing_high"] = highs[-1] if highs else None
    out["last_swing_low"] = lows[-1] if lows else None
    out["regime"] = _regime_from_swings(swings)
    events = _bos_events(candles, swings)
    if events:
        out["last_bos"] = events[-1]
        # CHoCH: the most recent BOS that broke AGAINST the regime
        # that preceded it.
        for ev in reversed(events):
            prior = [s for s in swings if int(s["idx"]) < int(ev["idx"])]
            prior_regime = _regime_from_swings(prior)
            if ev["direction"] == "BUY" and prior_regime == "TREND_DOWN":
                out["last_choch"] = ev
                break
            if ev["direction"] == "SELL" and prior_regime == "TREND_UP":
                out["last_choch"] = ev
                break
    try:
        seg = closed[-30:]
        rh = max(float(c.get("high", 0.0) or 0.0) for c in seg)
        rl = min(float(c.get("low", 0.0) or 0.0) for c in seg)
        lc = float(closed[-1].get("close", 0.0) or 0.0)
        out["range_high"] = round(rh, 2)
        out["range_low"] = round(rl, 2)
        span = rh - rl
        out["range_pct"] = round((lc - rl) / span, 2) if span > 0 else 0.5
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# Layer 2c — FVG, order blocks, S/R zones, liquidity
# ---------------------------------------------------------------------------

def find_fvg(candles, lookback=50):
    """Fair Value Gaps over CLOSED candles (3-candle definition):
    bullish FVG when low[i] > high[i-2] (gap between them);
    bearish FVG when high[i] < low[i-2]. Returns the most recent
    gaps first: [{"kind","top","bottom","idx","gap_pts"}]."""
    closed = closed_candles(candles)
    out = []
    if len(closed) < 3:
        return out
    seg = closed[-lookback:]
    base = len(closed) - len(seg)
    for k in range(2, len(seg)):
        try:
            h2 = float(seg[k - 2].get("high", 0.0) or 0.0)
            l2 = float(seg[k - 2].get("low", 0.0) or 0.0)
            h0 = float(seg[k].get("high", 0.0) or 0.0)
            l0 = float(seg[k].get("low", 0.0) or 0.0)
        except Exception:
            continue
        if l0 > h2:
            out.append({"kind": "BULLISH", "top": round(l0, 2),
                        "bottom": round(h2, 2), "idx": base + k,
                        "gap_pts": round(l0 - h2, 2)})
        elif h0 < l2:
            out.append({"kind": "BEARISH", "top": round(l2, 2),
                        "bottom": round(h0, 2), "idx": base + k,
                        "gap_pts": round(l2 - h0, 2)})
    out.reverse()
    return out


def find_order_blocks(candles, atr, lookback=100):
    """Order blocks over CLOSED candles: the last opposite-direction
    candle BEFORE a displacement of >= V21_OB_MIN_DISP_ATR (2.0 ATR)
    within the next 5 bars. Bullish OB = a bearish candle before a
    >= 2.0 ATR rise; bearish OB = a bullish candle before a >= 2.0
    ATR drop. Returns most recent first:
    [{"kind","top","bottom","idx","disp_atr"}]."""
    closed = closed_candles(candles)
    out = []
    if len(closed) < 6:
        return out
    try:
        a = float(atr or 0.0)
    except Exception:
        a = 0.0
    if a <= 0:
        return out
    seg = closed[-lookback:]
    base = len(closed) - len(seg)
    seen = set()
    for k in range(len(seg) - 5):
        try:
            o = float(seg[k].get("open", 0.0) or 0.0)
            c = float(seg[k].get("close", 0.0) or 0.0)
            h = float(seg[k].get("high", 0.0) or 0.0)
            l = float(seg[k].get("low", 0.0) or 0.0)
        except Exception:
            continue
        # displacement from this candle's close over the next 5 closes
        nxt = [float(seg[j].get("close", 0.0) or 0.0)
               for j in range(k + 1, min(k + 6, len(seg)))]
        if not nxt:
            continue
        up = (max(nxt) - c) / a
        dn = (c - min(nxt)) / a
        idx = base + k
        if c < o and up >= V21_OB_MIN_DISP_ATR and idx not in seen:
            out.append({"kind": "BULLISH", "top": round(h, 2),
                        "bottom": round(l, 2), "idx": idx,
                        "disp_atr": round(up, 2)})
            seen.add(idx)
        elif c > o and dn >= V21_OB_MIN_DISP_ATR and idx not in seen:
            out.append({"kind": "BEARISH", "top": round(h, 2),
                        "bottom": round(l, 2), "idx": idx,
                        "disp_atr": round(dn, 2)})
            seen.add(idx)
    out.reverse()
    return out


def sr_zones(swings, tol):
    """Cluster swing highs/lows within `tol` into S/R zones.
    Returns [{"price","kind","strength"}] (strength = swing count).
    A level touched 3+ times is a real zone; a single swing is weak."""
    clusters = []
    for s in swings:
        placed = False
        for cl in clusters:
            if cl["kind"] == s["kind"] and abs(cl["price"] - s["price"]) <= tol:
                cl["price"] = round((cl["price"] * cl["strength"] + s["price"]) / (cl["strength"] + 1), 2)
                cl["strength"] += 1
                placed = True
                break
        if not placed:
            clusters.append({"price": round(float(s["price"]), 2),
                             "kind": s["kind"], "strength": 1})
    return clusters


def find_liquidity_pools(candles, tol, lookback=100):
    """Equal highs / equal lows (liquidity pools): 2+ swing extremes
    within `tol` of each other. Stops sit above equal highs and
    below equal lows — Smart Money hunts them before the real move.
    Returns [{"price","kind","count"}] (kind H = buy-side pool above,
    L = sell-side pool below)."""
    closed = closed_candles(candles)
    if len(closed) < 5:
        return []
    swings = find_swings(candles)
    zones = sr_zones(swings, tol)
    pools = []
    for z in zones:
        if z["strength"] >= 2:
            pools.append({"price": z["price"],
                          "kind": "BSL" if z["kind"] == "H" else "SSL",
                          "count": z["strength"]})
    return pools


def detect_liquidity_grab(candles, swings):
    """Liquidity grab (stop hunt): a candle whose WICK pierces a swing
    extreme but whose CLOSE returns inside it.
      - wick above a swing high + close below it = BSL grab
        (buy-side stops swept; precedes a move DOWN, not up).
      - wick below a swing low + close above it = SSL grab
        (sell-side stops swept; precedes a move UP).
    Returns [{"kind","level","idx","close"}] (most recent first).
    A grab INVALIDATES the break it faked — never chase it."""
    closed = closed_candles(candles)
    out = []
    if not closed or not swings:
        return out
    try:
        highs = [float(c.get("high", 0.0) or 0.0) for c in closed]
        lows = [float(c.get("low", 0.0) or 0.0) for c in closed]
        closes = [float(c.get("close", 0.0) or 0.0) for c in closed]
    except Exception:
        return out
    for s in swings:
        idx = int(s["idx"])
        lvl = float(s["price"])
        for j in range(idx + 1, len(closed)):
            if s["kind"] == "H" and highs[j] > lvl and closes[j] < lvl:
                out.append({"kind": "BSL", "level": lvl, "idx": j,
                            "close": round(closes[j], 2)})
                break
            if s["kind"] == "L" and lows[j] < lvl and closes[j] > lvl:
                out.append({"kind": "SSL", "level": lvl, "idx": j,
                            "close": round(closes[j], 2)})
                break
    out.reverse()
    return out


def is_fake_bos(candles, bos, atr):
    """True when a BOS event is a FAKE break (do not trade it):
      (a) the breaking candle's body < V21_WEAK_BODY_ATR (0.3 ATR)
          — a weak close, not a displacement; or
      (b) price closes back INSIDE the broken level within the next
          2 closed candles (the break failed immediately).
    `bos` is a {"idx","direction","level","close"} event from
    _bos_events / structure_state. Returns False when the BOS is
    genuine (strong close, level holds)."""
    if not isinstance(bos, dict):
        return True
    closed = closed_candles(candles)
    if not closed:
        return True
    try:
        a = float(atr or 0.0)
    except Exception:
        a = 0.0
    if a <= 0:
        a = 1.0
    idx = int(bos.get("idx", -1))
    if idx < 0 or idx >= len(closed):
        return True
    f = candle_force(closed[idx], a)
    if f["body_atr"] < V21_WEAK_BODY_ATR:
        return True
    lvl = float(bos.get("level", 0.0) or 0.0)
    direction = str(bos.get("direction", "")).upper()
    for j in range(idx + 1, min(idx + 3, len(closed))):
        try:
            c = float(closed[j].get("close", 0.0) or 0.0)
        except Exception:
            continue
        if direction == "BUY" and c < lvl:
            return True
        if direction == "SELL" and c > lvl:
            return True
    return False


# ---------------------------------------------------------------------------
# Layer 2d — MTF alignment table (information, not a gate)
# ---------------------------------------------------------------------------

def mtf_alignment(states):
    """Alignment table over per-TF structure states:
    {"table": {tf: regime}, "bull": [...], "bear": [...],
     "range": [...], "aligned": "BUY"/"SELL"/None}.
    V21.6 (2026-12-18, Sinath's decision): aligned BUY iff M15 and
    H1 are BOTH TREND_UP; aligned SELL iff both are TREND_DOWN.
    D1 (and H2/H3/H4/H6/H8/W1/MN) is reported in the
    table/bull/bear lists but no longer vetoes alignment.
    RANGE (or a missing state) on M15 or H1 -> None.
    Before V21.6 (V21.4, 2026-12-15) this required M15+H1+D1
    agreement — overnight Dec 17-18 journal: aligned=None 1072,
    aligned BUY/SELL 0, because D1 sat in RANGE while gold moved
    $3662->$3716->$3679; allowed_direction stayed None and every
    legacy/V16/V17 entry was vetoed (324 DIRECTION VETOs).
    The arm rule still decides on M15+M5 alone; the aligned
    direction feeds the V21.3 One Brain authority
    (allowed_direction) in the engine."""
    table = {}
    bull = []
    bear = []
    rng = []
    for tf, st in (states or {}).items():
        r = (st or {}).get("regime", "RANGE")
        table[tf] = r
        if r == "TREND_UP":
            bull.append(tf)
        elif r == "TREND_DOWN":
            bear.append(tf)
        else:
            rng.append(tf)
    aligned = None
    # V21.6: M15+H1 agreement only; D1 reported, no longer vetoes.
    if (table.get("M15") == "TREND_UP"
            and table.get("H1") == "TREND_UP"):
        aligned = "BUY"
    elif (table.get("M15") == "TREND_DOWN"
            and table.get("H1") == "TREND_DOWN"):
        aligned = "SELL"
    return {"table": table, "bull": bull, "bear": bear, "range": rng,
            "aligned": aligned}


# V21.7: pending arm/release direction gate — a V21 pending may not
# arm (when aligned) or release against structure.
def v21_7_release_direction_ok(direction, allowed_direction, m15_regime):
    """V21.7 (2026-12-21, Sinath's decision): may a V21 structure
    pending of `direction` release right now? Returns (ok, reason).

    Evidence: Dec 18 16:11 PP the system dispatched BUY @ $3669.71
    (0.25 oz, SL $3662.82) while its own dispatch claimed 19-TF
    alignment 0B/15S. Journal audit: aligned SELL 438, None 1631,
    BUY 0, DIRECTION VETO 528 — the veto worked on legacy/V16/V17
    paths; the BUY entered via V21 pending release, which by V21.3
    design did not require alignment (pendings were the authority).
    That let a pending release counter-structure with nothing
    stopping it. This gate closes that path:

      - allowed_direction BUY/SELL: release direction must EQUAL it.
      - allowed_direction None: release direction must not oppose
        the M15 regime (BUY blocked when M15 TREND_DOWN, SELL
        blocked when M15 TREND_UP; M15 RANGE allows either,
        subject to all existing gates).

    A refusal is not an error and must NOT consume the pending —
    the caller keeps it armed until TTL or structure turns (same
    semantics as PROXIMITY WAIT). Unknown direction/regime values
    fail closed for the release path only when they positively
    oppose; unrecognised regime strings are treated as RANGE."""
    d = str(direction or "").upper()
    allowed = str(allowed_direction or "").upper()
    m15 = str(m15_regime or "").upper()
    if d not in ("BUY", "SELL"):
        return (False, "[V21.7 RELEASE DIRECTION GATE] %s release refused: unknown direction (allowed_direction=%s, M15=%s)" % (
            d or "?", allowed or "None", m15 or "?"))
    if allowed in ("BUY", "SELL"):
        if d != allowed:
            return (False, "[V21.7 RELEASE DIRECTION GATE] %s release refused: allowed_direction is %s, M15 regime %s — pending stays armed, not consumed" % (
                d, allowed, m15 or "?"))
        return (True, "")
    # allowed_direction is None: M15 regime is the authority.
    if d == "BUY" and m15 == "TREND_DOWN":
        return (False, "[V21.7 RELEASE DIRECTION GATE] BUY release refused: allowed_direction is None and M15 regime is TREND_DOWN — pending stays armed, not consumed")
    if d == "SELL" and m15 == "TREND_UP":
        return (False, "[V21.7 RELEASE DIRECTION GATE] SELL release refused: allowed_direction is None and M15 regime is TREND_UP — pending stays armed, not consumed")
    return (True, "")


def v21_7_arm_direction_ok(direction, allowed_direction):
    """V21.7 arm-side companion: when structure is aligned
    (allowed_direction BUY/SELL), refuse to ARM a pending whose
    direction opposes it — prevents far counter-trend pendings
    (e.g. a BUY pending sitting armed through SELL alignment)
    from existing at all. When allowed_direction is None arming
    is allowed; the release gate above still applies at release
    time. Returns (ok, reason)."""
    d = str(direction or "").upper()
    allowed = str(allowed_direction or "").upper()
    if allowed in ("BUY", "SELL") and d in ("BUY", "SELL") and d != allowed:
        return (False, "[V21.7 ARM DIRECTION GATE] %s arm refused: allowed_direction is %s — counter-structure pendings are not armed while aligned" % (
            d, allowed))
    return (True, "")


def sr_tolerance(atr_m15):
    """S/R cluster tolerance: max($1.00, 0.25 x ATR_M15) — the V17
    convention. Two levels closer than this are the SAME level."""
    try:
        a = float(atr_m15 or 0.0)
    except Exception:
        a = 0.0
    return max(V21_SR_TOL_USD, V21_SR_TOL_ATR_M15 * a)


def arm_tolerance(atr_m15):
    """V21.2 arm match tolerance: max($2.00, 0.50 x ATR_M15) — DOUBLE
    the S/R tolerance. Used ONLY for matching the M5 trigger event
    level against a candidate level in arm_candidates (Rule 2).
    sr_tolerance() is untouched (level clustering + the invalidation
    filter keep the V21 $1.00 / 0.25x values)."""
    try:
        a = float(atr_m15 or 0.0)
    except Exception:
        a = 0.0
    return max(V21_ARM_TOL_USD, V21_ARM_TOL_ATR_M15 * a)


def ttl_for_level_tf(level_tf, tier="A"):
    """Pending TTL by level timeframe AND tier (V21.2).
    A (the V21 values): micro (M1..M10) 15 min, intermediate
    (M15..M45) 60 min, macro (H1 and up) 4 h. B (weaker setup):
    2/3 of A — micro 10 min, intermediate 40 min, macro 160 min.
    The default tier is "A", so every V21 caller behaves exactly
    as before when it does not pass a tier."""
    tf = str(level_tf or "M15").upper()
    table = V21_TTL_SECONDS_B if str(tier or "A").upper() == "B" else V21_TTL_SECONDS
    if tf in ("M1", "M2", "M3", "M4", "M5", "M10"):
        return table["micro"]
    if tf in ("M15", "M20", "M30", "M45"):
        return table["inter"]
    return table["macro"]


def _m5_event_for_direction(m5, direction):
    """V21.2: the most recent M5 BOS/CHoCH event in `direction`.
    V21 keyed Rules 2-3 off ONE global event (last BOS else last
    CHoCH): when that event ran counter to the M15 regime, NOTHING
    could arm — even though a valid same-direction event existed.
    That single-event keying is the main cause of the 408/817 live
    "no level within tolerance" cycles (the log label hid a direction
    conflict, not a missing level). Returns (event, "BOS"|"CHoCH")
    or (None, "") when no event of that direction exists. Ties on
    idx prefer the BOS (last_bos is scanned first and only a
    strictly-later idx replaces it). Never raises."""
    direction = str(direction or "").upper()
    if direction not in ("BUY", "SELL"):
        return None, ""
    best = None
    best_kind = ""
    best_idx = -1
    try:
        for key, kind in (("last_bos", "BOS"), ("last_choch", "CHoCH")):
            ev = (m5 or {}).get(key) or {}
            if not isinstance(ev, dict) or not ev:
                continue
            if str(ev.get("direction", "")).upper() != direction:
                continue
            try:
                idx = int(ev.get("idx", -1))
            except Exception:
                idx = -1
            if best is None or idx > best_idx:
                best, best_kind, best_idx = ev, kind, idx
    except Exception:
        return None, ""
    return best, best_kind


def _pending_tier(level_kind, direction, m15_regime):
    """V21.2 A/B tier for an armed pending. A = BOS retest + on-level
    M5 BOS/CHoCH + M15 trend aligned with the trade direction.
    Everything else is B: order block / FVG / range-edge retest
    without the on-level BOS event, or a BOS retest armed on a range
    edge instead of a trend. (For an ARMED pending the M5 event is
    within arm tolerance of the level by Rule 2, so BOS_RETEST +
    trend alignment is exactly the A definition.) The tier only
    ranks pendings and shortens the B TTL; release gates are
    IDENTICAL for A and B."""
    if str(level_kind or "").upper() == "BOS_RETEST":
        if direction == "BUY" and m15_regime == "TREND_UP":
            return "A"
        if direction == "SELL" and m15_regime == "TREND_DOWN":
            return "A"
    return "B"


# ---------------------------------------------------------------------------
# Layer 3 — Boolean arm rules (NO score, NO confidence)
# ---------------------------------------------------------------------------

def arm_candidates(states, current_price, atr_m15, invalid_levels=None,
                   now=None):
    """Build armable structure pendings from the per-TF states.

    Levels considered (A before B, then nearest first): retest of
    the just-broken swing (M5/M15 BOS level), order block, FVG,
    range edge.
    BUY arms IFF ALL of these hold (SELL is the exact mirror):
      1. M15 state exists AND (M15 regime is TREND_UP, OR M15 is
         RANGE and the price sits at the range LOW edge
         (range_pct <= 0.35)).
      2. M5 state exists AND the most recent M5 BOS/CHoCH IN THE
         TRADE DIRECTION exists AND its level is within the ARM
         tolerance (max($2.00, 0.50 x ATR_M15)) of the candidate
         level (range-edge levels are exempt — the edge itself is
         the level, V21 precedent kept).
      3. The breaking candle is strong at the ARM threshold:
         body >= 0.4 ATR (M5). (V21 used 0.6 ATR; the RELEASE
         confirmation still needs 0.6 ATR on the M1 candle.)
      4. The candidate level is not invalidated (liquidity grab /
         fake BOS — see `invalid_levels`, a set of prices).
    V21.2 changes vs V21 (live Dec 8-9: 817 NO ARM cycles, 408
    "no level within tolerance" + 339 "weak candle"):
      - Rule 2 keys off the M5 event OF THE CANDIDATE'S DIRECTION,
        not one global last event. V21 armed nothing whenever the
        single last event ran counter to the M15 regime — even with
        a valid same-direction event present. That direction
        conflict, not a missing level, was the main blocker.
      - The level/event match tolerance is the ARM tolerance
        (max($2.00, 0.50 x ATR_M15)), double the V21 S/R tolerance.
      - Rule 3 uses the 0.4 ATR arm threshold (the engine
        annotates "strong" at V21_ARM_BODY_ATR).
    A/B tiering (V21.2): each armed pending carries "tier" —
    A = BOS retest + on-level M5 BOS/CHoCH + M15 trend aligned;
    B = order block / FVG / range-edge retest without the on-level
    BOS event (or a BOS retest armed on a range edge). A pendings
    are ranked before nearer B pendings when choosing the max 4
    (2 per direction); B gets a shorter TTL (2/3 of A). Release
    gates are IDENTICAL for A and B.
    Spread / macro / halt / cooldown are ENGINE-side gates and are
    NOT checked here (they need live broker state, not structure).
    Returns a list of pending dicts (at most V21_MAX_PENDINGS, 2 per
    direction, A first then nearest). Each pending:
      {direction, trigger, level_kind, level_tf, tier, anchor,
       next_level, ttl_seconds, armed_ts, reason}
    `anchor` = the swing extreme the SL sits beyond;
    `next_level` = the next structure level in the trade direction
    (0.0 when none — the engine then falls back to 2.0R).
    A pending that fails a rule is NOT returned; the caller logs
    the reason via arm_block_reasons() when it needs one.
    """
    invalid = set()
    try:
        for p in (invalid_levels or []):
            invalid.add(round(float(p), 2))
    except Exception:
        pass
    try:
        price = float(current_price or 0.0)
    except Exception:
        price = 0.0
    if price <= 0:
        return []
    tol = sr_tolerance(atr_m15)
    m15 = (states or {}).get("M15") or {}
    m5 = (states or {}).get("M5") or {}
    if not m15 or not m5:
        return []
    # --- collect candidate levels -------------------------------------
    # (price, kind, level_tf, anchor, next_level)
    cands = []

    def _add(px, kind, tf, anchor, nxt):
        try:
            px = float(px)
        except Exception:
            return
        if px <= 0:
            return
        if any(abs(px - round(float(p), 2)) <= tol for p in invalid):
            return
        cands.append((px, kind, tf, anchor, nxt))

    # M5 + M15 BOS retest levels (the broken swing itself).
    for st, tf in ((m5, "M5"), (m15, "M15")):
        for ev_key in ("last_bos", "last_choch"):
            ev = st.get(ev_key) or {}
            if not isinstance(ev, dict) or not ev:
                continue
            lvl = float(ev.get("level", 0.0) or 0.0)
            d = str(ev.get("direction", "")).upper()
            if d == "BUY":
                anchor = st.get("last_swing_low")
                nxt = st.get("last_swing_high")
            elif d == "SELL":
                anchor = st.get("last_swing_high")
                nxt = st.get("last_swing_low")
            else:
                continue
            _add(lvl, "BOS_RETEST", tf, anchor, nxt)
    # Order blocks + FVGs from M5/M15 (stored on the state by the engine).
    for st, tf in ((m5, "M5"), (m15, "M15")):
        for ob in (st.get("order_blocks") or []):
            if not isinstance(ob, dict):
                continue
            mid = (float(ob.get("top", 0.0) or 0.0) + float(ob.get("bottom", 0.0) or 0.0)) / 2.0
            if str(ob.get("kind", "")).upper() == "BULLISH":
                _add(mid, "ORDER_BLOCK", tf, float(ob.get("bottom", 0.0) or 0.0),
                     st.get("last_swing_high"))
            elif str(ob.get("kind", "")).upper() == "BEARISH":
                _add(mid, "ORDER_BLOCK", tf, float(ob.get("top", 0.0) or 0.0),
                     st.get("last_swing_low"))
        for fvg in (st.get("fvgs") or []):
            if not isinstance(fvg, dict):
                continue
            mid = (float(fvg.get("top", 0.0) or 0.0) + float(fvg.get("bottom", 0.0) or 0.0)) / 2.0
            if str(fvg.get("kind", "")).upper() == "BULLISH":
                _add(mid, "FVG", tf, float(fvg.get("bottom", 0.0) or 0.0),
                     st.get("last_swing_high"))
            elif str(fvg.get("kind", "")).upper() == "BEARISH":
                _add(mid, "FVG", tf, float(fvg.get("top", 0.0) or 0.0),
                     st.get("last_swing_low"))
    # Range edges (M15 dealing range).
    try:
        rl = float(m15.get("range_low", 0.0) or 0.0)
        rh = float(m15.get("range_high", 0.0) or 0.0)
    except Exception:
        rl = rh = 0.0
    if rl > 0:
        _add(rl, "RANGE_LOW", "M15", rl, rh)
    if rh > 0:
        _add(rh, "RANGE_HIGH", "M15", rh, rl)

    # --- Boolean arm rule ---------------------------------------------
    m15_regime = str(m15.get("regime", "RANGE")).upper()
    try:
        m15_pct = float(m15.get("range_pct", 0.5) or 0.5)
    except Exception:
        m15_pct = 0.5
    # V21.2 ranking: classify every candidate (direction + A/B tier)
    # FIRST, then rank A before B (a farther A outranks a nearer B),
    # then nearest-first within a tier. V21 sorted nearest only — so
    # a near weak level always beat a farther strong one. The
    # direction lookups are the same as V21 (an event/item at the
    # level itself, within S/R tolerance); only the RULES below use
    # the per-direction event and the arm tolerance.
    arm_tol = arm_tolerance(atr_m15)
    ranked = []
    for (px, kind, tf, anchor, nxt) in cands:
        # Direction: a level BELOW the price is a BUY level (retest
        # from above / long at support); a level ABOVE is a SELL level.
        # BOS_RETEST levels keep the direction of their break instead.
        if kind == "BOS_RETEST":
            # find the event direction for this level
            direction = None
            for st in (m5, m15):
                for ev_key in ("last_bos", "last_choch"):
                    ev = st.get(ev_key) or {}
                    if isinstance(ev, dict) and ev:
                        try:
                            if abs(float(ev.get("level", 0.0) or 0.0) - px) <= tol:
                                direction = str(ev.get("direction", "")).upper()
                        except Exception:
                            pass
            if direction not in ("BUY", "SELL"):
                continue
        elif kind in ("ORDER_BLOCK", "FVG"):
            # bullish OB/FVG sits below price (long), bearish above
            direction = None
            for st in (m5, m15):
                for coll in ("order_blocks", "fvgs"):
                    for it in (st.get(coll) or []):
                        if not isinstance(it, dict):
                            continue
                        try:
                            mid = (float(it.get("top", 0.0) or 0.0) + float(it.get("bottom", 0.0) or 0.0)) / 2.0
                        except Exception:
                            continue
                        if abs(mid - px) <= tol:
                            k = str(it.get("kind", "")).upper()
                            direction = "BUY" if k == "BULLISH" else ("SELL" if k == "BEARISH" else None)
            if direction not in ("BUY", "SELL"):
                continue
        elif kind == "RANGE_LOW":
            direction = "BUY"
        elif kind == "RANGE_HIGH":
            direction = "SELL"
        else:
            continue
        tier = _pending_tier(kind, direction, m15_regime)
        ranked.append((0 if tier == "A" else 1, abs(px - price),
                       px, kind, tf, anchor, nxt, direction, tier))
    ranked.sort(key=lambda r: (r[0], r[1]))
    ts = float(now if now is not None else time.time())
    out = []
    counts = {"BUY": 0, "SELL": 0}
    for (_rank, _dist, px, kind, tf, anchor, nxt, direction, tier) in ranked:
        if len(out) >= V21_MAX_PENDINGS:
            break
        if counts[direction] >= V21_MAX_PER_DIRECTION:
            continue
        # Rule 1: M15 regime (bullish, or range-edge long / range-edge short).
        if direction == "BUY":
            rule1 = (m15_regime == "TREND_UP") or (
                m15_regime == "RANGE" and m15_pct <= V21_RANGE_EDGE_LO)
        else:
            rule1 = (m15_regime == "TREND_DOWN") or (
                m15_regime == "RANGE" and m15_pct >= V21_RANGE_EDGE_HI)
        if not rule1:
            continue
        # Rule 2 (V21.2): the M5 trigger event OF THIS DIRECTION must
        # exist, and its level must be within the ARM tolerance of
        # the candidate level — EXCEPT range edges, which never
        # needed the event to sit on them (V21 precedent, kept).
        # V21 keyed this off ONE global event at the V21 S/R
        # tolerance (max($1.00, 0.25x ATR_M15)); the event's own
        # level always passed, so the binding failure was the
        # direction conflict (408/817 live cycles) — fixed by the
        # per-direction lookup below.
        m5_ev, m5_ev_kind = _m5_event_for_direction(m5, direction)
        if not isinstance(m5_ev, dict) or not m5_ev:
            continue
        try:
            m5_ev_lvl = float(m5_ev.get("level", 0.0) or 0.0)
        except Exception:
            m5_ev_lvl = None
        if kind not in ("RANGE_LOW", "RANGE_HIGH"):
            if m5_ev_lvl is None or abs(m5_ev_lvl - px) > arm_tol:
                continue
        # Rule 3 (V21.2): the breaking candle is strong at the ARM
        # threshold: body >= 0.4 ATR (was 0.6 in V21). The engine
        # annotates "strong" at V21_ARM_BODY_ATR; the release
        # confirmation still needs 0.6 ATR on the M1 candle.
        if not m5_ev.get("strong", False):
            continue
        # All rules hold: arm it.
        try:
            anchor_f = float(anchor) if anchor else 0.0
        except Exception:
            anchor_f = 0.0
        try:
            nxt_f = float(nxt) if nxt else 0.0
        except Exception:
            nxt_f = 0.0
        out.append({
            "direction": direction,
            "trigger": round(px, 2),
            "level_kind": kind,
            "level_tf": tf,
            "tier": tier,
            "anchor": round(anchor_f, 2) if anchor_f else 0.0,
            "next_level": round(nxt_f, 2) if nxt_f else 0.0,
            "ttl_seconds": ttl_for_level_tf(tf, tier),
            "armed_ts": ts,
            "reason": "%s %s @ $%.2f (M15 %s, M5 %s %s, tier %s)" % (
                kind, direction, px, m15_regime,
                direction, m5_ev_kind, tier),
        })
        counts[direction] += 1
    return out


def arm_block_reasons(states, current_price, atr_m15):
    """Human-readable reasons why NO pending armed (for the log).
    Returns a short string naming the first failing rule, or ""
    when arm_candidates() would arm something. Used so a silent
    no-arm cycle still explains itself (the V16 failure mode).
    V21.2: the fall-through reason names the real blocker. V21's
    "no level within tolerance of the M5 event" hid a direction
    conflict (the single M5 event ran counter to the M15 regime)
    behind a level-matching label — the Dec 8-9 histogram proved
    it (408 cycles, all with a strong event present)."""
    m15 = (states or {}).get("M15") or {}
    m5 = (states or {}).get("M5") or {}
    if not m15 or not m5:
        missing = [t for t in ("M15", "M5") if not (states or {}).get(t)]
        return "missing TF state: %s" % ",".join(missing)
    m15_regime = str(m15.get("regime", "RANGE")).upper()
    try:
        m15_pct = float(m15.get("range_pct", 0.5) or 0.5)
    except Exception:
        m15_pct = 0.5
    if m15_regime == "RANGE" and V21_RANGE_EDGE_LO < m15_pct < V21_RANGE_EDGE_HI:
        return "M15 RANGE mid-zone (range_pct %.2f, no edge)" % m15_pct
    m5_ev = m5.get("last_bos") or m5.get("last_choch") or {}
    if not isinstance(m5_ev, dict) or not m5_ev:
        return "M5 has no BOS/CHoCH event"
    # V21.2: "weak" means NO strong event exists at all (either
    # direction). V21 only looked at the single last event; a weak
    # last event next to a strong other-direction event is a
    # direction story, not a weak-candle story.
    _any_strong = False
    for _k in ("last_bos", "last_choch"):
        _e = m5.get(_k) or {}
        if isinstance(_e, dict) and _e and _e.get("strong", False):
            _any_strong = True
            break
    if not _any_strong:
        return "M5 break candle weak (body < %.1f ATR)" % V21_ARM_BODY_ATR
    # A strong event exists but nothing armed. Distinguish the two
    # remaining causes: (a) direction conflict — no strong event
    # agrees with the M15 regime; (b) a strong agreeing event
    # exists, but no level sits within arm tolerance of it (or
    # every such level is invalidated). V21 lumped both under one
    # misleading label; V21.2 names them separately so the next
    # histogram shows which one actually blocks.
    for _d in ("BUY", "SELL"):
        _ev, _kind = _m5_event_for_direction(m5, _d)
        if not (isinstance(_ev, dict) and _ev and _ev.get("strong", False)):
            continue
        if _d == "BUY" and (m15_regime == "TREND_UP"
                            or (m15_regime == "RANGE"
                                and m15_pct <= V21_RANGE_EDGE_LO)):
            return "no level within arm tolerance of the M5 %s event" % _d
        if _d == "SELL" and (m15_regime == "TREND_DOWN"
                             or (m15_regime == "RANGE"
                                 and m15_pct >= V21_RANGE_EDGE_HI)):
            return "no level within arm tolerance of the M5 %s event" % _d
    strong_dirs = []
    for _d in ("BUY", "SELL"):
        _ev, _kind = _m5_event_for_direction(m5, _d)
        if isinstance(_ev, dict) and _ev and _ev.get("strong", False):
            strong_dirs.append(_d)
    return "no level passes M15 regime + M5 direction (M5 %s vs M15 %s)" % (
        "/".join(strong_dirs) if strong_dirs else "?", m15_regime)


# ---------------------------------------------------------------------------
# Layer 3b — spread tiers without confidence (V15 economics kept)
# ---------------------------------------------------------------------------

def v21_spread_ok(spread, tp_dist, macro_aligned):
    """V21 spread check (V15 tiers, no confidence component).
    Returns (ok, tier, reason). Hard cap $3.00; T2 needs the target
    to pay for the spread (target >= 2x spread + $1); T3 needs
    macro alignment AND target >= $7. The confidence thresholds of
    V15 (80% / 90%) cannot apply — V21 has no confidence score —
    so they are replaced by the target/macro requirements alone.
    This is documented in the README; it is not a loosening of the
    economics (a $3 spread still needs a $7 target)."""
    try:
        sp = float(spread or 0.0)
    except Exception:
        return (False, "BLOCK", "spread invalid")
    try:
        tp = float(tp_dist or 0.0)
    except Exception:
        tp = 0.0
    if sp <= 0.85:
        return (True, "T1", "spread <= $0.85")
    if sp <= V21_SPREAD_TIER2_MAX:
        need = 2.0 * sp + 1.00
        if tp >= need:
            return (True, "T2", "spread $%.2f, target %.2f >= %.2f" % (sp, tp, need))
        return (False, "T2", "spread $%.2f needs target >= $%.2f (target %.2f)" % (sp, need, tp))
    if sp <= V21_SPREAD_MAX:
        if bool(macro_aligned) and tp >= V21_SPREAD_TIER3_MIN_TARGET:
            return (True, "T3", "spread $%.2f, macro aligned, target %.2f >= $7" % (sp, tp))
        return (False, "T3", "spread $%.2f needs macro aligned + target >= $7 (aligned=%s, target %.2f)" % (
            sp, bool(macro_aligned), tp))
    return (False, "BLOCK", "spread $%.2f > $%.2f hard cap" % (sp, V21_SPREAD_MAX))


def v21_macro_ok(direction, macro_score, macro_ts, now=None):
    """V21 macro direction filter — the SAME rule as V20 (8.0 pts /
    600 s), re-implemented here so the log lines name V21, not V20.
    Returns (ok, reason). Missing or stale (> 600 s) reading FAILS
    OPEN (a stale macro must never strand the system)."""
    direction = str(direction or "").upper()
    if direction not in ("BUY", "SELL"):
        return (True, "bad direction")
    ts = float(now if now is not None else time.time())
    if macro_score is None or macro_ts is None:
        return (True, "no macro reading yet, fail-open")
    try:
        sc = float(macro_score)
        age = ts - float(macro_ts)
    except Exception:
        return (True, "macro reading unreadable, fail-open")
    if age > V21_MACRO_MAX_AGE_SECONDS:
        return (True, "macro reading %.0fs old (> %.0fs), fail-open" % (
            age, V21_MACRO_MAX_AGE_SECONDS))
    opposes = (direction == "BUY" and sc < 0) or (direction == "SELL" and sc > 0)
    if opposes and abs(sc) >= V21_MACRO_MIN_BIAS:
        mb = "SELL" if sc < 0 else "BUY"
        return (False, "macro %s %+.1f pts opposes" % (mb, sc))
    return (True, "macro %+.1f pts, no block" % sc)


# ---------------------------------------------------------------------------
# Layer 3c — release confirmation
# ---------------------------------------------------------------------------

def count_level_crosses(m1_closed, trigger, lookback=V21_WHIPSAW_LOOKBACK):
    """How many times the level was crossed in the last `lookback`
    CLOSED M1 candles: a cross is a sign change of (close - trigger)
    between consecutive candles, or a candle whose range straddles
    the trigger. >= V21_WHIPSAW_MAX_CROSSES (2) = whipsaw: do not
    release (the level is being chopped, not broken)."""
    if not isinstance(m1_closed, list) or len(m1_closed) < 2:
        return 0
    seg = m1_closed[-lookback:]
    crosses = 0
    prev = None
    for c in seg:
        try:
            cl = float(c.get("close", 0.0) or 0.0)
            hi = float(c.get("high", 0.0) or 0.0)
            lo = float(c.get("low", 0.0) or 0.0)
        except Exception:
            continue
        sign = 1 if cl > trigger else (-1 if cl < trigger else 0)
        if prev is not None and sign != 0 and prev != 0 and sign != prev:
            crosses += 1
        elif lo < trigger < hi and sign == 0:
            crosses += 1
        if sign != 0:
            prev = sign
    return crosses


def v21_release_rr(direction, entry, sl, tp):
    """R:R of a trade at the ACTUAL entry price (V21.3, Rules 4b/5e/6).

    BUY: (tp - entry) / (entry - sl). SELL is the mirror. Returns
    0.0 when the numbers are unreadable or the risk/reward is <= 0
    (a 0.0 R:R fails every gate it is fed into). Callers that cannot
    read SL/TP must skip the gate (fail-open on missing data, the
    codebase convention for legacy signals); the V21/V16/V17 release
    paths always carry real SL/TP and enforce the gate."""
    try:
        d = str(direction or "").upper()
        e = float(entry or 0.0)
        s = float(sl or 0.0)
        t = float(tp or 0.0)
    except Exception:
        return 0.0
    if d == "BUY":
        risk = e - s
        reward = t - e
    elif d == "SELL":
        risk = s - e
        reward = e - t
    else:
        return 0.0
    if risk <= 0 or reward <= 0:
        return 0.0
    try:
        return round(reward / risk, 2)
    except Exception:
        return 0.0


def confirm_release(pending, m1_closed, current_price, spread, atr_m1,
                    atr_m15=None, sl=None, tp=None):
    """Release gating, verified at RELEASE time (never at arm time).
    Requires ALL of:
      (1) spread <= $3.00 hard cap;
      (2) the live price has touched the trigger;
      (2b) V21.3 PROXIMITY: |price - trigger| <= arm tolerance
          (max($2.00, 0.50 x ATR_M15)) — a pending NEVER chases a
          level $30 away (Dec 9 live: trigger $3736.24 released at
          $3768.65, 0.4R). Only enforced when atr_m15 is passed;
          callers that omit it get exact V21/V21.1/V21.2 behaviour.
      (3) the last CLOSED M1 candle closed BEYOND the trigger in the
          trade direction (BUY: close >= trigger and close > open;
          SELL: close <= trigger and close < open);
      (4) that candle is strong: body >= 0.6 ATR (M1);
      (5) no whipsaw: fewer than 2 level crosses in the last 10
          closed M1 candles.
      (6) V21.3 R:R GATE: R:R at the ACTUAL release price >= 2.0
          (V21_TP_MIN_R). Only enforced when sl AND tp are passed.
    Returns (ok, reason). Every failure names its reason — a pending
    that never releases must always say why (the V16 failure mode)."""
    if not isinstance(pending, dict):
        return (False, "no pending")
    direction = str(pending.get("direction", "")).upper()
    try:
        trigger = float(pending.get("trigger", 0.0) or 0.0)
        price = float(current_price or 0.0)
        sp = float(spread or 0.0)
    except Exception:
        return (False, "bad pending/price/spread")
    if direction not in ("BUY", "SELL"):
        return (False, "bad pending direction")
    if sp > V21_SPREAD_MAX:
        return (False, "spread $%.2f > $%.2f hard cap" % (sp, V21_SPREAD_MAX))
    if direction == "BUY" and price < trigger:
        return (False, "price $%.2f has not touched BUY trigger $%.2f" % (price, trigger))
    if direction == "SELL" and price > trigger:
        return (False, "price $%.2f has not touched SELL trigger $%.2f" % (price, trigger))

    # V21.3 (2b) PROXIMITY: the release price must sit within the arm
    # tolerance of the trigger — a pending that armed at a range-low
    # level must WAIT for the retest, never chase $30 above it. The
    # pending stays armed until TTL expiry; it is NOT removed here.
    if atr_m15 is not None:
        try:
            _tol = arm_tolerance(atr_m15)
            _dist = abs(price - trigger)
        except Exception:
            _tol, _dist = 0.0, 0.0
        if _dist > _tol:
            return (False, "[V21.3 PROXIMITY WAIT] price $%.2f is $%.2f from trigger $%.2f (> arm tolerance $%.2f) — pending stays armed, never chases" % (
                price, _dist, trigger, _tol))
    closed = closed_candles(m1_closed) if isinstance(m1_closed, list) else []
    if not closed:
        return (False, "no closed M1 candle yet")
    last = closed[-1]
    try:
        o = float(last.get("open", 0.0) or 0.0)
        c = float(last.get("close", 0.0) or 0.0)
    except Exception:
        return (False, "bad M1 candle")
    if direction == "BUY" and (c < trigger or c <= o):
        return (False, "last closed M1 did not close up beyond $%.2f (close $%.2f)" % (trigger, c))
    if direction == "SELL" and (c > trigger or c >= o):
        return (False, "last closed M1 did not close down beyond $%.2f (close $%.2f)" % (trigger, c))
    f = candle_force(last, atr_m1)
    if f["body_atr"] < V21_STRONG_BODY_ATR:
        return (False, "confirming M1 candle weak (body %.2f ATR < %.1f)" % (
            f["body_atr"], V21_STRONG_BODY_ATR))
    crosses = count_level_crosses(closed, trigger)
    if crosses >= V21_WHIPSAW_MAX_CROSSES:
        return (False, "whipsaw: level crossed %d times in last %d M1 candles" % (
            crosses, V21_WHIPSAW_LOOKBACK))
    # V21.3 (6) R:R GATE at the actual release price. The SL/TP were
    # set at arm time (from the trigger); the ENTRY is the live price,
    # so the R:R at release can be far worse than at the trigger
    # (Dec 9 live: 12R at the trigger, 0.4R at the release price).
    if sl is not None and tp is not None:
        _rr = v21_release_rr(direction, price, sl, tp)
        if _rr < V21_TP_MIN_R:
            return (False, "[V21.3 RR GATE] R:R %.2f at release price $%.2f < %.1f (SL $%.2f TP $%.2f)" % (
                _rr, price, V21_TP_MIN_R, float(sl or 0.0), float(tp or 0.0)))
    return (True, "touch + M1 closed close beyond + strong candle + no whipsaw")


# ---------------------------------------------------------------------------
# Layer 3d — pending book (RAM only)
# ---------------------------------------------------------------------------

class V21PendingBook:
    """RAM pending book for V21 structure levels. At most
    V21_MAX_PENDINGS (2 per direction). Every arm / release /
    expire is logged with its reason through `log` (a callable
    taking (level, message); the engine passes logger methods).
    The book never raises: a bad pending is refused, never stored."""

    def __init__(self, log=None):
        self._store = {}
        self._log = log if callable(log) else (lambda level, msg: None)
        # V21.3 Rule 4c — consumed (direction, trigger) -> expiry ts.
        # A released pending cannot re-arm until its own TTL expires.
        self._consumed = {}

    def _emit(self, level, msg):
        try:
            self._log(level, msg)
        except Exception:
            pass

    def all(self):
        return [dict(p) for p in self._store.values()]

    def arm(self, pending):
        """Arm a pending (dedupe by direction+trigger within $0.50;
        refuse when the direction already holds 2 or the book holds
        4). Returns the stored pending, or None when refused."""
        if not isinstance(pending, dict):
            return None
        try:
            direction = str(pending.get("direction", "")).upper()
            trigger = float(pending.get("trigger", 0.0) or 0.0)
        except Exception:
            return None
        if direction not in ("BUY", "SELL") or trigger <= 0:
            return None
        # V21.3 Rule 4c — a consumed (direction, trigger) cannot re-arm
        # until its TTL expires (the Dec 9 live release fired 4x on
        # the same trigger because the pending was never consumed).
        # The candidate's armed_ts is the current cycle time (set by
        # arm_candidates); fall back to the wall clock when absent.
        try:
            _now = float(pending.get("armed_ts", 0.0) or 0.0)
        except Exception:
            _now = 0.0
        if _now <= 0:
            try:
                _now = float(time.time())
            except Exception:
                _now = 0.0
        for _ck in [k for k, _exp in self._consumed.items() if _now >= _exp]:
            del self._consumed[_ck]
        if self.is_consumed(direction, trigger, now=_now):
            self._emit("info", "[V21.3 CONSUMED] %s @ $%.2f refused: released already, re-arm blocked until TTL expires" % (
                direction, trigger))
            return None
        for p in list(self._store.values()):
            if str(p.get("direction")) == direction and abs(float(p.get("trigger", 0.0) or 0.0) - trigger) <= 0.50:
                return p
        n_dir = sum(1 for p in self._store.values() if str(p.get("direction")) == direction)
        if n_dir >= V21_MAX_PER_DIRECTION:
            self._emit("info", "[V21 ARM BLOCK] %s @ $%.2f refused: direction already holds %d pendings" % (
                direction, trigger, n_dir))
            return None
        if len(self._store) >= V21_MAX_PENDINGS:
            self._emit("info", "[V21 ARM BLOCK] %s @ $%.2f refused: book full (%d pendings)" % (
                direction, trigger, len(self._store)))
            return None
        key = "%s:%.2f" % (direction, trigger)
        p = dict(pending)
        self._store[key] = p
        self._emit("info", "[V21 PENDING ARMED] %s trigger $%.2f (%s, %s, tier %s) TTL %.0fs — %s" % (
            direction, trigger, str(p.get("level_kind", "?")),
            str(p.get("level_tf", "?")), str(p.get("tier", "?")),
            float(p.get("ttl_seconds", 0.0) or 0.0),
            str(p.get("reason", ""))))
        return p

    def expire(self, now=None):
        """Cancel expired pendings (TTL by level TF). Returns the
        expired list; each expiry is logged with its age."""
        ts = float(now if now is not None else time.time())
        expired = []
        # V21.3 Rule 4c — prune consumed records past their TTL.
        for _ck in [k for k, _exp in self._consumed.items() if ts >= _exp]:
            del self._consumed[_ck]
        for key in list(self._store.keys()):
            p = self._store.get(key)
            if not isinstance(p, dict):
                del self._store[key]
                continue
            try:
                age = ts - float(p.get("armed_ts", 0.0) or 0.0)
                ttl = float(p.get("ttl_seconds", 0.0) or 0.0)
            except Exception:
                age, ttl = 0.0, 0.0
            if ttl > 0 and age >= ttl:
                expired.append(dict(p))
                self._emit("info", "[V21 PENDING EXPIRED] %s trigger $%.2f (%s) expired after %.0fs unreleased." % (
                    str(p.get("direction", "?")), float(p.get("trigger", 0.0) or 0.0),
                    str(p.get("level_kind", "?")), age))
                del self._store[key]
        return expired

    def remove(self, pending):
        try:
            key = "%s:%.2f" % (str(pending.get("direction", "")).upper(),
                               float(pending.get("trigger", 0.0) or 0.0))
        except Exception:
            return False
        if key in self._store:
            del self._store[key]
            return True
        return False

    def consume(self, pending, now=None):
        """V21.3 Rule 4c: remove a RELEASED pending AND record it as
        consumed (direction, trigger) until its own TTL expires, so
        the same level cannot re-arm and re-release in the next
        cycle. Returns True when a pending was consumed."""
        try:
            direction = str(pending.get("direction", "")).upper()
            trigger = float(pending.get("trigger", 0.0) or 0.0)
            ttl = float(pending.get("ttl_seconds", 0.0) or 0.0)
        except Exception:
            return False
        if direction not in ("BUY", "SELL") or trigger <= 0:
            return False
        removed = self.remove(pending)
        if not removed:
            return False
        ts = float(now if now is not None else time.time())
        if ttl <= 0:
            ttl = 3600.0
        key = "%s:%.2f" % (direction, trigger)
        self._consumed[key] = ts + ttl
        self._emit("info", "[V21.3 CONSUMED] %s @ $%.2f released; re-arm blocked for %.0fs" % (
            direction, trigger, ttl))
        return True

    def is_consumed(self, direction, trigger, now=None):
        """True when (direction, trigger) is still inside its consumed
        window (within $0.50, the same tolerance as the arm dedupe)."""
        try:
            d = str(direction or "").upper()
            t = float(trigger or 0.0)
        except Exception:
            return False
        ts = float(now if now is not None else time.time())
        for _ck, _exp in self._consumed.items():
            try:
                _cd, _ct = _ck.split(":")
                if _cd == d and abs(float(_ct) - t) <= 0.50 and ts < _exp:
                    return True
            except Exception:
                continue
        return False


# ---------------------------------------------------------------------------
# Layer 4 — deception: invalidate levels, never chase a fake break
# ---------------------------------------------------------------------------

def _v211_swing_is_live(idx, level, n_closed, atr_tf, current_price,
                        max_age_bars):
    """V21.1 recency rule for ONE swing / level: live only when the
    swing formed within the last `max_age_bars` closed candles AND
    the level sits within max(3x ATR(TF), $15.00) of the current
    price. `current_price=None` disables the distance half (the V21
    fixtures call without a price, so they behave exactly as in
    V21); the age half always applies. False on any unreadable
    input — a level that cannot be placed is never trusted."""
    try:
        i = int(idx)
    except Exception:
        return False
    if i < 0:
        return False
    try:
        n = int(n_closed)
    except Exception:
        return False
    if max_age_bars is not None:
        try:
            if i < n - int(max_age_bars):
                return False
        except Exception:
            return False
    if current_price is None:
        return True
    try:
        px = float(current_price)
        lvl = float(level)
        a = float(atr_tf or 0.0)
    except Exception:
        return False
    if px <= 0 or lvl <= 0:
        return False
    return abs(lvl - px) <= max(V21_SWING_MAX_DIST_ATR * a,
                                V21_SWING_MAX_DIST_USD)


def deception_scan(candles_by_tf, states, atr_m15, current_price=None,
                   max_swing_age_bars=V21_SWING_LOOKBACK_BARS):
    """Scan all TF states for deception footprints. Returns:
      {"grabs": [...], "fake_bos": [...], "pools": [...],
       "invalid_levels": [prices...]}
    - grabs: liquidity grabs (wick beyond swing + close back inside).
    - fake_bos: BOS events that are fake (weak close, or price back
      inside within 2 candles).
    - pools: equal highs/lows (liquidity resting above/below).
    - invalid_levels: every grabbed / faked level price — the arm
      step must skip candidates within tolerance of these (a fake
      break is never chased, and a grabbed level is not traded
      until it is reclaimed by a genuine strong close).

    V21.1 — RECENT SWINGS ONLY: a swing / BOS event / pool is
    evaluated only when it is live (see _v211_swing_is_live):
    formed within the last `max_swing_age_bars` closed candles of
    its TF AND within max(3x ATR(TF), $15.00) of `current_price`
    (the distance half is skipped when current_price is None, so
    the V21 fixtures — which pass no price — behave exactly as in
    V21). Stale levels produce NO grabs, NO fake-BOS entries, NO
    pools and NO invalid levels. The pure helpers
    (detect_liquidity_grab, is_fake_bos, find_liquidity_pools) are
    UNCHANGED — only the set of inputs handed to them is filtered,
    so near-price behaviour is identical to V21."""
    tol = sr_tolerance(atr_m15)
    grabs = []
    fake = []
    pools = []
    invalid = []
    for tf, candles in (candles_by_tf or {}).items():
        st = (states or {}).get(tf) or {}
        try:
            a = float(st.get("atr", 0.0) or 0.0)
        except Exception:
            a = 0.0
        closed = closed_candles(candles)
        n_closed = len(closed)
        swings = st.get("swings") or []
        live_swings = [s for s in swings
                       if _v211_swing_is_live(s.get("idx"), s.get("price"),
                                              n_closed, a, current_price,
                                              max_swing_age_bars)]
        for g in detect_liquidity_grab(candles, live_swings):
            g = dict(g)
            g["tf"] = tf
            grabs.append(g)
            invalid.append(float(g["level"]))
        for ev_key in ("last_bos", "last_choch"):
            ev = st.get(ev_key) or {}
            if not isinstance(ev, dict) or not ev:
                continue
            try:
                ev_lvl = float(ev.get("level", 0.0) or 0.0)
                ev_idx = int(ev.get("idx", -1))
            except Exception:
                continue
            if not _v211_swing_is_live(ev_idx, ev_lvl, n_closed, a,
                                       current_price, max_swing_age_bars):
                continue
            if is_fake_bos(candles, ev, a):
                f = dict(ev)
                f["tf"] = tf
                f["why"] = "fake_bos"
                fake.append(f)
                invalid.append(ev_lvl)
        for p in find_liquidity_pools(candles, tol):
            if current_price is not None:
                try:
                    if abs(float(p.get("price", 0.0) or 0.0) - float(current_price)) > max(
                            V21_SWING_MAX_DIST_ATR * a, V21_SWING_MAX_DIST_USD):
                        continue
                except Exception:
                    continue
            p = dict(p)
            p["tf"] = tf
            pools.append(p)
    # dedupe invalid levels within tolerance
    ded = []
    for px in invalid:
        if px and not any(abs(px - q) <= tol for q in ded):
            ded.append(round(float(px), 2))
    return {"grabs": grabs, "fake_bos": fake, "pools": pools,
            "invalid_levels": ded}


# ---------------------------------------------------------------------------
# V21.1 — deception logging: dedupe + one summary line per cycle
# ---------------------------------------------------------------------------

class V21DeceptionLog:
    """Cycle-scoped deception logging (V21.1).

    The V21 engine logged EVERY deception event every cycle via a
    per-key 60 s throttle — but every historical swing is a DISTINCT
    key, so a 1,000-bar M1 history produced ~150 LIQ GRAB lines in
    one second at startup (1,168 lines in one live journal window),
    drowning the PENDING ARMED / RELEASED lines. This class bounds
    the volume WITHOUT changing any trading decision:
      - an event key (kind, tf, side, level) logs at most once per
        V21_DECEPTION_LOG_TTL_SECONDS (1 h); a repeat logs NOTHING;
      - at most V21_DECEPTION_MAX_LINES_PER_CYCLE (5) individual
        lines are emitted per cycle (grabs first, then fake BOS,
        then pools); the rest are counted in the summary;
      - every cycle emits ONE [V21 DECEPTION SUMMARY] line with
        the counts (the engine formats it from summary()).
    The class never touches invalidation or arming: it only decides
    WHAT IS LOGGED from an already-computed deception_scan result.
    It never raises (a bad event is skipped, never stored)."""

    def __init__(self, ttl_seconds=V21_DECEPTION_LOG_TTL_SECONDS,
                 max_lines=V21_DECEPTION_MAX_LINES_PER_CYCLE):
        try:
            self._ttl = float(ttl_seconds or 0.0)
        except Exception:
            self._ttl = 3600.0
        if self._ttl <= 0:
            self._ttl = 3600.0
        try:
            self._max = int(max_lines or 0)
        except Exception:
            self._max = 5
        if self._max <= 0:
            self._max = 5
        self._seen = {}  # (kind, tf, side, level) -> ts of last log

    def _prune(self, now):
        try:
            for k in [k for k, t in self._seen.items()
                      if now - t >= self._ttl]:
                del self._seen[k]
        except Exception:
            pass

    def _is_new(self, key, now):
        try:
            last = self._seen.get(key)
        except Exception:
            last = None
        if last is None:
            return True
        try:
            return (float(now) - float(last)) >= self._ttl
        except Exception:
            return True

    def emit(self, dec, now=None):
        """Take a deception_scan result and return (lines, summary).
        `lines` is a list of (level, message) tuples — at most
        max_lines, only NEW events (kind, tf, side, level not seen
        within TTL). `summary` counts the cycle: new_* (events seen
        for the first time this cycle, whether or not they got an
        individual line), logged (the number of individual lines
        returned), suppressed (events already seen within TTL),
        total_* (everything detected). `dec` is never mutated.
        Safe to call with None / {} / bad types — returns ([],
        zero summary)."""
        ts = float(now if now is not None else time.time())
        zero = {"new_grabs": 0, "new_fake_bos": 0, "new_pools": 0,
                "logged": 0, "suppressed": 0,
                "total_grabs": 0, "total_fake_bos": 0, "total_pools": 0}
        if not isinstance(dec, dict):
            return ([], dict(zero))
        self._prune(ts)
        grabs = dec.get("grabs") or []
        fake = dec.get("fake_bos") or []
        pools = dec.get("pools") or []
        if not isinstance(grabs, list):
            grabs = []
        if not isinstance(fake, list):
            fake = []
        if not isinstance(pools, list):
            pools = []
        summary = dict(zero)
        summary["total_grabs"] = len(grabs)
        summary["total_fake_bos"] = len(fake)
        summary["total_pools"] = len(pools)
        lines = []

        def _key(kind, tf, side, level):
            try:
                return (str(kind), str(tf), str(side), round(float(level), 2))
            except Exception:
                return None

        def _take(kind, tf, side, level, msg_level, msg):
            k = _key(kind, tf, side, level)
            if k is None:
                return
            if not self._is_new(k, ts):
                summary["suppressed"] += 1
                return
            # new event: count it, remember it, emit a line if budget left
            if kind == "GRAB":
                summary["new_grabs"] += 1
            elif kind == "FAKE_BOS":
                summary["new_fake_bos"] += 1
            else:
                summary["new_pools"] += 1
            self._seen[k] = ts
            if len(lines) < self._max:
                lines.append((msg_level, msg))
                summary["logged"] += 1

        for g in grabs:
            if not isinstance(g, dict):
                continue
            try:
                lvl = float(g.get("level", 0.0) or 0.0)
            except Exception:
                continue
            _take("GRAB", g.get("tf", "?"), g.get("kind", "?"), lvl, "warning",
                  "[V21 LIQ GRAB] %s %s swept $%.2f (wick beyond, close back inside) — level invalidated, break NOT chased" % (
                      str(g.get("tf", "?")), str(g.get("kind", "?")), lvl))
        for f in fake:
            if not isinstance(f, dict):
                continue
            try:
                lvl = float(f.get("level", 0.0) or 0.0)
            except Exception:
                continue
            _take("FAKE_BOS", f.get("tf", "?"), f.get("direction", "?"), lvl, "warning",
                  "[V21 FAKE BOS] %s %s break @ $%.2f is fake (weak close or back inside) — level invalidated" % (
                      str(f.get("tf", "?")), str(f.get("direction", "?")), lvl))
        for p in pools:
            if not isinstance(p, dict):
                continue
            try:
                lvl = float(p.get("price", 0.0) or 0.0)
                cnt = int(p.get("count", 0) or 0)
            except Exception:
                continue
            _take("POOL", p.get("tf", "?"), p.get("kind", "?"), lvl, "info",
                  "[V21 LIQ POOL] %s %s liquidity $%.2f (x%d equal extremes) — expect a grab before the real move" % (
                      str(p.get("tf", "?")), str(p.get("kind", "?")), lvl, cnt))
        return (lines, summary)


# ---------------------------------------------------------------------------
# V21.3 — shared invalidation (Rule 2) + CHoCH confirmation (Rule 3)
# ---------------------------------------------------------------------------

def invalidated_level_entries(dec, now=None):
    """Direction-tagged invalidated levels from a deception_scan
    result (V21.3 Rule 2). Returns [(direction, level, expires_ts)]:
      - a liquidity grab at a swing HIGH (BSL — buy-side stops swept
        above the high, close back inside) invalidates BUY entries
        near that level: the upward break was the fake one.
      - a grab at a swing LOW (SSL) invalidates SELL entries.
      - a fake BOS invalidates the direction of the faked break
        (the event carries its own "direction").
    The price-only `invalid_levels` list from deception_scan is
    unchanged (the arm step still uses it). This is the DIRECTED
    form the engine needs so a BUY may still trade near a level
    that only invalidated SELL, and vice versa. Entries expire
    after V21_DECEPTION_LOG_TTL_SECONDS (1 h, same as the deception
    dedupe). Safe on None / bad input — returns []."""
    try:
        ts = float(now if now is not None else time.time())
    except Exception:
        ts = 0.0
    try:
        ttl = float(V21_DECEPTION_LOG_TTL_SECONDS or 3600.0)
    except Exception:
        ttl = 3600.0
    if ttl <= 0:
        ttl = 3600.0
    out = []
    if not isinstance(dec, dict):
        return out
    for g in (dec.get("grabs") or []):
        if not isinstance(g, dict):
            continue
        try:
            lvl = float(g.get("level", 0.0) or 0.0)
        except Exception:
            continue
        if lvl <= 0:
            continue
        kind = str(g.get("kind", "") or "").upper()
        if kind == "BSL":
            out.append(("BUY", lvl, ts + ttl))
        elif kind == "SSL":
            out.append(("SELL", lvl, ts + ttl))
    for f in (dec.get("fake_bos") or []):
        if not isinstance(f, dict):
            continue
        try:
            lvl = float(f.get("level", 0.0) or 0.0)
        except Exception:
            continue
        if lvl <= 0:
            continue
        d = str(f.get("direction", "") or "").upper()
        if d in ("BUY", "SELL"):
            out.append((d, lvl, ts + ttl))
    return out


def is_invalidated(direction, price, entries, atr_m15, now=None):
    """True when `price` sits within the ARM tolerance of a
    V21-invalidated level FOR THAT DIRECTION (V21.3 Rule 2).
    The tolerance is the arm tolerance — max($2.00, 0.50 x ATR_M15)
    — so an entry "on" an invalidated level is refused with the same
    width the arm step uses. Expired entries (TTL 1 h) are ignored.
    Any unreadable input fails OPEN (returns False) — invalidation
    is a veto, never a crash; the engine logs the refusal when this
    returns True."""
    try:
        d = str(direction or "").upper()
        p = float(price or 0.0)
        tol = arm_tolerance(atr_m15)
    except Exception:
        return False
    if d not in ("BUY", "SELL") or p <= 0:
        return False
    try:
        ts = float(now if now is not None else time.time())
    except Exception:
        ts = 0.0
    if not entries:
        return False
    try:
        for _ent in entries:
            if not isinstance(_ent, (tuple, list)) or len(_ent) < 3:
                continue
            try:
                _d, _lvl, _exp = str(_ent[0]).upper(), float(_ent[1]), float(_ent[2])
            except Exception:
                continue
            if _d != d or _lvl <= 0:
                continue
            if _exp > 0 and ts > _exp:
                continue
            if abs(_lvl - p) <= tol:
                return True
    except Exception:
        return False
    return False


class V21ChoCHTracker:
    """Last-CHoCH-per-direction tracker (V21.3 Rule 3).

    `structure_state` already returns the most recent BOS/CHoCH
    events, but WITHOUT timestamps, so the engine cannot tell a
    fresh M15 CHoCH from one that happened hours ago. This class
    watches each cycle's states dict and remembers when each
    direction last saw a CHoCH (keyed by (tf, direction, level, idx)
    so the same event is not re-stamped every cycle). A flip into a
    new direction is allowed only while the tracker's
    `confirmed(direction, max_age_seconds, now)` is True for an M15
    CHoCH — a 5-second signal alone is never confirmation.

    The tracker never raises and never mutates the states dict."""

    def __init__(self, tf="M15", max_age_seconds=V21_CHOCH_CONFIRM_MAX_AGE_SECONDS):
        self._tf = str(tf or "M15")
        self._max_age = float(max_age_seconds or 3600.0)
        if self._max_age <= 0:
            self._max_age = 3600.0
        self._seen = {}    # (direction, level, idx) -> ts
        self._last = {}    # direction -> ts of most recent CHoCH

    def observe(self, states, now=None):
        """Feed one cycle's states dict. Records the M15 last_choch
        event when it is a NEW event (new idx/level for that
        direction); re-observing the same event does not move the
        timestamp."""
        try:
            ts = float(now if now is not None else time.time())
        except Exception:
            return
        if not isinstance(states, dict):
            return
        st = states.get(self._tf) or {}
        if not isinstance(st, dict):
            return
        ev = st.get("last_choch") or {}
        if not isinstance(ev, dict) or not ev:
            return
        try:
            d = str(ev.get("direction", "") or "").upper()
            lvl = float(ev.get("level", 0.0) or 0.0)
            idx = int(ev.get("idx", -1))
        except Exception:
            return
        if d not in ("BUY", "SELL") or lvl <= 0 or idx < 0:
            return
        key = (d, round(lvl, 2), idx)
        if key in self._seen:
            return
        self._seen[key] = ts
        self._last[d] = ts

    def confirmed(self, direction, max_age_seconds=None, now=None):
        """True when a CHoCH in `direction` was observed within
        `max_age_seconds` (default: the tracker max age, 1 h)."""
        try:
            d = str(direction or "").upper()
            ts = float(now if now is not None else time.time())
            age = float(max_age_seconds if max_age_seconds is not None
                        else self._max_age)
        except Exception:
            return False
        if d not in ("BUY", "SELL") or age <= 0:
            return False
        last = self._last.get(d)
        if last is None:
            return False
        try:
            return 0.0 <= (ts - float(last)) <= age
        except Exception:
            return False

    def last_ts(self, direction):
        """Timestamp of the most recent CHoCH in `direction`, or None."""
        try:
            return self._last.get(str(direction or "").upper())
        except Exception:
            return None
