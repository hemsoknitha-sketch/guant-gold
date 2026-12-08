"""Quant Gold V20.1 synthetic tests (NOT a live/backtest).

V20.1 is the "Super Smart" release on top of V20 (Dec 8 2026, after the
Dec 7-8 funds/leverage audit of 54 Sinath trades): winners avg favourable
move +$3.13 but bank only ~+$0.49; losers avg adverse move -$8.10 and 8
of 9 run the FULL SL (-$8.66..-9.50). Five changes ONLY:

(a) RATCHET TRAIL 75/85/90% (was 56/68/78%): at the avg win move +3.13
    pts the trail locks +2.35 pts instead of +1.75 pts. Same start
    (+2.50 pts), same safety rails, same broker call.
(b) PEAK LOCK FULL CLOSE (no partial): the SAME exhaustion triggers as
    the V15 partial (Kalman flip / M5 wick >= 35% / score flip) at
    >= +3.00 pts / +$1.00 close the WHOLE position at market when the
    50% partial has NOT already banked. A full close always works on
    Capital.com; a partial does NOT ([V15 PARTIAL FAILED] Dec 7 15:43).
(c) EARLY ADVERSE CUT: <= -3.00 pts, aged >= 5 min, never showed
    +1.00 pts of profit -> cut at market instead of riding to the
    $8.40 SL. Manual trades exempt.
(d) V13 EARLY-CUT REPAIR (bugfix, NOT flag-gated): the V13 block used
    bare names _dl/_lu that were never defined anywhere - NameError
    swallowed by its except, so the designed -3.80/-6.20 cut NEVER
    fired live. That is WHY every V20-era loser ran to full SL.
(e) LOSS-HALT PERSISTENCE: the V20 halt counter lives in RAM and is
    wiped by a service restart (Dec 7 23:00 UTC restart proved it).
    V20.1 also writes today's counter/halt to system_settings
    (v201_halt_<user>) and restores it on first lookup after restart.

Tests the ACTUAL shipped V20.1 engine code by AST-extracting the
V20.1/V20 functions and constants from the working copy and executing
them with stubs - the same pattern as the V19/V20 tests (the full
engine cannot be imported on this VM, missing 'database' etc. - the
VPS has them).

Run: python tests/test_v20_1_synthetic.py  (from the repo root)

Path lesson (V15.1/V16 bugs): the repo path is computed from THIS
file's own location, never a hardcoded absolute path.
"""
import ast
import logging
import sys
import time
import types
from pathlib import Path

import numpy as np
import pandas as pd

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


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage())


def fresh_logger():
    lg = logging.getLogger("test_v201_%d" % (int(time.time() * 1000) % 100000))
    lg.setLevel(logging.DEBUG)
    lg.handlers = []
    lg.propagate = False
    h = _ListHandler()
    lg.addHandler(h)
    return lg, h


# ================================================================ 1. constants
print("== 1. V20.1 constants + V20/V19/V15 thresholds UNCHANGED ==")
consts = extract_assignments(ee_src, {
    "V20_1_ENABLED", "V20_1_LOCK_FRAC_LOW", "V20_1_LOCK_FRAC_MID",
    "V20_1_LOCK_FRAC_HIGH", "V20_1_PEAK_CLOSE_PTS", "V20_1_PEAK_CLOSE_USD",
    "V20_1_PEAK_WICK", "V20_1_EARLY_CUT_PTS", "V20_1_EARLY_CUT_MIN_AGE_MIN",
    "V20_1_EARLY_CUT_MAX_PEAK_PTS",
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
check("V20.1 enabled", consts.get("V20_1_ENABLED") is True)
check("ratchet 75/85/90%", consts.get("V20_1_LOCK_FRAC_LOW") == 0.75
      and consts.get("V20_1_LOCK_FRAC_MID") == 0.85
      and consts.get("V20_1_LOCK_FRAC_HIGH") == 0.90)
check("peak close +3.00 pts / +$1.00", consts.get("V20_1_PEAK_CLOSE_PTS") == 3.00
      and consts.get("V20_1_PEAK_CLOSE_USD") == 1.00)
check("peak wick 35%", consts.get("V20_1_PEAK_WICK") == 0.35)
check("early cut -3.00 pts / >= 5 min / peak < +1.00",
      consts.get("V20_1_EARLY_CUT_PTS") == -3.00
      and consts.get("V20_1_EARLY_CUT_MIN_AGE_MIN") == 5.0
      and consts.get("V20_1_EARLY_CUT_MAX_PEAK_PTS") == 1.00)
check("V20 macro min bias still 8.0", consts.get("V20_MACRO_MIN_BIAS") == 8.0)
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

# ================================================================ 2. source presence
print("== 2. Source presence: V20.1 tags, helpers, wiring, repair ==")
check("log tag [V20.1 EARLY CUT] present", "[V20.1 EARLY CUT]" in ee_src)
check("log tag [V20.1 PEAK LOCK] present", "[V20.1 PEAK LOCK]" in ee_src)
check("trail log carries [V20.1] marker", "[V20.1]" in ee_src and "[PROGRESSIVE WAVE TRAIL]" in ee_src)
check("pure helpers exist",
      "def _v20_1_lock_frac(pnl_pts)" in ee_src
      and "def _v20_1_exhaustion_trigger(direction, kalman_vel, wick, score)" in ee_src
      and "def _v20_1_early_cut(pnl_pts, age_min, peak_pts)" in ee_src
      and "def _v20_1_peak_close(pnl_pts, upl, exhausted, p1_done)" in ee_src)
check("persist helper exists", "def _v20_1_persist_halt(self, user_id, st)" in ee_src)
check("halt restore reads v201_halt_<user> from system_settings",
      '"v201_halt_%s" % key' in ee_src and "get_system_setting" in ee_src)
check("early cut call site is flag-gated + manual-exempt",
      "if V20_1_ENABLED and not is_manual_trade and pnl_pts <= V20_1_EARLY_CUT_PTS and cid:" in ee_src)
check("peak lock call site is flag-gated + manual-exempt",
      "if V20_1_ENABLED and not is_manual_trade and cid:" in ee_src)
check("trail uses V20.1 fractions only when enabled (V15 ternary kept)",
      "_v20_1_lock_frac(pnl_pts) if V20_1_ENABLED else (0.78 if pnl_pts >= 12.0 else (0.68 if pnl_pts >= 6.5 else 0.56))" in ee_src)
check("V13 repair: NO bare _dl[ / _lu[ references remain",
      "_dl[" not in ee_src and "_lu[" not in ee_src,
      "_dl[ count=%d _lu[ count=%d" % (ee_src.count("_dl["), ee_src.count("_lu[")))
_init_src = extract_function(ee_src, "__init__")
check("V13 repair: tracker dicts initialised in __init__",
      "self._v201_cut_tracker" in _init_src and "self._v201_cut_lockout" in _init_src)
check("V13 repair: audit block uses the instance trackers",
      "_ct = self._v201_cut_tracker" in ee_src
      and "self._v201_cut_lockout[dir_side] = time.time() + 1200.0" in ee_src)
check("peak lock skips deals where the 50% partial already banked",
      '_p1_done = bool(self._v15_partial_state.get(str(deal_id), {}).get("p1", False))' in ee_src)
check("early cut closes the WHOLE position at market (proven path)",
      "await asyncio.to_thread(_ec2_eng.close_position, deal_id=str(deal_id))" in ee_src)
check("peak lock closes the WHOLE position at market (proven path)",
      "await asyncio.to_thread(_u_eng201.close_position, deal_id=deal_id)" in ee_src)

# ================================================================ 3. exec harness
class _FakeDB:
    """system_settings backed by a plain dict (the real db module
    exposes get_system_setting / update_system_setting)."""

    def __init__(self):
        self.settings = {}

    def get_system_setting(self, key, default=None):
        return self.settings.get(key, default)

    def update_system_setting(self, key, value):
        self.settings[key] = value


_fake_db = _FakeDB()
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v201"),
      "db": _fake_db}
ns.update({"Tuple": tuple, "Optional": type(None), "Dict": dict, "Any": object, "List": list})
ns.update(consts)
for _fn in ("_v20_1_lock_frac", "_v20_1_exhaustion_trigger",
            "_v20_1_early_cut", "_v20_1_peak_close",
            "_v20_today_utc", "_v20_loss_state_for", "_v20_is_halted",
            "_v20_record_close", "_v20_1_persist_halt"):
    exec(extract_function(ee_src, _fn), ns)


class _Stub:
    pass


def bind(fn_name, stub):
    return types.MethodType(ns[fn_name], stub)


_V201_FNS = ("_v20_today_utc", "_v20_loss_state_for", "_v20_is_halted",
             "_v20_record_close", "_v20_1_persist_halt")


def make_stub():
    st = _Stub()
    for _fn in _V201_FNS:
        setattr(st, _fn, bind(_fn, st))
    return st


lock_frac = ns["_v20_1_lock_frac"]
exh_trigger = ns["_v20_1_exhaustion_trigger"]
early_cut = ns["_v20_1_early_cut"]
peak_close = ns["_v20_1_peak_close"]

# ================================================================ 4. ratchet fractions
print("== 3. Ratchet locks 75/85/90% of the move (was 56/68/78%) ==")
check("below 6.5 pts locks 75%", lock_frac(3.0) == 0.75)
check("below 6.5 pts locks 75% (at 0)", lock_frac(0.0) == 0.75)
check("6.5 pts locks 85%", lock_frac(6.5) == 0.85)
check("12 pts locks 90%", lock_frac(12.0) == 0.90)
check("above 12 pts locks 90%", lock_frac(25.0) == 0.90)
check("avg win move +3.13 pts locks +2.35 pts (was +1.75)",
      abs(3.13 * lock_frac(3.13) - 2.35) < 0.01
      and abs(3.13 * 0.56 - 1.75) < 0.01,
      "new=%.2f old=%.2f" % (3.13 * lock_frac(3.13), 3.13 * 0.56))

# ================================================================ 5. exhaustion trigger
print("== 4. Exhaustion trigger: same three V15 signals ==")
check("BUY + Kalman flipped negative fires",
      exh_trigger("BUY", -0.01, None, None)[0] is True)
check("SELL + Kalman flipped positive fires",
      exh_trigger("SELL", +0.01, None, None)[0] is True)
check("BUY + Kalman still positive does NOT fire (vel only)",
      exh_trigger("BUY", +0.02, None, None)[0] is False)
check("BUY + M5 wick 40% fires", exh_trigger("BUY", None, 0.40, None)[0] is True)
check("SELL + M5 wick 40% fires", exh_trigger("SELL", None, 0.40, None)[0] is True)
check("wick 35% boundary fires", exh_trigger("BUY", None, 0.35, None)[0] is True)
check("wick 34% does NOT fire", exh_trigger("BUY", None, 0.34, None)[0] is False)
check("BUY + score flipped negative fires",
      exh_trigger("BUY", None, None, -5.0)[0] is True)
check("SELL + score flipped positive fires",
      exh_trigger("SELL", None, None, +5.0)[0] is True)
check("all signals aligned: no fire",
      exh_trigger("BUY", +0.02, 0.10, +5.0)[0] is False)
check("all signals missing: no fire",
      exh_trigger("BUY", None, None, None)[0] is False)
check("trigger carries a reason", len(exh_trigger("BUY", -0.01, None, None)[1]) > 0)

# ================================================================ 6. early cut
print("== 5. Early adverse cut: -3.00 pts, >= 5 min, never +1.00 ==")
check("loser -3.50 pts, 6 min, peak +0.50 -> CUT",
      early_cut(-3.50, 6.0, 0.50) is True)
check("loser -8.80 pts, 30 min, peak 0.00 -> CUT",
      early_cut(-8.80, 30.0, 0.00) is True)
check("boundary -3.00 pts, 5 min, peak +0.99 -> CUT",
      early_cut(-3.00, 5.0, 0.99) is True)
check("-2.90 pts: too shallow, no cut", early_cut(-2.90, 6.0, 0.50) is False)
check("4 min old: too young, no cut", early_cut(-3.50, 4.0, 0.50) is False)
check("peak +1.50 pts: was profitable, no cut",
      early_cut(-3.50, 6.0, 1.50) is False)
check("peak exactly +1.00 pts: was profitable, no cut",
      early_cut(-3.50, 6.0, 1.00) is False)
check("unknown age (-1): no cut (fail safe)",
      early_cut(-3.50, -1.0, 0.50) is False)
check("winner +3.13 pts: never cuts", early_cut(3.13, 30.0, 3.13) is False)

# ================================================================ 7. peak close
print("== 6. Peak lock: full close only when partial NOT banked ==")
check("+3.50 pts / +$1.20 / exhausted / p1 NOT banked -> CLOSE",
      peak_close(3.50, 1.20, True, False) is True)
check("p1 already banked -> NO close (runner rides)",
      peak_close(3.50, 1.20, True, True) is False)
check("no exhaustion trigger -> NO close",
      peak_close(3.50, 1.20, False, False) is False)
check("+2.90 pts: below threshold, NO close",
      peak_close(2.90, 1.20, True, False) is False)
check("+$0.99: below dollar floor, NO close",
      peak_close(3.50, 0.99, True, False) is False)
check("boundary +3.00 pts / +$1.00 / exhausted -> CLOSE",
      peak_close(3.00, 1.00, True, False) is True)
check("loser -3.00 pts: never closes (not a peak)",
      peak_close(-3.00, -0.75, True, False) is False)

# ================================================================ 8. V13 repair
print("== 7. V13 early-cut repair: the dead tracker now works ==")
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

_tr = {"_v201_cut_tracker": {}, "_v201_cut_lockout": {}}
_new_block = (
    "_ct = self._v201_cut_tracker\n"
    "_ct[dir_side] = int(_ct.get(dir_side, 0)) + 1\n"
    "_ct[\"SELL\" if dir_side == \"BUY\" else \"BUY\"] = 0\n"
    "if _ct[dir_side] >= 2:\n"
    "    self._v201_cut_lockout[dir_side] = time.time() + 1200.0\n"
)


class _SelfStub:
    def __init__(self):
        self._v201_cut_tracker = {}
        self._v201_cut_lockout = {}


_self = _SelfStub()
try:
    exec(_new_block, {"time": time, "dir_side": "BUY", "self": _self})
    check("REPAIRED tracker: first cut counts 1, no lockout",
          _self._v201_cut_tracker.get("BUY") == 1 and "BUY" not in _self._v201_cut_lockout)
    exec(_new_block, {"time": time, "dir_side": "BUY", "self": _self})
    check("REPAIRED tracker: second cut counts 2, lockout set",
          _self._v201_cut_tracker.get("BUY") == 2
          and _self._v201_cut_lockout.get("BUY", 0.0) > time.time())
    check("REPAIRED tracker: opposite direction reset to 0",
          _self._v201_cut_tracker.get("SELL") == 0)
except Exception as e:
    check("REPAIRED tracker executes without error", False, "raised %r" % e)

# ================================================================ 9. halt persistence
print("== 8. Loss-halt persistence survives a restart ==")
ns["V20_ENABLED"] = True
ns["V20_1_ENABLED"] = True
TODAY = time.strftime("%Y-%m-%d", time.gmtime())
USER = 859271875


def fresh_halt_stub():
    st = make_stub()
    st._v20_v19_deals = {str(USER): {"deal-1", "deal-2", "deal-3"}}
    st._v20_counted_deals = set()
    return st


_fake_db.settings.clear()
st1 = fresh_halt_stub()
lg1, h1 = fresh_logger()
ns["logger"] = lg1
st1._v20_record_close(USER, "deal-1", -2.06)
check("loss 1: counter 1, not halted, DB written",
      st1._v20_loss_state_for(USER).get("losses") == 1
      and st1._v20_is_halted(USER) is False
      and _fake_db.settings.get("v201_halt_%s" % USER) == "%s|1|0" % TODAY,
      "db=%r" % _fake_db.settings)
st1._v20_record_close(USER, "deal-2", -2.21)
check("loss 2: halted until midnight, DB written",
      st1._v20_is_halted(USER) is True
      and _fake_db.settings.get("v201_halt_%s" % USER) == "%s|2|1" % TODAY,
      "db=%r" % _fake_db.settings)
check("re-reported close of deal-1 is NOT double-counted",
      (st1._v20_record_close(USER, "deal-1", -2.06),
       st1._v20_loss_state_for(USER).get("losses"))[1] == 2)
check("a manual/adopted deal never counts",
      (st1._v20_record_close(USER, "manual-deal", -5.00),
       st1._v20_loss_state_for(USER).get("losses"))[1] == 2)

# Simulated restart: brand-new stub, empty RAM, same DB.
st2 = fresh_halt_stub()
check("after restart: halt RESTORED from DB (still halted)",
      st2._v20_is_halted(USER) is True,
      "db=%r" % _fake_db.settings)
check("after restart: counter restored to 2",
      st2._v20_loss_state_for(USER).get("losses") == 2)
st2._v20_record_close(USER, "deal-3", +1.50)
check("win lifts the halt and clears the DB record",
      st2._v20_is_halted(USER) is False
      and _fake_db.settings.get("v201_halt_%s" % USER) == "%s|0|0" % TODAY,
      "db=%r" % _fake_db.settings)
check("after the lift, a fresh lookup does NOT resurrect the halt",
      fresh_halt_stub()._v20_is_halted(USER) is False)

# Old-day DB record is ignored.
_fake_db.settings["v201_halt_%s" % USER] = "2000-01-01|2|1"
check("old-day DB record is ignored (no halt)",
      fresh_halt_stub()._v20_is_halted(USER) is False)

# ================================================================ 10. Dec 7-8 replay
print("== 9. Dec 7-8 replay: losers would have been cut at -3.00 ==")
# V20-era Sinath losses from leveraged_trades_history (move, hold min):
# 8 ran -$8.66..-9.50 to SL; all held >= 6.9 min. The early cut assumes
# each had peaked < +1.00 pts (intra-trade path is NOT in the CSVs -
# this replay states that assumption; it is not a backtest).
LOSERS = [(-8.82, 37.2), (-8.80, 37.2), (-8.76, 11.3), (-9.50, 6.9),
          (-8.87, 29.9), (-9.19, 29.8), (-8.74, 44.7), (-8.66, 14.7)]
check("all 8 full-SL losers trip the -3.00 early cut (age>=5m, peak<+1.00)",
      all(early_cut(m, h, 0.0) for m, h in LOSERS))
_saved = sum((abs(m) - 3.00) * 0.12 for m, h in LOSERS)
check("estimated saving on those 8 losers (0.12 oz): ~$%.2f" % _saved,
      5.0 < _saved < 7.0, "saved=$%.2f" % _saved)
WIN_MOVES = [3.13]  # avg favourable move of the 19 V20-era winners
check("avg winner move +3.13 pts: ratchet locks +2.35 (was +1.75)",
      abs(3.13 * lock_frac(3.13) - 2.35) < 0.01)
check("9th loss (-$1.59, 0.2 min flip close) is NOT an early-cut case",
      early_cut(-1.59, 0.2, 0.0) is False)

# ================================================================ 11. V20.1 off restores V20
print("== 10. V20.1 off restores V20 behaviour ==")
ns["V20_1_ENABLED"] = False
_fake_db.settings.clear()
st3 = fresh_halt_stub()
st3._v20_record_close(USER, "deal-1", -2.06)
st3._v20_record_close(USER, "deal-2", -2.21)
check("V20.1 off: halt still works in RAM (V20 feature)",
      st3._v20_is_halted(USER) is True)
check("V20.1 off: NO DB write on record_close (no persistence)",
      "v201_halt_%s" % USER not in _fake_db.settings,
      "db=%r" % _fake_db.settings)
_fake_db.settings["v201_halt_%s" % USER] = "%s|2|1" % TODAY
check("V20.1 off: DB record is NOT restored (no persistence)",
      fresh_halt_stub()._v20_is_halted(USER) is False)
ns["V20_1_ENABLED"] = True
check("V20.1 on again: DB record IS restored",
      fresh_halt_stub()._v20_is_halted(USER) is True)
check("call sites are flag-gated in source (off = V20 code paths)",
      "if V20_1_ENABLED and not is_manual_trade and pnl_pts <= V20_1_EARLY_CUT_PTS and cid:" in ee_src
      and "_v20_1_lock_frac(pnl_pts) if V20_1_ENABLED else" in ee_src)

# ================================================================ summary
print()
print("V20.1 synthetic: %d passed, %d failed" % (passed, failed))
if failed:
    print("FAILURES - do not ship.")
    sys.exit(1)
print("OK - py_compile + synthetic only. NOT a backtest, NOT a DEMO, NOT live proof.")
