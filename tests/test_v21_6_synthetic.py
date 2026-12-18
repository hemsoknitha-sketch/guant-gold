"""Quant Gold V21.6 synthetic tests (NOT a live/backtest).

V21.6 (Dec 18 2026, Sinath's decision) changes ONE thing on top of
V21.5 (live, commit d37816b): the MTF alignment rule in
execution/v21_structure.py mtf_alignment().

  Before (V21.4/V21.5): BUY aligned iff M15+H1+D1 all TREND_UP;
      SELL iff all three TREND_DOWN. Overnight Dec 17-18 journal:
      aligned=None 1072, aligned BUY/SELL 0, DIRECTION VETO 324,
      PENDING ARMED 14, RELEASED 0 — D1 sat in RANGE while gold
      moved $3662->$3716->$3679, so allowed_direction stayed None
      and the system was silent all night.
  V21.6: BUY aligned iff M15+H1 both TREND_UP; SELL iff both
      TREND_DOWN. D1/H2/H3/H4/H6/H8/W1/MN reported in the
      table/bull/bear lists but no longer veto. RANGE/missing on
      M15 or H1 -> None.

ALL other rules unchanged: V21.5 exit (noise band, trail, partial
disabled, TP ratchet locks), direction veto, release proximity +
R:R >= 2.0 + consumption, flip CHoCH gate, size floor 0.25 oz,
SIZE BLOCK <= $10, macro filter, loss halt, spread tiers.

Run: python tests/test_v21_6_synthetic.py  (from the repo root)
"""
import ast
import sys
import time
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
MOD = REPO + "/execution/v21_structure.py"

sys.path.insert(0, REPO + "/execution")
import v21_structure as v  # noqa: E402  (pure stdlib module)
import v21_5_exit as x  # noqa: E402  (pure stdlib module)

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
    raise AssertionError("function %s not found" % name)


ee_src = get_source(EE)
mod_src = get_source(MOD)


def S(**kw):
    """states dict from tf=regime shorthand."""
    return {tf: {"regime": r} for tf, r in kw.items()}


UP, DOWN, RNG = "TREND_UP", "TREND_DOWN", "RANGE"

# ================================================================ 1. New alignment rule
print("== 1. V21.6 alignment: M15+H1 agreement only, D1 no veto ==")

# The Dec 17-18 overnight block case: M15/H1 up, D1 RANGE -> was
# None under V21.4/V21.5, must now align BUY.
_al = v.mtf_alignment(S(M15=UP, H1=UP, D1=RNG, H2=DOWN, H4=DOWN, W1=RNG))
check("overnight block case: M15/H1 up + D1 RANGE -> aligned BUY",
      _al["aligned"] == "BUY", str(_al))
check("D1 still reported in table/range list (visibility kept)",
      _al["table"].get("D1") == RNG and "D1" in _al["range"]
      and "H2" in _al["bear"] and "M15" in _al["bull"], str(_al))

check("M15/H1 up + D1 opposing down -> BUY (D1 no veto)",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=DOWN))["aligned"] == "BUY")
check("mirror: M15/H1 down + D1 RANGE -> aligned SELL",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=RNG))["aligned"] == "SELL")
check("mirror: M15/H1 down + D1 opposing up -> SELL (D1 no veto)",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=UP))["aligned"] == "SELL")
check("plain M15+H1 agreement, nothing else present -> BUY",
      v.mtf_alignment(S(M15=UP, H1=UP))["aligned"] == "BUY")
check("plain M15+H1 agreement, nothing else present -> SELL",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN))["aligned"] == "SELL")
check("full agreement incl. D1 still aligns (no regression)",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=UP))["aligned"] == "BUY"
      and v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=DOWN))["aligned"] == "SELL")

# RANGE / opposing / missing on M15 or H1 -> None.
check("M15 RANGE -> None (even H1/D1 up)",
      v.mtf_alignment(S(M15=RNG, H1=UP, D1=UP))["aligned"] is None)
check("M15 RANGE -> None (even H1/D1 down)",
      v.mtf_alignment(S(M15=RNG, H1=DOWN, D1=DOWN))["aligned"] is None)
check("H1 RANGE breaks BUY alignment",
      v.mtf_alignment(S(M15=UP, H1=RNG, D1=UP))["aligned"] is None)
check("H1 RANGE breaks SELL alignment",
      v.mtf_alignment(S(M15=DOWN, H1=RNG, D1=DOWN))["aligned"] is None)
check("H1 opposing breaks alignment both ways",
      v.mtf_alignment(S(M15=UP, H1=DOWN, D1=UP))["aligned"] is None
      and v.mtf_alignment(S(M15=DOWN, H1=UP, D1=DOWN))["aligned"] is None)
check("missing M15 or H1 state -> None (no guessing)",
      v.mtf_alignment(S(H1=UP, D1=UP))["aligned"] is None
      and v.mtf_alignment(S(M15=UP, D1=UP))["aligned"] is None
      and v.mtf_alignment(S(M15=UP))["aligned"] is None)
check("empty / None / malformed input -> None, never raises",
      v.mtf_alignment({})["aligned"] is None
      and v.mtf_alignment(None)["aligned"] is None
      and v.mtf_alignment({"M15": None, "H1": {}, "D1": {"regime": "?"}})["aligned"] is None)
check("return shape unchanged (table/bull/bear/range/aligned)",
      set(v.mtf_alignment(S(M15=UP, H1=UP, D1=RNG)).keys())
      == {"table", "bull", "bear", "range", "aligned"})

# ================================================================ 2. allowed_direction through the UNCHANGED gate
print("== 2. allowed_direction flows through the V21.3 release gate ==")


class _FakeEng:
    """Same stand-in as test_v21_4_synthetic.py section 2."""

    def __init__(self, allowed, entries=None, atr_m15=2.5):
        self._v21_3_allowed_direction = allowed
        self._entries = list(entries or [])
        self._v21_3_atr_m15 = atr_m15

    def _v21_3_invalidated(self, direction, price):
        return v.is_invalidated(direction, price, self._entries,
                                self._v21_3_atr_m15)


def _exec_gate(fn_name, ns_extra):
    src = extract_function(ee_src, fn_name)
    ns = {"time": time}
    ns.update(ns_extra)
    exec(src, ns)
    return ns[fn_name]


_release_gate = _exec_gate("_v21_3_release_gate", {
    "V21_ENABLED": True, "_V21": True, "V21_TP_MIN_R": 2.00,
    "v21_release_rr": v.v21_release_rr,
})
_PEND_BUY = {"direction": "BUY", "trigger": 3797.30, "sl": 3793.30,
             "tp": 3805.30, "ttl_seconds": 900.0, "armed_ts": 1000.0,
             "level_kind": "BOS_RETEST", "level_tf": "M5", "tier": "A"}
_PEND_SELL = {"direction": "SELL", "trigger": 3797.30, "sl": 3801.30,
              "tp": 3789.30, "ttl_seconds": 900.0, "armed_ts": 1000.0,
              "level_kind": "BOS_RETEST", "level_tf": "M5", "tier": "A"}

# Overnight block case end-to-end: M15/H1 up, D1 RANGE -> aligned
# BUY -> BUY release allowed, SELL release still vetoed.
_allowed = v.mtf_alignment(S(M15=UP, H1=UP, D1=RNG))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("aligned BUY (D1 RANGE): BUY release allowed through One Brain gate",
      _allowed == "BUY" and _ok, _why)
_ok, _why = _release_gate(_FakeEng(_allowed), "SELL", dict(_PEND_SELL), 3797.30)
check("aligned BUY: SELL release still DIRECTION VETOED",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)

_allowed = v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=RNG))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "SELL", dict(_PEND_SELL), 3797.30)
check("aligned SELL (D1 RANGE): SELL release allowed through One Brain gate",
      _allowed == "SELL" and _ok, _why)
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("aligned SELL: BUY release still DIRECTION VETOED",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)

_allowed = v.mtf_alignment(S(M15=UP, H1=RNG, D1=UP))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("not aligned (H1 RANGE): BUY release vetoed, no guessing",
      _allowed is None and not _ok
      and "[V21.3 DIRECTION VETO]" in _why, _why)

# R:R gate still binds under the new alignment.
_ok, _why = _release_gate(_FakeEng("BUY"), "BUY", dict(_PEND_BUY), 3797.50)
check("aligned BUY but R:R 1.86 at release price -> RR GATE still refuses",
      not _ok and "[V21.3 RR GATE]" in _why, _why)

# ================================================================ 3. V21.5 exit behavior unchanged
print("== 3. V21.5 exit rules untouched ==")
check("trail distance still max($3.00, 1.0xATR_M15) cap $6.50",
      x.v21_5_trail_distance(None) == 3.00
      and x.v21_5_trail_distance(4.0) == 4.00
      and x.v21_5_trail_distance(9.0) == 6.50)
check("no harvest inside noise band (peak +$1.20 pullback kept)",
      not x.v21_5_harvest_allowed(1.20, 0.50))
check("early cut still beyond noise (adverse -$2.50 no cut)",
      not x.v21_5_early_cut(-2.50, True))
check("rescue threshold still system -4.50 / manual -2.00",
      x.v21_5_rescue_threshold_pts(False) == -4.50
      and x.v21_5_rescue_threshold_pts(True) == -2.00)
check("partial close still disabled in engine (runner kept)",
      "[V21.5 RUNNER KEPT]" in ee_src)

# ================================================================ 4. Scope guards
print("== 4. Scope: only mtf_alignment changed ==")
check("V21.6 marker documented in v21_structure.py",
      "V21.6: M15+H1" in mod_src)
check("D1 no longer in the alignment condition",
      'and table.get("D1")' not in mod_src)
check("engine still derives allowed_direction from mtf_alignment",
      "mtf_alignment(states)" in ee_src
      and "_v21_3_allowed_direction" in ee_src)
check("STRUCTURE log still prints aligned= (log-visible basis kept)",
      "aligned=%s" in ee_src)
check("size floor / SIZE BLOCK constants untouched",
      "V21_3_MIN_SIZE_OZ" in ee_src and "[V21.3 SIZE BLOCK]" in ee_src)
check("arm tolerance unchanged (max $2.00, 0.50x ATR_M15)",
      v.arm_tolerance(2.5) == 2.00 and v.arm_tolerance(8.0) == 4.00)
check("R:R helper unchanged",
      v.v21_release_rr("BUY", 3797.30, 3793.30, 3805.30) == 2.00)

print()
print("V21.6 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    raise SystemExit(1)
print("ALL V21.6 SYNTHETIC TESTS PASSED")
