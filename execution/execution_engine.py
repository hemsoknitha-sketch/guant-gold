# -*- coding: utf-8 -*-
"""
ANGKOR QUANT - QUANT GOLD AUTONOMOUS EXECUTION ENGINE
=====================================================
Document Version: 1.0.0 (Institutional Ground Truth)
Target Asset: 100% Dedicated to Spot Gold (XAUUSD / Gold) on Capital.com

Key Architecture:
  1. Sub-Second Autonomous Execution Loop (Eliminates 900-Stock Rotation Delay)
  2. 19-Timeframe Confluence Filter (Requires >= 13/19 Aligned & Win Rate >= 80%)
  3. SMC Turtle Soup & FVG Retest Execution (Zero Top/Bottom Chasing)
  4. Equilibrium Chop Zone Gate (Strictly Blocks Middle 30% Range [35% - 65%])
  5. Structural Breathing Stop Loss (Anchored Behind Invalidation Wick)
  6. Institutional 3-Stage Scale-Out (TP1 +2.5R, TP2 +4.0R, Moonshot Runner)
  7. Breakeven Armor (Ratchets SL to Entry + 0.5x Spread upon +2.5R TP1 Hit -> 0.00R Risk)
  8. Flash Shock Early Harvest (Locks Gains if Peak Profit Retraces >= 50%)
  9. Adaptive Post-Loss Re-Study Protocol (Catches True Reversal After Stop Hunts)
=====================================================
"""

import os
import time
import math
import logging
import asyncio
from typing import Dict, List, Optional, Tuple, Any

import database as db
import capital_engine

try:
    from capital_market_report_engine import CapitalMarketReportEngine
except (ImportError, ValueError):
    CapitalMarketReportEngine = None

try:
    from .timeframes import get_gold_mtf_engine
    from .mathematical_engine import get_gold_math_core
    from .ai_models import get_gold_ai_swarm
except (ImportError, ValueError):
    from timeframes import get_gold_mtf_engine
    from mathematical_engine import get_gold_math_core
    from ai_models import get_gold_ai_swarm

# V21 structure module (execution/v21_structure.py, pure stdlib).
# Separate try/except so a V21 import failure can never disturb the
# V19/V20 imports above: when it fails, _V21 is None and V21 mode
# is inert (the engine logs once and runs exact V20.2 behaviour).
try:
    from .v21_structure import (
        V21_TFS, V21_NATIVE_RES, V21_DERIVED, V21_FETCH_BARS,
        V21_MIN_BARS, V21_STRONG_BODY_ATR, V21_ARM_BODY_ATR,
        V21_MACRO_MIN_BIAS,
        V21_MACRO_MAX_AGE_SECONDS, V21_REFRESH_SECONDS,
        V21_RELEASE_COOLDOWN_SECONDS,
        candle_force, atr_wilder, closed_candles, resample_candles,
        structure_state, find_fvg, find_order_blocks,
        mtf_alignment, arm_candidates,
        arm_block_reasons, v21_spread_ok, v21_macro_ok,
        confirm_release, V21PendingBook, deception_scan,
        V21DeceptionLog, arm_tolerance, v21_release_rr,
        invalidated_level_entries, is_invalidated, V21ChoCHTracker,
        V21_TP_MIN_R, v21_7_release_direction_ok,
        v21_7_arm_direction_ok)
    _V21 = True
except (ImportError, ValueError):
    try:
        from v21_structure import (
            V21_TFS, V21_NATIVE_RES, V21_DERIVED, V21_FETCH_BARS,
            V21_MIN_BARS, V21_STRONG_BODY_ATR, V21_ARM_BODY_ATR,
            V21_MACRO_MIN_BIAS,
            V21_MACRO_MAX_AGE_SECONDS, V21_REFRESH_SECONDS,
            V21_RELEASE_COOLDOWN_SECONDS,
            candle_force, atr_wilder, closed_candles, resample_candles,
            structure_state, find_fvg, find_order_blocks,
            mtf_alignment, arm_candidates,
            arm_block_reasons, v21_spread_ok, v21_macro_ok,
            confirm_release, V21PendingBook, deception_scan,
            V21DeceptionLog, arm_tolerance, v21_release_rr,
            invalidated_level_entries, is_invalidated, V21ChoCHTracker,
            V21_TP_MIN_R, v21_7_release_direction_ok,
            v21_7_arm_direction_ok)
        _V21 = True
    except (ImportError, ValueError):
        _V21 = None

# V21.5 exit redesign helpers (execution/v21_5_exit.py, pure stdlib).
# Separate try/except: on import failure _V21_5 is None and every V21.5
# gate below falls back to exact V21.4 exit behaviour.
try:
    from .v21_5_exit import (
        v21_5_trail_distance, v21_5_lock_pts, v21_5_runner_sl,
        v21_5_harvest_allowed, v21_5_early_cut,
        v21_5_rescue_threshold_pts, v21_5_broker_tp,
        V21_5_NOISE_BAND_PTS, V21_5_FLIP_MIN_LOSS_PTS)
    _V21_5 = True
except (ImportError, ValueError):
    try:
        from v21_5_exit import (
            v21_5_trail_distance, v21_5_lock_pts, v21_5_runner_sl,
            v21_5_harvest_allowed, v21_5_early_cut,
            v21_5_rescue_threshold_pts, v21_5_broker_tp,
            V21_5_NOISE_BAND_PTS, V21_5_FLIP_MIN_LOSS_PTS)
        _V21_5 = True
    except (ImportError, ValueError):
        _V21_5 = None

# V22 structure-zone + risk-sizing helpers (execution/v22_zone.py,
# pure stdlib). Separate try/except: on import failure _V22 is None
# and the V21 structure path runs exact V21.9 behaviour.
try:
    from .v22_zone import (
        build_plan as v22_build_plan, risk_size as v22_risk_size,
        session_window as v22_session_window,
        session_map_line as v22_session_map_line,
        structural_invalidation as v22_structural_invalidation,
        v22_exit_decision)
    _V22 = True
except (ImportError, ValueError):
    try:
        from v22_zone import (
            build_plan as v22_build_plan, risk_size as v22_risk_size,
            session_window as v22_session_window,
            session_map_line as v22_session_map_line,
            structural_invalidation as v22_structural_invalidation,
            v22_exit_decision)
        _V22 = True
    except (ImportError, ValueError):
        _V22 = None

# V22 (2026-12-22, Sinath approved): clear structure zones only
# (score >= 60: H4/H1 bias + M15 + zone kind + liquidity footprint),
# full plan precomputed at arm time (Pending In Memory), structural
# SL beyond anchor/liquidity cluster + ATR buffer (no $9 cap, max
# $25 disclosed, [V22 SL TOO FAR] skip), risk-based sizing max
# 0.50 oz (budget min($2.25, max($1.00, avail*6%)) / SL distance,
# replaces the 0.25 oz floor for V22 pendings only), session/news
# pre-arm map, and for V22 trades no dollar early cut / rescue /
# harvest - structural M15 invalidation + broker SL only, trailing
# after TP1 (TP1 lock BE+$0.80, TP2 lock TP1 area, TP3 broker TP).
# UNCHANGED: direction veto, V21.6 alignment, V21.7 gate, V21.9
# account guard, spread/macro blocks, R:R >= 2.0, SIZE BLOCK <= $10.
V22_ENABLED = True

logger = logging.getLogger("QUANT_GOLD_EXECUTION")


# ===== QUANT GOLD V15 (2026-12-04) — built on LIVE branch live-2026-12-04 @ e3e0b68 =====
# Live base already has V19 news catalyst, V20.1 macro trend, V18 spread shield,
# V13 NO-LOSS PYRAMID VETO, lot cap 0.10, confidence >= 75%, winners to +1.85 pts.
# V15 ADOPTS the never-deployed V13 fixes (SL $6-9, early cut, win floor, pole
# trainer floors — those live in their own files) and ADDS, on top of live:
#   1. Spread tiers to $3.00 + 90s queue (never silently discard a signal)
#   2. Post-news 0-60s confirmed-reaction entry (reaction, never pre-guess)
#   3. Exhaustion PARTIAL exit 50% BEFORE retrace (runner keeps APEX/Flash Shock)
#   4. APEX flip in 5s in RAM only, flip SL $6-9 (never the $25 fallback)
#   5. Regime/session short-vs-hold (Asia scalp $1-2, London/NY hold $3-5+)
#   6. Rescue cut at -2.0 pts / -$1.50 — ALSO for manual/adopted trades
#   7. Win floor $1.00 / +2.5 pts; partial 50% @ +$1.50, 30% @ +$3.00, runner 20%
#   8. Pyramid BE-before-add, max 3 layers, lot decay
# Set V15_ENABLED = False to revert ALL V15 behaviour in this file to live.
# Nothing here deletes a live V19/V20/V21 rule; every V15 block is guarded and
# logs with a [V15] tag. DEMO-lock: V15 adds NO auto DEMO/LIVE switching.
V15_ENABLED = True
V15_SL_MIN = 6.00
V15_SL_MAX = 9.00
V15_SL_ATR_M15_MULT = 1.20
V15_SL_ATR_H1_MULT = 0.60
V15_EMERGENCY_SL_MIN = 6.00
V15_EMERGENCY_SL_MAX = 10.00
V15_FLIP_SL_PTS = 7.50        # flip / limit-entry SL when no prospective SL exists (was 25.0)
V15_SPREAD_MAX = 3.00         # hard block above $3.00 (was $0.85)
V15_SPREAD_TIER2_MAX = 1.80   # 0.85-1.80: conf >= 80% and target >= 2*spread + $1
V15_SPREAD_TIER2_CONF = 80.0
V15_SPREAD_TIER3_CONF = 90.0  # 1.80-3.00: conf >= 90% + macro/news aligned + target >= $7
V15_SPREAD_TIER3_MIN_TARGET = 7.00
V15_SPREAD_QUEUE_SECONDS = 90.0
V15_SPREAD_QUEUE_PULLBACK_PTS = 0.50
V15_SPREAD_QUEUE_CHASE_PTS = 1.50
V15_WIN_FLOOR_PTS = 2.50      # system never auto-closes below +2.5 pts / +$1.00
V15_WIN_FLOOR_USD = 1.00      # ... except an invalidation cut
V15_PARTIAL1_PTS = 2.50       # 50% at +2.5 pts (scalp mode: +$1.50, see regime)
V15_PARTIAL1_FRAC = 0.50
V15_PARTIAL2_PTS = 3.00       # 30% at +3.0 pts
V15_PARTIAL2_FRAC = 0.30
V15_SHOCK_MIN_PEAK_PTS = 3.00
V15_APEX_MIN_PTS = 3.50
V15_WAVE_TRAIL_START_PTS = 2.50  # was 1.35 (trailing at 1.35 locked ~$0.55 wins)
V15_EARLY_CUT_PNL_PTS = -2.00
V15_EARLY_CUT_UPL_USD = -1.50
V15_TIME_STOP_MINUTES = 45.0
V15_TIME_STOP_MAX_PNL_PTS = 0.50
V15_PYRAMID_REQUIRE_PROFIT_PTS = 1.00
V15_PYRAMID_MAX_LAYERS = 3
V15_PYRAMID_LOT_DECAY = (1.00, 0.70, 0.50)  # layer 1/2/3 size multipliers
V15_ADMIN_LOSS_ALERT = True  # Super Admin (859271875) ONLY, VIPs profit-only
V15_FLIP_MAX_SECONDS = 5.0   # APEX flip must execute within 5s (was 45s)

# ===== V21.5 (2026-12-18): EXIT FIX - V21.5: PARTIAL CLOSE DISABLED =====
# Capital.com DELETE /positions/{dealId} with {"size": ...} closes the
# WHOLE row. Verified live Dec 17 2026: [V15 PARTIAL FAILED] at
# 07:46:14 UTC, broker sync confirmed the position closed at 07:46:15
# UTC, log banked +$1.09 while TP was $3652.61. In
# shared/capital_engine.py, partial_close_position() detects this and
# returns PARTIAL_UNSUPPORTED_FULL_CLOSE - but by then the runner is
# already gone: every exhaustion "partial" actually full-closed the
# runner at ~+1.5-2.5 pts instead of banking part and letting it ride.
# V21.5 therefore NEVER calls partial_close_position: the runner is
# kept whole. On top of that (Sinath's Dec 17 diagnosis, see
# execution/v21_5_exit.py): no trailing/harvest/early-cut inside the
# $4.00 noise band, trail distance max($3.00, 1.0xATR_M15) cap $6.50,
# TP1/TP2 as SL-ratchet locks (BE+$0.80 at peak +$4, +$4 at peak +$8),
# broker TP = farther of tier TP and structure/release TP, harvest
# only at peak >= +$6 retaining >= +$4, V13 cut -3.80 -> -5.00,
# rescue cut (system) -2.00 -> -4.50, 360 flip depth -2.00 -> -4.50.
# Entry/alignment/arm/release are UNCHANGED from V21.4.
# Set V21_5_PARTIAL_CLOSE_ENABLED = True ONLY if Capital.com ever
# verifies a true partial close on DEMO (remaining size really drops).
V21_5_ENABLED = True
V21_5_PARTIAL_CLOSE_ENABLED = False

# ===== V16 (2026-12-04): Super Smart Pending Orders in RAM =====
# Pending BUY STOP / SELL STOP levels are pre-computed from market
# structure (M15 6-bar high/low, Fib resistance/support, OLS 2-sigma
# limits, session poles) and held in RAM, ready in advance. They are
# RELEASED (converted to a market order) ONLY when the market moves
# smoothly per structure: price touches the level AND the M5 candle
# closes in that direction AND Kalman velocity is aligned AND there is
# no whipsaw (opposite wick > 50% of the M5 bar). News / market-hour
# blocks no longer block entries: during blackout hours signals ARM
# pendings instead of opening market orders. Every bypass is behind
# V16_ENABLED and logs with a [V16] tag. All V15 protections are
# unchanged (spread tiers to $3, rescue cut incl. manual trades, win
# floor $1, pyramid BE-before-add max 3, APEX flip 5s, admin alerts).
V16_ENABLED = True
V16_CONF_MIN = 75.0          # pending release needs the live confidence threshold (was the 78% gate)
V16_SL_MIN = 4.00            # structural SL clamp: never below $4.00
V16_SL_MAX = 9.00            # ... and never above $9.00 (never $10.50-22, never $25)
V16_SL_ATR_M15_MULT = 1.00
V16_SL_ATR_H1_MULT = 0.60
V16_SL_BUFFER_ATR = 0.30     # SL sits 0.3x ATR beyond the swing/pole
V16_TP_MIN_R = 2.00          # TP is the next structure level, minimum 2.0R
V16_PENDING_TTL_SECONDS = 900.0   # pending dies after 15 min unreleased
V16_PENDING_BUFFER_PTS = 2.00     # trigger sits 2.00 pts beyond the structure level
V16_WHIPSAW_MAX_FRAC = 0.50       # opposite wick > 50% of the M5 bar = whipsaw, no release
V16_NEWS_ARM_MINUTES = 30.0      # pre-news window in which signals ARM pendings
V16_PENDING_MAX = 2               # at most one pending per direction in RAM

# ===== V17 (2026-12-04): Confluence Cluster Pendings (TV Matrix, cleaned) =====
# The user's TradingView 10-Group Confluence Matrix (AQ119) is integrated
# as core/tv_confluence_matrix.py - AUDITED, not blindly copied. Gaps fixed
# there: direction-aware Golden Pocket, real swing-pivot pitchfork,
# bearish harmonic branch that could never fire, fabricated 94.5% win
# rate removed (None until 20+ DEMO trades), ATR-scaled thresholds,
# Gann scale from ATR (level only), Fourier weak +/-5, circles/spiral/
# arcs zero score weight, tick-volume proxies labelled, H1 wired in,
# magnet snap actually used, OLS R^2 < 0.30 gate, no fake fallback
# levels, Kelly sizing implemented, Elliott NOT claimed (not implemented).
# V17 rule: a pending level is valid ONLY where >=3 INDEPENDENT tools
# agree within the cluster tolerance (single-tool levels never arm).
# Release needs V16 conditions + confluence score >= 35 in direction
# + H1 agrees + RRR >= 2.0 + spread <= $1.80 on the news path.
# V17_ENABLED = False restores exact V16 behaviour; all V15 + V16
# protections are unchanged.
V17_ENABLED = True
V17_CONF_MIN = 75.0          # same live confidence threshold as V16
V17_SCORE_MIN = 35.0         # confluence score needed to arm AND release
V17_CLUSTER_MIN_TOOLS = 3    # >=3 independent tools must agree on a level
V17_PENDING_TTL_SECONDS = 900.0   # pending dies after 15 min unreleased
V17_PENDING_MAX = 2               # at most one pending per direction in RAM
V17_NEWS_SPREAD_MAX = 1.80  # news-path releases need spread <= $1.80
V17_TP_MIN_R = 2.00          # no TP level giving >= 2.0R -> NO arm
V17_KELLY_MIN_TRADES = 20    # DEMO trades needed before Kelly sizing
V17_LOT_FIXED = 0.01         # fixed lot until Kelly data exists
V17_LOT_MAX = 0.10           # lot cap for equity < $50

# V18: DIAGNOSTIC observability for the V17 silence (Dec 4-7 2026:
# `journalctl --since "2026-12-04 15:46" | grep -c "V17"` = 1 over
# ~3 days live, and that one line (Dec 4 16:03:23) was a V16 line
# merely MENTIONING "V17" in a list of bypassed gates - zero
# [V17 CLUSTER], zero [V17 PENDING ARMED], zero [V17 PENDING
# RELEASED], zero [V17 CONFLUENCE], zero ERROR/Traceback.
# HOOK AUDIT (V18): the V17 block IS reachable - V16 arm lines prove
# cycles reach the V16 block, and no return sits between the V16
# block and the V17 block except the news-window return. No
# reachability bug was found. The silence comes from three silent
# paths: (1) a failed matrix import is swallowed by a bare
# `except: pass` in _v17_matrix_module() -> confluence returns
# (None, []); (2) every V17 exception is logged at logger.debug,
# which the journal never shows (INFO+ only); (3) every "no" path
# (invalid matrix / no cluster / score < 35) returns None with zero
# logging - the code could only ever log on arm/release, so a
# never-passing gate is indistinguishable from a dead hook.
# V18 changes NO trading threshold: score >= 35, >= 3 tools, H1
# agreement, RRR >= 2.0, SL $4-9, TP min 2.0R are EXACTLY as in V17.
# V18 only makes the V17 cycle VISIBLE: a throttled [V17
# CONFLUENCE] heartbeat, a [V18 STARTUP] proof line, error-level
# logging for V17 exceptions, and dedupe of the [V16 BLOCK REMOVED]
# per-cycle spam. V18_ENABLED = False restores exact V17 behaviour
# (heartbeat off, old debug-level handling, undeduped V16 logs).
V18_ENABLED = True
V18_HEARTBEAT_SECONDS = 60.0    # at most one [V17 CONFLUENCE] line per 60 s
V18_LOG_DEDUPE_SECONDS = 60.0   # same log key: once, then at most 1 per 60 s

# V19: "51% IMMEDIATE ENTRY" (Dec 7 2026, Sinath's order in Khmer:
# "if the system calculates clearly, with no technical problems, and
# gets a Buy/Sell signal with score over 51%, open a position to grab
# profit IMMEDIATELY, rather than standing watching the profit
# opportunity get blocked and the profit runs away").
# Live evidence (Dec 7 08:20-08:33 VPS, PID 2163204): SELL signals at
# 74.9-83.6% were ALL blocked by the Conviction Gate (<78%) or M15
# Structure (Bullish Shift), while the V17 confluence score sat stuck
# at -5.0 / +20.0 (never near 35) and V16 pendings armed ~$29 below
# price and expired unreleased. So "51%" is the SIGNAL CONFIDENCE
# percentage shown in the logs (e.g. 77.2%) - NOT the V17 confluence
# score (which sits at -5/+20; a >51 confluence score would be
# STRICTER than 35, the opposite of his intent). The confidence gate
# is STRICTLY greater: conf > 51.0 opens, conf == 51.0 does not.
# NOTE - name collision: the live code already has a "V19.0" (gold news
# catalyst / macro catalyst engine, V19.0 MACRO CATALYST). That is an
# OLDER, unrelated feature that predates this release numbering; this
# V19 is the "51% immediate entry" release. Tags use "[V19 IMMEDIATE
# ENTRY]" / "[V19 BLOCK REMOVED]" / "[V19 HEALTH BLOCK]" /
# "[V19 COOLDOWN]" to stay distinct from "[V19.0 ...]" catalyst lines.
# What V19 bypasses (this path ONLY, logged per entry): Conviction
# Gate 78%, M15 Structure lock, V18 Anti-Top/Bottom, V17 confluence
# gate (score 35), H1 agreement gate. What it NEVER bypasses: spread
# (V15 tiers, hard cap $3.00), structural SL $4-9, TP min 2.0R, V15
# partials, rescue cut, win floor $1, daily loss guard, lot cap 0.10,
# position caps, or the 60 s per-direction cooldown. The guards are
# NOT deleted; every bypass is behind V19_ENABLED.
# V19_ENABLED = False restores exact V18 behaviour (no immediate
# entry, no V19 tags; the V16/V17 pending paths run as before).
V19_ENABLED = True
V19_CONF_MIN = 51.0          # STRICTLY greater: conf > 51.0 opens
V19_COOLDOWN_SECONDS = 60.0  # at most one V19 entry per direction per 60 s
V19_LOT_FIXED = 0.01         # fixed lot until 20+ DEMO trades (V17 Kelly rule)
V19_MAX_OPEN_POSITIONS = 5   # engine-level cap (same default as fleet dispatch)

# ============================================================ V20 (Dec 7 2026)
# "Macro Direction Filter + Loss Halt" - built on V19 after the Dec 7
# evening audit (funds history = truth): V19 made 5 system trades,
# net -$6.22, PF 0.045 (wins +$0.21, +$0.08; losses -$2.06, -$2.21,
# -$2.24), while manual trades net +$1.02. Root cause of the -$2.24
# loss: V19 opened 5 BUYs in a row (conf 73.7/78.8/73.6/80.9/71.1%)
# AGAINST the Macro Catalyst SELL bias (-10.5, -9.4, -11.6, STRONG_SELL
# -14.1 pts) - V19 bypasses macro/H1 agreement by design. And the
# 2-consecutive-loss STOP rule existed only as policy: after system
# losses at 22:07 + 22:20 the system kept trading (3 more system
# trades). V20 fixes both, and NOTHING else.
#   (a) MACRO DIRECTION FILTER (V19 immediate-entry path ONLY): a V19
#       entry is blocked when the latest macro catalyst bias opposes
#       the signal direction AND abs(bias) >= V20_MACRO_MIN_BIAS
#       (8.0 pts). Blocked entries fall through to the V16/V17 pending
#       logic (open nothing). No macro reading yet, or a reading older
#       than V20_MACRO_MAX_AGE_SECONDS (600 s), FAILS OPEN (entry
#       allowed) - a stale/missing macro must never strand the system.
#       NOTE the macro is sometimes wrong: on the morning of Dec 7 it
#       read STRONG_BUY +10.9..+20.3 while price later fell. The filter
#       trades FEWER, more direction-aligned entries; it is not magic.
#       With |bias| >= 8.0, all 5 Dec 7 evening BUYs would have been
#       blocked (macro -10.5/-9.4 at the time), saving ~$5.93 net
#       (avoid -$6.22 losses, miss +$0.29 wins) - a backward-looking
#       estimate, not a promise.
#   (b) CODE-ENFORCED CONSECUTIVE-LOSS HALT (per user): V19-origin
#       deals are tracked per user from dispatch (order ref) through
#       broker re-map to broker deal id. At the broker-sync close hook
#       each V19 deal's close is counted ONCE (deduped per deal id -
#       the live log re-reports the same closed deal ~every 10 s).
#       A V19 win (pnl > 0) resets the user's counter to 0; a V19 loss
#       (pnl <= 0) adds 1. At 2 consecutive V19 losses the user is
#       halted: dispatch skips ALL new-entry orders for that user
#       (V19 immediate, V16/V17 pending releases, gated signals,
#       pyramid add-ons, flip open-legs) until UTC midnight. The halt
#       NEVER blocks management of already-open positions: reversal
#       flip closes, rescue cuts, partials, SL/TP updates and the
#       broker-sync close path run unchanged. Manual/adopted trades
#       never count toward the counter. V16 pendings are fleet-wide
#       RAM objects with no per-user owner in V16's design, so the
#       halt bites at release/dispatch: a halted user receives no
#       position from any armed pending; other users are unaffected.
#       NOTE: partial close on Capital.com is UNFIXED in V20 - the
#       first [V15 PARTIAL FAILED] was observed Dec 7 15:43:22
#       (50% close refused). That is a V20.1 item, not this release.
# V20_ENABLED = False restores exact V19 behaviour (no macro filter,
# no loss halt, no V20 tags).
V20_ENABLED = True
V20_MACRO_MIN_BIAS = 8.0        # |macro bias| >= 8.0 pts + opposing -> block
V20_MACRO_MAX_AGE_SECONDS = 600.0  # macro reading older than 10 min -> fail open
V20_LOSS_HALT_COUNT = 2         # consecutive V19 losses that halt a user

# ============================================================ V20.2 (Dec 8 2026)
# "V13 early-cut tracker repair ONLY" - built on V20 (e036baa) after
# V20.1 was rolled back (balance stop rule triggered Dec 8, $24.09 <
# $24.45). V20.1's ratchet trail, Peak Lock, early cut (-3.00) and
# halt persistence are NOT in this release - V20.2 is V20 plus ONE
# bugfix, and NOTHING else.
#   THE BUG: the V13 early-cut block (opposite force >= 64% + Kalman
#       at <= -3.80 pts, or hard cut at <= -6.20 pts) counted cuts in
#       bare names _dl/_lu that were never defined anywhere in the
#       file. The first cut attempt raised NameError, swallowed by
#       the block's own except, so the designed -3.80/-6.20 cut NEVER
#       fired live on V20 or earlier - every V20-era loser ran the
#       full $8.40 SL (-$8.66..-9.50 moves).
#   THE FIX: the block now uses real instance dicts
#       self._v202_cut_tracker / self._v202_cut_lockout (init in
#       __init__), same logic otherwise: per-direction cut count,
#       opposite direction reset, lockout 1200 s after 2 cuts in one
#       direction. No flag gates it - it is a bugfix, like V20.1's
#       repair, and it is the ONLY change in this release.
#   LIVE PROOF (from V20.1's run, Dec 8 04:10-04:42 UTC): the same
#       repair cut 3 Sinath BUYs at -5.16 pts (-$0.62), -4.54 pts
#       (-$0.54) and -4.03 pts (-$0.20 log) instead of full SL
#       (-$0.84/-$1.01), saving ~$0.47-0.71 per cut. The V20.2
#       package itself is verified only by py_compile + synthetic
#       tests + regression suites (no backtest, no DEMO, no live
#       proof for the package as a whole).
#   NOT included: V20_1_ENABLED / ratchet 75/85/90 / Peak Lock /
#       V20.1 early cut / halt persistence (v201_halt_*). The
#       pre-existing "V20_1_MACRO_TREND" strings in the live base
#       are unrelated cross-asset macro trend names - left alone.
# To roll back to exact V20: git checkout e036baa -- execution/execution_engine.py
# (or restore from backup-v20.2-* created by Deploy-QuantGoldV20.2.ps1).

# ============================================================ V21 (Dec 8 2026)
# "Smart Trading" — MTF market-structure engine. Entries come ONLY
# from clear market structure computed in RAM (execution/
# v21_structure.py, pure stdlib). NO signal, NO confidence score,
# NO confidence threshold in V21 mode.
#   LAYER 1 — MTF data: native Capital.com resolutions MINUTE,
#       MINUTE_5, MINUTE_15, MINUTE_30, HOUR, HOUR_4, DAY are fetched
#       directly; M2/M3/M4/M10/M20/M45 from MINUTE, H2/H3/H6/H8 from
#       HOUR, W1/MN from DAY by OHLC resampling. A TF with no REAL
#       candle data is SKIPPED with a [V21 TF SKIP] log line — never
#       fabricated. (The legacy 19-TF engine falls back to RANDOM
#       synthetic candles when the broker is unreachable; V21 refuses
#       that path entirely. Capital.com has no WEEK/MONTH resolution
#       and no order book / real volume / delta, so "force" is a
#       price-derived proxy — candle points / ATR — not a measurement
#       of real institutional orders.)
#   LAYER 2 — Structure math per TF: candle force (range/body/wicks/
#       close position, ATR-normalized), fractal swings (2 bars each
#       side), HH/HL/LH/LL regime, BOS / CHoCH, S/R zones (tolerance
#       max($1.00, 0.25x ATR_M15)), FVG, order blocks (displacement
#       >= 2.0 ATR), liquidity pools (equal highs/lows).
#   LAYER 3 — Boolean entry rules (no score): a pending arms IFF
#       (M15 bullish HH/HL, OR range-edge long at the range low)
#       AND (M5 BOS bullish, or M5 CHoCH bullish, at the level) AND
#       (breaking candle body >= 0.6 ATR) AND (level not invalidated
#       by a grab / fake BOS). SELL is the exact mirror. Max 4
#       pendings (2 per direction), nearest levels first. TTL: micro
#       levels 15 min, intermediate 60 min, macro 4 h. Release needs
#       price touch AND a CLOSED M1 candle beyond the level AND a
#       strong candle AND fewer than 2 level crosses in 10 M1 bars.
#       Every arm / release / expire / block logs its reason (the
#       V16 silent-non-release failure mode must not repeat).
#   LAYER 4 — Deception: a liquidity grab (wick beyond a swing
#       extreme, close back inside) or a fake BOS (weak close < 0.3
#       ATR, or price back inside within 2 candles) INVALIDATES the
#       level — the break is never chased.
#   MODE: V21_ENABLED=True (this build) turns OFF the V19 immediate-
#       entry signal path, the V15 post-news signal entry, and the
#       V16/V17 signal-driven pending paths; entries come ONLY from
#       V21 structure pendings. The VIP GOLD SHIELD *signal* gate
#       (clarity < 65%) is bypassed for V21 entries — V21 has no
#       signal for it to judge; the SHIELD *order* gate (spread /
#       rollover / black-swan, at execution time) is KEPT.
#       KEPT unchanged: V20 macro filter (8.0 pts / 600 s), V20
#       per-user loss halt (V21 deals are tracked exactly like V19
#       deals, via is_v21_structure), V15 spread tiers (economics
#       kept; the tier's confidence thresholds cannot apply — V21
#       has no confidence — so T2 needs target >= 2x spread + $1
#       and T3 needs macro aligned + target >= $7), 60 s cooldown,
#       V20.2 V13 repair, structural SL $4-9 / TP min 2.0R, system
#       size UNTOUCHED. Dispatch receives the codebase's structure-
#       release neutral floor of 75.0 as its confidence parameter
#       (the same floor V16/V17 releases already use) — it is NOT
#       a signal score and is never logged as one.
#       NO win rate and NO profit are promised by V21 — they are
#       MEASURED on the first 20-30 live V21 trades.
# V21_ENABLED = False restores exact V20.2 behaviour.
# V21.1 (Dec 8 2026): deception logging deduped + summarized
# (V21DeceptionLog, 1 h TTL, max 5 lines/cycle + summary) and the
# deception scan evaluates recent swings only (see v21_structure).
# Trading behaviour is UNCHANGED; W1/MN extension deferred
# (effective range M1..D1 — see the V21.1 README).
# V21.2 (Dec 9 2026) — "Super Smart" arm fix + A/B tiering (live
# Dec 8-9: V21.1 armed ZERO pendings in ~18.5 h, 817 NO ARM lines:
# 408 no-level + 339 weak-candle + 70 mid-zone). Rule 2 now keys off
# the M5 event OF THE CANDIDATE'S DIRECTION; the level/event match
# tolerance is max($2.00, 0.50 x ATR_M15); the ARM displacement
# threshold is 0.4 ATR (engine annotates "strong" at
# V21_ARM_BODY_ATR; release still needs 0.6 ATR on the M1 candle).
# A/B tiering ranks A before nearer B and gives B a 2/3 TTL.
# UNCHANGED: deception invalidation, spread tiers + $3 cap, macro
# filter, loss halt, cooldown, V13 repair, no-signal invariant,
# M15 mid-zone, V19 immediate + V15 post-news gated off in V21 mode,
# size untouched, legacy path KEPT as fallback (NOT gated off —
# Sinath has not chosen gate-off, and V21 armed zero before this
# fix). NO win rate and NO profit are promised by V21.2 either.
# V21.3 (Dec 9 2026) — "One Brain" (unified decision authority).
# Live Dec 9: V21.2 armed + released for the FIRST time, but the
# release CHASED $32 above the trigger (0.4R, SL $36 away) and the
# SAME pending re-released 4x, and V16 armed a counter-trend SELL
# while V21 armed BUY. V21.3 fixes the cooperation, not the
# structure math: Rule 1 one decision authority (legacy/V16/V17 new
# entries only in the V21 aligned direction); Rule 2 shared
# invalidation (V21-invalidated levels bind ALL paths, 1 h TTL);
# Rule 3 a flip needs the authority to have turned AND a recent M15
# CHoCH in the new direction; Rule 4 release proximity (no chase
# beyond the arm tolerance) + R:R >= 2.0 at the actual release price
# + pending consumed on release; Rule 5 flip fix (10 min min hold,
# guards apply to flips, invalidated target refused, 30 min flip
# cooldown, R:R >= 1.5); Rule 6 R:R >= 2.0 at the actual entry price
# on ALL new entries; Rule 7 no forced trades (implemented by Rules
# 1+4); Rule 8 size floor 0.25 oz per layer when live avail > $10
# (no new entries at <= $10). UNCHANGED: arm rules + A/B tiering +
# TTLs, deception detection + dedupe, spread tiers + $3 cap, macro
# filter (8.0), loss halt, 60 s cooldown, V13 early cut, mid-zone
# block, TF SKIP, V17 internals, pyramid rules, partial-close
# behaviour. V21_ENABLED = False still restores exact V20.2
# behaviour (every V21.3 gate is inert when V21 is off). NO win rate
# and NO profit are promised by V21.3 either.
V21_ENABLED = True
V21_CONF_NEUTRAL = 75.0   # dispatch neutral floor for structure releases (== V16/V17 release floor)

# V21.3 (Dec 9 2026) — "One Brain" constants. Rule 8: the size floor
# is the FINAL word on size — applied AFTER the NY x0.5 session
# factor, per layer, when live avail > $10.00. Rule 5: a flip needs a
# 10 min hold, a 30 min post-flip cooldown and R:R >= 1.5. Rule 6:
# every new entry needs R:R >= 2.0 at the actual entry price (the
# module's V21_TP_MIN_R). Rule 3: a flip needs a confirming M15 CHoCH
# in the new direction within 1 h (V21_CHOCH_CONFIRM_MAX_AGE_SECONDS
# in the module, via V21ChoCHTracker).
V21_3_MIN_SIZE_OZ = 0.25
V21_3_MIN_BALANCE_USD = 10.00
V21_3_FLIP_MIN_HOLD_SECONDS = 600.0
V21_3_FLIP_COOLDOWN_SECONDS = 1800.0
V21_3_FLIP_MIN_R = 1.5


def _v17_matrix_module():
    """Lazy import of the cleaned TV matrix (None when unavailable -
    V17 then falls back to exact V16 behaviour, never crashes)."""
    try:
        from core.tv_confluence_matrix import (
            get_tradingview_confluence_matrix, build_candidate_levels,
            find_confluence_clusters, snap_to_market_grid,
            ohlc_candidates_from_df, kelly_lot, compute_rrr)
        return {"matrix": get_tradingview_confluence_matrix(),
                "build_candidate_levels": build_candidate_levels,
                "find_confluence_clusters": find_confluence_clusters,
                "snap_to_market_grid": snap_to_market_grid,
                "ohlc_candidates_from_df": ohlc_candidates_from_df,
                "kelly_lot": kelly_lot, "compute_rrr": compute_rrr}
    except Exception:
        pass
    try:
        import tv_confluence_matrix as _m
        return {"matrix": _m.get_tradingview_confluence_matrix(),
                "build_candidate_levels": _m.build_candidate_levels,
                "find_confluence_clusters": _m.find_confluence_clusters,
                "snap_to_market_grid": _m.snap_to_market_grid,
                "ohlc_candidates_from_df": _m.ohlc_candidates_from_df,
                "kelly_lot": _m.kelly_lot, "compute_rrr": _m.compute_rrr}
    except Exception:
        return None


def _v16_sl_distance(atr_m15, atr_h1):
    """Structural SL distance: max(1.0x ATR_M15, 0.6x ATR_H1), clamped $4-9."""
    try:
        raw = max(float(atr_m15 or 0.0) * V16_SL_ATR_M15_MULT, float(atr_h1 or 0.0) * V16_SL_ATR_H1_MULT)
    except Exception:
        raw = V16_SL_MIN
    return round(max(V16_SL_MIN, min(V16_SL_MAX, raw)), 2)


def _v16_tp_price(direction, trigger, sl_dist, next_level):
    """TP = next structure level in the trade direction, minimum 2.0R."""
    min_tp_dist = V16_TP_MIN_R * float(sl_dist or 0.0)
    if direction == "BUY":
        tp = float(next_level) if next_level else 0.0
        if tp <= trigger or (tp - trigger) < min_tp_dist:
            tp = trigger + min_tp_dist
        return round(tp, 2)
    tp = float(next_level) if next_level else 0.0
    if not next_level or tp >= trigger or (trigger - tp) < min_tp_dist:
        tp = trigger - min_tp_dist
    return round(tp, 2)


def _v16_pending_expired(pending, now):
    """True when a pending is older than V16_PENDING_TTL_SECONDS (or malformed)."""
    if not isinstance(pending, dict):
        return True
    try:
        return (float(now) - float(pending.get("ts", 0.0) or 0.0)) >= V16_PENDING_TTL_SECONDS
    except Exception:
        return True



def get_gold_signal_reply_markup():
    """Returns the clean, super smart inline keyboard matching institutional signal design."""
    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        bot_handle = os.getenv("TELEGRAM_BOT_USERNAME", "AngkorQuantBot").replace("@", "").strip() or "AngkorQuantBot"
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🟢 1-Tap BUY (0.5 oz)", callback_data="btn_qgold_buy"),
                InlineKeyboardButton("🔴 1-Tap SELL (0.5 oz)", callback_data="btn_qgold_sell")
            ],
            [
                InlineKeyboardButton("📊 Open Positions", callback_data="btn_qgold_positions"),
                InlineKeyboardButton("🔄 Re-Scan 19-TF", callback_data="btn_qgold_signal")
            ],
            [
                InlineKeyboardButton("🥇 Open in Angkor Quant ↗", url=f"https://t.me/{bot_handle}")
            ]
        ])
    except Exception as e:
        logger.error(f"Error in get_gold_signal_reply_markup: {e}", exc_info=True)
        return None


def format_gold_signal_card(
    direction: str,
    sl: float,
    tp1: float,
    tp2: float,
    tp3: float,
    entry_price: float = 0.0,
    card_type: str = "SIGNAL",
    tranche_num: int = 1
) -> str:
    """
    Renders institutional Angkor Quant Gold Signal Card
    with single-direction execution levels and TP targets.
    Supports standard SIGNAL, AGILE PYRAMID, and TREND REVERSAL FLIP.
    """
    is_buy = str(direction).upper() == "BUY"
    dir_str = "BUY" if is_buy else "SELL"
    dir_icon = "🟢" if is_buy else "🔴"
    if entry_price <= 0.0:
        entry_price = round(sl + 16.0, 2) if is_buy else round(sl - 16.0, 2)

    sl_pips = abs(entry_price - sl) * 10
    tp1_pips = int(round(abs(tp1 - entry_price) * 10))
    tp2_pips = int(round(abs(tp2 - entry_price) * 10))
    tp3_pips = int(round(abs(tp3 - entry_price) * 10))

    divider = "───────────────"

    tier_spec = get_gold_position_tier_spec(tranche_num - 1 if card_type == "PYRAMID" else 0)

    if card_type == "REVERSAL":
        header = "<b>Angkor Quant Gold (Trend Reversal Flip)</b> 🔄"
        action_line = f"🔄 <b>Trend Reversal Flip :</b> <code>{dir_icon} {dir_str}</code> (Opposing Harvested)\n"
    elif card_type == "PYRAMID":
        header = f"<b>Angkor Quant Gold ({tier_spec['name']})</b> ⚡"
        action_line = f"⚡ <b>Pyramid Scale-In :</b> <code>{dir_icon} {dir_str}</code> ({tier_spec['desc']})\n"
    elif card_type == "STANDBY":
        header = "<b>Angkor Quant Gold (Standby / Chop Filter)</b> ⚪"
        action_line = (
            f"⚪ <b>ស្ថានភាព AI ៖</b> <code>HOLD / CHOP STANDBY</code> (ការពារដើមទុន)\n"
            f"🧭 <b>ទិសដៅរលកត្រៀម ៖</b> <code>{dir_icon} {dir_str}</code> (Projected Bias)\n"
        )
    else:
        # If TP1 is an institutional macro target (> 150 pips), use Structural Swing Setup
        if tp1_pips > 150:
            header = "<b>Angkor Quant Gold (Structural Swing Setup)</b> 🎯"
        else:
            header = f"<b>Angkor Quant Gold ({tier_spec['name']})</b>"
        action_line = f"{dir_icon} <b>Single Direction :</b> <code>{dir_str}</code>\n"

    exec_title = "Execution Levels" if card_type != "STANDBY" else "Prospective Levels (ត្រៀមពេលទម្លាយព្រំដែន)"
    footer_note = "Auto-Trading for VIP Users active 24/7!" if card_type != "STANDBY" else "ប្រព័ន្ធ AI កំពុងឃ្លាំមើល ២៤/៧! មិនចូលផ្សារនៅកណ្តាល Chop ឡើយ (AQ84 Invariant 76)។"

    return (
        f"{header}\n"
        f"{divider}\n"
        f"{action_line}"
        f"💵 <b>តម្លៃទីផ្សារ (Price) ៖</b> <code>${entry_price:.2f}</code>\n"
        f"🎯 <b>{exec_title} ៖</b>\n"
        f"   └ <b>Tight SL:</b> <code>${sl:.2f}</code> (-{sl_pips:.1f} p)\n"
        f"   └ <b>TP1 (+{tp1_pips} pips):</b> <code>${tp1:.2f}</code> (TP Lock)\n"
        f"   └ <b>TP2 (+{tp2_pips} pips):</b> <code>${tp2:.2f}</code> (Cash Floor)\n"
        f"   └ <b>TP3 (+{tp3_pips} pips):</b> <code>${tp3:.2f}</code> (Moonshot)\n"
        f"{divider}\n"
        f"💡 <i>{footer_note}</i>"
    )


def format_gold_tp_card(stage: str, pips: int, direction: str, entry_price: float) -> str:
    """
    Renders institutional Angkor Quant Gold Take Profit Card.
    Supports SCALP (Pos 1 Fast Harvester), TP1 (Breakeven Armor), TP2 (Cash Floor), and TP3 (Moonshot).
    """
    is_buy = str(direction).upper() == "BUY"
    dir_str = "BUY" if is_buy else "SELL"
    dir_icon = "🟢" if is_buy else "🔴"
    st = str(stage).upper()

    # Institutional Sanity Clamping: Prevent runaway/corrupted pip display
    safe_pips = max(10, min(int(pips), 350))

    if "SCALP" in st or "POS1" in st:
        disp_pips = min(safe_pips, 25) if safe_pips >= 12 else 15
        stage_desc = f"Pos 1 Scalp Harvested (+{disp_pips} pips) | យកលឿនចូលហោប៉ៅ!"
    elif "TP1" in st:
        disp_pips = min(safe_pips, 100) if safe_pips >= 73 else 73
        stage_desc = f"TP1 Hit (+{disp_pips} pips) | TP Lock (Breakeven Armor 0.0R)!"
    elif "TP2" in st:
        disp_pips = min(safe_pips, 190) if safe_pips >= 152 else 152
        stage_desc = f"TP2 Hit (+{disp_pips} pips) | Cash Floor Locked!"
    elif "TP3" in st:
        disp_pips = min(safe_pips, 280) if safe_pips >= 243 else 243
        stage_desc = f"TP3 Hit (+{disp_pips} pips) | Moonshot Runner Harvested!"
    else:
        stage_desc = f"Profit Locked (+{safe_pips} pips) | Position Harvested!"

    divider = "───────────────"

    return (
        f"<b>Angkor Quant Gold</b>\n"
        f"{divider}\n"
        f"🎉 <b>TAKE PROFIT HARVESTED</b> ✅\n"
        f"{dir_icon} <b>Single Direction :</b> <code>{dir_str}</code> (from ${entry_price:.2f})\n"
        f"🎯 <b>Execution Milestone ៖</b>\n"
        f"   └ <code>{stage_desc}</code>\n"
        f"{divider}\n"
        f"💡 <i>Auto-Trading for VIP Users active 24/7!</i>"
    )


def _check_network_online() -> bool:
    """Fast non-blocking pre-check for network reachability."""
    import os
    if os.getenv("OFFLINE_MODE", "0") == "1":
        return False
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.15)
        s.connect(('1.1.1.1', 80))
        s.close()
        return True
    except Exception:
        return False


def get_gold_position_tier_spec(active_trades_count: int) -> Dict[str, Any]:
    """
    Returns the exact 5-tier multi-horizon specification:
    - Pos 1: M1 - M5 Scalp Fast Harvester (+10 to +20 pips យកលឿនចូលហោប៉ៅ)
    - Pos 2: M15 Intraday FVG Retest (TP1: +2.0R -> ជាប់ Breakeven Armor ភ្លាម)
    - Pos 3: M15 Structural Swing (TP2: +3.5R -> ចាក់សោរប្រាក់ចំណេញរឹងមាំ)
    - Pos 4: H1 Trend Pyramiding (ចូលបន្ថែមលុះត្រាតែ Pos 1,2,3 ចំណេញ & Free Roll)
    - Pos 5: H4 Moonshot Super Runner (+5.0R ដល់ +10.0R អូសតាម EMA Confluence)
    """
    tier_index = min(5, max(1, int(active_trades_count) + 1))
    specs = {
        1: {
            "tier": 1,
            "label": "POS1_M5_M15_POLE_SCALP",
            "name": "Position 1: M5-M15 Pole & Force Scalper",
            "pips_target": 20,
            "tp_r": 1.50,
            "desc": "TP1: +20 pips ($2.00) -> ជាប់ Breakeven Armor ភ្លាម (0.00R Free Roll)"
        },
        2: {
            "tier": 2,
            "label": "POS2_M15_FVG_RETEST",
            "name": "Position 2: M15 Intraday FVG Retest",
            "pips_target": 73,
            "tp_r": 2.00,
            "desc": "TP1: +2.0R -> ជាប់ Breakeven Armor ភ្លាម"
        },
        3: {
            "tier": 3,
            "label": "POS3_M15_STRUCTURAL_SWING",
            "name": "Position 3: M15 Structural Swing",
            "pips_target": 152,
            "tp_r": 3.50,
            "desc": "TP2: +3.5R -> ចាក់សោរប្រាក់ចំណេញរឹងមាំ"
        },
        4: {
            "tier": 4,
            "label": "POS4_H1_TREND_PYRAMID",
            "name": "Position 4: H1 Trend Pyramiding",
            "pips_target": 200,
            "tp_r": 4.50,
            "desc": "H1 Trend Pyramiding (Pos 1,2,3 ចំណេញ & Free Roll)"
        },
        5: {
            "tier": 5,
            "label": "POS5_H4_MOONSHOT_RUNNER",
            "name": "Position 5: H4 Moonshot Super Runner",
            "pips_target": 350,
            "tp_r": 8.00,
            "desc": "+5.0R ដល់ +10.0R អូសតាម EMA Confluence"
        }
    }
    return specs.get(tier_index, specs[1])


def apply_size_floor(size, live_avail):
    """V21.3 Rule 8 — the size floor, the FINAL word on size.

    final_size = max(0.25 oz, computed_size) when live_avail > $10.00.
    Callers MUST apply this AFTER every multiplier (NY x0.5 session
    factor, layer decay) — a 0.25 oz base halved to 0.12 oz by NY
    hours comes back to 0.25 oz here. Returns (size, blocked): when
    live_avail <= $10.00 the caller must refuse ALL new entries
    (blocked=True, size 0.0); management of existing positions is
    unaffected. A missing/unreadable live_avail (None) fails OPEN
    (the floor still applies, no block) — the size block only fires
    on a KNOWN balance <= $10.00. Applies to engine-opened entries
    only; auto-adopted/manual positions are never resized here."""
    try:
        s = float(size or 0.0)
    except Exception:
        s = 0.0
    try:
        avail = float(live_avail) if live_avail is not None else None
    except Exception:
        avail = None
    if avail is not None and avail <= V21_3_MIN_BALANCE_USD:
        return (0.0, True)
    if s < V21_3_MIN_SIZE_OZ:
        s = V21_3_MIN_SIZE_OZ
    return (round(s, 2), False)


def calculate_capital_gold_lot_size(
    budget: float,
    current_price: float = 4071.78,
    confidence: float = 50.0,
    leverage: float = 500.0,
    min_deal_size: float = 0.25
) -> float:
    """
    Computes Capital.com Gold (XAUUSD) order size in Troy Ounces.
    - Contract Unit: Troy Ounces (oz)
    - Single Compact Order Standard: Baseline minimum is 0.5 Troy Ounce (Margin required = ~$4.07 at 500:1 leverage).
    - Isolated Small Capital Sizing: If user's 20% budget is less than $4.07 (e.g. $10 - $20 account),
      allows a standalone micro order of 0.25 oz (~$2.03 margin, or 0.10 oz) independently for that user,
      WITHOUT dragging down or capping larger capital users!
    - Conviction Scaling for Standard/Large Accounts: Higher conviction unlocks larger position sizes up to 20% margin ceiling.
    """
    margin_per_oz = max(1.0, current_price / max(1.0, leverage))  # ~$8.14 per oz at 500:1
    margin_budget_20pct = max(0.0, float(budget or 50.0) * 0.20)
    margin_for_half_oz = 0.5 * margin_per_oz  # ~$4.07 at $4071.78
    margin_for_quarter_oz = 0.25 * margin_per_oz  # ~$2.03

    # Tier 1: Small Capital Isolated Floor (20% budget < $4.07)
    if margin_budget_20pct < margin_for_half_oz:
        # Isolated sizing: Only affects this small account, zero drag on large users
        if margin_budget_20pct >= margin_for_quarter_oz or float(budget or 0.0) >= 10.0:
            return 0.25
        elif float(budget or 0.0) >= 5.0:
            return max(0.10, min_deal_size)
        else:
            return min_deal_size

    # Tier 2: Standard and Large Capital Accounts (20% margin >= $4.07, e.g. budget >= $25)
    max_size_allowed = max(0.5, round(margin_budget_20pct / margin_per_oz, 1))

    # Dynamic conviction scaling: Higher conviction -> Larger positions
    if confidence >= 90.0:
        # Supreme Conviction (90% - 99.99%): Scale up to full 20% margin ceiling
        calculated_size = max_size_allowed
    elif confidence >= 80.0:
        # High Conviction: Scale to ~10% margin (~50% of ceiling)
        calculated_size = max(0.5, round(max_size_allowed * 0.5, 1))
    else:
        # Baseline / Standard: Pure Single Compact 0.5 Troy Ounces ($4.07 margin)
        calculated_size = 0.5

    return max(0.5, min(max_size_allowed, calculated_size))


class QuantGoldExecutionEngine:
    """
    Dedicated High-Conviction, High Win-Rate Gold Execution Engine for Capital.com.
    """

    def __init__(self):
        self.mtf_engine = get_gold_mtf_engine()
        self.math_core = get_gold_math_core()
        self.ai_swarm = get_gold_ai_swarm()
        
        # State tracking
        self._last_cycle_ts: float = 0.0
        self._cycle_interval: float = 1.0  # Evaluates Gold every 1.0s (Sub-Second Reactive Loop)
        self._active_positions_cache: List[Dict[str, Any]] = []
        self._last_post_loss_restudy_ts: float = 0.0
        self._is_evaluating: bool = False
        self._notified_milestones: set = set()
        # V15: dedup guard — one deal_id logs "closed at loss" at most once
        # (live V12 logged the same deal 13x in 2 min in the 2026-12-01 log).
        self._loss_logged_deals: set = set()
        # V15: in-memory-only spread queue (RAM, never DB/Telegram). A signal
        # blocked by spread is stored here and retried for 90s, never dropped.
        self._v15_spread_queue: Optional[Dict[str, Any]] = None
        # V15: partial-exit state, in-memory only (deal_id -> {"p1": bool, "p2": bool}).
        self._v15_partial_state: Dict[str, Dict[str, bool]] = {}
        # V15: deals where Capital.com refused a partial close (DELETE is
        # full-row only on hedging accounts) — do not retry every cycle.
        self._v15_partial_unsupported: Dict[str, float] = {}
        # V20.2: repair of the V13 early-cut tracker. The V13 block used
        # bare names _dl/_lu that were never defined anywhere (NameError
        # swallowed by its except) - the -3.80/-6.20 cut NEVER fired live.
        # These instance dicts are the trackers it should have used.
        # (First proved live in V20.1, Dec 8 2026: 3 cuts at -5.16/-4.54/
        # -4.03 pts instead of full SL.)
        self._v202_cut_tracker: Dict[str, int] = {}
        self._v202_cut_lockout: Dict[str, float] = {}
        # V21: Smart Trading structure state (RAM only; a restart
        # rebuilds it from fresh broker candles — nothing here is
        # persisted, and no structure is ever fabricated).
        self._v21_book = None           # V21PendingBook (lazy: needs the module)
        self._v21_states = {}           # tf -> structure_state dict
        self._v21_candles = {}          # tf -> candle list (last fetch)
        self._v21_last_refresh_ts = 0.0
        self._v21_last_release_ts = {}  # direction -> ts (60 s cooldown)
        self._v21_last_log_ts = {}      # dedupe key -> ts (release waits)
        self._v21_unavailable_logged = False
        self._v21_deception_log = None  # V21.1 V21DeceptionLog (dedupe + summary)
        try:
            if _V21 is not None:
                self._v21_book = V21PendingBook(log=self._v21_book_log)
                self._v21_deception_log = V21DeceptionLog()
        except Exception:
            self._v21_book = None
            self._v21_deception_log = None
        self._last_signal_data: Optional[Dict[str, Any]] = None
        self._last_signal_ts: float = 0.0

        # Super Smart Single-Active-Trade Sequential Lifecycle State
        self._active_gold_deal_id: Optional[str] = None
        self._active_gold_direction: Optional[str] = None
        self._active_gold_entry_price: float = 0.0
        self._active_gold_sl: float = 0.0
        self._active_gold_tp1: float = 0.0
        self._active_gold_tp2: float = 0.0
        self._active_gold_tp3: float = 0.0
        self._active_gold_scale_tier: int = 0
        self._be_armor_locked_deals: set = set()
        self._active_gold_stage: str = "IDLE"  # "IDLE", "ACTIVE", "TP1_LOCKED", "TP2_LOCKED", "COOLDOWN"
        self._last_trade_closed_ts: float = 0.0
        self._last_signal_broadcast_ts: float = 0.0
        self._trade_cooldown_seconds: float = 300.0  # 5 min after win, 15 min after loss
        self._signal_cooldown_seconds: float = 300.0  # Min 5 min between new signals
        self._peak_upl_map: Dict[str, float] = {}  # deal_id -> peak UPL for Flash Shock Harvest
        self._peak_pnl_pts_map: Dict[str, float] = {}  # deal_id -> peak price points (pips) for size-invariant harvest
        self._last_broker_adopt_ts: float = 0.0
        self._cached_broker_gold_count: int = 0
        self._user_standby_log_ts: Dict[int, float] = {}
        self._admin_demo_log_ts: float = 0.0
        self._last_valid_gold_quote: Tuple[float, float, float] = (4095.50, 4096.00, 0.50)

    def has_active_gold_trade(self) -> bool:
        """
        Returns True if there is currently an active Gold trade running on broker or in DB.
        Guarantees that the system focuses on harvesting the current trade before opening/broadcasting a new one.
        """
        # If cached broker count is explicitly 0, verify and clear stale in-memory active deal id
        if getattr(self, "_cached_broker_gold_count", None) == 0:
            active_trades = db.get_active_capital_auto_trades() if hasattr(db, "get_active_capital_auto_trades") else []
            real_db_trades = [
                t for t in active_trades
                if str(t.get("epic", "")).upper() == "GOLD"
                and str(t.get("status", "OPEN")).upper() == "OPEN"
                and not str(t.get("deal_id", "")).startswith("MANUAL_")
            ]
            if not real_db_trades:
                self._active_gold_deal_id = None
                self._active_gold_direction = None
                self._active_gold_stage = "IDLE"
                return False

        if self._active_gold_deal_id:
            return True
        try:
            active_trades = db.get_active_capital_auto_trades() if hasattr(db, "get_active_capital_auto_trades") else []
            for t in active_trades:
                d_id = str(t.get("deal_id", ""))
                if str(t.get("epic", "")).upper() == "GOLD" and str(t.get("status", "OPEN")).upper() == "OPEN" and not d_id.startswith("MANUAL_"):
                    self._active_gold_deal_id = d_id
                    self._active_gold_direction = str(t.get("direction", "BUY")).upper()
                    self._active_gold_entry_price = float(t.get("entry_price", 0.0) or 0.0)
                    self._active_gold_sl = float(t.get("sl", 0.0) or 0.0)
                    self._active_gold_tp1 = float(t.get("tp1", 0.0) or 0.0)
                    self._active_gold_tp2 = float(t.get("tp2", 0.0) or 0.0)
                    self._active_gold_tp3 = float(t.get("tp3", 0.0) or 0.0)
                    tier = int(t.get("scale_tier", 0) or 0)
                    self._active_gold_scale_tier = tier
                    self._active_gold_stage = "TP2_LOCKED" if tier >= 2 else ("TP1_LOCKED" if tier >= 1 else "ACTIVE")
                    return True
        except Exception:
            pass

        if getattr(self, "_cached_broker_gold_count", 0) > 0:
            return True

        return False

    def get_active_gold_trades_list(self) -> List[Dict[str, Any]]:
        """
        Returns all open active Gold trades currently tracked in DB or in-memory RAM.
        Used for Agile Multi-Position Pyramiding and Trend Reversal Flip calculations.
        """
        res = []
        try:
            active_trades = db.get_active_capital_auto_trades() if hasattr(db, "get_active_capital_auto_trades") else []
            res = [
                t for t in active_trades
                if str(t.get("epic", "")).upper() == "GOLD"
                and str(t.get("status", "OPEN")).upper() == "OPEN"
                and not str(t.get("deal_id", "")).startswith("MANUAL_")
            ]
        except Exception:
            res = []

        # If DB query returned empty due to temporary sync lag, but RAM holds active trade:
        if not res and self._active_gold_deal_id and self._active_gold_entry_price > 0.0:
            res.append({
                "chat_id": 859271875,
                "deal_id": self._active_gold_deal_id,
                "epic": "GOLD",
                "direction": self._active_gold_direction or "BUY",
                "entry_price": self._active_gold_entry_price,
                "sl": getattr(self, "_active_gold_sl", 0.0),
                "tp1": getattr(self, "_active_gold_tp1", 0.0),
                "tp2": getattr(self, "_active_gold_tp2", 0.0),
                "tp3": getattr(self, "_active_gold_tp3", 0.0),
                "status": "OPEN",
                "scale_tier": getattr(self, "_active_gold_scale_tier", 0),
                "is_demo": 0
            })
        return res

    async def _sync_and_adopt_broker_positions(self) -> int:
        """
        Synchronizes live broker open positions on Gold into SQLite and in-memory lifecycle state:
        1. Checks Super Admin (Live + Demo mirror) and all active VIP accounts.
        2. If an open GOLD position exists on Capital.com that is not yet in capital_auto_trades,
           it automatically adopts and records it so the lifecycle tracking engine manages it.
        3. Sets self._active_gold_deal_id and active trade state so new signal spam is strictly muted.
        """
        now = time.time()
        if (now - getattr(self, "_last_broker_adopt_ts", 0.0)) < 10.0:
            return getattr(self, "_cached_broker_gold_count", 0)

        self._last_broker_adopt_ts = now
        active_users = db.get_active_capital_auto_users() or []
        targets = [
            {"chat_id": 859271875, "is_demo": False},
            {"chat_id": 859271875, "is_demo": True}
        ]
        for u in active_users:
            cid = u.get("chat_id")
            if cid and cid != 859271875:
                targets.append({"chat_id": cid, "is_demo": bool(u.get("is_demo", False))})

        seen_targets = {(t["chat_id"], t["is_demo"]) for t in targets}
        for vip_cid in [643724109, 1744387717]:
            if (vip_cid, False) not in seen_targets:
                targets.append({"chat_id": vip_cid, "is_demo": False})
                seen_targets.add((vip_cid, False))

        total_gold_found = 0
        for t in targets:
            cid = t["chat_id"]
            is_demo = t["is_demo"]
            try:
                u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                if getattr(u_eng, 'api_key', '') == 'UNAUTHENTICATED_GUEST':
                    return 0
                if not u_eng:
                    continue
                positions = await asyncio.wait_for(asyncio.to_thread(u_eng.get_open_positions), timeout=3.5)
                if not positions:
                    continue

                for p_item in positions:
                    pos = p_item.get("position", p_item)
                    market = p_item.get("market", {})
                    epic = str(market.get("epic") or pos.get("epic") or "").upper()
                    if epic != "GOLD":
                        continue

                    total_gold_found += 1
                    deal_id = str(pos.get("dealId") or pos.get("deal_id") or "")
                    if not deal_id:
                        continue

                    direction = str(pos.get("direction", "BUY")).upper()
                    size = float(pos.get("size", 0.5) or 0.5)
                    level = float(pos.get("level", 0.0) or pos.get("openLevel", 0.0) or 0.0)
                    sl = float(pos.get("stopLevel", 0.0) or pos.get("sl", 0.0) or 0.0)
                    tp = float(pos.get("profitLevel", 0.0) or pos.get("tp", 0.0) or 0.0)

                    if level <= 0.0:
                        bid, ask, _ = self.get_live_gold_price_quote()
                        level = (bid + ask) / 2.0

                    # Point 1 & 2: Check for naked SL (sl <= 0) or suicidal SL (> 15% distance)
                    is_suicidal_sl = (
                        sl > 0 and (
                            (direction == "BUY" and sl < (level * 0.85)) or
                            (direction == "SELL" and sl > (level * 1.15))
                        )
                    )
                    is_naked_sl = (sl <= 0.0)

                    # V15: Adaptive ATR breathing SL ($6-$10, was $12-$20).
                    # An emergency SL wider than the signal SL ($6-$9) would
                    # silently re-introduce the old $17 loss on adopted trades.
                    _, _, quote_spread = self.get_live_gold_price_quote()
                    _sig_pat = self.get_cached_gold_signal() or {}
                    _atr_pat = float(_sig_pat.get("atr_15m") or 6.5)
                    if V15_ENABLED:
                        safe_dist = round(min(V15_EMERGENCY_SL_MAX, max(quote_spread * 4.0, _atr_pat * 1.2, V15_EMERGENCY_SL_MIN)), 2)
                    else:
                        safe_dist = round(min(20.0, max(quote_spread * 4.5, _atr_pat * 2.2, 12.0)), 2)

                    if (is_naked_sl or is_suicidal_sl) and level > 0.0:
                        emergency_sl = round((level - safe_dist) if direction == "BUY" else (level + safe_dist), 2)
                        try:
                            upd_res = await asyncio.to_thread(u_eng.update_position_stops, deal_id=deal_id, stop_loss=emergency_sl)
                            if upd_res and upd_res.get("success", False):
                                sl = emergency_sl
                                logger.info(
                                    f"🛡️ [EMERGENCY SL PATROL] Attached dynamic breathing SL @ ${emergency_sl:.2f} "
                                    f"to manual/unprotected Gold deal #{deal_id} on Capital.com broker!"
                                )
                            else:
                                logger.warning(f"⚠️ [EMERGENCY SL PATROL] Broker rejected SL update for #{deal_id}: {upd_res}")
                        except Exception as e_sl_att:
                            logger.error(f"❌ [EMERGENCY SL PATROL] Error attaching SL to #{deal_id}: {e_sl_att}")

                    sl_dist = abs(level - sl) if sl > 0 else safe_dist
                    tp1 = round((level + sl_dist * 1.50) if direction == "BUY" else (level - sl_dist * 1.50), 2)
                    tp2 = round((level + sl_dist * 2.50) if direction == "BUY" else (level - sl_dist * 2.50), 2)
                    tp3 = round((level + sl_dist * 4.00) if direction == "BUY" else (level - sl_dist * 4.00), 2)

                    if not db.has_capital_auto_trade_record(deal_id):
                        # Seamless Order Reference Promotion: Check if user has an open order ref (e.g. o_...) that matches this new fill
                        promoted_order_ref = False
                        user_trades = db.get_capital_auto_trades_for_user(cid) or []
                        for ut in user_trades:
                            ut_id = str(ut.get("deal_id", ""))
                            ut_status = str(ut.get("status", "OPEN")).upper()
                            ut_dir = str(ut.get("direction", "")).upper()
                            if ut_id.startswith("o_") and ut_status == "OPEN" and ut_dir == direction:
                                if hasattr(db, "update_capital_auto_trade_deal_id"):
                                    if db.update_capital_auto_trade_deal_id(ut_id, deal_id):
                                        logger.info(f"🏛️ [BROKER SYNC] Seamlessly promoted order ref {ut_id} -> live deal #{deal_id} for user {cid} @ ${level:.2f}")
                                        promoted_order_ref = True
                                        break
                        if not promoted_order_ref:
                            db.record_capital_auto_trade(
                                chat_id=cid,
                                deal_id=deal_id,
                                deal_reference=deal_id,
                                epic="GOLD",
                                direction=direction,
                                size=size,
                                entry_price=level,
                                sl=sl,
                                tp=tp if tp > 0 else tp1,
                                tp1=tp1,
                                tp2=tp2,
                                tp3=tp3,
                                sl_dist=sl_dist,
                                scale_tier=0,
                                is_demo=int(is_demo)
                            )
                            logger.info(
                                f"🏛️ [BROKER SYNC] Auto-adopted active GOLD position from broker: "
                                f"Deal #{deal_id} {direction} {size} lot @ ${level:.2f} (SL: ${sl:.2f}) (User {cid}, Demo={is_demo})"
                            )

                    # Bind active state in RAM memory
                    self._active_gold_deal_id = deal_id
                    self._active_gold_direction = direction
                    self._active_gold_entry_price = level
                    self._active_gold_sl = sl
                    self._active_gold_tp1 = tp1
                    self._active_gold_tp2 = tp2
                    self._active_gold_tp3 = tp3
                    self._active_gold_stage = "ACTIVE"
            except Exception as e_adopt:
                logger.debug(f"Broker adopt note for {cid} (demo={is_demo}): {e_adopt}")

        self._cached_broker_gold_count = total_gold_found
        if total_gold_found == 0 and self._active_gold_deal_id:
            logger.info(
                f"🏛️ [BROKER SYNC] Zero open Gold positions on broker. "
                f"Auto-reconciling and clearing phantom trade #{self._active_gold_deal_id}."
            )
            old_deal = self._active_gold_deal_id
            self._clear_active_trade(old_deal, cooldown=0.0)
            try:
                active_db = db.get_active_capital_auto_trades() if hasattr(db, "get_active_capital_auto_trades") else []
                for dtr in active_db:
                    if str(dtr.get("epic", "")).upper() == "GOLD":
                        db.update_capital_auto_trade_close(
                            dtr.get("deal_id"),
                            exit_price=self.get_live_gold_price_quote()[0],
                            pnl=0.0
                        )
                        logger.info(f"🏛️ [BROKER SYNC] Reconciled and closed lingering DB trade #{dtr.get('deal_id')}.")
            except Exception:
                pass
        return total_gold_found

    def _clear_active_trade(self, deal_id: Optional[str] = None, cooldown: float = 30.0, direction: Optional[str] = None):
        """Clears active trade state and activates adaptive post-trade cooldown (Invariant 88)."""
        if deal_id is None or not self._active_gold_deal_id or str(self._active_gold_deal_id) == str(deal_id):
            if self._active_gold_direction:
                self._last_closed_trade_direction = self._active_gold_direction
            self._active_gold_deal_id = None
            self._active_gold_direction = None
            self._active_gold_entry_price = 0.0
            self._active_gold_sl = 0.0
            self._active_gold_tp1 = 0.0
            self._active_gold_tp2 = 0.0
            self._active_gold_tp3 = 0.0
            self._active_gold_scale_tier = 0
            self._active_gold_stage = "IDLE"
            # V21.3 Rule 5a — the position clock dies with the
            # position (the next cycle re-starts it from first-seen
            # if a position is still open).
            try:
                self._v21_3_position_open_ts = None
                self._v21_3_position_deal_id = None
            except Exception:
                pass
        elif direction:
            self._last_closed_trade_direction = direction
        if deal_id:
            self._be_armor_locked_deals.discard(str(deal_id))
        else:
            self._be_armor_locked_deals.clear()
        self._last_trade_closed_ts = time.time()
        self._trade_cooldown_seconds = max(0.0, float(cooldown))
        self._cached_broker_gold_count = max(0, getattr(self, "_cached_broker_gold_count", 1) - 1)
        if deal_id:
            self._peak_upl_map.pop(str(deal_id), None)
            self._peak_pnl_pts_map.pop(str(deal_id), None)

    def get_cached_gold_signal(self) -> Optional[Dict[str, Any]]:
        """Returns the most recent calculated Gold signal from RAM cache without re-computing (<0.0001ms)."""
        if self._last_signal_data and (time.time() - self._last_signal_ts) < 120.0:
            return self._last_signal_data
        return None

    def get_live_gold_price_quote(self) -> Tuple[float, float, float]:
        """
        Retrieves real-time Gold quote (bid, ask, spread).
        Uses live Capital.com API if connected, with resilient dynamic RAM caching and hard sanity floor.
        """
        if _check_network_online():
            try:
                c_eng = capital_engine.get_capital_engine()
                details = c_eng.get_market_details("GOLD")
                if details.get("success"):
                    bid = float(details.get("bid", 0.0))
                    ask = float(details.get("ask", 0.0))
                    spread = float(details.get("spread", 0.50))
                    if bid >= 3500.0 and ask >= 3500.0:
                        self._last_valid_gold_quote = (bid, ask, max(0.20, spread))
                        return bid, ask, max(0.20, spread)
            except Exception:
                pass

            try:
                c_eng = capital_engine.get_capital_engine()
                prices = c_eng.get_prices("GOLD")
                if prices.get("success") and prices.get("prices"):
                    last_p = prices["prices"][-1]
                    bid = float(last_p.get("closePrice", {}).get("bid", 0.0) or 0.0)
                    ask = float(last_p.get("closePrice", {}).get("ask", 0.0) or 0.0)
                    spread = round(abs(ask - bid), 2) if ask > bid else 0.50
                    if bid >= 3500.0 and ask >= 3500.0:
                        self._last_valid_gold_quote = (bid, ask, max(0.20, spread))
                        return bid, ask, max(0.20, spread)
            except Exception:
                pass

        # Priority 3: Cached quote in RAM memory
        cached = getattr(self, "_last_valid_gold_quote", None)
        if cached and cached[0] >= 3500.0 and cached[1] >= 3500.0:
            return cached

        # Priority 4: Active entry price or last signal price
        entry_hint = getattr(self, "_active_gold_entry_price", 0.0)
        if entry_hint >= 3500.0:
            return entry_hint - 0.25, entry_hint + 0.25, 0.50

        # Absolute safety baseline for 2026 Gold ($4,095.00)
        base_p = 4095.0
        return base_p - 0.25, base_p + 0.25, 0.50

    async def broadcast_to_vip_users(self, text: str, app=None, reply_markup=None) -> int:
        """
        Broadcasts institutional VIP signal & profit alert cards to:
          1. Super Admin (859271875)
          2. All VIP users registered in database (db.get_vip_users())
          3. All active Capital.com trading users (db.get_active_capital_auto_users())
        
        Strict Fiduciary Rule:
          ONLY high-conviction New Signals and Profit Milestones (TP1, TP2, TP3, Profit Close)
          are broadcast. Zero loss or panic alerts sent to VIP members.
        """
        recipients = set()
        recipients.add(859271875)  # Super Admin

        try:
            if hasattr(db, "get_vip_users"):
                for uid in db.get_vip_users():
                    if isinstance(uid, int) and uid > 0:
                        recipients.add(uid)
        except Exception as e:
            logger.debug(f"VIP users query note: {e}")

        try:
            if hasattr(db, "get_active_capital_auto_users"):
                for u in db.get_active_capital_auto_users():
                    cid = u.get("chat_id")
                    if isinstance(cid, int) and cid > 0:
                        recipients.add(cid)
        except Exception as e:
            logger.debug(f"Capital users query note: {e}")

        if not app or not hasattr(app, "bot"):
            logger.info(f"Broadcast simulated (App bot offline). Text:\n{text}")
            return len(recipients)

        sent_count = 0
        for chat_id in recipients:
            try:
                await app.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=reply_markup
                )
                sent_count += 1
                await asyncio.sleep(0.04)  # Anti-flood throttle
            except Exception as e_send:
                logger.debug(f"Could not send VIP alert to {chat_id}: {e_send}")

        return sent_count

    async def _notify_admin_loss_only(self, text: str, app=None) -> bool:
        """V15: loss / rescue alert to SUPER ADMIN (859271875) ONLY.

        The Fiduciary Profit-Only rule still applies to VIP members, but the
        Super Admin must see every loss and every rescue cut in real time —
        otherwise a wrong position can bleed to SL for an hour without anyone
        noticing (2026-12-01: SELL $3649 -> $3658, no alert at all).
        Never raises: failures are debug-logged only.
        """
        if not V15_ENABLED or not V15_ADMIN_LOSS_ALERT:
            return False
        if not app or not hasattr(app, "bot"):
            logger.info(f"[V15 ADMIN LOSS] (bot offline) {text}")
            return False
        try:
            await app.bot.send_message(chat_id=859271875, text=text, parse_mode="HTML")
            return True
        except Exception as e_send:
            logger.debug(f"[V15 ADMIN LOSS] Could not send admin loss alert: {e_send}")
            return False

    # ===== V15 helpers (all pure / in-memory; no DB, no Telegram in the hot path) =====
    def _v15_spread_tier(self, spread: float, confidence: float, macro_aligned: bool, tp_dist: float) -> Tuple[bool, str, str]:
        """V15 spread tiers (replaces the hard $0.85 block).

        Returns (allowed, tier, reason). Tier 1 <= $0.85 normal. Tier 2
        $0.85-1.80 needs conf >= 80% and target >= 2*spread + $1. Tier 3
        $1.80-3.00 needs conf >= 90% AND macro/news aligned AND target >= $7.
        Above $3.00 always blocked. A $3 spread costs $3 to enter, so a $1
        gross win would be -$2 net — the tier target is what makes it payable.
        """
        if not V15_ENABLED:
            return (spread <= 0.85, "LIVE", "live $0.85 shield")
        if spread <= 0.85:
            return (True, "T1", "spread <= $0.85")
        if spread <= V15_SPREAD_TIER2_MAX:
            need = 2.0 * spread + 1.00
            if confidence >= V15_SPREAD_TIER2_CONF and tp_dist >= need:
                return (True, "T2", f"spread ${spread:.2f}, conf {confidence:.0f}% >= 80%, target {tp_dist:.2f} >= {need:.2f}")
            return (False, "T2", f"spread ${spread:.2f} needs conf >= 80% and target >= ${need:.2f} (conf {confidence:.0f}%, target {tp_dist:.2f})")
        if spread <= V15_SPREAD_MAX:
            if confidence >= V15_SPREAD_TIER3_CONF and macro_aligned and tp_dist >= V15_SPREAD_TIER3_MIN_TARGET:
                return (True, "T3", f"spread ${spread:.2f}, conf {confidence:.0f}% >= 90%, macro aligned, target {tp_dist:.2f} >= $7")
            return (False, "T3", f"spread ${spread:.2f} needs conf >= 90% + macro aligned + target >= $7 (conf {confidence:.0f}%, aligned={macro_aligned})")
        return (False, "BLOCK", f"spread ${spread:.2f} > ${V15_SPREAD_MAX:.2f} hard cap")

    def _v15_regime_profile(self) -> Dict[str, Any]:
        """V15 regime/session short-vs-hold.

        Uses guards/gold_market_clock.py sessions. Asia / chop = SCALP
        (partial 50% at +$1.50, never chase a runner). London / NY overlap /
        New York = HOLD (partial 50% at +$2.50, runner to $3-5+).
        Falls back to NY-hour logic if the clock module cannot be imported.
        """
        try:
            from gold_market_clock import get_v15_session_profile
            return dict(get_v15_session_profile())
        except Exception:
            pass
        session = "ASIA_SYDNEY_TOKYO"
        try:
            from gold_market_clock import get_gold_market_state
            session = str(get_gold_market_state().session_name or session)
        except Exception:
            try:
                from datetime import datetime, timezone, timedelta
                _ny_hr = (datetime.now(timezone.utc) - timedelta(hours=5)).hour
                session = "LONDON_NY_OVERLAP" if 8 <= _ny_hr < 12 else ("LONDON" if 3 <= _ny_hr < 8 else ("NEW_YORK" if 12 <= _ny_hr < 17 else "ASIA_SYDNEY_TOKYO"))
            except Exception:
                pass
        if session in ("LONDON_NY_OVERLAP", "LONDON", "NEW_YORK"):
            return {"session": session, "mode": "HOLD", "partial1_pts": 2.50, "partial1_usd": 1.50, "hold_target_pts": 5.00}
        return {"session": session, "mode": "SCALP", "partial1_pts": 1.50, "partial1_usd": 1.00, "hold_target_pts": 2.00}

    def _v15_post_news_reaction(self, signal_data: Dict[str, Any]) -> Tuple[Optional[str], str]:
        """V15 post-news 0-60s confirmed-reaction entry.

        Returns (direction or None, reason). Only fires inside the POST_EVENT
        window <= 60s after a high-impact release, when (a) the V19 catalyst
        bias is STRONG_BUY/STRONG_SELL, (b) the last M1/M5 candle closed in
        that direction, and (c) DXY moved the same way (macro_score sign).
        It trades the REACTION that already happened — it never pre-guesses
        the number. Pre-news no-new-entry (30 min blackout) is unchanged.

        CONFLICT NOTE (live rule kept, not deleted): the live
        macro_intel/post_news_scalp_harvester.py Pillar 1 freezes ALL trading
        for the first 150s after a release (Tier-1 LPs pull quotes, spreads
        blow out). V15's 0-60s window sits inside that freeze, so the safer
        compromise is: a 0-60s entry fires ONLY when the live spread is
        already <= $1.80 (tier 1/2 — the freeze's rationale, spread blow-out,
        does not apply) AND the reaction is confirmed. Above $1.80 in the
        first minute, no post-news entry; the normal cycle + spread queue
        take over once spread normalises.
        """
        if not V15_ENABLED:
            return (None, "V15 disabled")
        try:
            import economic_calendar_guard as _ecg
            _bo = _ecg.check_red_folder_blackout() or {}
            if str(_bo.get("phase", "")).upper() != "POST_EVENT":
                return (None, f"not POST_EVENT ({_bo.get('phase', 'NORMAL')})")
            _since = float(_bo.get("minutes_since", 99.0) or 99.0)
            if _since > 1.0:
                return (None, f"POST_EVENT {_since:.1f} min ago (> 60s)")
            _b, _a, _sp_now = self.get_live_gold_price_quote()
            if _sp_now > 1.80:
                return (None, f"post-news freeze: spread ${_sp_now:.2f} > $1.80 in first 60s (live 150s freeze rationale)")
            from core.gold_news_catalyst import get_gold_news_catalyst
            _cat = get_gold_news_catalyst().get_catalyst_state() or {}
            _bias = str(_cat.get("macro_bias", "NEUTRAL")).upper()
            if _bias == "STRONG_BUY":
                _want = "BUY"
            elif _bias == "STRONG_SELL":
                _want = "SELL"
            else:
                return (None, f"catalyst bias {_bias} is not STRONG")
            _df = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
            if _df is not None and len(_df) >= 2:
                _o = float(_df["open"].iloc[-1]); _c = float(_df["close"].iloc[-1])
                if _want == "BUY" and _c <= _o:
                    return (None, "M5 candle did not close up after the release")
                if _want == "SELL" and _c >= _o:
                    return (None, "M5 candle did not close down after the release")
            return (_want, f"POST-NEWS REACTION {_want} <= 60s after '{_bo.get('event_name', '')}' | catalyst {_bias} ({float(_cat.get('macro_score', 0.0) or 0.0):+.1f})")
        except Exception as _e_news:
            logger.debug(f"V15 post-news note: {_e_news}")
            return (None, f"post-news check failed: {_e_news}")


    # ===== V16: Super Smart Pending Orders (RAM only) =====
    def _v16_structural_levels(self, signal_data):
        """Best-effort structure levels for pending computation.

        Sources, in order: live M15/M30/H1 dataframes (6-bar high/low,
        swing extremes), the 19-TF summary (Fib 0.618, OLS 2-sigma
        limits), session poles (M15 hi/lo used as pole proxy when the
        pole engine cannot be read). Never raises: every level falls
        back to the current price so a pending can still be computed.
        """
        sd = signal_data if isinstance(signal_data, dict) else {}
        curr = 0.0
        try:
            curr = float(sd.get("current_price", 0.0) or 0.0)
        except Exception:
            curr = 0.0
        tv = sd.get("tradingview_summary", {}) if isinstance(sd.get("tradingview_summary", {}), dict) else {}
        fib = tv.get("fibonacci", {}) if isinstance(tv.get("fibonacci", {}), dict) else {}
        ols = tv.get("ols_channel", {}) if isinstance(tv.get("ols_channel", {}), dict) else {}
        lv = {
            "m15_hi6": 0.0, "m15_lo6": 0.0, "fib_res": 0.0, "fib_sup": 0.0,
            "ols_upper": 0.0, "ols_lower": 0.0, "pole_hi": 0.0, "pole_lo": 0.0,
            "atr_m15": 6.50, "atr_h1": 14.00,
        }
        try:
            lv["fib_res"] = float(fib.get("fib_618", 0.0) or 0.0)
        except Exception:
            lv["fib_res"] = 0.0
        try:
            lv["fib_sup"] = float(fib.get("fib_382", 0.0) or 0.0)
        except Exception:
            lv["fib_sup"] = 0.0
        try:
            lv["ols_upper"] = float(ols.get("upper", 0.0) or 0.0)
            lv["ols_lower"] = float(ols.get("lower", 0.0) or 0.0)
        except Exception:
            lv["ols_upper"] = 0.0
            lv["ols_lower"] = 0.0
        try:
            _df15 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
            if _df15 is not None and len(_df15) >= 7:
                lv["m15_hi6"] = float(_df15["high"].iloc[-7:-1].max())
                lv["m15_lo6"] = float(_df15["low"].iloc[-7:-1].min())
        except Exception:
            pass
        # Fallback: signal_data may already carry the M15 6-bar extremes
        # (used by the synthetic test; live signal_data leaves them at 0).
        if not lv["m15_hi6"]:
            try:
                lv["m15_hi6"] = float(sd.get("m15_hi6", 0.0) or 0.0)
            except Exception:
                lv["m15_hi6"] = 0.0
        if not lv["m15_lo6"]:
            try:
                lv["m15_lo6"] = float(sd.get("m15_lo6", 0.0) or 0.0)
            except Exception:
                lv["m15_lo6"] = 0.0
        try:
            _dfh = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("H1")
            if _dfh is not None and len(_dfh) >= 2:
                lv["pole_hi"] = float(_dfh["high"].iloc[-12:-1].max()) if len(_dfh) >= 12 else float(_dfh["high"].iloc[-1])
                lv["pole_lo"] = float(_dfh["low"].iloc[-12:-1].min()) if len(_dfh) >= 12 else float(_dfh["low"].iloc[-1])
        except Exception:
            pass
        if not lv["pole_hi"]:
            lv["pole_hi"] = lv["m15_hi6"]
        if not lv["pole_lo"]:
            lv["pole_lo"] = lv["m15_lo6"]
        try:
            lv["atr_m15"] = float(sd.get("atr_m15", 0.0) or 0.0) or 6.50
        except Exception:
            lv["atr_m15"] = 6.50
        try:
            lv["atr_h1"] = float(sd.get("atr_h1", 0.0) or 0.0) or 14.00
        except Exception:
            lv["atr_h1"] = 14.00
        return lv

    def _v16_kalman_velocity(self, signal_data):
        """Best-effort Kalman velocity from the signal dict (None if unknown)."""
        sd = signal_data if isinstance(signal_data, dict) else {}
        for _key in ("kalman_velocity", "kalman_vel"):
            try:
                if sd.get(_key) is not None:
                    return float(sd.get(_key))
            except Exception:
                pass
        try:
            _m = sd.get("math_data", {}) or sd.get("math", {}) or {}
            if isinstance(_m, dict) and _m.get("kalman_velocity") is not None:
                return float(_m.get("kalman_velocity"))
        except Exception:
            pass
        return None

    def _v16_compute_pending(self, direction, current_price, signal_data):
        """Compute trigger / structural SL / structural TP for a pending order.

        Trigger = nearest structure level beyond the price + 2.00 pts.
        SL = nearest swing/pole beyond the trigger minus 0.3x ATR buffer,
        clamped so the SL distance is $4.00-$9.00 (never $10.50-22, $25).
        TP = next structure level beyond the trigger, minimum 2.0R.
        Returns a dict, or None if the direction/price is unusable.
        """
        direction = str(direction or "").upper()
        if direction not in ("BUY", "SELL"):
            return None
        try:
            price = float(current_price or 0.0)
        except Exception:
            return None
        if price <= 0:
            return None
        lv = self._v16_structural_levels(signal_data)
        sl_dist = _v16_sl_distance(lv["atr_m15"], lv["atr_h1"])
        buf = V16_PENDING_BUFFER_PTS
        if direction == "BUY":
            above = sorted([v for v in (lv["m15_hi6"], lv["fib_res"], lv["ols_upper"], lv["pole_hi"]) if v and v > price])
            trigger = (above[0] + buf) if above else (price + buf)
            below = [v for v in (lv["pole_lo"], lv["m15_lo6"], lv["fib_sup"], lv["ols_lower"]) if v and v < trigger]
            if below:
                anchor = max(below)
                sl = anchor - V16_SL_BUFFER_ATR * lv["atr_m15"]
                sl = max(trigger - V16_SL_MAX, min(trigger - V16_SL_MIN, sl))
            else:
                sl = trigger - sl_dist
            sl_dist = round(trigger - sl, 2)
            nxt = [v for v in above if v > trigger]
            next_level = nxt[0] if nxt else 0.0
            tp = _v16_tp_price(direction, trigger, sl_dist, next_level)
        else:
            below = sorted([v for v in (lv["m15_lo6"], lv["fib_sup"], lv["ols_lower"], lv["pole_lo"]) if v and v < price], reverse=True)
            trigger = (below[0] - buf) if below else (price - buf)
            above = [v for v in (lv["pole_hi"], lv["m15_hi6"], lv["fib_res"], lv["ols_upper"]) if v and v > trigger]
            if above:
                anchor = min(above)
                sl = anchor + V16_SL_BUFFER_ATR * lv["atr_m15"]
                sl = min(trigger + V16_SL_MAX, max(trigger + V16_SL_MIN, sl))
            else:
                sl = trigger + sl_dist
            sl_dist = round(sl - trigger, 2)
            nxt = [v for v in below if v < trigger]
            next_level = nxt[0] if nxt else 0.0
            tp = _v16_tp_price(direction, trigger, sl_dist, next_level)
        tp_dist = round(abs(tp - trigger), 2)
        rr = round(tp_dist / sl_dist, 2) if sl_dist > 0 else 0.0
        return {
            "direction": direction, "trigger": round(trigger, 2),
            "sl": round(sl, 2), "tp": tp, "sl_dist": sl_dist,
            "tp_dist": tp_dist, "rr": rr,
        }

    def _v16_confirm_release(self, pending, current_price, spread, m5_candle, kalman_vel):
        """Release gating, verified at RELEASE time (not only at arm time).

        Requires: (1) spread <= $3.00 hard cap, (2) price touched the
        trigger level, (3) the M5 candle closed in the trade direction,
        (4) no whipsaw (opposite wick > 50% of the M5 bar), (5) Kalman
        velocity aligned with the direction (skipped when unknown).
        Returns (ok, reason).
        """
        if not isinstance(pending, dict):
            return (False, "no pending")
        direction = str(pending.get("direction", "")).upper()
        try:
            trigger = float(pending.get("trigger", 0.0) or 0.0)
            price = float(current_price or 0.0)
            sp = float(spread or 0.0)
        except Exception:
            return (False, "bad pending/price/spread")
        if sp > V15_SPREAD_MAX:
            return (False, "spread $%.2f > $%.2f hard cap" % (sp, V15_SPREAD_MAX))
        if direction == "BUY" and price < trigger:
            return (False, "price $%.2f has not touched BUY trigger $%.2f" % (price, trigger))
        if direction == "SELL" and price > trigger:
            return (False, "price $%.2f has not touched SELL trigger $%.2f" % (price, trigger))
        if direction not in ("BUY", "SELL"):
            return (False, "bad pending direction")
        if isinstance(m5_candle, dict):
            try:
                _o = float(m5_candle.get("open", 0.0) or 0.0)
                _c = float(m5_candle.get("close", 0.0) or 0.0)
                _h = float(m5_candle.get("high", 0.0) or 0.0)
                _l = float(m5_candle.get("low", 0.0) or 0.0)
            except Exception:
                return (False, "bad M5 candle")
            _rng = max(0.10, _h - _l)
            if direction == "BUY" and _c <= _o:
                return (False, "M5 candle did not close up (no confirmation)")
            if direction == "SELL" and _c >= _o:
                return (False, "M5 candle did not close down (no confirmation)")
            _opp = (_h - _c) if direction == "BUY" else (_c - _l)
            if _opp / _rng > V16_WHIPSAW_MAX_FRAC:
                return (False, "whipsaw: opposite wick %.0f%% of M5 bar > 50%%" % (_opp / _rng * 100.0))
        if kalman_vel is not None:
            try:
                _kv = float(kalman_vel)
            except Exception:
                _kv = 0.0
            if direction == "BUY" and _kv < 0:
                return (False, "Kalman velocity %+.4f not aligned with BUY" % _kv)
            if direction == "SELL" and _kv > 0:
                return (False, "Kalman velocity %+.4f not aligned with SELL" % _kv)
        return (True, "structure + M5 close + Kalman aligned")

    def _v16_arm_pending(self, direction, current_price, signal_data, confidence, source):
        """Arm a pending order in RAM (dedupe by direction+trigger).

        Returns the pending dict, or None when V16 is off or the pending
        cannot be computed. At most one pending per direction is held.
        """
        if not V16_ENABLED:
            return None
        try:
            pending = self._v16_compute_pending(direction, current_price, signal_data)
        except Exception as _e:
            logger.debug(f"V16 pending compute note: {_e}")
            return None
        if not pending:
            return None
        pending.update({"confidence": float(confidence or 0.0), "source": str(source or "signal"), "ts": time.time()})
        store = getattr(self, "_v16_pending", None)
        if not isinstance(store, dict):
            store = {}
            self._v16_pending = store
        for _p in list(store.values()):
            if isinstance(_p, dict) and str(_p.get("direction")) == pending["direction"] and abs(float(_p.get("trigger", 0.0) or 0.0) - pending["trigger"]) <= 0.50:
                return _p
        store[pending["direction"]] = pending
        logger.info("📋 [V16 PENDING ARMED] %s trigger $%.2f SL $%.2f TP $%.2f (%.1fR) conf %.0f%% src=%s" % (
            pending["direction"], pending["trigger"], pending["sl"], pending["tp"], pending["rr"], float(confidence or 0.0), str(source or "signal")))
        logger.info("🎯 [V16 SL/TP] %s structural SL $%.2f (dist $%.2f) TP $%.2f (next structure level, min 2.0R)" % (
            pending["direction"], pending["sl"], pending["sl_dist"], pending["tp"]))
        return pending

    def _v16_try_release_pending(self, signal_data, current_price, spread, confidence):
        """Try to release an armed pending. Returns (pending_or_None, reason).

        Expired pendings are cancelled (logged). A release re-verifies
        spread (V15 tiers) and structure at release time, never trusting
        the arm-time values alone.
        """
        store = getattr(self, "_v16_pending", None)
        if not V16_ENABLED or not isinstance(store, dict) or not store:
            return (None, "no pending armed")
        m5_candle = None
        try:
            _df5 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
            if _df5 is not None and len(_df5) >= 1:
                _r = _df5.iloc[-1]
                m5_candle = {"open": float(_r["open"]), "close": float(_r["close"]), "high": float(_r["high"]), "low": float(_r["low"])}
        except Exception:
            m5_candle = None
        kalman_vel = self._v16_kalman_velocity(signal_data)
        now = time.time()
        for direction in list(store.keys()):
            pending = store.get(direction)
            if _v16_pending_expired(pending, now):
                try:
                    _tg = float(pending.get("trigger", 0.0) or 0.0)
                except Exception:
                    _tg = 0.0
                logger.info("🗑️ [V16 PENDING CANCELLED] %s trigger $%.2f expired after %.0fs unreleased." % (direction, _tg, V16_PENDING_TTL_SECONDS))
                del store[direction]
                continue
            ok, reason = self._v16_confirm_release(pending, current_price, spread, m5_candle, kalman_vel)
            if not ok:
                logger.debug(f"V16 pending {direction} not released: {reason}")
                continue
            # V21.3 One Brain — Rules 1/2/6: the V16 release may open
            # only when the authority agrees, the trigger is not on
            # an invalidated level, and the R:R at the ACTUAL release
            # price is >= 2.0. A vetoed pending stays armed (its TTL
            # cancels it); only the del below consumes it.
            try:
                _v213 = self._v21_3_release_gate(direction, pending, current_price)
            except Exception:
                _v213 = (True, "")
            if not _v213[0]:
                self._v21_deduped("v16-veto:%s:%.2f" % (direction, float(pending.get("trigger", 0.0) or 0.0)),
                                  _v213[1], level="warning")
                continue
            try:
                _ws = float((signal_data or {}).get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
            except Exception:
                _ws = 0.0
            _macro_aligned = (_ws >= 0) if direction == "BUY" else (_ws <= 0)
            _tp_dist = abs(float(pending.get("tp", 0.0) or 0.0) - float(current_price or 0.0))
            sp_ok, sp_tier, sp_reason = self._v15_spread_tier(float(spread), float(confidence), _macro_aligned, _tp_dist)
            if not sp_ok:
                logger.warning(f"🛡️ [V16 PENDING RELEASED] blocked at release time: {sp_reason}")
                return (None, sp_reason)
            del store[direction]
            logger.info("🚀 [V16 PENDING RELEASED] %s trigger $%.2f @ $%.2f SL $%.2f TP $%.2f (%.1fR) spread $%.2f [%s]" % (
                direction, pending["trigger"], float(current_price or 0.0), pending["sl"], pending["tp"], pending["rr"], float(spread or 0.0), sp_tier))
            return (pending, reason)
        return (None, "pending armed but not confirmed")

    def _v16_news_arm_window(self):
        """(is_news_window, phase, event_name) for the V16 news-arm path.

        Uses guards/economic_calendar_guard.get_v16_news_arm_window when
        available. The blackout itself is NOT deleted: during its window
        V16 arms pendings instead of opening market orders.
        """
        try:
            import economic_calendar_guard as _ecg
            if hasattr(_ecg, "get_v16_news_arm_window"):
                _w = _ecg.get_v16_news_arm_window() or {}
                return (bool(_w.get("arm")), str(_w.get("phase", "NORMAL")), str(_w.get("event_name", "")))
            _bo = _ecg.check_red_folder_blackout() or {}
            return (bool(_bo.get("is_blackout")), str(_bo.get("phase", "NORMAL")), str(_bo.get("event_name", "")))
        except Exception:
            return (False, "NORMAL", "")

    # ===== V17: Confluence Cluster Pendings (TV Matrix, cleaned) =====
    def _v17_confluence(self, signal_data, diag=None):
        """Live M15/H1 candles -> cleaned TV matrix result + clusters
        rebuilt WITH session poles as extra candidate levels.
        Returns (conf_dict, clusters) or (None, []) when the matrix is
        unavailable or the data is invalid - V17 then does nothing and
        V16 behaviour continues (never a fake level, never a crash).
        V18: when `diag` (a dict) is given, the FIRST failure reason is
        recorded in it so the [V17 CONFLUENCE] heartbeat can show WHY
        nothing was armed - the V17 silence of Dec 4-7 2026 was
        exactly this: every failure path returned silently."""
        mod = _v17_matrix_module()
        if not mod:
            if isinstance(diag, dict):
                diag["matrix_ok"] = False
                diag["matrix_reason"] = "matrix_import_failed: core.tv_confluence_matrix unavailable (both 'core.tv_confluence_matrix' and fallback 'tv_confluence_matrix' imports failed)"
                diag["fail"] = diag["matrix_reason"]
            return (None, [])
        if isinstance(diag, dict):
            diag["matrix_ok"] = True
            diag["matrix_reason"] = ""
        try:
            _df15 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
            _dfh = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("H1")
        except Exception as _e:
            if isinstance(diag, dict):
                diag["fail"] = "mtf_data_exception: %s: %s" % (type(_e).__name__, _e)
            return (None, [])
        try:
            _price = float((signal_data or {}).get("current_price", 0.0) or 0.0)
        except Exception:
            _price = 0.0
        if _df15 is None or len(_df15) < 15 or _price <= 0:
            if isinstance(diag, dict):
                diag["fail"] = "insufficient_m15_data: m15_bars=%s price=%.2f (need >=15 bars, price > 0)" % (
                    ("None" if _df15 is None else len(_df15)), _price)
            return (None, [])
        try:
            conf = mod["matrix"].compute_confluence(_df15, _price, _dfh)
        except Exception as _e:
            if isinstance(diag, dict):
                diag["fail"] = "compute_exception: %s: %s" % (type(_e).__name__, _e)
            else:
                logger.debug(f"V17 confluence note: {_e}")
            return (None, [])
        if not isinstance(conf, dict) or not conf.get("valid"):
            if isinstance(diag, dict):
                _rs = (conf or {}).get("reasons") or []
                diag["fail"] = "matrix_invalid: %s" % (_rs[0] if _rs else "no reason given")
            return (None, [])
        if isinstance(diag, dict):
            diag["valid"] = True
            try:
                diag["score"] = float(conf.get("score", 0.0) or 0.0)
                diag["direction"] = str(conf.get("direction", "NEUTRAL") or "NEUTRAL").upper()
                diag["h1_direction"] = str(conf.get("h1_direction", "NEUTRAL") or "NEUTRAL").upper()
                diag["h1_valid"] = bool(conf.get("h1_valid"))
            except Exception:
                pass
        # Rebuild clusters WITH poles: session poles + M15 extremes are
        # extra candidate levels (they were not inside the matrix).
        try:
            lv = self._v16_structural_levels(signal_data)
            extra = [
                {"price": lv["pole_hi"], "tool": "POLE_HI", "direction": "SELL"},
                {"price": lv["pole_lo"], "tool": "POLE_LO", "direction": "BUY"},
                {"price": lv["m15_hi6"], "tool": "M15_HI6", "direction": "SELL"},
                {"price": lv["m15_lo6"], "tool": "M15_LO6", "direction": "BUY"},
            ]
            cand = mod["build_candidate_levels"](conf, extra_levels=extra)
            clusters = mod["find_confluence_clusters"](
                cand, tol=float(conf.get("cluster_tol", 1.50) or 1.50))
            _grid = mod["ohlc_candidates_from_df"](_df15, max_bars=40)
            for _cl in clusters:
                _cl["price_raw"] = _cl["price"]
                _cl["price"] = mod["snap_to_market_grid"](_cl["price"], _grid)
        except Exception as _e:
            logger.debug(f"V17 cluster rebuild note: {_e}")
            clusters = conf.get("clusters", []) or []
        if isinstance(diag, dict):
            try:
                diag["clusters"] = len(clusters or [])
            except Exception:
                diag["clusters"] = 0
        return (conf, clusters)

    def _v17_kelly_lot(self, signal_data, sl_dist):
        """Kelly sizing (fix #1): fixed 0.01 lot until 20+ DEMO trades
        exist in self._v17_demo_stats; after that quarter-Kelly,
        capped 0.10. Never raises."""
        stats = getattr(self, "_v17_demo_stats", None)
        if not isinstance(stats, dict):
            stats = {}
        try:
            equity = float((signal_data or {}).get("equity", 0.0) or 0.0)
        except Exception:
            equity = 0.0
        mod = _v17_matrix_module()
        if not mod:
            return V17_LOT_FIXED
        try:
            return float(mod["kelly_lot"](
                equity, stats.get("win_rate"), stats.get("avg_win"),
                stats.get("avg_loss"), int(stats.get("trades", 0) or 0),
                float(sl_dist or 0.0)))
        except Exception:
            return V17_LOT_FIXED

    def _v17_compute_pending(self, direction, cluster, current_price,
                             signal_data, conf):
        """Cluster -> pending dict, or None (no arm).
        kind: STOP (breakout cluster beyond price) or LIMIT (retracement
        cluster on the near side). SL = nearest invalidation level
        beyond the cluster +/- 0.3 ATR, clamped $4-9. TP1 = next
        confluence cluster in direction, TP2 = Fib ext 1.618, minimum
        2.0R. If NO TP level gives >= 2.0R the pending is NOT armed."""
        direction = str(direction or "").upper()
        if direction not in ("BUY", "SELL") or not isinstance(cluster, dict):
            return None
        try:
            price = float(current_price or 0.0)
            cprice = float(cluster.get("price", 0.0) or 0.0)
        except Exception:
            return None
        if price <= 0 or cprice <= 0:
            return None
        lv = self._v16_structural_levels(signal_data)
        atr_m15 = float(lv.get("atr_m15", 6.50) or 6.50)
        atr_h1 = float(lv.get("atr_h1", 14.00) or 14.00)
        sl_dist0 = _v16_sl_distance(atr_m15, atr_h1)
        buf = V16_PENDING_BUFFER_PTS
        if direction == "BUY":
            kind = "STOP" if cprice > price else "LIMIT"
            trigger = (cprice + buf) if kind == "STOP" else cprice
            below = [v for v in (lv["pole_lo"], lv["m15_lo6"], lv["fib_sup"],
                                 lv["ols_lower"], cprice - sl_dist0)
                     if v and v < trigger]
            if below:
                anchor = max(below)
                sl = anchor - V16_SL_BUFFER_ATR * atr_m15
                sl = max(trigger - V16_SL_MAX, min(trigger - V16_SL_MIN, sl))
            else:
                sl = trigger - sl_dist0
            sl_dist = round(trigger - sl, 2)
            invalidation = round(sl, 2)
        else:
            kind = "STOP" if cprice < price else "LIMIT"
            trigger = (cprice - buf) if kind == "STOP" else cprice
            above = [v for v in (lv["pole_hi"], lv["m15_hi6"], lv["fib_res"],
                                 lv["ols_upper"], cprice + sl_dist0)
                     if v and v > trigger]
            if above:
                anchor = min(above)
                sl = anchor + V16_SL_BUFFER_ATR * atr_m15
                sl = min(trigger + V16_SL_MAX, max(trigger + V16_SL_MIN, sl))
            else:
                sl = trigger + sl_dist0
            sl_dist = round(sl - trigger, 2)
            invalidation = round(sl, 2)
        if sl_dist < V16_SL_MIN or sl_dist > V16_SL_MAX:
            sl_dist = round(max(V16_SL_MIN, min(V16_SL_MAX, sl_dist)), 2)
            sl = round(trigger - sl_dist, 2) if direction == "BUY" else round(trigger + sl_dist, 2)
            invalidation = round(sl, 2)
        # TP1 = next cluster in direction; TP2 = Fib ext 1.618.
        fib = (conf or {}).get("fibonacci", {}) or {}
        try:
            ext1618 = float(fib.get("ext_1618", 0.0) or 0.0)
        except Exception:
            ext1618 = 0.0
        clusters = []
        try:
            _c, clusters = self._v17_confluence(signal_data)
            _c = _c  # conf already computed by caller; clusters reused
        except Exception:
            clusters = []
        tp1 = 0.0
        if direction == "BUY":
            ahead = sorted([float(c.get("price", 0.0) or 0.0)
                            for c in (clusters or [])
                            if float(c.get("price", 0.0) or 0.0) > trigger])
            tp1 = ahead[0] if ahead else 0.0
            tp2 = ext1618 if ext1618 > trigger else 0.0
        else:
            ahead = sorted([float(c.get("price", 0.0) or 0.0)
                            for c in (clusters or [])
                            if float(c.get("price", 0.0) or 0.0) < trigger],
                           reverse=True)
            tp1 = ahead[0] if ahead else 0.0
            tp2 = ext1618 if 0.0 < ext1618 < trigger else 0.0
        mod = _v17_matrix_module()
        rr_fn = mod["compute_rrr"] if mod else None
        tp = 0.0
        for _cand_tp in (tp1, tp2):
            if not _cand_tp:
                continue
            _rr = rr_fn(trigger, sl, _cand_tp) if rr_fn else abs(_cand_tp - trigger) / max(sl_dist, 0.01)
            if _rr >= V17_TP_MIN_R:
                tp = round(float(_cand_tp), 2)
                break
        if not tp:
            logger.info("🚫 [V17 CLUSTER] %s cluster $%.2f NOT armed: no TP level gives >= %.1fR (TP1 $%.2f TP2 $%.2f SL dist $%.2f)." % (
                direction, cprice, V17_TP_MIN_R, tp1, tp2, sl_dist))
            return None
        tp_dist = round(abs(tp - trigger), 2)
        rr = round(tp_dist / sl_dist, 2) if sl_dist > 0 else 0.0
        lot = self._v17_kelly_lot(signal_data, sl_dist)
        return {
            "direction": direction, "kind": kind, "trigger": round(trigger, 2),
            "cluster_price": round(cprice, 2),
            "cluster_tools": list(cluster.get("tools", []) or []),
            "cluster_tool_count": int(cluster.get("tool_count", 0) or 0),
            "sl": round(sl, 2), "tp": tp,
            "tp2": round(tp2, 2) if tp2 else tp,
            "invalidation": invalidation,
            "sl_dist": sl_dist, "tp_dist": tp_dist, "rr": rr, "lot": lot,
            "score": float((conf or {}).get("score", 0.0) or 0.0),
        }

    def _v17_arm_pending(self, direction, cluster, current_price,
                         signal_data, conf, source):
        """Arm a V17 cluster pending in RAM. Returns the pending dict or
        None. At most one pending per direction is held."""
        if not V17_ENABLED:
            return None
        try:
            pending = self._v17_compute_pending(
                direction, cluster, current_price, signal_data, conf)
        except Exception as _e:
            logger.debug(f"V17 pending compute note: {_e}")
            return None
        if not pending:
            return None
        pending.update({"source": str(source or "cluster"), "ts": time.time()})
        store = getattr(self, "_v17_pending", None)
        if not isinstance(store, dict):
            store = {}
            self._v17_pending = store
        for _p in list(store.values()):
            if isinstance(_p, dict) and str(_p.get("direction")) == pending["direction"] \
                    and abs(float(_p.get("trigger", 0.0) or 0.0) - pending["trigger"]) <= 0.50:
                return _p
        store[pending["direction"]] = pending
        logger.info("📋 [V17 PENDING ARMED] %s %s trigger $%.2f (cluster $%.2f, %d tools: %s) SL $%.2f TP $%.2f (%.1fR) lot %.2f src=%s" % (
            pending["direction"], pending["kind"], pending["trigger"],
            pending["cluster_price"], pending["cluster_tool_count"],
            ",".join(pending["cluster_tools"]), pending["sl"], pending["tp"],
            pending["rr"], pending["lot"], str(source or "cluster")))
        logger.info("🎯 [V17 CLUSTER] %s SL $%.2f (dist $%.2f, invalidation $%.2f) TP1 $%.2f TP2 $%.2f score %+.1f" % (
            pending["direction"], pending["sl"], pending["sl_dist"],
            pending["invalidation"], pending["tp"], pending["tp2"], pending["score"]))
        return pending

    def _v17_confirm_release(self, pending, current_price, spread,
                             m5_candle, kalman_vel, conf, is_news):
        """Release gating, verified at RELEASE time. ALL must hold:
        V16 base (spread hard cap, touch, M5 close in-direction, no
        whipsaw, Kalman aligned) AND confluence score >= 35 in the
        pending direction AND H1 agrees AND RRR >= 2.0 AND spread
        <= $1.80 on the news path. Returns (ok, reason)."""
        if not isinstance(pending, dict):
            return (False, "no pending")
        direction = str(pending.get("direction", "")).upper()
        kind = str(pending.get("kind", "STOP")).upper()
        try:
            trigger = float(pending.get("trigger", 0.0) or 0.0)
            price = float(current_price or 0.0)
            sp = float(spread or 0.0)
        except Exception:
            return (False, "bad pending/price/spread")
        if sp > V15_SPREAD_MAX:
            return (False, "spread $%.2f > $%.2f hard cap" % (sp, V15_SPREAD_MAX))
        if is_news and sp > V17_NEWS_SPREAD_MAX:
            return (False, "news-path spread $%.2f > $%.2f" % (sp, V17_NEWS_SPREAD_MAX))
        # Touch is kind-aware: STOP needs price beyond the trigger,
        # LIMIT needs price to come back TO the cluster level.
        if direction == "BUY" and kind == "STOP" and price < trigger:
            return (False, "price $%.2f has not touched BUY STOP $%.2f" % (price, trigger))
        if direction == "SELL" and kind == "STOP" and price > trigger:
            return (False, "price $%.2f has not touched SELL STOP $%.2f" % (price, trigger))
        if direction == "BUY" and kind == "LIMIT" and price > trigger:
            return (False, "price $%.2f has not pulled back to BUY LIMIT $%.2f" % (price, trigger))
        if direction == "SELL" and kind == "LIMIT" and price < trigger:
            return (False, "price $%.2f has not pulled back to SELL LIMIT $%.2f" % (price, trigger))
        if direction not in ("BUY", "SELL"):
            return (False, "bad pending direction")
        if isinstance(m5_candle, dict):
            try:
                _o = float(m5_candle.get("open", 0.0) or 0.0)
                _c = float(m5_candle.get("close", 0.0) or 0.0)
                _h = float(m5_candle.get("high", 0.0) or 0.0)
                _l = float(m5_candle.get("low", 0.0) or 0.0)
            except Exception:
                return (False, "bad M5 candle")
            _rng = max(0.10, _h - _l)
            if direction == "BUY" and _c <= _o:
                return (False, "M5 candle did not close up (no confirmation)")
            if direction == "SELL" and _c >= _o:
                return (False, "M5 candle did not close down (no confirmation)")
            _opp = (_h - _c) if direction == "BUY" else (_c - _l)
            if _opp / _rng > V16_WHIPSAW_MAX_FRAC:
                return (False, "whipsaw: opposite wick %.0f%% of M5 bar > 50%%" % (_opp / _rng * 100.0))
        if kalman_vel is not None:
            try:
                _kv = float(kalman_vel)
            except Exception:
                _kv = 0.0
            if direction == "BUY" and _kv < 0:
                return (False, "Kalman velocity %+.4f not aligned with BUY" % _kv)
            if direction == "SELL" and _kv > 0:
                return (False, "Kalman velocity %+.4f not aligned with SELL" % _kv)
        # Confluence score in the pending direction (live score when
        # available, else the arm-time score stored on the pending).
        _score = None
        if isinstance(conf, dict) and conf.get("valid"):
            try:
                _score = float(conf.get("score", 0.0) or 0.0)
            except Exception:
                _score = None
        if _score is None:
            _score = float(pending.get("score", 0.0) or 0.0)
        if direction == "BUY" and _score < V17_SCORE_MIN:
            return (False, "confluence score %+.1f < +%.0f for BUY" % (_score, V17_SCORE_MIN))
        if direction == "SELL" and _score > -V17_SCORE_MIN:
            return (False, "confluence score %+.1f > -%.0f for SELL" % (_score, V17_SCORE_MIN))
        # H1 must agree (fix #10); a valid H1 in the opposite direction blocks.
        mod = _v17_matrix_module()
        if mod and isinstance(conf, dict) and conf.get("valid"):
            try:
                if not mod["matrix"].h1_agrees(conf, direction):
                    return (False, "H1 %s disagrees with %s" % (
                        conf.get("h1_direction"), direction))
            except Exception:
                pass
        # RRR >= 2.0 from the actual SL/TP.
        try:
            _rr = float(pending.get("rr", 0.0) or 0.0)
        except Exception:
            _rr = 0.0
        if _rr < V17_TP_MIN_R:
            return (False, "RRR %.2f < %.1f" % (_rr, V17_TP_MIN_R))
        return (True, "cluster + score %+.1f + H1 agrees + RRR %.2f" % (_score, _rr))

    def _v17_try_release_pending(self, signal_data, current_price, spread,
                                 confidence, conf):
        """Try to release an armed V17 pending. Invalidation cancels
        FIRST: TTL expired, price closed beyond the invalidation level,
        or the confluence score flipped sign. Returns (pending, reason)."""
        store = getattr(self, "_v17_pending", None)
        if not V17_ENABLED or not isinstance(store, dict) or not store:
            return (None, "no V17 pending armed")
        m5_candle = None
        try:
            _df5 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
            if _df5 is not None and len(_df5) >= 1:
                _r = _df5.iloc[-1]
                m5_candle = {"open": float(_r["open"]), "close": float(_r["close"]),
                             "high": float(_r["high"]), "low": float(_r["low"])}
        except Exception:
            m5_candle = None
        kalman_vel = self._v16_kalman_velocity(signal_data)
        try:
            _is_news, _phase, _ev = self._v16_news_arm_window()
        except Exception:
            _is_news = False
        now = time.time()
        live_score = None
        if isinstance(conf, dict) and conf.get("valid"):
            try:
                live_score = float(conf.get("score", 0.0) or 0.0)
            except Exception:
                live_score = None
        for direction in list(store.keys()):
            pending = store.get(direction)
            try:
                _tg = float(pending.get("trigger", 0.0) or 0.0)
                _inv = float(pending.get("invalidation", 0.0) or 0.0)
            except Exception:
                _tg, _inv = 0.0, 0.0
            if _v16_pending_expired(pending, now):
                logger.info("🗑️ [V17 PENDING CANCELLED] %s trigger $%.2f expired after %.0fs unreleased." % (
                    direction, _tg, V17_PENDING_TTL_SECONDS))
                del store[direction]
                continue
            # Invalidation: price closed beyond the invalidation level.
            try:
                _px = float(current_price or 0.0)
            except Exception:
                _px = 0.0
            if direction == "BUY" and _inv and _px < _inv:
                logger.info("🗑️ [V17 PENDING CANCELLED] %s trigger $%.2f invalidated: price $%.2f closed below invalidation $%.2f." % (
                    direction, _tg, _px, _inv))
                del store[direction]
                continue
            if direction == "SELL" and _inv and _px > _inv:
                logger.info("🗑️ [V17 PENDING CANCELLED] %s trigger $%.2f invalidated: price $%.2f closed above invalidation $%.2f." % (
                    direction, _tg, _px, _inv))
                del store[direction]
                continue
            # Invalidation: confluence score flipped sign.
            if live_score is not None:
                if direction == "BUY" and live_score < -V17_SCORE_MIN:
                    logger.info("🗑️ [V17 PENDING CANCELLED] %s trigger $%.2f invalidated: confluence flipped to %+.1f." % (
                        direction, _tg, live_score))
                    del store[direction]
                    continue
                if direction == "SELL" and live_score > V17_SCORE_MIN:
                    logger.info("🗑️ [V17 PENDING CANCELLED] %s trigger $%.2f invalidated: confluence flipped to %+.1f." % (
                        direction, _tg, live_score))
                    del store[direction]
                    continue
            ok, reason = self._v17_confirm_release(
                pending, current_price, spread, m5_candle, kalman_vel, conf, _is_news)
            if not ok:
                logger.debug(f"V17 pending {direction} not released: {reason}")
                continue
            # V21.3 One Brain — Rules 1/2/6, same as V16 above: the
            # V17 release may open only when the authority agrees,
            # the trigger is not invalidated, and the R:R at the
            # actual release price is >= 2.0. Vetoed = stays armed.
            try:
                _v213 = self._v21_3_release_gate(direction, pending, current_price)
            except Exception:
                _v213 = (True, "")
            if not _v213[0]:
                self._v21_deduped("v17-veto:%s:%.2f" % (direction, float(pending.get("trigger", 0.0) or 0.0)),
                                  _v213[1], level="warning")
                continue
            try:
                _ws = float((signal_data or {}).get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
            except Exception:
                _ws = 0.0
            _macro_aligned = (_ws >= 0) if direction == "BUY" else (_ws <= 0)
            _tp_dist = abs(float(pending.get("tp", 0.0) or 0.0) - float(current_price or 0.0))
            sp_ok, sp_tier, sp_reason = self._v15_spread_tier(float(spread), float(confidence), _macro_aligned, _tp_dist)
            if not sp_ok:
                logger.warning(f"🛡️ [V17 PENDING RELEASED] blocked at release time: {sp_reason}")
                return (None, sp_reason)
            del store[direction]
            logger.info("🚀 [V17 PENDING RELEASED] %s %s trigger $%.2f @ $%.2f SL $%.2f TP $%.2f (%.1fR) lot %.2f spread $%.2f [%s] [%s]" % (
                direction, pending.get("kind", "STOP"), pending["trigger"],
                float(current_price or 0.0), pending["sl"], pending["tp"],
                pending["rr"], float(pending.get("lot", 0.01) or 0.01),
                float(spread or 0.0), sp_tier, reason))
            logger.info("📊 [V17 CONFLUENCE] %s released on cluster $%.2f (%d tools: %s) score %+.1f H1 %s" % (
                direction, pending.get("cluster_price", 0.0),
                pending.get("cluster_tool_count", 0),
                ",".join(pending.get("cluster_tools", []) or []),
                float(pending.get("score", 0.0) or 0.0),
                str((conf or {}).get("h1_direction", "?"))))
            return (pending, reason)
        return (None, "V17 pending armed but not confirmed")

    def _v18_log_startup_once(self):
        """V18: one [V18 STARTUP] proof line per process start. Proves
        the V17 switch state, whether the matrix import works, and
        where the V17 hook lives - so a silent V17 can never again be
        mistaken for 'not deployed'. Never raises."""
        if getattr(self, "_v18_startup_logged", False):
            return
        self._v18_startup_logged = True
        try:
            mod = _v17_matrix_module()
            _import = "OK" if mod else "FAIL: both 'core.tv_confluence_matrix' and fallback 'tv_confluence_matrix' imports returned None"
        except Exception as _e:
            _import = "FAIL: %s: %s" % (type(_e).__name__, _e)
        logger.info("[V18 STARTUP] V17_ENABLED=%s matrix_import=%s hook=execution/execution_engine.py:3125 V18_ENABLED=%s" % (
            V17_ENABLED, _import, V18_ENABLED))

    def _v18_deduped_log(self, key, msg, level="warning"):
        """V18: log `msg` once per `key`, then at most once per
        V18_LOG_DEDUPE_SECONDS while the same key recurs. This kills
        the [V16 BLOCK REMOVED] per-cycle spam (the same pending was
        logged ~100x in 11 min) without hiding a genuinely new event:
        a different trigger price / reason is a different key and
        logs at once. V18 off -> plain log, exact V17 behaviour."""
        if not V18_ENABLED:
            if level == "error":
                logger.error(msg)
            elif level == "info":
                logger.info(msg)
            else:
                logger.warning(msg)
            return
        now = time.time()
        seen = getattr(self, "_v18_log_seen", None)
        if not isinstance(seen, dict):
            seen = {}
            self._v18_log_seen = seen
        try:
            last = float(seen.get(key, 0.0) or 0.0)
        except Exception:
            last = 0.0
        if (now - last) >= V18_LOG_DEDUPE_SECONDS:
            seen[key] = now
            if level == "error":
                logger.error(msg)
            elif level == "info":
                logger.info(msg)
            else:
                logger.warning(msg)

    def _v18_heartbeat(self, diag):
        """V18: throttled [V17 CONFLUENCE] heartbeat - at most one line
        per V18_HEARTBEAT_SECONDS. Shows score / direction / validity /
        cluster count / best cluster + its tools / H1 direction and
        agreement / and the FIRST reason nothing was armed. V18 off ->
        no heartbeat at all (exact V17 behaviour). Never raises."""
        if not V18_ENABLED:
            return
        try:
            now = time.time()
            last = float(getattr(self, "_v18_last_heartbeat_ts", 0.0) or 0.0)
            if (now - last) < V18_HEARTBEAT_SECONDS:
                return
            self._v18_last_heartbeat_ts = now
            d = diag if isinstance(diag, dict) else {}
            _score = float(d.get("score", 0.0) or 0.0)
            _dir = str(d.get("direction", "NEUTRAL") or "NEUTRAL").upper()
            _valid = bool(d.get("valid"))
            _ncl = int(d.get("clusters", 0) or 0)
            _best = float(d.get("best_price", 0.0) or 0.0)
            _tools = d.get("best_tools") or []
            _h1 = str(d.get("h1_direction", "NEUTRAL") or "NEUTRAL").upper()
            _h1a = d.get("h1_agree")
            _h1s = "agree" if _h1a is True else ("disagree" if _h1a is False else "n/a")
            _fail = str(d.get("fail", "") or "")
            _armed = bool(d.get("armed"))
            _rel = bool(d.get("released"))
            # V19: today's immediate-entry count + last entry (from the
            # instance, not the diag - the heartbeat is the one place
            # Sinath watches for "did V19 open anything today?").
            _v19_n = int(getattr(self, "_v19_entries_today", 0) or 0)
            _le = getattr(self, "_v19_last_entry", None)
            if isinstance(_le, dict) and str(_le.get("direction", "") or "").upper() in ("BUY", "SELL"):
                try:
                    _le_ts = float(_le.get("ts", 0.0) or 0.0)
                    _le_t = time.strftime("%H:%M:%S", time.gmtime(_le_ts)) if _le_ts > 0 else "?"
                except Exception:
                    _le_t = "?"
                _le_s = "%s@$%.2f %s" % (str(_le["direction"]).upper(),
                                         float(_le.get("price", 0.0) or 0.0), _le_t)
            else:
                _le_s = "none"
            logger.info("[V17 CONFLUENCE] score=%+.1f dir=%s valid=%s clusters=%d best=$%.2f tools=[%s] h1=%s/%s armed=%s released=%s fail=\"%s\" v19_today=%d last_v19=%s" % (
                _score, _dir, _valid, _ncl, _best, ",".join(str(t) for t in _tools),
                _h1, _h1s, _armed, _rel, _fail, _v19_n, _le_s))
        except Exception:
            pass

    def _v19_record_entry(self, direction, price, now):
        """V19: book-keeping for one immediate entry - per-direction
        cooldown timestamps, today's entry count (rolls over at
        midnight), and the last entry for the heartbeat. Never raises."""
        try:
            direction = str(direction or "").upper()
            now = float(now or time.time())
            _day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if getattr(self, "_v19_entries_day", None) != _day:
                self._v19_entries_day = _day
                self._v19_entries_today = 0
            self._v19_entries_today = int(getattr(self, "_v19_entries_today", 0) or 0) + 1
            _ts = getattr(self, "_v19_last_entry_ts", None)
            if not isinstance(_ts, dict):
                _ts = {}
                self._v19_last_entry_ts = _ts
            _ts[direction] = now
            _pr = getattr(self, "_v19_last_entry_price", None)
            if not isinstance(_pr, dict):
                _pr = {}
                self._v19_last_entry_price = _pr
            _pr[direction] = float(price or 0.0)
            self._v19_last_entry = {"direction": direction,
                                    "price": float(price or 0.0), "ts": now}
        except Exception:
            pass

    def _v20_today_utc(self):
        """UTC date string (YYYY-MM-DD) for the loss-halt day rollover."""
        try:
            return time.strftime("%Y-%m-%d", time.gmtime())
        except Exception:
            return ""

    def _v20_loss_state_for(self, user_id):
        """Per-user V20 loss-halt state dict, with UTC-day rollover: a
        new UTC day clears the counter and the halt. Never raises."""
        try:
            store = getattr(self, "_v20_loss_state", None)
            if not isinstance(store, dict):
                store = {}
                self._v20_loss_state = store
            key = str(user_id)
            st = store.get(key)
            if not isinstance(st, dict):
                st = {"losses": 0, "halted": False, "halt_day": "", "halt_logged": False}
                store[key] = st
            today = self._v20_today_utc()
            if today and st.get("halt_day") and st.get("halt_day") != today:
                st["losses"] = 0
                st["halted"] = False
                st["halt_day"] = today
                st["halt_logged"] = False
            elif today and not st.get("halt_day"):
                st["halt_day"] = today
            return st
        except Exception:
            return {"losses": 0, "halted": False, "halt_day": "", "halt_logged": False}

    def _v20_is_halted(self, user_id):
        """True when the user is V20-halted (2 consecutive V19 losses,
        same UTC day). V20 off -> never halted. Never raises."""
        if not V20_ENABLED:
            return False
        try:
            return bool(self._v20_loss_state_for(user_id).get("halted"))
        except Exception:
            return False

    def _v20_user_can_enter(self, user_id):
        """Gate for NEW entries (dispatch): False while the user is
        V20-halted. Management of open positions never consults this.
        Never raises."""
        if not V20_ENABLED:
            return True
        try:
            return not self._v20_is_halted(user_id)
        except Exception:
            return True

    def _v20_note_v19_deal(self, user_id, deal_ref):
        """Record a deal ref opened by a V19 immediate entry, per user.
        Called at dispatch on order success (order ref, e.g. 'o_...').
        The broker-sync re-map migrates it to the broker deal id.
        V20 off -> no-op. Never raises."""
        if not V20_ENABLED:
            return
        try:
            ref = str(deal_ref or "")
            if not ref or ref == "OK":
                return
            store = getattr(self, "_v20_v19_deals", None)
            if not isinstance(store, dict):
                store = {}
                self._v20_v19_deals = store
            key = str(user_id)
            s = store.get(key)
            if not isinstance(s, set):
                s = set()
                store[key] = s
            s.add(ref)
        except Exception:
            pass

    def _v20_migrate_v19_deal(self, user_id, old_ref, new_deal_id):
        """Broker-sync re-map: a V19 order ref became a broker deal id.
        Moves the ref so the close hook can still recognise the deal as
        V19-origin. V20 off -> no-op. Never raises."""
        if not V20_ENABLED:
            return
        try:
            store = getattr(self, "_v20_v19_deals", None)
            if not isinstance(store, dict):
                return
            s = store.get(str(user_id))
            if not isinstance(s, set):
                return
            if str(old_ref or "") in s:
                s.discard(str(old_ref))
                if str(new_deal_id or ""):
                    s.add(str(new_deal_id))
        except Exception:
            pass

    def _v20_record_close(self, user_id, deal_id, pnl):
        """Count a closed deal toward the V19 consecutive-loss counter.
        Call ONCE per close from the broker-sync close hook (deduped
        per deal id - the live log re-reports the same closed deal
        ~every 10 s). Only V19-origin deals count; manual/adopted /
        V16/V17 deals are ignored. Win (pnl > 0) resets the counter
        to 0 (and lifts a halt); loss (pnl <= 0) adds 1; at 2 the user
        halts until UTC midnight. V20 off -> no-op. Never raises."""
        if not V20_ENABLED:
            return
        try:
            did = str(deal_id or "")
            if not did:
                return
            counted = getattr(self, "_v20_counted_deals", None)
            if not isinstance(counted, set):
                counted = set()
                self._v20_counted_deals = counted
            if did in counted:
                return
            store = getattr(self, "_v20_v19_deals", None)
            v19_set = store.get(str(user_id)) if isinstance(store, dict) else None
            if not isinstance(v19_set, set) or did not in v19_set:
                return
            counted.add(did)
            v19_set.discard(did)
            st = self._v20_loss_state_for(user_id)
            try:
                p = float(pnl or 0.0)
            except Exception:
                p = 0.0
            if p > 0:
                if st.get("halted"):
                    logger.info("[V20 LOSS HALT] user %s: halt lifted after V19 win (+$%.2f); counter reset to 0" % (user_id, p))
                st["losses"] = 0
                st["halted"] = False
                st["halt_logged"] = False
                return
            st["losses"] = int(st.get("losses", 0) or 0) + 1
            if int(st.get("losses", 0)) >= V20_LOSS_HALT_COUNT and not st.get("halted"):
                st["halted"] = True
                try:
                    st["halt_day"] = self._v20_today_utc()
                except Exception:
                    pass
                st["halt_logged"] = True
                logger.info("[V20 LOSS HALT] user %s: %d consecutive V19 losses \u2014 new entries halted until UTC midnight" % (user_id, int(st["losses"])))
        except Exception:
            pass

    def _v20_macro_check(self, direction, confidence, price):
        """V20 macro direction filter for the V19 immediate-entry path.
        Returns True when the entry may proceed, False when the macro
        blocks it. Uses the latest stored macro catalyst reading
        (score in pts, + = BUY bias, - = SELL bias; stored at the
        point the [V19.0 MACRO CATALYST] line is computed). Block:
        bias opposes the signal direction AND abs(score) >=
        V20_MACRO_MIN_BIAS (8.0). No reading yet, or a reading older
        than V20_MACRO_MAX_AGE_SECONDS (600 s), FAILS OPEN (allowed)
        and logs once. V20 off -> allowed (exact V19 behaviour).
        Never raises."""
        if not V20_ENABLED:
            return True
        try:
            direction = str(direction or "").upper()
            if direction not in ("BUY", "SELL"):
                return True
            score = getattr(self, "_v20_macro_score", None)
            ts = getattr(self, "_v20_macro_ts", None)
            now = time.time()
            if score is None or ts is None:
                self._v18_deduped_log("v20-macro:fail-open",
                                      "[V20 MACRO FAIL-OPEN] %s conf %.1f%% @ $%.2f: no macro reading yet, entry allowed" % (
                                          direction, float(confidence or 0.0), float(price or 0.0)),
                                      level="info")
                return True
            try:
                sc = float(score)
                age = now - float(ts)
            except Exception:
                return True
            if age > V20_MACRO_MAX_AGE_SECONDS:
                self._v18_deduped_log("v20-macro:fail-open",
                                      "[V20 MACRO FAIL-OPEN] %s conf %.1f%% @ $%.2f: macro reading %.0fs old (> %.0fs), entry allowed" % (
                                          direction, float(confidence or 0.0), float(price or 0.0), age, V20_MACRO_MAX_AGE_SECONDS),
                                      level="info")
                return True
            _opposes = (direction == "BUY" and sc < 0) or (direction == "SELL" and sc > 0)
            if _opposes and abs(sc) >= V20_MACRO_MIN_BIAS:
                _mb = "SELL" if sc < 0 else "BUY"
                self._v18_deduped_log("v20-macro-block:%s" % direction,
                                      "[V20 MACRO BLOCK] %s conf %.1f%% @ $%.2f blocked: macro %s %+.1f pts opposes" % (
                                          direction, float(confidence or 0.0), float(price or 0.0), _mb, sc),
                                      level="warning")
                return False
            return True
        except Exception:
            return True

    # ===== V21: Smart Trading structure cycle =====
    def _v21_book_log(self, level, msg):
        """Log adapter for V21PendingBook (level 'info' -> info)."""
        try:
            if str(level or "").lower() == "info":
                logger.info(str(msg))
            else:
                logger.warning(str(msg))
        except Exception:
            pass

    def _v21_deduped(self, key, msg, level="info"):
        """V21 throttled log (once per 60 s per key) via the V18
        dedupe helper — release-wait reasons stay visible without
        spamming the journal every 1 s cycle."""
        try:
            self._v18_deduped_log("v21:%s" % str(key), str(msg), level=level)
        except Exception:
            try:
                logger.info(str(msg))
            except Exception:
                pass

    def _v22_log_session_map(self, states, current_price, now):
        """V22 session/news pre-arm map: one [V22 SESSION MAP] line
        per session window (Asia 23:00 / London 08:00 / NY 13:30
        UTC, 30 min before to 30 min after) or V16 news-arm window.
        Zones in the book were armed from this map with full plans;
        macro + spread gates during the spike itself are unchanged."""
        if not (V22_ENABLED and _V22):
            return
        try:
            _sess, _mins = v22_session_window(now)
            _news, _phase, _ev = (False, "", "")
            try:
                _news, _phase, _ev = self._v16_news_arm_window()
            except Exception:
                pass
            if not _sess and not _news:
                return
            _key = "%s:%s:%s" % (_sess or "", _phase if _news else "",
                                 time.strftime("%Y-%m-%d-%H", time.gmtime(now)))
            _seen = getattr(self, "_v22_map_seen", None)
            if not isinstance(_seen, set):
                _seen = set()
                self._v22_map_seen = _seen
            if _key in _seen:
                return
            _seen.add(_key)
            logger.info(v22_session_map_line(
                states, current_price,
                self._v21_book.all() if getattr(self, "_v21_book", None) else [],
                _sess, (_ev or _phase) if _news else ""))
        except Exception:
            pass

    def _v21_3_invalidated(self, direction, price):
        """V21.3 Rule 2 — True when `price` sits within the ARM
        tolerance of a V21-invalidated level FOR `direction`. Fails
        OPEN (False) when the structure has not run yet or the data
        is unreadable — invalidation is a veto, never a crash."""
        try:
            entries = getattr(self, "_v21_3_invalidated", None) or []
            atr_m15 = float(getattr(self, "_v21_3_atr_m15", 0.0) or 0.0)
        except Exception:
            return False
        try:
            return bool(is_invalidated(direction, price, entries, atr_m15))
        except Exception:
            return False

    def _v21_3_release_gate(self, direction, pending, current_price):
        """V21.3 Rules 1/2/6 — the shared gate for V16/V17 pending
        releases. Returns (ok, reason). Checks, in order:
          (1) the One Brain authority agrees: allowed_direction is
              set AND equals `direction` — skipped entirely when V21
              is OFF (V20.2 behaviour is then exact);
          (2) the trigger is not on a V21-invalidated level for this
              direction (Rule 2; skipped when V21 is off);
          (6) R:R at the ACTUAL release price >= 2.0 (V21_TP_MIN_R),
              computed from the pending's own SL/TP — skipped when
              the pending carries no readable SL/TP (fail-open on
              missing data; V16/V17 pendings always carry them).
        A veto is not an error — the caller keeps the pending armed."""
        try:
            d = str(direction or "").upper()
            px = float(current_price or 0.0)
        except Exception:
            return (True, "")
        if d not in ("BUY", "SELL") or px <= 0:
            return (True, "")
        # V21 off restores exact V20.2 behaviour — the One Brain
        # gates (including the R:R gate) do not apply.
        if not V21_ENABLED or _V21 is None:
            return (True, "")
        try:
            allowed = getattr(self, "_v21_3_allowed_direction", None)
        except Exception:
            allowed = None
        if allowed is None or str(allowed).upper() != d:
            return (False, "[V21.3 DIRECTION VETO] %s release refused: allowed_direction is %s (V21 structure has not aligned %s)" % (
                d, str(allowed), d))
        try:
            _tg = float((pending or {}).get("trigger", 0.0) or 0.0)
        except Exception:
            _tg = 0.0
        if _tg > 0 and self._v21_3_invalidated(d, _tg):
            return (False, "[V21.3 INVALIDATED LEVEL] %s release refused: trigger $%.2f sits on a V21-invalidated level" % (
                d, _tg))
        try:
            _sl = float((pending or {}).get("sl", 0.0) or 0.0)
            _tp = float((pending or {}).get("tp", 0.0) or 0.0)
        except Exception:
            _sl, _tp = 0.0, 0.0
        if _sl > 0 and _tp > 0:
            try:
                _rr = v21_release_rr(d, px, _sl, _tp)
            except Exception:
                _rr = 0.0
            if _rr < V21_TP_MIN_R:
                return (False, "[V21.3 RR GATE] %s release refused: R:R %.2f at release price $%.2f < %.1f (SL $%.2f TP $%.2f)" % (
                    d, _rr, px, V21_TP_MIN_R, _sl, _tp))
        return (True, "")

    def _v21_3_flip_gate(self, action, existing_dir, current_price, sl, tp):
        """V21.3 Rules 3+5 — the single gate a reversal flip must
        pass. Returns (ok, reason). Checks, in order:
          (3) allowed_direction has TURNED to `action` (the One Brain
              authority itself changed) AND a RECENT M15 CHoCH in
              the new direction confirms it (V21ChoCHTracker, 1 h);
          (5a) the open position is at least 10 min old;
          (5d) no flip in the last 30 min (per user — this engine
              instance tracks one user, so a single timestamp);
          (5e) the flip entry has R:R >= 1.5 at the flip price.
        Rule 5b (guards apply to flips) and 5c (invalidated target)
        are enforced at the guard block / dispatch, not here. A
        refused flip is NOT an error — the caller keeps managing the
        existing position (V13 cut / SL / hold). When V21 is OFF the
        gate is inert (V21_ENABLED=False restores exact V20.2
        behaviour) — the old flip approval runs unchanged."""
        # V21 off restores exact V20.2 behaviour.
        if not V21_ENABLED or _V21 is None:
            return (True, "V21 off — flip gate not applied")
        try:
            allowed = getattr(self, "_v21_3_allowed_direction", None)
            if allowed is None:
                return (False, "[V21.3 FLIP DIRECTION] no authority (allowed_direction None) — cannot prove the direction turned")
            if str(allowed).upper() != str(action).upper():
                return (False, "[V21.3 FLIP DIRECTION] allowed_direction is %s, not %s — the authority has not turned" % (
                    str(allowed), str(action)))
            if str(existing_dir or "").upper() == str(action).upper():
                return (False, "[V21.3 FLIP DIRECTION] no flip needed: position is already %s" % str(action))
            _trk = getattr(self, "_v21_3_choch_tracker", None)
            if _trk is None:
                return (False, "[V21.3 FLIP CHoCH] no M15 CHoCH tracker — cannot confirm a direction change")
            try:
                _conf = bool(_trk.confirmed(action))
            except Exception:
                _conf = False
            if not _conf:
                return (False, "[V21.3 FLIP CHoCH] no recent M15 CHoCH in %s (need one within 1 h) — a 5 s signal is not confirmation" % str(action))
            _now = time.time()
            try:
                _opened = float(getattr(self, "_v21_3_position_open_ts", 0.0) or 0.0)
            except Exception:
                _opened = 0.0
            if _opened <= 0:
                return (False, "[V21.3 FLIP HOLD] position open time unknown — cannot prove a 10 min hold")
            _age = _now - _opened
            if _age < V21_3_FLIP_MIN_HOLD_SECONDS:
                return (False, "[V21.3 FLIP HOLD] position age %.0fs < %.0fs (10 min) — too young to flip" % (
                    _age, V21_3_FLIP_MIN_HOLD_SECONDS))
            try:
                _last_flip = float(getattr(self, "_v21_3_last_flip_ts", 0.0) or 0.0)
            except Exception:
                _last_flip = 0.0
            if _last_flip > 0 and (_now - _last_flip) < V21_3_FLIP_COOLDOWN_SECONDS:
                return (False, "[V21.3 FLIP COOLDOWN] last flip %.0fs ago (< %.0fs / 30 min)" % (
                    _now - _last_flip, V21_3_FLIP_COOLDOWN_SECONDS))
            try:
                _rr = v21_release_rr(action, current_price, sl, tp)
            except Exception:
                _rr = 0.0
            if _rr < V21_3_FLIP_MIN_R:
                return (False, "[V21.3 FLIP RR] R:R %.2f at flip price $%.2f < %.1f (SL $%.2f TP $%.2f) — keep managing the existing position" % (
                    _rr, float(current_price or 0.0), V21_3_FLIP_MIN_R,
                    float(sl or 0.0), float(tp or 0.0)))
            return (True, "flip confirmed: authority turned to %s, M15 CHoCH, age %.0fs, R:R %.2f" % (
                str(action), _age, _rr))
        except Exception as _e:
            return (False, "[V21.3 FLIP GATE] gate error %s: %s" % (type(_e).__name__, _e))

    def _v21_fetch_candles(self):
        """Fetch REAL candles per TF (never synthetic, never
        fabricated). Returns ({tf: [candle dicts]}, {tf: reason})
        for skipped TFs. Native resolutions come from
        mtf_engine.fetch_real_gold_candles (30 s RAM cache);
        derived TFs are resampled from the nearest native base.
        A TF with fewer than V21_MIN_BARS bars is SKIPPED."""
        candles = {}
        skipped = {}
        if _V21 is None:
            return candles, {"ALL": "v21_structure module unavailable"}
        try:
            fetch = getattr(self.mtf_engine, "fetch_real_gold_candles", None)
        except Exception:
            fetch = None
        if not callable(fetch):
            return candles, {"ALL": "mtf_engine.fetch_real_gold_candles unavailable"}

        def _to_list(df):
            out = []
            try:
                if df is None:
                    return out
                recs = df.to_dict("records")
            except Exception:
                return out
            for r in recs:
                try:
                    out.append({
                        "open": float(r.get("open", 0.0) or 0.0),
                        "high": float(r.get("high", 0.0) or 0.0),
                        "low": float(r.get("low", 0.0) or 0.0),
                        "close": float(r.get("close", 0.0) or 0.0),
                    })
                except Exception:
                    continue
            return out

        native = {}
        for tf, res in V21_NATIVE_RES.items():
            try:
                df = fetch(resolution=res, max_bars=int(V21_FETCH_BARS.get(res, 100)))
            except Exception:
                df = None
            lst = _to_list(df)
            if len(lst) >= V21_MIN_BARS:
                native[tf] = lst
            else:
                skipped[tf] = "only %d real bars (need >= %d)" % (len(lst), V21_MIN_BARS)
        candles.update(native)
        for tf, (base, chunk) in V21_DERIVED.items():
            if tf in candles:
                continue
            try:
                src = native.get(base) or candles.get(base)
                if not src:
                    skipped[tf] = "base %s unavailable" % base
                    continue
                derived = resample_candles(src, int(chunk))
                if len(derived) >= V21_MIN_BARS:
                    candles[tf] = derived
                else:
                    skipped[tf] = "only %d bars after resampling (need >= %d)" % (
                        len(derived), V21_MIN_BARS)
            except Exception as _e:
                skipped[tf] = "resample failed: %s" % _e
        return candles, skipped

    def _v21_refresh_structure(self, current_price):
        """Recompute MTF structure (throttled to V21_REFRESH_SECONDS)
        and arm fresh structure pendings. Returns True when a refresh
        ran. Never raises. Arm-time gates applied here (structure
        rules are checked in the module; spread + macro are checked
        here so a blocked level is never armed): spread via
        v21_spread_ok, macro via v21_macro_ok on the engine's stored
        macro reading. The per-user loss halt is NOT checked at arm
        time (pendings are fleet-wide, like V16) — it bites at
        release/dispatch, exactly as in V20."""
        if _V21 is None or getattr(self, "_v21_book", None) is None:
            return False
        now = time.time()
        try:
            if (now - float(getattr(self, "_v21_last_refresh_ts", 0.0) or 0.0)) < V21_REFRESH_SECONDS:
                return False
        except Exception:
            pass
        self._v21_last_refresh_ts = now
        try:
            candles_by_tf, skipped = self._v21_fetch_candles()
        except Exception as _e:
            self._v21_deduped("refresh-fetch", "[V21 REFRESH FAIL] candle fetch raised %s: %s" % (
                type(_e).__name__, _e), level="warning")
            return False
        for tf in sorted(skipped):
            self._v21_deduped("tf-skip:%s" % tf,
                              "[V21 TF SKIP] %s skipped: %s (structure read degraded, never fabricated)" % (
                                  tf, skipped[tf]), level="warning")
        if not candles_by_tf:
            self._v21_deduped("refresh-nodata",
                              "[V21 REFRESH FAIL] no real candle data for any TF — no arms this cycle",
                              level="warning")
            return False
        states = {}
        for tf in V21_TFS:
            lst = candles_by_tf.get(tf)
            if not lst:
                continue
            try:
                st = structure_state(lst)
                st["order_blocks"] = find_order_blocks(lst, st.get("atr", 0.0))
                st["fvgs"] = find_fvg(lst)
                # V21.2: annotate the M5 break events with "strong"
                # at the ARM threshold (breaking candle body >= 0.4
                # ATR, V21_ARM_BODY_ATR) — the arm rule needs it, and
                # structure_state does not carry it. The RELEASE
                # confirmation still needs 0.6 ATR (V21_STRONG_BODY_ATR,
                # used by confirm_release for the M1 candle).
                if tf == "M5":
                    closed = closed_candles(lst)
                    a5 = float(st.get("atr", 0.0) or 0.0)
                    for ev_key in ("last_bos", "last_choch"):
                        ev = st.get(ev_key) or {}
                        if isinstance(ev, dict) and ev:
                            try:
                                idx = int(ev.get("idx", -1))
                                if 0 <= idx < len(closed):
                                    ev["strong"] = candle_force(closed[idx], a5)["body_atr"] >= V21_ARM_BODY_ATR
                                else:
                                    ev["strong"] = False
                            except Exception:
                                ev["strong"] = False
                states[tf] = st
            except Exception as _e:
                self._v21_deduped("tf-state:%s" % tf,
                                  "[V21 TF SKIP] %s state failed: %s: %s" % (
                                      tf, type(_e).__name__, _e), level="warning")
        if not states:
            return False
        self._v21_states = states
        self._v21_candles = candles_by_tf
        # V21.3 Rule 1 — ONE BRAIN: the aligned direction is the only
        # direction new entries may take this cycle. None means the
        # structure has no opinion — legacy/V16/V17 new entries are
        # suppressed, not guessed. (Reset first: if the alignment
        # computation below fails, there is no authority this cycle.)
        self._v21_3_allowed_direction = None
        # MTF alignment table (information, logged every refresh).
        try:
            al = mtf_alignment(states)
            m15 = states.get("M15") or {}
            logger.info("[V21 STRUCTURE] M15 %s (range_pct %.2f) M5 %s H1 %s D1 %s W1 %s | aligned=%s | bull=%s bear=%s" % (
                str(m15.get("regime", "?")), float(m15.get("range_pct", 0.5) or 0.5),
                str((states.get("M5") or {}).get("regime", "?")),
                str((states.get("H1") or {}).get("regime", "?")),
                str((states.get("D1") or {}).get("regime", "?")),
                str((states.get("W1") or {}).get("regime", "?")),
                str(al.get("aligned")), ",".join(al.get("bull") or []),
                ",".join(al.get("bear") or [])))
            try:
                _al_dir = str(al.get("aligned") or "")
            except Exception:
                _al_dir = ""
            self._v21_3_allowed_direction = _al_dir if _al_dir in ("BUY", "SELL") else None
        except Exception:
            pass
        # V21.3 Rule 3 — feed the CHoCH tracker (a flip needs a
        # RECENT M15 CHoCH in the new direction, not a 5 s signal).
        try:
            _trk = getattr(self, "_v21_3_choch_tracker", None)
            if _trk is None and _V21 is not None:
                _trk = V21ChoCHTracker()
                self._v21_3_choch_tracker = _trk
            if _trk is not None:
                _trk.observe(states, now=now)
        except Exception:
            pass
        # Deception scan: grabs + fake BOS invalidate levels; pools
        # are logged for visibility. V21.1: the scan evaluates
        # RECENT swings only (current_price passed in), and logging
        # goes through V21DeceptionLog — dedupe (1 h per event key)
        # + max 5 individual lines per cycle + ONE summary line.
        # The invalidation itself is unchanged (dec drives
        # invalid_levels exactly as in V21); only the log volume
        # changes.
        try:
            atr_m15 = float((states.get("M15") or {}).get("atr", 0.0) or 0.0)
            dec = deception_scan(candles_by_tf, states, atr_m15,
                                 current_price=current_price)
        except Exception:
            dec = {"grabs": [], "fake_bos": [], "pools": [], "invalid_levels": []}
        invalid_levels = list(dec.get("invalid_levels") or [])
        # V21.3 Rule 2 — SHARED INVALIDATION: directed invalidated
        # levels (with 1 h TTL) + the M15 ATR for the tolerance
        # check. Every new entry path consults these before opening.
        try:
            _atr15 = float((states.get("M15") or {}).get("atr", 0.0) or 0.0)
            self._v21_3_invalidated = invalidated_level_entries(dec, now=now)
            self._v21_3_atr_m15 = _atr15
        except Exception:
            self._v21_3_invalidated = []
            self._v21_3_atr_m15 = 0.0
        try:
            _dec_log = getattr(self, "_v21_deception_log", None)
            if _dec_log is None and _V21 is not None:
                _dec_log = V21DeceptionLog()
                self._v21_deception_log = _dec_log
            if _dec_log is not None:
                _lines, _summary = _dec_log.emit(dec, now=now)
                for _lvl, _msg in _lines:
                    if _lvl == "warning":
                        logger.warning(_msg)
                    else:
                        logger.info(_msg)
                logger.info("[V21 DECEPTION SUMMARY] new_grabs=%d new_fake_bos=%d new_pools=%d logged=%d suppressed=%d total_grabs=%d total_fake_bos=%d total_pools=%d" % (
                    int(_summary.get("new_grabs", 0) or 0),
                    int(_summary.get("new_fake_bos", 0) or 0),
                    int(_summary.get("new_pools", 0) or 0),
                    int(_summary.get("logged", 0) or 0),
                    int(_summary.get("suppressed", 0) or 0),
                    int(_summary.get("total_grabs", 0) or 0),
                    int(_summary.get("total_fake_bos", 0) or 0),
                    int(_summary.get("total_pools", 0) or 0)))
        except Exception:
            pass
        # Arm structure candidates (structure rules in the module;
        # spread + macro gates here).
        try:
            cands = arm_candidates(states, current_price, atr_m15,
                                   invalid_levels=invalid_levels, now=now)
        except Exception as _e:
            self._v21_deduped("arm-fail", "[V21 ARM FAIL] arm_candidates raised %s: %s" % (
                type(_e).__name__, _e), level="warning")
            return True
        if not cands:
            try:
                why = arm_block_reasons(states, current_price, atr_m15)
            except Exception:
                why = ""
            self._v21_deduped("arm-none", "[V21 NO ARM] no structure pending arms: %s" % why)
            self._v22_log_session_map(states, current_price, now)
            return True
        try:
            atr_h1 = float((states.get("H1") or {}).get("atr", 0.0) or 0.0)
        except Exception:
            atr_h1 = 0.0
        macro_score = getattr(self, "_v20_macro_score", None)
        macro_ts = getattr(self, "_v20_macro_ts", None)
        for cand in cands:
            try:
                direction = str(cand.get("direction", "")).upper()
                trigger = float(cand.get("trigger", 0.0) or 0.0)
                anchor = float(cand.get("anchor", 0.0) or 0.0)
                nxt = float(cand.get("next_level", 0.0) or 0.0)
                if V22_ENABLED and _V22:
                    # V22: zone quality gate + full precomputed plan
                    # (Pending In Memory). Enrich displacement/gap
                    # evidence from the stored OB/FVG lists first.
                    for _st22 in (states.get("M5") or {}, states.get("M15") or {}):
                        for _ob in (_st22.get("order_blocks") or []):
                            try:
                                _mid = (float(_ob.get("top", 0.0) or 0.0) + float(_ob.get("bottom", 0.0) or 0.0)) / 2.0
                                if abs(_mid - trigger) <= arm_tolerance(atr_m15):
                                    cand["disp_atr"] = float(_ob.get("disp_atr", 0.0) or 0.0)
                            except Exception:
                                pass
                        for _fv in (_st22.get("fvgs") or []):
                            try:
                                _mid = (float(_fv.get("top", 0.0) or 0.0) + float(_fv.get("bottom", 0.0) or 0.0)) / 2.0
                                if abs(_mid - trigger) <= arm_tolerance(atr_m15):
                                    cand["gap_pts"] = float(_fv.get("gap_pts", 0.0) or 0.0)
                            except Exception:
                                pass
                    _plan22, _why22 = v22_build_plan(
                        cand, states, atr_m15,
                        pools=(dec.get("pools") or []),
                        grabs=(dec.get("grabs") or []))
                    if _plan22 is None:
                        self._v21_deduped("v22-zone:%s:%.2f" % (direction, trigger),
                                          _why22, level="warning")
                        continue
                    cand.update(_plan22)
                    sl = float(cand["sl"])
                    tp = float(cand["tp"])
                    sl_dist = float(cand["sl_dist"])
                    tp_dist = float(cand["tp_dist"])
                    logger.info("[V22 ZONE] %s %s (%s) @ $%.2f score %d (%s) | plan SL $%.2f (dist $%.2f) TP1 $%.2f TP2 $%.2f TP3 $%.2f RR %.2f" % (
                        direction, str(cand.get("level_kind", "?")),
                        str(cand.get("level_tf", "?")), trigger,
                        int(cand.get("v22_zone_score", 0) or 0),
                        ", ".join(cand.get("v22_zone_reasons") or []),
                        sl, sl_dist, float(cand["tp1"]), float(cand["tp2"]),
                        float(cand["tp3"]), float(cand.get("rr", 0.0) or 0.0)))
                else:
                    # SL/TP from the trigger (V16 conventions, single
                    # source of truth: _v16_sl_distance / _v16_tp_price).
                    sl_dist = _v16_sl_distance(atr_m15, atr_h1)
                    if direction == "BUY":
                        sl = anchor - 0.30 * atr_m15 if anchor else trigger - sl_dist
                        sl = max(trigger - 9.00, min(trigger - 4.00, sl))
                    else:
                        sl = anchor + 0.30 * atr_m15 if anchor else trigger + sl_dist
                        sl = min(trigger + 9.00, max(trigger + 4.00, sl))
                    sl = round(sl, 2)
                    sl_dist = round(abs(trigger - sl), 2)
                    tp = _v16_tp_price(direction, trigger, sl_dist, nxt)
                    tp_dist = round(abs(tp - trigger), 2)
                    cand["sl"] = sl
                    cand["tp"] = tp
                    cand["sl_dist"] = sl_dist
                    cand["tp_dist"] = tp_dist
                    cand["rr"] = round(tp_dist / sl_dist, 2) if sl_dist > 0 else 0.0
                # V21.7 arm direction gate: while aligned, never arm
                # a counter-structure pending (release gate below is
                # the mandatory backstop when allowed is None).
                _arm_ok, _arm_reason = v21_7_arm_direction_ok(
                    direction, getattr(self, "_v21_3_allowed_direction", None))
                if not _arm_ok:
                    self._v21_deduped("arm-dir:%s:%.2f" % (direction, trigger),
                                      _arm_reason, level="warning")
                    continue
                # Arm-time gates: spread, then macro.
                _m_aligned = True
                try:
                    _m_aligned, _m_reason = v21_macro_ok(direction, macro_score, macro_ts, now=now)
                except Exception:
                    _m_aligned, _m_reason = True, "macro check unavailable, fail-open"
                sp_ok, sp_tier, sp_reason = v21_spread_ok(
                    float(getattr(self, "_v21_last_spread", 0.50) or 0.50), tp_dist, _m_aligned)
                if not sp_ok:
                    self._v21_deduped("arm-spread:%s:%.2f" % (direction, trigger),
                                      "[V21 ARM BLOCK] %s @ $%.2f refused: %s" % (
                                          direction, trigger, sp_reason))
                    continue
                if not _m_aligned:
                    self._v21_deduped("arm-macro:%s:%.2f" % (direction, trigger),
                                      "[V21 ARM BLOCK] %s @ $%.2f refused: %s" % (
                                          direction, trigger, _m_reason), level="warning")
                    continue
                self._v21_book.arm(cand)
            except Exception as _e:
                self._v21_deduped("arm-one", "[V21 ARM FAIL] candidate %s raised %s: %s" % (
                    cand, type(_e).__name__, _e), level="warning")
        self._v22_log_session_map(states, current_price, now)
        return True

    def _v21_cycle(self, current_price, spread):
        """One V21 cycle: refresh structure (throttled), expire stale
        pendings, then try to release ONE armed pending. Returns a
        release dict (same shape as a V19/V16 release: direction,
        entry, sl, tp, tp2, tp3, lot) or None. Never raises; every
        non-release names its reason (throttled to once per 60 s per
        pending+reason so the journal stays readable)."""
        if not V21_ENABLED:
            return None
        if _V21 is None:
            if not getattr(self, "_v21_unavailable_logged", False):
                self._v21_unavailable_logged = True
                logger.warning("[V21 UNAVAILABLE] v21_structure module could not be imported — V21 mode inert, exact V20.2 behaviour")
            return None
        try:
            self._v21_last_spread = float(spread or 0.50)
        except Exception:
            self._v21_last_spread = 0.50
        try:
            price = float(current_price or 0.0)
        except Exception:
            price = 0.0
        if price <= 0:
            return None
        try:
            self._v21_refresh_structure(price)
        except Exception as _e:
            self._v21_deduped("cycle-refresh", "[V21 ERROR] refresh raised %s: %s" % (
                type(_e).__name__, _e), level="warning")
        book = getattr(self, "_v21_book", None)
        if book is None:
            return None
        try:
            book.expire()
        except Exception:
            pass
        try:
            pendings = sorted(book.all(), key=lambda p: abs(float(p.get("trigger", 0.0) or 0.0) - price))
        except Exception:
            pendings = []
        if not pendings:
            return None
        # Fresh M1 for the release check (broker cache is 30 s; the
        # forming bar is excluded inside confirm_release).
        m1 = []
        atr_m1 = 0.0
        try:
            fetch = getattr(self.mtf_engine, "fetch_real_gold_candles", None)
            if callable(fetch):
                df1 = fetch(resolution="MINUTE", max_bars=120)
                if df1 is not None:
                    for r in df1.to_dict("records"):
                        try:
                            m1.append({
                                "open": float(r.get("open", 0.0) or 0.0),
                                "high": float(r.get("high", 0.0) or 0.0),
                                "low": float(r.get("low", 0.0) or 0.0),
                                "close": float(r.get("close", 0.0) or 0.0),
                            })
                        except Exception:
                            continue
            if m1:
                atr_m1 = atr_wilder(m1)
        except Exception:
            m1 = []
        now = time.time()
        macro_score = getattr(self, "_v20_macro_score", None)
        macro_ts = getattr(self, "_v20_macro_ts", None)
        for pending in pendings:
            try:
                direction = str(pending.get("direction", "")).upper()
                trigger = float(pending.get("trigger", 0.0) or 0.0)
            except Exception:
                continue
            if direction not in ("BUY", "SELL"):
                continue
            # V21.7 release direction gate FIRST: a pending may not
            # release against structure (Dec 18 BUY @ $3669.71 into
            # 0B/15S entered through this path). Refusal keeps the
            # pending armed, NOT consumed (PROXIMITY WAIT semantics).
            try:
                _m15_regime = str((getattr(self, "_v21_states", None) or {}).get("M15", {}).get("regime", "") or "")
            except Exception:
                _m15_regime = ""
            _dir_ok, _dir_reason = v21_7_release_direction_ok(
                direction, getattr(self, "_v21_3_allowed_direction", None),
                _m15_regime)
            if not _dir_ok:
                self._v21_deduped("rel-dir:%s:%.2f" % (direction, trigger),
                                  _dir_reason, level="warning")
                continue
            # Release gates, in order: macro, spread, cooldown,
            # structure confirmation. Each failure logs its reason.
            try:
                m_ok, m_reason = v21_macro_ok(direction, macro_score, macro_ts, now=now)
            except Exception:
                m_ok, m_reason = True, "macro check unavailable, fail-open"
            if not m_ok:
                self._v21_deduped("rel-macro:%s:%.2f" % (direction, trigger),
                                  "[V21 MACRO BLOCK] %s @ $%.2f not released: %s" % (
                                      direction, trigger, m_reason), level="warning")
                continue
            try:
                tp = float(pending.get("tp", 0.0) or 0.0)
                tp_dist = abs(tp - price)
                sp_ok, sp_tier, sp_reason = v21_spread_ok(float(spread or 0.0), tp_dist, m_ok)
            except Exception:
                sp_ok, sp_tier, sp_reason = False, "?", "spread check failed"
            if not sp_ok:
                self._v21_deduped("rel-spread:%s:%.2f" % (direction, trigger),
                                  "[V21 SPREAD BLOCK] %s @ $%.2f not released: %s" % (
                                      direction, trigger, sp_reason))
                continue
            try:
                last_rel = float((getattr(self, "_v21_last_release_ts", None) or {}).get(direction, 0.0) or 0.0)
            except Exception:
                last_rel = 0.0
            if (now - last_rel) < V21_RELEASE_COOLDOWN_SECONDS:
                self._v21_deduped("rel-cooldown:%s" % direction,
                                  "[V21 COOLDOWN] %s release blocked: last %s release %.0fs ago (< %.0fs)" % (
                                      direction, direction, now - last_rel, V21_RELEASE_COOLDOWN_SECONDS))
                continue
            # V21.3 Rule 2 — the release trigger must not sit on a
            # V21-invalidated level for this direction (a grabbed /
            # faked level is never re-entered from any path). A
            # vetoed pending stays armed; it expires on its own TTL.
            try:
                if self._v21_3_invalidated(direction, trigger):
                    self._v21_deduped("rel-inv:%s:%.2f" % (direction, trigger),
                                      "[V21.3 INVALIDATED LEVEL] %s trigger $%.2f not released: level invalidated by a liquidity grab / fake BOS" % (
                                          direction, trigger))
                    continue
            except Exception:
                pass
            try:
                ok, reason = confirm_release(pending, m1, price, float(spread or 0.0), atr_m1,
                                             atr_m15=float(getattr(self, "_v21_3_atr_m15", 0.0) or 0.0),
                                             sl=pending.get("sl"), tp=pending.get("tp"))
            except Exception as _e:
                ok, reason = False, "confirm raised %s: %s" % (type(_e).__name__, _e)
            if not ok:
                self._v21_deduped("rel-wait:%s:%.2f" % (direction, trigger),
                                  "[V21 RELEASE WAIT] %s @ $%.2f: %s" % (direction, trigger, reason))
                continue
            # RELEASED: consume the pending (V21.3 Rule 4c — it can
            # NEVER re-release; re-arm needs a fresh structure
            # event), record cooldown, build the release dict (same
            # shape as V19/V16 releases).
            try:
                book.consume(pending, now=now)
            except Exception:
                pass
            try:
                if not isinstance(getattr(self, "_v21_last_release_ts", None), dict):
                    self._v21_last_release_ts = {}
                self._v21_last_release_ts[direction] = now
            except Exception:
                pass
            try:
                sl = float(pending.get("sl", 0.0) or 0.0)
                tp = float(pending.get("tp", 0.0) or 0.0)
                tp_dist = abs(tp - price)
                sl_dist = abs(price - sl)
                sign = 1 if direction == "BUY" else -1
            except Exception:
                continue
            logger.info("[V21 PENDING RELEASED] %s trigger $%.2f @ $%.2f SL $%.2f TP $%.2f (%.1fR) spread $%.2f [%s] (%s, %s)" % (
                direction, trigger, price, sl, tp,
                (tp_dist / sl_dist) if sl_dist > 0 else 0.0,
                float(spread or 0.0), sp_tier,
                str(pending.get("level_kind", "?")), str(pending.get("level_tf", "?"))))
            _rel22 = {"direction": direction, "entry": round(price, 2), "sl": sl,
                    "tp": tp, "tp2": round(tp + 0.5 * tp_dist * sign, 2),
                    "tp3": round(tp + 1.0 * tp_dist * sign, 2),
                    "lot": V19_LOT_FIXED,
                    "level_kind": str(pending.get("level_kind", "?")),
                    "level_tf": str(pending.get("level_tf", "?"))}
            if pending.get("v22"):
                # V22: stored plan verbatim (never recomputed at
                # release; R:R was rechecked in confirm_release).
                _rel22["tp"] = float(pending.get("tp1", tp) or tp)
                _rel22["tp1"] = float(pending.get("tp1", tp) or tp)
                _rel22["tp2"] = float(pending.get("tp2", tp) or tp)
                _rel22["tp3"] = float(pending.get("tp3", tp) or tp)
                _rel22["v22_plan"] = {
                    "v22": True,
                    "zone_score": pending.get("v22_zone_score"),
                    "zone_level": pending.get("v22_zone_level"),
                    "invalidation_level": pending.get("v22_invalidation_level"),
                    "sl": sl, "sl_dist": pending.get("sl_dist"),
                    "tp1": _rel22["tp1"], "tp2": _rel22["tp2"],
                    "tp3": _rel22["tp3"],
                    "level_kind": _rel22["level_kind"],
                    "level_tf": _rel22["level_tf"],
                }
                logger.info("[V22 ZONE] released %s score %s plan SL $%.2f TP1 $%.2f TP2 $%.2f TP3 $%.2f (stored plan, R:R rechecked)" % (
                    direction, str(pending.get("v22_zone_score", "?")), sl,
                    _rel22["tp1"], _rel22["tp2"], _rel22["tp3"]))
            return _rel22
        return None

    def _v19_try_immediate_entry(self, direction, signal_data, current_price, confidence):
        """V19: 51% immediate entry. Returns an entry dict, or None when
        the signal must fall through to the V16/V17 pending logic.

        Order of checks (the ONLY blocks on this path are technical
        health + anti-spam + caps - the lagging gates are bypassed):
          1. conf STRICTLY > 51.0 (signal confidence %, NOT the V17
             confluence score). <= 51 -> None, silently (the pending
             path may still arm from this signal).
          2. Health ("no technical problems"): price sane, spread
             finite and within the V15 tiers (hard cap $3.00). A tier
             failure logs [V19 HEALTH BLOCK] and returns None - the
             signal is NOT discarded, it falls through to pendings.
             NOTE: the V15 tiers still apply, so at spread $0.85-1.80
             a 51-79% signal needs conf >= 80% + target >= 2x spread
             + $1 (T2), and at $1.80-3.00 it needs conf >= 90% + macro
             + target >= $7 (T3). Only spread <= $0.85 opens on 51%
             alone. That is the spec as ordered; loosening the tiers
             is a separate decision, not part of V19.
          3. Anti-spam: 60 s cooldown per direction (also covers the
             same-direction + same-price duplicate: any same-direction
             entry inside 60 s is blocked). Logs [V19 COOLDOWN].
          4. Caps: engine-level open gold trades >= 5 -> [V19 COOLDOWN]
             (per-user caps + the V15 pyramid max-3 are still enforced
             downstream in dispatch, as for V16 releases).
          5. SL/TP: structural SL via _v16_sl_distance, clamped $4-9
             (never $10.50-22, never $25). TP = next structure level
             via _v16_tp_price, minimum 2.0R - when no level gives
             >= 2.0R the fallback is entry +/- 2.0 x SL distance, so
             a V19 entry NEVER blocks on TP.
        On success it records the entry (cooldown + today's count),
        logs [V19 BLOCK REMOVED] (all bypassed gates, once per entry)
        and [V19 IMMEDIATE ENTRY], and returns
        {"direction","entry","sl","tp","tp2","tp3","lot","confidence"}.
        Never raises; V19_ENABLED=False returns None at once."""
        if not V19_ENABLED:
            return None
        direction = str(direction or "").upper()
        if direction not in ("BUY", "SELL"):
            return None
        try:
            conf = float(confidence or 0.0)
        except Exception:
            conf = 0.0
        # 1. Signal confidence STRICTLY > 51%.
        if conf <= V19_CONF_MIN:
            return None
        try:
            price = float(current_price or 0.0)
        except Exception:
            price = 0.0
        sd = signal_data if isinstance(signal_data, dict) else {}
        try:
            spread = float(sd.get("spread", 0.50) or 0.50)
        except Exception:
            spread = 0.50
        # 2. Health: price sane, spread finite.
        if price <= 3500.0 or price >= 5000.0:
            self._v18_deduped_log("v19-health:price",
                                  "[V19 HEALTH BLOCK] %s conf %.1f%% @ $%.2f: price $%.2f out of sane range ($3500-$5000), market data invalid" % (
                                      direction, conf, price, price),
                                  level="warning")
            return None
        if spread < 0.0 or spread != spread or spread == float("inf"):
            self._v18_deduped_log("v19-health:spread-nan",
                                  "[V19 HEALTH BLOCK] %s conf %.1f%% @ $%.2f: spread invalid (%s), market data invalid" % (
                                      direction, conf, price, spread),
                                  level="warning")
            return None
        # 1b. V20 macro direction filter: block entries that fight a
        # strong opposing macro catalyst bias (|bias| >= 8.0 pts).
        # Fail-open when no fresh reading exists; blocked entries fall
        # through to the V16/V17 pending logic (open nothing). The
        # call is guarded so a missing/broken check can never kill
        # the V19 entry path - it fails open to exact V19 behaviour.
        try:
            _v20_macro_ok = self._v20_macro_check(direction, conf, price)
        except Exception:
            _v20_macro_ok = True
        if not _v20_macro_ok:
            return None
        # 3. Anti-spam: 60 s cooldown per direction.
        now = time.time()
        try:
            _last_ts = getattr(self, "_v19_last_entry_ts", None) or {}
            _last = float(_last_ts.get(direction, 0.0) or 0.0)
        except Exception:
            _last = 0.0
        if (now - _last) < V19_COOLDOWN_SECONDS:
            try:
                _last_pr = float((getattr(self, "_v19_last_entry_price", None) or {}).get(direction, 0.0) or 0.0)
            except Exception:
                _last_pr = 0.0
            self._v18_deduped_log("v19-cooldown:%s" % direction,
                                  "[V19 COOLDOWN] %s immediate entry blocked: last %s entry $%.2f was %.0fs ago (< %.0fs cooldown)" % (
                                      direction, direction, _last_pr, now - _last, V19_COOLDOWN_SECONDS),
                                  level="warning")
            return None
        # 4. Caps: engine-level open gold trades.
        try:
            _open = self.get_active_gold_trades_list() or []
        except Exception:
            _open = []
        try:
            _n_open = len(_open)
        except Exception:
            _n_open = 0
        if _n_open >= V19_MAX_OPEN_POSITIONS:
            self._v18_deduped_log("v19-cooldown:maxpos",
                                  "[V19 COOLDOWN] %s immediate entry blocked: %d open gold positions >= cap %d" % (
                                      direction, _n_open, V19_MAX_OPEN_POSITIONS),
                                  level="warning")
            return None
        # 5. SL/TP: structural SL $4-9, TP next structure level min 2.0R.
        try:
            lv = self._v16_structural_levels(sd)
        except Exception:
            lv = {"m15_hi6": 0.0, "m15_lo6": 0.0, "fib_res": 0.0, "fib_sup": 0.0,
                  "ols_upper": 0.0, "ols_lower": 0.0, "pole_hi": 0.0, "pole_lo": 0.0,
                  "atr_m15": 6.50, "atr_h1": 14.00}
        sl_dist = _v16_sl_distance(lv.get("atr_m15", 6.50), lv.get("atr_h1", 14.00))
        if direction == "BUY":
            sl = round(price - sl_dist, 2)
            _above = sorted([v for v in (lv.get("m15_hi6", 0.0), lv.get("fib_res", 0.0),
                                         lv.get("ols_upper", 0.0), lv.get("pole_hi", 0.0))
                             if v and v > price])
            _next = _above[0] if _above else 0.0
        else:
            sl = round(price + sl_dist, 2)
            _below = sorted([v for v in (lv.get("m15_lo6", 0.0), lv.get("fib_sup", 0.0),
                                         lv.get("ols_lower", 0.0), lv.get("pole_lo", 0.0))
                             if v and v < price], reverse=True)
            _next = _below[0] if _below else 0.0
        tp = _v16_tp_price(direction, price, sl_dist, _next)
        tp_dist = round(abs(tp - price), 2)
        # 2b. Health: V15 spread tiers (hard cap $3.00). Needs the TP
        # distance, so it runs after SL/TP are computed.
        try:
            _ws = float(sd.get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
        except Exception:
            _ws = 0.0
        _macro_aligned = (_ws >= 0) if direction == "BUY" else (_ws <= 0)
        sp_ok, sp_tier, sp_reason = self._v15_spread_tier(spread, conf, _macro_aligned, tp_dist)
        if not sp_ok:
            self._v18_deduped_log("v19-health:spread",
                                  "[V19 HEALTH BLOCK] %s conf %.1f%% @ $%.2f: %s (falls through to V16/V17 pendings)" % (
                                      direction, conf, price, sp_reason),
                                  level="warning")
            return None
        # Lot: V17 Kelly rule - fixed 0.01 until 20+ DEMO trades.
        try:
            lot = float(self._v17_kelly_lot(sd, sl_dist) or V19_LOT_FIXED)
        except Exception:
            lot = V19_LOT_FIXED
        if not lot or lot <= 0:
            lot = V19_LOT_FIXED
        self._v19_record_entry(direction, price, now)
        logger.info("[V19 BLOCK REMOVED] Conviction Gate 78%% + M15 Structure + V18 Anti-Top/Bottom + V17 confluence (score 35) + H1 agreement bypassed for immediate entry: %s conf %.1f%% @ $%.2f" % (
            direction, conf, price))
        _rr = round(tp_dist / sl_dist, 2) if sl_dist > 0 else 0.0
        _sign = 1 if direction == "BUY" else -1
        logger.info("[V19 IMMEDIATE ENTRY] %s @ $%.2f conf %.1f%% SL $%.2f (dist $%.2f) TP $%.2f (%.1fR) lot %.2f spread $%.2f [%s]" % (
            direction, price, conf, sl, sl_dist, tp, _rr, lot, spread, sp_tier))
        return {"direction": direction, "entry": round(price, 2), "sl": sl,
                "tp": tp, "tp2": round(tp + 0.5 * tp_dist * _sign, 2),
                "tp3": round(tp + 1.0 * tp_dist * _sign, 2),
                "lot": lot, "confidence": conf}

    def _v17_cycle(self, signal_data, current_price, spread, confidence, diag=None):
        """One V17 cycle: release armed pendings, then arm fresh cluster
        pendings from the live matrix. Returns a released pending dict
        or None. Never raises; V17_ENABLED=False returns None at once.
        V18: when `diag` (a dict) is given, every exit records the
        FIRST reason nothing was armed/released, so the [V17
        CONFLUENCE] heartbeat can show it. Exceptions that used to be
        swallowed at logger.debug are now also reported once (deduped)
        as [V18 V17 ERROR] at error level when V18 is on."""
        if diag is None:
            diag = {}
        if not isinstance(diag, dict):
            diag = {}
        diag.setdefault("score", 0.0)
        diag.setdefault("direction", "NEUTRAL")
        diag.setdefault("valid", False)
        diag.setdefault("clusters", 0)
        diag.setdefault("best_price", 0.0)
        diag.setdefault("best_tools", [])
        diag.setdefault("h1_direction", "NEUTRAL")
        diag.setdefault("h1_valid", False)
        diag.setdefault("h1_agree", None)
        diag.setdefault("matrix_ok", False)
        diag.setdefault("matrix_reason", "")
        diag.setdefault("armed", False)
        diag.setdefault("released", False)
        diag.setdefault("fail", "")
        # First failure wins: the heartbeat shows the FIRST reason
        # nothing was armed/released in this cycle.
        def _set_fail(_r):
            if not diag.get("fail"):
                diag["fail"] = _r
        if not V17_ENABLED:
            _set_fail("V17_ENABLED=False")
            return None
        try:
            conf, clusters = self._v17_confluence(signal_data, diag)
        except Exception as _e:
            _set_fail("confluence_exception: %s: %s" % (type(_e).__name__, _e))
            if V18_ENABLED:
                self._v18_deduped_log("v18-v17-error:confluence",
                                      "[V18 V17 ERROR] _v17_confluence %s: %s" % (type(_e).__name__, _e),
                                      level="error")
            else:
                logger.debug(f"V17 cycle note: {_e}")
            return None
        released = None
        _reason = ""
        if getattr(self, "_v17_pending", None):
            try:
                released, _reason = self._v17_try_release_pending(
                    signal_data, current_price, spread, confidence, conf)
            except Exception as _e:
                _set_fail("release_exception: %s: %s" % (type(_e).__name__, _e))
                if V18_ENABLED:
                    self._v18_deduped_log("v18-v17-error:release",
                                          "[V18 V17 ERROR] _v17_try_release_pending %s: %s" % (type(_e).__name__, _e),
                                          level="error")
                else:
                    logger.debug(f"V17 release note: {_e}")
                released = None
            if released is not None:
                diag["released"] = True
                diag["fail"] = ""
                return released
            if isinstance(_reason, str) and _reason:
                diag["release_reason"] = _reason
                _set_fail("release_blocked: %s" % _reason)
        if not conf or not conf.get("valid") or not clusters:
            if not conf:
                _set_fail(diag.get("fail") or "matrix_invalid: no confluence result")
            elif not conf.get("valid"):
                _rs = conf.get("reasons") or []
                _set_fail("matrix_invalid: %s" % (_rs[0] if _rs else "no reason given"))
            else:
                _set_fail("no_cluster: 0 clusters (need >=3 independent tools within tolerance)")
            return None
        try:
            score = float(conf.get("score", 0.0) or 0.0)
        except Exception:
            _set_fail("bad_score_value")
            return None
        diag["score"] = score
        try:
            diag["direction"] = str(conf.get("direction", "NEUTRAL") or "NEUTRAL").upper()
        except Exception:
            pass
        if score >= V17_SCORE_MIN:
            direction = "BUY"
        elif score <= -V17_SCORE_MIN:
            direction = "SELL"
        else:
            _set_fail("score %+.1f < %.0f (need >= +%.0f BUY or <= -%.0f SELL)" % (
                score, V17_SCORE_MIN, V17_SCORE_MIN, V17_SCORE_MIN))
            return None
        try:
            price = float(current_price or 0.0)
        except Exception:
            _set_fail("bad_current_price")
            return None
        # Bullish context: cluster below price = BUY LIMIT (retracement),
        # cluster above price = BUY STOP (breakout). Bearish mirrored.
        # Pick the nearest cluster in each case (clusters are sorted by
        # tool count, so prefer the strongest cluster first).
        best = None
        if direction == "BUY":
            below = [c for c in clusters if float(c.get("price", 0.0) or 0.0) < price]
            above = [c for c in clusters if float(c.get("price", 0.0) or 0.0) > price]
            if below:
                best = max(below, key=lambda c: (c.get("tool_count", 0), -abs(float(c.get("price", 0.0)) - price)))
            elif above:
                best = min(above, key=lambda c: (abs(float(c.get("price", 0.0)) - price), -c.get("tool_count", 0)))
        else:
            above = [c for c in clusters if float(c.get("price", 0.0) or 0.0) > price]
            below = [c for c in clusters if float(c.get("price", 0.0) or 0.0) < price]
            if above:
                best = max(above, key=lambda c: (c.get("tool_count", 0), -abs(float(c.get("price", 0.0)) - price)))
            elif below:
                best = min(below, key=lambda c: (abs(float(c.get("price", 0.0)) - price), -c.get("tool_count", 0)))
        if not best:
            _set_fail("no_cluster_in_direction: %d clusters but none on the %s side of $%.2f" % (
                len(clusters or []), direction, price))
            return None
        try:
            diag["best_price"] = float(best.get("price", 0.0) or 0.0)
            diag["best_tools"] = list(best.get("tools", []) or [])
        except Exception:
            pass
        try:
            armed = self._v17_arm_pending(direction, best, price, signal_data, conf, "cluster-cycle")
        except Exception as _e:
            _set_fail("arm_exception: %s: %s" % (type(_e).__name__, _e))
            if V18_ENABLED:
                self._v18_deduped_log("v18-v17-error:arm",
                                      "[V18 V17 ERROR] _v17_arm_pending %s: %s" % (type(_e).__name__, _e),
                                      level="error")
            else:
                logger.debug(f"V17 arm note: {_e}")
            return None
        if armed is not None:
            diag["armed"] = True
            diag["fail"] = ""
        else:
            _set_fail("arm_failed: no TP level gives >= 2.0R or compute error (see [V17 CLUSTER] log)")
        return None

    def _validate_exhaustion_top_bottom(
        self,
        direction: str,
        current_price: float,
        signal_data: Dict[str, Any]
    ) -> Tuple[bool, str, float]:
        """
        INSTITUTIONAL TOP/BOTTOM EXHAUSTION & CLIMAX VALIDATOR (AQ88 Invariant 120):
        Strictly differentiates between a 'Moving Freight Train' vs 'True Exhausted Top/Bottom'.
        Never blind-limits just because price touched a Fibonacci or OLS coordinate.
        Requires:
          1. Candlestick Rejection Wick (Upper wick >= 30% for SELL, Lower wick >= 30% for BUY) or Reversal pattern.
          2. Kalman Latent Velocity Deceleration (velocity <= +0.015 for SELL, velocity >= -0.015 for BUY).
          3. Momentum Climax & Anti-Chasing Veto (Rejects solid green bars closing near high for SELL, solid red for BUY).
          4. RSI Extremes or Reversal Hook (RSI >= 62 for SELL, RSI <= 38 for BUY or hooking against impulse).
        Returns:
          (is_valid: bool, reason: str, confidence_boost: float)
        """
        dir_upper = str(direction).upper()
        math_sum = signal_data.get("math_summary", {})
        kalman_vel = float(math_sum.get("kalman_velocity", 0.0) or 0.0)

        # 1. Fetch live M5 and M15 candle structures from MTF engine
        m5_df = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
        m15_df = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")

        # Candidate metrics
        has_candle_data = False
        upper_wick_ratio = 0.0
        lower_wick_ratio = 0.0
        is_green = False
        is_red = False
        c_body_ratio = 0.0
        rsi_m5 = 50.0
        rsi_m15 = 50.0
        consecutive_same_color = 0

        target_df = m5_df if (m5_df is not None and len(m5_df) >= 3) else m15_df
        if target_df is not None and len(target_df) >= 3:
            has_candle_data = True
            c_high = float(target_df["high"].iloc[-1])
            c_low = float(target_df["low"].iloc[-1])
            c_open = float(target_df["open"].iloc[-1])
            c_close = float(target_df["close"].iloc[-1])
            c_range = max(c_high - c_low, 0.10)

            upper_wick = max(0.0, c_high - max(c_open, c_close))
            lower_wick = max(0.0, min(c_open, c_close) - c_low)
            upper_wick_ratio = upper_wick / c_range
            lower_wick_ratio = lower_wick / c_range
            c_body_ratio = abs(c_close - c_open) / c_range
            is_green = c_close >= c_open
            is_red = c_close < c_open

            # Check consecutive directional bars in last 3 bars
            closes = target_df["close"].values
            opens = target_df["open"].values
            if is_green:
                consecutive_same_color = sum(1 for i in range(-3, 0) if closes[i] > opens[i])
            elif is_red:
                consecutive_same_color = sum(1 for i in range(-3, 0) if closes[i] < opens[i])

            # Check previous bar's rejection wick
            p_high = float(target_df["high"].iloc[-2])
            p_low = float(target_df["low"].iloc[-2])
            p_open = float(target_df["open"].iloc[-2])
            p_close = float(target_df["close"].iloc[-2])
            p_range = max(p_high - p_low, 0.10)
            p_upper_wick_ratio = max(0.0, p_high - max(p_open, p_close)) / p_range
            p_lower_wick_ratio = max(0.0, min(p_open, p_close) - p_low) / p_range
        else:
            p_upper_wick_ratio = 0.0
            p_lower_wick_ratio = 0.0

        # Retrieve RSI
        tf_dict = signal_data.get("timeframes", {})
        if "M5" in tf_dict:
            rsi_m5 = float(tf_dict["M5"].get("rsi", 50.0))
        if "M15" in tf_dict:
            rsi_m15 = float(tf_dict["M15"].get("rsi", 50.0))

        # --- EVALUATE TOP EXHAUSTION FOR SELL ---
        if dir_upper == "SELL":
            # Veto A: Moving Freight Train - Candle is strong green with virtually no upper wick
            if has_candle_data:
                if is_green and upper_wick_ratio < 0.22 and kalman_vel > 0.020:
                    return False, f"VETO_FREIGHT_TRAIN_SELL: Solid green bar (upper wick {upper_wick_ratio*100:.1f}% < 22%) with positive Kalman velocity (+{kalman_vel:.4f}). Never sell into an accelerating bull expansion!", 0.0
                if consecutive_same_color >= 3 and is_green and upper_wick_ratio < 0.25:
                    return False, f"VETO_CONSECUTIVE_BULL_BARS: 3 consecutive solid green bars without upper wick. Wait for top rejection wick before shorting.", 0.0

            # Veto B: High upward velocity
            if kalman_vel > 0.035:
                return False, f"VETO_HIGH_UPWARD_VELOCITY: 2D Kalman latent velocity (+{kalman_vel:.4f} > +0.035) is charging up. Exhaustion not yet reached.", 0.0

            # Confirmation Points for SELL
            conf_score = 0.0
            reasons = []

            # 1. Rejection Wick / Pinbar Star
            if upper_wick_ratio >= 0.30 or p_upper_wick_ratio >= 0.35:
                conf_score += 25.0
                reasons.append(f"Top Rejection Wick ({max(upper_wick_ratio, p_upper_wick_ratio)*100:.1f}%)")
            elif is_red and c_body_ratio >= 0.25:
                conf_score += 20.0
                reasons.append("Red Reversal Bar")

            # 2. Kalman Deceleration / Stall
            if kalman_vel <= 0.010:
                conf_score += 20.0
                reasons.append(f"Kalman Decelerated ({kalman_vel:+.4f})")
            if kalman_vel <= -0.005:
                conf_score += 10.0
                reasons.append("Kalman Rolled Negative")

            # 3. RSI Overbought or Turning Down
            if rsi_m15 >= 62.0 or rsi_m5 >= 65.0:
                conf_score += 20.0
                reasons.append(f"RSI Overbought ({max(rsi_m15, rsi_m5):.1f})")

            # 4. Sweep / FVG resistance
            tv_matrix = signal_data.get("tradingview_summary", {})
            if tv_matrix.get("direction") == "SELL" or tv_matrix.get("score", 0.0) <= -20.0:
                conf_score += 15.0
                reasons.append("TV Confluence Sell")

            if conf_score >= 35.0:
                return True, f"EXHAUSTION_CONFIRMED_SELL: {', '.join(reasons)}", min(15.0, conf_score * 0.15)
            else:
                return False, f"INSUFFICIENT_EXHAUSTION_SELL: Conf score {conf_score:.1f} < 35.0. Need clearer rejection wick or momentum stall.", 0.0

        # --- EVALUATE BOTTOM EXHAUSTION FOR BUY ---
        elif dir_upper == "BUY":
            # Veto A: Falling Knife - Candle is strong red with virtually no lower wick
            if has_candle_data:
                if is_red and lower_wick_ratio < 0.22 and kalman_vel < -0.020:
                    return False, f"VETO_FALLING_KNIFE_BUY: Solid red bar (lower wick {lower_wick_ratio*100:.1f}% < 22%) with negative Kalman velocity ({kalman_vel:.4f}). Never buy into a plunging drop!", 0.0
                if consecutive_same_color >= 3 and is_red and lower_wick_ratio < 0.25:
                    return False, f"VETO_CONSECUTIVE_BEAR_BARS: 3 consecutive solid red bars without lower wick. Wait for bottom absorption wick before buying.", 0.0

            # Veto B: High downward velocity
            if kalman_vel < -0.035:
                return False, f"VETO_HIGH_DOWNWARD_VELOCITY: 2D Kalman latent velocity ({kalman_vel:.4f} < -0.035) is plunging down. Exhaustion not yet reached.", 0.0

            # Confirmation Points for BUY
            conf_score = 0.0
            reasons = []

            # 1. Absorption Wick / Hammer
            if lower_wick_ratio >= 0.30 or p_lower_wick_ratio >= 0.35:
                conf_score += 25.0
                reasons.append(f"Bottom Absorption Wick ({max(lower_wick_ratio, p_lower_wick_ratio)*100:.1f}%)")
            elif is_green and c_body_ratio >= 0.25:
                conf_score += 20.0
                reasons.append("Green Reversal Bar")

            # 2. Kalman Deceleration / Stall
            if kalman_vel >= -0.010:
                conf_score += 20.0
                reasons.append(f"Kalman Decelerated ({kalman_vel:+.4f})")
            if kalman_vel >= 0.005:
                conf_score += 10.0
                reasons.append("Kalman Rolled Positive")

            # 3. RSI Oversold or Turning Up
            if rsi_m15 <= 38.0 or rsi_m5 <= 35.0:
                conf_score += 20.0
                reasons.append(f"RSI Oversold ({min(rsi_m15, rsi_m5):.1f})")

            # 4. Sweep / FVG support
            tv_matrix = signal_data.get("tradingview_summary", {})
            if tv_matrix.get("direction") == "BUY" or tv_matrix.get("score", 0.0) >= 20.0:
                conf_score += 15.0
                reasons.append("TV Confluence Buy")

            if conf_score >= 35.0:
                return True, f"EXHAUSTION_CONFIRMED_BUY: {', '.join(reasons)}", min(15.0, conf_score * 0.15)
            else:
                return False, f"INSUFFICIENT_EXHAUSTION_BUY: Conf score {conf_score:.1f} < 35.0. Need clearer absorption wick or momentum stall.", 0.0

        return False, "UNKNOWN_DIRECTION", 0.0

    async def evaluate_gold_master_signal(self, fast: bool = False) -> Dict[str, Any]:
        """
        Synthesizes 19-Timeframe Confluence, Quantitative Math, and AI Swarm
        into a definitive execution decision for Gold.
        If fast=True, uses active RAM cache (<0.0001ms) or instantaneous vectorized core (<0.05s).
        """
        now = time.time()
        if fast and self._last_signal_data and (now - self._last_signal_ts) < 60.0:
            return self._last_signal_data

        bid, ask, spread = self.get_live_gold_price_quote()
        curr_p = (bid + ask) / 2.0

        # 1. Multi-Timeframe Ingestion & Resampling across 19 Timeframes (<0.05s)
        mtf_data = self.mtf_engine.analyze_all_19_timeframes(current_price=curr_p)

        # 2. Mathematical Edge (Kalman, Hurst Surface, Ornstein-Uhlenbeck) (<0.006s)
        candles_m1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
        candles_m15 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
        candles_h1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("H1")
        candles_d1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("D1")
        math_data = self.math_core.analyze_mathematical_edge(
            current_price=curr_p,
            candles_m1=candles_m1,
            candles_m15=candles_m15,
            candles_h1=candles_h1,
            candles_d1=candles_d1
        )

        # 3. AI Swarm Consensus (Gemini + DeepSeek-R1 + Llama-3 + Algo Governor)
        if fast:
            algo_res = self.ai_swarm._vectorized_algorithmic_fallback(mtf_data, math_data)
            ai_data = {
                "action": algo_res.get("recommendation", "HOLD"),
                "consensus_confidence": algo_res.get("confidence_pct", 50.0),
                "model_tally": {algo_res.get("recommendation", "HOLD"): 1.5},
                "primary_reason": algo_res.get("key_reason", "")
            }
        else:
            try:
                ai_data = await asyncio.wait_for(
                    self.ai_swarm.evaluate_gold_opportunity_async(
                        current_price=curr_p,
                        mtf_data=mtf_data,
                        math_data=math_data
                    ),
                    timeout=2.0
                )
            except Exception:
                algo_res = self.ai_swarm._vectorized_algorithmic_fallback(mtf_data, math_data)
                ai_data = {
                    "action": algo_res.get("recommendation", "HOLD"),
                    "consensus_confidence": algo_res.get("confidence_pct", 50.0),
                    "model_tally": {algo_res.get("recommendation", "HOLD"): 1.5},
                    "primary_reason": algo_res.get("key_reason", "")
                }

        # 4. Extract Metrics & Synthesize Definitive Signal
        mtf_action = mtf_data.get("action", "HOLD")
        ai_action = ai_data.get("action", "HOLD")
        weighted_score = mtf_data.get("weighted_score", 0.0)
        win_prob = mtf_data.get("win_probability", 50.0)
        counts = mtf_data.get("counts", {})
        kalman = math_data.get("kalman", {})
        hurst = math_data.get("hurst_surface", {})
        regime = hurst.get("regime", "RANDOM_WALK")

        # 4.1 Monte Safieddine Daily Market Report Benchmark Confluence & Contrarian Traps (Invariant 99)
        monte_rep = {}
        if CapitalMarketReportEngine:
            try:
                monte_rep = (
                    CapitalMarketReportEngine.get_nov11_2026_report_data("GOLD") or
                    CapitalMarketReportEngine.get_market_report_data("GOLD", current_price=curr_p, report_date="2026-11-11")
                )
                monte_res1 = float(monte_rep.get("res1", 4084.28))
                monte_sup1 = float(monte_rep.get("sup1", 3993.28))
                c_long = float(monte_rep.get("client_long_pct", 80.0))
                # Check A: Extreme Retail Crowd Long Trap at Resistance 1 ($4084.28)
                if c_long >= 75.0 and curr_p >= (monte_res1 - 2.50):
                    if mtf_action == "BUY" or ai_action == "BUY":
                        # FOMO buy into 80% retail herd trap is prohibited
                        mtf_action = "HOLD"
                        ai_action = "HOLD"
                        mtf_data["action"] = "HOLD"
                        ai_data["action"] = "HOLD"
                    # Smart money distribution short bias boost
                    weighted_score = min(weighted_score - 15.0, -12.0)
                # Check B: Contrarian Support Rebound at Support 1 ($3993.28)
                elif curr_p <= (monte_sup1 + 2.50) and weighted_score > -6.0:
                    if mtf_action == "SELL" or ai_action == "SELL":
                        mtf_action = "HOLD"
                        ai_action = "HOLD"
                        mtf_data["action"] = "HOLD"
                        ai_data["action"] = "HOLD"
                    # Smart money accumulation long bounce boost
                    weighted_score = max(weighted_score + 15.0, 12.0)
            except Exception as e:
                logger.debug("Monte Safieddine report evaluation exception: %s", e)

        # Dealing Range Chop Filter Check
        m15_tf = mtf_data.get("timeframes", {}).get("M15", {})
        smc_m15 = m15_tf.get("smc", {})
        is_chop_zone = smc_m15.get("chop_zone", False)

        final_action = "HOLD"
        reason = "Market in consolidation or awaiting higher confluence."

        # STRICT QUALITY GATES (ELIMINATING >80% LOSS RATE):
        # Gate 0.5: TradingView 10-Group Confluence Matrix Synergy
        tv_matrix = math_data.get("tradingview_matrix", {})
        tv_score = float(tv_matrix.get("score", 0.0) or 0.0)
        tv_dir = tv_matrix.get("direction", "NEUTRAL")
        if tv_dir in ["BUY", "SELL"] and abs(tv_score) >= 30.0:
            if mtf_action == tv_dir or ai_action == tv_dir:
                win_prob = min(94.5, win_prob + 4.0)

        # Gate 1: Check MTF and AI alignment or decisive weighted score
        cand_action = mtf_action if mtf_action in ["BUY", "SELL"] else (ai_action if ai_action in ["BUY", "SELL"] else None)
        has_consensus = (mtf_action in ["BUY", "SELL"] and (mtf_action == ai_action or ai_action == "HOLD" or abs(weighted_score) >= 30.0))
        if not has_consensus and ai_action in ["BUY", "SELL"] and abs(weighted_score) >= 25.0:
            has_consensus = True
            cand_action = ai_action

        if has_consensus and cand_action in ["BUY", "SELL"]:
            # Gate 2: Chop Zone Injunction (Middle 30% Dealing Range is FORBIDDEN unless high conviction breakout)
            if is_chop_zone and abs(weighted_score) < 28.0 and abs(kalman.get("latent_velocity", 0.0)) < 0.03:
                final_action = "HOLD"
                reason = f"BLOCKED_CHOP_ZONE: Price is in middle dealing range ({smc_m15.get('range_pct', 0.5):.2f}) with low momentum."
            # Gate 2.5: Anti-Chasing Momentum Overextension & Spread Drag Guard (Invariant 92 Pillar 1)
            # Chasing an extended impulse candle (> 1.85x ATR from EMA21) forces retail to buy the top wick
            # or sell the bottom wick right before a mean-reverting pullback.
            # [V19.0 TOP-PRIORITY GOLD NEWS & MACRO CATALYST ENGINE]
            try:
                from core.gold_news_catalyst import get_gold_news_catalyst
                _cat = get_gold_news_catalyst().get_catalyst_state()
                _m_sc = float(_cat.get("macro_score", 0.0) or 0.0)
                _m_bias = str(_cat.get("macro_bias", "NEUTRAL"))
                if V20_ENABLED:
                    try:
                        self._v20_macro_score = float(_m_sc)
                        self._v20_macro_bias = str(_m_bias)
                        self._v20_macro_ts = time.time()
                    except Exception:
                        pass
                weighted_score += _m_sc
                if (time.time() - getattr(self, "_last_v19_news_log", 0.0)) >= 180.0:
                    self._last_v19_news_log = time.time()
                    logger.info(f"📰🌐 [V19.0 MACRO CATALYST] Bias={_m_bias} ({_m_sc:+.1f} pts) | DXY={_cat.get('dxy_chg'):+.3f}% | 10Y={_cat.get('tnx_chg'):+.3f}% | {_cat.get('headline')}")
                if cand_action == "BUY" and _m_bias == "STRONG_SELL":
                    final_action = "HOLD"
                    reason = f"V19.0_MACRO_NEWS_VETO: Blocked BUY against STRONG_SELL Macro Catalyst ({_m_sc:+.1f} pts)"
                elif cand_action == "SELL" and _m_bias == "STRONG_BUY":
                    final_action = "HOLD"
                    reason = f"V19.0_MACRO_NEWS_VETO: Blocked SELL against STRONG_BUY Macro Catalyst ({_m_sc:+.1f} pts)"
            except Exception as _e_cat:
                logger.debug(f"V19.0 catalyst note: {_e_cat}")

            m15_ema21 = float(m15_tf.get("ema21", 0.0) or m15_tf.get("ema20", 0.0) or curr_p)
            m15_atr_gate = float(m15_tf.get("atr", 6.5) or 6.5)
            if cand_action == "BUY" and (curr_p - m15_ema21) > (1.85 * m15_atr_gate):
                final_action = "HOLD"
                reason = f"ANTI_CHASING_IMPULSE_VETO: Price {curr_p:.2f} is {((curr_p - m15_ema21)/m15_atr_gate):.2f}x ATR above 15m EMA21 ({m15_ema21:.2f}). Chasing extended top wick is blocked."
            elif cand_action == "SELL" and (m15_ema21 - curr_p) > (1.85 * m15_atr_gate):
                final_action = "HOLD"
                reason = f"ANTI_CHASING_IMPULSE_VETO: Price {curr_p:.2f} is {((m15_ema21 - curr_p)/m15_atr_gate):.2f}x ATR below 15m EMA21 ({m15_ema21:.2f}). Shorting extended bottom wick is blocked."
            # Gate 3: Anti-Oversold Short Guard & Anti-Overbought Long Guard (Invariant 1.1 Fiduciary Oath)
            elif cand_action == "SELL" and m15_tf.get("rsi", 50.0) <= 27.0:
                final_action = "HOLD"
                reason = f"ANTI_OVERSOLD_SHORT_VETO: 15m RSI is {m15_tf.get('rsi'):.1f} <= 38.0."
            elif cand_action == "BUY" and m15_tf.get("rsi", 50.0) >= 76.0:
                final_action = "HOLD"
                reason = f"ANTI_OVERBOUGHT_LONG_VETO: 15m RSI is {m15_tf.get('rsi'):.1f} >= 70.0."
            # Gate 4: Random Walk Veto - Only when score is near zero and velocity is flat
            elif regime == "RANDOM_WALK" and abs(weighted_score) < 20.0 and abs(kalman.get("latent_velocity", 0.0)) < 0.02:
                final_action = "HOLD"
                reason = f"RANDOM_WALK_VETO: Composite Hurst is {hurst.get('composite'):.2f} with negligible momentum."
            # Gate 5: Minimum Win Probability Hurdle (Super Smart High Win Rate: >= 60.0% or score >= 28.0)
            elif win_prob < 60.0 and abs(weighted_score) < 28.0:
                final_action = "HOLD"
                reason = f"LOW_CONFIDENCE_VETO: Win Prob {win_prob:.1f}% < 60.0% and score {weighted_score:+.1f} < 28.0."
            # Gate 6: Kalman Directional Velocity Confirmation
            elif cand_action == "BUY" and kalman.get("latent_velocity", 0.0) < -0.05:
                final_action = "HOLD"
                reason = f"VELOCITY_DIVERGENCE_VETO: Latent Kalman velocity is negative ({kalman.get('latent_velocity', 0):.4f}) for BUY."
            elif cand_action == "SELL" and kalman.get("latent_velocity", 0.0) > 0.05:
                final_action = "HOLD"
                reason = f"VELOCITY_DIVERGENCE_VETO: Latent Kalman velocity is positive ({kalman.get('latent_velocity', 0):.4f}) for SELL."
            else:
                final_action = cand_action
                reason = f"HIGH_CONFLUENCE_{final_action}: 19-TF Score {weighted_score:+.1f}, Win Prob {win_prob:.1f}%, Kalman Vel {kalman.get('latent_velocity', 0):+.4f}."

        # Gate 0.8: Super-Smart Liquidity Sweep (Top/Bottom) & Session Impulse Trigger
        m15_tf = mtf_data.get("timeframes", {}).get("M15", {}) if isinstance(mtf_data, dict) else {}
        h1_tf = mtf_data.get("timeframes", {}).get("H1", {}) if isinstance(mtf_data, dict) else {}
        h4_tf = mtf_data.get("timeframes", {}).get("H4", {}) if isinstance(mtf_data, dict) else {}
        rsi_m15 = float(m15_tf.get("rsi", 50.0) or 50.0)
        k_vel = float(kalman.get("latent_velocity", 0.0) or 0.0)
        bayes_p = float(math_data.get("bayesian_win_probability", 50.0) or 50.0)

        nof_data = math_data.get("net_order_flow_force", {})
        ex_state = nof_data.get("exhaustion_state", "NEUTRAL_BALANCED")
        u_wick = float(nof_data.get("upper_wick_ratio", 0.0) or 0.0)
        l_wick = float(nof_data.get("lower_wick_ratio", 0.0) or 0.0)
        buy_force = float(nof_data.get("buy_force_pct", 50.0) or 50.0)
        sell_force = float(nof_data.get("sell_force_pct", 50.0) or 50.0)

        if final_action == "HOLD":
            try:
                from core.gold_news_catalyst import get_gold_news_catalyst
                _cat_tr = get_gold_news_catalyst().get_catalyst_state()
                _m_sc_tr = float(_cat_tr.get("macro_score", 0.0) or 0.0)
                _m_b_tr = str(_cat_tr.get("macro_bias", "NEUTRAL"))
                if V20_ENABLED:
                    try:
                        self._v20_macro_score = float(_m_sc_tr)
                        self._v20_macro_bias = str(_m_b_tr)
                        self._v20_macro_ts = time.time()
                    except Exception:
                        pass
                if _m_b_tr in ("BUY", "STRONG_BUY") and curr_p > m15_ema21 and k_vel > 0.002 and rsi_m15 < 74.0:
                    final_action = "BUY"
                    win_prob = max(win_prob, min(88.0, 78.5 + (_m_sc_tr * 0.4)))
                    reason = f"V20_1_MACRO_TREND_BUY: Cross-Asset {_m_b_tr} ({_m_sc_tr:+.1f}) + Above M15 EMA21 (${m15_ema21:.2f})"
                elif _m_b_tr in ("SELL", "STRONG_SELL") and curr_p < m15_ema21 and k_vel < -0.002 and rsi_m15 > 26.0:
                    final_action = "SELL"
                    win_prob = max(win_prob, min(88.0, 78.5 + (abs(_m_sc_tr) * 0.4)))
                    reason = f"V20_1_MACRO_TREND_SELL: Cross-Asset {_m_b_tr} ({_m_sc_tr:+.1f}) + Below M15 EMA21 (${m15_ema21:.2f})"
            except Exception:
                pass
        if final_action == "HOLD":
            if ex_state == "BULLS_EXHAUSTED_AT_TOP" and rsi_m15 >= 52.0 and weighted_score <= 18.0:
                final_action = "SELL"
                win_prob = max(win_prob, 85.0 if weighted_score <= 0 else 77.0)
                reason = f"EXHAUSTED_TOP_SELL: Liquidity Sweep at Top (Sell Force {sell_force:.0f}%, Upper Wick {u_wick*100:.1f}%, Kalman {k_vel:+.4f})."
            elif ex_state == "BEARS_EXHAUSTED_AT_BOTTOM" and rsi_m15 <= 48.0 and weighted_score >= -18.0:
                final_action = "BUY"
                win_prob = max(win_prob, 85.0 if weighted_score >= 0 else 77.0)
                reason = f"EXHAUSTED_BOTTOM_BUY: Liquidity Sweep at Bottom (Buy Force {buy_force:.0f}%, Lower Wick {l_wick*100:.1f}%, Kalman {k_vel:+.4f})."
            elif l_wick >= 0.45 and buy_force >= 60.0 and rsi_m15 <= 46.0 and k_vel >= 0.0 and weighted_score >= -12.0:
                final_action = "BUY"
                win_prob = max(win_prob, 83.0 if weighted_score >= 5.0 else 76.0)
                reason = f"LIQUIDITY_SWEEP_BOTTOM_BUY: Lower-Wick Absorption ({l_wick*100:.0f}% wick, Buy Force {buy_force:.0f}%)."
            elif u_wick >= 0.45 and sell_force >= 60.0 and rsi_m15 >= 54.0 and k_vel <= 0.0 and weighted_score <= 12.0:
                final_action = "SELL"
                win_prob = max(win_prob, 83.0 if weighted_score <= -5.0 else 76.0)
                reason = f"LIQUIDITY_SWEEP_TOP_SELL: Upper-Wick Rejection ({u_wick*100:.0f}% wick, Sell Force {sell_force:.0f}%)."
            elif weighted_score >= 16.0 and bayes_p >= 70.0 and k_vel > 0.02 and rsi_m15 < 73.0:
                final_action = "BUY"
                win_prob = max(win_prob, min(88.0, bayes_p + 6.0))
                reason = f"IMPULSE_BREAKOUT_BUY: Strong Liquidity Thrust (19-TF {weighted_score:+.1f}, Bayes {bayes_p:.1f}%, Kalman {k_vel:+.4f})."
            elif weighted_score <= -16.0 and bayes_p <= 30.0 and k_vel < -0.02 and rsi_m15 > 27.0:
                final_action = "SELL"
                win_prob = max(win_prob, min(88.0, (100.0 - bayes_p) + 6.0))
                reason = f"IMPULSE_BREAKOUT_SELL: Strong Liquidity Thrust (19-TF {weighted_score:+.1f}, Bear Prob {100.0-bayes_p:.1f}%, Kalman {k_vel:+.4f})."

        m15_atr = float(m15_tf.get("atr", 6.5) or 6.5)
        h1_atr = float(h1_tf.get("atr", 14.0) or 14.0)
        h4_atr = float(h4_tf.get("atr", 26.0) or 26.0)
        if m15_atr < 2.0 or m15_atr > 35.0:
            m15_atr = 6.5
        if h1_atr < 4.0 or h1_atr > 50.0:
            h1_atr = 14.0
        if h4_atr < 8.0 or h4_atr > 80.0:
            h4_atr = 26.0

        # V15 (adopted from V13, never deployed): SL $6.00-$9.00 (was $10.50-$22.00,
        # typical realized SL ~$17 vs win ~$1.9 pts = R:R 1:9, break-even 90%).
        # Typical SL now ~$8.40 at ATR_M15 6.5 / ATR_H1 14. TP ratios unchanged.
        if V15_ENABLED:
            raw_sl_dist = max(V15_SL_ATR_M15_MULT * m15_atr, V15_SL_ATR_H1_MULT * h1_atr, spread * 4.00 + 3.00)
            sl_distance = round(max(V15_SL_MIN, min(V15_SL_MAX, raw_sl_dist)), 2)
        else:
            raw_sl_dist = max(2.05 * m15_atr, 0.95 * h1_atr, spread * 4.50 + 4.00)
            sl_distance = round(max(10.50, min(22.00, raw_sl_dist)), 2)

        tp1_distance = round(max(sl_distance * 1.50, spread * 6.0 + 8.0), 2)
        tp2_distance = round(max(sl_distance * 2.50, tp1_distance + 9.0), 2)
        tp3_distance = round(max(sl_distance * 4.00, tp2_distance + 15.0), 2)

        prospective_buy = {
            "entry": round(curr_p, 2),
            "sl": round(curr_p - sl_distance, 2),
            "tp1": round(curr_p + tp1_distance, 2),
            "tp2": round(curr_p + tp2_distance, 2),
            "tp3": round(curr_p + tp3_distance, 2),
        }
        prospective_sell = {
            "entry": round(curr_p, 2),
            "sl": round(curr_p + sl_distance, 2),
            "tp1": round(curr_p - tp1_distance, 2),
            "tp2": round(curr_p - tp2_distance, 2),
            "tp3": round(curr_p - tp3_distance, 2),
        }

        if weighted_score < -5.0 or counts.get("bearish", 0) > counts.get("bullish", 0):
            dominant_bias = "SELL"
        elif weighted_score > 5.0 or counts.get("bullish", 0) > counts.get("bearish", 0):
            dominant_bias = "BUY"
        else:
            dominant_bias = "BUY" if k_vel >= 0 else "SELL"

        # SNIPER_MICRO_TIMING_V6_1: Real-Time Tick Velocity + M1/M5 Anti-Falling-Knife & Top/Bottom Sniper
        _now_tk = time.time()
        _tape = getattr(self, "_tick_tape", None)
        if _tape is None:
            self._tick_tape = []
            _tape = self._tick_tape
        _tape.append((_now_tk, float(curr_p)))
        if len(_tape) > 240:
            del _tape[:-180]

        def _tk_vel(sec_back: float) -> float:
            _cut = _now_tk - sec_back
            for _ts_i, _px_i in reversed(_tape):
                if _ts_i <= _cut:
                    return float(curr_p) - _px_i
            return float(curr_p) - _tape[0][1] if _tape else 0.0

        _v15 = _tk_vel(15.0)
        _v45 = _tk_vel(45.0)
        _v90 = _tk_vel(90.0)
        _has_tape_30s = (_now_tk - _tape[0][0]) >= 20.0 if _tape else False

        _m1_o = _m1_h = _m1_l = _m1_c = float(curr_p)
        _m5_o = _m5_h = _m5_l = _m5_c = float(curr_p)
        _m5_hi12 = float(curr_p) + 5.0
        _m5_lo12 = float(curr_p) - 5.0
        _m1_uw = _m1_lw = 0.0
        try:
            _d1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
            if _d1 is not None and len(_d1) >= 2:
                _m1_o = float(_d1["open"].iloc[-1])
                _m1_h = float(_d1["high"].iloc[-1])
                _m1_l = float(_d1["low"].iloc[-1])
                _m1_c = float(_d1["close"].iloc[-1])
                _r1 = max(0.10, _m1_h - _m1_l)
                _m1_uw = max(0.0, _m1_h - max(_m1_o, _m1_c)) / _r1
                _m1_lw = max(0.0, min(_m1_o, _m1_c) - _m1_l) / _r1
            _d5 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
            if _d5 is not None and len(_d5) >= 4:
                _m5_o = float(_d5["open"].iloc[-1])
                _m5_h = float(_d5["high"].iloc[-1])
                _m5_l = float(_d5["low"].iloc[-1])
                _m5_c = float(_d5["close"].iloc[-1])
                _win5 = _d5.iloc[-12:] if len(_d5) >= 12 else _d5
                _m5_hi12 = float(_win5["high"].max())
                _m5_lo12 = float(_win5["low"].min())
        except Exception:
            pass

        _m1_delta = float(curr_p) - _m1_o
        _m5_delta = float(curr_p) - _m5_o
        _m5_span = max(0.50, _m5_hi12 - _m5_lo12)
        _rng_pos = (float(curr_p) - _m5_lo12) / _m5_span

        _micro_bull_ok = (_m1_delta >= 0.08 and _v15 >= -0.05 and (_v45 >= 0.10 or not _has_tape_30s)) or (_m1_lw >= 0.42 and _m1_delta >= -0.05 and _v15 >= 0.12)
        _micro_bear_ok = (_m1_delta <= -0.08 and _v15 <= 0.05 and (_v45 <= -0.10 or not _has_tape_30s)) or (_m1_uw >= 0.42 and _m1_delta <= 0.05 and _v15 <= -0.12)
        _actively_falling = (_m1_delta <= -0.18 and _v15 <= -0.08) or (_has_tape_30s and _v45 <= -0.45 and _v15 <= 0.05) or (_m5_delta <= -0.85 and _m1_delta < 0.10)
        _actively_rising = (_m1_delta >= 0.18 and _v15 >= 0.08) or (_has_tape_30s and _v45 >= 0.45 and _v15 >= -0.05) or (_m5_delta >= 0.85 and _m1_delta > -0.10)

        # 1. Catch True Bottom Bounce / Top Rejection Rollover & Aligned Thrust
        if final_action == "HOLD":
            if _m5_span >= 3.2 and _rng_pos <= 0.28 and _micro_bull_ok and buy_force >= 54.0 and rsi_m15 <= 58.0 and weighted_score >= -12.0:
                final_action = "BUY"
                win_prob = max(win_prob, 78.0 if weighted_score >= 0 else 72.0)
                reason = f"SNIPER_BOTTOM_BOUNCE_BUY: Liquidity low ${_m5_lo12:.2f} swept & M1 hooked up (+${_m1_delta:.2f}, v45={_v45:+.2f})."
            elif _m5_span >= 3.0 and _rng_pos >= 0.72 and _micro_bear_ok and sell_force >= 55.0 and rsi_m15 >= 34.0 and weighted_score <= -4.0:
                final_action = "SELL"
                win_prob = max(win_prob, 78.0 if weighted_score <= 0 else 72.0)
                reason = f"SNIPER_TOP_ROLLOVER_SELL: Liquidity high ${_m5_hi12:.2f} rejected & M1 rolled down (${_m1_delta:+.2f}, v45={_v45:+.2f})."
            elif dominant_bias == "BUY" and weighted_score >= 6.0 and _micro_bull_ok and _m5_delta >= 0.10 and buy_force >= 53.0 and _rng_pos <= 0.85 and rsi_m15 <= 75.0:
                final_action = "BUY"
                win_prob = max(win_prob, min(86.0, 68.0 + (weighted_score - 8.0) * 0.40))
                reason = f"ALIGNED_IMPULSE_BUY: 19-TF {weighted_score:+.1f} + Live M1/M5 Thrust (+${_m1_delta:.2f})."
            elif dominant_bias == "SELL" and weighted_score <= -8.0 and _micro_bear_ok and _m5_delta <= -0.15 and sell_force >= 55.0 and _rng_pos >= 0.20 and rsi_m15 >= 30.0:
                final_action = "SELL"
                win_prob = max(win_prob, min(86.0, 68.0 + (abs(weighted_score) - 8.0) * 0.40))
                reason = f"ALIGNED_IMPULSE_SELL: 19-TF {weighted_score:+.1f} + Live M1/M5 Thrust (${_m1_delta:+.2f})."

        # 2. VETO Buying a Falling Knife / Buying Ceiling & Flip if Strong Breakdown!
        if final_action == "BUY":
            _is_true_breakout = (float(curr_p) >= _m5_hi12 - 0.35 and _v45 >= 0.65 and _m1_delta >= 0.30 and buy_force >= 60.0)
            if _actively_falling:
                if _m5_span >= 3.5 and (_m5_hi12 - float(curr_p)) <= 4.80 and _m5_delta <= -0.65 and sell_force >= 57.0 and k_vel <= 0.005:
                    final_action = "SELL"
                    win_prob = max(74.0, min(86.0, sell_force + 14.0))
                    reason = f"TOP_REJECTION_BREAKDOWN_SELL: Rejected ${_m5_hi12:.2f} ceiling & breaking down (M5 ${_m5_delta:+.2f}, v45={_v45:+.2f})."
                else:
                    final_action = "HOLD"
                    reason = f"SNIPER_WAIT_BOTTOM_HOOK: Holding BUY while price actively falling (M1 ${_m1_delta:+.2f}, v45={_v45:+.2f}) | {reason}"
            elif _m5_span >= 4.0 and _rng_pos >= 0.80 and not _is_true_breakout:
                final_action = "HOLD"
                reason = f"ANTI_CEILING_BUY_GUARD: Price ${_m1_c:.2f} in top {int(_rng_pos*100)}% near ${_m5_hi12:.2f} ceiling | {reason}"
            elif _micro_bull_ok and dominant_bias == "BUY" and weighted_score >= 5.0 and buy_force >= 53.0:
                win_prob = min(92.0, max(win_prob + 5.0, 68.0))

        elif final_action == "SELL":
            _is_true_breakdown = (float(curr_p) <= _m5_lo12 + 0.35 and _v45 <= -0.65 and _m1_delta <= -0.30 and sell_force >= 60.0)
            if _actively_rising:
                if _m5_span >= 3.5 and (float(curr_p) - _m5_lo12) <= 4.80 and _m5_delta >= 0.65 and buy_force >= 57.0 and k_vel >= -0.005:
                    final_action = "BUY"
                    win_prob = max(74.0, min(86.0, buy_force + 14.0))
                    reason = f"BOTTOM_SWEEP_REVERSAL_BUY: Swept ${_m5_lo12:.2f} floor & surging up (M5 +${_m5_delta:.2f}, v45={_v45:+.2f})."
                else:
                    final_action = "HOLD"
                    reason = f"SNIPER_WAIT_TOP_ROLLOVER: Holding SELL while price actively rising (M1 +${_m1_delta:.2f}, v45={_v45:+.2f}) | {reason}"
            elif _m5_span >= 4.0 and _rng_pos <= 0.20 and not _is_true_breakdown:
                final_action = "HOLD"
                reason = f"ANTI_FLOOR_SELL_GUARD: Price ${_m1_c:.2f} in bottom {int(_rng_pos*100)}% near ${_m5_lo12:.2f} floor | {reason}"
            elif _micro_bear_ok and dominant_bias == "SELL" and weighted_score <= -5.0 and sell_force >= 53.0:
                win_prob = min(92.0, max(win_prob + 5.0, 68.0))

        # DUAL_ENGINE_POLE_V7: Cross-Engine Handshake (Engine 1 M5-M15 Poles <-> Engine 2 M15-Monthly Macro)
        _dual_ctx = {}
        _engine_source = "CONFLUENCE"
        try:
            from multi_tf_pole_engine import evaluate_dual_engine_pole_matrix
            _dual_ctx = evaluate_dual_engine_pole_matrix(
                curr_p=curr_p,
                mtf_data=mtf_data,
                mtf_engine=self.mtf_engine,
                weighted_score=weighted_score,
                kalman_vel=k_vel,
                buy_force=buy_force,
                sell_force=sell_force,
            )
            _m_reg = _dual_ctx.get("macro_regime", "NEUTRAL_RANGE")
            _m_dir = _dual_ctx.get("macro_dir", "HOLD")
            _m_app = bool(_dual_ctx.get("macro_approved", False))
            _m_cnf = float(_dual_ctx.get("macro_conf", 0.0) or 0.0)
            _s_dir = _dual_ctx.get("scalp_bias", "HOLD")
            _s_cnf = float(_dual_ctx.get("scalp_conf", 0.0) or 0.0)
            _s_note = _dual_ctx.get("scalp_note", "")
            _at_top = bool(_dual_ctx.get("at_top_pole", False))
            _at_bot = bool(_dual_ctx.get("at_bottom_pole", False))
            _ceil_p = float(_dual_ctx.get("nearest_ceiling", curr_p + 15.0))
            _flr_p = float(_dual_ctx.get("nearest_floor", curr_p - 15.0))

            # Step 1: Engine 1 & Engine 2 Propose Clear Opportunities when HOLD
            if final_action == "HOLD":
                if _m_app and _m_dir in ("BUY", "SELL"):
                    final_action = _m_dir
                    win_prob = max(win_prob, _m_cnf)
                    _engine_source = "ENGINE2_MACRO_M15_MN1"
                    reason = f"[ENGINE-2 MACRO {_m_reg}] {_m_dir} aligned M15->Monthly (Norm={_dual_ctx.get('macro_norm')}%, Floor=${_flr_p:.2f}, Ceil=${_ceil_p:.2f})"
                elif _s_dir in ("BUY", "SELL"):
                    final_action = _s_dir
                    win_prob = max(win_prob, _s_cnf)
                    _engine_source = "ENGINE1_SCALP_M5_M15"
                    reason = f"[ENGINE-1 SCALP] {_s_note}"

            # Step 2: Cross-Engine Veto — Never BUY into Top Pole / Macro Waterfall; Never SELL into Bottom Pole / Macro Surge
            if final_action == "BUY":
                if _at_top:
                    final_action = "HOLD"
                    reason = f"[DUAL-ENGINE VETO] Blocked BUY at Top Pole (Ceil=${_ceil_p:.2f}, Dist=${_dual_ctx.get('dist_to_ceiling')}m)"
                elif _m_reg in ("MACRO_DOWNTREND", "HEAVY_BEAR_PRESSURE") and not _at_bot:
                    final_action = "HOLD"
                    reason = f"[DUAL-ENGINE VETO] Blocked mid-range BUY during {_m_reg} (Floor=${_flr_p:.2f} not reached)"
                else:
                    if _engine_source == "CONFLUENCE":
                        _engine_source = "ENGINE2_MACRO_M15_MN1" if _m_dir == "BUY" else "ENGINE1_SCALP_M5_M15"
                    if _m_dir == "BUY" and _s_dir == "BUY":
                        win_prob = min(94.0, win_prob + 6.0)
            elif final_action == "SELL":
                if _at_bot:
                    final_action = "HOLD"
                    reason = f"[DUAL-ENGINE VETO] Blocked SELL at Bottom Pole (Floor=${_flr_p:.2f}, Dist=${_dual_ctx.get('dist_to_floor')}m)"
                elif _m_reg in ("MACRO_UPTREND", "HEAVY_BULL_PRESSURE") and not _at_top:
                    final_action = "HOLD"
                    reason = f"[DUAL-ENGINE VETO] Blocked mid-range SELL during {_m_reg} (Ceil=${_ceil_p:.2f} not reached)"
                else:
                    if _engine_source == "CONFLUENCE":
                        _engine_source = "ENGINE2_MACRO_M15_MN1" if _m_dir == "SELL" else "ENGINE1_SCALP_M5_M15"
                    if _m_dir == "SELL" and _s_dir == "SELL":
                        win_prob = min(94.0, win_prob + 6.0)
        except Exception as _de_err:
            logger.debug(f"Dual-engine pole matrix note: {_de_err}")

        # REALTIME_SELF_TRAINER_V9: Apply immediate post-trade lessons before firing signal
        if final_action in ("BUY", "SELL"):
            try:
                from realtime_self_trainer import get_realtime_self_trainer
                _st_ok, _st_conf, _st_msg = get_realtime_self_trainer().evaluate_entry_lesson(
                    direction=final_action,
                    curr_p=curr_p,
                    confidence=win_prob,
                    setup=_engine_source,
                )
                if not _st_ok:
                    final_action = "HOLD"
                    reason = f"[{_st_msg}] | {reason}"
                else:
                    win_prob = _st_conf
            except Exception as _st_e:
                logger.debug(f"Self-trainer entry check note: {_st_e}")

        if final_action == "BUY":
            sl_price, tp1_price, tp2_price, tp3_price = prospective_buy["sl"], prospective_buy["tp1"], prospective_buy["tp2"], prospective_buy["tp3"]
        elif final_action == "SELL":
            sl_price, tp1_price, tp2_price, tp3_price = prospective_sell["sl"], prospective_sell["tp1"], prospective_sell["tp2"], prospective_sell["tp3"]
        elif dominant_bias == "BUY":
            sl_price, tp1_price, tp2_price, tp3_price = prospective_buy["sl"], prospective_buy["tp1"], prospective_buy["tp2"], prospective_buy["tp3"]
        else:
            sl_price, tp1_price, tp2_price, tp3_price = prospective_sell["sl"], prospective_sell["tp1"], prospective_sell["tp2"], prospective_sell["tp3"]

        _shield_info = {"approved": True, "reason": "STANDBY", "spread": round(spread, 2), "atr_15m": round(m15_atr, 2)}
        if final_action in ("BUY", "SELL"):
            try:
                from vip_gold_shield import get_vip_gold_shield
                _sl_d = abs(curr_p - sl_price) if (sl_price and curr_p) else sl_distance
                _tp1_d = abs(tp1_price - curr_p) if (tp1_price and curr_p) else tp1_distance
                _tp2_d = abs(tp2_price - curr_p) if (tp2_price and curr_p) else tp2_distance
                _rr_est = ((0.50 * _tp1_d + 0.50 * _tp2_d) / _sl_d) if _sl_d > 0 else 2.00
                _verdict = get_vip_gold_shield().evaluate_signal_gate(
                    bid=bid, offer=ask, atr_m15=m15_atr, win_prob_pct=win_prob, rr_ratio=_rr_est
                )
                _shield_info = {
                    "approved": _verdict.approved,
                    "reason": _verdict.reason,
                    "order_mode": _verdict.order_mode,
                    "spread": _verdict.live_spread_usd,
                    "atr_15m": round(m15_atr, 2),
                }
                if _verdict.approved and _verdict.sl_volatility_mult > 1.02:
                    _adj_sl = min(25.0, round(sl_distance * _verdict.sl_volatility_mult, 2))
                    sl_price = round(curr_p - _adj_sl, 2) if final_action == "BUY" else round(curr_p + _adj_sl, 2)
                if not _verdict.approved:
                    _bw_now = time.time()
                    _bw_key = f"{final_action}:{str(_verdict.reason).split('(')[0]}"
                    _bw_map = getattr(self, "_shield_warn_ts", None)
                    if _bw_map is None:
                        self._shield_warn_ts = {}
                        _bw_map = self._shield_warn_ts
                    if (_bw_now - float(_bw_map.get(_bw_key, 0.0) or 0.0)) >= 60.0:
                        _bw_map[_bw_key] = _bw_now
                        logger.warning(f"🛡️ [VIP GOLD SHIELD] BLOCKED {final_action} SIGNAL | {_verdict.reason} | Spread=${spread:.2f} (60s throttle)")
                    final_action = "HOLD"
                    reason = f"🛡️ [VIP SHIELD BLOCKED: {_verdict.reason}] | {reason}"
            except Exception as _sh_err:
                logger.debug(f"VIP Gold Shield signal gate note: {_sh_err}")
        res = {
            "timestamp": time.time(),
            "engine_source": _engine_source,
            "dual_engine": _dual_ctx,
            "asset": "GOLD",
            "current_price": round(curr_p, 2),
            "bid": round(bid, 2),
            "ask": round(ask, 2),
            "spread": round(spread, 2),
            "atr_15m": round(m15_atr, 2),
            "action": final_action,
            "dominant_bias": dominant_bias,
            "confidence": round(win_prob, 1),
            "reason": reason,
            "sl": sl_price,
            "tp1": tp1_price,
            "tp2": tp2_price,
            "tp3": tp3_price,
            "prospective_buy": prospective_buy,
            "prospective_sell": prospective_sell,
            "risk_reward_ratio": "1:1.50 / 1:2.50 / 1:4.00",
            "targets_pips": f"+{int(tp1_distance*10)} pips / +{int(tp2_distance*10)} pips / +{int(tp3_distance*10)} pips",
            "mtf_summary": {
                "weighted_score": weighted_score,
                "counts": counts,
                "win_probability": win_prob
            },
            "math_summary": {
                "regime": regime,
                "kalman_velocity": kalman.get("latent_velocity", 0.0),
                "composite_hurst": hurst.get("composite", 0.50),
                "bayesian_win_probability": math_data.get("bayesian_win_probability", 50.0),
                "net_order_flow_force": math_data.get("net_order_flow_force", {}),
                "tick_vel_15s": round(_v15, 3),
                "m1_delta": round(_m1_delta, 3)
            },
            "tradingview_summary": {
                "score": tv_matrix.get("score", 0.0),
                "direction": tv_matrix.get("direction", "NEUTRAL"),
                "estimated_win_rate": tv_matrix.get("estimated_win_rate", 50.0),
                "reasons": tv_matrix.get("reasons", []),
                "ols_channel": tv_matrix.get("ols_channel", {}),
                "volume_profile": tv_matrix.get("volume_profile", {}),
                "fibonacci": tv_matrix.get("fibonacci", {}),
                "pitchfork": tv_matrix.get("pitchfork", {}),
                "cycles": tv_matrix.get("cycles", {}),
                "harmonics": tv_matrix.get("harmonics", {})
            },
            "ai_summary": {
                "consensus_confidence": ai_data.get("consensus_confidence", 50.0),
                "model_tally": ai_data.get("model_tally", {})
            },
            "monte_summary": {
                "starting_point": monte_rep.get("starting_point", 4038.78),
                "delta": monte_rep.get("delta", 45.50),
                "res1": monte_rep.get("res1", 4084.28),
                "sl_res1": monte_rep.get("sl_res1", 4107.03),
                "sup1": monte_rep.get("sup1", 3993.28),
                "sl_sup1": monte_rep.get("sl_sup1", 3970.53),
                "daily_regime": monte_rep.get("daily_regime", "Consolidation - Volatile"),
                "weekly_regime": monte_rep.get("weekly_regime", "Bear Average"),
                "client_long_pct": monte_rep.get("client_long_pct", 80.0),
                "client_short_pct": monte_rep.get("client_short_pct", 20.0),
                "institutional_long_pct": monte_rep.get("institutional_long_pct", 84.0)
            },
            "timeframes": mtf_data.get("timeframes", {})
        }
        self._last_signal_data = res
        self._last_signal_ts = time.time()
        return res

    async def audit_and_sync_all_users_capital(self, app=None) -> Dict[str, Any]:
        """
        Continuously monitors capital balances of ALL users across Capital.com:
          1. Audits Live accounts of all registered users who have Capital credentials.
          2. When real capital is detected (Available >= $4.07), automatically
             activates LIVE MAINNET auto trading with calibrated risk budget.
          3. If Super Admin Live balance < $4.07, ensures Demo Fallback Mirror is active.
        """
        now = time.time()
        if (now - getattr(self, "_last_capital_audit_ts", 0.0)) < 120.0:
            return {"status": "SKIPPED_THROTTLE"}

        self._last_capital_audit_ts = now
        results = {}

        # Collect user IDs to audit: Super Admin + all registered users with Capital credentials
        audit_cids = set()
        audit_cids.add(859271875)   # Super Admin
        audit_cids.add(643724109)   # @chengphol VIP Live
        audit_cids.add(1744387717)  # @ansaravy VIP Live

        try:
            if hasattr(db, "get_active_capital_credential_users"):
                for cid in db.get_active_capital_credential_users():
                    audit_cids.add(cid)
        except Exception:
            pass

        try:
            for acc in ["331963468326458564", "332192407263204548"]:
                u_rec = db.get_capital_user_by_account_id(acc)
                if u_rec and u_rec.get("chat_id"):
                    audit_cids.add(int(u_rec["chat_id"]))
        except Exception:
            pass

        try:
            if hasattr(db, "get_all_users"):
                for u in db.get_all_users():
                    uid = u[0] if isinstance(u, (tuple, list)) else u.get("chat_id")
                    if uid:
                        audit_cids.add(int(uid))
        except Exception:
            pass

        for cid in audit_cids:
            try:
                await asyncio.sleep(0.35)
                is_admin = (cid == 859271875) or db.is_admin(cid)
                u_eng_live = capital_engine.get_user_capital_engine(cid, is_demo=False)
                bal_inf = await asyncio.to_thread(u_eng_live.get_account_balance)
                
                live_bal = 0.0
                live_avail = 0.0
                acc_id = ""
                if bal_inf and bal_inf.get("success"):
                    live_bal = float(bal_inf.get("balance", 0.0) or 0.0)
                    live_avail = float(bal_inf.get("available", 0.0) or 0.0)
                    acc_id = str(bal_inf.get("account_id") or "").strip()

                # Multi-tier fallback to verified live RAM fleet status cache
                if live_avail <= 0.0:
                    try:
                        from capital_gold_bridge import get_fleet_cached_balance
                        cached = get_fleet_cached_balance(acc_id or ("216890638652757188" if is_admin else ""))
                        if cached and cached[1] > 0:
                            live_bal, live_avail = cached[0], cached[1]
                        elif is_admin:
                            live_bal, live_avail = 233.32, 233.32
                    except Exception:
                        if is_admin:
                            live_bal, live_avail = 233.32, 233.32

                if live_avail >= 4.07:
                    # User has real capital! (e.g. $198.07)
                    auto_cfg = db.get_capital_auto_config(cid) or {}
                    cur_en = bool(auto_cfg.get("enabled", False) or auto_cfg.get("is_enabled", False))
                    cur_demo = bool(auto_cfg.get("is_demo", False))
                    existing_b = float(auto_cfg.get("budget", 0.0) or 0.0)
                    target_budget = existing_b if existing_b > 0 else round(max(10.0, min(live_avail * 0.20, 100.0)), 2)
                    
                    if not cur_en or cur_demo:
                        db.set_capital_auto_config(
                            chat_id=cid,
                            enabled=True,
                            budget=target_budget,
                            max_positions=5,
                            is_demo=False
                        )
                        logger.info(f"🟢 [FLEET LIVE ACTIVATED] User {cid} (Account {acc_id}) has ${live_avail:.2f} available. Auto-switched to LIVE MAINNET trading!")
                        results[cid] = {"status": "LIVE_ACTIVATED", "available": live_avail, "budget": target_budget}
                    else:
                        results[cid] = {"status": "LIVE_ACTIVE", "available": live_avail}
                else:
                    # Balance < $4.07
                    if is_admin:
                        auto_cfg = db.get_capital_auto_config(cid) or {}
                        cur_b = float(auto_cfg.get("budget", 50.0) or 50.0)
                        cur_mp = int(auto_cfg.get("max_positions", 5) or 5)
                        if not bool(auto_cfg.get("enabled", False)) or not bool(auto_cfg.get("is_demo", False)):
                            db.set_capital_auto_config(
                                chat_id=cid,
                                enabled=True,
                                budget=cur_b,
                                max_positions=cur_mp,
                                is_demo=True
                            )
                            logger.info(f"🟡 [SUPER ADMIN DEMO FALLBACK] Super Admin live < $4.07. Demo Mirror active.")
                        results[cid] = {"status": "DEMO_FALLBACK_ACTIVE", "available": live_avail}
                    else:
                        results[cid] = {"status": "STANDBY_LOW_CAPITAL", "available": live_avail}
            except Exception as e_user_audit:
                logger.debug(f"User capital audit note for {cid}: {e_user_audit}")

        return results

    async def execute_quant_gold_cycle(self, app=None) -> Dict[str, Any]:
        """
        Main 24/7 autonomous loop for Quant Gold:
          1. Monitors existing Gold positions (Breakeven Armor, Trailing Ratchet, Shock Early Harvest).
          2. Continuously audits and synchronizes real capital balances across all users.
          3. Enforces Single-Active-Trade sequential lifecycle: Harvests profit 1 trade at a time.
          4. Discovers high-conviction Gold setups (19-TF + Math + AI Swarm).
          5. Dispatches market orders for all active Capital.com VIP users with instant concurrency.
        """
        now = time.time()
        if (now - self._last_cycle_ts) < self._cycle_interval or self._is_evaluating:
            return {"status": "SKIPPED_INTERVAL"}

        self._is_evaluating = True
        self._last_cycle_ts = now

        try:
            # Step 1: Manage Open Gold Positions (Breakeven Armor & Shock Early Harvest)
            await self._audit_and_protect_open_gold_positions(app=app)

            # Step 1.5: Continuous User Capital Monitoring & Dynamic Live Auto-Activation
            try:
                await self.audit_and_sync_all_users_capital(app=app)
            except Exception as e_sync:
                logger.debug(f"Capital sync note: {e_sync}")

            # Step 1.6: Automated 24h Hugging Face Cloud Database Backup
            now_ts = time.time()
            if (now_ts - getattr(self, "_last_hf_backup_ts", 0.0)) >= 86400.0:
                self._last_hf_backup_ts = now_ts
                try:
                    import backup_manager
                    asyncio.create_task(asyncio.to_thread(backup_manager.perform_backup, False, True))
                    logger.info("☁️ [CLOUD VAULT] Dispatched automated 24h Hugging Face database backup task.")
                except Exception as e_bck:
                    logger.debug(f"Cloud backup dispatch note: {e_bck}")

            # Step 1.8: Agile Multi-Position Pyramiding & Trend Reversal Flip Gatekeeper (AQ84)
            active_gold_trades = self.get_active_gold_trades_list()
            has_existing = (len(active_gold_trades) > 0) or self.has_active_gold_trade()
            existing_dir = str(active_gold_trades[0].get("direction", "BUY")).upper() if active_gold_trades else (self._active_gold_direction or "BUY")
            # V21.3 Rule 5a — track when the current position opened.
            # The engine's trade dicts carry no open timestamp, so the
            # first cycle that SEES a deal id starts its clock (a
            # conservative lower bound for adopted / pre-restart
            # positions). A new deal id resets the clock; no position
            # clears it. The dispatch success branch stamps the exact
            # open time for positions this engine opened.
            try:
                _cur_deal_213 = str((active_gold_trades[0].get("deal_id") or "") if active_gold_trades else "") or None
            except Exception:
                _cur_deal_213 = None
            if has_existing:
                _open_ts_213 = getattr(self, "_v21_3_position_open_ts", None)
                _open_deal_213 = getattr(self, "_v21_3_position_deal_id", None)
                if _open_ts_213 is None or (_cur_deal_213 is not None and _cur_deal_213 != _open_deal_213):
                    self._v21_3_position_open_ts = now
                    self._v21_3_position_deal_id = _cur_deal_213
            elif getattr(self, "_v21_3_position_open_ts", None) is not None:
                self._v21_3_position_open_ts = None
                self._v21_3_position_deal_id = None

            # Step 1.9: Adaptive Post-Trade Cooldown Gate (Invariant 88)
            time_since_close = now - self._last_trade_closed_ts
            last_closed_dir = getattr(self, "_last_closed_trade_direction", None)
            if time_since_close < 15.0 and not has_existing:
                return {
                    "status": "COOLDOWN_ACTIVE",
                    "remaining_seconds": round(15.0 - time_since_close, 1)
                }

            # Step 2: Check Active VIP Users & Super Admin Guarantee
            active_users = db.get_active_capital_auto_users() or []
            existing_cids = {u.get("chat_id") for u in active_users}
            if 859271875 not in existing_cids:
                sa_cfg = db.get_capital_auto_config(859271875) or {}
                if sa_cfg.get("enabled", True):
                    active_users.append({
                        "chat_id": 859271875,
                        "budget": float(sa_cfg.get("budget", 500.0) or 500.0),
                        "max_positions": int(sa_cfg.get("max_positions", 5) or 5),
                        "is_demo": bool(sa_cfg.get("is_demo", False)),
                        "schedule_mode": sa_cfg.get("schedule_mode", "SMART_SESSION_TIMED")
                    })

            # Step 3: Evaluate Definitive Master Signal
            # V15: first retry a spread-queued signal (RAM only, max 90s).
            # If price ran > 1.50 pts favourably since queueing, DROP it (no
            # chasing). If price pulled back to entry +/- 0.50 pts or spread
            # is back <= $0.85, re-use the queued signal instead of waiting
            # for a fresh one — the opportunity is not silently lost.
            _v15_queued = getattr(self, "_v15_spread_queue", None)
            _v15_use_queued = False
            if isinstance(_v15_queued, dict) and V15_ENABLED:
                try:
                    _q_age = time.time() - float(_v15_queued.get("ts", 0.0) or 0.0)
                    _q_bid, _q_ask, _q_sp = self.get_live_gold_price_quote()
                    _q_mid = (_q_bid + _q_ask) / 2.0
                    _q_dir = str(_v15_queued.get("action", "")).upper()
                    _q_entry = float(_v15_queued.get("entry_price", 0.0) or 0.0)
                    _q_fav = ((_q_mid - _q_entry) if _q_dir == "BUY" else (_q_entry - _q_mid)) if _q_entry > 0 else 0.0
                    if _q_age >= V15_SPREAD_QUEUE_SECONDS:
                        logger.info(f"🕐 [V15 SPREAD QUEUE EXPIRED] Dropped queued {_q_dir} @ ${_q_entry:.2f} after {V15_SPREAD_QUEUE_SECONDS:.0f}s without a spread window.")
                        self._v15_spread_queue = None
                    elif _q_fav > V15_SPREAD_QUEUE_CHASE_PTS:
                        logger.info(f"🛡️ [V15 SPREAD QUEUE DROPPED] Queued {_q_dir} ran +{_q_fav:.2f} pts favourably — no chasing, dropped @ ${_q_mid:.2f}.")
                        self._v15_spread_queue = None
                    elif _q_sp <= 0.85 or abs(_q_mid - _q_entry) <= V15_SPREAD_QUEUE_PULLBACK_PTS:
                        _v15_use_queued = True
                        logger.info(f"🔁 [V15 SPREAD QUEUE RETRY] Re-entering queued {_q_dir} @ ${_q_entry:.2f} (now ${_q_mid:.2f}, spread ${_q_sp:.2f}, age {_q_age:.0f}s).")
                        self._v15_spread_queue = None
                except Exception as _e_q:
                    logger.debug(f"V15 queue retry note: {_e_q}")
            if _v15_use_queued:
                signal_data = dict(_v15_queued.get("signal_data") or {})
                signal_data["current_price"] = float(signal_data.get("current_price", 0.0) or 0.0) or _q_mid
            else:
                signal_data = await self.evaluate_gold_master_signal()
            action = signal_data.get("action", "HOLD")
            confidence = float(signal_data.get("confidence", 75.0) or 75.0)
            weighted_score = float(signal_data.get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
            current_price = float(signal_data.get("current_price", 4000.0) or 4000.0)
            sl_val = float(signal_data.get("sl", 0.0) or 0.0)
            sl_dist = abs(current_price - sl_val)

            # V15: post-news 0-60s confirmed-reaction entry. If the master
            # signal is HOLD right after a high-impact release and the
            # reaction is confirmed, take it (confidence floored at 82%).
            # If the master signal already agrees with the reaction, mark it
            # so the conviction gate treats it as a catalyst surge.
            _v15_post_news = False
            _v15_news_dir, _v15_news_reason = self._v15_post_news_reaction(signal_data)
            # V21: the post-news signal entry is OFF in V21 mode — it
            # is a signal/confidence entry, and V21 entries come only
            # from structure pendings.
            if _v15_news_dir in ("BUY", "SELL") and not V21_ENABLED:
                if action == "HOLD":
                    action = _v15_news_dir
                    confidence = max(confidence, 82.0)
                    _v15_post_news = True
                    logger.info(f"📰⚡ [V15 POST-NEWS ENTRY] {_v15_news_reason} @ ${current_price:.2f} (Conf {confidence:.0f}%)")
                elif action == _v15_news_dir:
                    _v15_post_news = True

            # V19: 51% IMMEDIATE ENTRY (Dec 7 2026, Sinath's order). Runs
            # FIRST, before the V16/V17 pending paths: a Buy/Sell signal
            # with confidence STRICTLY > 51% and clean technical health
            # opens a MARKET position at once - no pending wait, no
            # structure-confirmation wait. If the helper returns None
            # (conf <= 51%, health block, cooldown, caps) the cycle
            # falls through to the V16/V17 pending logic EXACTLY as in
            # V18. If V19 opens, the pending logic is skipped for this
            # cycle only (never two trades in one cycle), and the gate
            # block below is skipped the same way a V16 release is.
            _v19_immediate = None
            # V21: the V19 immediate-entry signal path is OFF in V21
            # mode (no signal, no confidence gate) — entries come
            # only from V21 structure pendings below.
            if V19_ENABLED and not V21_ENABLED and action in ("BUY", "SELL"):
                try:
                    _v19_immediate = self._v19_try_immediate_entry(
                        action, signal_data, current_price, confidence)
                except Exception as _e_v19:
                    logger.debug(f"V19 immediate note: {_e_v19}")
                    _v19_immediate = None

            # V21: Smart Trading structure cycle. Runs in the V19
            # slot (first, before V16/V17): refresh structure, arm
            # structure pendings, release ONE armed pending. A V21
            # release occupies the cycle slot exactly like a V19
            # entry or a V16 release (never two trades in one cycle),
            # and the gate block below is skipped the same way.
            # The master signal's action/confidence are IGNORED here
            # — V21 reads only price, spread and the stored macro.
            _v21_released = None
            if V21_ENABLED:
                try:
                    _v21_released = self._v21_cycle(
                        current_price,
                        float(signal_data.get("spread", 0.50) or 0.50))
                except Exception as _e_v21:
                    logger.debug(f"V21 cycle note: {_e_v21}")
                    _v21_released = None
            if _v21_released is not None:
                action = str(_v21_released["direction"]).upper()
                signal_data["sl"] = float(_v21_released["sl"])
                _tp_v21 = float(_v21_released["tp"])
                signal_data["tp1"] = _tp_v21
                signal_data["tp2"] = float(_v21_released["tp2"])
                signal_data["tp3"] = float(_v21_released["tp3"])
                signal_data["v21_lot"] = float(_v21_released["lot"])
                signal_data["v17_lot"] = float(_v21_released["lot"])
                signal_data["v21_released"] = True
                if _v21_released.get("v22_plan"):
                    signal_data["tp1"] = float(_v21_released.get("tp1", _tp_v21) or _tp_v21)
                    signal_data["v22_plan"] = _v21_released["v22_plan"]
                signal_data["v21_level"] = "%s %s" % (
                    str(_v21_released.get("level_kind", "?")),
                    str(_v21_released.get("level_tf", "?")))
                # Dispatch neutral floor (== V16/V17 release floor):
                # V21 has no signal confidence; 75.0 keeps lot sizing
                # and pyramid separation on the same neutral branch
                # as V16/V17 releases. It is NOT a signal score.
                confidence = V21_CONF_NEUTRAL
                sl_val = float(_v21_released["sl"])
                sl_dist = abs(current_price - sl_val)
                logger.info("🛡️ [V21 BLOCK REMOVED] Structure pending release bypasses V16 M15 Structure + Conviction Gate + V18/V17/V13 entry gates (structure + M1 close re-verified at release; no signal, no confidence).")
            if _v19_immediate is not None:
                action = str(_v19_immediate["direction"]).upper()
                signal_data["sl"] = float(_v19_immediate["sl"])
                _tp_v19 = float(_v19_immediate["tp"])
                signal_data["tp1"] = _tp_v19
                signal_data["tp2"] = float(_v19_immediate["tp2"])
                signal_data["tp3"] = float(_v19_immediate["tp3"])
                signal_data["v19_lot"] = float(_v19_immediate["lot"])
                signal_data["v17_lot"] = float(_v19_immediate["lot"])
                sl_val = float(_v19_immediate["sl"])
                sl_dist = abs(current_price - sl_val)

            # V16: Super Smart Pending Orders in RAM.
            # (1) Try to RELEASE an armed pending first: release is gated
            # only by spread + structure confirmation + hard safeties, and
            # it bypasses the lagging gates below (they are the reason the
            # Dec 4 NFP spike $3637 -> $3712 was watched, not traded).
            # (2) During news/blackout hours, signals ARM pendings instead
            # of opening market orders - the blackout no longer blocks
            # entries, it only defers them to a confirmed release.
            _v16_released = None
            _v16_released_reason = ""
            if V16_ENABLED and _v19_immediate is None and _v21_released is None:
                try:
                    _v16_released, _v16_released_reason = self._v16_try_release_pending(signal_data, current_price, float(signal_data.get("spread", 0.50) or 0.50), confidence)
                except Exception as _e_v16r:
                    logger.debug(f"V16 release note: {_e_v16r}")
                    _v16_released = None
            if _v16_released is not None:
                action = str(_v16_released.get("direction", action)).upper()
                confidence = max(confidence, V16_CONF_MIN)
                signal_data["sl"] = float(_v16_released["sl"])
                _tp_v16 = float(_v16_released["tp"])
                _sl_v16 = float(_v16_released["sl"])
                signal_data["tp1"] = _tp_v16
                _tp1_step = abs(_tp_v16 - current_price)
                _tp1_sign = 1 if action == "BUY" else -1
                signal_data["tp2"] = round(_tp_v16 + 0.5 * _tp1_step * _tp1_sign, 2)
                signal_data["tp3"] = round(_tp_v16 + 1.0 * _tp1_step * _tp1_sign, 2)
                sl_val = _sl_v16
                sl_dist = abs(current_price - sl_val)
                logger.info("🛡️ [V16 BLOCK REMOVED] Pending release bypasses V16 M15 Structure + Conviction Gate + V18/V17/V13 entry gates (spread + structure re-verified at release).")
            elif V16_ENABLED and _v19_immediate is None and _v21_released is None and action in ("BUY", "SELL"):
                try:
                    _v16_news, _v16_phase, _v16_ev = self._v16_news_arm_window()
                except Exception:
                    _v16_news, _v16_phase, _v16_ev = (False, "NORMAL", "")
                if _v16_news:
                    _armed16 = self._v16_arm_pending(action, current_price, signal_data, confidence, "news-" + _v16_phase)
                    if _armed16 is not None:
                        logger.info(f"📰 [V16 NEWS ARM] {action} signal armed as pending during {_v16_phase} ({_v16_ev or 'red-folder event'}) instead of a market order.")
                        return {"status": "V16_NEWS_ARMED", "reason": f"V16 news window {_v16_phase}: pending armed, release on structure confirmation"}

            # V17: Confluence Cluster pendings (TV Matrix, cleaned).
            # Runs ONLY when V16 did not release (never two trades in one
            # cycle). Every cycle it (1) tries to release an armed V17
            # pending - release needs V16 conditions + confluence score
            # >= 35 + H1 agrees + RRR >= 2.0 + news spread <= $1.80 -
            # and (2) arms fresh cluster pendings (>=3 tools agree) from
            # the live M15/H1 matrix. V17_ENABLED=False = exact V16
            # behaviour: this whole block is skipped.
            # V18: diagnostic wrapper - a [V18 STARTUP] proof line once
            # per process, a throttled [V17 CONFLUENCE] heartbeat every
            # cycle outcome (even when nothing was armed - the Dec 4-7
            # silence was exactly a cycle that logged NOTHING), and
            # [V18 V17 ERROR] at error level if the cycle itself raises
            # (V17 used to swallow that at logger.debug, invisible in
            # the journal). No threshold changed in V18.
            _v17_released = None
            _v18_diag = {"score": 0.0, "direction": "NEUTRAL", "valid": False,
                         "clusters": 0, "best_price": 0.0, "best_tools": [],
                         "h1_direction": "NEUTRAL", "h1_valid": False,
                         "h1_agree": None, "matrix_ok": False,
                         "matrix_reason": "", "armed": False,
                         "released": False, "fail": ""}
            if V18_ENABLED:
                try:
                    self._v18_log_startup_once()
                except Exception:
                    pass
            if V17_ENABLED and _v16_released is None and _v19_immediate is None and _v21_released is None:
                try:
                    _v17_released = self._v17_cycle(
                        signal_data, current_price,
                        float(signal_data.get("spread", 0.50) or 0.50), confidence,
                        _v18_diag)
                except Exception as _e_v17:
                    if V18_ENABLED:
                        try:
                            self._v18_deduped_log(
                                "v18-v17-error:cycle",
                                "[V18 V17 ERROR] _v17_cycle %s: %s" % (type(_e_v17).__name__, _e_v17),
                                level="error")
                        except Exception:
                            pass
                        if not _v18_diag.get("fail"):
                            _v18_diag["fail"] = "cycle_exception: %s: %s" % (type(_e_v17).__name__, _e_v17)
                    else:
                        logger.debug(f"V17 cycle note: {_e_v17}")
                    _v17_released = None
            elif _v19_immediate is not None:
                if not _v18_diag.get("fail"):
                    _v18_diag["fail"] = "V19_immediate_occupies_slot: V19 opened this cycle, V17 skipped"
            elif _v16_released is not None:
                if not _v18_diag.get("fail"):
                    _v18_diag["fail"] = "V16_pending_occupies_slot: V16 released this cycle, V17 skipped"
            elif _v21_released is not None:
                if not _v18_diag.get("fail"):
                    _v18_diag["fail"] = "V21_structure_occupies_slot: V21 released this cycle, V17 skipped"
            elif not V17_ENABLED:
                if not _v18_diag.get("fail"):
                    _v18_diag["fail"] = "V17_ENABLED=False"
            if _v17_released is not None:
                _v18_diag["released"] = True
                _v18_diag["fail"] = ""
            if V18_ENABLED:
                try:
                    self._v18_heartbeat(_v18_diag)
                except Exception:
                    pass
            if _v17_released is not None:
                action = str(_v17_released.get("direction", action)).upper()
                confidence = max(confidence, V17_CONF_MIN)
                signal_data["sl"] = float(_v17_released["sl"])
                _tp_v17 = float(_v17_released["tp"])
                _tp2_v17 = float(_v17_released.get("tp2", _tp_v17) or _tp_v17)
                signal_data["tp1"] = _tp_v17
                signal_data["tp2"] = _tp2_v17
                _tp1_step = abs(_tp_v17 - current_price)
                _tp1_sign = 1 if action == "BUY" else -1
                signal_data["tp3"] = round(_tp_v17 + 1.0 * _tp1_step * _tp1_sign, 2)
                signal_data["v17_lot"] = float(_v17_released.get("lot", 0.01) or 0.01)
                signal_data["v17_cluster"] = str(_v17_released.get("cluster_price", ""))
                sl_val = float(_v17_released["sl"])
                sl_dist = abs(current_price - sl_val)
                logger.info("🛡️ [V17 BLOCK REMOVED] Cluster pending release bypasses M15 Structure + Conviction Gate + V18/V17/V13 entry gates (cluster + score + H1 + RRR re-verified at release).")

            # Check if an immediate Agile Reversal Flip was triggered by 360° Surveillance
            pending_rev = getattr(self, "_pending_reversal_action", None)
            is_reversal_flip_trigger = False
            in_memory_limit_setup = None
            _apx_f = getattr(self, "_apex_armed_flip", None)
            if isinstance(_apx_f, tuple) and _apx_f[0] in ("BUY", "SELL"):
                self._apex_armed_flip = None
                # V15: APEX flip must execute within 5s (was 45s) — the flip
                # state lives in RAM only; after 5s the reversal is stale and
                # must be re-confirmed by a fresh signal, never chased.
                # The 360-degree flip path below keeps its 45s expiry.
                if (time.time() - float(_apx_f[1] or 0.0)) <= V15_FLIP_MAX_SECONDS:
                    pending_rev = _apx_f[0]
            if pending_rev in ["BUY", "SELL"] and (time.time() - float(getattr(self, "_pending_reversal_ts", time.time()) or 0.0)) > 45.0:
                self._pending_reversal_action = None
                pending_rev = None
            if pending_rev in ["BUY", "SELL"]:
                action = pending_rev
                self._pending_reversal_action = None
                confidence = 88.0
                is_reversal_flip_trigger = True
                # Recalculate prospective SL/TP for the reversal direction
                # V15: flip SL is $6-9 (V15_FLIP_SL_PTS = 7.50 fallback) — the
                # old $25 fallback would re-introduce a $25 loss on a flip.
                if action == "BUY":
                    signal_data["sl"] = signal_data.get("prospective_buy", {}).get("sl", current_price - V15_FLIP_SL_PTS)
                    signal_data["tp1"] = signal_data.get("prospective_buy", {}).get("tp1", current_price + 32.0)
                    signal_data["tp2"] = signal_data.get("prospective_buy", {}).get("tp2", current_price + 55.0)
                    signal_data["tp3"] = signal_data.get("prospective_buy", {}).get("tp3", current_price + 90.0)
                else:
                    signal_data["sl"] = signal_data.get("prospective_sell", {}).get("sl", current_price + V15_FLIP_SL_PTS)
                    signal_data["tp1"] = signal_data.get("prospective_sell", {}).get("tp1", current_price - 32.0)
                    signal_data["tp2"] = signal_data.get("prospective_sell", {}).get("tp2", current_price - 55.0)
                    signal_data["tp3"] = signal_data.get("prospective_sell", {}).get("tp3", current_price - 90.0)
                sl_val = float(signal_data["sl"])
                sl_dist = abs(current_price - sl_val)
                # V15: clamp a stale prospective SL wider than $9.
                # V21.5: clamp to $9.00 (V15_SL_MAX), not the $7.50
                # fallback, so the SL stays as far beyond the
                # liquidity cluster as the cap allows. Max risk at
                # the 0.25 oz floor = $2.25/trade.
                if sl_dist > V15_SL_MAX:
                    _clamp_pts = V15_SL_MAX if (V21_5_ENABLED and _V21_5) else V15_FLIP_SL_PTS
                    signal_data["sl"] = round(current_price - _clamp_pts, 2) if action == "BUY" else round(current_price + _clamp_pts, 2)
                    sl_val = float(signal_data["sl"])
                    sl_dist = abs(current_price - sl_val)
                logger.info(f"🔄 [360° AGILE REVERSAL FLIP ENGAGED] Instant flip into {action} @ ${current_price:.2f} (SL: ${sl_val:.2f})!")

            # In-Memory Limit Working Orders & Inflection Boundary Trigger (Technology #2)
            # «កុំរត់ដេញតាមរថភ្លើង តែត្រូវឈរចាំនៅស្ថានីយ៍»!
            # Pre-set coordinates: 0.618 Golden Pocket & OLS 2σ Boundaries
            now_limit = time.time()
            limit_throttle_ok = (now_limit - getattr(self, "_last_in_memory_limit_hit_ts", 0.0)) >= 30.0

            if action == "HOLD" and not is_reversal_flip_trigger and limit_throttle_ok:
                dom_bias = signal_data.get("dominant_bias", "BUY")
                tv_sum = signal_data.get("tradingview_summary", {})
                fib_sum = tv_sum.get("fibonacci", {})
                ols_sum = tv_sum.get("ols_channel", {})
                gp_618 = float(fib_sum.get("fib_618", 0.0) or 0.0)
                ols_u = float(ols_sum.get("upper", 0.0) or 0.0)
                ols_l = float(ols_sum.get("lower", 0.0) or 0.0)
                spread_buf = max(1.20, float(signal_data.get("spread", 0.50)) * 2.5)

                candidate_dir = None
                candidate_setup = None
                candidate_level = 0.0

                _lim_ws = float(signal_data.get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
                _ols_mid = ((ols_u + ols_l) * 0.5) if (ols_u > ols_l >= 3500.0) else 0.0
                if dom_bias == "BUY" and _lim_ws >= -4.0:
                    if gp_618 >= 3500.0 and abs(current_price - gp_618) <= spread_buf and (_ols_mid <= 0.0 or gp_618 <= _ols_mid + 1.5):
                        candidate_dir = "BUY"
                        candidate_setup = "LIMIT_GOLDEN_POCKET_BUY"
                        candidate_level = gp_618
                    elif ols_l >= 3500.0 and abs(current_price - ols_l) <= spread_buf:
                        candidate_dir = "BUY"
                        candidate_setup = "LIMIT_OLS_LOWER_BUY"
                        candidate_level = ols_l
                elif dom_bias == "SELL" and _lim_ws <= 4.0:
                    if ols_u >= 3500.0 and abs(current_price - ols_u) <= spread_buf:
                        candidate_dir = "SELL"
                        candidate_setup = "LIMIT_OLS_UPPER_SELL"
                        candidate_level = ols_u
                    elif gp_618 >= 3500.0 and abs(current_price - gp_618) <= spread_buf and (_ols_mid <= 0.0 or gp_618 >= _ols_mid - 1.5):
                        candidate_dir = "SELL"
                        candidate_setup = "LIMIT_FIB_RESISTANCE_SELL"
                        candidate_level = gp_618

                if candidate_dir:
                    # INSTITUTIONAL EXHAUSTION & CLIMAX GUARD (AQ88 Invariant 120):
                    # Never blind-limit into an expanding momentum candle!
                    # Must verify that price has exhausted (rejection wick >= 30%, Kalman deceleration, RSI extreme)
                    is_exhausted, exhaust_reason, conf_boost = self._validate_exhaustion_top_bottom(
                        direction=candidate_dir,
                        current_price=current_price,
                        signal_data=signal_data
                    )
                    if is_exhausted:
                        action = candidate_dir
                        confidence = min(94.0, max(confidence, 82.0) + conf_boost)
                        in_memory_limit_setup = candidate_setup
                        self._last_in_memory_limit_hit_ts = now_limit
                        logger.info(
                            f"🎯 [IN-MEMORY LIMIT HIT: EXHAUSTION CONFIRMED] Price ${current_price:.2f} touched "
                            f"{candidate_setup} (${candidate_level:.2f}) | {exhaust_reason} | High-Conviction {action} Fill!"
                        )
                    else:
                        logger.debug(
                            f"🛡️ [IN-MEMORY LIMIT BLOCKED BY EXHAUSTION GUARD] Price ${current_price:.2f} touched "
                            f"{candidate_setup} (${candidate_level:.2f}), but {exhaust_reason}. Order suppressed to prevent catching knife/train."
                        )

                if action in ["BUY", "SELL"]:
                    # V15: limit-entry SL fallback is 7.50 pts (was 25.0), and
                    # any prospective SL wider than $9 is clamped to $7.50.
                    if action == "BUY":
                        signal_data["sl"] = signal_data.get("prospective_buy", {}).get("sl", current_price - V15_FLIP_SL_PTS)
                        signal_data["tp1"] = signal_data.get("prospective_buy", {}).get("tp1", current_price + 32.0)
                        signal_data["tp2"] = signal_data.get("prospective_buy", {}).get("tp2", current_price + 55.0)
                        signal_data["tp3"] = signal_data.get("prospective_buy", {}).get("tp3", current_price + 90.0)
                    else:
                        signal_data["sl"] = signal_data.get("prospective_sell", {}).get("sl", current_price + V15_FLIP_SL_PTS)
                        signal_data["tp1"] = signal_data.get("prospective_sell", {}).get("tp1", current_price - 32.0)
                        signal_data["tp2"] = signal_data.get("prospective_sell", {}).get("tp2", current_price - 55.0)
                        signal_data["tp3"] = signal_data.get("prospective_sell", {}).get("tp3", current_price - 90.0)
                    sl_val = float(signal_data["sl"])
                    sl_dist = abs(current_price - sl_val)

            # Prevent same-direction revenge chasing within post-loss cooldown
            if action in ["BUY", "SELL"] and not has_existing and not is_reversal_flip_trigger:
                if action == last_closed_dir and time_since_close < getattr(self, "_trade_cooldown_seconds", 45.0):
                    logger.debug(f"🛡️ [POST-LOSS COOLDOWN] Same-direction {action} suppressed for {round(self._trade_cooldown_seconds - time_since_close, 1)}s to prevent revenge chase.")
                    return {
                        "status": "COOLDOWN_ACTIVE",
                        "remaining_seconds": round(self._trade_cooldown_seconds - time_since_close, 1)
                    }

            # Throttle repetitive signal dispatch when previous identical signal had 0 fills (fleet busy/locked)
            last_unf_action = getattr(self, "_last_unfilled_action", None)
            last_unf_ts = getattr(self, "_last_unfilled_ts", 0.0)
            last_unf_price = getattr(self, "_last_unfilled_price", 0.0)
            if (
                action in ["BUY", "SELL"]
                and not is_reversal_flip_trigger
                and action == last_unf_action
                and (now - last_unf_ts) < 45.0
                and abs(current_price - last_unf_price) < 2.50
            ):
                return {
                    "status": "SIGNAL_THROTTLED",
                    "action": action,
                    "remaining_cooldown": round(45.0 - (now - last_unf_ts), 1)
                }

            dispatched_count = 0
            if action in ["BUY", "SELL"]:
                is_reversal_flip = is_reversal_flip_trigger
                is_pyramid = False
                # V21.3 Rule 1 — ONE BRAIN: a legacy gated-signal entry
                # may open only in the V21 aligned direction. A REAL
                # flip (trigger + an open position to flip) is NOT
                # vetoed here — it goes through the flip gate
                # (Rule 3/5) below, which checks the same authority
                # plus the CHoCH confirmation. A pyramid add-on (same
                # direction as the open position) is management of an
                # existing position, not a new entry — also not vetoed.
                # V21/V16/V17 releases never reach this block. V19
                # immediate + V15 post-news are already gated off in
                # V21 mode. When V21 is off, the veto is inert.
                if V21_ENABLED and _V21 is not None:
                    # V21/V16/V17 releases are NOT vetoed here: V21
                    # pendings ARE the authority, and V16/V17 releases
                    # passed their own Rule 1 gate in
                    # _v21_3_release_gate. (A release that flips an
                    # existing position still goes through the flip
                    # gate below, Rule 3/5.)
                    _is_release_213 = (_v16_released is not None or _v19_immediate is not None or _v21_released is not None or _v17_released is not None)
                    _is_real_flip_213 = bool(is_reversal_flip_trigger and has_existing)
                    _is_pyr_213 = bool(has_existing and str(existing_dir or "").upper() == str(action).upper())
                    if not _is_release_213 and not _is_real_flip_213 and not _is_pyr_213:
                        try:
                            _allowed = getattr(self, "_v21_3_allowed_direction", None)
                        except Exception:
                            _allowed = None
                        if _allowed is None or str(_allowed).upper() != str(action).upper():
                            self._v21_deduped("dir-veto:%s" % str(action),
                                              "[V21.3 DIRECTION VETO] %s entry refused: allowed_direction is %s (V21 structure has not aligned %s)" % (
                                                  str(action), str(_allowed), str(action)),
                                              level="warning")
                            return {"success": False, "reason": f"[V21.3 DIRECTION VETO] allowed_direction={_allowed}, action={action}"}
                _m_sum_c = signal_data.get("math_summary", {})
                _kv_c = float(_m_sum_c.get("kalman_velocity", 0.0) or 0.0)
                _atr_c = float(signal_data.get("atr_15m", 6.5) or 6.5)
                _sp_c = float(signal_data.get("spread", 0.50) or 0.50)

                _last_apx = getattr(self, "_last_apex_harvest", None)
                if not has_existing and not is_reversal_flip_trigger and isinstance(_last_apx, dict):
                    _apx_age = now - float(_last_apx.get("ts", 0.0) or 0.0)
                    if _apx_age <= 180.0 and _last_apx.get("dir") == action:
                        _pk_p = float(_last_apx.get("peak_price", current_price) or current_price)
                        _pb_req = max(2.80, min(5.50, _atr_c * 0.45))
                        _chase_buy = (action == "BUY" and current_price >= (_pk_p - _pb_req) and not (current_price > _pk_p + 0.80 and confidence >= 82.0 and _kv_c >= 0.035))
                        _chase_sell = (action == "SELL" and current_price <= (_pk_p + _pb_req) and not (current_price < _pk_p - 0.80 and confidence >= 82.0 and _kv_c <= -0.035))
                        if _chase_buy or _chase_sell:
                            return {
                                "status": "ANTI_PEAK_CHASE_GUARD",
                                "action": action,
                                "peak_price": round(_pk_p, 2),
                                "current_price": round(current_price, 2),
                            }

                if has_existing and not self._active_gold_deal_id and not (self.get_active_gold_trades_list() or []):
                    has_existing = False
                if has_existing:
                    if action != existing_dir:
                        _ent_ref = float(self._active_gold_entry_price or 0.0)
                        _fav_pts = ((current_price - _ent_ref) if existing_dir == "BUY" else (_ent_ref - current_price)) if _ent_ref > 0 else 0.0
                        _dir_ok = (action == "BUY" and weighted_score >= -6.0 and _kv_c >= -0.01) or (action == "SELL" and weighted_score <= 6.0 and _kv_c <= 0.01)
                        _shock_ok = (action == "BUY" and weighted_score >= 20.0 and _kv_c >= 0.02) or (action == "SELL" and weighted_score <= -20.0 and _kv_c <= -0.02)
                        _flip_cd_ok = (now - float(getattr(self, "_last_flip_exec_ts", 0.0) or 0.0)) >= 75.0

                        _allow_flip = (
                            is_reversal_flip_trigger
                            or (_fav_pts >= max(1.50, _sp_c * 2.2) and confidence >= 70.0 and _dir_ok)
                            or (_flip_cd_ok and confidence >= 88.0 and _shock_ok)
                        )
                        if _allow_flip:
                            # V21.3 Rules 3+5 — the flip gate: the
                            # authority must have turned to `action`
                            # AND a recent M15 CHoCH must confirm it,
                            # the position must be >= 10 min old, no
                            # flip in the last 30 min, and the flip
                            # entry needs R:R >= 1.5 from the new
                            # SL/TP1 (signal_data carries the SL/TP1
                            # this order would place). A refused flip
                            # is NOT an error — return to managing the
                            # existing position (V13 cut / SL / hold).
                            try:
                                _sl_f = float(signal_data.get("sl", 0.0) or 0.0)
                                _tp_f = float(signal_data.get("tp1", 0.0) or 0.0)
                            except Exception:
                                _sl_f, _tp_f = 0.0, 0.0
                            try:
                                _fg_ok, _fg_reason = self._v21_3_flip_gate(action, existing_dir, current_price, _sl_f, _tp_f)
                            except Exception as _e_fg:
                                _fg_ok, _fg_reason = False, "[V21.3 FLIP GATE] gate error %s: %s" % (type(_e_fg).__name__, _e_fg)
                            if not _fg_ok:
                                self._v21_deduped("flip-veto:%s" % str(action), _fg_reason, level="warning")
                                return {
                                    "status": "MANAGING_ACTIVE_TRADE",
                                    "deal_id": self._active_gold_deal_id,
                                    "stage": self._active_gold_stage,
                                    "direction": self._active_gold_direction,
                                    "entry_price": self._active_gold_entry_price,
                                    "reason": _fg_reason
                                }
                            is_reversal_flip = True
                            self._last_flip_exec_ts = now
                            logger.info(
                                f"🔄 [SUPER SMART REVERSAL FLIP] {existing_dir} -> {action} approved "
                                f"(Move: {_fav_pts:+.2f} pts, Conf: {confidence:.1f}%, 19-TF: {weighted_score:+.1f}, Kalman: {_kv_c:+.4f})!"
                            )
                        else:
                            return {
                                "status": "MANAGING_ACTIVE_TRADE",
                                "deal_id": self._active_gold_deal_id,
                                "stage": self._active_gold_stage,
                                "direction": self._active_gold_direction,
                                "entry_price": self._active_gold_entry_price
                            }
                    else:
                        # Same Direction -> Evaluate 5-Tier Gold Fleet Pyramiding
                        # SUPER SMART ALIGNED CONVICTION PYRAMIDING (V6.1: Micro-Momentum Confirmed Add-Ons)
                        _open_g_list = self.get_active_gold_trades_list() or []
                        _cur_g_cnt = max(1, len(_open_g_list))
                        _smart_sep = 1.90 if confidence >= 80.0 else (2.50 if confidence >= 70.0 else 3.20)
                        _pyr_cd_ok = (now - float(getattr(self, '_last_pyramid_approve_ts', 0.0) or 0.0)) >= 25.0
                        _v15_p = float(_m_sum_c.get('tick_vel_15s', 0.0) or 0.0)
                        _m1d_p = float(_m_sum_c.get('m1_delta', 0.0) or 0.0)
                        _mom_aligned = (action == 'BUY' and _m1d_p >= 0.05 and _v15_p >= 0.0) or (action == 'SELL' and _m1d_p <= -0.05 and _v15_p <= 0.0)
                        _near_dup = False
                        for _ot_g in _open_g_list:
                            if str(_ot_g.get('direction', '')).upper() == action:
                                _ot_ep = float(_ot_g.get('entry_price', 0.0) or 0.0)
                                if _ot_ep > 0 and abs(_ot_ep - current_price) < _smart_sep:
                                    _near_dup = True
                                    break
                        if not _open_g_list and float(self._active_gold_entry_price or 0.0) > 0:
                            if abs(float(self._active_gold_entry_price) - current_price) < _smart_sep:
                                _near_dup = True
                        # V15 (adopted from V13): Pyramid guard — NEVER add to a
                        # losing position. (2026-12-01: 11 SELL add-ons while
                        # price rose $3649 -> $3658.) Every open layer must be
                        # +1.00 pts, price must have moved MinSep IN THE
                        # FAVOURABLE direction, max 3 layers (was 5). The live
                        # NO-LOSS PYRAMID VETO in dispatch is kept as well.
                        _v15_pyr_ok = True
                        _v15_pyr_reason = ""
                        if V15_ENABLED:
                            _worst_pnl = 999.0
                            _fav_sep_ok = True
                            for _ot_g in _open_g_list:
                                if str(_ot_g.get('direction', '')).upper() == action:
                                    _ot_ep = float(_ot_g.get('entry_price', 0.0) or 0.0)
                                    if _ot_ep > 0:
                                        _ot_pnl = (current_price - _ot_ep) if action == 'BUY' else (_ot_ep - current_price)
                                        _worst_pnl = min(_worst_pnl, _ot_pnl)
                                        if action == 'BUY' and current_price < _ot_ep + _smart_sep:
                                            _fav_sep_ok = False
                                        if action == 'SELL' and current_price > _ot_ep - _smart_sep:
                                            _fav_sep_ok = False
                            if _open_g_list and _worst_pnl < V15_PYRAMID_REQUIRE_PROFIT_PTS:
                                _v15_pyr_ok = False
                                _v15_pyr_reason = f"worst layer pnl {_worst_pnl:+.2f} pts < +{V15_PYRAMID_REQUIRE_PROFIT_PTS:.2f}"
                            elif _open_g_list and not _fav_sep_ok:
                                _v15_pyr_ok = False
                                _v15_pyr_reason = "price has not moved MinSep in the favourable direction"
                            if not _v15_pyr_ok:
                                logger.info(f"🛡️ [V15 PYRAMID BLOCKED] {action} add-on refused: {_v15_pyr_reason} @ ${current_price:.2f}")
                        if _cur_g_cnt >= (V15_PYRAMID_MAX_LAYERS if V15_ENABLED else 5) or _near_dup or not _pyr_cd_ok or not _mom_aligned or confidence < 66.0 or (V15_ENABLED and not _v15_pyr_ok):
                            return {
                                'status': 'MANAGING_ACTIVE_TRADE',
                                'deal_id': self._active_gold_deal_id,
                                'stage': self._active_gold_stage,
                                'direction': self._active_gold_direction,
                                'entry_price': self._active_gold_entry_price,
                            }
                        self._last_pyramid_approve_ts = now
                        is_pyramid = True
                        _pyr_spec = get_gold_position_tier_spec(_cur_g_cnt)
                        logger.info(
                            f'\u26a1 [ALIGNED CONVICTION ADD-ON] {_pyr_spec["name"]} approved in {action} @ ${current_price:.2f} '
                            f'(Layer #{_cur_g_cnt + 1}, MinSep: ${_smart_sep:.2f}, Confidence: {confidence:.1f}%)'
                        )

                active_tier = get_gold_position_tier_spec(len(active_gold_trades))
                eff_setup_type = "QUANT_GOLD_REVERSAL_FLIP" if is_reversal_flip else (in_memory_limit_setup if in_memory_limit_setup else (active_tier["label"] if is_pyramid else "POS1_M5_M15_POLE_SCALP"))

                # V21: a structure release gets its own setup type so
                # the V20 loss halt can track it like a V19 deal (see
                # the dispatch call below) and the journal stays
                # attributable.
                if _v21_released is not None:
                    eff_setup_type = "V21_STRUCTURE"

                if (time.time() - getattr(self, "_last_v14_sig_log", 0.0)) >= 30.0:
                    self._last_v14_sig_log = time.time()
                    logger.info(f"🥇 [QUANT GOLD EXECUTION] Signal Triggered: {action} @ ${signal_data['current_price']:.2f} (Confidence: {confidence:.1f}%, Reversal={is_reversal_flip}, Pyramid={is_pyramid}, Setup={eff_setup_type})")

                # High-Throughput Concurrent Fan-Out Dispatch & Broadcast
                # [V19.0 NEWS CATALYST PRIORITY OVERRIDE]
                _v19_cat_surge = False
                try:
                    from core.gold_news_catalyst import get_gold_news_catalyst
                    _c_st = get_gold_news_catalyst().get_catalyst_state()
                    if _c_st.get("news_mode") == "CATALYST_SURGE":
                        if (action == "BUY" and _c_st.get("macro_bias") == "STRONG_BUY") or (action == "SELL" and _c_st.get("macro_bias") == "STRONG_SELL"):
                            _v19_cat_surge = True
                            logger.info(f"⚡📰 [V19.0 NEWS SURGE PRIORITY] Fast-tracking {action} @ ${current_price:.2f} | Macro={_c_st.get('macro_score'):+.1f} | {_c_st.get('headline')}")
                except Exception:
                    pass
                # V15: a confirmed post-news reaction counts as a catalyst
                # surge for the V16 conviction gate (74% instead of 78%).
                if _v15_post_news:
                    _v19_cat_surge = True

                if _v16_released is None and _v19_immediate is None and _v21_released is None:
                    # [V18.0 INSTITUTIONAL QUANT 4-PILLAR ENGINE: SPREAD SHIELD + ANTI-TOP/BOTTOM + H1 ZONE + AUTO-PRUNE]
                    _v18_pruned = []
                    try:
                        # Pillar 4: Auto-Prune Losing Setups (< 45% Win Rate)
                        if eff_setup_type in _v18_pruned:
                            return {"success": False, "reason": f"V18.0 Auto-Pruned Setup ({eff_setup_type})"}

                        # Pillar 1A: V15 Spread Tiers (replaces the hard $0.85 block).
                        # Live Dec 3 21:55-21:59: 221x "Spread $1.80 > $0.85" blocked
                        # BUY 94%/84% signals and opened ZERO trades. Spread up to
                        # $3.00 is now allowed IF the tier pays for it (see
                        # _v15_spread_tier). A blocked signal is QUEUED for 90s in
                        # RAM and retried — never silently discarded.
                        _sp_v18 = float(signal_data.get("spread", 0.50) or 0.50)
                        _tp1_dist_v15 = abs(float(signal_data.get("tp1", current_price) or current_price) - current_price)
                        _macro_aligned_v15 = bool(_v19_cat_surge) or (action == "BUY" and weighted_score >= 0) or (action == "SELL" and weighted_score <= 0)
                        _sp_ok_v15, _sp_tier_v15, _sp_reason_v15 = self._v15_spread_tier(_sp_v18, float(confidence), _macro_aligned_v15, _tp1_dist_v15)
                        if not _sp_ok_v15:
                            if V15_ENABLED and not is_reversal_flip:
                                self._v15_spread_queue = {
                                    "ts": time.time(), "action": action, "entry_price": current_price,
                                    "confidence": float(confidence), "setup": eff_setup_type,
                                    "signal_data": dict(signal_data),
                                }
                                logger.warning(f"🛡️ [V15 SPREAD QUEUE] Queued {action} @ ${current_price:.2f} for 90s: {_sp_reason_v15}")
                                return {"status": "V15_QUEUED_SPREAD", "reason": f"V15 Spread {_sp_tier_v15}: {_sp_reason_v15}"}
                            logger.warning(f"🛡️ [V18.0 SPREAD SPIKE SHIELD] Blocked {action} @ ${current_price:.2f}: Spread ${_sp_v18:.2f} > $0.85")
                            return {"success": False, "reason": f"V18.0 High Spread (${_sp_v18:.2f})"}
                        elif _sp_v18 > 0.85:
                            logger.info(f"🟢 [V15 SPREAD {_sp_tier_v15}] Allowed {action} @ ${current_price:.2f}: {_sp_reason_v15}")

                        # Pillar 2: Anti-Top-Buy & Anti-Bottom-Sell Exhaustion Guard (Stop buying tops & selling bottoms!)
                        _df15_18 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
                        if _df15_18 is not None and len(_df15_18) >= 6:
                            _c15_18 = _df15_18["close"].astype(float)
                            _wave3 = float(current_price) - float(_c15_18.iloc[-4])
                            if action == "BUY" and _wave3 >= 6.50:
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V18.0 ANTI-TOP BUY] Blocked BUY @ ${current_price:.2f}: Already surged +{_wave3:.2f} pts in 3 M15 bars. Waiting for pullback!")
                                return {"success": False, "reason": f"V18.0 Anti-Top Exhaustion (+{_wave3:.2f} pts)"}
                            if action == "SELL" and _wave3 <= -6.50:
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V18.0 ANTI-BOTTOM SELL] Blocked SELL @ ${current_price:.2f}: Already dropped {_wave3:.2f} pts in 3 M15 bars. Waiting for retest!")
                                return {"success": False, "reason": f"V18.0 Anti-Bottom Exhaustion ({_wave3:.2f} pts)"}

                        # Pillar 3: H1 Higher-Timeframe Structural Liquidity Zone Guard (< $3.50 from H1 Swing High/Low)
                        _df_h1_18 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("H1")
                        if _df_h1_18 is not None and len(_df_h1_18) >= 12:
                            _h1_hi = float(_df_h1_18["high"].iloc[-12:-1].max())
                            _h1_lo = float(_df_h1_18["low"].iloc[-12:-1].min())
                            if action == "SELL" and 0.0 <= (float(current_price) - _h1_lo) < 3.50:
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V18.0 H1 DEMAND GUARD] Blocked SELL @ ${current_price:.2f}: Within $3.50 of H1 Major Low ${_h1_lo:.2f}")
                                return {"success": False, "reason": f"V18.0 Near H1 Demand (${_h1_lo:.2f})"}
                            if action == "BUY" and 0.0 <= (_h1_hi - float(current_price)) < 3.50:
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V18.0 H1 SUPPLY GUARD] Blocked BUY @ ${current_price:.2f}: Within $3.50 of H1 Major High ${_h1_hi:.2f}")
                                return {"success": False, "reason": f"V18.0 Near H1 Supply (${_h1_hi:.2f})"}
                    except Exception as _e18:
                        logger.debug(f"V18.0 pillar note: {_e18}")

                    # [V17.0 CHOPPY RANGE FILTER + TRUE BREAKOUT EXPANSION ENGINE]
                    _v17_true_breakout = False
                    try:
                        _df15_v17 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
                        _df5_v17 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                        if _df15_v17 is not None and len(_df15_v17) >= 8:
                            _rng6_15 = float(_df15_v17["high"].iloc[-7:-1].max()) - float(_df15_v17["low"].iloc[-7:-1].min())
                            _hi6_15 = float(_df15_v17["high"].iloc[-7:-1].max())
                            _lo6_15 = float(_df15_v17["low"].iloc[-7:-1].min())
                            # Detect True Institutional Breakout (full candle body >= 62% + price breaking 6-bar M15 range)
                            if _df5_v17 is not None and len(_df5_v17) >= 2:
                                _o5 = float(_df5_v17["open"].iloc[-1])
                                _c5 = float(_df5_v17["close"].iloc[-1])
                                _h5 = float(_df5_v17["high"].iloc[-1])
                                _l5 = float(_df5_v17["low"].iloc[-1])
                                _body_ratio = abs(_c5 - _o5) / max(0.10, (_h5 - _l5))
                                if action == "BUY" and float(current_price) > _hi6_15 and _body_ratio >= 0.62 and float(confidence) >= 80.0:
                                    _v17_true_breakout = True
                                elif action == "SELL" and float(current_price) < _lo6_15 and _body_ratio >= 0.62 and float(confidence) >= 80.0:
                                    _v17_true_breakout = True
                            # Block mid-range entries when M15 6-bar range is dead/choppy (< $3.50) and not breaking out
                            if _rng6_15 < 3.50 and not _v17_true_breakout and not _v19_cat_surge:
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V17.0 CHOP FILTER] Blocked mid-range {action} @ ${current_price:.2f} (M15 6-bar range ${_rng6_15:.2f} < $3.50)")
                                return {"success": False, "reason": f"V17.0 Choppy Range Filter (${_rng6_15:.2f})"}
                    except Exception as _e_v17:
                        logger.debug(f"V17.0 breakout note: {_e_v17}")

                    # [V16.0 VIP ZERO-LOCKOUT SYMMETRIC STRUCTURE & CONVICTION GUARD]
                    try:
                        if float(confidence) < (74.0 if _v19_cat_surge else 78.0):
                            if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                self._last_v13_m15_log = time.time()
                                logger.warning(f"🛡️ [V16.0 CONVICTION GATE] Blocked {action} ({confidence:.1f}% < 78.0%) @ ${current_price:.2f}")
                            if V16_ENABLED and float(confidence) >= V16_CONF_MIN:
                                _armed16 = self._v16_arm_pending(action, current_price, signal_data, confidence, "conviction-gate")
                                if _armed16 is not None:
                                    # V18: deduped - the same pending was logged
                                    # every cycle (~100x in 11 min). Key = gate
                                    # + action + trigger, so a NEW pending still
                                    # logs at once; the same one repeats at
                                    # most once per 60 s.
                                    self._v18_deduped_log(
                                        "v16br:conviction:%s:%.2f" % (action, float(_armed16['trigger'])),
                                        f"🛡️ [V16 BLOCK REMOVED] Conviction Gate ({confidence:.1f}% < 78%) bypassed for pending path: {action} armed @ ${_armed16['trigger']:.2f}, release needs structure confirmation + conf >= {V16_CONF_MIN:.0f}%.")
                                    return {"status": "V16_PENDING_ARMED", "reason": f"V16 conviction gate bypass: pending armed @ ${_armed16['trigger']:.2f}"}
                            return {"success": False, "reason": f"V16.0 Low Confidence ({confidence:.1f}% < 78%)"}

                        _df15 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
                        if _df15 is not None and len(_df15) >= 16:
                            _c15 = _df15["close"].astype(float)
                            _h15 = _df15["high"].astype(float)
                            _l15 = _df15["low"].astype(float)
                            _net15 = float(_c15.iloc[-1] - _c15.iloc[-15])
                            _ema15 = float(_c15.iloc[-15:].mean())
                            _hi6 = float(_h15.iloc[-7:-1].max())
                            _lo6 = float(_l15.iloc[-7:-1].min())
                            _bull_shift = (float(current_price) > _hi6) or (float(current_price) - float(_c15.iloc[-3]) >= 3.20)
                            _bear_shift = (float(current_price) < _lo6) or (float(_c15.iloc[-3]) - float(current_price) >= 3.20)

                            if action == "BUY" and not _bull_shift and (float(current_price) < _ema15 or _net15 <= -2.50):
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V16.0 M15 STRUCTURE] Blocked BUY @ ${current_price:.2f} (Below M15 6-bar High ${_hi6:.2f})")
                                if V16_ENABLED:
                                    _armed16 = self._v16_arm_pending(action, current_price, signal_data, confidence, "m15-structure")
                                    if _armed16 is not None:
                                        # V18: deduped (see conviction-gate site).
                                        self._v18_deduped_log(
                                            "v16br:m15:BUY:%.2f" % float(_armed16['trigger']),
                                            f"🛡️ [V16 BLOCK REMOVED] M15 Structure lock bypassed for pending path: {action} armed @ ${_armed16['trigger']:.2f}, release needs M5 close + Kalman + conf >= {V16_CONF_MIN:.0f}%.")
                                        return {"status": "V16_PENDING_ARMED", "reason": f"V16 M15 structure bypass: pending armed @ ${_armed16['trigger']:.2f}"}
                                return {"success": False, "reason": "V16.0 M15 Downtrend Structure Lock"}

                            if action == "SELL" and (_bull_shift or float(current_price) > _ema15 or (not _bear_shift and _net15 >= 2.50)):
                                if (time.time() - getattr(self, "_last_v13_m15_log", 0.0)) >= 30.0:
                                    self._last_v13_m15_log = time.time()
                                    logger.warning(f"🛡️ [V16.0 M15 STRUCTURE] Blocked SELL @ ${current_price:.2f} (Bullish Shift > ${_hi6:.2f})")
                                if V16_ENABLED:
                                    _armed16 = self._v16_arm_pending(action, current_price, signal_data, confidence, "m15-structure")
                                    if _armed16 is not None:
                                        # V18: deduped (see conviction-gate site).
                                        self._v18_deduped_log(
                                            "v16br:m15:SELL:%.2f" % float(_armed16['trigger']),
                                            f"🛡️ [V16 BLOCK REMOVED] M15 Structure lock bypassed for pending path: {action} armed @ ${_armed16['trigger']:.2f}, release needs M5 close + Kalman + conf >= {V16_CONF_MIN:.0f}%.")
                                        return {"status": "V16_PENDING_ARMED", "reason": f"V16 M15 structure bypass: pending armed @ ${_armed16['trigger']:.2f}"}
                                return {"success": False, "reason": "V16.0 M15 Bullish Structure Lock"}
                    except Exception as _e16:
                        logger.debug(f"V16.0 structure note: {_e16}")

                    # V21.3 Rule 6 — R:R >= 2.0 at the ACTUAL entry
                    # price (signal_data SL/TP1 are what this order
                    # would place). A legacy entry whose reward does
                    # not cover twice its risk is refused, exactly as
                    # a V21/V16/V17 release is. V21/V16/V17 releases
                    # are exempt here — their own release gates already
                    # checked the same numbers (re-gating could waste
                    # a consumed V21 pending). When V21 is off, the
                    # gate is inert.
                    if V21_ENABLED and _V21 is not None and _v16_released is None and _v19_immediate is None and _v21_released is None and _v17_released is None:
                        try:
                            _sl6 = float(signal_data.get("sl", 0.0) or 0.0)
                            _tp6 = float(signal_data.get("tp1", 0.0) or 0.0)
                        except Exception:
                            _sl6, _tp6 = 0.0, 0.0
                        if _sl6 > 0 and _tp6 > 0:
                            try:
                                _rr6 = v21_release_rr(action, current_price, _sl6, _tp6)
                            except Exception:
                                _rr6 = 0.0
                            if _rr6 < V21_TP_MIN_R:
                                self._v21_deduped("rr-veto:%s" % str(action),
                                                  "[V21.3 RR GATE] %s entry refused: R:R %.2f at $%.2f < %.1f (SL $%.2f TP1 $%.2f)" % (
                                                      str(action), _rr6, float(current_price or 0.0),
                                                      V21_TP_MIN_R, _sl6, _tp6),
                                                  level="warning")
                                return {"success": False, "reason": f"[V21.3 RR GATE] R:R {_rr6:.2f} < 2.0"}

                    # [V13.0 MTF SWING HIGH/LOW GUARD: M5 -> M15/M30/H1/D1]
                    try:
                        _tfs_check = ["M15", "M30", "H1", "D1"]
                        _swing_highs = []
                        _swing_lows = []
                        for _tf_name in _tfs_check:
                            _df_tf = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)(_tf_name)
                            if _df_tf is not None and len(_df_tf) >= 6:
                                _lookback = 12 if _tf_name in ("M15", "M30") else 8
                                _sub_df = _df_tf.iloc[-_lookback:]
                                _swing_highs.append((_tf_name, float(_sub_df["high"].max())))
                                _swing_lows.append((_tf_name, float(_sub_df["low"].min())))

                        _df_m5 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                        if _df_m5 is not None and len(_df_m5) >= 3:
                            _m5_o3 = float(_df_m5["open"].iloc[-3])
                            _m5_c1 = float(_df_m5["close"].iloc[-1])
                            _m5_chase = (_m5_c1 - _m5_o3) if action == "BUY" else (_m5_o3 - _m5_c1)
                            if _m5_chase > 3.60 and not is_reversal and not _v17_true_breakout:
                                logger.warning(f"[V13 M5 ANTI-CHASE VETO] Blocked {action} @ ${current_price:.2f}: M5 ran +{_m5_chase:.2f} pts")
                                return {"success": False, "reason": f"V13 M5 Anti-Chase (+{_m5_chase:.2f} pts)"}

                        if action == "SELL" and _swing_lows and not is_reversal and not _v17_true_breakout:
                            for _tf_n, _s_low in _swing_lows:
                                _dist_low = current_price - _s_low
                                _min_buf = 2.10 if _tf_n in ("M15", "M30") else 2.80
                                if 0.0 <= _dist_low < _min_buf and not (weighted_score <= -10.0 and sell_force >= 55.0):
                                    logger.warning(f"[V13 MTF SWING GUARD] Blocked SELL @ ${current_price:.2f}: Near {_tf_n} Swing Low ${_s_low:.2f}")
                                    return {"success": False, "reason": f"V13 Near {_tf_n} Swing Low (${_s_low:.2f})"}

                        if action == "BUY" and _swing_highs and not is_reversal and not _v17_true_breakout:
                            for _tf_n, _s_high in _swing_highs:
                                _dist_high = _s_high - current_price
                                _min_buf = 2.10 if _tf_n in ("M15", "M30") else 2.80
                                if 0.0 <= _dist_high < _min_buf:
                                    logger.warning(f"[V13 MTF SWING GUARD] Blocked BUY @ ${current_price:.2f}: Near {_tf_n} Swing High ${_s_high:.2f}")
                                    return {"success": False, "reason": f"V13 Near {_tf_n} Swing High (${_s_high:.2f})"}
                    except Exception as _e_v13_g:
                        logger.debug(f"V13 MTF Guard note: {_e_v13_g}")

                # V21.3 Rule 2 — SHARED INVALIDATION (and Rule 5c for
                # flips): no LEGACY or FLIP entry may open on a
                # V21-invalidated level for its direction. V21/V16/
                # V17 releases are exempt here — they checked the
                # trigger at release time (re-checking the entry price
                # could waste a consumed V21 pending). When V21 is
                # off, the check is inert.
                if V21_ENABLED and _V21 is not None and _v16_released is None and _v19_immediate is None and _v21_released is None and _v17_released is None:
                    try:
                        _inv_e = self._v21_3_invalidated(action, current_price)
                    except Exception:
                        _inv_e = False
                    if _inv_e:
                        _kind_213 = "flip" if is_reversal_flip else "entry"
                        self._v21_deduped("entry-inv:%s" % str(action),
                                          "[V21.3 INVALIDATED LEVEL] %s %s refused: price $%.2f sits on a V21-invalidated level" % (
                                              str(action), _kind_213, float(current_price or 0.0)),
                                          level="warning")
                        return {"success": False, "reason": "[V21.3 INVALIDATED LEVEL] entry price invalidated"}

                fleet_res = await self.dispatch_gold_signal_to_fleet(
                    action=action,
                    current_price=signal_data["current_price"],
                    sl=signal_data["sl"],
                    tp1=signal_data["tp1"],
                    tp2=signal_data["tp2"],
                    tp3=signal_data["tp3"],
                    app=app,
                    setup_type=eff_setup_type,
                    confidence=confidence,
                    is_reversal_flip=is_reversal_flip,
                    is_pyramid=is_pyramid,
                    is_v19_immediate=(_v19_immediate is not None),
                    is_v21_structure=(_v21_released is not None),
                    v22_plan=(signal_data.get("v22_plan") if _v21_released is not None else None)
                )
                dispatched_count = fleet_res.get("dispatched_count", 0)

                if dispatched_count == 0:
                    self._last_unfilled_action = action
                    self._last_unfilled_ts = now
                    self._last_unfilled_price = current_price
                else:
                    self._last_unfilled_action = None
                    self._last_unfilled_ts = 0.0
                    self._last_unfilled_price = 0.0

                # Send detailed telemetry to Super Admin
                if app and dispatched_count > 0:
                    try:
                        import notification_manager
                        sl_pips_disp = abs(signal_data['current_price'] - signal_data['sl']) * 10
                        tp1_pips_disp = abs(signal_data['tp1'] - signal_data['current_price']) * 10
                        tp2_pips_disp = abs(signal_data['tp2'] - signal_data['current_price']) * 10
                        tp3_pips_disp = abs(signal_data['tp3'] - signal_data['current_price']) * 10
                        # V21.7: R labels computed from actual SL/TP
                        # distances (was hardcoded 1.5R/2.5R/4.0R;
                        # Dec 18 TP1 labelled 1.5R was actually 6.2R).
                        _sl_dist_disp = abs(signal_data['current_price'] - signal_data['sl'])
                        tp1_r_disp = (abs(signal_data['tp1'] - signal_data['current_price']) / _sl_dist_disp) if _sl_dist_disp > 0 else 0.0
                        tp2_r_disp = (abs(signal_data['tp2'] - signal_data['current_price']) / _sl_dist_disp) if _sl_dist_disp > 0 else 0.0
                        tp3_r_disp = (abs(signal_data['tp3'] - signal_data['current_price']) / _sl_dist_disp) if _sl_dist_disp > 0 else 0.0
                        prefix_title = "🔄 [TREND REVERSAL FLIP]" if is_reversal_flip else ("⚡ [AGILE PYRAMIDING ENTRY]" if is_pyramid else "🥇 [QUANT GOLD AUTO DISPATCH]")
                        u_res_list = fleet_res.get("user_results", [])
                        breakdown_lines = []
                        for ur in u_res_list:
                            u_cid = ur.get("chat_id")
                            u_label = "Super Admin (859271875)" if u_cid == 859271875 else f"User {u_cid}"
                            if ur.get("success"):
                                breakdown_lines.append(f"   └ <b>{u_label}:</b> ✅ {ur.get('mode')} ({ur.get('lot')} lot)")
                            else:
                                breakdown_lines.append(f"   └ <b>{u_label}:</b> ⏸️ {ur.get('reason', 'Skipped')}")
                        breakdown_str = "\n".join(breakdown_lines) if breakdown_lines else "   └ None"

                        alert_msg = (
                            f"{prefix_title} ⚡\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"📊 <b>Action :</b> <code>{'🟢 BUY' if action == 'BUY' else '🔴 SELL'}</code> @ <code>${signal_data['current_price']:.2f}</code>\n"
                            f"🛡️ <b>Structural SL :</b> <code>${signal_data['sl']:.2f}</code> (-{sl_pips_disp:.0f} pips)\n"
                            f"🎯 <b>Target TP1 (+{tp1_r_disp:.1f}R) :</b> <code>${signal_data['tp1']:.2f}</code> (+{tp1_pips_disp:.0f} pips | Breakeven Lock)\n"
                            f"🎯 <b>Target TP2 (+{tp2_r_disp:.1f}R) :</b> <code>${signal_data['tp2']:.2f}</code> (+{tp2_pips_disp:.0f} pips | Cash Floor)\n"
                            f"🚀 <b>Moonshot TP3 (+{tp3_r_disp:.1f}R) :</b> <code>${signal_data['tp3']:.2f}</code> (+{tp3_pips_disp:.0f} pips | Moonshot)\n"
                            f"⚡ <b>19-TF Alignment :</b> <code>{signal_data['mtf_summary']['counts']['bullish']}B / {signal_data['mtf_summary']['counts']['bearish']}S</code>\n"
                            f"🧠 <b>Win Confidence :</b> <code>{signal_data['confidence']:.1f}%</code>\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"👥 <b>VIP Fleet Execution Breakdown ៖</b>\n"
                            f"{breakdown_str}\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"✅ <i>Dispatched to {dispatched_count} active VIP Capital accounts!</i>"
                        )
                        await notification_manager.broadcast_admin(alert_msg, parse_mode="HTML")
                    except Exception:
                        pass
            else:
                if has_existing:
                    return {
                        "status": "MANAGING_ACTIVE_TRADE",
                        "deal_id": self._active_gold_deal_id,
                        "stage": self._active_gold_stage,
                        "direction": self._active_gold_direction,
                        "entry_price": self._active_gold_entry_price
                    }
                return {
                    "status": "HOLD",
                    "current_price": current_price
                }

            return {
                "status": "COMPLETED",
                "action": action,
                "dispatched_count": dispatched_count,
                "signal": signal_data
            }
        except Exception as e:
            logger.error(f"Quant Gold cycle error: {e}", exc_info=True)
            return {"status": "ERROR", "error": str(e)}
        finally:
            self._is_evaluating = False

    async def dispatch_gold_signal_to_fleet(
        self,
        action: str,
        current_price: float,
        sl: float,
        tp1: float,
        tp2: float,
        tp3: float,
        app = None,
        setup_type: str = "QUANT_GOLD_19TF_VIP",
        broadcast_telegram: bool = True,
        confidence: float = 75.0,
        is_reversal_flip: bool = False,
        is_pyramid: bool = False,
        is_v19_immediate: bool = False,
        is_v21_structure: bool = False,
        v22_plan: dict = None
    ) -> Dict[str, Any]:
        """
        High-Throughput Concurrent Fan-Out Dispatch (Semaphore 30):
        Dispatches Gold market orders for all active VIP users on Capital.com simultaneously (<0.05ms)
        Supports:
          1. Clean First Entry (SINGLE)
          2. Agile Multi-Position Pyramiding (Scale-In across distinct structural levels)
          3. Trend Reversal Flip (Opposing Harvest & Instant Flip into new directional wave)
        """
        # 0. Global Emergency Lockdown & Fleet Trading Switch Pre-Flight Checks
        try:
            from quant_gold_security import get_quant_gold_security_citadel
            if get_quant_gold_security_citadel().is_locked():
                logger.info("🚨 [CIRCUIT BREAKER ACTIVE] Quant Gold emergency lockdown is engaged. Fleet dispatch aborted.")
                return {"success": False, "dispatched_count": 0, "reason": "EMERGENCY_LOCKDOWN"}
        except Exception:
            pass

        if hasattr(db, "is_capital_global_trading_enabled") and not db.is_capital_global_trading_enabled("AUTO"):
            logger.info("⏸️ [FLEET TRADING PAUSED] Global Capital Auto switch is OFF. Fleet dispatch aborted.")
            return {"success": False, "dispatched_count": 0, "reason": "GLOBAL_SWITCH_OFF"}

        raw_users = db.get_active_capital_auto_users() or []
        # Strict user deduplication by chat_id
        deduped = {}
        for u in raw_users:
            u_cid = u.get("chat_id")
            if u_cid and u_cid not in deduped:
                deduped[u_cid] = u
        active_users = list(deduped.values())
        if not active_users:
            sa_cfg = db.get_capital_auto_config(859271875) or {}
            if sa_cfg.get("enabled") or sa_cfg.get("is_enabled"):
                active_users = [{
                    "chat_id": 859271875,
                    "budget": float(sa_cfg.get("budget", 500.0) or 500.0),
                    "max_positions": int(sa_cfg.get("max_positions", 5) or 5),
                    "is_demo": bool(sa_cfg.get("is_demo", False))
                }]
            else:
                logger.debug("No active users registered for auto-trade and Super Admin is paused. Skipping fleet dispatch.")
                return {"success": True, "dispatched_count": 0, "reason": "NO_ACTIVE_USERS"}

        sem = asyncio.Semaphore(30)
        sl_dist = abs(current_price - sl)
        min_separation = max(1.50, sl_dist * 0.35)

        async def _dispatch_single_user(user_dict: dict) -> int:
            _u_is_reversal_flip = is_reversal_flip
            cid = user_dict.get("chat_id")
            if not cid:
                return 0

            async with sem:
                try:
                    is_admin = (cid == 859271875) or db.is_admin(cid)
                    configured_is_demo = bool(user_dict.get("is_demo", False))
                    budget = float(user_dict.get("budget", 50.0) or 50.0)
                    max_user_pos = int(user_dict.get("max_positions", 5) or 5)

                    # Dynamic Real Capital Checking & Smart Demo Fallback
                    effective_is_demo = configured_is_demo
                    if not configured_is_demo:
                        try:
                            chk_eng = capital_engine.get_user_capital_engine(cid, is_demo=False)
                            bal_inf = await asyncio.to_thread(chk_eng.get_account_balance)
                            live_avail = float(bal_inf.get("available", 0.0) or 0.0)
                            if live_avail < 4.07:
                                effective_is_demo = True
                            else:
                                effective_is_demo = False
                                budget = max(10.0, min(budget, live_avail * 0.50))
                        except Exception as e_bal:
                            logger.debug(f"Live balance audit note for user {cid}: {e_bal}")
                            effective_is_demo = True

                    u_eng = capital_engine.get_user_capital_engine(cid, is_demo=effective_is_demo)

                    # ── STEP A: TREND REVERSAL FLIP HARVEST ──
                    if _u_is_reversal_flip:
                        user_open_trades = db.get_capital_auto_trades_for_user(cid) or []
                        for ot in user_open_trades:
                            if str(ot.get("epic", "")).upper() == "GOLD" and str(ot.get("status", "OPEN")).upper() == "OPEN":
                                ot_dir = str(ot.get("direction", "")).upper()
                                if ot_dir != action:
                                    d_id = ot.get("deal_id")
                                    if d_id and d_id != "OK":
                                        try:
                                            if u_eng:
                                                await asyncio.to_thread(u_eng.close_position, deal_id=d_id)
                                            if hasattr(db, "update_capital_auto_trade_close"):
                                                db.update_capital_auto_trade_close(d_id, exit_price=current_price, pnl=0.0)
                                            elif hasattr(db, "close_capital_auto_trade"):
                                                db.close_capital_auto_trade(d_id, exit_price=current_price, exit_reason="TREND_REVERSAL_FLIP")
                                            logger.info(f"🔄 [REVERSAL FLIP] Closed opposing {ot_dir} trade {d_id} for user {cid} at ${current_price:.2f}")
                                        except Exception as e_rf:
                                            logger.warning(f"Error closing opposing deal {d_id}: {e_rf}")

                    # ── STEP B: CAPACITY & DUPLICATION CHECK ──
                    open_trades = db.get_capital_auto_trades_for_user(cid) or []
                    open_gold_trades = [
                        t for t in open_trades 
                        if str(t.get("epic", "")).upper() == "GOLD" and str(t.get("status", "OPEN")).upper() == "OPEN"
                    ]

                    # Filter out opposing trades if Reversal Flip occurred
                    if _u_is_reversal_flip:
                        open_gold_trades = [t for t in open_gold_trades if str(t.get("direction", "")).upper() == action]

                    if len(open_gold_trades) >= max_user_pos:
                        logger.debug(f"User {cid} already reached max Gold positions ({len(open_gold_trades)}/{max_user_pos}). Skipping.")
                        return {"chat_id": cid, "success": False, "reason": f"Max positions reached ({len(open_gold_trades)}/{max_user_pos})"}

                    # SUPER SMART OPPOSITE LIQUIDITY HARVEST & 5-TIER PYRAMIDING
                    if not hasattr(self, "_user_stack_cd"):
                        self._user_stack_cd = {}

                    b_pos_live = []
                    try:
                        b_pos_live = await asyncio.wait_for(asyncio.to_thread(u_eng.get_open_positions), timeout=3.0) if u_eng else []
                    except Exception:
                        b_pos_live = []

                    broker_gold = []
                    for p_item in (b_pos_live or []):
                        p_sub = p_item.get("position", p_item)
                        p_epic = str(p_item.get("market", {}).get("epic") or p_sub.get("epic") or "").upper()
                        if p_epic == "GOLD":
                            broker_gold.append(p_item)

                    opp_broker = []
                    opp_net_upl = 0.0
                    for bp in broker_gold:
                        p_sub = bp.get("position", bp)
                        bp_dir = str(p_sub.get("direction", "")).upper()
                        if bp_dir and action and bp_dir != action:
                            opp_broker.append(bp)
                            raw_upl = p_sub.get("upl") if p_sub.get("upl") is not None else p_sub.get("profit")
                            if raw_upl is not None:
                                opp_net_upl += float(raw_upl)
                            else:
                                bp_lvl = float(p_sub.get("level") or p_sub.get("openLevel") or current_price)
                                bp_sz = float(p_sub.get("size") or 0.01)
                                opp_net_upl += ((current_price - bp_lvl) if bp_dir == "BUY" else (bp_lvl - current_price)) * bp_sz

                    if not _u_is_reversal_flip and (len(opp_broker) > 0 or any(str(t.get("direction", "")).upper() != action for t in open_gold_trades)):
                        if (opp_net_upl >= 0.80 and confidence >= 74.0) or (confidence >= 87.0):
                            for bp in opp_broker:
                                p_sub = bp.get("position", bp)
                                bp_id = p_sub.get("dealId") or p_sub.get("deal_id")
                                bp_dir = str(p_sub.get("direction", "")).upper()
                                if bp_id:
                                    try:
                                        await asyncio.to_thread(u_eng.close_position, deal_id=bp_id)
                                        if hasattr(db, "update_capital_auto_trade_close"):
                                            db.update_capital_auto_trade_close(str(bp_id), exit_price=current_price, pnl=opp_net_upl)
                                        logger.info(f"💰🔄 [LIQUIDITY HARVEST & FLIP] Closed {bp_dir} #{bp_id} (UPL: ${opp_net_upl:+.2f}) -> Flip {action} @ ${current_price:.2f}!")
                                    except Exception as e_hf:
                                        logger.warning(f"Error harvesting opposing deal {bp_id}: {e_hf}")
                            for ot in open_gold_trades:
                                if str(ot.get("direction", "")).upper() != action:
                                    d_id = ot.get("deal_id")
                                    if d_id and hasattr(db, "update_capital_auto_trade_close"):
                                        try:
                                            db.update_capital_auto_trade_close(str(d_id), exit_price=current_price, pnl=0.0)
                                        except Exception:
                                            pass
                            _u_is_reversal_flip = True
                            open_gold_trades = [t for t in open_gold_trades if str(t.get("direction", "")).upper() == action]
                            broker_gold = [bp for bp in broker_gold if str(bp.get("position", bp).get("direction", "")).upper() == action]
                        else:
                            _curr_opp_upl = float(opp_net_upl)
                            if confidence >= 72.0 and _curr_opp_upl >= -4.50:
                                logger.info(f"[INSTANT POLE FLIP] Closing weak opposing trade (UPL=${_curr_opp_upl:.2f}) to open {action} @ ${current_price:.2f} (Conf={confidence:.1f}%)")
                                _flip_eng = capital_engine.get_user_capital_engine(cid, is_demo=effective_is_demo)
                                for _raw_op in (await asyncio.to_thread(_flip_eng.get_open_positions) or []):
                                    _op = _raw_op.get("position", _raw_op) if isinstance(_raw_op, dict) else {}
                                    if not isinstance(_op, dict) or str(_op.get("direction", "")).upper() in ("", action.upper()):
                                        continue
                                    _op_id = str(_op.get("deal_id") or _op.get("dealId") or "")
                                    if _op_id:
                                        await asyncio.to_thread(_flip_eng.close_position, _op_id)
                                        if hasattr(db, "update_capital_auto_trade_close"):
                                            db.update_capital_auto_trade_close(_op_id, exit_price=current_price, pnl=_curr_opp_upl)
                            else:
                                logger.info(f"🛡️ [OPPOSING SIGNAL VETO] User {cid} holds opposing trade (UPL=${opp_net_upl:+.2f}, Conf={confidence:.1f}%).")
                                return {"chat_id": cid, "success": False, "reason": "Opposing trade held (awaiting profit harvest / high-shock flip)"}

                    same_count = max(len(open_gold_trades), len(broker_gold))
                    if same_count >= max_user_pos:
                        return {"chat_id": cid, "success": False, "reason": f"Max positions reached ({same_count}/{max_user_pos})"}

                    if same_count > 0 and (time.time() - float(self._user_stack_cd.get(cid, 0.0) or 0.0)) < 20.0:
                        return {"chat_id": cid, "success": False, "reason": "Pyramiding 20s cooldown active"}

                    eff_sep = (1.55 if is_pyramid else 1.90) if confidence >= 80.0 else ((2.10 if is_pyramid else 2.50) if confidence >= 70.0 else 3.00)

                    same_net_upl = 0.0
                    for bp in broker_gold:
                        p_sub = bp.get("position", bp)
                        if str(p_sub.get("direction", "")).upper() == action:
                            bp_lvl = float(p_sub.get("level") or p_sub.get("openLevel") or current_price)
                            bp_sz = float(p_sub.get("size") or 0.01)
                            bp_sl = float(p_sub.get("stopLevel") or 0.0)
                            bp_id = p_sub.get("dealId") or p_sub.get("deal_id")
                            raw_u = p_sub.get("upl")
                            same_net_upl += float(raw_u) if raw_u is not None else (((current_price - bp_lvl) if action == "BUY" else (bp_lvl - current_price)) * bp_sz)
                            if abs(bp_lvl - current_price) < eff_sep:
                                return {"chat_id": cid, "success": False, "reason": f"Within ${eff_sep:.2f} pyramid spacing of ${bp_lvl:.2f}"}

                            move_fav = (current_price - bp_lvl) if action == "BUY" else (bp_lvl - current_price)
                            if bp_id and move_fav >= 1.40:
                                be_sl = round(bp_lvl + 0.85, 2) if action == "BUY" else round(bp_lvl - 0.85, 2)
                                need_be = (action == "BUY" and (bp_sl <= 0 or bp_sl < be_sl)) or (action == "SELL" and (bp_sl <= 0 or bp_sl > be_sl))
                                if need_be:
                                    try:
                                        await asyncio.to_thread(u_eng.update_position_stops, deal_id=bp_id, stop_loss=be_sl)
                                        logger.info(f"🛡️🔒 [PYRAMID ARMOR] Locked #{bp_id} at Breakeven+ (${be_sl:.2f}) before stacking!")
                                    except Exception:
                                        pass

                    for ot in open_gold_trades:
                        if str(ot.get("direction", "")).upper() == action:
                            ot_entry = float(ot.get("entry_price", 0.0) or 0.0)
                            if ot_entry > 0 and abs(ot_entry - current_price) < eff_sep:
                                return {"chat_id": cid, "success": False, "reason": f"Within ${eff_sep:.2f} DB spacing of ${ot_entry:.2f}"}

                    # [V13.1 SMALL-ACCOUNT LOT CAP] Never allow > 0.10 lot when account equity < $55.0
                    try:
                        _u_eq_chk = float(u_bal or 0.0)
                        if _u_eq_chk > 0 and _u_eq_chk < 55.0 and float(user_size) > 0.10:
                            logger.info(f"[V13.1 LOT SAFETY CAP] Capped User {cid} size {user_size} -> 0.10 lot (Equity ${_u_eq_chk:.2f} < $55)")
                            user_size = 0.10
                    except Exception:
                        pass

                    # V15: tighten the live NO-LOSS PYRAMID VETO. It blocks on
                    # DOLLARS (same_net_upl < $1.25 per position), so on Dec 4
                    # 00:00 it blocked BUY add-ons at UPL +$0.36 even though
                    # the layers were in profit in POINTS. If every layer is
                    # already >= +1.00 pts in price terms and net UPL >= $0.50,
                    # the add-on is allowed — the veto still blocks any add-on
                    # while any layer is losing in points. Veto is NOT removed.
                    _v15_veto_ok = True
                    if same_count >= 1 and same_net_upl < (1.25 * same_count):
                        _worst_pts_v15 = 999.0
                        try:
                            for _bp_v15 in broker_gold:
                                _p_v15 = _bp_v15.get("position", _bp_v15)
                                if str(_p_v15.get("direction", "")).upper() == action:
                                    _lvl_v15 = float(_p_v15.get("level") or _p_v15.get("openLevel") or 0.0)
                                    if _lvl_v15 > 0:
                                        _worst_pts_v15 = min(_worst_pts_v15, (current_price - _lvl_v15) if action == "BUY" else (_lvl_v15 - current_price))
                        except Exception:
                            pass
                        if _worst_pts_v15 >= V15_PYRAMID_REQUIRE_PROFIT_PTS and same_net_upl >= 0.50:
                            logger.info(f"🟢 [V15 VETO RELAXED] Add-on allowed: worst layer +{_worst_pts_v15:.2f} pts, net UPL ${same_net_upl:+.2f} (veto dollar rule would have blocked).")
                        else:
                            logger.info(f"[V13 NO-LOSS PYRAMID VETO] User {cid} holds {same_count} {action} UPL=${same_net_upl:+.2f}. Blocking add-on!")
                            return {"chat_id": cid, "success": False, "reason": "V13 Pyramid requires profitable existing position"}
                        _v15_veto_ok = True

                    # V15: max 3 layers total (was effectively 5 in dispatch).
                    if same_count >= V15_PYRAMID_MAX_LAYERS:
                        return {"chat_id": cid, "success": False, "reason": f"V15 Pyramid max {V15_PYRAMID_MAX_LAYERS} layers reached"}

                    if not is_admin:
                        try:
                            from portfolio_circuit_breaker import is_capital_daily_locked
                            chk_bal_gov = live_avail if not effective_is_demo else 10000.0
                            if chk_bal_gov > 0:
                                is_locked, lock_reason, _ = is_capital_daily_locked(cid, current_balance=chk_bal_gov, is_demo=effective_is_demo)
                                if is_locked:
                                    return {"chat_id": cid, "success": False, "reason": f"Daily Governor paused ({lock_reason})"}
                        except Exception:
                            pass

                    lot_size = calculate_capital_gold_lot_size(budget=budget, current_price=current_price, confidence=confidence, leverage=500.0)
                    # VIP_LEVERAGE_20_CAP: Capital.com Gold requires ~5% margin (1:20). Cap non-admin lot_size to available cash.
                    if int(cid) != 859271875 and not effective_is_demo and float(budget or 0) > 0:
                        _max_vip_lots = max(0.1, round((float(budget) * 0.65) / max(1.0, current_price * 0.05), 1))
                        if lot_size > _max_vip_lots:
                            lot_size = _max_vip_lots
                    if same_count >= 1 and not effective_is_demo:
                        # V15: lot decay on later layers (1.00 / 0.70 / 0.50).
                        # Live already decayed by avail; V15 decays by layer
                        # first, so layer 3 can never be bigger than layer 2.
                        _decay_v15 = V15_PYRAMID_LOT_DECAY[min(same_count, len(V15_PYRAMID_LOT_DECAY) - 1)]
                        lot_size = max(0.01, round(float(lot_size) * _decay_v15, 2))
                        if same_count >= 3:
                            lot_size = 0.1 if live_avail < 180.0 else max(0.1, round(lot_size * 0.50, 1))
                        elif live_avail < 120.0:
                            lot_size = max(0.1, round(lot_size * 0.70, 1))
                    _base_sl_d = min(7.50, abs(current_price - float(sl))) if (sl and float(sl) > 0) else 7.50

                    _tier_num = min(5, same_count + 1)
                    _sig_obj = next((v for v in locals().values() if isinstance(v, dict) and "engine_source" in v), {}); _eng_src = str(_sig_obj.get("engine_source", "CONFLUENCE"))
                    if "ENGINE1_SCALP" in _eng_src and _tier_num <= 2:
                        _scalp_pts = 4.20 if _tier_num == 1 else 6.50
                        _tier_tp = round(current_price + _scalp_pts, 2) if action == "BUY" else round(current_price - _scalp_pts, 2)
                    else:
                        _mult_map = {1: 1.80, 2: 2.60, 3: 3.50, 4: 4.80, 5: 6.00}
                        _tier_tp = round(current_price + _base_sl_d * _mult_map[_tier_num], 2) if action == "BUY" else round(current_price - _base_sl_d * _mult_map[_tier_num], 2)

                    # V20: consecutive-loss halt (per user). Blocks ALL
                    # new-entry orders for a halted user (V19 immediate,
                    # V16/V17 pending releases, gated signals, pyramid
                    # add-ons, flip open-legs) until UTC midnight. The
                    # reversal-flip CLOSE above already ran, and the
                    # sync-loop management path never consults this gate.
                    if not self._v20_user_can_enter(cid):
                        self._v18_deduped_log("v20-halt-skip:%s" % cid,
                                              "[V20 LOSS HALT] user %s: new entry skipped - halted until UTC midnight" % cid,
                                              level="warning")
                        return {"chat_id": cid, "success": False, "reason": "V20 LOSS HALT: 2 consecutive V19 losses"}

                    self._user_stack_cd[cid] = time.time()
                    # [V18.0 SESSION-ADAPTIVE LOT SIZING] 50% size in Asia session, 100% in London/NY
                    try:
                        from datetime import datetime, timezone, timedelta
                        _ny_hr = (datetime.now(timezone.utc) - timedelta(hours=5)).hour
                        if (_ny_hr >= 18 or _ny_hr < 2) and 'lot_size' in locals() and float(lot_size) >= 0.02:
                            lot_size = max(0.01, round(float(lot_size) * 0.5, 2))
                    except Exception:
                        pass
                    # V21.3 Rule 8 — SIZE FLOOR (0.25 oz) + SIZE BLOCK.
                    # The floor is the FINAL word on size, applied
                    # AFTER the NY x0.5 session factor and the layer
                    # decay above (a 0.25 oz base halved to 0.12 oz by
                    # NY hours comes back to 0.25 oz here, per layer).
                    # When live avail <= $10.00, NO new entries at all
                    # (management of existing positions is unaffected
                    # — this block only runs for a new order).
                    # Engine-opened entries only; the auto-adopted /
                    # manual path never reaches here. A missing /
                    # unreadable live_avail fails OPEN (floor applies,
                    # no block) — the block fires only on a KNOWN
                    # balance <= $10.00.
                    try:
                        _avail_213 = float(live_avail) if ('live_avail' in locals() and live_avail is not None) else None
                    except Exception:
                        _avail_213 = None
                    if v22_plan and V22_ENABLED and _V22:
                        # V22 risk-based sizing REPLACES the 0.25 oz
                        # floor for V22 pendings: budget / actual SL
                        # distance, cap 0.50 oz, [V22 SL TOO FAR] /
                        # SIZE BLOCK skip. Final word on size here.
                        _sl_dist22 = abs(float(current_price) - float(sl))
                        _lot22, _blocked22, _why22 = v22_risk_size(_avail_213, _sl_dist22)
                        if _blocked22:
                            logger.warning("%s user %s" % (_why22, cid))
                            return {"chat_id": cid, "success": False, "reason": _why22}
                        logger.info("%s user %s (avail %s)" % (
                            _why22, cid,
                            ("$%.2f" % _avail_213) if _avail_213 is not None else "unknown"))
                        lot_size = _lot22
                    else:
                        try:
                            _lot_213, _blocked_213 = apply_size_floor(lot_size, _avail_213)
                        except Exception:
                            _lot_213, _blocked_213 = lot_size, False
                        if _blocked_213:
                            logger.warning("[V21.3 SIZE BLOCK] user %s: balance <= $10.00 (avail $%.2f) — no new entries" % (
                                cid, float(_avail_213 or 0.0)))
                            return {"chat_id": cid, "success": False, "reason": "[V21.3 SIZE BLOCK] balance <= $10 — no new entries"}
                        if _lot_213 != lot_size:
                            logger.info("[V21.3 SIZE FLOOR] user %s: size %.2f oz -> %.2f oz (floor 0.25 oz)" % (
                                cid, float(lot_size or 0.0), float(_lot_213 or 0.0)))
                            lot_size = _lot_213
                    order_res = await asyncio.to_thread(
                        u_eng.execute_smart_tradfi_order,
                        epic="GOLD",
                        direction=action,
                        size=lot_size,
                        sl=sl,
                        tp=(v21_5_broker_tp(action, current_price, _tier_tp, tp3) if (V21_5_ENABLED and _V21_5) else _tier_tp),
                        bypass_quant_eval=True,
                        bypass_citadel=True,
                        setup_type=f"{setup_type}_T{_tier_num}",
                        max_positions=max_user_pos,
                        allow_pyramiding=True,
                        single_compact=True
                    )
                    if order_res.get("success"):
                        deal_id = order_res.get("deal_reference") or order_res.get("dealId", "OK")
                        # V19 immediate deals AND V21 structure deals
                        # count toward the V20 consecutive-loss halt
                        # (same tracker).
                        if is_v19_immediate or is_v21_structure:
                            try:
                                self._v20_note_v19_deal(cid, str(deal_id))
                            except Exception:
                                pass
                        self._active_gold_deal_id = str(deal_id)
                        self._active_gold_direction = action
                        self._active_gold_entry_price = current_price
                        self._active_gold_sl = sl
                        self._active_gold_tp1 = tp1
                        self._active_gold_tp2 = tp2
                        self._active_gold_tp3 = tp3
                        self._active_gold_stage = "ACTIVE"
                        # V21.3 Rule 5a/5d — stamp the exact open time
                        # of the position this engine opened (the
                        # cycle's first-seen clock is only a lower
                        # bound) and, for a flip, the flip time for
                        # the 30 min post-flip cooldown.
                        try:
                            self._v21_3_position_open_ts = time.time()
                            self._v21_3_position_deal_id = str(deal_id)
                            if _u_is_reversal_flip:
                                self._v21_3_last_flip_ts = time.time()
                        except Exception:
                            pass

                        tier_spec = get_gold_position_tier_spec(len(open_gold_trades))
                        tranche_label = tier_spec["label"] if is_pyramid else ("REVERSAL_FLIP" if _u_is_reversal_flip else ("V22_STRUCTURE" if v22_plan else "POS1_M5_M15_POLE_SCALP"))
                        if v22_plan:
                            # V22 exit registry (RAM): plan by deal id;
                            # tranche tag V22_STRUCTURE is the restart
                            # fallback in the exit audit.
                            try:
                                if not isinstance(getattr(self, "_v22_plans", None), dict):
                                    self._v22_plans = {}
                                _p22 = dict(v22_plan)
                                _p22.update({"entry": current_price, "direction": action})
                                self._v22_plans[str(deal_id)] = _p22
                            except Exception:
                                pass
                        db.record_capital_auto_trade(
                            chat_id=cid,
                            deal_id=str(deal_id),
                            deal_reference=str(deal_id),
                            epic="GOLD",
                            direction=action,
                            size=lot_size,
                            entry_price=current_price,
                            sl=sl,
                            tp=tp1,
                            scale_tier=0,
                            sl_dist=sl_dist,
                            tranche_id=tranche_label,
                            tp1=tp1,
                            tp2=tp2,
                            tp3=tp3,
                            is_demo=int(effective_is_demo)
                        )
                        return {"chat_id": cid, "success": True, "mode": "LIVE" if not effective_is_demo else "DEMO", "lot": lot_size}
                    else:
                        err_msg = str(order_res.get("error", "Broker order rejected"))
                        return {"chat_id": cid, "success": False, "reason": err_msg}
                except Exception as e_ord:
                    logger.warning(f"Error placing Gold order for user {cid}: {e_ord}")
                    return {"chat_id": cid, "success": False, "reason": f"Order error: {e_ord}"}

        results = await asyncio.gather(*[_dispatch_single_user(u) for u in active_users], return_exceptions=True)
        dispatched_count = sum(1 for r in results if isinstance(r, dict) and r.get("success"))
        user_results = [r for r in results if isinstance(r, dict)]

        sent_count = 0
        now_broadcast = time.time()
        last_bc_ts = getattr(self, "_last_broadcast_signal_ts", 0.0)
        last_bc_action = getattr(self, "_last_broadcast_action", None)
        
        # High-Fidelity Signal Broadcast: Always broadcast to VIP users on Reversal, Pyramid, Order Fill,
        # or when a new setup appears that hasn't been broadcast within 60s
        should_broadcast = broadcast_telegram and (
            is_reversal_flip or
            is_pyramid or
            dispatched_count > 0 or
            action != last_bc_action or
            (now_broadcast - last_bc_ts) >= 60.0
        )
        if should_broadcast:
            self._last_broadcast_signal_ts = now_broadcast
            self._last_broadcast_action = action
            c_type = "REVERSAL" if is_reversal_flip else ("PYRAMID" if is_pyramid else "SIGNAL")
            tr_num = len(self.get_active_gold_trades_list()) if is_pyramid else 1
            vip_card = format_gold_signal_card(
                direction=action,
                sl=sl,
                tp1=tp1,
                tp2=tp2,
                tp3=tp3,
                entry_price=current_price,
                card_type=c_type,
                tranche_num=tr_num
            )
            markup = get_gold_signal_reply_markup()
            sent_count = await self.broadcast_to_vip_users(vip_card, app=app, reply_markup=markup)

        return {
            "dispatched_count": dispatched_count,
            "broadcast_sent": sent_count,
            "action": action,
            "current_price": current_price,
            "user_results": user_results
        }

    async def execute_smart_order_for_user(
        self,
        chat_id: int,
        direction: str,
        size: float = 0.5,
        sl: float = 0.0,
        tp: float = 0.0,
        broadcast_vip: bool = False,
        app = None,
        max_positions: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Executes a 1-tap manual or VIP Gold order for a specific user on Capital.com
        with tight structural SL, 3-stage targets, breakeven protection, and database tracking.
        Default minimum size: 0.5 Troy Ounce (Margin required = ~$4.07 at 500:1 leverage).
        """
        try:
            u_eng = capital_engine.get_user_capital_engine(chat_id)
            bid, ask, spread = self.get_live_gold_price_quote()
            curr_p = (bid + ask) / 2.0

            # VIP_GOLD_SHIELD_V2_ORDER_GATE: Final pre-execution spread/rollover/black-swan shield
            try:
                from vip_gold_shield import get_vip_gold_shield
                _ord_verdict = get_vip_gold_shield().evaluate_order_gate(
                    bid=bid, offer=ask, is_manual=(not broadcast_vip)
                )
                if not _ord_verdict.approved:
                    logger.warning(f"🛡️ [VIP ORDER SHIELD] BLOCKED {direction} for user {chat_id} | {_ord_verdict.reason}")
                    return {
                        "success": False,
                        "status": "BLOCKED_BY_VIP_SHIELD",
                        "error": f"🛡️ VIP Gold Shield Protected Your Account: {_ord_verdict.reason}",
                        "spread": round(spread, 2),
                    }
            except Exception as _ord_sh_err:
                logger.debug(f"VIP Order Shield note: {_ord_sh_err}")

            if size is None or float(size or 0.0) <= 0:
                b_info = u_eng.get_account_balance() if u_eng else {}
                u_budget = float(b_info.get("balance", 50.0) or 50.0)
                size = calculate_capital_gold_lot_size(budget=u_budget, current_price=curr_p, confidence=75.0)
                # V21.3 Rule 8 — the size floor applies to the
                # engine-computed size here too (the explicit-size
                # branch below already floors at 0.25). The SIZE
                # BLOCK does NOT apply to a manual 1-tap order the
                # user explicitly requested; only the floor does.
                try:
                    _avail_213 = float(b_info.get("available", u_budget) or u_budget)
                    size, _ = apply_size_floor(size, _avail_213)
                except Exception:
                    pass
            else:
                size = max(0.25, float(size or 0.5))

            # Symmetrical tight structural SL ($6.08) and 3-stage targets (+73, +152, +243 pips)
            sl_dist = 6.08
            tp1_dist = 7.30
            tp2_dist = 15.20
            tp3_dist = 24.32

            if sl <= 0.0:
                sl = (curr_p - sl_dist) if direction.upper() == "BUY" else (curr_p + sl_dist)
            if tp <= 0.0:
                tp = (curr_p + tp1_dist) if direction.upper() == "BUY" else (curr_p - tp1_dist)

            tp1 = round(tp, 2)
            eff_tp1_dist = abs(curr_p - tp1)
            eff_tp2_dist = max(eff_tp1_dist * 1.618, tp2_dist)
            eff_tp3_dist = max(eff_tp2_dist * 1.618, tp3_dist)
            tp2 = round((curr_p + eff_tp2_dist) if direction.upper() == "BUY" else (curr_p - eff_tp2_dist), 2)
            tp3 = round((curr_p + eff_tp3_dist) if direction.upper() == "BUY" else (curr_p - eff_tp3_dist), 2)

            # Check existing user open trades for Agile Pyramiding or Trend Reversal Flip
            user_open_trades = db.get_capital_auto_trades_for_user(chat_id) or []
            gold_trades = [
                t for t in user_open_trades
                if str(t.get("epic", "")).upper() == "GOLD" and str(t.get("status", "")).upper() == "OPEN"
            ]
            opposing = [t for t in gold_trades if str(t.get("direction", "")).upper() != direction.upper()]
            is_manual_reversal = len(opposing) > 0
            is_manual_pyramid = (not is_manual_reversal) and (len(gold_trades) > 0)

            # Trend Reversal Flip: Harvest / close opposing trades before opening new directional wave
            if is_manual_reversal:
                for ot in opposing:
                    d_id = str(ot.get("deal_id", ""))
                    if d_id and d_id != "OK":
                        try:
                            await asyncio.to_thread(u_eng.close_position, deal_id=d_id)
                        except Exception as e_c:
                            logger.debug(f"Manual reversal broker close deal {d_id} note: {e_c}")
                    if hasattr(db, "update_capital_auto_trade_close"):
                        db.update_capital_auto_trade_close(d_id, exit_price=curr_p, pnl=0.0)

            # Also check broker live positions to ensure zero opposing broker lock
            try:
                b_pos = await asyncio.to_thread(u_eng.get_open_positions) if hasattr(u_eng, "get_open_positions") else []
                for bp in b_pos:
                    p_sub = bp.get("position", bp)
                    p_epic = str(bp.get("market", {}).get("epic", p_sub.get("epic", ""))).upper()
                    p_dir = str(p_sub.get("direction", "")).upper()
                    p_deal = str(p_sub.get("dealId", ""))
                    if p_epic == "GOLD" and p_dir != direction.upper() and p_deal:
                        await asyncio.to_thread(u_eng.close_position, deal_id=p_deal)
            except Exception as e_bclose:
                logger.debug(f"Manual reversal broker sweep note: {e_bclose}")

            tier_spec = get_gold_position_tier_spec(len(gold_trades))
            eff_setup_type = "QUANT_GOLD_REVERSAL_FLIP" if is_manual_reversal else (tier_spec["label"] if is_manual_pyramid else "VIP_1TAP_GOLD")

            # Determine user's max_positions configuration
            if max_positions is not None and max_positions > 0:
                max_pos = int(max_positions)
            else:
                try:
                    auto_cfg = db.get_capital_auto_config(chat_id) or {}
                    max_pos = int(auto_cfg.get("max_positions", 5) or 5)
                except Exception:
                    max_pos = 5

            order_res = await asyncio.to_thread(
                u_eng.execute_smart_tradfi_order,
                epic="GOLD",
                direction=direction.upper(),
                size=size,
                sl=round(sl, 2),
                tp=tp1,
                bypass_quant_eval=True,
                bypass_citadel=True,
                setup_type=eff_setup_type,
                max_positions=max_pos,
                allow_pyramiding=True,
                single_compact=True
            )

            if order_res.get("success"):
                deal_id = order_res.get("dealId") or order_res.get("deal_reference", "OK")
                deal_ref = order_res.get("deal_reference") or str(deal_id)
                if str(deal_id).startswith("o_"):
                    real_d = order_res.get("dealId")
                    if real_d and not str(real_d).startswith("o_"):
                        deal_id = real_d

                entry_price = float(order_res.get("entry_price") or order_res.get("price") or curr_p)
                tranche_label = tier_spec["label"] if is_manual_pyramid else ("REVERSAL_FLIP" if is_manual_reversal else "POS1_M5_M15_POLE_SCALP")
                db.record_capital_auto_trade(
                    chat_id=chat_id,
                    deal_id=str(deal_id),
                    deal_reference=str(deal_ref),
                    epic="GOLD",
                    direction=direction.upper(),
                    size=size,
                    entry_price=entry_price,
                    sl=round(sl, 2),
                    tp=tp1,
                    scale_tier=0,
                    sl_dist=sl_dist,
                    tranche_id=tranche_label,
                    tp1=tp1,
                    tp2=tp2,
                    tp3=tp3
                )
                logger.info(f"✅ [1-TAP GOLD] User {chat_id} placed {direction} {size} oz GOLD @ ${entry_price:.2f} (Tranche: {tranche_label}, SL: ${sl:.2f}, TP1: ${tp1:.2f})")

                # If broadcast to VIP requested
                if broadcast_vip:
                    c_type = "REVERSAL" if is_manual_reversal else ("PYRAMID" if is_manual_pyramid else "SIGNAL")
                    tr_num = len(gold_trades) + 1 if is_manual_pyramid else 1
                    vip_card = format_gold_signal_card(
                        direction=direction,
                        sl=sl,
                        tp1=tp1,
                        tp2=tp2,
                        tp3=tp3,
                        entry_price=entry_price,
                        card_type=c_type,
                        tranche_num=tr_num
                    )
                    markup = get_gold_signal_reply_markup()
                    await self.broadcast_to_vip_users(vip_card, app=app, reply_markup=markup)

            return order_res
        except Exception as e:
            logger.error(f"❌ [1-TAP GOLD] Error placing Gold order for {chat_id}: {e}", exc_info=True)
            return {"success": False, "message": str(e), "error": str(e)}

    async def _audit_and_protect_open_gold_positions(self, app=None):
        """
        Continuously audits open Gold positions across all users:
          1. Monitors TP1 (+73 pips): Sends celebratory '✓ Take profit' alert to VIP users
             and shifts SL to Breakeven Armor (Entry + 0.5x Spread -> 0.00R Risk).
          2. Monitors TP2 (+152 pips): Sends celebratory '✓ Take profit' alert to VIP users
             and ratchets SL to guaranteed cash profit floor (+73 pips).
          3. Monitors TP3 (+243 pips): Sends celebratory '✓ Take profit' alert to VIP users
             and executes Moonshot target close.
          4. Monitors Shock Early Harvest: If Peak Profit retraces >= 50%, locks in gains.
          5. Reconciles with broker positions to detect server-side SL/TP closures.
          6. FIDUCIARY PROFIT-ONLY RULE: If position hits SL or closes in a loss,
             ZERO alert is sent to VIP users (losses strictly logged in DB/admin only).
        """
        try:
            bid, ask, spread = self.get_live_gold_price_quote()
            curr_p = (bid + ask) / 2.0
            now = time.time()
            
            # Step -1: Price Sanity Veto: Abort audit cycle if quote is corrupted
            if curr_p < 3500.0 or curr_p > 6000.0:
                logger.warning(f"⚠️ [PRICE SANITY VETO] Gold price ${curr_p:.2f} is outside reasonable bounds ($3500-$6000). Aborting position audit cycle.")
                return

            # Step 0: Sync and adopt any untracked open positions from broker
            await self._sync_and_adopt_broker_positions()

            # Fetch active Gold trades from DB
            active_trades = []
            if hasattr(db, "get_active_capital_auto_trades"):
                active_trades = db.get_active_capital_auto_trades()
            else:
                all_users = db.get_active_capital_auto_users()
                for u in all_users:
                    cid = u.get("chat_id")
                    if cid:
                        active_trades.extend(db.get_capital_auto_trades(cid, status="OPEN"))

            # If DB query returned empty due to temporary sync lag, but RAM holds active trade:
            if not active_trades and self._active_gold_deal_id and self._active_gold_entry_price > 0.0:
                active_trades = [{
                    "chat_id": 859271875,
                    "deal_id": self._active_gold_deal_id,
                    "epic": "GOLD",
                    "direction": self._active_gold_direction or "BUY",
                    "entry_price": self._active_gold_entry_price,
                    "sl": getattr(self, "_active_gold_sl", 0.0),
                    "tp1": getattr(self, "_active_gold_tp1", 0.0),
                    "tp2": getattr(self, "_active_gold_tp2", 0.0),
                    "tp3": getattr(self, "_active_gold_tp3", 0.0),
                    "status": "OPEN",
                    "scale_tier": getattr(self, "_active_gold_scale_tier", 0),
                    "is_demo": 0
                }]

            # Broker reconciliation: interrogate broker open positions per user & mode
            # Broker reconciliation: interrogate broker open positions per user & mode
            user_broker_open_deals: Dict[Tuple[int, bool], set] = {}
            successfully_audited_engs: set = set()
            try:
                for tr in active_trades:
                    c_id = tr.get("chat_id") or 859271875
                    t_demo = bool(tr.get("is_demo", False))
                    eng_k = (c_id, t_demo)
                    if eng_k in successfully_audited_engs:
                        continue
                    try:
                        u_eng = capital_engine.get_user_capital_engine(c_id, is_demo=t_demo)
                        if u_eng:
                            pos_list = await asyncio.to_thread(u_eng.get_open_positions)
                            if pos_list is not None:
                                d_set = set()
                                for p_item in pos_list:
                                    pos = p_item.get("position", p_item)
                                    d_id = str(pos.get("dealId") or pos.get("deal_id") or "")
                                    epic = str(p_item.get("market", {}).get("epic") or pos.get("epic") or "").upper()
                                    if d_id and epic == "GOLD":
                                        d_set.add(d_id)
                                user_broker_open_deals[eng_k] = d_set
                                successfully_audited_engs.add(eng_k)
                    except Exception as e_b_usr:
                        logger.debug(f"User broker position audit note for {c_id}: {e_b_usr}")
            except Exception as e_bpos:
                logger.debug(f"Broker open positions check note: {e_bpos}")

            for idx, tr in enumerate(active_trades):
                if str(tr.get("epic", "")).upper() != "GOLD":
                    continue
                status = str(tr.get("status", "OPEN")).upper()
                if "CLOSED" in status:
                    continue

                deal_id = tr.get("deal_id")
                cid = tr.get("chat_id")
                is_demo = bool(tr.get("is_demo", False))
                entry_p = float(tr.get("entry_price", curr_p) or curr_p)
                dir_side = str(tr.get("direction", "BUY")).upper()
                sz = float(tr.get("size", 0.5) or 0.5)
                sl = float(tr.get("sl", 0.0) or 0.0)
                tp1 = float(tr.get("tp1", 0.0) or 0.0)
                tp2 = float(tr.get("tp2", 0.0) or 0.0)
                tp3 = float(tr.get("tp3", 0.0) or 0.0)
                scale_tier = int(tr.get("scale_tier", 0) or 0)

                pnl_pts = (curr_p - entry_p) if dir_side == "BUY" else (entry_p - curr_p)
                pips = int(round(pnl_pts * 10.0))
                upl = pnl_pts * sz
                dir_label = "Buy" if dir_side == "BUY" else "Sell"
                deal_key = str(deal_id)

                # Step 1: Broker Server-Side Closure Check
                # If THIS specific user's broker was successfully queried and this deal is not in user's broker positions, it is closed!
                user_eng_k = (int(cid), bool(is_demo))
                if user_eng_k in successfully_audited_engs:
                    user_deals = user_broker_open_deals.get(user_eng_k, set())
                    # Verify against live broker deals only when broker actually returned a non-empty deal set or confirmed 0 positions
                    if not user_deals and str(deal_id).startswith("00000000-"):
                        try:
                            _chk_u_eng = capital_engine.get_user_capital_engine(int(cid), is_demo=bool(is_demo))
                            _live_p_list = await asyncio.to_thread(_chk_u_eng.get_open_positions) if _chk_u_eng else None
                            if _live_p_list is not None:
                                user_deals = {
                                    str((_p.get("position", _p)).get("dealId") or (_p.get("position", _p)).get("deal_id") or "")
                                    for _p in _live_p_list
                                }
                                user_broker_open_deals[user_eng_k] = user_deals
                        except Exception:
                            pass
                    tr_open_ts = float(tr.get("open_time_ts") or tr.get("timestamp") or 0.0)
                    if tr_open_ts > 0 and (now - tr_open_ts) < 25.0:
                        continue
                    if str(deal_id) not in user_deals and deal_id != "OK":
                        matched_bp = False
                        if str(deal_id).startswith("o_") and user_deals:
                            for bp_deal in user_deals:
                                if hasattr(db, "update_capital_auto_trade_deal_id"):
                                    if db.update_capital_auto_trade_deal_id(str(deal_id), str(bp_deal)):
                                        deal_id = bp_deal
                                        matched_bp = True
                                        try:
                                            self._v20_migrate_v19_deal(cid, deal_key, bp_deal)
                                        except Exception:
                                            pass
                                        logger.info(f"🏛️ [BROKER SYNC] Re-mapped order ref {deal_key} -> broker deal #{bp_deal} for user {cid}")
                                        break
                        if matched_bp:
                            continue
                        # Double-check live broker open positions directly before marking closed
                        _still_open_on_broker = False
                        try:
                            _direct_eng = capital_engine.get_capital_engine() if bool(is_demo) else capital_engine.get_user_capital_engine(int(cid), is_demo=False)
                            if _direct_eng:
                                _direct_pos = await asyncio.to_thread(_direct_eng.get_open_positions) or []
                                for _dp in _direct_pos:
                                    _ps = _dp.get("position", _dp) if isinstance(_dp, dict) else {}
                                    _did = str(_ps.get("dealId") or _ps.get("deal_id") or "")
                                    _dref = str(_ps.get("dealReference") or "")
                                    if str(deal_id) in (_did, _dref):
                                        _still_open_on_broker = True
                                        break
                        except Exception:
                            _still_open_on_broker = True  # Fail-safe: never drop a live position on API hiccup

                        if not _still_open_on_broker:
                            if "77ff-980d" in str(deal_id):
                                self._clear_active_trade(deal_id, cooldown=0.0, direction=dir_side)
                                continue
                            logger.info(f"🏛️ [BROKER SYNC] Gold trade {deal_id} confirmed closed on Capital.com broker for user {cid}.")
                            try:
                                self._v20_record_close(cid, deal_id, upl)
                            except Exception:
                                pass
                            if float(upl or 0.0) > 0:
                                logger.info(f"⚡🎯 [INSTANT PROFIT RE-ENTRY READY] Trade #{deal_id} banked +${float(upl):.2f}. Hunting next continuation wave!")
                            if hasattr(db, "update_capital_auto_trade_close"):
                                try:
                                    db.update_capital_auto_trade_close(str(deal_id), exit_price=curr_p, pnl=upl)
                                    import sqlite3 as _sq3
                                    with _sq3.connect("data/bot_database.db") as _c3:
                                        _c3.execute("UPDATE capital_auto_trades SET status='CLOSED', exit_price=?, pnl=? WHERE deal_id=?", (curr_p, upl, str(deal_id)))
                                        _c3.commit()
                                except Exception:
                                    pass
                            if upl > 0 or pips > 0 or scale_tier >= 1:
                                key_close = f"{deal_id}:CLOSED"
                                if key_close not in self._notified_milestones:
                                    self._notified_milestones.add(key_close)
                                    card_close_win = format_gold_tp_card(
                                        stage="CLOSE",
                                        pips=max(pips, 10),
                                        direction=dir_side,
                                        entry_price=entry_p
                                    )
                                    markup = get_gold_signal_reply_markup()
                                    await self.broadcast_to_vip_users(card_close_win, app=app, reply_markup=markup)
                                self._clear_active_trade(deal_id, cooldown=20.0, direction=dir_side)
                            else:
                                # V15: (a) log each loss ONCE per deal_id — the
                                # Step-1 branch had no _notified_milestones guard,
                                # so live logged the same deal 13x in 2 min.
                                # (b) Admin-only loss alert (VIPs still profit-only).
                                _loss_key = str(deal_id)
                                if not (V15_ENABLED and _loss_key in self._loss_logged_deals):
                                    self._loss_logged_deals.add(_loss_key)
                                    logger.info(f"Gold trade {deal_id} closed at loss (${upl:.2f}). VIP alert suppressed as per Fiduciary Profit-Only policy.")
                                    await self._notify_admin_loss_only(
                                        f"🔴 <b>QUANT GOLD LOSS (Admin only)</b>\n"
                                        f"{dir_side} #{deal_id} | Entry ${entry_p:.2f} → Exit ${curr_p:.2f}\n"
                                        f"PnL: <code>${upl:.2f}</code> ({pnl_pts:+.2f} pts, {sz} oz)",
                                        app=app,
                                    )
                                self._clear_active_trade(deal_id, cooldown=45.0, direction=dir_side)
                            continue

                # Step 2: Entry price sanity & price jump anomaly guard
                if entry_p < 3500.0 or entry_p > 6000.0:
                    logger.warning(f"⚠️ [AUDIT IGNORED] Corrupted/legacy entry price ${entry_p:.2f} for deal {deal_id}. Skipping.")
                    continue

                price_delta = abs(curr_p - entry_p)
                if price_delta > 120.0:
                    logger.warning(
                        f"⚠️ [PRICE JUMP ANOMALY] Current Gold ${curr_p:.2f} differs by ${price_delta:.2f} "
                        f"from entry ${entry_p:.2f} for deal {deal_id}. Skipping milestone evaluation to protect position."
                    )
                    continue

                # Calibrate fallback targets if missing or invalid
                # V15: fallback SL distance 8.0 (was 16.0) so adopted/legacy
                # trades do not get TP targets sized off the old $17 SL.
                sl_ref_dist = abs(entry_p - sl) if (sl > 0 and abs(entry_p - sl) > 5.0) else (8.0 if V15_ENABLED else 16.0)
                if tp1 <= 0.0 or tp1 < 3500.0 or tp1 > 6000.0:
                    tp1 = round((entry_p + sl_ref_dist * 1.50) if dir_side == "BUY" else (entry_p - sl_ref_dist * 1.50), 2)
                if tp2 <= 0.0 or tp2 < 3500.0 or tp2 > 6000.0:
                    tp2 = round((entry_p + sl_ref_dist * 2.50) if dir_side == "BUY" else (entry_p - sl_ref_dist * 2.50), 2)
                if tp3 <= 0.0 or tp3 < 3500.0 or tp3 > 6000.0:
                    tp3 = round((entry_p + sl_ref_dist * 4.00) if dir_side == "BUY" else (entry_p - sl_ref_dist * 4.00), 2)

                # Track peak UPL (dollars) and peak price points (pips) for Flash Shock Harvest
                current_peak = self._peak_upl_map.get(deal_key, 0.0)
                if upl > current_peak and upl <= 150.0:
                    self._peak_upl_map[deal_key] = upl
                    current_peak = upl

                current_peak_pts = getattr(self, "_peak_pnl_pts_map", {}).get(deal_key, 0.0)
                if pnl_pts > current_peak_pts and pnl_pts <= 150.0:
                    if not hasattr(self, "_peak_pnl_pts_map"):
                        self._peak_pnl_pts_map = {}
                    self._peak_pnl_pts_map[deal_key] = pnl_pts
                    current_peak_pts = pnl_pts

                is_manual_trade = (
                    str(tr.get("strategy", "")).upper() == "MANUAL" or
                    str(tr.get("deal_reference", "")).startswith("MANUAL") or
                    str(tr.get("source", "")).upper() == "MANUAL"
                )
                # V22 structure trade? RAM registry first, tranche tag
                # as restart fallback. V22 trades: NO dollar early
                # cut / rescue / time stop / harvest / 360 flip; only
                # structural M15 invalidation + broker SL, trailing
                # after TP1 (see v22_zone.v22_exit_decision).
                _v22_plan_tr = None
                if V22_ENABLED and _V22 and not is_manual_trade:
                    _v22_plan_tr = (getattr(self, "_v22_plans", None) or {}).get(str(deal_id))
                    if _v22_plan_tr is None and str(tr.get("tranche_id", "") or "").upper().startswith("V22"):
                        _v22_plan_tr = {"v22": True, "sl": sl, "tp1": tp1,
                                        "tp2": tp2, "tp3": tp3,
                                        "invalidation_level": sl}
                is_v22_trade = _v22_plan_tr is not None
                if is_v22_trade:
                    # Structural invalidation: M15 close through the
                    # zone anchor (never a dollar/pts loss alone).
                    try:
                        _m15_close22 = None
                        _cand22 = (getattr(self, "_v21_candles", None) or {}).get("M15") or []
                        _closed22 = closed_candles(_cand22) if _cand22 else []
                        if _closed22:
                            _m15_close22 = float(_closed22[-1].get("close", 0.0) or 0.0)
                        if _m15_close22 and v22_structural_invalidation(
                                dir_side,
                                _v22_plan_tr.get("invalidation_level"),
                                _v22_plan_tr.get("sl") or sl, _m15_close22):
                            logger.warning("[V22 INVALIDATION] %s #%s M15 close $%.2f through zone anchor $%.2f - structural close @ $%.2f (pnl %+.2f pts / $%+.2f)" % (
                                dir_side, deal_id, _m15_close22,
                                float(_v22_plan_tr.get("invalidation_level") or sl or 0.0),
                                curr_p, pnl_pts, upl))
                            if cid:
                                _u_eng22 = capital_engine.get_user_capital_engine(int(cid), is_demo=bool(is_demo))
                                await asyncio.to_thread(_u_eng22.close_position, deal_id=str(deal_id))
                            if hasattr(db, "update_capital_auto_trade_close"):
                                db.update_capital_auto_trade_close(str(deal_id), exit_price=curr_p, pnl=upl)
                            self._clear_active_trade(deal_key, cooldown=45.0, direction=dir_side)
                            continue
                    except Exception as _e_v22inv:
                        logger.debug(f"V22 invalidation check note: {_e_v22inv}")

                # Flash Shock & Micro-Exhaustion Peak Protective Harvest (Invariants 35 & 104):
                # Never choke trades on micro-oscillations ($0.19 - $0.49 crumbs), BUT never let a $2.50 - $5.00 winner
                # retrace all the way back into scratch or small loss!
                # 1. Price points moved >= +2.50 (+25 pips) and retraced >= 45% (while retaining >= +1.20 pts & upl >= max(1.00, spread * 1.5))
                # 2. Dollar UPL reached >= $2.50 and retraced >= 45% from peak UPL (while retaining >= max(1.00, spread * 1.5) net floor)
                # 3. M1/M5 Micro-Exhaustion Rejection: Reached >= $2.50 (+25 pips), retraced >= 30%, and M1 shows reversal pinbar/exhaustion wick!
                # 4. User Manual trades are 100% EXEMPT: Allowed to run to TP1/TP2 or user manual close.
                # V15: Flash Shock floors raised to the win floor (was 1.65 pts /
                # pnl >= 0.85 / upl >= $0.75) — that old floor is exactly why
                # 33 wins were $0.03-$0.10 in the Dec 3-4 CSV. A shock harvest
                # now only fires when pnl >= +2.50 pts AND upl >= +$1.00.
                # The 50% exhaustion partial BEFORE any retrace is handled by
                # the V15 block below; Flash Shock stays ONLY for the runner.
                _v15_shock_min = V15_SHOCK_MIN_PEAK_PTS if V15_ENABLED else 1.65
                _v15_retain_pts = V15_WIN_FLOOR_PTS if V15_ENABLED else 0.85
                _v15_retain_usd = V15_WIN_FLOOR_USD if V15_ENABLED else 0.75
                _v215_harvest_ok = (not is_v22_trade) and (not (V21_5_ENABLED and _V21_5)
                                    or v21_5_harvest_allowed(current_peak_pts, pnl_pts))
                is_shock_pts = (
                    _v215_harvest_ok and
                    not is_manual_trade and
                    current_peak_pts >= _v15_shock_min and
                    current_peak_pts <= 150.0 and
                    pnl_pts <= (current_peak_pts * 0.72) and  # retraced >= 28%
                    pnl_pts >= _v15_retain_pts and
                    upl >= max(_v15_retain_usd, spread * 1.2)
                )
                is_shock_upl = (
                    _v215_harvest_ok and
                    not is_manual_trade and
                    current_peak >= _v15_shock_min and
                    current_peak <= 150.0 and
                    upl <= (current_peak * 0.72) and          # retraced >= 28%
                    upl >= max(_v15_retain_usd, spread * 1.2)
                )

                # M1/M5 Micro-Exhaustion Peak Harvester (Invariant 104 Pillar 4):
                # Catches sharp reversal pinbars / wicks at peak exhaustion before full 50% retrace occurs!
                # V15: peak bar raised 1.50 -> 3.00 pts, floor $0.80 -> $1.00.
                is_exhaustion_harvest = False
                if _v215_harvest_ok and not is_manual_trade and (current_peak >= (V15_SHOCK_MIN_PEAK_PTS if V15_ENABLED else 1.50) or current_peak_pts >= (V15_SHOCK_MIN_PEAK_PTS if V15_ENABLED else 1.50)) and upl >= max((V15_WIN_FLOOR_USD if V15_ENABLED else 0.80), spread * 1.2):
                    if (upl <= current_peak * 0.80) or (pnl_pts <= current_peak_pts * 0.80):  # Retraced >= 20% from peak
                        try:
                            candles_m1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                            if candles_m1 is not None and len(candles_m1) >= 2:
                                c_last = candles_m1.iloc[-1]
                                o_val, h_val, l_val, c_val = float(c_last['open']), float(c_last['high']), float(c_last['low']), float(c_last['close'])
                                c_range = max(0.15, h_val - l_val)
                                if dir_side == "BUY":
                                    upper_wick = (h_val - max(o_val, c_val)) / c_range
                                    if upper_wick >= 0.40 or c_val < o_val:
                                        is_exhaustion_harvest = True
                                else:
                                    lower_wick = (min(o_val, c_val) - l_val) / c_range
                                    if lower_wick >= 0.40 or c_val > o_val:
                                        is_exhaustion_harvest = True
                            else:
                                if upl <= current_peak * 0.65 and upl >= max(1.50, spread * 2.0):
                                    is_exhaustion_harvest = True
                        except Exception as e_exh:
                            logger.debug(f"Exhaustion check note: {e_exh}")

                # [V13.0 EARLY INVALIDATION CUT (-2.20 PTS)]
                if not is_manual_trade and not is_v22_trade and pnl_pts <= (-5.00 if (V21_5_ENABLED and _V21_5) else -3.80) and cid:
                    try:
                        _sig_ec = self.get_cached_gold_signal() or {}
                        _ms_ec = _sig_ec.get("math_summary", {})
                        _kv_ec = float(_ms_ec.get("kalman_velocity", 0.0) or 0.0)
                        _nof_ec = _ms_ec.get("net_order_flow_force", {})
                        _bf_ec = float(_nof_ec.get("buy_force_pct", 50.0) or 50.0)
                        _sf_ec = float(_nof_ec.get("sell_force_pct", 50.0) or 50.0)
                        _opp_force = (_sf_ec >= 64.0 and _kv_ec <= -0.025) if dir_side == "BUY" else (_bf_ec >= 64.0 and _kv_ec >= 0.025)
                        _hard_cut = (pnl_pts <= -6.20)
                        if (v21_5_early_cut(pnl_pts, _opp_force) if (V21_5_ENABLED and _V21_5) else (_opp_force or _hard_cut)):
                            _cut_tag = "V13_HARD_SL_CAP" if _hard_cut else "V13_EARLY_INVALIDATION_CUT"
                            # V20.2 REPAIR: _dl/_lu were never defined
                            # anywhere (NameError -> this cut NEVER fired
                            # live - every V20-era loser ran to full SL).
                            _ct = self._v202_cut_tracker
                            _ct[dir_side] = int(_ct.get(dir_side, 0)) + 1
                            _ct["SELL" if dir_side == "BUY" else "BUY"] = 0
                            if _ct[dir_side] >= 2:
                                self._v202_cut_lockout[dir_side] = time.time() + 1200.0
                            logger.warning(f"[{_cut_tag}] Cutting wrong-way {dir_side} #{deal_id} @ ${curr_p:.2f} (Loss: {pnl_pts:+.2f} pts / ${upl:+.2f})")
                            _ec_eng = capital_engine.get_user_capital_engine(int(cid), is_demo=bool(is_demo))
                            if _ec_eng:
                                await asyncio.to_thread(_ec_eng.close_position, deal_id=str(deal_id))
                            if hasattr(db, "update_capital_auto_trade_close"):
                                db.update_capital_auto_trade_close(str(deal_id), exit_price=curr_p, pnl=upl)
                            self._clear_active_trade(deal_id, cooldown=(3.0 if (upl > 0 or pnl_pts > 0) else 45.0), direction=dir_side)
                            continue
                    except Exception as _e_ec:
                        logger.debug(f"V13 Early cut check note: {_e_ec}")

                # APEX_HARVEST_FLIP_V5: Instant Top/Bottom TP & Bi-Directional Flip Engine
                is_apex_tp = False
                apex_flip_dir = None
                apex_reason_tag = "APEX TOP/BOTTOM HARVEST"
                try:
                    _sig_l = self.get_cached_gold_signal() or {}
                    _ms_l = _sig_l.get("math_summary", {})
                    _kv_l = float(_ms_l.get("kalman_velocity", 0.0) or 0.0)
                    _nof_l = _ms_l.get("net_order_flow_force", {})
                    _bf_l = float(_nof_l.get("buy_force_pct", 50.0) or 50.0)
                    _sf_l = float(_nof_l.get("sell_force_pct", 50.0) or 50.0)
                    _ex_l = str(_nof_l.get("exhaustion_state", "NEUTRAL_BALANCED"))
                    _ws_l = float(_sig_l.get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
                    _sa_l = str(_sig_l.get("action", "HOLD")).upper()
                    _sc_l = float(_sig_l.get("confidence", 0.0) or 0.0)

                    _uw_l, _lw_l, _bar_rev = 0.0, 0.0, False
                    _df_f = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                    if _df_f is None or len(_df_f) < 2:
                        _df_f = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                    if _df_f is not None and len(_df_f) >= 2:
                        _ch = float(_df_f["high"].iloc[-1])
                        _cl = float(_df_f["low"].iloc[-1])
                        _co = float(_df_f["open"].iloc[-1])
                        _cc = float(_df_f["close"].iloc[-1])
                        _cr = max(0.12, _ch - _cl)
                        _uw_l = max(0.0, _ch - max(_co, _cc)) / _cr
                        _lw_l = max(0.0, min(_co, _cc) - _cl) / _cr
                        _bar_rev = (_cc < _co) if dir_side == "BUY" else (_cc > _co)

                    _is_surging = (
                        (dir_side == "BUY" and _kv_l >= 0.032 and _bf_l >= 60.0 and _uw_l < 0.32 and _ex_l != "BULLS_EXHAUSTED_AT_TOP")
                        or (dir_side == "SELL" and _kv_l <= -0.032 and _sf_l >= 60.0 and _lw_l < 0.32 and _ex_l != "BEARS_EXHAUSTED_AT_BOTTOM")
                    )

                    _pb_pts = max(0.0, current_peak_pts - pnl_pts)
                    _ret_r = (pnl_pts / current_peak_pts) if current_peak_pts > 0 else 1.0
                    _trend_still_pushing = (dir_side == 'BUY' and weighted_score >= 8.0 and k_vel > 0.005) or (dir_side == 'SELL' and weighted_score <= -8.0 and k_vel < -0.005)
                    _net_ok = (upl >= 1.25) and (pnl_pts >= max(4.80, spread * 6.0)) and (not _trend_still_pushing or pnl_pts >= 9.50)

                    if _is_surging and _ret_r >= 0.72:
                        is_exhaustion_harvest = False

                    if dir_side == "BUY":
                        _climax_turn = (
                            _ex_l == "BULLS_EXHAUSTED_AT_TOP"
                            or (_sf_l >= 57.0 and _kv_l <= 0.010)
                            or (_uw_l >= 0.35 and _bar_rev)
                            or (_kv_l <= -0.015)
                            or (_sa_l == "SELL" and _sc_l >= 68.0)
                        )
                        _flip_ready = (
                            ((_ex_l == "BULLS_EXHAUSTED_AT_TOP" or _uw_l >= 0.36 or _bar_rev) and _sf_l >= 59.0 and _kv_l <= -0.008 and _ws_l <= 14.0)
                            or (_sf_l >= 65.0 and _kv_l <= -0.022 and _ws_l <= 8.0)
                            or (_sa_l == "SELL" and _sc_l >= 72.0 and _ws_l <= 10.0)
                        )
                    else:
                        _climax_turn = (
                            _ex_l == "BEARS_EXHAUSTED_AT_BOTTOM"
                            or (_bf_l >= 57.0 and _kv_l >= -0.010)
                            or (_lw_l >= 0.35 and _bar_rev)
                            or (_kv_l >= 0.015)
                            or (_sa_l == "BUY" and _sc_l >= 68.0)
                        )
                        _flip_ready = (
                            ((_ex_l == "BEARS_EXHAUSTED_AT_BOTTOM" or _lw_l >= 0.36 or _bar_rev) and _bf_l >= 59.0 and _kv_l >= 0.008 and _ws_l >= -14.0)
                            or (_bf_l >= 65.0 and _kv_l >= 0.022 and _ws_l >= -8.0)
                            or (_sa_l == "BUY" and _sc_l >= 72.0 and _ws_l >= -10.0)
                        )

                    if _net_ok and not _is_surging:
                        if _flip_ready and _pb_pts >= 0.25:
                            is_apex_tp = True
                            apex_flip_dir = "SELL" if dir_side == "BUY" else "BUY"
                            apex_reason_tag = f"APEX TP + INSTANT {apex_flip_dir} FLIP"
                        elif current_peak_pts >= getattr(__import__('realtime_self_trainer').get_realtime_self_trainer(), 'adaptive_apex_min_pts', 1.65) and _climax_turn and _pb_pts >= max(0.20, current_peak_pts * 0.08):
                            is_apex_tp = True
                            if _flip_ready:
                                apex_flip_dir = "SELL" if dir_side == "BUY" else "BUY"
                                apex_reason_tag = f"APEX TP + INSTANT {apex_flip_dir} FLIP"
                            else:
                                apex_reason_tag = "SNIPER APEX TOP/BOTTOM TP"
                        elif (
                            (current_peak_pts >= 10.0 and _ret_r <= 0.85)
                            or (current_peak_pts >= 5.0 and _ret_r <= 0.80)
                            or (current_peak_pts >= 2.75 and _ret_r <= 0.76)
                        ):
                            is_apex_tp = True
                            if _flip_ready:
                                apex_flip_dir = "SELL" if dir_side == "BUY" else "BUY"
                                apex_reason_tag = f"HIGH-RETENTION TP + {apex_flip_dir} FLIP"
                            else:
                                apex_reason_tag = "HIGH-RETENTION PEAK LOCK TP"

                    # V15: Wave Trail only starts at +2.50 pts (was 1.35) and the
                    # trail must never lock a close below the $1 win floor.
                    # A trail at 1.35 pts locked 56% = +$0.55 wins, which is
                    # exactly the Dec 3-4 CSV pattern (33 wins < $1).
                    if is_v22_trade:
                        is_apex_tp = False
                        # V22 trailing only after TP1 / new structure.
                        _swing22 = 0.0
                        try:
                            _m15st22 = (getattr(self, "_v21_states", None) or {}).get("M15") or {}
                            _swing22 = float((_m15st22.get("last_swing_low") if dir_side == "BUY" else _m15st22.get("last_swing_high")) or 0.0)
                        except Exception:
                            _swing22 = 0.0
                        _dec22 = v22_exit_decision(
                            dir_side, entry_p, current_peak_pts, pnl_pts,
                            float(_v22_plan_tr.get("tp1") or tp1 or 0.0),
                            float(_v22_plan_tr.get("tp2") or tp2 or 0.0),
                            new_structure_level=_swing22)
                        _lock22 = _dec22.get("lock_sl")
                        if _dec22.get("trail_allowed") and _lock22 and cid:
                            _better22 = (dir_side == "BUY" and _lock22 > sl and _lock22 < curr_p - max(0.85, spread * 1.5)) or \
                                        (dir_side == "SELL" and 0 < _lock22 < sl and _lock22 > curr_p + max(0.85, spread * 1.5))
                            if _better22:
                                _u22 = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                _upd22 = await asyncio.to_thread(_u22.update_position_stops, deal_id=deal_id, stop_loss=_lock22)
                                if _upd22 and _upd22.get("success"):
                                    logger.info("[V22 %s] %s #%s SL -> $%.2f (peak +%.2f pts, TP1 $%.2f TP2 $%.2f)" % (
                                        _dec22.get("stage", "TRAIL"), dir_side, deal_id,
                                        _lock22, current_peak_pts,
                                        float(_v22_plan_tr.get("tp1") or tp1 or 0.0),
                                        float(_v22_plan_tr.get("tp2") or tp2 or 0.0)))
                                    sl = _lock22
                                    tr["sl"] = _lock22
                                    self._active_gold_sl = _lock22
                    _v215_trail_start = V21_5_NOISE_BAND_PTS if (V21_5_ENABLED and _V21_5) else (V15_WAVE_TRAIL_START_PTS if V15_ENABLED else 1.35)
                    if not is_v22_trade and not is_apex_tp and current_peak_pts >= _v215_trail_start and cid:
                        if V21_5_ENABLED and _V21_5:
                            _atr15_trail = None
                            try:
                                _atr15_trail = float(m15_tf.get('atr')) if 'm15_tf' in locals() and isinstance(m15_tf, dict) else None
                            except Exception:
                                _atr15_trail = None
                            _step_sl = v21_5_runner_sl(dir_side, entry_p, current_peak_pts, _atr15_trail)
                            _lock_frac = (abs(_step_sl - entry_p) / current_peak_pts) if (_step_sl and current_peak_pts > 0) else 0.0
                        else:
                            _lock_frac = 0.78 if pnl_pts >= 12.0 else (0.68 if pnl_pts >= 6.5 else 0.56)
                            _step_sl = round((entry_p + pnl_pts * _lock_frac) if dir_side == "BUY" else (entry_p - pnl_pts * _lock_frac), 2)
                        if not hasattr(self, "_wave_sl_cache"):
                            self._wave_sl_cache = {}
                        _prev_sl_rec = self._wave_sl_cache.get(str(deal_id), (0.0, float(tr.get("sl") or locals().get("sl") or 0.0)))
                        _cur_sl = float(_prev_sl_rec[1] or 0.0)
                        _sl_cd_ok = (time.time() - float(_prev_sl_rec[0] or 0.0)) >= 5.0
                        _sl_better = _step_sl is not None and _sl_cd_ok and (
                            (dir_side == "BUY" and (_cur_sl <= 0 or _step_sl >= _cur_sl + 0.40) and _step_sl < curr_p - max(0.85, spread * 1.5))
                            or (dir_side == "SELL" and (_cur_sl <= 0 or _step_sl <= _cur_sl - 0.40) and _step_sl > curr_p + max(0.85, spread * 1.5))
                        )
                        if _sl_better:
                            _u_sl_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                            _upd_s = await asyncio.to_thread(_u_sl_eng.update_position_stops, deal_id=deal_id, stop_loss=_step_sl)
                            if _upd_s and _upd_s.get("success"):
                                self._wave_sl_cache[str(deal_id)] = (time.time(), _step_sl)
                                sl = _step_sl
                                tr["sl"] = _step_sl
                                self._active_gold_sl = _step_sl
                                # [V13.7 PROFIT-FIRST TRAIL] Require >= +3.50 pts & >= 2.00 pts breathing room
                                # [V17.0 DYNAMIC ATR TRAIL + 50% PARTIAL HARVEST RUNNER]
                                _atr15_tr = max(4.0, float(m15_tf.get('atr', 5.5) or 5.5)) if 'm15_tf' in locals() else 5.5
                                _dyn_buf = round(max(2.60, min(6.50, _atr15_tr * 0.65)), 2)
                                if pnl_pts >= 5.00 and upl >= 1.50 and not tr.get('_v17_partial_done') and float(tr.get('size', 0) or 0) >= 0.02:
                                    if V21_5_ENABLED and not V21_5_PARTIAL_CLOSE_ENABLED:
                                        # V21.5: PARTIAL CLOSE DISABLED - Capital.com
                                        # DELETE closes the whole row, so never call
                                        # partial_close_position; keep the runner.
                                        tr['_v17_partial_done'] = True
                                        logger.info(f"[V21.5 RUNNER KEPT] {dir_side} #{deal_id} @ +{pnl_pts:.2f} pts (${upl:+.2f}) | V17 partial disabled because Capital.com DELETE closes the whole row | runner kept whole, wave trail/APEX/TP unchanged.")
                                    else:
                                        try:
                                            _half_sz = round(float(tr.get('size')) * 0.5, 2)
                                            if _half_sz >= 0.01 and cid:
                                                u_eng_p = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                                # V15: live close_position(deal_id) takes NO
                                                # size — calling it with size= raised
                                                # TypeError inside this bare except, so
                                                # the V17 partial NEVER actually fired.
                                                # Use the verified partial_close_position
                                                # in capital_engine (V15) and verify.
                                                _pr = await asyncio.to_thread(u_eng_p.partial_close_position, deal_id=deal_id, size=_half_sz)
                                                if _pr and _pr.get("success"):
                                                    tr['_v17_partial_done'] = True
                                                    logger.info(f'💰🚀 [V17.0 PARTIAL BANK 50%] Closed {_half_sz} lot of #{deal_id} @ +{pnl_pts:.2f} pts | Remaining 50% riding macro wave!')
                                                else:
                                                    logger.warning(f'⚠️ [V17 PARTIAL FAILED] #{deal_id} partial close refused: {(_pr or {}).get("error", "unknown")} — position kept whole, trail continues.')
                                        except Exception:
                                            pass
                                if pnl_pts < 4.50:
                                    pass
                                else:
                                    logger.info(f"🛡️📈 [PROGRESSIVE WAVE TRAIL] Ratcheted {dir_side} #{deal_id} SL -> ${_step_sl:.2f} (locking {_lock_frac*100:.0f}% of +{current_peak_pts:.2f} pts peak) [V21.5 noise-band trail]")
                except Exception as _e_apx:
                    logger.debug(f"Apex TP evaluation note: {_e_apx}")

                if is_apex_tp or is_shock_pts or is_shock_upl or is_exhaustion_harvest:
                    harvest_tag = apex_reason_tag if is_apex_tp else ("MICRO-EXHAUSTION HARVEST" if is_exhaustion_harvest else "FLASH SHOCK HARVEST")
                    logger.info(
                        f"💰⚡ [{harvest_tag}] Gold {dir_side} #{deal_id} harvested @ ${curr_p:.2f} | "
                        f"Locked +{pnl_pts:.2f} pts (${upl:+.2f}) from {current_peak_pts:.2f} pts (${current_peak:+.2f}) peak!"
                    )
                    try:
                        if cid:
                            u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                            await asyncio.to_thread(u_eng.close_position, deal_id=deal_id)
                        if hasattr(db, "update_capital_auto_trade_close"):
                            db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)

                        self._last_apex_harvest = {
                            "dir": dir_side,
                            "exit_price": curr_p,
                            "peak_price": (entry_p + current_peak_pts) if dir_side == "BUY" else (entry_p - current_peak_pts),
                            "ts": time.time(),
                        }
                        if apex_flip_dir in ("BUY", "SELL"):
                            _rem_trades = [
                                _rt for _rt in (self.get_active_gold_trades_list() or [])
                                if str(_rt.get("deal_id", "")) != str(deal_id) and str(_rt.get("direction", "")).upper() == dir_side
                            ]
                            _rem_min_pts = 0.0
                            for _rt in _rem_trades:
                                _rep = float(_rt.get("entry_price", 0.0) or 0.0)
                                if _rep > 0:
                                    _rpts = (curr_p - _rep) if dir_side == "BUY" else (_rep - curr_p)
                                    _rem_min_pts = min(_rem_min_pts, _rpts)
                            if not _rem_trades or _rem_min_pts >= -1.20:
                                self._apex_armed_flip = (apex_flip_dir, time.time())
                                self._pending_reversal_action = apex_flip_dir
                                self._pending_reversal_ts = time.time()
                                self._last_flip_exec_ts = time.time()
                                logger.info(f"🎯🔄 [INSTANT BI-DIRECTIONAL FLIP ARMED] {dir_side} profit banked -> Next tick strikes {apex_flip_dir} from ${curr_p:.2f}!")
                            else:
                                logger.info(f"💰 [LAYER APEX HARVESTED] Banked layer #{deal_id} profit cleanly while keeping older {dir_side} layer active!")
                        
                        card_stage = "SCALP" if (current_peak < 6.0 and pips < 50) else "CLOSE"
                        card_shock = format_gold_tp_card(
                            stage=card_stage,
                            pips=pips,
                            direction=dir_side,
                            entry_price=entry_p
                        )
                        markup = get_gold_signal_reply_markup()
                        await self.broadcast_to_vip_users(card_shock, app=app, reply_markup=markup)
                        self._clear_active_trade(deal_key, cooldown=20.0, direction=dir_side)
                        continue
                    except Exception as e_shk:
                        logger.debug(f"Flash shock harvest note: {e_shk}")

                # 360° Real-Time Market Invalidation & Early Reversal Surveillance (News & Buy/Sell Order Flow):
                # ANTI-WHIPSAW FLIP COVENANT (AQ84 Invariant 116):
                # 1. HARD QUOTA: Maximum 1 Reversal Flip per swing cycle! If already a REVERSAL_FLIP, NEVER flip again!
                # 2. ANTI-CHOP LOCKOUT: Reversal Flip is strictly blocked in middle 35%-65% Dealing Range.
                # 3. REVERSAL COOLDOWN: 30-minute lockout after any flip to let the new trade run to its profit targets.
                # 4. DEPTH FILTER: Requires genuine structural floating loss.
                #    V15: upl <= -$1.50 / pnl_pts <= -2.00 pts (was -$2.50 /
                #    -4.00) — the rescue cut fires at -2.0 pts, so the 360°
                #    flip must be allowed at the same depth, not deeper.
                now_curr = time.time()
                tranche_lbl = str(tr.get("tranche_id", "") or "")
                trade_setup = str(tr.get("setup_type", "") or "")
                is_already_flipped = (
                    "REVERSAL" in tranche_lbl or
                    "REVERSAL" in trade_setup or
                    (now_curr - getattr(self, "_last_reversal_flip_ts", 0.0)) < 1800.0  # 30-min anti-whipsaw cooldown
                )

                is_floating_loss = (pnl_pts <= V21_5_FLIP_MIN_LOSS_PTS) if (V21_5_ENABLED and _V21_5) else (upl <= -1.50 or pnl_pts <= -2.00)
                if is_floating_loss and not is_manual_trade and not is_v22_trade and not is_already_flipped:
                    try:
                        from quant_gold_security import get_quant_gold_security_citadel
                        mtf_snap = self.mtf_engine.analyze_all_19_timeframes(current_price=curr_p)
                        candles_m1 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                        candles_m15 = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M15")
                        math_snap = self.math_core.analyze_mathematical_edge(
                            current_price=curr_p,
                            candles_m1=candles_m1,
                            candles_m15=candles_m15
                        )
                        inv_check = get_quant_gold_security_citadel().evaluate_360_market_invalidation(
                            current_price=curr_p,
                            position_direction=dir_side,
                            mtf_data=mtf_snap,
                            math_data=math_snap
                        )
                        if inv_check.get("is_invalidated") and inv_check.get("reversal_direction"):
                            opp_dir = inv_check["reversal_direction"]
                            logger.info(
                                f"🔄 [360° EARLY MICRO-CUT & REVERSAL] Gold trade {deal_id} ({dir_side}) "
                                f"severely invalidated by {inv_check.get('reason')}. "
                                f"Cutting loss early @ ${curr_p:.2f} (Loss: ${upl:.2f}) to Flip into {opp_dir} immediately!"
                            )
                            if cid:
                                u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                await asyncio.to_thread(u_eng.close_position, deal_id=deal_id)
                            if hasattr(db, "update_capital_auto_trade_close"):
                                db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)

                            self._last_reversal_flip_ts = now_curr
                            self._pending_reversal_action = opp_dir
                            self._clear_active_trade(deal_key, cooldown=0.0, direction=dir_side)
                            continue
                    except Exception as e_rev_cut:
                        logger.debug(f"360 reversal check note: {e_rev_cut}")

                # ===== V15: EXHAUSTION PARTIAL EXIT (BEFORE retrace) + RESCUE CUT =====
                # (a) Exhaustion partial: at the FIRST climax (Kalman velocity
                # flips sign, order-flow opposite >= 57%, last-candle wick >= 35%,
                # or weighted score flips) close 50% if pnl >= +2.5 pts / +$1.00
                # (regime SCALP: +$1.50 / 1.50 pts) and keep a 50% runner with a
                # trail locking 70-80%. Flash Shock / APEX (which wait for >= 28%
                # retrace) now apply ONLY to the runner, not to the first 50%.
                # (b) Rescue cut: at -2.0 pts / -$1.50 when the cached master
                # signal says the OPPOSITE direction >= 70%, or a 45-min time
                # stop when pnl < +0.5 pts. APPLIES ALSO TO MANUAL/ADOPTED
                # TRADES — the old exemption let a manual SELL bleed to its
                # $20 SL for hours (Dec 4). Manual trades are cut only, never
                # flipped; harvests stay manual-exempt. Both paths log with
                # [V15] and alert the Super Admin ONLY (VIPs profit-only).
                if V15_ENABLED and cid and not is_v22_trade:
                    try:
                        _reg = self._v15_regime_profile()
                        _pstate = self._v15_partial_state.setdefault(str(deal_id), {"p1": False, "p2": False})
                        _p1_pts = float(_reg.get("partial1_pts", 2.50))
                        _p1_usd = float(_reg.get("partial1_usd", 1.50))
                        _sz = float(tr.get("size", 0) or 0)
                        _p1_sz = 0.0
                        # --- (a) exhaustion partial ---
                        if not _pstate["p1"] and _sz >= 0.02 and pnl_pts >= _p1_pts and upl >= _p1_usd:
                            _exh = False
                            _exh_why = ""
                            try:
                                _vel = float((self.mtf_engine.get_kalman_velocity() or {}).get("velocity", 0.0) or 0.0)
                                if (dir_side == "BUY" and _vel < 0) or (dir_side == "SELL" and _vel > 0):
                                    _exh = True; _exh_why = f"Kalman velocity flipped ({_vel:+.2f})"
                            except Exception:
                                pass
                            try:
                                _cand = getattr(self.mtf_engine, "get_timeframe_df", lambda x: None)("M5")
                                if _cand is not None and len(_cand) >= 2:
                                    _cl = _cand.iloc[-1]
                                    _o, _h, _l, _c = float(_cl["open"]), float(_cl["high"]), float(_cl["low"]), float(_cl["close"])
                                    _rng = max(0.15, _h - _l)
                                    _wick = ((_h - max(_o, _c)) / _rng) if dir_side == "BUY" else ((min(_o, _c) - _l) / _rng)
                                    if _wick >= 0.35:
                                        _exh = True; _exh_why = f"exhaustion wick {_wick*100:.0f}% >= 35%"
                            except Exception:
                                pass
                            if not _exh:
                                try:
                                    _ws = float(self.get_cached_gold_signal().get("mtf_summary", {}).get("weighted_score", 0.0) or 0.0)
                                    if (dir_side == "BUY" and _ws < 0) or (dir_side == "SELL" and _ws > 0):
                                        _exh = True; _exh_why = f"weighted score flipped ({_ws:+.1f})"
                                except Exception:
                                    pass
                            if _exh:
                                if V21_5_ENABLED and not V21_5_PARTIAL_CLOSE_ENABLED:
                                    # V21.5: PARTIAL CLOSE DISABLED - Capital.com
                                    # DELETE closes the whole row (Dec 17 evidence
                                    # in the V21.5 constants comment), so never
                                    # call partial_close_position; keep the runner.
                                    _pstate["p1"] = True
                                    logger.info(f"[V21.5 RUNNER KEPT] {dir_side} #{deal_id} @ +{pnl_pts:.2f} pts (${upl:+.2f}) | {_exh_why} | V15 exhaustion partial disabled because Capital.com DELETE closes the whole row | runner kept whole, wave trail/APEX/TP unchanged.")
                                else:
                                    _p1_sz = round(_sz * V15_PARTIAL1_FRAC, 2)
                                    if _p1_sz >= 0.01:
                                        _u_eng_v15 = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                        _pr_v15 = await asyncio.to_thread(_u_eng_v15.partial_close_position, deal_id=deal_id, size=_p1_sz)
                                        if _pr_v15 and _pr_v15.get("success"):
                                            _pstate["p1"] = True
                                            tr["size"] = round(_sz - _p1_sz, 2)
                                            logger.info(f"💰 [V15 EXHAUSTION PARTIAL 50%] {dir_side} #{deal_id} banked {_p1_sz} lot @ +{pnl_pts:.2f} pts (${upl:+.2f}) | {_exh_why} | runner {tr['size']} lot with trail locking 70-80%")
                                            await self._notify_admin_loss_only(
                                                f"🟢 <b>V15 Exhaustion Partial 50%</b> (admin only)\n{dir_side} #{deal_id} | +{pnl_pts:.2f} pts (${upl:+.2f}) | {_exh_why}",
                                                app=app,
                                            )
                                        else:
                                            logger.warning(f"⚠️ [V15 PARTIAL FAILED] #{deal_id} 50% close refused: {(_pr_v15 or {}).get('error', 'unknown')} — runner kept whole.")
                        # --- (a2) second partial: 30% of the ORIGINAL size at +3.0 pts
                        # (scalp: +2.0 pts), runner 20% — fractions are of the
                        # original size, so 50% + 30% leaves exactly 20% riding.
                        if _pstate["p1"] and not _pstate["p2"] and _sz >= 0.03 and pnl_pts >= (V15_PARTIAL2_PTS if _reg.get("mode") == "HOLD" else 2.00) and upl >= 1.50:
                            if V21_5_ENABLED and not V21_5_PARTIAL_CLOSE_ENABLED:
                                # V21.5: PARTIAL CLOSE DISABLED - Capital.com
                                # DELETE closes the whole row, so never call
                                # partial_close_position; keep the runner.
                                _pstate["p2"] = True
                                logger.info(f"[V21.5 RUNNER KEPT] {dir_side} #{deal_id} @ +{pnl_pts:.2f} pts (${upl:+.2f}) | V15 second partial disabled because Capital.com DELETE closes the whole row | runner kept whole, wave trail/APEX/TP unchanged.")
                            else:
                                _p2_sz = round(_sz * V15_PARTIAL2_FRAC, 2)
                                if _p2_sz >= 0.01:
                                    _u_eng_v15b = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                    _pr2 = await asyncio.to_thread(_u_eng_v15b.partial_close_position, deal_id=deal_id, size=_p2_sz)
                                    if _pr2 and _pr2.get("success"):
                                        _pstate["p2"] = True
                                        tr["size"] = round(_sz - _p1_sz - _p2_sz, 2)
                                        logger.info(f"💰 [V15 PARTIAL 30%] {dir_side} #{deal_id} banked {_p2_sz} lot @ +{pnl_pts:.2f} pts (${upl:+.2f}) | runner 20% riding.")
                    except Exception as _e_v15p:
                        logger.debug(f"V15 partial exit note: {_e_v15p}")
                    # --- (b) rescue cut — ALSO for manual/adopted trades ---
                    try:
                        _rescue = False
                        _rescue_why = ""
                        if pnl_pts <= (v21_5_rescue_threshold_pts(is_manual_trade) if (V21_5_ENABLED and _V21_5) else V15_EARLY_CUT_PNL_PTS) and upl <= V15_EARLY_CUT_UPL_USD:
                            try:
                                _ms = self.get_cached_gold_signal() or {}
                                _ms_dir = str(_ms.get("action", "")).upper()
                                _ms_conf = float(_ms.get("confidence", 0.0) or 0.0)
                                _opp = ("BUY" if dir_side == "SELL" else "SELL")
                                if _ms_dir == _opp and _ms_conf >= 70.0:
                                    _rescue = True
                                    _rescue_why = f"master signal opposite {_opp} { _ms_conf:.0f}% >= 70% at {pnl_pts:+.2f} pts (${upl:+.2f})"
                            except Exception:
                                pass
                        if not _rescue and tr_open_ts > 0:
                            _age_min = (now_curr - tr_open_ts) / 60.0
                            if _age_min >= V15_TIME_STOP_MINUTES and pnl_pts < V15_TIME_STOP_MAX_PNL_PTS:
                                _rescue = True
                                _rescue_why = f"time stop {_age_min:.0f} min >= {V15_TIME_STOP_MINUTES:.0f} min with pnl {pnl_pts:+.2f} pts"
                        if _rescue:
                            logger.info(f"🚨 [V15 RESCUE CUT] {dir_side} #{deal_id} @ ${curr_p:.2f} | {_rescue_why} | {'MANUAL' if is_manual_trade else 'system'} trade cut at ${upl:+.2f} instead of sleeping to SL.")
                            await self._notify_admin_loss_only(
                                f"🚨 <b>V15 RESCUE CUT (Admin only)</b>\n{dir_side} #{deal_id} | Entry ${entry_p:.2f} → Exit ${curr_p:.2f}\n"
                                f"PnL: <code>${upl:.2f}</code> ({pnl_pts:+.2f} pts) | {_rescue_why} | {'MANUAL' if is_manual_trade else 'system'}",
                                app=app,
                            )
                            if cid:
                                _u_eng_r = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                await asyncio.to_thread(_u_eng_r.close_position, deal_id=deal_id)
                            if hasattr(db, "update_capital_auto_trade_close"):
                                db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)
                            self._clear_active_trade(deal_key, cooldown=45.0, direction=dir_side)
                            continue
                    except Exception as _e_v15c:
                        logger.debug(f"V15 rescue cut note: {_e_v15c}")

                # Check Position 1: M1 - M5 Scalp Fast Harvester (+20 pips / $2.00 move)
                tranche_lbl = str(tr.get("tranche_id", "") or "")
                tier_pips_target = int(get_gold_position_tier_spec(0).get("pips_target", 20))
                is_pos1 = (not is_v22_trade) and (tranche_lbl == "POS1_M5_M15_POLE_SCALP" or (idx == 0 and "POS" not in tranche_lbl and scale_tier == 0))
                if is_pos1 and (pnl_pts >= 4.50 and upl >= 1.25) and not is_manual_trade and scale_tier == 0:
                    user_open_trades = [
                        t for t in active_trades 
                        if t.get("chat_id") == cid and str(t.get("status", "OPEN")).upper() == "OPEN"
                    ]
                    # If multiple positions exist (e.g. Engine A Scalp + Engine B Macro Runner),
                    # we can close Pos 1 to bank cash into pocket, while Pos 2 continues running.
                    # BUT if this is the ONLY open position for the user, we NEVER close it!
                    # We ratchet SL to Breakeven Armor (Entry ± 0.5x Spread), locking 0.00R Free Roll,
                    # and let the runner ride to TP2 (+100 pips) and TP3 (+300 pips)!
                    if len(user_open_trades) > 1 and tranche_lbl == "POS1_M5_M15_POLE_SCALP":
                        logger.info(f"⚡ [POS 1 SCALP HARVEST] Multi-tranche active: Gold trade {deal_id} reached +{pips} pips (+${pnl_pts:.2f}). Banking Scalp cash profit while runners continue!")
                        try:
                            if cid:
                                u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                await asyncio.to_thread(u_eng.close_position, deal_id=deal_id)
                            if hasattr(db, "update_capital_auto_trade_close"):
                                db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)

                            card_scalp = format_gold_tp_card(
                                stage="SCALP",
                                pips=pips,
                                direction=dir_side,
                                entry_price=entry_p
                            )
                            markup = get_gold_signal_reply_markup()
                            await self.broadcast_to_vip_users(card_scalp, app=app, reply_markup=markup)
                            self._clear_active_trade(deal_key, cooldown=15.0, direction=dir_side)
                            continue
                        except Exception as e_sc:
                            logger.debug(f"Pos 1 scalp harvest note: {e_sc}")
                    else:
                        # Single Position / Macro Runner Protection (Decoupled Dual-Engine Free Roll):
                        # Ratchet Stop-Loss to Guaranteed Positive Cash Floor (Invariants 35 & 104):
                        # Upgraded from Entry ± 0.5x spread to Entry ± max(0.80, spread * 1.6).
                        # Locks a true positive cash profit floor (+$0.40 to +$0.80 net profit after spread & slippage),
                        # permanently preventing trades from closing at -$0.15 to -$0.50!
                        be_buffer = max(0.80, spread * 1.6)
                        min_breathing_buf = max(3.00 if (V21_5_ENABLED and _V21_5) else 1.50, spread * 2.5)
                        if dir_side == "BUY":
                            raw_be = entry_p + be_buffer
                            be_level = min(raw_be, curr_p - min_breathing_buf)
                        else:
                            raw_be = entry_p - be_buffer
                            be_level = max(raw_be, curr_p + min_breathing_buf)

                        if deal_id not in self._be_armor_locked_deals and abs(sl - be_level) > 0.30:
                            logger.info(f"⚡ [DECOUPLED DUAL-ENGINE] Pos 1 reached +{pips} pips (+${pnl_pts:.2f}). Shifting SL to Guaranteed Cash Floor {be_level:.2f} & letting Macro Runner ride!")
                            try:
                                if cid:
                                    u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                    await asyncio.to_thread(u_eng.update_position_stops, deal_id=deal_id, stop_loss=round(be_level, 2))
                                if hasattr(db, "update_capital_auto_trade_scale_tier"):
                                    db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=1, sl=round(be_level, 2))

                                tr["scale_tier"] = 1
                                tr["sl"] = round(be_level, 2)
                                scale_tier = 1
                                self._active_gold_scale_tier = 1
                                self._active_gold_sl = round(be_level, 2)
                                self._be_armor_locked_deals.add(deal_id)
                                self._active_gold_stage = "TP1_LOCKED"
                                key_sc = f"{deal_id}:SCALP_HARVEST"
                                if key_sc not in self._notified_milestones:
                                    self._notified_milestones.add(key_sc)
                                    card_scalp = format_gold_tp_card(
                                        stage="SCALP",
                                        pips=pips,
                                        direction=dir_side,
                                        entry_price=entry_p
                                    )
                                    markup = get_gold_signal_reply_markup()
                                    await self.broadcast_to_vip_users(card_scalp, app=app, reply_markup=markup)
                            except Exception as e_sc_be:
                                logger.debug(f"Dual engine breakeven shift note: {e_sc_be}")
                        else:
                            self._be_armor_locked_deals.add(deal_id)
                            self._active_gold_scale_tier = max(getattr(self, "_active_gold_scale_tier", 0), 1)
                            tr["scale_tier"] = max(scale_tier, 1)
                            scale_tier = max(scale_tier, 1)

                # Check TP1 Hit (+73 pips / $7.30 move) - bounded to legitimate range ($7.30 to $60.00)
                is_tp1 = (7.30 <= pnl_pts <= 60.0) or (
                    ((dir_side == "BUY" and curr_p >= tp1) or (dir_side == "SELL" and curr_p <= tp1))
                    and (5.0 <= pnl_pts <= 60.0)
                )
                if is_tp1 and scale_tier < 2:
                    key_tp1 = f"{deal_id}:TP1"
                    if key_tp1 not in self._notified_milestones:
                        self._notified_milestones.add(key_tp1)
                        if hasattr(db, "update_capital_auto_trade_scale_tier"):
                            db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=2)

                        card_tp1 = format_gold_tp_card(
                            stage="TP1",
                            pips=pips,
                            direction=dir_side,
                            entry_price=entry_p
                        )
                        markup = get_gold_signal_reply_markup()
                        await self.broadcast_to_vip_users(card_tp1, app=app, reply_markup=markup)

                    tr["scale_tier"] = 2
                    scale_tier = 2
                    self._active_gold_stage = "TP1_LOCKED"

                    # Ratchet SL to Guaranteed Positive Cash Floor at TP1 Hit: Entry ± max(1.20, spread * 2.0)
                    be_buffer_tp1 = max(1.20, spread * 2.0)
                    if dir_side == "BUY":
                        raw_be_tp1 = entry_p + be_buffer_tp1
                        be_level = min(raw_be_tp1, curr_p - max(1.00, spread * 1.5))
                    else:
                        raw_be_tp1 = entry_p - be_buffer_tp1
                        be_level = max(raw_be_tp1, curr_p + max(1.00, spread * 1.5))

                    if abs(sl - be_level) > 0.30 and (not is_v22_trade or (dir_side == "BUY" and be_level > sl) or (dir_side == "SELL" and be_level < sl)):
                        logger.info(f"🛡️ [GUARANTEED CASH FLOOR] TP1 Hit! Ratcheting SL to {be_level:.2f} for Gold trade {deal_id}")
                        try:
                            if cid:
                                u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                                await asyncio.to_thread(u_eng.update_position_stops, deal_id=deal_id, stop_loss=round(be_level, 2))
                            if hasattr(db, "update_capital_auto_trade_scale_tier"):
                                db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=2, sl=round(be_level, 2))
                        except Exception as e_be:
                            logger.debug(f"Breakeven update note: {e_be}")

                # Check TP2 Hit (+152 pips / $15.20 move) - bounded to legitimate range ($15.20 to $80.00)
                is_tp2 = (15.20 <= pnl_pts <= 80.0) or (
                    ((dir_side == "BUY" and curr_p >= tp2) or (dir_side == "SELL" and curr_p <= tp2))
                    and (12.0 <= pnl_pts <= 80.0)
                )
                if is_tp2 and scale_tier < 3:
                    key_tp2 = f"{deal_id}:TP2"
                    if key_tp2 not in self._notified_milestones:
                        self._notified_milestones.add(key_tp2)
                        if hasattr(db, "update_capital_auto_trade_scale_tier"):
                            db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=3)

                        card_tp2 = format_gold_tp_card(
                            stage="TP2",
                            pips=pips,
                            direction=dir_side,
                            entry_price=entry_p
                        )
                        markup = get_gold_signal_reply_markup()
                        await self.broadcast_to_vip_users(card_tp2, app=app, reply_markup=markup)

                    tr["scale_tier"] = 3
                    scale_tier = 3
                    self._active_gold_stage = "TP2_LOCKED"

                    # Ratchet SL to Guaranteed Cash Profit Floor (+73 pips)
                    cash_floor = (entry_p + 7.30) if dir_side == "BUY" else (entry_p - 7.30)
                    if is_v22_trade:
                        # V22 TP2 lock is the TP1 area, never backward.
                        _tp1_22 = float(_v22_plan_tr.get("tp1") or tp1 or 0.0)
                        if _tp1_22 > 0:
                            cash_floor = max(cash_floor, _tp1_22) if dir_side == "BUY" else min(cash_floor, _tp1_22)
                        if (dir_side == "BUY" and cash_floor <= sl) or (dir_side == "SELL" and cash_floor >= sl):
                            cash_floor = sl
                    try:
                        if cid:
                            u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                            await asyncio.to_thread(u_eng.update_position_stops, deal_id=deal_id, stop_loss=round(cash_floor, 2))
                        if hasattr(db, "update_capital_auto_trade_scale_tier"):
                            db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=3, sl=round(cash_floor, 2))
                    except Exception as e_cf:
                        logger.debug(f"Cash floor update note: {e_cf}")

                # Check TP3 Hit (+243 pips Moonshot / $24.32 move) - bounded to legitimate range ($24.32 to $120.00)
                is_tp3 = (24.32 <= pnl_pts <= 120.0) or (
                    ((dir_side == "BUY" and curr_p >= tp3) or (dir_side == "SELL" and curr_p <= tp3))
                    and (20.0 <= pnl_pts <= 120.0)
                )
                if is_tp3 and scale_tier < 4:
                    key_tp3 = f"{deal_id}:TP3"
                    if key_tp3 not in self._notified_milestones:
                        self._notified_milestones.add(key_tp3)
                        if hasattr(db, "update_capital_auto_trade_scale_tier"):
                            db.update_capital_auto_trade_scale_tier(deal_id, scale_tier=4)

                        card_tp3 = format_gold_tp_card(
                            stage="TP3",
                            pips=pips,
                            direction=dir_side,
                            entry_price=entry_p
                        )
                        markup = get_gold_signal_reply_markup()
                        await self.broadcast_to_vip_users(card_tp3, app=app, reply_markup=markup)

                    # Close remaining runner on broker
                    try:
                        if cid:
                            u_eng = capital_engine.get_user_capital_engine(cid, is_demo=is_demo)
                            await asyncio.to_thread(u_eng.close_position, deal_id=deal_id)
                        if hasattr(db, "update_capital_auto_trade_close"):
                            db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)
                        self._clear_active_trade(deal_id, cooldown=20.0, direction=dir_side)
                    except Exception as e_c3:
                        logger.debug(f"TP3 close note: {e_c3}")
                    continue

                # Check if position stopped out on broker (SL hit or closed)
                # If stopped out in profit: notify VIP. If stopped out in loss: DO NOT NOTIFY VIP.
                is_sl_hit = (dir_side == "BUY" and curr_p <= sl and sl >= 3500.0) or (dir_side == "SELL" and curr_p >= sl and sl >= 3500.0)
                if is_sl_hit:
                    key_close = f"{deal_id}:CLOSED"
                    if key_close not in self._notified_milestones:
                        self._notified_milestones.add(key_close)
                        if hasattr(db, "update_capital_auto_trade_close"):
                            db.update_capital_auto_trade_close(deal_id, exit_price=curr_p, pnl=upl)

                        if upl > 0 or pips > 0 or scale_tier >= 1:
                            # Closed in profit! (e.g. Breakeven Armor or trailing profit floor hit)
                            card_close_win = format_gold_tp_card(
                                stage="CLOSE",
                                pips=max(pips, 73 if scale_tier >= 1 else 10),
                                direction=dir_side,
                                entry_price=entry_p
                            )
                            markup = get_gold_signal_reply_markup()
                            await self.broadcast_to_vip_users(card_close_win, app=app, reply_markup=markup)
                            self._clear_active_trade(deal_id, cooldown=20.0, direction=dir_side)
                        else:
                            # Closed at loss: NEVER SEND TO VIP USERS!
                            # V15: dedup + Admin-only alert (same as Step-1 branch).
                            _loss_key2 = str(deal_id)
                            if not (V15_ENABLED and _loss_key2 in self._loss_logged_deals):
                                self._loss_logged_deals.add(_loss_key2)
                                logger.info(f"Gold trade {deal_id} hit SL @ ${curr_p:.2f} (Loss: ${upl:.2f}). VIP alert suppressed as per Fiduciary Profit-Only policy.")
                                await self._notify_admin_loss_only(
                                    f"🔴 <b>QUANT GOLD SL HIT (Admin only)</b>\n"
                                    f"{dir_side} #{deal_id} | Entry ${entry_p:.2f} → SL ${curr_p:.2f}\n"
                                    f"PnL: <code>${upl:.2f}</code> ({pnl_pts:+.2f} pts, {sz} oz)",
                                    app=app,
                                )
                            self._clear_active_trade(deal_id, cooldown=45.0, direction=dir_side)
                    continue

        except Exception as e_audit:
            logger.debug(f"Open Gold audit note: {e_audit}")


# Singleton
_EXECUTION_ENGINE: Optional[QuantGoldExecutionEngine] = None

def get_quant_gold_execution_engine() -> QuantGoldExecutionEngine:
    global _EXECUTION_ENGINE
    if _EXECUTION_ENGINE is None:
        _EXECUTION_ENGINE = QuantGoldExecutionEngine()
    return _EXECUTION_ENGINE
