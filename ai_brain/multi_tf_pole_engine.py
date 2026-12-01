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
    hi = float(tf_dict.get("high") or tf_dict.get("swing_high") or tf_dict.get("resistance") or curr_p)
    lo = float(tf_dict.get("low") or tf_dict.get("swing_low") or tf_dict.get("support") or curr_p)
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
    h1 = _tf_stats(tfs.get("H1", {}), curr_p)
    h4 = _tf_stats(tfs.get("H4", {}), curr_p)
    d1 = _tf_stats(tfs.get("D1", tfs.get("1D", {})), curr_p)
    w1 = _tf_stats(tfs.get("W1", tfs.get("1W", {})), curr_p)
    mn1 = _tf_stats(tfs.get("MN1", tfs.get("1M", tfs.get("MN", {}))), curr_p)

    # Enrich with actual candle highs/lows from DataFrames (M5 -> Weekly -> Monthly)
    for tf_k, lb, target in [
        ("M5", 24, m5),
        ("M15", 24, m15),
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

    # 2. SCALPING ENGINE (M5-M15 Pole Map anchored against H1/D1/W1/MN1 Poles)
    # Identify nearest structural ceiling pole & floor pole across M15, H1, D1, W1, MN1
    ceilings = [x["high"] for x in (m15, h1, h4, d1, w1, mn1) if x["high"] >= curr_p + 0.30]
    floors = [x["low"] for x in (m15, h1, h4, d1, w1, mn1) if 0 < x["low"] <= curr_p - 0.30]
    nearest_ceiling = min(ceilings) if ceilings else (curr_p + 15.0)
    nearest_floor = max(floors) if floors else (curr_p - 15.0)
    dist_to_ceiling = round(nearest_ceiling - curr_p, 2)
    dist_to_floor = round(curr_p - nearest_floor, 2)

    # Pole Zone Classification (Premium Top vs Discount Bottom)
    at_top_pole = (
        (m15["pos"] >= 0.78 and h1["pos"] >= 0.68)
        or dist_to_ceiling <= 2.20
        or (w1["pos"] >= 0.88 and h1["pos"] >= 0.75)
        or (mn1["pos"] >= 0.90 and d1["pos"] >= 0.80)
    )
    at_bottom_pole = (
        (m15["pos"] <= 0.22 and h1["pos"] <= 0.32)
        or dist_to_floor <= 2.20
        or (w1["pos"] <= 0.12 and h1["pos"] <= 0.25)
        or (mn1["pos"] <= 0.10 and d1["pos"] <= 0.20)
    )

    scalp_bias = "HOLD"
    scalp_conf = 0.0
    scalp_note = "MID_RANGE_NO_POLE"

    if at_bottom_pole and buy_force >= 55.0 and kalman_vel >= -0.008:
        # Only buy bottom pole if macro isn't in an active waterfall crash, OR bottom pole is a major D1/W1/MN1 floor
        major_floor = (dist_to_floor <= 2.50 and (abs(curr_p - d1["low"]) <= 3.0 or abs(curr_p - w1["low"]) <= 4.0))
        if macro_regime not in ("MACRO_DOWNTREND", "HEAVY_BEAR_PRESSURE") or major_floor:
            scalp_bias = "BUY"
            scalp_conf = 82.0 if major_floor else 75.0
            scalp_note = f"POLE_BOTTOM_BUY(Floor=${nearest_floor:.2f},Dist=${dist_to_floor:.2f},Macro={macro_regime})"
    elif at_top_pole and sell_force >= 55.0 and kalman_vel <= 0.008:
        major_ceil = (dist_to_ceiling <= 2.50 and (abs(d1["high"] - curr_p) <= 3.0 or abs(w1["high"] - curr_p) <= 4.0))
        if macro_regime not in ("MACRO_UPTREND", "HEAVY_BULL_PRESSURE") or major_ceil:
            scalp_bias = "SELL"
            scalp_conf = 82.0 if major_ceil else 75.0
            scalp_note = f"POLE_TOP_SELL(Ceil=${nearest_ceiling:.2f},Dist=${dist_to_ceiling:.2f},Macro={macro_regime})"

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
            "H1": (round(h1["low"], 2), round(h1["high"], 2), round(h1["pos"], 2)),
            "D1": (round(d1["low"], 2), round(d1["high"], 2), round(d1["pos"], 2)),
            "W1": (round(w1["low"], 2), round(w1["high"], 2), round(w1["pos"], 2)),
            "MN1": (round(mn1["low"], 2), round(mn1["high"], 2), round(mn1["pos"], 2)),
        },
    }
