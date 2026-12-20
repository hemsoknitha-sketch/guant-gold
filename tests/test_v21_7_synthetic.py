"""Quant Gold V21.7 synthetic tests (NOT a live/backtest).

V21.7 (Dec 21 2026, Sinath's decision) adds ONE gate on top of
V21.6 (live, commit aef0aaa): the pending arm/release direction
gate in execution/v21_structure.py, wired in execution_engine.py.

Evidence: Dec 18 16:11 PP system BUY @ $3669.71 SL $3662.82
dispatched 0.25 oz while its own dispatch claimed 19-TF alignment
0B/15S. Journal audit since V21.6 restart: aligned SELL 438,
None 1631, BUY 0, DIRECTION VETO 528, NO ARM 869, ARMED 25,
RELEASED 1, PROXIMITY WAIT 411, RR GATE 5. The veto worked on
legacy/V16/V17 paths; the BUY entered via V21 pending release,
which by V21.3 design did not require alignment.

Rule: a V21 pending releases only if its direction does not
oppose structure — allowed BUY/SELL: direction must equal it;
allowed None: direction must not oppose M15 regime (M15 RANGE
allows either). Refusal logs [V21.7 RELEASE DIRECTION GATE] and
does NOT consume the pending. Arm side: while aligned, counter-
structure pendings are not armed ([V21.7 ARM DIRECTION GATE]).
V16/V17 releases already require direction == allowed_direction
(V21.3 Rule 1, stricter) — verified below, not double-gated.
Dispatch R labels now computed from actual SL/TP distances and
"Guaranteed" TP2 wording removed in execution_engine.py.

ALL other rules unchanged: V21.6 M15+H1 alignment, V21.5 exit,
direction veto, proximity/R:R/consumption, flip CHoCH, size
floor, spread, macro, loss halt.

Run: python tests/test_v21_7_synthetic.py  (from the repo root)
"""
import sys
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
MOD = REPO + "/execution/v21_structure.py"

sys.path.insert(0, REPO + "/execution")
import v21_structure as v  # noqa: E402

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


def src(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


rel = v.v21_7_release_direction_ok
arm = v.v21_7_arm_direction_ok

print("== release gate: aligned ==")
ok, why = rel("BUY", "SELL", "TREND_DOWN")
check("BUY pending + aligned SELL refused", not ok)
check("refusal log tag", "[V21.7 RELEASE DIRECTION GATE]" in why, why)
check("refusal says not consumed", "not consumed" in why, why)
check("BUY + aligned BUY releases", rel("BUY", "BUY", "TREND_UP")[0])
check("SELL + aligned BUY refused", not rel("SELL", "BUY", "TREND_UP")[0])
check("SELL + aligned SELL releases", rel("SELL", "SELL", "TREND_DOWN")[0])
check("aligned overrides M15 (BUY/SELL/TREND_UP refused)",
      not rel("BUY", "SELL", "TREND_UP")[0])

print("== release gate: allowed None, M15 regime decides ==")
check("BUY + None + M15 TREND_DOWN refused",
      not rel("BUY", None, "TREND_DOWN")[0])
check("SELL + None + M15 TREND_UP refused",
      not rel("SELL", None, "TREND_UP")[0])
check("BUY + None + M15 RANGE releases", rel("BUY", None, "RANGE")[0])
check("SELL + None + M15 RANGE releases", rel("SELL", None, "RANGE")[0])
check("BUY + None + M15 TREND_UP releases",
      rel("BUY", None, "TREND_UP")[0])
check("SELL + None + M15 TREND_DOWN releases",
      rel("SELL", None, "TREND_DOWN")[0])

print("== Dec 18 replay ==")
# Dec 18 09:19-09:29 UTC: M15 TREND_DOWN, H1 RANGE, aligned None;
# BUY pending @ $3669.71 must be refused by the new gate.
states = {"M15": {"regime": "TREND_DOWN"}, "H1": {"regime": "RANGE"},
          "D1": {"regime": "RANGE"}}
al = v.mtf_alignment(states)["aligned"]
check("replay alignment is None", al is None, str(al))
ok, why = rel("BUY", al, states["M15"]["regime"])
check("replay BUY release refused", not ok, why)
check("replay refusal names M15 TREND_DOWN", "TREND_DOWN" in why, why)

print("== arm gate ==")
check("BUY arm + aligned SELL refused", not arm("BUY", "SELL")[0])
check("arm refusal log tag",
      "[V21.7 ARM DIRECTION GATE]" in arm("BUY", "SELL")[1])
check("SELL arm + aligned BUY refused", not arm("SELL", "BUY")[0])
check("BUY arm + aligned BUY ok", arm("BUY", "BUY")[0])
check("SELL arm + aligned SELL ok", arm("SELL", "SELL")[0])
check("BUY arm + allowed None ok (release gate backstop)",
      arm("BUY", None)[0])
check("SELL arm + allowed None ok", arm("SELL", None)[0])

print("== robustness ==")
check("unknown direction refused", not rel("HOLD", None, "RANGE")[0])
check("lowercase inputs handled", rel("buy", "buy", "trend_up")[0])
check("empty regime treated as RANGE", rel("BUY", None, "")[0])
check("None regime treated as RANGE", rel("SELL", None, None)[0])

print("== engine wiring (source guards) ==")
ee = src(EE)
check("release gate wired in _v21_cycle",
      "v21_7_release_direction_ok(" in ee)
check("arm gate wired", "v21_7_arm_direction_ok(" in ee)
check("release refusal deduped log", '"rel-dir:%s:%.2f"' in ee)
check("arm refusal deduped log", '"arm-dir:%s:%.2f"' in ee)
# Gate refusal must not consume: the consume call sits after
# confirm_release, and the direction gate continues before it.
gate_pos = ee.find("v21_7_release_direction_ok(\n                direction")
consume_pos = ee.find("book.consume(pending, now=now)")
check("direction gate runs before consume",
      0 < gate_pos < consume_pos, "%d %d" % (gate_pos, consume_pos))
check("V16/V17 release gate still requires allowed == direction",
      "[V21.3 DIRECTION VETO] %s release refused" in ee)
check("dispatch R labels computed", "tp1_r_disp" in ee
      and "(+1.5R)" not in ee and "(+2.5R)" not in ee
      and "(+4.0R)" not in ee)
check("no Guaranteed TP2 in dispatch card", "(Guaranteed)" not in ee)
mod = src(MOD)
check("marker comment present",
      "# V21.7: pending arm/release direction gate" in mod)
check("alignment rule untouched (V21.6 marker)",
      "# V21.6: M15+H1 agreement only" in mod)

print("\nV21.7 synthetic: %d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
