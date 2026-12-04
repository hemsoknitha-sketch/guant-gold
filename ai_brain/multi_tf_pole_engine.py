"""
Multi-Timeframe Pole & Dual-Engine Intelligence Bridge (V7)
- Engine 1 (Scalping M5-M15): Maps exact High/Low structural poles from M5 up to Weekly & Monthly,
  preventing blind top-buying / bottom-selling and firing sniper reversals at true structural poles.
- Engine 2 (Macro Harvester M15-Monthly): Measures true H1/H4/D1/W1/MN1 institutional trend alignment
  for high-conviction hourly & daily swing harvesting.
- Cross-Engine Handshake: Both engines publish structured state and validate each other before execution.
"""
import time
from typing import Any, Dict, Tuple


def _tf_stats(tf_dict: Dict[str, Any], curr_p: float) -> Dict[str, float]:
    if not isinstance(tf_dict, dict) or not tf_dict:
        return {"high": curr_p, "low": curr_p, "close": curr_p, "open": curr_p, "pos": 0.5, "score": 0.0, "atr": 0.0}
    # V13 FIX 3 — the old code read tf_dict["high"]/["low"], but
    # timeframes.compute_timeframe_indicators() never sets those keys: it sets
    # smc.range_high / smc.range_low (max high / min low of the last 30
    # candles of THAT timeframe). So every TF pole silently fell back to
    # curr_p and only _df_extremes supplied any high/low. Read the real
    # per-TF range first; fall back to the old keys, then to curr_p.
    _smc = tf_dict.get("smc") if isinstance(tf_dict.get("smc"), dict) else {}
    hi = float(_smc.get("range_high") or tf_dict.get("high") or tf_dict.get("swing_high") or tf_dict.get("resistance") or curr_p)
    lo = float(_smc.get("range_low") or tf_dict.get("low") or tf_dict.get("swing_low") or tf_dict.get("support") or curr_p)
    op = float(tf_dict.get("open") or curr_p)
    cl = float(tf_dict.get("close") or curr_p)
    atr = float(tf_dict.get("atr") or 0.0)
    raw_sc = tf_dict.get("score")
    if raw_sc is None:
        sig_s = str(tf_dict.get("signal") or tf_dict.get("trend") or "NEUTRAL").upper()
        raw_sc = 1.0 if "BUY" in sig_s or "BULL" in sig_s else (-1.0 if "SELL" in sig_s or "BEAR" in sig_s else 0.0)
    sc = float(raw_sc or 0.0)
    if hi < lo:
        hi, lo = lo, hi
    span = max(0.25, hi - lo)
    pos = max(0.0, min(1.0, (curr_p - lo) / span))
    return {"high": hi, "low": lo, "open": op, "close": cl, "pos": pos, "score": sc, "atr": atr, "span": span}


def _df_extremes(mtf_engine: Any, tf_name: str, lookback: int, curr_p: float) -> Tuple[float, float, float]:
    try:
        df = getattr(mtf_engine, "get_timeframe_df", lambda x: None)(tf_name)
        if df is not None and len(df) >= 2:
            sub = df.iloc[-lookback:] if len(df) >= lookback else df
            hi = float(sub["high"].max())
            lo = float(sub["low"].min())
            span = max(0.25, hi - lo)
            pos = max(0.0, min(1.0, (curr_p - lo) / span))
            return hi, lo, pos
    except Exception:
        pass
    return 0.0, 0.0, 0.5


def _df_last_candle(mtf_engine: Any, tf_name: str) -> Tuple[float, float]:
    """V13: high/low of the LAST (current, still-forming) candle of a TF.

    For D1 this is TODAY's session high/low so far — the old code used the
    max/min of the last 10 daily candles, i.e. a 10-day range, and called it
    the daily pole. Same idea for M30/H1 (current session pole).
    Returns (high, low) or (0.0, 0.0) when unavailable.
    """
    try:
        df = getattr(mtf_engine, "get_timeframe_df", lambda x: None)(tf_name)
        if df is not None and len(df) >= 1:
            return float(df["high"].iloc[-1]), float(df["low"].iloc[-1])
    except Exception:
        pass
    return 0.0, 0.0


def evaluate_dual_engine_pole_matrix(
    curr_p: float,
    mtf_data: Dict[str, Any],
    mtf_engine: Any,
    weighted_score: float,
    kalman_vel: float,
    buy_force: float,
    sell_force: float,
) -> Dict[str, Any]:
    tfs = mtf_data.get("timeframes", {}) if isinstance(mtf_data, dict) else {}

    m5 = _tf_stats(tfs.get("M5", {}), curr_p)
    m15 = _tf_stats(tfs.get("M15", {}), curr_p)
    # V13 FIX 3 — M30 was in the 19-TF score list but ABSENT from this pole
    # engine, so no M30 pole ever vetoed or confirmed a scalp.
    m30 = _tf_stats(tfs.get("M30", {}), curr_p)
    h1 = _tf_stats(tfs.get("H1", {}), curr_p)
    h4 = _tf_stats(tfs.get("H4", {}), curr_p)
    d1 = _tf_stats(tfs.get("D1", tfs.get("1D", {})), curr_p)
    w1 = _tf_stats(tfs.get("W1", tfs.get("1W", {})), curr_p)
    mn1 = _tf_stats(tfs.get("MN1", tfs.get("1M", tfs.get("MN", {}))), curr_p)

    # Enrich with actual candle highs/lows from DataFrames (M5 -> Weekly -> Monthly)
    for tf_k, lb, target in [
        ("M5", 24, m5),
        ("M15", 24, m15),
        ("M30", 24, m30),
        ("H1", 24, h1),
        ("H4", 18, h4),
        ("D1", 10, d1),
        ("W1", 8, w1),
        ("MN1", 6, mn1),
    ]:
        d_hi, d_lo, _ = _df_extremes(mtf_engine, tf_k, lb, curr_p)
        if d_hi > 0 and d_lo > 0:
            target["high"] = max(target["high"], d_hi) if target["high"] != curr_p else d_hi
            target["low"] = min(target["low"], d_lo) if target["low"] != curr_p else d_lo
            target["span"] = max(0.25, target["high"] - target["low"])
            target["pos"] = max(0.0, min(1.0, (curr_p - target["low"]) / target["span"]))

    # 1. MACRO ENGINE (M15 -> H1 -> H4 -> Daily -> Weekly -> Monthly)
    macro_weights = [
        (m15["score"], 1.0),
        (h1["score"], 2.0),
        (h4["score"], 2.5),
        (d1["score"], 3.0),
        (w1["score"], 2.0),
        (mn1["score"], 1.5),
    ]
    macro_raw = sum(s * w for s, w in macro_weights)
    macro_norm = max(-100.0, min(100.0, (macro_raw / 12.0) * 100.0))

    # Detect heavy intraday/daily nose-dive or surge
    day_drop = d1["open"] - curr_p if d1["open"] > 0 else 0.0
    h4_drop = h4["high"] - curr_p if h4["high"] > 0 else 0.0
    h4_rise = curr_p - h4["low"] if h4["low"] > 0 else 0.0

    macro_regime = "NEUTRAL_RANGE"
    macro_dir = "HOLD"
    if macro_norm <= -22.0 or (weighted_score <= -12.0 and d1["pos"] <= 0.35 and kalman_vel < 0):
        macro_regime = "MACRO_DOWNTREND"
        macro_dir = "SELL"
    elif macro_norm >= 22.0 or (weighted_score >= 12.0 and d1["pos"] >= 0.65 and kalman_vel > 0):
        macro_regime = "MACRO_UPTREND"
        macro_dir = "BUY"
    elif day_drop >= 14.0 or (h4_drop >= 16.0 and h1["pos"] <= 0.30):
        macro_regime = "HEAVY_BEAR_PRESSURE"
        macro_dir = "SELL"
    elif (-day_drop) >= 14.0 or (h4_rise >= 16.0 and h1["pos"] >= 0.70):
        macro_regime = "HEAVY_BULL_PRESSURE"
        macro_dir = "BUY"

    # 2. ENGINE 1: PURE M5-M15 CANDLE POLE & BUY/SELL FORCE SCALPER (ZERO M1 NOISE)
    m5_hi, m5_lo, m5_pos = m5["high"], m5["low"], m5["pos"]
    m15_hi, m15_lo, m15_pos = m15["high"], m15["low"], m15["pos"]
    m5_m15_ceil = max(m5_hi, m15_hi)
    m5_m15_floor = min(m5_lo, m15_lo)
    m5_m15_span = max(0.50, m5_m15_ceil - m5_m15_floor)
    m5_m15_pos = max(0.0, min(1.0, (curr_p - m5_m15_floor) / m5_m15_span))

    # V13: session poles — high/low of the CURRENT candle (today for D1,
    # this 30-min block for M30, this hour for H1). These are the poles a
    # scalp actually trades against; the 10-day D1 range above is not.
    _sess_d1_hi, _sess_d1_lo = _df_last_candle(mtf_engine, "D1")
    _sess_m30_hi, _sess_m30_lo = _df_last_candle(mtf_engine, "M30")
    _sess_h1_hi, _sess_h1_lo = _df_last_candle(mtf_engine, "H1")
    _session_ceilings = [v for v in (_sess_d1_hi, _sess_m30_hi, _sess_h1_hi) if v >= curr_p + 0.25]
    _session_floors = [v for v in (_sess_d1_lo, _sess_m30_lo, _sess_h1_lo) if 0 < v <= curr_p - 0.25]

    ceilings = [x["high"] for x in (m5, m15, m30, h1, h4, d1, w1, mn1) if x["high"] >= curr_p + 0.25] + _session_ceilings
    floors = [x["low"] for x in (m5, m15, m30, h1, h4, d1, w1, mn1) if 0 < x["low"] <= curr_p - 0.25] + _session_floors
    nearest_ceiling = min(ceilings) if ceilings else m5_m15_ceil
    nearest_floor = max(floors) if floors else m5_m15_floor
    dist_to_ceiling = round(nearest_ceiling - curr_p, 2)
    dist_to_floor = round(curr_p - nearest_floor, 2)

    # Clear M5-M15-M30 Structural Pole Zones (V13: M30 must agree, not just M5/M15)
    m30_pos = m30["pos"]
    at_top_pole = (
        (m5_pos >= 0.80 and m15_pos >= 0.72)
        or (m30_pos >= 0.82 and m15_pos >= 0.70)
        or (m5_m15_pos >= 0.82 and m5_m15_span >= 2.20)
        or dist_to_ceiling <= 1.60
    )
    at_bottom_pole = (
        (m5_pos <= 0.20 and m15_pos <= 0.28)
        or (m30_pos <= 0.18 and m15_pos <= 0.30)
        or (m5_m15_pos <= 0.18 and m5_m15_span >= 2.20)
        or dist_to_floor <= 1.60
    )

    scalp_bias = "HOLD"
    scalp_conf = 0.0
    scalp_note = f"M5_M15_MID(pos={m5_m15_pos:.2f},BuyF={buy_force:.0f}%,SellF={sell_force:.0f}%)"

    # Engine 1 Sniper Decisions strictly from M5-M15 Poles + Buy/Sell Force
    if at_bottom_pole and buy_force >= 54.0 and kalman_vel >= -0.008:
        scalp_bias = "BUY"
        scalp_conf = min(90.0, 74.0 + (buy_force - 54.0) * 0.45)
        scalp_note = f"M5_M15_POLE_BOTTOM_BUY(Floor=${m5_m15_floor:.2f},M5={m5_pos:.2f},M15={m15_pos:.2f},BuyF={buy_force:.0f}%)"
    elif at_top_pole and sell_force >= 54.0 and kalman_vel <= 0.008:
        scalp_bias = "SELL"
        scalp_conf = min(90.0, 74.0 + (sell_force - 54.0) * 0.45)
        scalp_note = f"M5_M15_POLE_TOP_SELL(Ceil=${m5_m15_ceil:.2f},M5={m5_pos:.2f},M15={m15_pos:.2f},SellF={sell_force:.0f}%)"
    elif not at_top_pole and buy_force >= 58.0 and m5["score"] > 0 and m15["score"] >= 0 and kalman_vel >= 0.004:
        scalp_bias = "BUY"
        scalp_conf = min(88.0, 70.0 + (buy_force - 58.0) * 0.50)
        scalp_note = f"M5_M15_FORCE_THRUST_BUY(BuyF={buy_force:.0f}%,M5pos={m5_pos:.2f},M15pos={m15_pos:.2f})"
    elif not at_bottom_pole and sell_force >= 58.0 and m5["score"] < 0 and m15["score"] <= 0 and kalman_vel <= -0.004:
        scalp_bias = "SELL"
        scalp_conf = min(88.0, 70.0 + (sell_force - 58.0) * 0.50)
        scalp_note = f"M5_M15_FORCE_THRUST_SELL(SellF={sell_force:.0f}%,M5pos={m5_pos:.2f},M15pos={m15_pos:.2f})"

    # 3. CROSS-ENGINE HANDSHAKE VERDICT (Prevents Engine 1 & Engine 2 from fighting each other)
    macro_approved = False
    macro_conf = 0.0
    if macro_dir == "SELL" and sell_force >= 55.0 and kalman_vel <= -0.008 and not at_bottom_pole and dist_to_floor >= 3.20:
        macro_approved = True
        macro_conf = min(92.0, 74.0 + abs(macro_norm) * 0.25)
    elif macro_dir == "BUY" and buy_force >= 55.0 and kalman_vel >= 0.008 and not at_top_pole and dist_to_ceiling >= 3.20:
        macro_approved = True
        macro_conf = min(92.0, 74.0 + abs(macro_norm) * 0.25)

    return {
        "ts": time.time(),
        "macro_regime": macro_regime,
        "macro_dir": macro_dir,
        "macro_norm": round(macro_norm, 1),
        "macro_approved": macro_approved,
        "macro_conf": round(macro_conf, 1),
        "scalp_bias": scalp_bias,
        "scalp_conf": round(scalp_conf, 1),
        "scalp_note": scalp_note,
        "at_top_pole": bool(at_top_pole),
        "at_bottom_pole": bool(at_bottom_pole),
        "nearest_ceiling": round(nearest_ceiling, 2),
        "nearest_floor": round(nearest_floor, 2),
        "dist_to_ceiling": dist_to_ceiling,
        "dist_to_floor": dist_to_floor,
        "poles": {
            "M5": (round(m5["low"], 2), round(m5["high"], 2), round(m5["pos"], 2)),
            "M15": (round(m15["low"], 2), round(m15["high"], 2), round(m15["pos"], 2)),
            "M30": (round(m30["low"], 2), round(m30["high"], 2), round(m30["pos"], 2)),
            "H1": (round(h1["low"], 2), round(h1["high"], 2), round(h1["pos"], 2)),
            "D1": (round(d1["low"], 2), round(d1["high"], 2), round(d1["pos"], 2)),
            "W1": (round(w1["low"], 2), round(w1["high"], 2), round(w1["pos"], 2)),
            "MN1": (round(mn1["low"], 2), round(mn1["high"], 2), round(mn1["pos"], 2)),
        },
        # V13: session (current-candle) poles, for logging / SL anchoring.
        "session_poles": {
            "D1_today": (round(_sess_d1_lo, 2), round(_sess_d1_hi, 2)) if _sess_d1_hi > 0 else None,
            "M30_now": (round(_sess_m30_lo, 2), round(_sess_m30_hi, 2)) if _sess_m30_hi > 0 else None,
            "H1_now": (round(_sess_h1_lo, 2), round(_sess_h1_hi, 2)) if _sess_h1_hi > 0 else None,
        },
    }
