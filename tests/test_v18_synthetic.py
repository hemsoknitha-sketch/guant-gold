"""Quant Gold V18 synthetic tests (NOT a live/backtest).

V18 is a DIAGNOSTIC release on top of V17: it changes NO trading
threshold, it only makes the V17 cycle visible (startup proof,
throttled [V17 CONFLUENCE] heartbeat, error-level V17 exceptions,
dedupe of the [V16 BLOCK REMOVED] per-cycle spam).

Tests the ACTUAL shipped V18 engine code by AST-extracting the V18/V17
functions and constants from the working copy and executing them with
stubs - the same pattern as the V16/V17 tests (the full engine cannot
be imported on this VM, missing 'database' etc. - the VPS has them).

Run: python tests/test_v18_synthetic.py  (from the repo root)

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
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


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
    lg = logging.getLogger("test_v18_%d" % (int(time.time() * 1000) % 100000))
    lg.setLevel(logging.DEBUG)
    lg.handlers = []
    lg.propagate = False
    h = _ListHandler()
    lg.addHandler(h)
    return lg, h


def df_from_closes(closes, spread=1.2, vol=150):
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "open": closes - 0.3, "high": closes + spread,
        "low": closes - spread, "close": closes,
        "volume": np.full(len(closes), vol, dtype=float)})


# ================================================================ 1. constants
print("== 1. V18 constants + V15/V16/V17 thresholds UNCHANGED ==")
consts = extract_assignments(ee_src, {
    "V18_ENABLED", "V18_HEARTBEAT_SECONDS", "V18_LOG_DEDUPE_SECONDS",
    "V17_ENABLED", "V17_SCORE_MIN", "V17_CLUSTER_MIN_TOOLS",
    "V17_TP_MIN_R", "V17_PENDING_TTL_SECONDS", "V17_PENDING_MAX",
    "V17_NEWS_SPREAD_MAX", "V17_CONF_MIN",
    "V16_ENABLED", "V16_CONF_MIN", "V16_SL_MIN", "V16_SL_MAX",
    "V16_TP_MIN_R", "V16_PENDING_TTL_SECONDS", "V16_PENDING_MAX",
    "V16_WHIPSAW_MAX_FRAC", "V15_SPREAD_MAX", "V15_WIN_FLOOR_PTS",
    "V15_WIN_FLOOR_USD", "V15_PYRAMID_MAX_LAYERS", "V15_FLIP_MAX_SECONDS",
})
check("V18_ENABLED is True", consts.get("V18_ENABLED") is True)
check("V18 heartbeat 60s", consts.get("V18_HEARTBEAT_SECONDS") == 60.0)
check("V18 dedupe 60s", consts.get("V18_LOG_DEDUPE_SECONDS") == 60.0)
check("V17 score gate still 35 (NOT loosened)", consts.get("V17_SCORE_MIN") == 35.0)
check("V17 cluster still >=3 tools", consts.get("V17_CLUSTER_MIN_TOOLS") == 3)
check("V17 TP min still 2.0R", consts.get("V17_TP_MIN_R") == 2.00)
check("V17 conf min still 75", consts.get("V17_CONF_MIN") == 75.0)
check("V17 TTL still 900s", consts.get("V17_PENDING_TTL_SECONDS") == 900.0)
check("V16 SL clamp still $4-9", consts.get("V16_SL_MIN") == 4.0 and consts.get("V16_SL_MAX") == 9.0)
check("V16 TP min still 2.0R", consts.get("V16_TP_MIN_R") == 2.00)
check("V15 spread cap still $3.00", consts.get("V15_SPREAD_MAX") == 3.00)

# ================================================================ 2. source presence
print("== 2. Source presence: tags, hook wiring, V18 switch ==")
check("log tag [V18 STARTUP] present", "[V18 STARTUP]" in ee_src)
check("log tag [V17 CONFLUENCE] present", "[V17 CONFLUENCE]" in ee_src)
check("log tag [V18 V17 ERROR] present", "[V18 V17 ERROR]" in ee_src)
check("V17 cycle takes diag param", "def _v17_cycle(self, signal_data, current_price, spread, confidence, diag=None)" in ee_src)
check("confluence takes diag param", "def _v17_confluence(self, signal_data, diag=None)" in ee_src)
check("main cycle passes diag to _v17_cycle", "_v18_diag)" in ee_src and "self._v17_cycle(" in ee_src)
check("main cycle calls startup-once", "self._v18_log_startup_once()" in ee_src)
check("main cycle calls heartbeat", "self._v18_heartbeat(_v18_diag)" in ee_src)
check("startup line carries hook file:line", "hook=execution/execution_engine.py:" in ee_src)
check("heartbeat throttled by V18_HEARTBEAT_SECONDS", "V18_HEARTBEAT_SECONDS" in ee_src)
check("V16 BLOCK REMOVED sites route via dedupe (3 sites)", ee_src.count("self._v18_deduped_log(") >= 6)
check("release-path [V16 BLOCK REMOVED] left undeduped (fires once per release)",
      'logger.info("🛡️ [V16 BLOCK REMOVED] Pending release bypasses' in ee_src)
check("V18_ENABLED=False guard in heartbeat", "if not V18_ENABLED:\n            return" in ee_src)
check("hook audit comment present (V17 silence evidence)", "grep -c \"V17\"" in ee_src)
check("no threshold changed by V18 (comment says so)", "changes NO trading threshold" in ee_src)

# ================================================================ 3. exec helpers
ns = {"logging": logging, "time": time, "logger": logging.getLogger("test_v18")}
ns.update({"Tuple": tuple, "Optional": type(None), "Dict": dict, "Any": object, "List": list})
ns.update(consts)
for _fn in ("_v18_log_startup_once", "_v18_deduped_log", "_v18_heartbeat",
            "_v17_cycle", "_v17_confluence"):
    exec(extract_function(ee_src, _fn), ns)


class _Stub:
    pass


def bind(fn_name, stub):
    return types.MethodType(ns[fn_name], stub)


# ================================================================ 4. startup proof
print("== 3. Startup proof: once, with import status + hook ==")
lg, h = fresh_logger()
ns["logger"] = lg
ns["_v17_matrix_module"] = lambda: {"matrix": object()}
st = _Stub()
st._v18_log_startup_once = bind("_v18_log_startup_once", st)
st._v18_log_startup_once()
st._v18_log_startup_once()
st._v18_log_startup_once()
check("startup logs exactly once per process", len(h.records) == 1, str(h.records))
check("startup line has [V18 STARTUP]", len(h.records) == 1 and "[V18 STARTUP]" in h.records[0])
check("startup line shows V17_ENABLED=True", len(h.records) == 1 and "V17_ENABLED=True" in h.records[0])
check("startup line shows matrix_import=OK", len(h.records) == 1 and "matrix_import=OK" in h.records[0])
check("startup line shows hook file:line", len(h.records) == 1 and "hook=execution/execution_engine.py:" in h.records[0])

lg2, h2 = fresh_logger()
ns["logger"] = lg2
ns["_v17_matrix_module"] = lambda: None
st2 = _Stub()
st2._v18_log_startup_once = bind("_v18_log_startup_once", st2)
st2._v18_log_startup_once()
check("startup shows matrix_import=FAIL when module None",
      len(h2.records) == 1 and "matrix_import=FAIL" in h2.records[0], str(h2.records))

# ================================================================ 5. dedupe
print("== 4. Dedupe: same key once, new key at once, again after 60s ==")
lg3, h3 = fresh_logger()
ns["logger"] = lg3
ns["V18_ENABLED"] = True
st3 = _Stub()
st3._v18_deduped_log = bind("_v18_deduped_log", st3)
t0 = 1000000.0
st3._v18_deduped_log("k1", "msg A")
st3._v18_deduped_log("k1", "msg A")
st3._v18_deduped_log("k1", "msg A")
check("same key 3x fast -> logged once", len(h3.records) == 1, str(h3.records))
st3._v18_deduped_log("k2", "msg B")
check("different key -> logged at once", len(h3.records) == 2, str(h3.records))
# fake time travel: move the stored timestamp back 61s
st3._v18_log_seen["k1"] = t0 - 61.0
# NOTE: helper uses real time.time(); simulate by patching time in ns
_real_time = time.time
ns["time"] = types.SimpleNamespace(time=lambda: t0)
st3._v18_deduped_log("k1", "msg A")
check("same key after 61s -> logged again", len(h3.records) == 3, str(h3.records))
ns["time"] = time
# V18 off -> plain log every time
ns["V18_ENABLED"] = False
st3._v18_deduped_log("k1", "msg A")
st3._v18_deduped_log("k1", "msg A")
check("V18 off -> undeduped (exact V17 behaviour)", len(h3.records) == 5, str(h3.records))
ns["V18_ENABLED"] = True

# ================================================================ 6. heartbeat
print("== 5. Heartbeat: throttled, content complete, off when V18 off ==")
lg4, h4 = fresh_logger()
ns["logger"] = lg4
ns["V18_ENABLED"] = True
st4 = _Stub()
st4._v18_heartbeat = bind("_v18_heartbeat", st4)
diag = {"score": 12.5, "direction": "NEUTRAL", "valid": True, "clusters": 1,
        "best_price": 3815.20, "best_tools": ["POC", "FIB618", "OLS"],
        "h1_direction": "BUY", "h1_agree": True, "armed": False,
        "released": False, "fail": "score +12.5 < 35"}
st4._v18_heartbeat(diag)
st4._v18_heartbeat(diag)
st4._v18_heartbeat(diag)
check("heartbeat 3x fast -> logged once", len(h4.records) == 1, str(h4.records))
line = h4.records[0] if h4.records else ""
check("heartbeat has [V17 CONFLUENCE]", "[V17 CONFLUENCE]" in line)
check("heartbeat shows score", "score=+12.5" in line)
check("heartbeat shows direction", "dir=NEUTRAL" in line)
check("heartbeat shows valid", "valid=True" in line)
check("heartbeat shows cluster count", "clusters=1" in line)
check("heartbeat shows best price", "best=$3815.20" in line)
check("heartbeat shows tools", "POC" in line and "FIB618" in line)
check("heartbeat shows h1 agreement", "h1=BUY/agree" in line)
check("heartbeat shows first-failure reason", 'fail="score +12.5 < 35"' in line)
# after 60s it logs again
ns["time"] = types.SimpleNamespace(time=lambda: _real_time() + 61.0)
st4._v18_last_heartbeat_ts = _real_time() - 61.0
st4._v18_heartbeat(diag)
check("heartbeat after 61s -> logged again", len(h4.records) == 2, str(h4.records))
ns["time"] = time
ns["V18_ENABLED"] = False
st4._v18_last_heartbeat_ts = 0.0
st4._v18_heartbeat(diag)
check("V18 off -> no heartbeat", len(h4.records) == 2, str(h4.records))
ns["V18_ENABLED"] = True

# ================================================================ 7. cycle diag
print("== 6. _v17_cycle diag: first failure recorded at every exit ==")


def _set_fail(dg, reason):
    if isinstance(dg, dict) and not dg.get("fail"):
        dg["fail"] = reason


def make_cycle_stub(conf_fn=None, pending=None, arm_fn=None, release_fn=None):
    s = _Stub()
    s._v17_pending = pending
    s._v17_confluence = conf_fn
    s._v17_try_release_pending = release_fn
    s._v17_arm_pending = arm_fn
    s._v18_deduped_log = bind("_v18_deduped_log", s)
    s._v17_cycle = bind("_v17_cycle", s)
    return s


lg5, h5 = fresh_logger()
ns["logger"] = lg5
ns["V17_ENABLED"] = True
ns["V18_ENABLED"] = True

# (a) confluence returns nothing -> matrix_invalid first failure
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (None, []))
s._v17_confluence = lambda sd, dg=None: (_set_fail(dg, "matrix_invalid: TEST"), (None, []))[1]
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("no confluence -> returns None", out is None)
check("no confluence -> fail recorded", "matrix_invalid" in str(d.get("fail", "")), str(d))

# (b) valid conf, no clusters -> no_cluster
conf20 = {"valid": True, "score": 20.0, "direction": "NEUTRAL",
          "h1_direction": "BUY", "h1_valid": True, "reasons": []}
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (conf20, []))
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("valid conf, 0 clusters -> returns None", out is None)
check("valid conf, 0 clusters -> fail=no_cluster", str(d.get("fail", "")).startswith("no_cluster"), str(d))

# (c) score below gate -> score reason
cl = [{"price": 3790.0, "tools": ["POC", "FIB618", "OLS"], "tool_count": 3}]
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (conf20, cl))
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("score 20 < 35 -> returns None", out is None)
check("score 20 < 35 -> fail names the score", "score +20.0 < 35" in str(d.get("fail", "")), str(d))
check("score recorded in diag", d.get("score") == 20.0)

# (d) score passes, cluster below price, arm succeeds -> armed, fail cleared
conf60 = {"valid": True, "score": 60.0, "direction": "BUY",
          "h1_direction": "BUY", "h1_valid": True, "reasons": []}
pend = {"direction": "BUY", "trigger": 3790.0}
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (conf60, cl),
                    arm_fn=lambda *a, **k: pend)
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("score 60 + cluster -> returns None (arm, not release)", out is None)
check("arm success -> diag armed=True", d.get("armed") is True, str(d))
check("arm success -> fail cleared", d.get("fail") == "", str(d))
check("best cluster recorded", d.get("best_price") == 3790.0 and d.get("best_tools") == ["POC", "FIB618", "OLS"], str(d))

# (e) score passes but arm fails -> arm_failed
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (conf60, cl),
                    arm_fn=lambda *a, **k: None)
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("arm returns None -> fail=arm_failed", str(d.get("fail", "")).startswith("arm_failed"), str(d))

# (f) confluence raises -> exception path, [V18 V17 ERROR] logged, no crash
d = {}
def _boom(sd, dg=None):
    raise RuntimeError("boom-test")
s = make_cycle_stub(conf_fn=_boom)
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("confluence raises -> cycle returns None (no crash)", out is None)
check("confluence raises -> fail=confluence_exception", str(d.get("fail", "")).startswith("confluence_exception"), str(d))
check("confluence raises -> [V18 V17 ERROR] logged at error level",
      any("[V18 V17 ERROR]" in r for r in h5.records), str(h5.records))

# (g) V17_ENABLED=False -> fail recorded, nothing armed
ns["V17_ENABLED"] = False
d = {}
s = make_cycle_stub(conf_fn=lambda sd, dg=None: (conf60, cl))
out = s._v17_cycle({}, 3800.0, 0.50, 80.0, d)
check("V17 off -> returns None", out is None)
check("V17 off -> fail=V17_ENABLED=False", d.get("fail") == "V17_ENABLED=False", str(d))
ns["V17_ENABLED"] = True


# ================================================================ 8. confluence diag
print("== 7. _v17_confluence diag: import/invalid reasons recorded ==")


class _FakeMTF:
    def __init__(self, df15, dfh=None):
        self._d = {"M15": df15, "H1": dfh}

    def get_timeframe_df(self, tf):
        return self._d.get(tf)


def _confluence_ns(matrix_fn):
    n2 = dict(ns)
    n2["_v17_matrix_module"] = matrix_fn
    n2["_v17_matrix_module"] = matrix_fn
    return n2


# (a) matrix import fails -> (None, []), fail=matrix_import_failed
lg6, h6 = fresh_logger()
n2 = _confluence_ns(lambda: None)
n2["logger"] = lg6
exec(extract_function(ee_src, "_v17_confluence"), n2)
s = _Stub()
s.mtf_engine = _FakeMTF(df_from_closes(list(range(3700, 3730))))
s._v16_structural_levels = lambda sd: {"pole_hi": 0.0, "pole_lo": 0.0, "m15_hi6": 0.0,
                                       "m15_lo6": 0.0, "fib_sup": 0.0, "fib_res": 0.0,
                                       "ols_lower": 0.0, "ols_upper": 0.0,
                                       "atr_m15": 6.5, "atr_h1": 14.0}
s._v17_confluence = types.MethodType(n2["_v17_confluence"], s)
d = {}
out = s._v17_confluence({"current_price": 3715.0}, d)
check("import fail -> (None, [])", out == (None, []))
check("import fail -> fail=matrix_import_failed", str(d.get("fail", "")).startswith("matrix_import_failed"), str(d))

# (b) matrix returns invalid conf -> fail=matrix_invalid + reason
class _FakeMatrixInvalid:
    def compute_confluence(self, df15, price, dfh=None):
        return {"valid": False, "score": 0.0, "direction": "NEUTRAL",
                "reasons": ["INSUFFICIENT_DATA_FOR_MATRIX"], "clusters": []}


def _fake_mod(matrix):
    return {"matrix": matrix,
            "build_candidate_levels": lambda conf, extra_levels=None: [],
            "find_confluence_clusters": lambda cand, tol=1.5: [],
            "snap_to_market_grid": lambda p, g: p,
            "ohlc_candidates_from_df": lambda df, max_bars=40: [],
            "kelly_lot": lambda *a, **k: 0.01,
            "compute_rrr": lambda e, s, t: 0.0}


n2 = _confluence_ns(lambda: _fake_mod(_FakeMatrixInvalid()))
n2["logger"] = lg6
exec(extract_function(ee_src, "_v17_confluence"), n2)
s._v17_confluence = types.MethodType(n2["_v17_confluence"], s)
d = {}
out = s._v17_confluence({"current_price": 3715.0}, d)
check("invalid conf -> (None, [])", out == (None, []))
check("invalid conf -> fail carries matrix reason",
      "matrix_invalid: INSUFFICIENT_DATA_FOR_MATRIX" in str(d.get("fail", "")), str(d))

# (c) matrix returns valid conf + clusters -> (conf, clusters), diag valid
class _FakeMatrixValid:
    def compute_confluence(self, df15, price, dfh=None):
        return {"valid": True, "score": 60.0, "direction": "BUY",
                "h1_direction": "BUY", "h1_valid": True, "reasons": [],
                "cluster_tol": 1.5, "clusters": [],
                "fibonacci": {"ext_1618": 3850.0}}


def _cand(conf, extra_levels=None):
    return [{"price": 3790.0, "tool": "POC", "direction": "BUY"},
            {"price": 3790.4, "tool": "FIB618", "direction": "BUY"},
            {"price": 3790.2, "tool": "OLS", "direction": "BUY"}]


def _clusters(cand, tol=1.5):
    return [{"price": 3790.2, "tools": ["POC", "FIB618", "OLS"], "tool_count": 3}]


n2 = _confluence_ns(lambda: {"matrix": _FakeMatrixValid(),
                             "build_candidate_levels": _cand,
                             "find_confluence_clusters": _clusters,
                             "snap_to_market_grid": lambda p, g: p,
                             "ohlc_candidates_from_df": lambda df, max_bars=40: [3790.0],
                             "kelly_lot": lambda *a, **k: 0.01,
                             "compute_rrr": lambda e, s, t: 2.5})
n2["logger"] = lg6
exec(extract_function(ee_src, "_v17_confluence"), n2)
s._v17_confluence = types.MethodType(n2["_v17_confluence"], s)
d = {}
out = s._v17_confluence({"current_price": 3715.0}, d)
check("valid conf -> returns (conf, clusters)", isinstance(out, tuple) and len(out[1]) == 1, str(out))
check("valid conf -> diag valid=True", d.get("valid") is True, str(d))
check("valid conf -> diag clusters=1", d.get("clusters") == 1, str(d))
check("valid conf -> diag score=60", d.get("score") == 60.0, str(d))
check("valid conf -> diag h1_direction=BUY", d.get("h1_direction") == "BUY", str(d))

print()
print(f"RESULT: {passed} passed, {failed} failed")
if failed:
    raise SystemExit(1)
print("OK: synthetic test passed")
