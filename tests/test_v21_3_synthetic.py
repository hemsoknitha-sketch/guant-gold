"""Quant Gold V21.3 synthetic tests (NOT a live/backtest).

V21.3 "One Brain" (Dec 9 2026) is the unified-decision-authority
release on top of V21.2 (live, commit d4ca7b4). Live Dec 9, V21.2
armed + released for the FIRST time — but the release CHASED $32
above the trigger (trigger $3736.24, released @ $3768.65, 0.4R, SL
$36 away) and the SAME pending re-released 4x (07:49-07:52,
0.4R -> 0.3R), and V16 armed a counter-trend SELL while V21 armed
BUY. V21.3 fixes the cooperation, not the structure math:

  Rule 1 — one decision authority: legacy / V16 / V17 new entries
      only when their direction == the V21 aligned direction.
  Rule 2 — shared invalidation: V21-invalidated levels bind ALL
      paths (directed entries, 1 h TTL).
  Rule 3 — a flip needs the authority to have turned AND a recent
      M15 CHoCH in the new direction (V21ChoCHTracker, 1 h).
  Rule 4 — release proximity (no chase beyond the arm tolerance),
      R:R >= 2.0 at the ACTUAL release price, pending consumed on
      release (no re-release until its TTL expires).
  Rule 5 — flip fix: 10 min min hold, guards apply to flips,
      invalidated target refused, 30 min flip cooldown, R:R >= 1.5.
  Rule 6 — R:R >= 2.0 at the actual entry price on ALL new entries.
  Rule 7 — no forced trades (implemented by Rules 1+4; no code).
  Rule 8 — size floor 0.25 oz per layer when live avail > $10
      (no new entries at <= $10).

Tests the ACTUAL shipped V21.3 code: the module
(execution/v21_structure.py, pure stdlib) is imported directly, and
the engine wiring is verified by AST-extraction from
execution/execution_engine.py — the same pattern as the V21/V21.1/
V21.2 tests (the full engine cannot be imported on this VM, missing
'database' etc. - the VPS has them). Engine gate methods
(_v21_3_release_gate, _v21_3_flip_gate, apply_size_floor) are exec'd
with a fake self so their BEHAVIOUR is tested, not just their text.

Run: python tests/test_v21_3_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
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


def ast_names(src):
    """All identifier names used in a source string (code, not comments)."""
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


ee_src = get_source(EE)
mod_src = get_source(MOD)


def mk(o, h, l, c):
    return {"open": o, "high": h, "low": l, "close": c}


def _m1_series(final_body, final_open):
    """12 rising closed M1 candles from ~3795.0, then one closed
    candle beyond the 3797.30 trigger with the given body, then a
    forming bar (as live). Level crossings of 3797.30: exactly 1."""
    out = []
    base = 3795.0
    for i in range(12):
        c = base + i * 0.2
        out.append(mk(c - 0.1, c + 0.3, c - 0.3, c))
    out.append(mk(final_open, final_open + final_body + 0.2,
                  final_open - 0.2, final_open + final_body))
    out.append(mk(final_open + final_body, final_open + final_body + 0.4,
                  final_open + final_body - 0.3,
                  final_open + final_body + 0.2))
    return out


# A BUY pending on the 3797.30 trigger with a $4.00 SL and an $8.00
# TP (2.0R at the trigger). The _m1_series fixture closes beyond the
# trigger with a 1.0 ATR body, so the pre-V21.3 checks all pass and
# only the V21.3 gates can refuse it.
_PEND = {"direction": "BUY", "trigger": 3797.30, "sl": 3793.30,
         "tp": 3805.30, "ttl_seconds": 900.0, "armed_ts": 1000.0,
         "level_kind": "BOS_RETEST", "level_tf": "M5", "tier": "A"}
_M1 = _m1_series(1.0, 3797.0)


# ================================================================ 1. Module constants / R:R helper
print("== 1. V21.3 constants + v21_release_rr ==")
check("release R:R gate constant is 2.0 (V21_TP_MIN_R, reused)",
      v.V21_TP_MIN_R == 2.00)
check("CHoCH confirmation max age is 1 h (3600 s)",
      v.V21_CHOCH_CONFIRM_MAX_AGE_SECONDS == 3600.0)
check("arm tolerance is UNCHANGED (max $2.00, 0.50x ATR_M15)",
      v.arm_tolerance(2.5) == 2.00 and v.arm_tolerance(8.0) == 4.00)
check("v21_release_rr BUY: (TP-entry)/(entry-SL)",
      v.v21_release_rr("BUY", 3797.30, 3793.30, 3805.30) == 2.00
      and v.v21_release_rr("BUY", 3797.50, 3793.30, 3805.30) == 1.86)
check("v21_release_rr SELL is the mirror",
      v.v21_release_rr("SELL", 3797.30, 3801.30, 3789.30) == 2.00
      and v.v21_release_rr("SELL", 3797.10, 3801.30, 3789.30) == 1.86)
check("v21_release_rr returns 0.0 on bad input / zero risk / negative reward",
      v.v21_release_rr("BUY", 3797.30, 3797.30, 3805.30) == 0.0
      and v.v21_release_rr("BUY", 3797.30, 3793.30, 3797.30) == 0.0
      and v.v21_release_rr("HOLD", 3797.30, 3793.30, 3805.30) == 0.0
      and v.v21_release_rr("BUY", None, None, None) == 0.0)


# ================================================================ 2. Rule 4a — release proximity
print("== 2. Rule 4a: release proximity (no chase) ==")
# Dec 9 live replay: trigger $3736.24, released @ $3768.65 — $32.41
# away. The proximity gate must refuse it BEFORE the M1 checks.
_far = {"direction": "BUY", "trigger": 3736.24, "sl": 3732.24,
        "tp": 3784.30, "ttl_seconds": 3600.0, "armed_ts": 1000.0,
        "level_kind": "RANGE_LOW", "level_tf": "M15", "tier": "B"}
_ok, _why = v.confirm_release(_far, _M1, 3768.65, 0.50, 1.0,
                              atr_m15=2.5, sl=3732.24, tp=3784.30)
check("Dec 9 replay: release $32.41 above the trigger is refused",
      not _ok and "[V21.3 PROXIMITY WAIT]" in _why, _why)
check("Dec 9 replay: the refusal names the distance and the tolerance",
      "32.41" in _why and "2.00" in _why, _why)
# Near price (within the $2.00 arm tolerance) passes the proximity
# gate and reaches the M1 checks — with the fixture it releases.
_ok, _why = v.confirm_release(_PEND, _M1, 3797.30, 0.50, 1.0,
                              atr_m15=2.5, sl=3793.30, tp=3805.30)
check("price at the trigger (R:R exactly 2.0) releases",
      _ok, _why)
_ok, _why = v.confirm_release(_PEND, _M1, 3798.90, 0.50, 1.0,
                              atr_m15=2.5, sl=3793.30, tp=3805.30)
check("price $1.60 above the trigger (inside $2.00) passes proximity (R:R then decides)",
      "PROXIMITY" not in _why, _why)
# Without atr_m15 the proximity gate is skipped (exact V21/V21.1/
# V21.2 behaviour for callers that do not pass it).
_ok, _why = v.confirm_release(_far, _M1, 3768.65, 0.50, 1.0)
check("without atr_m15 the proximity gate is skipped (back-compat)",
      "PROXIMITY" not in _why, _why)


# ================================================================ 3. Rule 4b/6 — R:R at the release price
print("== 3. Rule 4b/6: R:R >= 2.0 at the ACTUAL release price ==")
# At $3797.50 the same pending is 1.86R (SL $4.20 away, TP $7.80) —
# the trigger said 2.0R, the release price says 1.86R. Refused.
_ok, _why = v.confirm_release(_PEND, _M1, 3797.50, 0.50, 1.0,
                              atr_m15=2.5, sl=3793.30, tp=3805.30)
check("R:R 1.86 at the release price is refused",
      not _ok and "[V21.3 RR GATE]" in _why, _why)
check("the R:R refusal logs the computed R:R and the SL/TP",
      "1.86" in _why and "3793.30" in _why and "3805.30" in _why, _why)
# Without sl/tp the R:R gate is skipped (back-compat for callers
# that cannot read SL/TP).
_ok, _why = v.confirm_release(_PEND, _M1, 3797.50, 0.50, 1.0,
                              atr_m15=2.5)
check("without sl/tp the R:R gate is skipped (back-compat)",
      _ok, _why)


# ================================================================ 4. Rule 4c — pending consumed on release
print("== 4. Rule 4c: pending consumed on release (no re-release) ==")
_book = v.V21PendingBook()
_p = dict(_PEND)
check("arm stores the pending",
      _book.arm(_p) is not None and len(_book.all()) == 1)
check("consume removes it and records the consumed pair",
      _book.consume(_p, now=1000.0) is True and _book.all() == []
      and _book.is_consumed("BUY", 3736.24, now=1100.0) is False
      and _book.is_consumed("BUY", 3797.30, now=1100.0) is True)
check("re-arm of the consumed pair is refused inside its TTL",
      _book.arm(dict(_PEND, armed_ts=1100.0)) is None)
check("re-arm of the consumed pair is allowed after its TTL (900 s)",
      _book.arm(dict(_PEND, armed_ts=2000.0)) is not None)
check("consume of a pending that is not in the book returns False",
      _book.consume({"direction": "SELL", "trigger": 3700.0,
                     "ttl_seconds": 900.0}, now=2000.0) is False)
check("expire prunes consumed records past their TTL",
      _book.expire(now=3000.0) is not None
      and _book.is_consumed("BUY", 3797.30, now=3000.0) is False)


# ================================================================ 5. Rule 2 — shared invalidation
print("== 5. Rule 2: directed invalidated levels ==")
_dec = {"grabs": [{"kind": "BSL", "level": 3790.0, "idx": 5, "close": 3789.0},
                  {"kind": "SSL", "level": 3780.0, "idx": 3, "close": 3781.0}],
        "fake_bos": [{"direction": "SELL", "level": 3770.0, "idx": 7}],
        "pools": []}
_entries = v.invalidated_level_entries(_dec, now=1000.0)
check("BSL grab invalidates BUY, SSL grab invalidates SELL, fake BOS its own direction",
      ("BUY", 3790.0, 4600.0) in _entries
      and ("SELL", 3780.0, 4600.0) in _entries
      and ("SELL", 3770.0, 4600.0) in _entries,
      "_entries=%r" % (_entries,))
check("is_invalidated: BUY $0.50 from a BSL level (inside $2.00 arm tol)",
      v.is_invalidated("BUY", 3790.50, _entries, 2.5, now=1000.0) is True)
check("is_invalidated: SELL at the SAME price is NOT invalidated (direction matters)",
      v.is_invalidated("SELL", 3790.50, _entries, 2.5, now=1000.0) is False)
check("is_invalidated: SELL $0.50 from the fake-BOS level is invalidated",
      v.is_invalidated("SELL", 3770.50, _entries, 2.5, now=1000.0) is True)
check("is_invalidated: $3.50 away is outside the $2.00 tolerance",
      v.is_invalidated("BUY", 3793.50, _entries, 2.5, now=1000.0) is False)
check("is_invalidated: wider ATR widens the tolerance ($4.00 at ATR 8.0)",
      v.is_invalidated("BUY", 3793.50, _entries, 8.0, now=1000.0) is True)
check("is_invalidated: entries expire after the 1 h TTL",
      v.is_invalidated("BUY", 3790.50, _entries, 2.5, now=5000.0) is False)
check("invalidated_level_entries / is_invalidated fail open on bad input",
      v.invalidated_level_entries(None) == []
      and v.invalidated_level_entries({}) == []
      and v.is_invalidated("BUY", 3790.50, None, 2.5) is False
      and v.is_invalidated("BUY", 3790.50, _entries, None) is False)


# ================================================================ 6. Rule 3 — CHoCH tracker
print("== 6. Rule 3: V21ChoCHTracker ==")
_trk = v.V21ChoCHTracker()
check("no CHoCH observed yet -> nothing confirmed",
      _trk.confirmed("BUY", now=1000.0) is False
      and _trk.last_ts("BUY") is None)
_m15 = {"last_choch": {"idx": 100, "direction": "BUY", "level": 3780.0}}
_trk.observe({"M15": _m15}, now=1000.0)
check("M15 CHoCH BUY observed -> BUY confirmed, SELL not",
      _trk.confirmed("BUY", now=1100.0) is True
      and _trk.confirmed("SELL", now=1100.0) is False
      and _trk.last_ts("BUY") == 1000.0)
_trk.observe({"M15": _m15}, now=2000.0)
check("re-observing the SAME event does not move the timestamp",
      _trk.last_ts("BUY") == 1000.0)
check("CHoCH stays confirmed inside 1 h, expires after it",
      _trk.confirmed("BUY", now=4600.0) is True
      and _trk.confirmed("BUY", now=4601.0) is False)
_m15_sell = {"last_choch": {"idx": 105, "direction": "SELL", "level": 3775.0}}
_trk.observe({"M15": _m15_sell}, now=2000.0)
check("a NEW CHoCH in the other direction is tracked separately",
      _trk.confirmed("SELL", now=2100.0) is True
      and _trk.confirmed("BUY", now=2100.0) is True)
check("observe never raises on bad input",
      _trk.observe(None, now=3000.0) is None
      and _trk.observe({"M15": {}}, now=3000.0) is None
      and _trk.observe({"M15": {"last_choch": {"idx": -1}}}, now=3000.0) is None)


# ================================================================ 7. Rule 1/2/6 — engine release gate (exec'd)
print("== 7. Rule 1/2/6: _v21_3_release_gate behaviour (V16/V17) ==")


class _FakeEng:
    """Minimal engine stand-in for the exec'd gate methods: the
    attributes the real engine stores (_v21_3_allowed_direction,
    _v21_3_invalidated entries + ATR) and the helper the gate calls."""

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
# (1) legacy/V16 entry suppressed when aligned=None.
_ok, _why = _release_gate(_FakeEng(None), "BUY", dict(_PEND), 3797.30)
check("(1) release suppressed when aligned=None",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)
# (2) legacy/V16 entry allowed when aligned agrees.
_ok, _why = _release_gate(_FakeEng("BUY"), "BUY", dict(_PEND), 3797.30)
check("(2) release allowed when aligned agrees (R:R exactly 2.0)",
      _ok, _why)
# (3) legacy/V16 entry suppressed when aligned opposes.
_ok, _why = _release_gate(_FakeEng("SELL"), "BUY", dict(_PEND), 3797.30)
check("(3) release suppressed when aligned opposes",
      not _ok and "[V21.3 DIRECTION VETO]" in _why, _why)
# (4) entry refused into an invalidated level.
_inv_entries = v.invalidated_level_entries(_dec)  # real now: the gate uses time.time()
_ok, _why = _release_gate(
    _FakeEng("BUY", entries=_inv_entries, atr_m15=2.5),
    "BUY", {"direction": "BUY", "trigger": 3790.0, "sl": 3786.0, "tp": 3798.0},
    3790.0)
check("(4) release refused into a V21-invalidated level",
      not _ok and "[V21.3 INVALIDATED LEVEL]" in _why, _why)
# (13) R:R gate on V16 entries: same numbers, release price moved.
_ok, _why = _release_gate(_FakeEng("BUY"), "BUY", dict(_PEND), 3797.50)
check("(13) V16 release refused when R:R < 2.0 at the release price",
      not _ok and "[V21.3 RR GATE]" in _why and "1.86" in _why, _why)
# The gate is inert when V21 is off (V21_ENABLED=False restores
# exact V20.2 behaviour).
_release_gate_off = _exec_gate("_v21_3_release_gate", {
    "V21_ENABLED": False, "_V21": True, "V21_TP_MIN_R": 2.00,
    "v21_release_rr": v.v21_release_rr,
})
_ok, _why = _release_gate_off(_FakeEng(None), "BUY", dict(_PEND), 3797.50)
check("release gate is inert when V21 is off (V20.2 behaviour kept)",
      _ok, _why)


# ================================================================ 8. Rules 3+5 — flip gate (exec'd)
print("== 8. Rules 3+5: _v21_3_flip_gate behaviour ==")
_flip_gate = _exec_gate("_v21_3_flip_gate", {
    "V21_ENABLED": True, "_V21": True,
    "V21_3_FLIP_MIN_HOLD_SECONDS": 600.0,
    "V21_3_FLIP_COOLDOWN_SECONDS": 1800.0,
    "V21_3_FLIP_MIN_R": 1.5,
    "v21_release_rr": v.v21_release_rr,
})


class _FakeFlip:
    def __init__(self, allowed, tracker, opened_ts, last_flip_ts=0.0):
        self._v21_3_allowed_direction = allowed
        self._v21_3_choch_tracker = tracker
        self._v21_3_position_open_ts = opened_ts
        self._v21_3_last_flip_ts = last_flip_ts


def _flip_setup(age_seconds=700.0, choch_age_seconds=100.0,
                allowed="BUY", last_flip_age=None):
    """Fake flip state: a BUY CHoCH observed `choch_age_seconds` ago
    (None = never observed), a position opened `age_seconds` ago, and
    optionally a flip `last_flip_age` seconds ago."""
    trk = v.V21ChoCHTracker()
    _now = time.time()
    if choch_age_seconds is not None:
        trk.observe({"M15": {"last_choch": {"idx": 100, "direction": "BUY",
                                             "level": 3780.0}}},
                    now=_now - choch_age_seconds)
    _last = 0.0 if last_flip_age is None else (_now - last_flip_age)
    return _FakeFlip(allowed, trk, _now - age_seconds, _last)


# (14) flip refused without a confirming M15 CHoCH in the new direction.
_ok, _why = _flip_gate(_flip_setup(allowed="SELL", choch_age_seconds=None), "SELL", "BUY",
                       3797.50, 3793.30, 3805.30)
check("(14) flip refused without a confirming M15 CHoCH",
      not _ok and "[V21.3 FLIP CHoCH]" in _why, _why)
_ok, _why = _flip_gate(_flip_setup(choch_age_seconds=4000.0), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("(14b) flip refused when the M15 CHoCH is stale (> 1 h)",
      not _ok and "[V21.3 FLIP CHoCH]" in _why, _why)
# (8) flip refused when the position is younger than 10 min.
_ok, _why = _flip_gate(_flip_setup(age_seconds=100.0), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("(8) flip refused when position age < 10 min",
      not _ok and "[V21.3 FLIP HOLD]" in _why, _why)
# (10) flip refused when R:R < 1.5 at the flip price.
_ok, _why = _flip_gate(_flip_setup(), "BUY", "SELL",
                       3797.50, 3793.30, 3801.00)
check("(10) flip refused when R:R < 1.5 (0.83R at the flip price)",
      not _ok and "[V21.3 FLIP RR]" in _why and "0.83" in _why, _why)
# Flip refused when the authority has not turned to the new direction.
_ok, _why = _flip_gate(_flip_setup(allowed="SELL"), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("flip refused when allowed_direction is not the flip direction",
      not _ok and "[V21.3 FLIP DIRECTION]" in _why, _why)
_ok, _why = _flip_gate(_flip_setup(allowed=None), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("flip refused when there is no authority (allowed_direction None)",
      not _ok and "[V21.3 FLIP DIRECTION]" in _why, _why)
# 30 min flip cooldown.
_ok, _why = _flip_gate(_flip_setup(last_flip_age=100.0), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("flip refused within 30 min of the previous flip",
      not _ok and "[V21.3 FLIP COOLDOWN]" in _why, _why)
# Positive case: authority turned, fresh CHoCH, 700 s old, R:R 1.86.
_ok, _why = _flip_gate(_flip_setup(), "BUY", "SELL",
                       3797.50, 3793.30, 3805.30)
check("flip allowed: authority BUY + fresh CHoCH + age 700 s + R:R 1.86",
      _ok, _why)
# The gate is inert when V21 is off.
_flip_gate_off = _exec_gate("_v21_3_flip_gate", {
    "V21_ENABLED": False, "_V21": True,
    "V21_3_FLIP_MIN_HOLD_SECONDS": 600.0,
    "V21_3_FLIP_COOLDOWN_SECONDS": 1800.0,
    "V21_3_FLIP_MIN_R": 1.5,
    "v21_release_rr": v.v21_release_rr,
})
_ok, _why = _flip_gate_off(_flip_setup(age_seconds=10.0, choch_age_seconds=None),
                           "BUY", "SELL", 3797.50, 3793.30, 3805.30)
check("flip gate is inert when V21 is off (V20.2 behaviour kept)",
      _ok, _why)


# ================================================================ 9. Rule 8 — size floor (exec'd)
print("== 9. Rule 8: apply_size_floor behaviour ==")
_floor = _exec_gate("apply_size_floor", {
    "V21_3_MIN_SIZE_OZ": 0.25, "V21_3_MIN_BALANCE_USD": 10.00,
})
check("(11) computed 0.05 oz -> 0.25 oz (balance $29.94)",
      _floor(0.05, 29.94) == (0.25, False))
check("(11b) NY-halved 0.25 -> 0.12 oz comes back to 0.25 oz (floor is last)",
      _floor(0.12, 29.94) == (0.25, False))
check("size above the floor is untouched (0.50 -> 0.50)",
      _floor(0.50, 29.94) == (0.50, False))
check("(12) balance exactly $10.00 -> no new entries",
      _floor(0.25, 10.00) == (0.0, True))
check("(12b) balance $5.00 -> no new entries",
      _floor(0.25, 5.00) == (0.0, True))
check("balance $10.01 -> entries allowed, floor applies",
      _floor(0.05, 10.01) == (0.25, False))
check("missing balance fails OPEN (floor applies, no block)",
      _floor(0.05, None) == (0.25, False))


# ================================================================ 10. Rule 5b — guards apply to flips
print("== 10. Rule 5b: the flip guard bypass is removed ==")
_cycle_src = extract_function(ee_src, "execute_quant_gold_cycle")
check("auto-prune guard has NO flip bypass",
      "if eff_setup_type in _v18_pruned:" in _cycle_src)
check("Anti-Top guard has NO flip bypass",
      'if action == "BUY" and _wave3 >= 6.50:' in _cycle_src)
check("Anti-Bottom guard has NO flip bypass",
      'if action == "SELL" and _wave3 <= -6.50:' in _cycle_src)
check("V17 chop guard has NO flip bypass",
      "if _rng6_15 < 3.50 and not _v17_true_breakout and not _v19_cat_surge:" in _cycle_src)
check("V16 conviction guard has NO flip bypass",
      "if float(confidence) < (74.0 if _v19_cat_surge else 78.0):" in _cycle_src)
check("the spread-queue flip bypass is INTENTIONALLY kept (not in the Rule 5b list)",
      "if V15_ENABLED and not is_reversal_flip:" in _cycle_src)
check("(9) the flip path flows through the guard block (approval is before the guards)",
      _cycle_src.index("_v21_3_flip_gate") < _cycle_src.index("if _v16_released is None"))


# ================================================================ 11. Engine wiring
print("== 11. Engine wiring (Rules 1-8) ==")
_refresh_src = extract_function(ee_src, "_v21_refresh_structure")
check("refresh stores the One Brain authority (allowed_direction)",
      "_v21_3_allowed_direction" in _refresh_src)
check("refresh stores the directed invalidated levels + M15 ATR",
      "_v21_3_invalidated" in _refresh_src and "_v21_3_atr_m15" in _refresh_src)
check("refresh feeds the CHoCH tracker",
      "_v21_3_choch_tracker" in _refresh_src)
_v21_cycle_src = extract_function(ee_src, "_v21_cycle")
check("V21 cycle passes atr_m15 + sl/tp into confirm_release (Rules 4a/4b)",
      "atr_m15=" in _v21_cycle_src and "sl=pending.get" in _v21_cycle_src)
check("V21 cycle checks the invalidated level before release (Rule 2)",
      "_v21_3_invalidated(direction, trigger)" in _v21_cycle_src)
check("V21 cycle CONSUMES the pending on release (Rule 4c)",
      "book.consume(pending" in _v21_cycle_src)
check("cycle tracks the position open time (Rule 5a)",
      "_v21_3_position_open_ts" in _cycle_src)
check("cycle calls the flip gate at approval (Rules 3+5)",
      "_v21_3_flip_gate(action, existing_dir" in _cycle_src)
check("cycle logs the direction veto (Rule 1)",
      "[V21.3 DIRECTION VETO]" in _cycle_src)
check("cycle logs the legacy R:R gate (Rule 6)",
      "[V21.3 RR GATE]" in _cycle_src)
check("cycle logs the invalidated-level refusal (Rule 2/5c)",
      "[V21.3 INVALIDATED LEVEL]" in _cycle_src)
_v16_src = extract_function(ee_src, "_v16_try_release_pending")
_v17_src = extract_function(ee_src, "_v17_try_release_pending")
check("V16 release calls the One Brain gate",
      "_v21_3_release_gate(direction, pending, current_price)" in _v16_src)
check("V17 release calls the One Brain gate",
      "_v21_3_release_gate(direction, pending, current_price)" in _v17_src)
_dispatch_src = extract_function(ee_src, "_dispatch_single_user")
check("dispatch applies the size floor AFTER the NY halving (Rule 8)",
      "apply_size_floor(lot_size" in _dispatch_src
      and "[V21.3 SIZE BLOCK]" in _dispatch_src)
check("dispatch stamps the position open time + flip time on success (Rules 5a/5d)",
      "_v21_3_position_open_ts = time.time()" in _dispatch_src
      and "_v21_3_last_flip_ts = time.time()" in _dispatch_src)
_clear_src = extract_function(ee_src, "_clear_active_trade")
check("clearing a trade clears the position clock (Rule 5a)",
      "_v21_3_position_open_ts = None" in _clear_src)
check("V21.3 constants are defined (floor 0.25, block $10, hold 600 s, cooldown 1800 s, flip R:R 1.5)",
      "V21_3_MIN_SIZE_OZ = 0.25" in ee_src
      and "V21_3_MIN_BALANCE_USD = 10.00" in ee_src
      and "V21_3_FLIP_MIN_HOLD_SECONDS = 600.0" in ee_src
      and "V21_3_FLIP_COOLDOWN_SECONDS = 1800.0" in ee_src
      and "V21_3_FLIP_MIN_R = 1.5" in ee_src)
check("the engine imports the V21.3 module helpers",
      "arm_tolerance, v21_release_rr" in ee_src
      and "invalidated_level_entries, is_invalidated, V21ChoCHTracker" in ee_src)


# ================================================================ 12. UNCHANGED
print("== 12. UNCHANGED ==")
check("V19 immediate + V15 post-news are STILL gated off in V21 mode",
      'if V19_ENABLED and not V21_ENABLED and action in ("BUY", "SELL"):' in ee_src
      and 'if _v15_news_dir in ("BUY", "SELL") and not V21_ENABLED:' in ee_src)
check("spread tiers + $3 cap UNCHANGED (V21_SPREAD_MAX 3.00)",
      v.V21_SPREAD_MAX == 3.00)
check("macro filter UNCHANGED (8.0 pts)",
      v.V21_MACRO_MIN_BIAS == 8.0)
check("arm threshold UNCHANGED (0.4 ATR), release 0.6 ATR",
      v.V21_ARM_BODY_ATR == 0.4 and v.V21_STRONG_BODY_ATR == 0.6)
check("A/B tiering UNCHANGED (A TTLs + B TTLs)",
      v.V21_TTL_SECONDS == {"micro": 900.0, "inter": 3600.0, "macro": 14400.0}
      and v.V21_TTL_SECONDS_B == {"micro": 600.0, "inter": 2400.0, "macro": 9600.0})
check("60 s release cooldown UNCHANGED",
      v.V21_RELEASE_COOLDOWN_SECONDS == 60.0)
check("V13.1 lot cap is STILL dead code (documented, NOT fixed in V21.3)",
      "[V13.1 SMALL-ACCOUNT LOT CAP]" in ee_src)
_mod_flat = " ".join(mod_src.split())
check("V21.3 is documented in both files, no win-rate/profit promise",
      "V21.3" in mod_src and "One Brain" in mod_src
      and "NO win rate and NO profit are promised by V21.3" in _mod_flat
      and "V21.3 (Dec 9 2026)" in ee_src)
check("every new refusal logs a distinct [V21.3 ...] line",
      all(tag in ee_src or tag in mod_src for tag in (
          "[V21.3 DIRECTION VETO]", "[V21.3 INVALIDATED LEVEL]",
          "[V21.3 PROXIMITY WAIT]", "[V21.3 RR GATE]",
          "[V21.3 CONSUMED]", "[V21.3 FLIP HOLD]",
          "[V21.3 FLIP CHoCH]", "[V21.3 FLIP COOLDOWN]",
          "[V21.3 FLIP RR]", "[V21.3 SIZE BLOCK]",
          "[V21.3 SIZE FLOOR]")))


print()
print("V21.3 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    raise SystemExit(1)
print("ALL V21.3 SYNTHETIC TESTS PASSED")
