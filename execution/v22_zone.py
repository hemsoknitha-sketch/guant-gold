# -*- coding: utf-8 -*-
"""
Quant Gold V22 - Structure Zone clarity + risk-based sizing (2026-12-22)
========================================================================
Sinath's approved design: "V22: Zone clear + size max 0.5 oz by risk".

Diagnosis it answers (Dec 21 live evidence): pendings armed at near
M15 levels (RANGE_LOW / ORDER_BLOCK) with SL clamped $4-9 inside
gold's $2-5 noise; V13 early cut closed at -5.00/-5.05 pts before
the trend could run. Zone calculation was unclear, SL/trailing sat
inside noise, entries fell into the same Smart Money trap.

V22 changes ONLY the V21 structure-pending path, additively:
  1. ZONE QUALITY GATE: a candidate arms only when its zone scores
     >= V22_ZONE_MIN_SCORE (H4/H1 bias, M15 regime/edge, zone kind,
     displacement/freshness when known, liquidity sweep footprint,
     A tier). Every arm logs [V22 ZONE] with type/TF/score and the
     FULL precomputed plan (trigger, SL, TP1, TP2, TP3) stored in
     the pending (Pending In Memory). Release rechecks R:R only;
     the plan is never recomputed at release.
  2. SESSION / NEWS PRE-ARM MAP: before Asia (23:00 UTC), London
     (08:00 UTC) and New York (13:30 UTC) opens, and in the V16
     news-arm window, the engine logs one [V22 SESSION MAP] line
     (H4/H1 bias, M15 regime, armed zones) and arms from that map.
     The macro block + spread gate during the news spike itself are
     UNCHANGED (no entry into the spike).
  3. STRUCTURAL SL: beyond the anchor / liquidity cluster plus an
     ATR buffer - the old $9 cap that forced SL inside noise is
     gone for V22 pendings. Disclosed maximum SL distance
     V22_SL_MAX_DIST ($25). Beyond that, or when even the minimum
     practical size would risk more than the budget, the trade is
     skipped: [V22 SL TOO FAR].
  4. RISK-BASED SIZING (replaces the 0.25 oz fixed floor for V22
     pendings only): risk budget = min($2.25, max($1.00, avail*6%));
     size = risk / SL distance, rounded DOWN to 0.01 oz so the
     budget is never exceeded, capped at 0.50 oz, minimum practical
     0.05 oz. No entries at avail <= $10 (unchanged). [V22 SIZE].
     Exact math at $2.00 risk: SL $3 -> 0.50 oz (cap, risk $1.50);
     SL $9 -> 0.22 oz (risk $1.98); SL $15 -> 0.13 oz (risk $1.95).
  5. EXIT (V22 structure trades only, tagged V22_STRUCTURE):
     no dollar-based early cut (V13 early invalidation + V15 rescue
     + time stop + shock/exhaustion/APEX harvest disabled for these
     trades); the only early exit is STRUCTURAL INVALIDATION - an
     M15 close through the zone beyond the SL side [V22
     INVALIDATION] - plus the broker SL itself. Trailing starts
     only after TP1 is reached (or a new structure level forms on
     the profit side); TP1 locks SL at breakeven+buffer, TP2 locks
     SL at the TP1 area, TP3 is the broker TP. Partial close stays
     disabled (Capital.com DELETE closes the whole row).

UNCHANGED: V21.3 One Brain direction veto, V21.5 exit for non-V22
trades, V21.6 M15+H1 alignment, V21.7 arm/release direction gate,
V21.9 account identity guard, spread > $3 block, macro block,
R:R >= 2.0 at release (against TP2), proximity/no-chase, consumed
pendings, loss halt, SIZE BLOCK <= $10.

HONEST LIMITS: a clear zone is still a probability, never a
guarantee - Smart Money sweeps clear zones too, which is exactly
why SL sits beyond the cluster and size is risk-capped. W1/MN are
bias context only (SL by W1 would be tens of dollars; W1/MN candle
data is still SKIPPED live - see v21_structure V21.1 note).
Synthetic-verified only. No backtest, no DEMO run, no profit promise.

Pure stdlib, imports nothing from the repo (unit-testable standalone).
"""

import math
import time

# --- Zone quality gate -------------------------------------------------
V22_ZONE_MIN_SCORE = 60          # of 100; below this the zone is unclear
# --- Structural SL ------------------------------------------------------
V22_SL_BUFFER_ATR = 0.30         # buffer beyond anchor/cluster (x ATR_M15)
V22_SL_BUFFER_MIN_USD = 0.50     # ... but never less than $0.50 beyond
V22_SL_MIN_DIST = 3.00           # SL never closer than $3 (inside noise)
V22_SL_MAX_DIST = 25.00          # disclosed maximum SL distance
# --- Risk-based sizing ---------------------------------------------------
V22_RISK_MIN_USD = 1.00
V22_RISK_MAX_USD = 2.25
V22_RISK_AVAIL_FRAC = 0.06       # 6% of available balance
V22_SIZE_MAX_OZ = 0.50           # Sinath's cap: max 0.5 oz
V22_SIZE_MIN_OZ = 0.05           # minimum practical size
V22_MIN_BALANCE_USD = 10.00      # no entries at/below (unchanged rule)
# --- TP plan (multiples of SL distance, structure level wins if farther)
V22_TP1_R = 1.50
V22_TP2_R = 2.50                 # release R:R gate (>=2.0) uses TP2
V22_TP3_R = 4.00
V22_TP1_LOCK_BUFFER_USD = 0.80   # TP1 reached -> SL = entry +/- $0.80
# --- Sessions (UTC): pre-arm window opens this long before the open ----
V22_SESSIONS_UTC = (("ASIA", 23 * 60), ("LONDON", 8 * 60),
                    ("NEW_YORK", 13 * 60 + 30))
V22_SESSION_PREARM_MINUTES = 30
V22_SESSION_POSTARM_MINUTES = 30


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _regime(states, tf):
    st = (states or {}).get(tf) or {}
    return str(st.get("regime", "RANGE") or "RANGE").upper()


def zone_quality(cand, states, pools=None, grabs=None):
    """Score a candidate zone 0-100 and explain it. Returns
    (score, reasons list). Clear-zone criteria (additive points):
      +25 H1 regime agrees with direction (bias)
      +15 H4 regime agrees (higher bias; RANGE = 0, opposing = -15)
      +20 M15 trend agrees, or M15 RANGE with price at the traded edge
      +15 zone kind: ORDER_BLOCK/FVG/BOS_RETEST (range edge = +8)
      +10 A tier (BOS retest + on-level M5 event + trend)
      +10 liquidity footprint: a pool rests beyond the zone on the SL
          side (stops to sweep before the move) or a grab already
          swept the opposite side in the trade direction
      +5  displacement/freshness known-strong (OB disp >= 2 ATR is
          already required by find_order_blocks; FVG gap >= $1)
    Opposing H1 (-25) or opposing M15 trend (-20) makes a zone
    unclear no matter what else it has - that is the Dec 18 trap."""
    cand = cand or {}
    direction = str(cand.get("direction", "")).upper()
    kind = str(cand.get("level_kind", "")).upper()
    tier = str(cand.get("tier", "")).upper()
    trigger = _f(cand.get("trigger"))
    score = 0
    reasons = []
    want = "TREND_UP" if direction == "BUY" else "TREND_DOWN"
    opp = "TREND_DOWN" if direction == "BUY" else "TREND_UP"

    h1 = _regime(states, "H1")
    if h1 == want:
        score += 25
        reasons.append("H1 bias agrees")
    elif h1 == opp:
        score -= 25
        reasons.append("H1 bias OPPOSES")
    h4 = _regime(states, "H4")
    if h4 == want:
        score += 15
        reasons.append("H4 bias agrees")
    elif h4 == opp:
        score -= 15
        reasons.append("H4 bias OPPOSES")
    m15 = (states or {}).get("M15") or {}
    m15_regime = str(m15.get("regime", "RANGE") or "RANGE").upper()
    if m15_regime == want:
        score += 20
        reasons.append("M15 trend agrees")
    elif m15_regime == opp:
        score -= 20
        reasons.append("M15 trend OPPOSES")
    elif m15_regime == "RANGE":
        pct = _f(m15.get("range_pct"), 0.5)
        at_edge = (direction == "BUY" and pct <= 0.35) or \
                  (direction == "SELL" and pct >= 0.65)
        if at_edge:
            score += 20
            reasons.append("M15 range edge")
        else:
            reasons.append("M15 range mid-zone")
    if kind in ("ORDER_BLOCK", "FVG", "BOS_RETEST"):
        score += 15
        reasons.append(kind)
    elif kind in ("RANGE_LOW", "RANGE_HIGH"):
        score += 8
        reasons.append(kind)
    if tier == "A":
        score += 10
        reasons.append("tier A")
    # Liquidity footprint.
    footprint = False
    for p in (pools or []):
        if not isinstance(p, dict):
            continue
        px = _f(p.get("price"))
        pk = str(p.get("kind", "")).upper()
        # Stops resting beyond the zone on the SL side: SSL below a
        # BUY zone, BSL above a SELL zone.
        if direction == "BUY" and pk == "SSL" and 0 < px < trigger:
            footprint = True
        if direction == "SELL" and pk == "BSL" and px > trigger > 0:
            footprint = True
    for g in (grabs or []):
        if not isinstance(g, dict):
            continue
        gk = str(g.get("kind", "")).upper()
        # A grab that already swept stops in the trade direction:
        # SSL grab precedes UP (BUY), BSL grab precedes DOWN (SELL).
        if direction == "BUY" and gk == "SSL":
            footprint = True
        if direction == "SELL" and gk == "BSL":
            footprint = True
    if footprint:
        score += 10
        reasons.append("liquidity footprint")
    if _f(cand.get("disp_atr")) >= 2.0 or _f(cand.get("gap_pts")) >= 1.0:
        score += 5
        reasons.append("displacement")
    return (max(0, min(100, score)), reasons)


def structural_sl(direction, trigger, anchor, atr_m15, pools=None):
    """SL beyond the anchor / liquidity cluster + ATR buffer.
    Returns (sl_price, sl_dist, ok, reason). No $9 cap: if the
    cluster sits $14 away the SL sits beyond $14 and SIZE shrinks
    (risk sizing), instead of SL being dragged inside noise.
    ok=False ([V22 SL TOO FAR]) when dist > V22_SL_MAX_DIST."""
    d = str(direction or "").upper()
    trig = _f(trigger)
    anch = _f(anchor)
    atr = _f(atr_m15)
    buffer = max(V22_SL_BUFFER_MIN_USD, V22_SL_BUFFER_ATR * atr)
    if d not in ("BUY", "SELL") or trig <= 0:
        return (0.0, 0.0, False, "[V22 SL TOO FAR] bad direction/trigger")
    # Cluster extreme on the SL side: anchor, extended by any pool
    # resting beyond it (stops cluster) within the max distance.
    extreme = anch
    for p in (pools or []):
        if not isinstance(p, dict):
            continue
        px = _f(p.get("price"))
        pk = str(p.get("kind", "")).upper()
        if d == "BUY" and pk == "SSL" and 0 < px < trig:
            extreme = px if extreme <= 0 else min(extreme, px)
        if d == "SELL" and pk == "BSL" and px > trig:
            extreme = px if extreme <= 0 else max(extreme, px)
    if d == "BUY":
        sl = (extreme - buffer) if 0 < extreme < trig else trig - max(
            V22_SL_MIN_DIST, 1.0 * atr)
        # Never inside the noise minimum.
        sl = min(sl, trig - V22_SL_MIN_DIST)
    else:
        sl = (extreme + buffer) if extreme > trig else trig + max(
            V22_SL_MIN_DIST, 1.0 * atr)
        sl = max(sl, trig + V22_SL_MIN_DIST)
    sl = round(sl, 2)
    dist = round(abs(trig - sl), 2)
    if dist > V22_SL_MAX_DIST:
        return (sl, dist, False,
                "[V22 SL TOO FAR] %s trigger $%.2f structural SL $%.2f "
                "is $%.2f away (> max $%.2f) - trade skipped, SL is "
                "never dragged inside the cluster" % (
                    d, trig, sl, dist, V22_SL_MAX_DIST))
    return (sl, dist, True, "")


def tp_levels(direction, trigger, sl_dist, next_level=0.0):
    """Precomputed TP1/TP2/TP3 at arm time. The next structure level
    wins for TP1 when it is farther than 1.5R; TP2/TP3 keep at
    least their R multiples beyond TP1 so the ladder never inverts.
    Returns (tp1, tp2, tp3)."""
    d = str(direction or "").upper()
    trig = _f(trigger)
    dist = _f(sl_dist)
    sign = 1 if d == "BUY" else -1
    tp1 = trig + sign * V22_TP1_R * dist
    nxt = _f(next_level)
    if nxt > 0 and (nxt - trig) * sign > V22_TP1_R * dist:
        tp1 = nxt
    tp2 = trig + sign * V22_TP2_R * dist
    if (tp2 - tp1) * sign < 0.5 * dist:
        tp2 = tp1 + sign * 0.5 * dist
    tp3 = trig + sign * V22_TP3_R * dist
    if (tp3 - tp2) * sign < 0.5 * dist:
        tp3 = tp2 + sign * 0.5 * dist
    return (round(tp1, 2), round(tp2, 2), round(tp3, 2))


def build_plan(cand, states, atr_m15, pools=None, grabs=None):
    """Full Pending-In-Memory plan for one candidate, or (None,
    reason) when the zone is unclear / SL too far. The plan is
    stored on the pending dict itself (v22_* keys + sl/tp) so the
    release path uses it verbatim and only rechecks R:R."""
    direction = str((cand or {}).get("direction", "")).upper()
    trigger = _f((cand or {}).get("trigger"))
    score, reasons = zone_quality(cand, states, pools=pools, grabs=grabs)
    if score < V22_ZONE_MIN_SCORE:
        return (None, "[V22 ZONE] %s %s @ $%.2f score %d < %d (%s) - "
                "zone unclear, not armed" % (
                    direction, str(cand.get("level_kind", "?")), trigger,
                    score, V22_ZONE_MIN_SCORE, ", ".join(reasons) or "no evidence"))
    sl, sl_dist, ok, why = structural_sl(
        direction, trigger, cand.get("anchor"), atr_m15, pools=pools)
    if not ok:
        return (None, why)
    tp1, tp2, tp3 = tp_levels(direction, trigger, sl_dist,
                              cand.get("next_level"))
    plan = {
        "v22": True,
        "v22_zone_score": score,
        "v22_zone_reasons": reasons,
        "v22_zone_level": round(trigger, 2),
        "v22_invalidation_level": round(_f(cand.get("anchor")), 2),
        "sl": sl,
        "sl_dist": sl_dist,
        "tp": tp2,            # release R:R gate target (>= 2.0R)
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "tp_dist": round(abs(tp2 - trigger), 2),
        "rr": round(abs(tp2 - trigger) / sl_dist, 2) if sl_dist else 0.0,
    }
    return (plan, "")


def risk_budget(avail):
    """Risk budget USD for one V22 trade: min($2.25, max($1.00,
    avail*6%)). avail None/unreadable -> $1.00 floor budget (the
    caller still applies the <= $10 block on a KNOWN balance)."""
    a = _f(avail, -1.0)
    if a < 0:
        return V22_RISK_MIN_USD
    return round(min(V22_RISK_MAX_USD,
                     max(V22_RISK_MIN_USD, a * V22_RISK_AVAIL_FRAC)), 2)


def risk_size(avail, sl_dist):
    """Risk-based size. Returns (size_oz, blocked, reason).
    size = budget / SL distance, rounded DOWN to 0.01 oz (budget
    never exceeded), capped 0.50 oz. Blocked when: known avail
    <= $10 (unchanged rule), SL distance unreadable, or the size
    would fall below the 0.05 oz practical minimum ([V22 SL TOO
    FAR] - the structural SL is too wide for this balance)."""
    a = None
    try:
        a = float(avail) if avail is not None else None
    except (TypeError, ValueError):
        a = None
    if a is not None and a <= V22_MIN_BALANCE_USD:
        return (0.0, True, "[V22 SIZE BLOCK] balance <= $10.00 "
                "(avail $%.2f) - no new entries" % a)
    dist = _f(sl_dist)
    if dist <= 0:
        return (0.0, True, "[V22 SL TOO FAR] SL distance unreadable - "
                "trade skipped")
    budget = risk_budget(a)
    raw = budget / dist
    size = math.floor(raw * 100.0) / 100.0
    if size > V22_SIZE_MAX_OZ:
        size = V22_SIZE_MAX_OZ
    if size < V22_SIZE_MIN_OZ:
        return (0.0, True, "[V22 SL TOO FAR] SL $%.2f away needs size "
                "%.2f oz < min %.2f oz at risk budget $%.2f - trade "
                "skipped" % (dist, size, V22_SIZE_MIN_OZ, budget))
    return (round(size, 2), False,
            "[V22 SIZE] risk $%.2f / SL dist $%.2f -> %.2f oz "
            "(actual risk $%.2f, cap %.2f oz)" % (
                budget, dist, size, size * dist, V22_SIZE_MAX_OZ))


def session_window(now_ts=None):
    """Which session pre-arm window are we in? Returns
    (session_name, minutes_to_open) or (None, None). Window:
    30 min before to 30 min after the UTC open (Asia 23:00,
    London 08:00, New York 13:30)."""
    ts = float(now_ts if now_ts is not None else time.time())
    mins = int((ts % 86400) // 60)
    for name, open_min in V22_SESSIONS_UTC:
        delta = (open_min - mins) % 1440
        if delta <= V22_SESSION_PREARM_MINUTES:
            return (name, delta)
        since = (mins - open_min) % 1440
        if since <= V22_SESSION_POSTARM_MINUTES:
            return (name, -since)
    return (None, None)


def session_map_line(states, price, armed, session_name, news_phase=""):
    """One [V22 SESSION MAP] log line: bias + armed zones, computed
    BEFORE the session/news move so pendings wait in memory with a
    full plan instead of being calculated during the spike."""
    zones = []
    for p in (armed or []):
        if not isinstance(p, dict):
            continue
        zones.append("%s %s $%.2f score %s SL $%.2f TP1 $%.2f TP2 $%.2f TP3 $%.2f" % (
            str(p.get("direction", "?")), str(p.get("level_kind", "?")),
            _f(p.get("trigger")), str(p.get("v22_zone_score", "?")),
            _f(p.get("sl")), _f(p.get("tp1")), _f(p.get("tp2")),
            _f(p.get("tp3"))))
    return ("[V22 SESSION MAP] %s%s price $%.2f | H4 %s H1 %s M15 %s | "
            "armed zones: %s" % (
                session_name or "NEWS",
                (" (%s)" % news_phase) if news_phase else "",
                _f(price), _regime(states, "H4"), _regime(states, "H1"),
                _regime(states, "M15"),
                "; ".join(zones) if zones else "none clear"))


def structural_invalidation(direction, invalidation_level, sl,
                            m15_last_close):
    """True only on STRUCTURAL invalidation: an M15 close through
    the zone anchor / liquidity cluster (the invalidation level the
    plan was built on), on the SL side. A dollar loss alone
    (adverse $1-3, or any pts) NEVER invalidates a V22 trade - that
    was the panic-trailing failure. The broker SL (beyond the
    cluster + buffer) remains the hard floor; this close can exit
    before it when structure is proven broken. When the anchor is
    unknown (restart), the SL itself is the line."""
    d = str(direction or "").upper()
    line = _f(invalidation_level) or _f(sl)
    close = _f(m15_last_close)
    if d not in ("BUY", "SELL") or close <= 0 or line <= 0:
        return False
    return close < line if d == "BUY" else close > line


def v22_exit_decision(direction, entry, peak_pts, pnl_pts, tp1, tp2,
                      new_structure_level=0.0):
    """V22 exit state machine (pure). Returns dict:
      trail_allowed: trailing may run (only after TP1 reached, or a
        new structure level formed on the profit side beyond entry)
      lock_sl: SL price to ratchet to (None = leave SL untouched)
      stage: HOLD / TP1_LOCKED / TP2_LOCKED
    No dollar early cut exists here by design."""
    d = str(direction or "").upper()
    sign = 1 if d == "BUY" else -1
    e = _f(entry)
    peak = _f(peak_pts)
    t1 = _f(tp1)
    t2 = _f(tp2)
    tp1_dist = (t1 - e) * sign if t1 > 0 else 0.0
    tp2_dist = (t2 - e) * sign if t2 > 0 else 0.0
    new_struct = _f(new_structure_level)
    struct_formed = new_struct > 0 and (new_struct - e) * sign > 0
    if tp2_dist > 0 and peak >= tp2_dist:
        # TP2 reached: lock SL at the TP1 area.
        return {"trail_allowed": True, "stage": "TP2_LOCKED",
                "lock_sl": round(t1, 2) if t1 > 0 else None}
    if tp1_dist > 0 and peak >= tp1_dist:
        return {"trail_allowed": True, "stage": "TP1_LOCKED",
                "lock_sl": round(e + sign * V22_TP1_LOCK_BUFFER_USD, 2)}
    if struct_formed:
        return {"trail_allowed": True, "stage": "HOLD",
                "lock_sl": round(new_struct, 2)}
    return {"trail_allowed": False, "stage": "HOLD", "lock_sl": None}
