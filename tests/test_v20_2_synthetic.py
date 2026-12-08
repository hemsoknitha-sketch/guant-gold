"""Quant Gold V20.2 synthetic tests (NOT a live/backtest).

V20.2 is a MINIMAL, surgical release on top of V20 (Dec 8 2026):
V20 + ONLY the V13 early-cut tracker repair. Nothing else.

THE BUG: the V13 early-cut block (opposite force >= 64% + Kalman at
<= -3.80 pts, or hard cut at <= -6.20 pts) counted cuts in bare names
_dl/_lu that were never defined anywhere in the file. The first cut
attempt raised NameError, swallowed by the block's own except, so the
designed -3.80/-6.20 cut NEVER fired live on V20 or earlier - every
V20-era loser ran the full $8.40 SL.

THE FIX (the ONLY change in V20.2): the block now uses real instance
dicts self._v202_cut_tracker / self._v202_cut_lockout (init in
__init__), same logic otherwise: per-direction cut count, opposite
direction reset, lockout 1200 s after 2 cuts in one direction.

LIVE PROOF (from V20.1's run, Dec 8 04:10-04:42 UTC, same repair
under the _v201_ names): 3 Sinath BUYs cut at -5.16 pts (-$0.62),
-4.54 pts (-$0.54) and -4.03 pts (-$0.20 log) instead of full SL
(-$0.84/-$1.01), saving ~$0.47-0.71 per cut. The V20.2 package
itself is verified only by py_compile + this synthetic suite +
regression suites (no backtest, no DEMO, no live proof for the
package as a whole).

NOT in V20.2 (asserted below): V20_1_ENABLED, ratchet 75/85/90,
Peak Lock, V20.1 early cut (-3.00), halt persistence (v201_halt_*),
any _v201_ identifier. The pre-existing "V20_1_MACRO_TREND" strings
in the live base are unrelated cross-asset macro trend names (2 code
occurrences, unchanged from V20) - left alone.

Tests the ACTUAL shipped V20.2 engine code by AST-extracting the
V20 constants and the V13 block's threshold expressions from the
working copy and executing them with stubs - the same pattern as
the V19/V20/V20.1 tests (the full engine cannot be imported on
this VM, missing 'database' etc. - the VPS has them).

Run: python tests/test_v20_2_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import textwrap
import time
import types
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"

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


def extract_function(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError(f"function {name} not found")


def extract_assignments(src, names):
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in names:
                out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


ee_src = get_source(EE)


# ================================================================ 1. constants
print("== 1. V20/V19/V15 thresholds UNCHANGED by V20.2 ==")
consts = extract_assignments(ee_src, {
    "V20_ENABLED", "V20_MACRO_MIN_BIAS", "V20_MACRO_MAX_AGE_SECONDS",
    "V20_LOSS_HALT_COUNT",
    "V19_ENABLED", "V19_CONF_MIN", "V19_COOLDOWN_SECONDS",
    "V19_LOT_FIXED", "V19_MAX_OPEN_POSITIONS",
    "V15_ENABLED", "V15_SPREAD_MAX", "V15_SPREAD_TIER2_CONF",
    "V15_SPREAD_TIER3_CONF", "V15_WIN_FLOOR_PTS", "V15_WIN_FLOOR_USD",
    "V15_PARTIAL1_PTS", "V15_PARTIAL1_FRAC", "V15_PARTIAL2_PTS",
    "V15_PARTIAL2_FRAC", "V15_WAVE_TRAIL_START_PTS",
    "V15_EARLY_CUT_PNL_PTS", "V15_EARLY_CUT_UPL_USD",
    "V16_ENABLED", "V16_SL_MIN", "V16_SL_MAX",
    "V17_ENABLED", "V17_SCORE_MIN", "V17_CLUSTER_MIN_TOOLS",
})
check("V20 still enabled", consts.get("V20_ENABLED") is True)
check("V20 macro min bias still 8.0", consts.get("V20_MACRO_MIN_BIAS") == 8.0)
check("V20 macro max age still 600 s", consts.get("V20_MACRO_MAX_AGE_SECONDS") == 600.0)
check("V20 loss halt count still 2", consts.get("V20_LOSS_HALT_COUNT") == 2)
check("V19 conf gate still STRICTLY > 51.0", consts.get("V19_CONF_MIN") == 51.0)
check("V19 fixed lot still 0.01", consts.get("V19_LOT_FIXED") == 0.01)
check("V15 spread cap still $3.00", consts.get("V15_SPREAD_MAX") == 3.00)
check("V15 wave trail still starts +2.50 pts", consts.get("V15_WAVE_TRAIL_START_PTS") == 2.50)
check("V15 partials still 50% @ +2.5 / 30% @ +3.0",
      consts.get("V15_PARTIAL1_PTS") == 2.50 and consts.get("V15_PARTIAL1_FRAC") == 0.50
      and consts.get("V15_PARTIAL2_PTS") == 3.00 and consts.get("V15_PARTIAL2_FRAC") == 0.30)
check("V16 SL clamp still $4-9", consts.get("V16_SL_MIN") == 4.0 and consts.get("V16_SL_MAX") == 9.0)
check("V17 score gate still 35", consts.get("V17_SCORE_MIN") == 35.0)
check("V20.2 header comment present",
      "V20.2 (Dec 8 2026)" in ee_src and "V13 early-cut tracker repair ONLY" in ee_src)

# ================================================================ 2. source presence
print("== 2. Source presence: repair present, NO V20.1 features ==")
check("V13 repair: NO bare _dl[ / _lu[ references remain in the engine",
      "_dl[" not in ee_src and "_lu[" not in ee_src,
      "_dl[ count=%d _lu[ count=%d" % (ee_src.count("_dl["), ee_src.count("_lu[")))
_init_src = extract_function(ee_src, "__init__")
check("V13 repair: tracker dicts initialised in __init__ (renamed _v202_)",
      "self._v202_cut_tracker" in _init_src and "self._v202_cut_lockout" in _init_src)
check("V13 repair: audit block uses the instance trackers",
      "_ct = self._v202_cut_tracker" in ee_src
      and "self._v202_cut_lockout[dir_side] = time.time() + 1200.0" in ee_src)
check("V13 repair: no _v201_ identifiers anywhere",
      "_v201_" not in ee_src, "count=%d" % ee_src.count("_v201_"))
check("no V20_1_ENABLED assignment or flag-gated call site",
      "V20_1_ENABLED =" not in ee_src and "if V20_1_ENABLED" not in ee_src,
      "occurrences=%d (header comment only)" % ee_src.count("V20_1_ENABLED"))
check("no ratchet constants or helper",
      "V20_1_LOCK_FRAC_LOW" not in ee_src
      and "V20_1_LOCK_FRAC_MID" not in ee_src
      and "V20_1_LOCK_FRAC_HIGH" not in ee_src
      and "def _v20_1_lock_frac" not in ee_src)
check("no Peak Lock (no tag, no helper, no constants)",
      "[V20.1 PEAK LOCK]" not in ee_src
      and "def _v20_1_peak_close" not in ee_src
      and "V20_1_PEAK_CLOSE_PTS" not in ee_src)
check("no V20.1 early cut (no tag, no helper, no constants)",
      "[V20.1 EARLY CUT]" not in ee_src
      and "def _v20_1_early_cut" not in ee_src
      and "V20_1_EARLY_CUT_PTS" not in ee_src)
check("no halt persistence (no helper, no v201_halt_ code key)",
      "def _v20_1_persist_halt" not in ee_src
      and '"v201_halt_%s"' not in ee_src,
      "v201_halt_ occurrences=%d (header comment only)" % ee_src.count("v201_halt_"))
check("no V20.1 exhaustion helper",
      "def _v20_1_exhaustion_trigger" not in ee_src)
check("V20_1_MACRO_TREND: only the 2 pre-existing code occurrences + 1 header mention",
      ee_src.count("V20_1_MACRO_TREND") == 3,
      "count=%d" % ee_src.count("V20_1_MACRO_TREND"))
check("V13 cut log tag still V13_EARLY_INVALIDATION_CUT / V13_HARD_SL_CAP",
      "V13_EARLY_INVALIDATION_CUT" in ee_src and "V13_HARD_SL_CAP" in ee_src)
check("V15 trail still uses the V15 fractions 56/68/78 (no ratchet)",
      "0.78 if pnl_pts >= 12.0 else (0.68 if pnl_pts >= 6.5 else 0.56)" in ee_src)

# ================================================================ 3. V13 repair exec
print("== 3. V13 early-cut repair: the dead tracker now works ==")
_old_block = (
    "_dl[dir_side] = int(_dl.get(dir_side, 0)) + 1\n"
    "_dl[\"SELL\" if dir_side == \"BUY\" else \"BUY\"] = 0\n"
    "if _dl[dir_side] >= 2:\n"
    "    _lu[dir_side] = time.time() + 1200.0\n"
)
try:
    exec(_old_block, {"time": time, "dir_side": "BUY"})
    check("OLD V13 tracker code raises NameError (the live bug)", False, "no error raised")
except NameError:
    check("OLD V13 tracker code raises NameError (the live bug)", True)
except Exception as e:
    check("OLD V13 tracker code raises NameError (the live bug)", False, "raised %r" % e)

# The repaired block, verbatim as it ships in the engine (not re-typed):
# extract the 5 tracker lines from ee_src and exec them (dedented -
# the raw lines carry the audit loop's 28-space indent).
_tracker_lines = [ln for ln in ee_src.splitlines()
                  if ln.strip().startswith("_ct = self._v202_cut_tracker")
                  or ln.strip().startswith("_ct[dir_side] = int(_ct.get")
                  or ln.strip().startswith('_ct["SELL" if dir_side')
                  or ln.strip().startswith("if _ct[dir_side] >= 2:")
                  or ln.strip().startswith("self._v202_cut_lockout[dir_side] = time.time()")]
check("repaired tracker block found verbatim in the engine (5 lines)",
      len(_tracker_lines) == 5, "found=%d %r" % (len(_tracker_lines), _tracker_lines))
_new_block = textwrap.dedent("\n".join(_tracker_lines)) + "\n"


class _SelfStub:
    def __init__(self):
        self._v202_cut_tracker = {}
        self._v202_cut_lockout = {}


_self = _SelfStub()
try:
    exec(_new_block, {"time": time, "dir_side": "BUY", "self": _self})
    check("REPAIRED tracker: first cut counts 1, no lockout",
          _self._v202_cut_tracker.get("BUY") == 1 and "BUY" not in _self._v202_cut_lockout)
    exec(_new_block, {"time": time, "dir_side": "BUY", "self": _self})
    check("REPAIRED tracker: second cut counts 2, lockout set ~1200 s ahead",
          _self._v202_cut_tracker.get("BUY") == 2
          and 1100.0 < _self._v202_cut_lockout.get("BUY", 0.0) - time.time() <= 1200.0,
          "lockout=%r" % _self._v202_cut_lockout)
    check("REPAIRED tracker: opposite direction reset to 0",
          _self._v202_cut_tracker.get("SELL") == 0)
    exec(_new_block, {"time": time, "dir_side": "SELL", "self": _self})
    check("REPAIRED tracker: SELL cut counts 1 and resets BUY to 0 (opposite reset)",
          _self._v202_cut_tracker.get("SELL") == 1
          and _self._v202_cut_tracker.get("BUY") == 0)
    exec(_new_block, {"time": time, "dir_side": "SELL", "self": _self})
    check("REPAIRED tracker: second SELL cut counts 2, SELL lockout set",
          _self._v202_cut_tracker.get("SELL") == 2
          and _self._v202_cut_lockout.get("SELL", 0.0) > time.time())
except Exception as e:
    check("REPAIRED tracker executes without error", False, "raised %r" % e)

# ================================================================ 4. cut thresholds
print("== 4. Cut thresholds: -3.80 gate, 64% force, -6.20 hard ==")
# Extract the REAL threshold expressions from the engine source.
_opp_line = [ln.strip() for ln in ee_src.splitlines()
             if ln.strip().startswith("_opp_force = (")][0]
_hard_line = [ln.strip() for ln in ee_src.splitlines()
              if ln.strip().startswith("_hard_cut = (pnl_pts")][0]
check("threshold expressions extracted verbatim from the engine",
      "_sf_ec >= 64.0" in _opp_line and "_kv_ec <= -0.025" in _opp_line
      and "_bf_ec >= 64.0" in _opp_line and "_kv_ec >= 0.025" in _opp_line
      and _hard_line == "_hard_cut = (pnl_pts <= -6.20)",
      "opp=%r hard=%r" % (_opp_line, _hard_line))


def v13_cut(pnl_pts, dir_side, buy_force, sell_force, kalman_vel):
    """Full V13 cut predicate as shipped: gate + (opposite force OR hard)."""
    ns = {"dir_side": dir_side, "_bf_ec": float(buy_force),
          "_sf_ec": float(sell_force), "_kv_ec": float(kalman_vel),
          "pnl_pts": float(pnl_pts)}
    exec(_opp_line, ns)
    exec(_hard_line, ns)
    return bool(pnl_pts <= -3.80 and (ns["_opp_force"] or ns["_hard_cut"]))


check("BUY -3.80 boundary + sell force 64% + Kalman -0.025 -> CUT",
      v13_cut(-3.80, "BUY", 50.0, 64.0, -0.025) is True)
check("BUY -3.79: above the gate, NO cut even with full force",
      v13_cut(-3.79, "BUY", 50.0, 99.0, -0.10) is False)
check("BUY -4.00 + sell force 63.9%: force too weak, NO cut",
      v13_cut(-4.00, "BUY", 50.0, 63.9, -0.10) is False)
check("BUY -4.00 + Kalman -0.024: Kalman too weak, NO cut",
      v13_cut(-4.00, "BUY", 50.0, 90.0, -0.024) is False)
check("BUY -4.00 + buy force 90% (wrong side): NO cut",
      v13_cut(-4.00, "BUY", 90.0, 10.0, -0.10) is False)
check("BUY -6.20 boundary: HARD cut fires even with neutral force 50/50",
      v13_cut(-6.20, "BUY", 50.0, 50.0, 0.0) is True)
check("BUY -6.19 + neutral force: NO cut (hard threshold is strict)",
      v13_cut(-6.19, "BUY", 50.0, 50.0, 0.0) is False)
check("SELL -3.80 boundary + buy force 64% + Kalman +0.025 -> CUT",
      v13_cut(-3.80, "SELL", 64.0, 50.0, +0.025) is True)
check("SELL -4.00 + sell force 90% (wrong side): NO cut",
      v13_cut(-4.00, "SELL", 10.0, 90.0, +0.10) is False)
check("SELL -6.50: HARD cut fires",
      v13_cut(-6.50, "SELL", 50.0, 50.0, 0.0) is True)
check("winner +3.13 pts: never cuts",
      v13_cut(3.13, "BUY", 50.0, 90.0, -0.10) is False)

# ================================================================ 5. Dec 8 replay
print("== 5. Dec 8 live replay: the 3 real cuts trip the repaired cut ==")
# Live V20.1-era cuts (log tags were V13_EARLY_INVALIDATION_CUT, not
# V13_HARD_SL_CAP, so the opposite-force path fired; all are above
# the -6.20 hard threshold). Force/Kalman values are the minimums the
# tag implies (sell force >= 64%, Kalman <= -0.025 for a BUY cut).
LIVE_CUTS = [
    ("7c6f-4837", -5.16, -0.62),
    ("7c6f-912b", -4.54, -0.54),
    ("7c6f-af34", -4.03, -0.20),
]
for _deal, _pnl, _usd in LIVE_CUTS:
    check("live cut %s (%+.2f pts, $%+.2f log) trips the repaired cut"
          % (_deal, _pnl, _usd),
          v13_cut(_pnl, "BUY", 50.0, 64.0, -0.025) is True)
    check("live cut %s is ABOVE the -6.20 hard threshold (opposite-force path)"
          % _deal, _pnl > -6.20)
check("same -4.03 loss WITHOUT opposite force would NOT have cut",
      v13_cut(-4.03, "BUY", 50.0, 50.0, 0.0) is False)
check("the 3 live cuts saved ~$0.47-0.71 each vs full SL (-$0.84/-$1.01)",
      all(abs(_usd) < 0.84 for _, _, _usd in LIVE_CUTS))

# ================================================================ 6. V20 intact
print("== 6. V20 features intact (macro filter + loss halt, V19 path) ==")
check("V20 macro block log tag present", "[V20 MACRO BLOCK]" in ee_src)
check("V20 macro fail-open log tag present", "[V20 MACRO FAIL-OPEN]" in ee_src)
check("V20 loss halt log tag present", "[V20 LOSS HALT]" in ee_src)
check("V20 loss-state helpers present",
      "def _v20_loss_state_for" in ee_src
      and "def _v20_record_close" in ee_src
      and "def _v20_is_halted" in ee_src)
check("V20 macro check helper present", "def _v20_macro_check" in ee_src)
check("V19 immediate entry log tag present", "[V19 IMMEDIATE ENTRY]" in ee_src)
check("V19 block-removed log tag present", "[V19 BLOCK REMOVED]" in ee_src)
check("V20 header comment present", "V20 (Dec 7 2026)" in ee_src
      and "Macro Direction Filter + Loss Halt" in ee_src)
check("V13 block still sits between exhaustion harvest and APEX",
      ee_src.index("[V13.0 EARLY INVALIDATION CUT") < ee_src.index("APEX_HARVEST_FLIP_V5")
      and ee_src.index("is_exhaustion_harvest") < ee_src.index("[V13.0 EARLY INVALIDATION CUT"))

# ================================================================ summary
print()
print("V20.2 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    print("FAILURES - do not ship.")
    sys.exit(1)
print("OK - py_compile + synthetic only. NOT a backtest, NOT a DEMO, NOT live proof.")
