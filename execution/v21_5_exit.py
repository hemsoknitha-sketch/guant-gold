# -*- coding: utf-8 -*-
"""Quant Gold V21.5 exit redesign (2026-12-18) - pure stdlib helpers.

Sinath's Dec 17 diagnosis, after manual testing destroyed the $28.71
baseline (balance $4.45, no open positions):
  1. Gold oscillates $2-5 before running the correct direction, but
     trailing SL / cuts fired on adverse $1.50-2.50 even when the
     direction was right. SL/trailing must sit beyond the noise band
     and beyond the buyer/seller liquidity cluster.
  2. Profit was harvested from ~$1 on the first pullback, killing the
     TP1/TP2/TP3 runner; only an immediately-strong move ever reached
     a big profit. Small wins, slightly bigger losses, gradual bleed.
  3. The system was silent all day, which pushed him to manual entry.
     V21.5 does NOT change entry/alignment/arm/release - silence is a
     separate later decision after DEMO evidence (see README).

Root cause found Dec 17: Capital.com DELETE /positions/{dealId} with
{"size": ...} closes the WHOLE row, so every exhaustion "partial"
actually full-closed the runner (07:46:14 UTC [V15 PARTIAL FAILED],
broker sync closed 07:46:15, log +$1.09 while TP was $3652.61).
V21.5 therefore never calls partial_close_position; TP1/TP2/TP3 are
implemented as SL-ratchet lock levels on the whole runner instead.

Design numbers (points = $ per oz):
  - Noise band: $4.00. No trailing, no harvest, no early cut inside
    a +/-$4.00 wiggle around entry/peak.
  - Trail distance: max($3.00, 1.0 x ATR_M15), capped at $6.50 so a
    volatility spike cannot push the lock back through breakeven.
  - TP1 lock: peak >= +$4.00 -> SL locks breakeven + $0.80.
  - TP2 lock: peak >= +$8.00 -> SL locks +$4.00 (half the TP2 move).
  - TP3: the broker TP is the farther of the old tier TP and the
    structure/release TP, so a 6.8R/9.4R release target is actually
    reachable (old dispatch capped broker TP at 1.8R tier-1).
  - Harvest (Flash Shock / micro-exhaustion full close): only when
    peak >= +$6.00 AND retained pnl >= +$4.00 - never the ~$1 take.
  - V13 early cut: -3.80 -> -5.00 pts (beyond noise), opposite-force
    confirmation still required; hard cut -6.20 unchanged.
  - Rescue cut: system trades -2.00 -> -4.50 pts (master-signal
    opposite >= 70% still required); manual/adopted trades keep the
    tighter -2.00 protection (Dec 4 lesson).
  - 360 invalidation flip: floating-loss depth -2.00 -> -4.50 pts.

Synthetic-verified only. No backtest, no DEMO run, no profit promise.
"""

V21_5_NOISE_BAND_PTS = 4.00
V21_5_TRAIL_MIN_DIST_PTS = 3.00
V21_5_TRAIL_MAX_DIST_PTS = 6.50
V21_5_TP1_PEAK_PTS = 4.00
V21_5_TP1_LOCK_PTS = 0.80
V21_5_TP2_PEAK_PTS = 8.00
V21_5_TP2_LOCK_PTS = 4.00
V21_5_HARVEST_MIN_PEAK_PTS = 6.00
V21_5_HARVEST_MIN_RETAIN_PTS = 4.00
V21_5_EARLY_CUT_PTS = -5.00
V21_5_HARD_CUT_PTS = -6.20
V21_5_RESCUE_PTS_SYSTEM = -4.50
V21_5_RESCUE_PTS_MANUAL = -2.00
V21_5_FLIP_MIN_LOSS_PTS = -4.50


def v21_5_trail_distance(atr_m15=None):
    """Trail distance in points: max($3.00, 1.0xATR_M15), cap $6.50."""
    dist = V21_5_TRAIL_MIN_DIST_PTS
    try:
        atr = float(atr_m15) if atr_m15 is not None else 0.0
    except (TypeError, ValueError):
        atr = 0.0
    if atr > 0:
        dist = max(dist, 1.0 * atr)
    return round(min(dist, V21_5_TRAIL_MAX_DIST_PTS), 2)


def v21_5_lock_pts(peak_pts, atr_m15=None):
    """Locked profit points for a runner whose peak reached peak_pts.

    Returns None while the peak is inside the $4.00 noise band (no
    trailing at all - an adverse $1.50-2.50 wiggle cannot cut).
    Otherwise the best of: wide trail (peak - trail distance),
    TP1 lock (BE + $0.80 at peak >= $4), TP2 lock (+$4 at peak >= $8).
    """
    try:
        peak = float(peak_pts)
    except (TypeError, ValueError):
        return None
    if peak < V21_5_NOISE_BAND_PTS:
        return None
    lock = peak - v21_5_trail_distance(atr_m15)
    if peak >= V21_5_TP1_PEAK_PTS:
        lock = max(lock, V21_5_TP1_LOCK_PTS)
    if peak >= V21_5_TP2_PEAK_PTS:
        lock = max(lock, V21_5_TP2_LOCK_PTS)
    return round(lock, 2)


def v21_5_runner_sl(direction, entry_price, peak_pts, atr_m15=None):
    """SL price for the whole runner, or None inside the noise band."""
    lock = v21_5_lock_pts(peak_pts, atr_m15)
    if lock is None:
        return None
    entry = float(entry_price)
    if str(direction).upper() == "BUY":
        return round(entry + lock, 2)
    return round(entry - lock, 2)


def v21_5_harvest_allowed(peak_pts, pnl_pts):
    """Full-close harvest only beyond noise: peak >= $6, retain >= $4.

    A pullback from +$1.20 (or any sub-$6 peak) never harvest-closes;
    the runner rides under the wide trail / TP locks instead.
    """
    try:
        return (float(peak_pts) >= V21_5_HARVEST_MIN_PEAK_PTS
                and float(pnl_pts) >= V21_5_HARVEST_MIN_RETAIN_PTS)
    except (TypeError, ValueError):
        return False


def v21_5_early_cut(pnl_pts, opposite_force):
    """V13 early invalidation cut, widened beyond the noise band.

    Adverse -1.50..-2.50 (and anything above -5.00) never cuts.
    -5.00..-6.20 cuts only with opposite-force confirmation;
    <= -6.20 is the unchanged hard cut.
    """
    try:
        pnl = float(pnl_pts)
    except (TypeError, ValueError):
        return False
    if pnl <= V21_5_HARD_CUT_PTS:
        return True
    return pnl <= V21_5_EARLY_CUT_PTS and bool(opposite_force)


def v21_5_rescue_threshold_pts(is_manual_trade):
    """Rescue-cut depth: system beyond noise, manual keeps protection."""
    return (V21_5_RESCUE_PTS_MANUAL if is_manual_trade
            else V21_5_RESCUE_PTS_SYSTEM)


def v21_5_broker_tp(direction, current_price, tier_tp, structure_tp):
    """Broker TP = farther of tier TP and structure/release TP.

    Old dispatch placed tier-1 TP at 1.8R, so a 6.8R/9.4R release
    target could never be reached. The runner is protected by the
    wide trail + TP1/TP2 locks; the broker TP is the final target.
    """
    price = float(current_price)
    candidates = []
    for tp in (tier_tp, structure_tp):
        try:
            tp = float(tp)
        except (TypeError, ValueError):
            continue
        if tp <= 0:
            continue
        if str(direction).upper() == "BUY" and tp > price:
            candidates.append(tp)
        elif str(direction).upper() == "SELL" and tp < price:
            candidates.append(tp)
    if not candidates:
        return round(float(tier_tp), 2) if tier_tp else 0.0
    if str(direction).upper() == "BUY":
        return round(max(candidates), 2)
    return round(min(candidates), 2)
