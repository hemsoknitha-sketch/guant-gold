"""Quant Gold V22 synthetic tests (NOT a live/backtest).

V22 (Dec 22 2026, Sinath approved "Zone clear + size max 0.5 oz by
risk") on top of V21.9 live (commit 4598cbf):
  1. Zone quality gate (H4/H1 bias + M15 + kind + liquidity
     footprint, score >= 60) with full plan precomputed at arm time
     (Pending In Memory: trigger/SL/TP1/TP2/TP3 stored, release
     rechecks R:R only).
  2. Session/news pre-arm map ([V22 SESSION MAP] Asia 23:00 /
     London 08:00 / NY 13:30 UTC + V16 news-arm window; macro and
     spread gates during the spike unchanged).
  3. Structural SL beyond anchor/liquidity cluster + ATR buffer,
     no $9 cap, max $25 disclosed, [V22 SL TOO FAR] skip.
  4. Risk-based sizing max 0.50 oz: budget min($2.25, max($1.00,
     avail*6%)) / SL distance, rounded DOWN to 0.01 oz; replaces
     the 0.25 oz floor for V22 pendings only; <= $10 block unchanged.
  5. V22 exit: no dollar early cut / rescue / time stop / harvest /
     360 flip; structural M15 invalidation + broker SL only;
     trailing after TP1 (lock BE+$0.80), TP2 lock TP1 area, TP3
     broker TP; partial close stays disabled.
UNCHANGED: direction veto, V21.6 alignment, V21.7 gate, V21.9
account guard, spread/macro blocks, R:R >= 2.0.

Run: python tests/test_v22_synthetic.py  (from the repo root)
"""
import sys
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, REPO + "/execution")
import v22_zone as v22  # noqa: E402
import v21_structure as v21  # noqa: E402

passed = 0
failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS %s" % name)
    else:
        failed += 1
        print("FAIL %s %s" % (name, extra))


ENG = Path(REPO + "/execution/execution_engine.py").read_text(encoding="utf-8")
CAP = Path(REPO + "/shared/capital_engine.py").read_text(encoding="utf-8")

STATES_UP = {"H4": {"regime": "TREND_UP"}, "H1": {"regime": "TREND_UP"},
             "M15": {"regime": "TREND_UP", "range_pct": 0.5}}
STATES_DOWN = {"H4": {"regime": "TREND_DOWN"}, "H1": {"regime": "TREND_DOWN"},
               "M15": {"regime": "TREND_DOWN", "range_pct": 0.5}}
STATES_RANGE_LOW = {"H4": {"regime": "RANGE"}, "H1": {"regime": "TREND_UP"},
                    "M15": {"regime": "RANGE", "range_pct": 0.20}}
CAND_BUY = {"direction": "BUY", "trigger": 3650.0, "anchor": 3640.0,
            "next_level": 3675.0, "level_kind": "ORDER_BLOCK",
            "level_tf": "M15", "tier": "B", "disp_atr": 2.5}

print("== zone quality gate ==")
score, reasons = v22.zone_quality(CAND_BUY, STATES_UP)
check("clear BUY zone scores >= 60", score >= 60, str((score, reasons)))
check("clear BUY zone exact score 80", score == 80, str(score))  # 25+15+20+15+5+... disp 5 = 85? 25+15+20+15+5=80
score_opp, _ = v22.zone_quality(CAND_BUY, STATES_DOWN)
check("BUY zone against H4/H1/M15 down is unclear", score_opp < 60, str(score_opp))
cand_range = dict(CAND_BUY, level_kind="RANGE_LOW", disp_atr=0.0)
score_rng, _ = v22.zone_quality(cand_range, STATES_RANGE_LOW)
check("range-low with H1 up scores 53 (unclear alone)", score_rng == 53, str(score_rng))
score_rng2, _ = v22.zone_quality(
    cand_range, STATES_RANGE_LOW,
    pools=[{"price": 3638.0, "kind": "SSL", "count": 2}])
check("liquidity footprint adds 10 -> clear", score_rng2 == 63, str(score_rng2))
score_grab, _ = v22.zone_quality(
    cand_range, STATES_RANGE_LOW,
    grabs=[{"kind": "SSL", "level": 3638.0}])
check("SSL grab footprint counts for BUY", score_grab == 63, str(score_grab))

print("== precomputed plan stored (Pending In Memory) ==")
plan, why = v22.build_plan(CAND_BUY, STATES_UP, atr_m15=4.0)
check("plan built for clear zone", plan is not None, why)
check("plan SL beyond anchor+buffer", plan and plan["sl"] == 3638.80, str(plan))
check("plan SL dist 11.20 (no $9 cap)", plan and plan["sl_dist"] == 11.20)
check("plan TP1 structure level 3675", plan and plan["tp1"] == 3675.0)
check("plan TP2 >= TP1+0.5R", plan and plan["tp2"] == 3680.60, str(plan))
check("plan TP3 3694.80", plan and plan["tp3"] == 3694.80, str(plan))
check("plan tp (RR gate) is TP2, rr >= 2", plan and plan["tp"] == plan["tp2"] and plan["rr"] >= 2.0)
check("plan carries zone score + invalidation anchor",
      plan and plan["v22_zone_score"] >= 60 and plan["v22_invalidation_level"] == 3640.0)
plan_bad, why_bad = v22.build_plan(CAND_BUY, STATES_DOWN, atr_m15=4.0)
check("unclear zone not armed, reason logged",
      plan_bad is None and "[V22 ZONE]" in why_bad, why_bad)
# Stored plan survives the pending book verbatim.
book = v21.V21PendingBook()
pend = dict(CAND_BUY)
pend.update(plan)
pend.update({"ttl_seconds": 3600.0, "armed_ts": 1000.0, "reason": "test"})
stored = book.arm(pend)
check("book stores full plan", stored is not None and stored["tp1"] == 3675.0
      and stored["sl"] == 3638.80 and stored["v22"] is True)
check("release RR recheck uses stored TP2",
      v21.v21_release_rr("BUY", 3651.0, stored["sl"], stored["tp"]) >= 2.0)

print("== structural SL ==")
sl, dist, ok, _ = v22.structural_sl("BUY", 3650.0, 3636.0, 4.0)
check("SL beyond $14 cluster not clamped to $9", ok and dist == 15.20 and sl == 3634.80,
      str((sl, dist)))
sl2, dist2, ok2, _ = v22.structural_sl(
    "SELL", 3650.0, 3658.0, 4.0,
    pools=[{"price": 3662.0, "kind": "BSL", "count": 3}])
check("SELL SL beyond BSL pool + buffer", ok2 and sl2 == 3663.20 and dist2 == 13.20,
      str((sl2, dist2)))
sl3, dist3, ok3, why3 = v22.structural_sl("BUY", 3650.0, 3620.0, 4.0)
check("SL > $25 max skipped [V22 SL TOO FAR]",
      not ok3 and dist3 > 25.0 and "[V22 SL TOO FAR]" in why3, why3)
sl4, dist4, ok4, _ = v22.structural_sl("BUY", 3650.0, 3649.0, 4.0)
check("SL never inside $3 noise minimum", ok4 and dist4 >= 3.0, str(dist4))

print("== risk-based sizing exact math ==")
check("budget avail $28.53 -> $1.71", v22.risk_budget(28.53) == 1.71)
check("budget avail $100 -> cap $2.25", v22.risk_budget(100.0) == 2.25)
check("budget avail $12 -> floor $1.00", v22.risk_budget(12.0) == 1.00)
# $2.00 budget: avail 33.34 * 6% = 2.0004 -> $2.00
check("budget avail $33.34 -> $2.00", v22.risk_budget(33.34) == 2.00)
size, blocked, why = v22.risk_size(33.34, 3.0)
check("SL $3 -> 0.50 oz cap (risk $1.50)", size == 0.50 and not blocked, why)
size, blocked, why = v22.risk_size(33.34, 9.0)
check("SL $9 -> 0.22 oz (risk $1.98)", size == 0.22 and not blocked, why)
size, blocked, why = v22.risk_size(33.34, 15.0)
check("SL $15 -> 0.13 oz (risk $1.95)", size == 0.13 and not blocked, why)
size, blocked, why = v22.risk_size(28.53, 11.20)
check("avail $28.53 SL $11.20 -> 0.15 oz", size == 0.15 and not blocked, why)
size, blocked, why = v22.risk_size(28.53, 45.0)
check("SL too far for min size -> skip", blocked and size == 0.0
      and "[V22 SL TOO FAR]" in why, why)
size, blocked, why = v22.risk_size(10.0, 9.0)
check("avail <= $10 blocked (unchanged)", blocked and "[V22 SIZE BLOCK]" in why, why)
size, blocked, why = v22.risk_size(28.53, 0.0)
check("unreadable SL dist blocked", blocked, why)
for avail, d in ((28.53, 5.0), (50.0, 7.0), (200.0, 12.0), (15.0, 4.0)):
    sz, bl, _ = v22.risk_size(avail, d)
    check("risk never exceeds budget avail=%s dist=%s" % (avail, d),
          bl or sz * d <= v22.risk_budget(avail) + 1e-9, str(sz))
    check("size never exceeds 0.50 cap avail=%s" % avail, sz <= 0.50)

print("== session / news pre-arm map ==")
# 2026-12-22 07:45 UTC = 15 min before London 08:00
import calendar
ts_london = calendar.timegm((2026, 12, 22, 7, 45, 0, 0, 0, 0))
name, mins = v22.session_window(ts_london)
check("London pre-arm window", name == "LONDON" and mins == 15, str((name, mins)))
ts_ny = calendar.timegm((2026, 12, 22, 13, 20, 0, 0, 0, 0))
name, mins = v22.session_window(ts_ny)
check("New York pre-arm window", name == "NEW_YORK" and mins == 10, str((name, mins)))
ts_asia = calendar.timegm((2026, 12, 22, 22, 50, 0, 0, 0, 0))
name, mins = v22.session_window(ts_asia)
check("Asia pre-arm window", name == "ASIA" and mins == 10, str((name, mins)))
ts_mid = calendar.timegm((2026, 12, 22, 10, 30, 0, 0, 0, 0))
name, mins = v22.session_window(ts_mid)
check("mid-session no map window", name is None, str((name, mins)))
line = v22.session_map_line(STATES_UP, 3652.0, [pend], "LONDON")
check("session map line carries bias + armed plan",
      "[V22 SESSION MAP] LONDON" in line and "H1 TREND_UP" in line
      and "TP1 $3675.00" in line, line)
check("engine logs session map + news window",
      "_v22_log_session_map" in ENG and "_v16_news_arm_window" in ENG)

print("== exit: no dollar cut, structural invalidation, trail post-TP1 ==")
check("adverse close above anchor does NOT invalidate (noise)",
      not v22.structural_invalidation("BUY", 3640.0, 3638.80, 3642.0))
check("M15 close through anchor invalidates BUY",
      v22.structural_invalidation("BUY", 3640.0, 3638.80, 3639.50))
check("M15 close through anchor invalidates SELL",
      v22.structural_invalidation("SELL", 3660.0, 3661.20, 3660.50))
check("no invalidation on unreadable close",
      not v22.structural_invalidation("BUY", 3640.0, 3638.80, 0.0))
dec = v22.v22_exit_decision("BUY", 3650.0, peak_pts=5.0, pnl_pts=-3.0,
                            tp1=3667.0, tp2=3678.0)
check("peak below TP1: no trail, no lock (hold through noise)",
      dec["trail_allowed"] is False and dec["lock_sl"] is None, str(dec))
dec = v22.v22_exit_decision("BUY", 3650.0, peak_pts=17.0, pnl_pts=12.0,
                            tp1=3667.0, tp2=3678.0)
check("TP1 reached: lock BE+$0.80",
      dec["stage"] == "TP1_LOCKED" and dec["lock_sl"] == 3650.80, str(dec))
dec = v22.v22_exit_decision("BUY", 3650.0, peak_pts=28.0, pnl_pts=20.0,
                            tp1=3667.0, tp2=3678.0)
check("TP2 reached: lock TP1 area",
      dec["stage"] == "TP2_LOCKED" and dec["lock_sl"] == 3667.0, str(dec))
dec = v22.v22_exit_decision("SELL", 3650.0, peak_pts=17.0, pnl_pts=12.0,
                            tp1=3633.0, tp2=3622.0)
check("SELL TP1 lock BE-$0.80", dec["lock_sl"] == 3649.20, str(dec))
dec = v22.v22_exit_decision("BUY", 3650.0, peak_pts=6.0, pnl_pts=5.0,
                            tp1=3667.0, tp2=3678.0,
                            new_structure_level=3653.0)
check("new structure level allows trail lock",
      dec["trail_allowed"] is True and dec["lock_sl"] == 3653.0, str(dec))
check("engine disables early cut for V22",
      "not is_v22_trade and pnl_pts <= (-5.00" in ENG)
check("engine disables rescue/partial block for V22",
      "if V15_ENABLED and cid and not is_v22_trade:" in ENG)
check("engine disables harvest for V22",
      "_v215_harvest_ok = (not is_v22_trade)" in ENG)
check("engine disables 360 flip for V22",
      "not is_v22_trade and not is_already_flipped" in ENG)
check("engine structural invalidation close wired",
      "[V22 INVALIDATION]" in ENG and "v22_structural_invalidation" in ENG)
check("partial close stays disabled",
      "V21_5_PARTIAL_CLOSE_ENABLED = False" in ENG)

print("== unchanged gates: veto, alignment, V21.7, account guard ==")
check("V21.6 alignment unchanged (M15+H1)",
      v21.mtf_alignment({"M15": {"regime": "TREND_UP"},
                         "H1": {"regime": "TREND_UP"},
                         "D1": {"regime": "RANGE"}})["aligned"] == "BUY")
ok, _ = v21.v21_7_release_direction_ok("BUY", "SELL", "TREND_DOWN")
check("V21.7 release gate still refuses counter-structure", not ok)
ok, _ = v21.v21_7_arm_direction_ok("BUY", "SELL")
check("V21.7 arm gate still refuses counter-structure", not ok)
check("direction veto still in engine", "[V21.3 DIRECTION VETO]" in ENG)
check("account guard still in capital_engine",
      "[V21.9 ACCOUNT GUARD]" in CAP and "_v21_9_account_guard" in CAP)
check("spread hard cap unchanged", "V21_SPREAD_MAX = 3.00" in
      Path(REPO + "/execution/v21_structure.py").read_text(encoding="utf-8"))
check("V22 sizing replaces floor only for V22 pendings",
      "if v22_plan and V22_ENABLED and _V22:" in ENG
      and "apply_size_floor(lot_size, _avail_213)" in ENG)
check("V22 tranche tag for exit identification",
      '"V22_STRUCTURE" if v22_plan' in ENG)
check("zone arm log line", "[V22 ZONE]" in ENG and "[V22 SIZE]" in
      Path(REPO + "/execution/v22_zone.py").read_text(encoding="utf-8"))

print("\nV22 synthetic: %d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
