"""Quant Gold V21.5 synthetic tests (NOT a live/backtest).

V21.5 (Dec 18 2026) is an EXIT FIX on top of V21.4 (live, commit
ee741f5). It changes ONE thing in execution/execution_engine.py:

  Root cause: Capital.com DELETE /positions/{dealId} with
      {"size": ...} closes the WHOLE row. Verified live Dec 17 2026:
      [V15 PARTIAL FAILED] 07:46:14 UTC, broker sync confirmed the
      position closed 07:46:15 UTC, log banked +$1.09 while TP was
      $3652.61. partial_close_position() in shared/capital_engine.py
      detects this (PARTIAL_UNSUPPORTED_FULL_CLOSE) but by then the
      runner is gone - every exhaustion "partial" actually
      full-closed the runner at ~+1.5-2.5 pts.
  V21.5: V21_5_PARTIAL_CLOSE_ENABLED = False. All three
      partial_close_position call sites (V17 partial, V15 exhaustion
      partial, V15 second partial) are guarded: when disabled they
      never call the broker, mark their state done (log once), log
      [V21.5 RUNNER KEPT], and keep the runner whole under the
      existing wave trail / BE armor / APEX / TP. The enabled path
      stays intact behind the flag. The partial-failed logs also read
      .get('error', ...) instead of the wrong .get('reason', ...).

NOTHING else changes: entry, V21.4 M15+H1+D1 alignment, arm/release,
size floor, spread, rescue cut, wave trail and APEX are untouched.
This suite proves the guard structurally (AST: every
partial_close_position call sits in the else-branch of a
V21_5_PARTIAL_CLOSE_ENABLED check, none in the disabled branch) and
that the V21.4 alignment + exit-protection strings are unchanged.

Run: python tests/test_v21_5_synthetic.py  (from the repo root)
"""
import ast
import sys
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
MOD = REPO + "/execution/v21_structure.py"
CE = REPO + "/shared/capital_engine.py"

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


ee_src = get_source(EE)
mod_src = get_source(MOD)
ce_src = get_source(CE)
tree = ast.parse(ee_src)

# ================================================================ 1. Flags + marker
print("== 1. V21.5 flags and marker ==")

_consts = {}
for _node in tree.body:
    if isinstance(_node, ast.Assign) and len(_node.targets) == 1 \
            and isinstance(_node.targets[0], ast.Name) \
            and _node.targets[0].id.startswith("V21_5"):
        _consts[_node.targets[0].id] = ast.literal_eval(_node.value)

check("V21_5_ENABLED is True", _consts.get("V21_5_ENABLED") is True,
      str(_consts))
check("V21_5_PARTIAL_CLOSE_ENABLED is False (partial close disabled)",
      _consts.get("V21_5_PARTIAL_CLOSE_ENABLED") is False, str(_consts))
check("marker 'V21.5: PARTIAL CLOSE DISABLED' present (greppable)",
      "V21.5: PARTIAL CLOSE DISABLED" in ee_src)
check("constants comment cites the Dec 17 evidence (07:46:14/15 UTC, +$1.09, TP $3652.61)",
      "07:46:14" in ee_src and "07:46:15" in ee_src
      and "+$1.09" in ee_src and "$3652.61" in ee_src)
check("broker side still detects the whole-row close (PARTIAL_UNSUPPORTED_FULL_CLOSE)",
      "PARTIAL_UNSUPPORTED_FULL_CLOSE" in ce_src)

# ================================================================ 2. All three call sites guarded
print("== 2. Every partial_close_position call is behind the flag ==")


def _partial_call_lines(nodes):
    lines = []
    for _n in nodes:
        for _sub in ast.walk(_n):
            if isinstance(_sub, ast.Attribute) \
                    and _sub.attr == "partial_close_position":
                lines.append(_sub.lineno)
    return lines


_all_calls = _partial_call_lines([tree])
check("exactly 3 partial_close_position call sites in execution_engine.py",
      len(_all_calls) == 3, "lines=%r" % (_all_calls,))

_guarded_else = []
_disabled_body = []
_guard_ifs = 0
for _node in ast.walk(tree):
    if isinstance(_node, ast.If):
        _test_src = ast.get_source_segment(ee_src, _node.test) or ""
        if "V21_5_ENABLED" in _test_src \
                and "not V21_5_PARTIAL_CLOSE_ENABLED" in _test_src:
            _guard_ifs += 1
            _disabled_body += _partial_call_lines(_node.body)
            _guarded_else += _partial_call_lines(_node.orelse)

check("exactly 3 V21.5 guard ifs (V17 + V15 p1 + V15 p2)",
      _guard_ifs == 3, "guards=%d" % _guard_ifs)
check("no partial_close_position call in any disabled branch",
      _disabled_body == [], "lines=%r" % (_disabled_body,))
check("all 3 calls sit in the enabled else-branch (no unguarded call)",
      sorted(_guarded_else) == sorted(_all_calls),
      "guarded=%r all=%r" % (_guarded_else, _all_calls))

check("[V21.5 RUNNER KEPT] logged at all three sites",
      ee_src.count("[V21.5 RUNNER KEPT]") == 3,
      "count=%d" % ee_src.count("[V21.5 RUNNER KEPT]"))
check("runner-kept log states the whole-row reason + trail/APEX/TP unchanged",
      ee_src.count("partial disabled because Capital.com DELETE closes "
                   "the whole row") == 3
      and ee_src.count("runner kept whole, wave trail/APEX/TP unchanged") == 3)
check("V17 state marked done when disabled (logs once)",
      ee_src.count("tr['_v17_partial_done'] = True") == 2)  # disabled + enabled success
check("V15 p1 state marked done when disabled (logs once)",
      ee_src.count('_pstate["p1"] = True') == 2)  # disabled + enabled success
check("V15 p2 state marked done when disabled (logs once)",
      ee_src.count('_pstate["p2"] = True') == 2)  # disabled + enabled success
check("enabled path kept intact behind the flag (bank logs still present)",
      "[V17.0 PARTIAL BANK 50%]" in ee_src
      and "[V15 EXHAUSTION PARTIAL 50%]" in ee_src
      and "[V15 PARTIAL 30%]" in ee_src)

# ================================================================ 3. Error-key fix
print("== 3. Partial-failed logs read 'error', not 'reason' ==")

_failed_lines = [ln for ln in ee_src.splitlines()
                 if "PARTIAL FAILED" in ln and "logger.warning" in ln]
check("two partial-failed logs exist (V17 + V15)",
      len(_failed_lines) == 2, "lines=%r" % (_failed_lines,))
check("no partial-failed log reads .get('reason', ...) any more",
      all(".get('reason'" not in ln and '.get("reason"' not in ln
          for ln in _failed_lines), "lines=%r" % (_failed_lines,))
check("V17 failed log reads (_pr or {}).get(\"error\", \"unknown\")",
      '(_pr or {}).get("error", "unknown")' in ee_src)
check("V15 failed log reads (_pr_v15 or {}).get('error', 'unknown')",
      "(_pr_v15 or {}).get('error', 'unknown')" in ee_src)

# ================================================================ 4. Scope: nothing else changed
print("== 4. Scope: V21.4 alignment + exit protection unchanged ==")


def S(**kw):
    return {tf: {"regime": r} for tf, r in kw.items()}


UP, DOWN, RNG = "TREND_UP", "TREND_DOWN", "RANGE"
check("V21.4 alignment unchanged: M15+H1+D1 up (H2 down) -> BUY",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=UP, H2=DOWN))["aligned"] == "BUY")
check("V21.4 alignment unchanged: M15+H1+D1 down (H2 up) -> SELL",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=DOWN, H2=UP))["aligned"] == "SELL")
check("V21.6 alignment: M15+H1 up, D1 RANGE -> BUY (D1 no veto)",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=RNG))["aligned"] == "BUY")
check("V21.4 marker still in v21_structure.py",
      "V21.4" in mod_src and "M15+H1+D1" in mod_src)
check("engine still derives allowed_direction from mtf_alignment",
      "mtf_alignment(states)" in ee_src
      and "_v21_3_allowed_direction" in ee_src)
check("direction veto / release gate tags untouched",
      "[V21.3 DIRECTION VETO]" in ee_src and "[V21.3 RR GATE]" in ee_src)
check("size floor / SIZE BLOCK untouched (0.25 oz, <= $10)",
      "V21_3_MIN_SIZE_OZ = 0.25" in ee_src
      and "[V21.3 SIZE BLOCK]" in ee_src)
check("spread cap untouched ($3.00 hard block)",
      "V15_SPREAD_MAX = 3.00" in ee_src)
check("wave trail constant kept for fallback, V21.5 trail wired",
      "V15_WAVE_TRAIL_START_PTS = 2.50" in ee_src
      and "v21_5_runner_sl(dir_side, entry_p, current_peak_pts" in ee_src
      and "[PROGRESSIVE WAVE TRAIL]" in ee_src)
check("rescue cut: V21.5 threshold helper wired, -$1.50 kept",
      "v21_5_rescue_threshold_pts(is_manual_trade)" in ee_src
      and "V15_EARLY_CUT_UPL_USD = -1.50" in ee_src
      and "[V15 RESCUE CUT]" in ee_src)
check("APEX / win floor unchanged",
      "V15_APEX_MIN_PTS = 3.50" in ee_src
      and "V15_WIN_FLOOR_PTS = 2.50" in ee_src
      and "V15_WIN_FLOOR_USD = 1.00" in ee_src)
check("partial thresholds themselves unchanged (only the call is disabled)",
      "V15_PARTIAL1_PTS = 2.50" in ee_src
      and "V15_PARTIAL1_FRAC = 0.50" in ee_src
      and "V15_PARTIAL2_PTS = 3.00" in ee_src
      and "V15_PARTIAL2_FRAC = 0.30" in ee_src)

# ================================================================ 5. Exit redesign behaviour (a)-(g)
print("== 5. V21.5 exit behaviour ==")
import v21_5_exit as x  # noqa: E402

# (a) adverse $2.00 wiggle after entry does NOT cut
check("(a) adverse -2.00 no early cut (even with opposite force)",
      x.v21_5_early_cut(-2.00, True) is False)
check("(a) adverse -2.50 / -3.80 / -4.99 no early cut",
      not x.v21_5_early_cut(-2.50, True)
      and not x.v21_5_early_cut(-3.80, True)
      and not x.v21_5_early_cut(-4.99, True))
check("(a) rescue threshold system -4.50 beyond wiggle, manual -2.00",
      x.v21_5_rescue_threshold_pts(False) == -4.50
      and x.v21_5_rescue_threshold_pts(True) == -2.00)
# (b) trailing inactive before +$4, active after, distance >= $3
check("(b) no trail SL at peak +3.99 (inside noise band)",
      x.v21_5_runner_sl("BUY", 3685.76, 3.99) is None
      and x.v21_5_runner_sl("SELL", 3685.76, 2.50) is None)
check("(b) trail active at peak +4.00, lock +1.00 (>= TP1 BE+0.80)",
      x.v21_5_runner_sl("BUY", 3685.76, 4.00) == 3686.76)
check("(b) trail distance >= $3.00 (peak +10 -> lock +7)",
      x.v21_5_trail_distance() == 3.00
      and x.v21_5_lock_pts(10.0) == 7.00)
check("(b) ATR trail max(3, 1.0xATR) capped 6.50",
      x.v21_5_trail_distance(5.5) == 5.5
      and x.v21_5_trail_distance(9.0) == 6.50
      and x.v21_5_trail_distance(1.0) == 3.00)
# (c) pullback from +$1.20 does NOT harvest-close
check("(c) peak +4.80pts (~+$1.20 @0.25oz) pullback: no harvest",
      x.v21_5_harvest_allowed(4.80, 3.46) is False
      and x.v21_5_harvest_allowed(5.99, 5.50) is False
      and x.v21_5_harvest_allowed(8.00, 3.99) is False)
check("(c) harvest only peak>=6 retaining>=4",
      x.v21_5_harvest_allowed(6.00, 4.00) is True
      and x.v21_5_harvest_allowed(10.0, 7.20) is True)
check("(c) shock/exhaustion gated by harvest helper in engine",
      ee_src.count("_v215_harvest_ok") >= 4)
# (d) partial failure keeps whole runner (structural, section 2) +
check("(d) partial close disabled flag + runner-kept logs (see sec.2)",
      _consts.get("V21_5_PARTIAL_CLOSE_ENABLED") is False
      and ee_src.count("[V21.5 RUNNER KEPT]") == 3)
# (e) TP ratchet locks TP1/TP2, TP3 = structure target reachable
check("(e) TP1 lock BE+0.80 at peak +4, TP2 lock +4.00 at peak +8",
      x.v21_5_lock_pts(4.00) == 1.00 and x.v21_5_lock_pts(8.00) == 5.00
      and x.v21_5_lock_pts(8.00, atr_m15=6.50) == 4.00)
check("(e) SELL runner SL mirrors BUY",
      x.v21_5_runner_sl("SELL", 3685.76, 8.00) == 3680.76)
check("(e) broker TP = structure TP when farther (6.8R reachable)",
      x.v21_5_broker_tp("SELL", 3685.76, 3676.96, 3652.61) == 3652.61
      and x.v21_5_broker_tp("BUY", 3685.76, 3694.56, 3718.91) == 3718.91
      and x.v21_5_broker_tp("BUY", 3685.76, 3694.56, 3690.00) == 3694.56)
check("(e) dispatch uses v21_5_broker_tp",
      "v21_5_broker_tp(action, current_price, _tier_tp, tp3)" in ee_src)
# (f) hard SL beyond cluster still protects
check("(f) hard cut <= -6.20 unchanged, -5.00 needs opposite force",
      x.v21_5_early_cut(-6.20, False) is True
      and x.v21_5_early_cut(-5.00, True) is True
      and x.v21_5_early_cut(-5.00, False) is False)
check("(f) SL cap $9 kept, flip clamp to $9 not $7.50",
      "V15_SL_MAX = 9.00" in ee_src and "_clamp_pts = V15_SL_MAX" in ee_src)
# (g) entry/alignment identical to V21.4 (section 4) +
check("(g) no entry-rule constants changed (alignment/arm/release)",
      "M15+H1+D1" in mod_src and "[V21.3 DIRECTION VETO]" in ee_src
      and "[V21.3 INVALIDATED LEVEL]" in ee_src and "[V21.3 RR GATE]" in ee_src)

print()
print("V21.5 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    raise SystemExit(1)
print("ALL V21.5 SYNTHETIC TESTS PASSED")
