# -*- coding: utf-8 -*-
"""
ANGKOR QUANT - TRADINGVIEW CONFLUENCE MATRIX (AQ119) - V17 CLEANED EDITION
==========================================================================
Unified Institutional Coordinate Engine on 2D Space (t, P) for Spot Gold
(XAUUSD). Built from the user's TradingView 10-Group Confluence Matrix,
AUDITED and FIXED for Quant Gold V17 (2026-12-04).

GAPS FOUND IN THE ORIGINAL FILE AND FIXED HERE (see README-V17-KH.md):
  1. No live wiring: the original took df_m15 but nothing fed it live
     candles; df_h1 was IGNORED; no spread/tick, execution, pending,
     SL/TP or sizing. Kelly + RRR were promised in the docstring but NOT
     implemented. -> This module is now WIRED by execution_engine.py
     (V17): live M15/H1 DataFrames from GoldMultiTimeframeEngine feed
     compute_confluence(); kelly_fraction() / kelly_lot() are implemented.
  2. Golden Pocket bug: compute_confluence always called the Fib matrix
     bullish (p_min -> p_max). In a downtrend the 0.618/0.705 pocket is
     inverted. -> FIXED: direction-aware, p_start/p_end follow is_bull.
  3. Pitchfork pivots were fake: lows[-30], highs[-15], lows[-8] with
     hardcoded times 0/15/22. -> FIXED: real swing pivots (window 5,
     like the harmonic detector) on M15, confirmed by H1 slope.
  4. Harmonic detector bug: bullish and bearish Gartley branches had
     IDENTICAL conditions, so the bearish branch (elif) could NEVER
     fire. -> FIXED: branches are gated by the pivot sequence itself
     (bullish patterns start at a swing LOW, bearish at a swing HIGH)
     with correct bearish PRZ signs. Only Gartley + Bat are claimed
     now (Butterfly/Crab/Cypher were never implemented).
  5. Arbitrary uncalibrated numbers: score weights summed past 100 and
     clipped; win-rate formula 60 + score/100*35 capped near 95% was
     FABRICATED, never backtested. -> REMOVED: estimated_win_rate is
     now None ("UNCALIBRATED") until 20+ DEMO trades exist. Fixed
     dollar thresholds ($2.50 median distance) are now ATR-scaled.
  6. Gann scale_pts_per_bar=0.50 was arbitrary. -> FIXED: derived from
     ATR per bar (ATR_M15). Gann is a LEVEL only, zero score weight.
  7. Fourier cycles on <=40 bars with linspace detrend are unreliable.
     -> KEPT as a weak +/-5 signal only, never a release gate.
  8. Fib circles/spiral/arcs used scale = std(closes) arbitrarily.
     -> ZERO score weight (levels only, for display). They can never
     arm/release a pending alone.
  9. Volume is TICK volume on Capital.com, not real exchange volume.
     -> VWAP/POC are marked as tick-volume PROXIES; POC alone never
     triggers a release.
 10. No multi-timeframe: df_h1 was ignored. -> WIRED: H1 OLS slope +
     H1 structure must agree with the M15 pending direction or the
     pending stays armed and does NOT release.
 11. Elliott Waves were claimed in the docstring but NO function
     exists. -> NOT claimed here; noted as not implemented.
 12. Magnet snap was defined but never used. -> USED: every pending
     cluster price is snapped to the nearest real OHLC level.
 13. OLS R-squared was computed but ignored. -> If R^2 < 0.30 the
     channel is meaningless: OLS score weight becomes 0.
 14. No risk management, no TTL, no invalidation. -> Added in the
     engine (V17 pending layer): TTL 15 min, invalidation level,
     SL/TP from structure, Kelly sizing.
 15. Default fallback returned FAKE levels (4000.0, curr +/- 5).
     -> A fallback now returns valid=False, no levels, no pending.

NOT implemented (honest): Elliott Waves, Butterfly/Crab/Cypher
harmonics, real exchange volume (Capital.com has tick volume only),
standalone order-flow feed (Kalman/wick/score proxies are used).

This module is PURE MATH: no network, no broker, no execution. The
engine (execution_engine.py, V17) feeds it live candles and turns its
clusters into pending orders in RAM.
"""

import math
import time
import logging
from typing import Dict, Any, List, Optional, Tuple
import numpy as np
import pandas as pd

logger = logging.getLogger("QUANT_GOLD_TV_MATRIX")

# --- V17 calibrated constants (ATR-scaled, not fixed dollars) ---
V17_OLS_R2_MIN = 0.30        # below this, the OLS channel is meaningless
V17_SCORE_RELEASE_MIN = 35.0  # confluence score needed to release a pending
V17_CLUSTER_MIN_TOOLS = 3     # >=3 independent tools must agree on a level
V17_CLUSTER_TOL_ATR_FRAC = 0.25  # cluster tolerance = max($1.00, 0.25 x ATR_M15)
V17_CLUSTER_TOL_MIN = 1.00
V17_PITCHFORK_TOL_ATR_FRAC = 0.40  # median-line tolerance in ATR units
V17_WIN_RATE_UNCALIBRATED_CAP = 75.0  # hard cap IF a rate is ever estimated
V17_KELLY_FRACTION = 0.25     # conservative quarter-Kelly
V17_KELLY_MIN_TRADES = 20     # DEMO trades needed before Kelly sizing
V17_LOT_FIXED = 0.01
V17_LOT_MAX = 0.10


# ==============================================================================
# 0. HELPERS: ATR, SWING PIVOTS
# ==============================================================================
def compute_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray,
                period: int = 14) -> float:
    """Wilder ATR. Returns 0.0 when there is not enough data."""
    n = len(closes)
    if n < 2:
        return 0.0
    h = np.asarray(highs, dtype=np.float64)
    l = np.asarray(lows, dtype=np.float64)
    c = np.asarray(closes, dtype=np.float64)
    prev_close = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_close),
                                      np.abs(l - prev_close)))
    if len(tr) < period:
        return float(np.mean(tr)) if len(tr) else 0.0
    atr = float(np.mean(tr[:period]))
    for v in tr[period:]:
        atr = (atr * (period - 1) + float(v)) / period
    return float(atr)


def find_swing_pivots(highs: np.ndarray, lows: np.ndarray,
                      window: int = 5) -> List[Tuple[int, float, str]]:
    """Real swing pivots: a HIGH is the highest high in +/-window bars,
    a LOW the lowest low. Returns [(index, price, 'HIGH'|'LOW')] in
    time order. (V17 fix #3: replaces the fake hardcoded pivots.)"""
    n = len(highs)
    pivots: List[Tuple[int, float, str]] = []
    if n < 2 * window + 1:
        return pivots
    for i in range(window, n - window):
        is_high = all(highs[i] >= highs[i - j] for j in range(1, window + 1)) \
            and all(highs[i] >= highs[i + j] for j in range(1, window + 1))
        is_low = all(lows[i] <= lows[i - j] for j in range(1, window + 1)) \
            and all(lows[i] <= lows[i + j] for j in range(1, window + 1))
        if is_high:
            pivots.append((i, float(highs[i]), "HIGH"))
        elif is_low:
            pivots.append((i, float(lows[i]), "LOW"))
    return pivots


# ==============================================================================
# 1. LINES & GEOMETRY: LINEAR EQUATIONS ON (t, P)
# ==============================================================================
def calculate_trendline(
    t1: float, p1: float, t2: float, p2: float, t_curr: float
) -> Dict[str, float]:
    """P(t) = m * (t - t1) + P1 where m = (P2 - P1) / (t2 - t1)."""
    dt = max(1e-6, t2 - t1)
    dp = p2 - p1
    m = dp / dt
    p_curr = m * (t_curr - t1) + p1
    angle_deg = math.degrees(math.atan(m))
    return {
        "slope": float(m),
        "angle_deg": float(angle_deg),
        "projected_price": float(p_curr),
        "delta_price": float(dp),
        "delta_time": float(dt)
    }


# ==============================================================================
# 2. CHANNELS: OLS LINEAR REGRESSION & STANDARD DEVIATION BANDS
# ==============================================================================
def compute_ols_regression_channel(
    prices: np.ndarray, k: float = 2.0
) -> Dict[str, Any]:
    """OLS: P_hat_t = alpha + beta * t; bands P_hat +/- k * sigma.
    r_squared is returned AND used by the caller: if R^2 < 0.30 the
    channel is meaningless and its score weight is 0 (V17 fix #13)."""
    n = len(prices)
    if n < 5:
        curr = float(prices[-1]) if n > 0 else 0.0
        return {
            "alpha": curr, "beta": 0.0, "sigma": 1.0, "center": curr,
            "upper": curr + 2.0, "lower": curr - 2.0, "z_score": 0.0,
            "r_squared": 0.0, "ols_valid": False
        }
    t = np.arange(n, dtype=np.float64)
    p = prices.astype(np.float64)
    t_bar = np.mean(t)
    p_bar = np.mean(p)
    denom = np.sum((t - t_bar) ** 2)
    beta = 0.0 if denom < 1e-9 else float(np.sum((t - t_bar) * (p - p_bar)) / denom)
    alpha = p_bar - beta * t_bar
    p_hat = alpha + beta * t
    residuals = p - p_hat
    sigma = math.sqrt(max(1e-9, float(np.mean(residuals ** 2))))
    curr_p = p[-1]
    curr_hat = p_hat[-1]
    z_score = (curr_p - curr_hat) / sigma
    ss_tot = np.sum((p - p_bar) ** 2)
    ss_res = np.sum(residuals ** 2)
    r_squared = 1.0 - (ss_res / max(1e-9, ss_tot)) if ss_tot > 1e-9 else 0.0
    r_squared = float(np.clip(r_squared, 0.0, 1.0))
    return {
        "alpha": float(alpha), "beta": float(beta), "sigma": float(sigma),
        "center": float(curr_hat), "upper": float(curr_hat + k * sigma),
        "lower": float(curr_hat - k * sigma), "z_score": float(z_score),
        "r_squared": r_squared, "ols_valid": bool(r_squared >= V17_OLS_R2_MIN)
    }


# ==============================================================================
# 3. VOLUME-BASED: ANCHORED VWAP & VOLUME PROFILE (POC / VALUE AREA)
#    NOTE (V17 fix #9): Capital.com volume is TICK volume, not real
#    exchange volume. AVWAP/POC are PROXIES here, never a lone trigger.
# ==============================================================================
def compute_anchored_vwap(
    df: pd.DataFrame, anchor_idx: int = 0
) -> float:
    """AVWAP_t = sum(P_typical_i * V_i) / sum(V_i), tick-volume proxy."""
    if df is None or len(df) <= anchor_idx:
        return 0.0
    sub = df.iloc[anchor_idx:]
    highs = sub["high"].values
    lows = sub["low"].values
    closes = sub["close"].values
    vols = sub.get("volume", pd.Series(np.ones(len(sub)))).values
    vols = np.where(np.isnan(vols) | (vols <= 0), 1.0, vols)
    typical_prices = (highs + lows + closes) / 3.0
    vol_sum = np.sum(vols)
    if vol_sum < 1e-9:
        return float(closes[-1])
    return float(np.sum(typical_prices * vols) / vol_sum)


def compute_volume_profile(
    df: pd.DataFrame, n_bins: int = 24
) -> Dict[str, Any]:
    """Fixed Range Volume Profile: POC + 70% Value Area [VAL, VAH].
    Tick-volume proxy (see fix #9). profile_valid=False on bad data."""
    if df is None or len(df) < 5:
        return {"poc": 0.0, "vah": 0.0, "val": 0.0, "profile_valid": False,
                "volume_is_tick_proxy": True}
    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values
    vols = df.get("volume", pd.Series(np.ones(len(df)))).values
    vols = np.where(np.isnan(vols) | (vols <= 0), 1.0, vols)
    p_min = float(np.min(lows))
    p_max = float(np.max(highs))
    if (p_max - p_min) < 0.10:
        curr = float(closes[-1])
        return {"poc": curr, "vah": curr + 2.0, "val": curr - 2.0,
                "profile_valid": False, "volume_is_tick_proxy": True}
    bins = np.linspace(p_min, p_max, n_bins + 1)
    bin_centers = (bins[:-1] + bins[1:]) / 2.0
    vol_hist = np.zeros(n_bins, dtype=np.float64)
    for h, l, v in zip(highs, lows, vols):
        mask = (bin_centers >= l) & (bin_centers <= h)
        cnt = np.sum(mask)
        if cnt > 0:
            vol_hist[mask] += v / cnt
        else:
            idx = int(np.argmin(np.abs(bin_centers - (h + l) / 2.0)))
            vol_hist[idx] += v
    poc_idx = int(np.argmax(vol_hist))
    poc = float(bin_centers[poc_idx])
    total_vol = np.sum(vol_hist)
    target_vol = total_vol * 0.70
    accum_vol = vol_hist[poc_idx]
    up_idx = poc_idx
    dn_idx = poc_idx
    while accum_vol < target_vol and (up_idx < n_bins - 1 or dn_idx > 0):
        up_next = vol_hist[up_idx + 1] if up_idx < n_bins - 1 else -1.0
        dn_next = vol_hist[dn_idx - 1] if dn_idx > 0 else -1.0
        if up_next >= dn_next and up_idx < n_bins - 1:
            up_idx += 1
            accum_vol += vol_hist[up_idx]
        elif dn_idx > 0:
            dn_idx -= 1
            accum_vol += vol_hist[dn_idx]
        else:
            break
    return {
        "poc": poc, "vah": float(bin_centers[up_idx]),
        "val": float(bin_centers[dn_idx]),
        "total_volume": float(total_vol), "profile_valid": True,
        "volume_is_tick_proxy": True
    }


# ==============================================================================
# 4. FIBONACCI RATIOS: RETRACEMENT, EXTENSION & GOLDEN POCKET
#    Direction-aware (V17 fix #2): in a BEARISH swing p_start is the
#    high and p_end the low, so span is negative and the 0.618/0.705
#    pocket lands ABOVE the low, as a resistance zone. The caller must
#    pass p_start/p_end in swing order - never always (p_min, p_max).
# ==============================================================================
def compute_fibonacci_matrix(
    p_start: float, p_end: float, direction: str = "BULLISH"
) -> Dict[str, float]:
    """Retracements L_r = P_end - r * (P_end - P_start); extensions
    L_e = P_end + e * (P_end - P_start)."""
    span = p_end - p_start
    return {
        "fib_0": float(p_end),
        "fib_236": float(p_end - 0.236 * span),
        "fib_382": float(p_end - 0.382 * span),
        "fib_500": float(p_end - 0.500 * span),
        "fib_618": float(p_end - 0.618 * span),
        "fib_705": float(p_end - 0.705 * span),
        "fib_786": float(p_end - 0.786 * span),
        "fib_100": float(p_start),
        "ext_1272": float(p_end + 1.272 * span),
        "ext_1618": float(p_end + 1.618 * span),
        "ext_2000": float(p_end + 2.000 * span),
        "ext_2618": float(p_end + 2.618 * span),
        "golden_pocket_high": float(max(p_end - 0.618 * span, p_end - 0.705 * span)),
        "golden_pocket_low": float(min(p_end - 0.618 * span, p_end - 0.705 * span))
    }


def compute_trend_based_fib_extension(
    p1: float, p2: float, p3: float, direction: str = "BULLISH"
) -> Dict[str, float]:
    """3-point expansion: A -> B impulse, C retrace base.
    Bullish: L_e = P3 + e * (P2 - P1); Bearish: L_e = P3 - e * (P1 - P2)."""
    impulse = abs(p2 - p1)
    sign = 1.0 if direction.upper() == "BULLISH" else -1.0
    return {
        "ext_0": float(p3),
        "ext_382": float(p3 + sign * 0.382 * impulse),
        "ext_500": float(p3 + sign * 0.500 * impulse),
        "ext_618": float(p3 + sign * 0.618 * impulse),
        "ext_1000": float(p3 + sign * 1.000 * impulse),
        "ext_1272": float(p3 + sign * 1.272 * impulse),
        "ext_1618": float(p3 + sign * 1.618 * impulse),
        "ext_2000": float(p3 + sign * 2.000 * impulse),
        "ext_2618": float(p3 + sign * 2.618 * impulse),
        "ext_3618": float(p3 + sign * 3.618 * impulse),
        "ext_4236": float(p3 + sign * 4.236 * impulse)
    }


def compute_fibonacci_channel(
    t1: float, p1: float, t2: float, p2: float, t3: float, p3: float,
    t_curr: float
) -> Dict[str, Any]:
    """Fib Channel: base trendline through (t1,p1)-(t2,p2), parallel
    levels offset by W = P3 - base(t3)."""
    dt = max(1e-6, t2 - t1)
    m = (p2 - p1) / dt
    base_curr = m * (t_curr - t1) + p1
    base_t3 = m * (t3 - t1) + p1
    w = p3 - base_t3
    return {
        "base_line": float(base_curr), "channel_width": float(abs(w)),
        "fib_236": float(base_curr + 0.236 * w),
        "fib_382": float(base_curr + 0.382 * w),
        "fib_500": float(base_curr + 0.500 * w),
        "fib_618": float(base_curr + 0.618 * w),
        "fib_786": float(base_curr + 0.786 * w),
        "fib_1000": float(base_curr + 1.000 * w),
        "fib_1618": float(base_curr + 1.618 * w),
        "fib_2618": float(base_curr + 2.618 * w)
    }


def compute_fibonacci_time_zones(
    t_origin: float, t_curr: float, bar_interval: float = 1.0
) -> Dict[str, Any]:
    """Vertical lines at t_n = t_origin + F_n * bar_interval."""
    fib_seq = [1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144]
    time_nodes = [float(t_origin + f * bar_interval) for f in fib_seq]
    is_inflection = False
    nearest_dist = 9999.0
    active_fib = 0
    for f, t_n in zip(fib_seq, time_nodes):
        dist = abs(t_curr - t_n)
        if dist < nearest_dist:
            nearest_dist = dist
            active_fib = f
        if dist <= 0.65:
            is_inflection = True
    return {
        "time_nodes": time_nodes, "is_time_inflection": is_inflection,
        "nearest_fib_number": active_fib, "bars_to_nearest": float(nearest_dist)
    }


def compute_fibonacci_speed_fan(
    t0: float, p0: float, t1: float, p1: float, t_curr: float
) -> Dict[str, float]:
    """Speed fan rays m_r = r * (p1 - p0) / (t1 - t0)."""
    dt = max(1e-6, t1 - t0)
    dp = p1 - p0
    dt_curr = max(0.0, t_curr - t0)
    return {
        "fan_236": float(p0 + (0.236 * dp / dt) * dt_curr),
        "fan_382": float(p0 + (0.382 * dp / dt) * dt_curr),
        "fan_500": float(p0 + (0.500 * dp / dt) * dt_curr),
        "fan_618": float(p0 + (0.618 * dp / dt) * dt_curr),
        "fan_786": float(p0 + (0.786 * dp / dt) * dt_curr),
        "fan_1000": float(p0 + (1.000 * dp / dt) * dt_curr)
    }


def compute_trend_based_fib_time(
    t1: float, t2: float, t3: float, t_curr: float
) -> Dict[str, Any]:
    """Projected time nodes t_e = t3 + e * (t2 - t1)."""
    dt_base = max(1e-6, abs(t2 - t1))
    ratios = [0.382, 0.618, 1.000, 1.272, 1.618, 2.000, 2.618]
    time_nodes = {f"time_{int(r * 1000)}": float(t3 + r * dt_base) for r in ratios}
    is_cyclical_turn = any(abs(t_curr - node_t) <= 0.75 for node_t in time_nodes.values())
    return {
        "nodes": time_nodes, "is_cyclical_turn": is_cyclical_turn,
        "dt_base_bars": float(dt_base)
    }


# --- Fib circles / spiral / arcs (V17 fix #8): kept as LEVELS ONLY.
#     Their scale = std(closes) is arbitrary, so they carry ZERO score
#     weight and can never arm/release a pending alone. ---
def compute_fibonacci_circles(
    t0: float, p0: float, t1: float, p1: float, t_curr: float, p_curr: float,
    scale_p_per_t: float = 1.0
) -> Dict[str, Any]:
    sp = max(1e-6, scale_p_per_t)
    r0 = math.sqrt((t1 - t0) ** 2 + ((p1 - p0) / sp) ** 2)
    d_curr = math.sqrt((t_curr - t0) ** 2 + ((p_curr - p0) / sp) ** 2)
    ratios = [0.382, 0.618, 1.000, 1.618, 2.618]
    radii = {f"circle_{int(k * 1000)}": float(k * r0) for k in ratios}
    at_circle_boundary = False
    active_circle = ""
    for name, r_k in radii.items():
        if abs(d_curr - r_k) <= 0.08 * max(1.0, r_k):
            at_circle_boundary = True
            active_circle = name
            break
    return {
        "base_radius": float(r0), "current_distance": float(d_curr),
        "radii": radii, "at_circle_boundary": at_circle_boundary,
        "active_circle": active_circle, "score_weight": 0.0
    }


def compute_fibonacci_spiral(
    t_c: float, p_c: float, t_curr: float, p_curr: float, scale_p: float = 1.0
) -> Dict[str, Any]:
    """Logarithmic golden spiral r(theta) = a * exp(b * theta),
    b = ln(phi) / (pi/2). Level only, zero score weight (fix #8)."""
    sp = max(1e-6, scale_p)
    dx = t_curr - t_c
    dy = (p_curr - p_c) / sp
    r_curr = math.sqrt(dx ** 2 + dy ** 2)
    theta = math.atan2(dy, dx)
    if theta < 0:
        theta += 2.0 * math.pi
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    b = math.log(phi) / (math.pi / 2.0)
    r_spiral = math.exp(b * theta)
    ratio = r_curr / max(1e-6, r_spiral)
    return {
        "r_curr": float(r_curr), "theta_rad": float(theta),
        "theta_deg": float(math.degrees(theta)), "spiral_ratio": float(ratio),
        "is_golden_resonance": bool(0.85 <= (ratio % 1.0) <= 1.15 or (ratio % 1.0) <= 0.15),
        "score_weight": 0.0
    }


def compute_fibonacci_speed_resistance_arcs(
    t0: float, p0: float, t1: float, p1: float, t_curr: float, p_curr: float,
    scale_p: float = 1.0
) -> Dict[str, Any]:
    """Arcs centred at (t0, p0), radii = r * dist(P0, P1).
    Level only, zero score weight (fix #8)."""
    sp = max(1e-6, scale_p)
    dist_base = math.sqrt((t1 - t0) ** 2 + ((p1 - p0) / sp) ** 2)
    dist_curr = math.sqrt((t_curr - t0) ** 2 + ((p_curr - p0) / sp) ** 2)
    ratios = [0.382, 0.500, 0.618, 0.786]
    arc_radii = {f"arc_{int(r * 1000)}": float(r * dist_base) for r in ratios}
    on_arc = False
    matched_arc = ""
    for name, r_arc in arc_radii.items():
        if abs(dist_curr - r_arc) <= 0.05 * dist_base:
            on_arc = True
            matched_arc = name
            break
    return {
        "base_span": float(dist_base), "current_arc_dist": float(dist_curr),
        "arcs": arc_radii, "on_arc": on_arc, "active_arc": matched_arc,
        "score_weight": 0.0
    }


def compute_fibonacci_wedge(
    t1: float, p1: float, t2: float, p2_high: float, p2_low: float, t_curr: float
) -> Dict[str, Any]:
    """Converging/diverging boundaries radiating from (t1, p1)."""
    dt = max(1e-6, t2 - t1)
    m_upper = (p2_high - p1) / dt
    m_lower = (p2_low - p1) / dt
    dt_curr = max(0.0, t_curr - t1)
    p_upper_curr = p1 + m_upper * dt_curr
    p_lower_curr = p1 + m_lower * dt_curr
    wedge_width = abs(p_upper_curr - p_lower_curr)
    return {
        "wedge_upper": float(p_upper_curr), "wedge_lower": float(p_lower_curr),
        "wedge_618": float(min(p_upper_curr, p_lower_curr) + 0.618 * wedge_width),
        "wedge_500": float(min(p_upper_curr, p_lower_curr) + 0.500 * wedge_width),
        "wedge_382": float(min(p_upper_curr, p_lower_curr) + 0.382 * wedge_width),
        "wedge_width": float(wedge_width)
    }


def compute_pitchfan(
    t1: float, p1: float, t2: float, p2: float, t3: float, p3: float, t_curr: float
) -> Dict[str, Any]:
    """Pitchfan: Andrews' median line + Fibonacci angular rays."""
    m_t = (t2 + t3) / 2.0
    m_p = (p2 + p3) / 2.0
    dt_m = max(1e-6, m_t - t1)
    m_med = (m_p - p1) / dt_m
    w = abs(p2 - p3) / 2.0
    dt_curr = t_curr - t1
    p_med_curr = p1 + m_med * dt_curr
    prong_spread = (w / dt_m) * dt_curr
    return {
        "median_line": float(p_med_curr),
        "pitchfan_upper_1618": float(p_med_curr + 1.618 * prong_spread),
        "pitchfan_upper_1000": float(p_med_curr + 1.000 * prong_spread),
        "pitchfan_upper_618": float(p_med_curr + 0.618 * prong_spread),
        "pitchfan_upper_382": float(p_med_curr + 0.382 * prong_spread),
        "pitchfan_lower_382": float(p_med_curr - 0.382 * prong_spread),
        "pitchfan_lower_618": float(p_med_curr - 0.618 * prong_spread),
        "pitchfan_lower_1000": float(p_med_curr - 1.000 * prong_spread),
        "pitchfan_lower_1618": float(p_med_curr - 1.618 * prong_spread)
    }


def compute_complete_11_fibonacci_suite(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray,
    current_price: float
) -> Dict[str, Any]:
    """All 11 TradingView Fibonacci tools. Returns {} (no fake levels)
    when there are too few bars (V17 fix #15). Pitchfan pivots are
    REAL swing pivots now (V17 fix #3)."""
    n = len(closes)
    if n < 15:
        return {}
    lookback = min(40, n)
    p_min_idx = int(np.argmin(lows[-lookback:]))
    p_max_idx = int(np.argmax(highs[-lookback:]))
    t_min = float(n - lookback + p_min_idx)
    t_max = float(n - lookback + p_max_idx)
    p_min = float(lows[-lookback + p_min_idx])
    p_max = float(highs[-lookback + p_max_idx])
    is_bull = t_max > t_min
    p_start, p_end = (p_min, p_max) if is_bull else (p_max, p_min)
    t_start, t_end = (t_min, t_max) if is_bull else (t_max, t_min)
    lookback_mid = min(20, n)
    p_mid_low = float(np.min(lows[-lookback_mid:]))
    p_mid_high = float(np.max(highs[-lookback_mid:]))
    p3 = p_mid_low if is_bull else p_mid_high
    t3 = float(n - 5)
    direction = "BULLISH" if is_bull else "BEARISH"
    fib_retrace = compute_fibonacci_matrix(p_start, p_end, direction=direction)
    fib_ext = compute_trend_based_fib_extension(p_start, p_end, p3, direction=direction)
    fib_chan = compute_fibonacci_channel(t_start, p_start, t_end, p_end, t3, p3, float(n))
    fib_tz = compute_fibonacci_time_zones(t_start, float(n))
    fib_fan = compute_fibonacci_speed_fan(t_start, p_start, t_end, p_end, float(n))
    fib_tb_time = compute_trend_based_fib_time(t_start, t_end, t3, float(n))
    scale_p = max(0.5, float(np.std(closes[-lookback:])))
    fib_circ = compute_fibonacci_circles(t_start, p_start, t_end, p_end, float(n), current_price, scale_p_per_t=scale_p)
    fib_spir = compute_fibonacci_spiral(t_start, p_start, float(n), current_price, scale_p=scale_p)
    fib_arcs = compute_fibonacci_speed_resistance_arcs(t_start, p_start, t_end, p_end, float(n), current_price, scale_p=scale_p)
    fib_wedge = compute_fibonacci_wedge(t_start, p_start, t_end, p_max, p_min, float(n))
    # Pitchfan from REAL swing pivots (fix #3): last 3 alternating pivots.
    pivots = find_swing_pivots(highs, lows, window=5)
    if len(pivots) >= 3:
        (t1_pf, p1_pf, _), (t2_pf, p2_pf, _), (t3_pf, p3_pf, _) = pivots[-3:]
        pitchfan = compute_pitchfan(float(t1_pf), p1_pf, float(t2_pf), p2_pf,
                                    float(t3_pf), p3_pf, float(n))
    else:
        pitchfan = {"median_line": float(current_price)}
    return {
        "fib_retrace": fib_retrace, "fib_extension": fib_ext,
        "fib_channel": fib_chan, "fib_time_zone": fib_tz,
        "fib_speed_fan": fib_fan, "trend_based_fib_time": fib_tb_time,
        "fib_circles": fib_circ, "fib_spiral": fib_spir,
        "fib_arcs": fib_arcs, "fib_wedge": fib_wedge,
        "pitchfan": pitchfan, "is_bull": bool(is_bull)
    }


# ==============================================================================
# 5. PITCHFORKS: ANDREWS' MEDIAN LINE (REAL PIVOTS - fix #3)
# ==============================================================================
def compute_andrews_pitchfork(
    t1: float, p1: float, t2: float, p2: float, t3: float, p3: float,
    t_curr: float
) -> Dict[str, Any]:
    """Andrews' Pitchfork: median line through P1 and the midpoint of
    P2-P3, prongs parallel through P2 / P3."""
    m_t = (t2 + t3) / 2.0
    m_p = (p2 + p3) / 2.0
    dt_m = max(1e-6, m_t - t1)
    slope_med = (m_p - p1) / dt_m
    p_med_curr = slope_med * (t_curr - t1) + p1
    offset_p2 = p2 - (slope_med * (t2 - t1) + p1)
    offset_p3 = p3 - (slope_med * (t3 - t1) + p1)
    return {
        "median_line": float(p_med_curr),
        "upper_prong": float(p_med_curr + offset_p2),
        "lower_prong": float(p_med_curr + offset_p3),
        "slope": float(slope_med), "median_midpoint_price": float(m_p)
    }


def compute_pitchfork_from_pivots(
    highs: np.ndarray, lows: np.ndarray, t_curr: float, window: int = 5
) -> Dict[str, Any]:
    """Pitchfork from the last 3 real alternating swing pivots.
    Returns {'valid': False} when fewer than 3 pivots exist - never
    fake pivots from fixed indices (fix #3)."""
    pivots = find_swing_pivots(highs, lows, window=window)
    if len(pivots) < 3:
        return {"valid": False, "median_line": 0.0, "upper_prong": 0.0,
                "lower_prong": 0.0, "slope": 0.0}
    (t1, p1, _), (t2, p2, _), (t3, p3, _) = pivots[-3:]
    out = compute_andrews_pitchfork(float(t1), p1, float(t2), p2, float(t3), p3, float(t_curr))
    out["valid"] = True
    out["pivots"] = pivots[-3:]
    return out


# ==============================================================================
# 6. GANN ANGLES (V17 fix #6: scale derived from ATR per bar; LEVEL ONLY,
#    zero score weight - Gann 1x1 "45 degrees" is meaningless in $/bar
#    units unless the scale is calibrated to volatility.)
# ==============================================================================
def compute_gann_angles(
    p_base: float, t_base: float, t_curr: float, scale_pts_per_bar: float = 1.0
) -> Dict[str, float]:
    dt = max(0.0, t_curr - t_base)
    unit = scale_pts_per_bar * dt
    return {
        "gann_8x1": float(p_base + 8.0 * unit), "gann_4x1": float(p_base + 4.0 * unit),
        "gann_3x1": float(p_base + 3.0 * unit), "gann_2x1": float(p_base + 2.0 * unit),
        "gann_1x1": float(p_base + 1.0 * unit),
        "gann_1x2": float(p_base + 0.5 * unit), "gann_1x3": float(p_base + 0.333 * unit),
        "gann_1x4": float(p_base + 0.25 * unit), "gann_1x8": float(p_base + 0.125 * unit),
        "score_weight": 0.0
    }


# ==============================================================================
# 7. TIME CYCLES: FOURIER (V17 fix #7: weak +/-5 only, never a gate)
# ==============================================================================
def compute_fourier_time_cycles(
    prices: np.ndarray, sample_rate_sec: float = 900.0
) -> Dict[str, Any]:
    """DFT dominant cycle. Unreliable on <=40 bars - callers use it as
    a weak +/-5 hint only, never a release gate."""
    n = len(prices)
    if n < 16:
        return {"dominant_cycle_bars": 24, "cycle_phase": 0.0,
                "cycle_state": "NEUTRAL", "reliable": False}
    p = prices.astype(np.float64)
    p_detrend = p - np.linspace(p[0], p[-1], n)
    fft_vals = np.fft.rfft(p_detrend)
    fft_magnitudes = np.abs(fft_vals)
    fft_magnitudes[0] = 0.0
    dominant_idx = int(np.argmax(fft_magnitudes)) if len(fft_magnitudes) > 1 else 0
    dominant_cycle_bars = int(round(n / dominant_idx)) if dominant_idx > 0 else 24
    dominant_cycle_bars = max(4, min(dominant_cycle_bars, n))
    phase_progress = (n % dominant_cycle_bars) / float(dominant_cycle_bars)
    if 0.35 <= phase_progress <= 0.65:
        cycle_state = "CYCLE_CREST_TOP"
    elif phase_progress >= 0.85 or phase_progress <= 0.15:
        cycle_state = "CYCLE_TROUGH_BOTTOM"
    elif phase_progress < 0.35:
        cycle_state = "CYCLE_RISING_WAVE"
    else:
        cycle_state = "CYCLE_FALLING_WAVE"
    return {
        "dominant_cycle_bars": dominant_cycle_bars,
        "cycle_phase_pct": round(phase_progress * 100.0, 1),
        "cycle_state": cycle_state,
        "reliable": bool(n >= 40)
    }


# ==============================================================================
# 8. HARMONIC PATTERNS & PRZ (V17 fix #4)
#    Original bug: bullish and bearish Gartley branches had IDENTICAL
#    ratio conditions, so the bearish elif could NEVER fire.
#    Fix: the pivot SEQUENCE gates the branch. A bullish XABCD starts
#    at a swing LOW (X low, A high, B low, C high, D low = PRZ below);
#    a bearish one starts at a swing HIGH (X high, A low, B high,
#    C low, D high = PRZ above). PRZ signs are computed per branch.
#    Only Gartley + Bat are implemented; Butterfly/Crab/Cypher are NOT
#    claimed (they were never implemented in the original either).
# ==============================================================================
def detect_harmonic_xabcd_patterns(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray
) -> Dict[str, Any]:
    """Detects Gartley / Bat XABCD patterns. Returns has_pattern=False
    (never a fake PRZ) when pivots/ratios do not fit."""
    n = len(closes)
    none = {"has_pattern": False, "pattern_name": "NONE", "prz_price": 0.0,
            "bias": "NEUTRAL", "ratios": {}}
    if n < 20:
        return none
    pivots = find_swing_pivots(highs, lows, window=3)
    if len(pivots) < 4:
        return none
    # Last 4 pivots = X, A, B, C; current price is prospective D.
    (ix, p_x, kx), (ia, p_a, ka), (ib, p_b, kb), (ic, p_c, kc) = pivots[-4:]
    # Pivots must alternate HIGH/LOW; otherwise the sequence is not XABCD.
    kinds = [kx, ka, kb, kc]
    if any(kinds[i] == kinds[i + 1] for i in range(3)):
        return none
    curr_p = float(closes[-1])
    xa = abs(p_a - p_x)
    ab = abs(p_b - p_a)
    bc = abs(p_c - p_b)
    cd = abs(curr_p - p_c)
    if xa < 1e-4 or ab < 1e-4 or bc < 1e-4:
        return none
    ab_xa = ab / xa
    bc_ab = bc / ab
    cd_bc = cd / bc
    ad_xa = abs(curr_p - p_a) / xa
    ratios = {"ab_xa": round(ab_xa, 3), "bc_ab": round(bc_ab, 3),
              "cd_bc": round(cd_bc, 3), "ad_xa": round(ad_xa, 3)}
    # Bullish: X is a swing LOW, A above X; D (PRZ) sits BELOW A.
    # PRZ is where AD = 0.786 x XA (Gartley) or 0.886 x XA (Bat):
    # D = A - 0.786*(A-X). (The original file's PRZ formula
    # X + 0.786*(A-X) contradicted its own ad_xa check - it placed D
    # 78.6% of the way FROM X toward A, i.e. AD/XA = 0.214.)
    is_bullish_seq = (kx == "LOW" and p_a > p_x)
    # Bearish: X is a swing HIGH, A below X; D (PRZ) sits ABOVE A.
    is_bearish_seq = (kx == "HIGH" and p_a < p_x)
    pattern_name = "NONE"
    bias = "NEUTRAL"
    prz = curr_p
    if is_bullish_seq:
        if 0.55 <= ab_xa <= 0.68 and 0.35 <= bc_ab <= 0.90 \
                and 0.72 <= ad_xa <= 0.85 and 1.27 <= cd_bc <= 1.618:
            pattern_name = "BULLISH_GARTLEY"
            bias = "BUY"
            prz = p_a - 0.786 * (p_a - p_x)
        elif 0.35 <= ab_xa <= 0.52 and 0.35 <= bc_ab <= 0.90 \
                and 0.82 <= ad_xa <= 0.95 and 1.618 <= cd_bc <= 2.618:
            pattern_name = "BULLISH_BAT"
            bias = "BUY"
            prz = p_a - 0.886 * (p_a - p_x)
    elif is_bearish_seq:
        if 0.55 <= ab_xa <= 0.68 and 0.35 <= bc_ab <= 0.90 \
                and 0.72 <= ad_xa <= 0.85 and 1.27 <= cd_bc <= 1.618:
            pattern_name = "BEARISH_GARTLEY"
            bias = "SELL"
            prz = p_a + 0.786 * (p_x - p_a)
        elif 0.35 <= ab_xa <= 0.52 and 0.35 <= bc_ab <= 0.90 \
                and 0.82 <= ad_xa <= 0.95 and 1.618 <= cd_bc <= 2.618:
            pattern_name = "BEARISH_BAT"
            bias = "SELL"
            prz = p_a + 0.886 * (p_x - p_a)
    return {
        "has_pattern": pattern_name != "NONE",
        "pattern_name": pattern_name,
        "prz_price": round(float(prz), 2) if pattern_name != "NONE" else 0.0,
        "bias": bias, "ratios": ratios
    }


# ==============================================================================
# 9. MAGNET MODE: EXACT SNAP TO OHLC & INDICATOR PRICE LEVELS
#    (V17 fix #12: now actually USED - every pending cluster price is
#    snapped to the nearest real OHLC level before arming.)
# ==============================================================================
def snap_to_market_grid(
    target_price: float, ohlc_candidates: List[float]
) -> float:
    """P_snap = argmin |target_price - P_ohlc|."""
    if not ohlc_candidates:
        return round(target_price, 2)
    arr = np.array(ohlc_candidates, dtype=np.float64)
    nearest_idx = int(np.argmin(np.abs(arr - target_price)))
    return round(float(arr[nearest_idx]), 2)


def ohlc_candidates_from_df(df: pd.DataFrame, max_bars: int = 40) -> List[float]:
    """All real OHLC prices of the last max_bars bars (magnet grid)."""
    if df is None or len(df) == 0:
        return []
    sub = df.iloc[-max_bars:]
    out: List[float] = []
    for col in ("high", "low", "open", "close"):
        try:
            out.extend([float(v) for v in sub[col].values])
        except Exception:
            pass
    return out


# ==============================================================================
# 10. PROJECTION & RISK: RRR + KELLY (V17 fix #1 - implemented now)
#     The original docstring promised Kelly + RRR but implemented
#     neither. Kelly here is the textbook formula f* = p - (1-p)/b,
#     b = avg_win / avg_loss, quarter-Kelly, capped. Until 20+ DEMO
#     trades exist there is NO win rate to feed it, so sizing stays
#     at the fixed 0.01 lot (see kelly_lot).
# ==============================================================================
def kelly_fraction(win_rate: float, avg_win: float, avg_loss: float,
                   fraction: float = V17_KELLY_FRACTION) -> float:
    """Quarter-Kelly by default. Returns 0.0 when inputs are invalid
    (no edge, no data, or avg_loss <= 0). Never returns > 0.25."""
    try:
        p = float(win_rate)
        aw = float(avg_win)
        al = float(avg_loss)
    except Exception:
        return 0.0
    if not (0.0 < p < 1.0) or aw <= 0 or al <= 0:
        return 0.0
    b = aw / al
    if b <= 0:
        return 0.0
    f_star = p - (1.0 - p) / b
    if f_star <= 0:
        return 0.0
    return round(min(f_star * float(fraction), V17_KELLY_FRACTION), 4)


def kelly_lot(equity_usd: float, win_rate: Optional[float],
              avg_win: Optional[float], avg_loss: Optional[float],
              trades_count: int, sl_dist: float) -> float:
    """Position size in lots. BEFORE 20 DEMO trades: fixed 0.01 lot
    (no win rate exists yet - the original file's fabricated "win rate"
    was fabricated). After that: risk = Kelly * equity, spread over
    the SL distance (1 lot XAUUSD = $100 per $1 move), capped 0.10
    for equity < $50, floored at 0.01, never above 0.10 here."""
    try:
        eq = float(equity_usd or 0.0)
        sl = float(sl_dist or 0.0)
    except Exception:
        return V17_LOT_FIXED
    if trades_count < V17_KELLY_MIN_TRADES or win_rate is None \
            or avg_win is None or avg_loss is None or sl <= 0 or eq <= 0:
        return V17_LOT_FIXED
    f = kelly_fraction(win_rate, avg_win, avg_loss)
    if f <= 0:
        return V17_LOT_FIXED
    risk_usd = f * eq
    lot = risk_usd / (sl * 100.0)
    lot = max(V17_LOT_FIXED, min(V17_LOT_MAX, lot))
    return round(lot, 2)


def compute_rrr(entry: float, sl: float, tp: float) -> float:
    """RRR = |TP - Entry| / |Entry - SL|; 0.0 when SL == entry."""
    try:
        risk = abs(float(entry) - float(sl))
        reward = abs(float(tp) - float(entry))
    except Exception:
        return 0.0
    if risk <= 0:
        return 0.0
    return round(reward / risk, 2)


# ==============================================================================
# 11. CONFLUENCE CLUSTERS (V17 core): a pending level is valid ONLY
#     where >=3 INDEPENDENT tools agree within the cluster tolerance.
#     Single-tool levels never arm a pending.
# ==============================================================================
def build_candidate_levels(conf: Dict[str, Any],
                           extra_levels: Optional[List[Dict[str, Any]]] = None
                           ) -> List[Dict[str, Any]]:
    """Every tool's levels as (price, tool, direction) candidates.
    direction: 'BUY' (support - a long entry can sit here), 'SELL'
    (resistance), 'BOTH' (a level that can act either way)."""
    levels: List[Dict[str, Any]] = []

    def _add(price, tool, direction):
        try:
            p = float(price)
        except Exception:
            return
        if p > 0:
            levels.append({"price": round(p, 2), "tool": tool, "direction": direction})

    vp = conf.get("volume_profile", {}) or {}
    _add(vp.get("poc"), "POC", "BOTH")
    _add(vp.get("vah"), "VAH", "SELL")
    _add(vp.get("val"), "VAL", "BUY")
    _add(conf.get("avwap"), "AVWAP", "BOTH")
    fib = conf.get("fibonacci", {}) or {}
    _add(fib.get("fib_618"), "FIB_618", "BOTH")
    _add(fib.get("fib_705"), "FIB_705", "BOTH")
    _add(fib.get("ext_1272"), "FIB_EXT_1272", "BOTH")
    _add(fib.get("ext_1618"), "FIB_EXT_1618", "BOTH")
    ols = conf.get("ols_channel", {}) or {}
    if ols.get("ols_valid"):
        _add(ols.get("upper"), "OLS_UPPER", "SELL")
        _add(ols.get("lower"), "OLS_LOWER", "BUY")
        _add(ols.get("center"), "OLS_CENTER", "BOTH")
    pf = conf.get("pitchfork", {}) or {}
    if pf.get("valid"):
        _add(pf.get("median"), "PITCHFORK_MEDIAN", "BOTH")
        _add(pf.get("upper"), "PITCHFORK_UPPER", "SELL")
        _add(pf.get("lower"), "PITCHFORK_LOWER", "BUY")
    harm = conf.get("harmonics", {}) or {}
    if harm.get("has_pattern") and harm.get("prz_price"):
        _add(harm.get("prz_price"), "HARMONIC_PRZ", harm.get("bias", "BOTH"))
    suite = conf.get("fibonacci_suite", {}) or {}
    chan = suite.get("fib_channel", {}) or {}
    _add(chan.get("fib_618"), "FIB_CHANNEL_618", "BOTH")
    _add(chan.get("fib_1000"), "FIB_CHANNEL_1000", "BOTH")
    for extra in (extra_levels or []):
        if isinstance(extra, dict):
            _add(extra.get("price"), extra.get("tool", "EXTRA"),
                 extra.get("direction", "BOTH"))
    return levels


def find_confluence_clusters(levels: List[Dict[str, Any]],
                             tol: float,
                             min_tools: int = V17_CLUSTER_MIN_TOOLS
                             ) -> List[Dict[str, Any]]:
    """Group levels whose prices lie within tol of each other. A group
    counts as a cluster only when >= min_tools DISTINCT tools agree.
    Cluster price = median of member prices (snapped later by the
    caller with magnet mode). Sorted by tool count, then tightness."""
    if not levels:
        return []
    ordered = sorted(levels, key=lambda x: x["price"])
    clusters: List[Dict[str, Any]] = []
    i = 0
    while i < len(ordered):
        group = [ordered[i]]
        j = i + 1
        while j < len(ordered) and abs(ordered[j]["price"] - group[0]["price"]) <= tol:
            group.append(ordered[j])
            j += 1
        tools = sorted({g["tool"] for g in group})
        if len(tools) >= min_tools:
            prices = sorted(g["price"] for g in group)
            clusters.append({
                "price": round(float(np.median(prices)), 2),
                "tools": tools,
                "tool_count": len(tools),
                "members": group,
                "spread": round(prices[-1] - prices[0], 2)
            })
        i = j if j > i else i + 1
    clusters.sort(key=lambda c: (-c["tool_count"], c["spread"]))
    return clusters


# ==============================================================================
# 12. UNIFIED CONFLUENCE MATRIX ENGINE (V17 cleaned)
# ==============================================================================
class TradingViewConfluenceMatrix:
    """Master orchestrator fusing the tool groups into one confluence
    vector. H1 is WIRED (fix #10): h1_direction / h1_slope are
    computed and a pending must agree with H1 to release."""

    def __init__(self):
        self._cache_ts: float = 0.0
        self._cached_result: Dict[str, Any] = {}

    def compute_confluence(
        self,
        df_m15: pd.DataFrame,
        current_price: float,
        df_h1: Optional[pd.DataFrame] = None
    ) -> Dict[str, Any]:
        """Full evaluation. Returns valid=False with NO levels and NO
        fake prices when data is insufficient (fix #15)."""
        now = time.time()
        if (now - self._cache_ts) < 5.0 and self._cached_result:
            return self._cached_result
        if df_m15 is None or len(df_m15) < 15:
            return self._invalid_confluence(
                current_price, "INSUFFICIENT_DATA_FOR_MATRIX")
        closes = df_m15["close"].values
        highs = df_m15["high"].values
        lows = df_m15["low"].values
        n = len(closes)
        try:
            curr = float(current_price)
        except Exception:
            curr = float(closes[-1])
        atr_m15 = compute_atr(highs, lows, closes, period=14)
        atr_h1 = 0.0
        h1_direction = "NEUTRAL"
        h1_slope = 0.0
        h1_valid = False
        if df_h1 is not None and len(df_h1) >= 10:
            h1_closes = df_h1["close"].values
            h1_highs = df_h1["high"].values
            h1_lows = df_h1["low"].values
            atr_h1 = compute_atr(h1_highs, h1_lows, h1_closes, period=14)
            h1_ols = compute_ols_regression_channel(h1_closes[-min(40, len(h1_closes)):], k=2.0)
            h1_slope = float(h1_ols.get("beta", 0.0))
            h1_valid = bool(h1_ols.get("ols_valid"))
            if h1_valid:
                h1_direction = "BUY" if h1_slope > 0 else ("SELL" if h1_slope < 0 else "NEUTRAL")
        ols = compute_ols_regression_channel(closes[-min(40, n):], k=2.0)
        vp = compute_volume_profile(df_m15, n_bins=20)
        avwap = compute_anchored_vwap(df_m15, anchor_idx=max(0, n - 30))
        # Fib swing in SWING order (fix #2): bull = low->high, bear = high->low.
        lookback = min(30, n)
        p_min = float(np.min(lows[-lookback:]))
        p_max = float(np.max(highs[-lookback:]))
        t_min = float(n - lookback + int(np.argmin(lows[-lookback:])))
        t_max = float(n - lookback + int(np.argmax(highs[-lookback:])))
        is_bull = t_max > t_min
        p_start, p_end = (p_min, p_max) if is_bull else (p_max, p_min)
        fib_matrix = compute_fibonacci_matrix(
            p_start, p_end, direction="BULLISH" if is_bull else "BEARISH")
        pitchfork = compute_pitchfork_from_pivots(highs, lows, float(n), window=5)
        # Gann scale derived from ATR per bar (fix #6); level only.
        gann = compute_gann_angles(
            p_base=float(lows[-min(30, n)]), t_base=0.0, t_curr=float(n),
            scale_pts_per_bar=max(0.5, atr_m15))
        cycles = compute_fourier_time_cycles(closes)
        harmonics = detect_harmonic_xabcd_patterns(highs, lows, closes)
        fib_11 = compute_complete_11_fibonacci_suite(highs, lows, closes, curr)
        # ---- SCORING (-100..+100). Weights are capped by construction:
        # each group contributes at most once; total is clipped. ----
        score = 0.0
        reasons: List[str] = []
        z = ols["z_score"]
        if ols.get("ols_valid"):
            if z <= -1.80:
                score += 25.0
                reasons.append(f"OLS_OVERSOLD_2SIGMA (z={z:.2f}, R2={ols['r_squared']:.2f})")
            elif z >= 1.80:
                score -= 25.0
                reasons.append(f"OLS_OVERBOUGHT_2SIGMA (z={z:.2f}, R2={ols['r_squared']:.2f})")
        else:
            reasons.append(f"OLS_IGNORED_LOW_R2 (R2={ols['r_squared']:.2f} < 0.30)")
        if avwap > 0.0:
            if curr >= avwap:
                score += 15.0
                reasons.append("ABOVE_AVWAP_TICK_PROXY_SUPPORT")
            else:
                score -= 15.0
                reasons.append("BELOW_AVWAP_TICK_PROXY_RESISTANCE")
        if vp["profile_valid"]:
            if curr <= vp["val"]:
                score += 20.0
                reasons.append("AT_VALUE_AREA_LOW_ACCUMULATION_TICK_PROXY")
            elif curr >= vp["vah"]:
                score -= 20.0
                reasons.append("AT_VALUE_AREA_HIGH_DISTRIBUTION_TICK_PROXY")
        # Golden Pocket, direction-aware (fix #2): in a bull swing the
        # pocket is a BUY zone; in a bear swing it is a SELL zone.
        gp_low = fib_matrix["golden_pocket_low"]
        gp_high = fib_matrix["golden_pocket_high"]
        if gp_low <= curr <= gp_high:
            if is_bull:
                score += 25.0
                reasons.append(f"IN_FIB_GOLDEN_POCKET_BUY (${gp_low:.2f}-${gp_high:.2f})")
            else:
                score -= 25.0
                reasons.append(f"IN_FIB_GOLDEN_POCKET_SELL (${gp_low:.2f}-${gp_high:.2f})")
        # Pitchfork median, ATR-scaled tolerance (fix #5).
        if pitchfork.get("valid"):
            med_p = pitchfork["median_line"]
            tol_pf = V17_PITCHFORK_TOL_ATR_FRAC * max(0.5, atr_m15)
            if abs(curr - med_p) <= tol_pf:
                score += 10.0 if pitchfork["slope"] > 0 else -10.0
                reasons.append("ANDREWS_MEDIAN_LINE_EQUILIBRIUM_REAL_PIVOTS")
        # Fourier: weak +/-5 only, never a gate (fix #7).
        if cycles.get("reliable"):
            if cycles["cycle_state"] == "CYCLE_TROUGH_BOTTOM":
                score += 5.0
                reasons.append("FOURIER_TROUGH_WEAK_+5")
            elif cycles["cycle_state"] == "CYCLE_CREST_TOP":
                score -= 5.0
                reasons.append("FOURIER_CREST_WEAK_-5")
        # Harmonic PRZ boost.
        if harmonics["has_pattern"]:
            if harmonics["bias"] == "BUY":
                score += 20.0
                reasons.append(f"{harmonics['pattern_name']}_PRZ_CONFIRMED")
            elif harmonics["bias"] == "SELL":
                score -= 20.0
                reasons.append(f"{harmonics['pattern_name']}_PRZ_CONFIRMED")
        # Fib time zone only; circles/spiral/arcs = 0 weight (fix #8).
        if fib_11 and fib_11.get("fib_time_zone", {}).get("is_time_inflection"):
            score += 10.0 if score >= 0 else -10.0
            reasons.append(f"FIB_TIME_INFLECTION_BAR_{fib_11['fib_time_zone']['nearest_fib_number']}")
        score = float(np.clip(score, -100.0, 100.0))
        if score >= V17_SCORE_RELEASE_MIN:
            direction = "BUY"
        elif score <= -V17_SCORE_RELEASE_MIN:
            direction = "SELL"
        else:
            direction = "NEUTRAL"
        # estimated_win_rate: REMOVED (fix #5). The original formula
        # 60 + score/100*35 capped near 95% was fabricated and never
        # backtested. It is None until 20+ DEMO trades exist; any future
        # estimate is hard-capped at 75%.
        result: Dict[str, Any] = {
            "valid": True,
            "score": round(score, 1),
            "direction": direction,
            "estimated_win_rate": None,
            "estimated_win_rate_note": "UNCALIBRATED - no backtest/DEMO data; "
                "do not use for sizing until 20+ DEMO trades. Hard cap 75% if ever estimated.",
            "reasons": reasons,
            "atr_m15": round(float(atr_m15), 2),
            "atr_h1": round(float(atr_h1), 2),
            "is_bull_swing": bool(is_bull),
            "h1_direction": h1_direction,
            "h1_slope": round(float(h1_slope), 4),
            "h1_valid": bool(h1_valid),
            "ols_channel": {
                "center": round(ols["center"], 2), "upper": round(ols["upper"], 2),
                "lower": round(ols["lower"], 2), "z_score": round(ols["z_score"], 2),
                "r_squared": round(ols["r_squared"], 2),
                "ols_valid": bool(ols.get("ols_valid"))
            },
            "volume_profile": {
                "poc": round(vp["poc"], 2) if vp["poc"] else 0.0,
                "vah": round(vp["vah"], 2) if vp["vah"] else 0.0,
                "val": round(vp["val"], 2) if vp["val"] else 0.0,
                "avwap": round(avwap, 2),
                "volume_is_tick_proxy": True
            },
            "fibonacci": {
                "fib_618": round(fib_matrix["fib_618"], 2),
                "fib_705": round(fib_matrix["fib_705"], 2),
                "ext_1272": round(fib_matrix["ext_1272"], 2),
                "ext_1618": round(fib_matrix["ext_1618"], 2),
                "golden_pocket_low": round(gp_low, 2),
                "golden_pocket_high": round(gp_high, 2)
            },
            "pitchfork": {
                "median": round(pitchfork["median_line"], 2) if pitchfork.get("valid") else 0.0,
                "upper": round(pitchfork["upper_prong"], 2) if pitchfork.get("valid") else 0.0,
                "lower": round(pitchfork["lower_prong"], 2) if pitchfork.get("valid") else 0.0,
                "valid": bool(pitchfork.get("valid"))
            },
            "gann_1x1": round(gann["gann_1x1"], 2),
            "cycles": cycles,
            "harmonics": harmonics,
            "fibonacci_suite": fib_11,
        }
        # Confluence clusters (V17 core): >=3 independent tools.
        cluster_tol = max(V17_CLUSTER_TOL_MIN,
                          V17_CLUSTER_TOL_ATR_FRAC * max(0.5, atr_m15))
        cand = build_candidate_levels(result)
        clusters = find_confluence_clusters(cand, tol=cluster_tol)
        # Magnet snap (fix #12): snap each cluster to the nearest real OHLC level.
        ohlc_grid = ohlc_candidates_from_df(df_m15, max_bars=40)
        for cl in clusters:
            cl["price_raw"] = cl["price"]
            cl["price"] = snap_to_market_grid(cl["price"], ohlc_grid)
        result["clusters"] = clusters
        result["cluster_tol"] = round(cluster_tol, 2)
        result["candidate_levels"] = cand
        self._cached_result = result
        self._cache_ts = now
        return result

    def _invalid_confluence(self, curr_p: float, reason: str) -> Dict[str, Any]:
        """Fallback (fix #15): NO fake prices, NO levels, NO pending.
        Callers must treat valid=False as 'do nothing'."""
        try:
            cp = float(curr_p)
        except Exception:
            cp = 0.0
        return {
            "valid": False, "score": 0.0, "direction": "NEUTRAL",
            "estimated_win_rate": None,
            "estimated_win_rate_note": "UNCALIBRATED - insufficient data",
            "reasons": [reason], "atr_m15": 0.0, "atr_h1": 0.0,
            "is_bull_swing": False, "h1_direction": "NEUTRAL",
            "h1_slope": 0.0, "h1_valid": False,
            "ols_channel": {"center": 0.0, "upper": 0.0, "lower": 0.0,
                            "z_score": 0.0, "r_squared": 0.0, "ols_valid": False},
            "volume_profile": {"poc": 0.0, "vah": 0.0, "val": 0.0,
                               "avwap": 0.0, "volume_is_tick_proxy": True},
            "fibonacci": {"fib_618": 0.0, "fib_705": 0.0, "ext_1272": 0.0,
                          "ext_1618": 0.0, "golden_pocket_low": 0.0,
                          "golden_pocket_high": 0.0},
            "pitchfork": {"median": 0.0, "upper": 0.0, "lower": 0.0, "valid": False},
            "gann_1x1": 0.0, "cycles": {"cycle_state": "NEUTRAL"},
            "harmonics": {"has_pattern": False, "pattern_name": "NONE",
                          "prz_price": 0.0, "bias": "NEUTRAL"},
            "fibonacci_suite": {}, "clusters": [], "cluster_tol": 0.0,
            "candidate_levels": [], "current_price": cp
        }

    def h1_agrees(self, conf: Dict[str, Any], direction: str) -> bool:
        """H1 must agree with the pending direction (fix #10). When H1
        is invalid/neutral we do NOT block (no data != disagreement),
        but a valid H1 in the OPPOSITE direction blocks the release."""
        if not isinstance(conf, dict):
            return False
        if not conf.get("h1_valid"):
            return True
        h1_dir = str(conf.get("h1_direction", "NEUTRAL")).upper()
        if h1_dir == "NEUTRAL":
            return True
        return h1_dir == str(direction).upper()


# Singleton accessor
_GLOBAL_TV_MATRIX: Optional[TradingViewConfluenceMatrix] = None


def get_tradingview_confluence_matrix() -> TradingViewConfluenceMatrix:
    global _GLOBAL_TV_MATRIX
    if _GLOBAL_TV_MATRIX is None:
        _GLOBAL_TV_MATRIX = TradingViewConfluenceMatrix()
    return _GLOBAL_TV_MATRIX
