"""Quant Gold V21.4 synthetic tests (NOT a live/backtest).

V21.4 (Dec 15 2026, Sinath's decision) changes ONE thing on top of
V21.3 (live, commit 4ff620b): the MTF alignment rule in
execution/v21_structure.py mtf_alignment().

  Before: BUY aligned = M15 TREND_UP and NO higher TF (H1..MN)
      TREND_DOWN (H1-MN unanimity). Live Dec 9-15 this almost
      never held (H2 TREND_DOWN vetoed every BUY for days), so
      allowed_direction stayed None and the V21.3 One Brain veto
      refused every legacy/V16/V17 entry.
  V21.4: BUY aligned iff M15+H1+D1 are ALL TREND_UP; SELL iff
      all three are TREND_DOWN. H2/H3/H4/H6/H8/W1/MN no longer
      veto. RANGE/missing on M15/H1/D1 -> None.

ALL other V21.3 rules are unchanged (direction veto, shared
invalidation, flip CHoCH gate, release proximity + R:R >= 2.0 +
consumption, flip fix, size floor 0.25 oz, SIZE BLOCK <= $10,
macro filter, loss halt, spread tiers). This suite proves the new
alignment rule AND that allowed_direction still flows through the
unchanged V21.3 release gate (exec'd from the engine, same harness
pattern as test_v21_3_synthetic.py).

Run: python tests/test_v21_4_synthetic.py  (from the repo root)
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
print("== 1. V21.4 alignment: M15+H1+D1 agreement only ==")

# The Dec 9-15 live block case: M15/H1/D1 up, H2 down -> was None
# under unanimity, must now align BUY.
_al = v.mtf_alignment(S(M15=UP, H1=UP, D1=UP, H2=DOWN, H3=DOWN,
                        H4=DOWN, H6=DOWN, H8=DOWN, W1=DOWN, MN=DOWN))
check("Dec 9 block case: M15/H1/D1 up + H2..MN all down -> aligned BUY",
      _al["aligned"] == "BUY", str(_al))
check("bull/bear table still reports every TF (visibility kept)",
      "H2" in _al["bear"] and "MN" in _al["bear"]
      and _al["table"].get("H2") == DOWN and "M15" in _al["bull"],
      str(_al))

_al = v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=DOWN, H2=UP, H4=UP, W1=UP))
check("mirror: M15/H1/D1 down + H2/H4/W1 up -> aligned SELL",
      _al["aligned"] == "SELL", str(_al))

check("plain agreement, no other TFs present -> BUY",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=UP))["aligned"] == "BUY")
check("plain agreement, no other TFs present -> SELL",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=DOWN))["aligned"] == "SELL")

# RANGE / opposing / missing on any of the three -> None.
check("H1 RANGE breaks BUY alignment",
      v.mtf_alignment(S(M15=UP, H1=RNG, D1=UP))["aligned"] is None)
check("V21.6: D1 RANGE no longer breaks BUY alignment",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=RNG))["aligned"] == "BUY")
check("H1 opposing (down) breaks BUY alignment",
      v.mtf_alignment(S(M15=UP, H1=DOWN, D1=UP))["aligned"] is None)
check("V21.6: D1 opposing (down) no longer breaks BUY alignment",
      v.mtf_alignment(S(M15=UP, H1=UP, D1=DOWN))["aligned"] == "BUY")
check("H1 RANGE breaks SELL alignment",
      v.mtf_alignment(S(M15=DOWN, H1=RNG, D1=DOWN))["aligned"] is None)
check("V21.6: D1 opposing (up) no longer breaks SELL alignment",
      v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=UP))["aligned"] == "SELL")
check("M15 RANGE -> never aligned (even H1/D1 agree up)",
      v.mtf_alignment(S(M15=RNG, H1=UP, D1=UP))["aligned"] is None)
check("M15 RANGE -> never aligned (even H1/D1 agree down)",
      v.mtf_alignment(S(M15=RNG, H1=DOWN, D1=DOWN))["aligned"] is None)
check("M15 against H1/D1 -> None",
      v.mtf_alignment(S(M15=DOWN, H1=UP, D1=UP))["aligned"] is None
      and v.mtf_alignment(S(M15=UP, H1=DOWN, D1=DOWN))["aligned"] is None)
check("missing H1 state -> None; missing D1 still aligns (V21.6)",
      v.mtf_alignment(S(M15=UP, D1=UP))["aligned"] is None
      and v.mtf_alignment(S(M15=UP, H1=UP))["aligned"] == "BUY"
      and v.mtf_alignment(S(M15=UP))["aligned"] is None)
check("empty / None / malformed input -> None, never raises",
      v.mtf_alignment({})["aligned"] is None
      and v.mtf_alignment(None)["aligned"] is None
      and v.mtf_alignment({"M15": None, "H1": {}, "D1": {"regime": "?"}})["aligned"] is None)
check("return shape unchanged (table/bull/bear/range/aligned)",
      set(v.mtf_alignment(S(M15=UP, H1=UP, D1=UP)).keys())
      == {"table", "bull", "bear", "range", "aligned"})

# ================================================================ 2. allowed_direction through the UNCHANGED V21.3 gate
print("== 2. allowed_direction flows through the V21.3 release gate ==")


class _FakeEng:
    """Same stand-in as test_v21_3_synthetic.py section 7."""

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

# Dec 9 block case end-to-end: alignment now BUY -> legacy/V16 BUY
# release allowed, SELL release still vetoed.
_allowed = v.mtf_alignment(S(M15=UP, H1=UP, D1=UP, H2=DOWN))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("aligned BUY (H2 down): BUY release allowed through One Brain gate",
      _allowed == "BUY" and _ok, _why)
_ok, _why = _release_gate(_FakeEng(_allowed), "SELL", dict(_PEND_SELL), 3797.30)
check("aligned BUY: SELL release still DIRECTION VETOED",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)

_allowed = v.mtf_alignment(S(M15=DOWN, H1=DOWN, D1=DOWN, H2=UP))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "SELL", dict(_PEND_SELL), 3797.30)
check("aligned SELL (H2 up): SELL release allowed through One Brain gate",
      _allowed == "SELL" and _ok, _why)
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("aligned SELL: BUY release still DIRECTION VETOED",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)

_allowed = v.mtf_alignment(S(M15=UP, H1=RNG, D1=UP))["aligned"]
_ok, _why = _release_gate(_FakeEng(_allowed), "BUY", dict(_PEND_BUY), 3797.30)
check("not aligned (H1 RANGE): BUY release vetoed, no guessing",
      _allowed is None and not _ok
      and "[V21.3 DIRECTION VETO]" in _why, _why)

# Other V21.3 gates still bind under the new alignment: R:R < 2.0 at
# the release price is refused even when aligned.
_ok, _why = _release_gate(_FakeEng("BUY"), "BUY", dict(_PEND_BUY), 3797.50)
check("aligned BUY but R:R 1.86 at release price -> RR GATE still refuses",
      not _ok and "[V21.3 RR GATE]" in _why, _why)

# ================================================================ 3. Scope guards: nothing else changed
print("== 3. Scope: V21.3 rules untouched, engine unchanged ==")
check("V21.4 marker documented in v21_structure.py",
      "V21.4" in mod_src and "M15+H1+D1" in mod_src)
check("old unanimity code is gone (no higher-TF veto list)",
      'higher = ["H1", "H2"' not in mod_src)
check("engine still derives allowed_direction from mtf_alignment",
      "mtf_alignment(states)" in ee_src
      and "_v21_3_allowed_direction" in ee_src)
check("STRUCTURE log still prints aligned= (log-visible basis kept)",
      "aligned=%s" in ee_src)
check("size floor / SIZE BLOCK constants untouched",
      "V21_3_MIN_SIZE_OZ" in ee_src and "[V21.3 SIZE BLOCK]" in ee_src)
check("release proximity + consumption tags untouched",
      "[V21.3 PROXIMITY WAIT]" in ee_src or "[V21.3 PROXIMITY WAIT]" in mod_src)
check("arm tolerance unchanged (max $2.00, 0.50x ATR_M15)",
      v.arm_tolerance(2.5) == 2.00 and v.arm_tolerance(8.0) == 4.00)
check("R:R helper unchanged",
      v.v21_release_rr("BUY", 3797.30, 3793.30, 3805.30) == 2.00)

print()
print("V21.4 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    raise SystemExit(1)
print("ALL V21.4 SYNTHETIC TESTS PASSED")
