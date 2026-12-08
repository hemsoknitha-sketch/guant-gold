"""Quant Gold V21.1 synthetic tests (NOT a live/backtest).

V21.1 (Dec 8 2026) is a FOCUSED FIX release on top of V21 (live,
commit 88c4c12). It changes NOTHING about trading behaviour — only
logging volume, swing recency, and (deferred) data lookback:

  Fix (a) — log dedupe + summary (V21DeceptionLog): the V21 engine
      logged EVERY historical deception event EVERY cycle through a
      per-key 60 s throttle — but every historical swing is a
      DISTINCT key, so a 1,000-bar M1 history produced ~150
      [V21 LIQ GRAB] lines in ONE second at startup (1,168 lines
      in one live journal window), drowning the PENDING ARMED /
      RELEASED lines. V21.1 dedupes by (kind, tf, side, level) with
      a 1 h TTL, emits at most 5 individual lines per cycle, and
      one [V21 DECEPTION SUMMARY] line per cycle. ONLY what is
      logged changes — invalidation / arming / release are identical.
  Fix (b) — recent swings only: deception_scan evaluates only
      swings formed within the last 100 closed candles of their TF
      AND within max(3x ATR(TF), $15.00) of the current price.
      Live stale levels (H4 SELL $3637.40, D1 BUY $3689.38 at price
      ~$3775) produce NO lines and NO levels; near levels (M1 BSL
      $3777.99 / SSL $3769.96) are still evaluated.
  Fix (c) — W1/MN data: DEFERRED. The broker DAY fetch returns
      ~30 bars per call (V21 asked for 250) and the wrapper has no
      from/to pagination, so W1 (>= 140 D1 bars) and MN (>= 600 D1
      bars) cannot be built safely without a large shared-code
      change. The effective V21 range stays M1..D1; W1/MN stay
      SKIPPED. These tests prove the resampling math (140 D1 -> 20
      W1 bars) and that 30 D1 bars -> 4 W1 bars (< 20, so SKIP).

Tests the ACTUAL shipped V21.1 code: the module
(execution/v21_structure.py, pure stdlib) is imported directly,
and the engine wiring is verified by AST-extraction from
execution/execution_engine.py — the same pattern as the V21 test
(the full engine cannot be imported on this VM, missing 'database'
etc. - the VPS has them).

Run: python tests/test_v21_1_synthetic.py  (from the repo root)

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


ee_src = get_source(EE)
mod_src = get_source(MOD)


def mk(o, h, l, c):
    return {"open": o, "high": h, "low": l, "close": c}


def _grab_fixture(n_bars=200, swing_idx=150, level=3637.40, sweep_idx=160,
                  price=3775.0, atr=1.0):
    """n_bars flat ~price bars + one FORMING bar; a LOW swing at
    `level` (idx swing_idx) swept by bar sweep_idx (wick below the
    level, close back above it). Returns (candles, states)."""
    bars = [mk(price, price + 1.0, price - 1.0, price) for _ in range(n_bars)]
    bars[sweep_idx] = mk(price, price + 1.0, level - 1.5, price)
    bars.append(mk(price, price + 1.0, price - 1.0, price + 0.2))  # forming
    states = {"H4": {"atr": atr,
                     "swings": [{"idx": swing_idx, "kind": "L", "price": level}]}}
    return bars, states


# Near-M1 fixture (live Dec 8 levels): low swing $3769.96 (SSL) at
# idx 4, swept by bar 7 (wick $3768.50, close back $3771.00).
NEAR_M1 = [
    mk(3772, 3773, 3771, 3772),
    mk(3772, 3774, 3771, 3773),
    mk(3773, 3774, 3772, 3773),
    mk(3773, 3773, 3770, 3771),
    mk(3771, 3772, 3769.96, 3770.5),
    mk(3770.5, 3772, 3770, 3771),
    mk(3771, 3772, 3770.5, 3771.5),
    mk(3771.5, 3772, 3768.50, 3771),
    mk(3771, 3773, 3770.5, 3772),
    mk(3772, 3774, 3771, 3773),
    mk(3773, 3775, 3772, 3774),
]

print("== A. V21.1 module presence / constants ==")
check("A1 V21DeceptionLog class exists",
      isinstance(v.V21DeceptionLog, type))
check("A2 deception log TTL is 1h",
      v.V21_DECEPTION_LOG_TTL_SECONDS == 3600.0,
      str(v.V21_DECEPTION_LOG_TTL_SECONDS))
check("A3 max 5 individual lines per cycle",
      v.V21_DECEPTION_MAX_LINES_PER_CYCLE == 5,
      str(v.V21_DECEPTION_MAX_LINES_PER_CYCLE))
check("A4 swing lookback is 100 bars",
      v.V21_SWING_LOOKBACK_BARS == 100,
      str(v.V21_SWING_LOOKBACK_BARS))
check("A5 swing distance is 3x ATR",
      v.V21_SWING_MAX_DIST_ATR == 3.0,
      str(v.V21_SWING_MAX_DIST_ATR))
check("A6 swing distance floor is $15.00",
      v.V21_SWING_MAX_DIST_USD == 15.00,
      str(v.V21_SWING_MAX_DIST_USD))

print("== B. Dedupe (V21DeceptionLog.emit) ==")
_log = v.V21DeceptionLog()
_dec1 = {"grabs": [{"tf": "M1", "kind": "SSL", "level": 3769.96,
                    "idx": 7, "close": 3771.0}],
         "fake_bos": [], "pools": [],
         "invalid_levels": [3769.96]}
lines, s = _log.emit(_dec1, now=1000.0)
check("B1 first grab logs one line",
      len(lines) == 1 and s["new_grabs"] == 1 and s["logged"] == 1,
      "lines=%d new=%d" % (len(lines), s["new_grabs"]))
check("B2 same grab logs the exact V21 string",
      len(lines) == 1 and lines[0][1].startswith("[V21 LIQ GRAB] M1 SSL swept $3769.96"),
      lines[0][1] if lines else "")
lines, s = _log.emit(_dec1, now=1001.0)
check("B3 same grab second cycle logs NOTHING",
      len(lines) == 0 and s["new_grabs"] == 0 and s["suppressed"] == 1,
      "lines=%d suppressed=%d" % (len(lines), s["suppressed"]))
lines, s = _log.emit(_dec1, now=1060.0)
check("B4 same grab third cycle still NOTHING",
      len(lines) == 0 and s["suppressed"] == 1,
      "lines=%d" % len(lines))
_dec2 = {"grabs": [{"tf": "M1", "kind": "SSL", "level": 3777.99,
                    "idx": 9, "close": 3776.0}],
         "fake_bos": [], "pools": [],
         "invalid_levels": [3777.99]}
lines, s = _log.emit(_dec2, now=1061.0)
check("B5 different level is a NEW event and logs",
      len(lines) == 1 and s["new_grabs"] == 1,
      "lines=%d" % len(lines))
_dec3 = {"grabs": [{"tf": "M1", "kind": "BSL", "level": 3769.96,
                    "idx": 7, "close": 3771.0}],
         "fake_bos": [], "pools": [],
         "invalid_levels": [3769.96]}
lines, s = _log.emit(_dec3, now=1062.0)
check("B6 same level opposite side is a NEW event and logs",
      len(lines) == 1 and s["new_grabs"] == 1,
      "lines=%d" % len(lines))
_dec4 = {"grabs": [], "fake_bos": [],
         "pools": [{"tf": "M1", "kind": "SSL", "price": 3769.96, "count": 3}],
         "invalid_levels": []}
lines, s = _log.emit(_dec4, now=1063.0)
check("B7 pool at a grabbed level is a NEW event and logs once",
      len(lines) == 1 and s["new_pools"] == 1 and
      lines[0][1].startswith("[V21 LIQ POOL] M1 SSL liquidity $3769.96 (x3 equal extremes)"),
      lines[0][1] if lines else "")
lines, s = _log.emit(_dec1, now=1000.0 + 3599.0)
check("B8 just before TTL expiry still suppressed",
      len(lines) == 0 and s["suppressed"] == 1,
      "lines=%d" % len(lines))
lines, s = _log.emit(_dec1, now=1000.0 + 3601.0)
check("B9 after TTL expiry the same grab re-logs",
      len(lines) == 1 and s["new_grabs"] == 1,
      "lines=%d" % len(lines))
lines, s = _log.emit(None, now=2000.0)
check("B10 emit(None) returns empty lines + zero summary, no raise",
      lines == [] and s["new_grabs"] == 0 and s["total_grabs"] == 0,
      str(s))
lines, s = _log.emit({}, now=2000.0)
check("B11 emit({}) returns empty lines + zero summary, no raise",
      lines == [] and s["logged"] == 0 and s["suppressed"] == 0,
      str(s))
lines, s = _log.emit({"grabs": "junk", "fake_bos": None, "pools": 7},
                     now=2000.0)
check("B12 emit(bad types) never raises, counts zero",
      lines == [] and s["total_grabs"] == 0 and s["total_pools"] == 0,
      str(s))

print("== C. Per-cycle cap + summary ==")
_log2 = v.V21DeceptionLog()
_many = {"grabs": [{"tf": "M1", "kind": "SSL", "level": 3700.0 + i,
                    "idx": 10 + i, "close": 3771.0} for i in range(8)],
         "fake_bos": [], "pools": [],
         "invalid_levels": [3700.0 + i for i in range(8)]}
lines, s = _log2.emit(_many, now=3000.0)
check("C1 eight new grabs -> exactly 5 individual lines",
      len(lines) == 5, "lines=%d" % len(lines))
check("C2 summary counts all 8 new grabs, 5 logged",
      s["new_grabs"] == 8 and s["logged"] == 5 and s["total_grabs"] == 8,
      str(s))
lines, s = _log2.emit(_many, now=3001.0)
check("C3 same eight next cycle -> 0 lines, 8 suppressed",
      len(lines) == 0 and s["suppressed"] == 8 and s["new_grabs"] == 0,
      "lines=%d suppressed=%d" % (len(lines), s["suppressed"]))
_mix = {"grabs": [{"tf": "M5", "kind": "SSL", "level": 3760.0, "idx": 5,
                   "close": 3771.0},
                  {"tf": "M5", "kind": "BSL", "level": 3780.0, "idx": 6,
                   "close": 3771.0}],
        "fake_bos": [{"tf": "H1", "direction": "SELL", "level": 3770.0,
                      "idx": 4, "close": 3771.0}],
        "pools": [{"tf": "M1", "kind": "BSL", "price": 3777.99, "count": 2}],
        "invalid_levels": [3760.0, 3780.0, 3770.0]}
lines, s = v.V21DeceptionLog().emit(_mix, now=4000.0)
check("C4 mixed kinds: 2 grabs + 1 fake + 1 pool -> 4 lines",
      len(lines) == 4 and s["new_grabs"] == 2 and s["new_fake_bos"] == 1
      and s["new_pools"] == 1 and s["logged"] == 4,
      str(s))
check("C5 fake-BOS line keeps the exact V21 string",
      any("[V21 FAKE BOS] H1 SELL break @ $3770.00 is fake" in m
          for _, m in lines),
      str([m for _, m in lines]))
_over = {"grabs": [{"tf": "M1", "kind": "SSL", "level": 3700.0 + i,
                    "idx": 10 + i, "close": 3771.0} for i in range(4)],
         "fake_bos": [],
         "pools": [{"tf": "M1", "kind": "SSL", "price": 3780.0 + i, "count": 2}
                   for i in range(3)],
         "invalid_levels": []}
lines, s = v.V21DeceptionLog().emit(_over, now=5000.0)
check("C6 cap applies across kinds: 4 grabs + 3 pools -> 5 lines",
      len(lines) == 5 and s["new_grabs"] == 4 and s["new_pools"] == 3
      and s["logged"] == 5,
      str(s))
_log3 = v.V21DeceptionLog()
_log3.emit(_many, now=6000.0)  # fills the 5-line budget this cycle
lines, s = _log3.emit({"grabs": [{"tf": "M1", "kind": "SSL",
                                  "level": 3799.0, "idx": 20,
                                  "close": 3771.0}],
                       "fake_bos": [], "pools": [],
                       "invalid_levels": [3799.0]}, now=6001.0)
check("C7 budget resets per cycle: a NEW grab next cycle logs",
      len(lines) == 1 and s["new_grabs"] == 1,
      "lines=%d" % len(lines))

print("== D. Recent swings only (Dec 8 live fixtures) ==")
_bars, _st = _grab_fixture(level=3637.40)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D1 stale H4 $3637.40 at price $3775: NO grab",
      dec["grabs"] == [], str(dec["grabs"]))
check("D2 stale H4 $3637.40: NO invalid level",
      not any(abs(x - 3637.40) < 0.01 for x in dec["invalid_levels"]),
      str(dec["invalid_levels"]))
_bars, _st = _grab_fixture(level=3689.38)
dec = v.deception_scan({"D1": _bars}, _st, 1.0, current_price=3775.0)
check("D3 stale D1 $3689.38 at price $3775: NO grab",
      dec["grabs"] == [], str(dec["grabs"]))
check("D4 stale D1 $3689.38: NO invalid level",
      not any(abs(x - 3689.38) < 0.01 for x in dec["invalid_levels"]),
      str(dec["invalid_levels"]))
_bars, _st = _grab_fixture(level=3637.40)
dec = v.deception_scan({"H4": _bars}, _st, 1.0)  # no price = V21 behaviour
check("D5 same H4 fixture WITHOUT a price: grab IS found (V21 parity)",
      len(dec["grabs"]) == 1 and abs(dec["grabs"][0]["level"] - 3637.40) < 0.01,
      str(dec["grabs"]))
_st_near = v.structure_state(NEAR_M1, 1.0)
dec = v.deception_scan({"M1": NEAR_M1}, {"M1": _st_near}, 1.0,
                       current_price=3775.0)
check("D6 near M1 SSL $3769.96 at price $3775: grab STILL detected",
      any(abs(g["level"] - 3769.96) < 0.01 for g in dec["grabs"]),
      str(dec["grabs"]))
check("D7 near M1 SSL $3769.96: level STILL invalidated",
      any(abs(x - 3769.96) < 0.01 for x in dec["invalid_levels"]),
      str(dec["invalid_levels"]))
_bars, _st = _grab_fixture(swing_idx=50, level=3774.0)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D8 swing 150 bars old (age 150 > 100) NEAR price: skipped",
      dec["grabs"] == [], str(dec["grabs"]))
_bars, _st = _grab_fixture(swing_idx=100, level=3774.0)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D9 swing exactly 100 bars old (age 100): evaluated, grab found",
      len(dec["grabs"]) == 1, str(dec["grabs"]))
_bars, _st = _grab_fixture(level=3760.00)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D10 level exactly $15.00 away (ATR 1.0): evaluated, grab found",
      len(dec["grabs"]) == 1, str(dec["grabs"]))
_bars, _st = _grab_fixture(level=3759.99)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D11 level $15.01 away (ATR 1.0): skipped",
      dec["grabs"] == [], str(dec["grabs"]))
_bars, _st = _grab_fixture(level=3745.00, atr=10.0)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D12 level exactly 3x ATR away (ATR 10, $30): evaluated",
      len(dec["grabs"]) == 1, str(dec["grabs"]))
_bars, _st = _grab_fixture(level=3744.99, atr=10.0)
dec = v.deception_scan({"H4": _bars}, _st, 1.0, current_price=3775.0)
check("D13 level 3x ATR + $0.01 away (ATR 10): skipped",
      dec["grabs"] == [], str(dec["grabs"]))
_fb = [mk(3775, 3776, 3774, 3775) for _ in range(200)]
_fb.append(mk(3775, 3776, 3774, 3775.2))  # forming
_st_fb = {"H4": {"atr": 1.0, "swings": [],
                 "last_bos": {"direction": "SELL", "level": 3637.40,
                              "idx": 150, "close": 3636.0, "atr": 1.0}}}
dec = v.deception_scan({"H4": _fb}, _st_fb, 1.0, current_price=3775.0)
check("D14 stale H4 fake BOS $3637.40 at price $3775: NOT reported",
      dec["fake_bos"] == [], str(dec["fake_bos"]))
dec = v.deception_scan({"H4": _fb}, _st_fb, 1.0)  # no price = V21 behaviour
check("D15 same fake BOS WITHOUT a price: reported (V21 parity)",
      len(dec["fake_bos"]) == 1, str(dec["fake_bos"]))
_pb = [mk(3775, 3776, 3774, 3775) for _ in range(200)]
_pb[50] = mk(3775, 3776, 3637.40, 3775)
_pb[60] = mk(3775, 3776, 3637.40, 3775)
_pb.append(mk(3775, 3776, 3774, 3775.2))  # forming
dec = v.deception_scan({"H4": _pb}, {"H4": {"atr": 1.0, "swings": []}},
                       1.0, current_price=3775.0)
check("D16 stale H4 pool $3637.40 (x2 equal lows) at $3775: NOT reported",
      not any(abs(p["price"] - 3637.40) < 0.01 for p in dec["pools"]),
      str(dec["pools"]))
dec = v.deception_scan({"H4": _pb}, {"H4": {"atr": 1.0, "swings": []}}, 1.0)
check("D17 same pool WITHOUT a price: reported (V21 parity)",
      any(abs(p["price"] - 3637.40) < 0.01 for p in dec["pools"]),
      str(dec["pools"]))

print("== E. V21 behaviour unchanged (spot-checks) ==")
_grabs = v.detect_liquidity_grab(NEAR_M1, _st_near["swings"])
check("E1 detect_liquidity_grab (helper UNCHANGED): 1 SSL grab $3769.96",
      len(_grabs) == 1 and _grabs[0]["kind"] == "SSL"
      and abs(_grabs[0]["level"] - 3769.96) < 0.01,
      str(_grabs))
dec = v.deception_scan({"M1": NEAR_M1}, {"M1": _st_near}, 1.0)
check("E2 deception_scan 3-arg call (no price): grab present, V21 parity",
      len(dec["grabs"]) == 1 and any(
          abs(x - 3769.96) < 0.01 for x in dec["invalid_levels"]),
      str(dec))
_bars, _st = _grab_fixture(level=3637.40)
dec = v.deception_scan({"H4": _bars}, _st, 1.0)
check("E3 deception_scan 3-arg on stale H4: grab present, V21 parity",
      len(dec["grabs"]) == 1, str(dec["grabs"]))
_fb2 = [mk(3775, 3776, 3774, 3775) for _ in range(12)]
_fb2[5] = mk(3770, 3777, 3770, 3776)   # strong up candle, body 6
_fb2[6] = mk(3776, 3777, 3775, 3776.5)
_fb2[7] = mk(3776.5, 3778, 3776, 3777)
_fb2.append(mk(3777, 3778, 3776, 3777.2))  # forming
check("E4 is_fake_bos weak close (body 0): True",
      v.is_fake_bos(_fb2, {"idx": 0, "direction": "BUY", "level": 3774.0,
                           "close": 3775.0}, 1.0) is True)
check("E5 is_fake_bos strong close, level holds: False",
      v.is_fake_bos(_fb2, {"idx": 5, "direction": "BUY", "level": 3774.0,
                           "close": 3776.0}, 1.0) is False)
_book = v.V21PendingBook()
_p1 = _book.arm({"direction": "BUY", "trigger": 3775.0})
_p1b = _book.arm({"direction": "BUY", "trigger": 3775.2})
_p2 = _book.arm({"direction": "BUY", "trigger": 3780.0})
_p3 = _book.arm({"direction": "BUY", "trigger": 3785.0})
check("E6 pending book arms a BUY pending",
      _p1 is not None and abs(_p1["trigger"] - 3775.0) < 0.01,
      str(_p1))
check("E7 pending book dedupes a trigger within $0.50",
      _p1b is _p1, str(_p1b))
check("E8 pending book arms a second BUY at a different level",
      _p2 is not None and abs(_p2["trigger"] - 3780.0) < 0.01,
      str(_p2))
check("E9 pending book refuses a third BUY (max 2 per direction)",
      _p3 is None, str(_p3))
_m1 = [mk(3770, 3771, 3769, 3770) for _ in range(10)]
_m1.append(mk(3773, 3779, 3773, 3778))  # last CLOSED: strong up close > 3775
_m1.append(mk(3778, 3779, 3777, 3778.2))  # forming
_ok, _why = v.confirm_release({"direction": "BUY", "trigger": 3775.0},
                              _m1, 3776.0, 0.5, 1.0)
check("E10 confirm_release BUY happy path still releases",
      _ok is True, _why)
_ok, _why = v.confirm_release({"direction": "BUY", "trigger": 3775.0},
                              _m1, 3776.0, 3.50, 1.0)
check("E11 confirm_release still refuses spread $3.50 > $3.00 cap",
      _ok is False and "spread" in _why, _why)
check("E12 arm_candidates with no M15 state still returns []",
      v.arm_candidates({}, 3775.0, 1.0) == [])
_al = v.mtf_alignment({"M15": {"regime": "RANGE"},
                       "H1": {"regime": "RANGE"}})
check("E13 mtf_alignment all-RANGE still reports aligned=None",
      _al.get("aligned") is None, str(_al))

print("== F. Engine wiring (AST) ==")
check("F1 engine imports V21DeceptionLog",
      "V21DeceptionLog" in ee_src)
check("F2 engine passes current_price into deception_scan",
      "current_price=current_price" in extract_function(ee_src, "_v21_refresh_structure"),
      "")
check("F3 engine emits one [V21 DECEPTION SUMMARY] per refresh",
      "[V21 DECEPTION SUMMARY]" in extract_function(ee_src, "_v21_refresh_structure"),
      "")
check("F4 engine initialises self._v21_deception_log in __init__",
      "self._v21_deception_log = V21DeceptionLog()" in ee_src)
_refresh = extract_function(ee_src, "_v21_refresh_structure")
check("F5 old per-event dedupe loops (grab:/fakebos:/pool:) are gone",
      '"grab:' not in _refresh and '"fakebos:' not in _refresh
      and '"pool:' not in _refresh,
      "")
check("F6 invalidation still computed from dec (trading unchanged)",
      "invalid_levels = list(dec.get" in _refresh,
      "")
check("F7 engine still calls deception_scan (scan itself unchanged)",
      "deception_scan(candles_by_tf, states, atr_m15" in _refresh,
      "")

print("== G. W1/MN data (fix (c) DEFERRED — audit evidence) ==")
check("G1 V21 D1 lookback is still 250 (NOT extended in code)",
      v.V21_FETCH_BARS["DAY"] == 250,
      str(v.V21_FETCH_BARS.get("DAY")))
_d1_30 = [{"open": 3770.0 + i, "high": 3771.0 + i, "low": 3769.0 + i,
           "close": 3770.5 + i} for i in range(30)]
_w1_30 = v.resample_candles(_d1_30, 7)
check("G2 30 D1 bars (live broker volume) -> 4 W1 bars (< 20, so SKIP)",
      len(_w1_30) == 4, "bars=%d" % len(_w1_30))
check("G3 4 W1 bars is below V21_MIN_BARS=20 (TF SKIP fires)",
      len(_w1_30) < v.V21_MIN_BARS,
      "bars=%d min=%d" % (len(_w1_30), v.V21_MIN_BARS))
_d1_140 = [{"open": 3770.0 + i, "high": 3771.0 + i, "low": 3769.0 + i,
            "close": 3770.5 + i} for i in range(140)]
check("G4 140 D1 bars -> exactly 20 W1 bars (the math, not the fetch)",
      len(v.resample_candles(_d1_140, 7)) == 20)
_d1_600 = [{"open": 3770.0 + i, "high": 3771.0 + i, "low": 3769.0 + i,
            "close": 3770.5 + i} for i in range(600)]
check("G5 600 D1 bars -> exactly 20 MN bars (the math, not the fetch)",
      len(v.resample_candles(_d1_600, 30)) == 20)

print("== H. No promises in the V21.1-added strings ==")
# Scope is ONLY the V21.1 additions: the legacy engine (V15 era)
# already contains the word "Guaranteed" in a TP2 Telegram message
# (lines 548/576) and the V21 module a "no loss halt" comment —
# pre-existing wording V21.1 does not touch and does not reword.
def extract_class(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("class %s not found" % name)


_v211_mod = (ast.get_docstring(ast.parse(mod_src)) or "") \
    + extract_function(mod_src, "_v211_swing_is_live") \
    + extract_function(mod_src, "deception_scan") \
    + extract_class(mod_src, "V21DeceptionLog")
_v211_ee = extract_function(ee_src, "_v21_refresh_structure")
for _bad in ("guaranteed", "guarantee", "100% win", "sure profit",
             "risk-free", "no loss"):
    check("H1 no '%s' in V21.1 module additions" % _bad,
          _bad not in _v211_mod.lower())
    check("H2 no '%s' in V21.1 engine wiring" % _bad,
          _bad not in _v211_ee.lower())

print("")
print("V21.1: %d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
