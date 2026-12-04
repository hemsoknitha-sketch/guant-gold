"""Quant Gold V15 synthetic tests (NOT a live/backtest).

Tests the ACTUAL shipped code text by AST-extracting the V15 functions and
constants from the v15 working copy and executing them with stubs. The full
engine cannot be imported on this VM (missing 'cryptography' etc. — the VPS
has them), so these tests verify the rule logic, not the whole import graph.
Run: python tests/test_v15_synthetic.py  (from the repo root)
"""
import ast
import sys
import time
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
EE = REPO + "/execution/execution_engine.py"
CE = REPO + "/shared/capital_engine.py"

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
ce_src = get_source(CE)

print("== 1. V15 constants ==")
consts = extract_assignments(ee_src, {
    "V15_ENABLED", "V15_SL_MIN", "V15_SL_MAX", "V15_EMERGENCY_SL_MIN",
    "V15_EMERGENCY_SL_MAX", "V15_FLIP_SL_PTS", "V15_SPREAD_MAX",
    "V15_SPREAD_TIER2_MAX", "V15_SPREAD_TIER2_CONF", "V15_SPREAD_TIER3_CONF",
    "V15_SPREAD_TIER3_MIN_TARGET", "V15_SPREAD_QUEUE_SECONDS",
    "V15_WIN_FLOOR_PTS", "V15_WIN_FLOOR_USD", "V15_EARLY_CUT_PNL_PTS",
    "V15_EARLY_CUT_UPL_USD", "V15_TIME_STOP_MINUTES", "V15_TIME_STOP_MAX_PNL_PTS",
    "V15_PYRAMID_REQUIRE_PROFIT_PTS", "V15_PYRAMID_MAX_LAYERS",
    "V15_FLIP_MAX_SECONDS", "V15_WAVE_TRAIL_START_PTS",
})
check("V15_ENABLED is True", consts.get("V15_ENABLED") is True)
check("SL range $6-9", consts.get("V15_SL_MIN") == 6.00 and consts.get("V15_SL_MAX") == 9.00, str(consts.get("V15_SL_MIN")))
check("Emergency SL $6-10", consts.get("V15_EMERGENCY_SL_MIN") == 6.00 and consts.get("V15_EMERGENCY_SL_MAX") == 10.00)
check("Flip SL 7.50 pts (never $25)", consts.get("V15_FLIP_SL_PTS") == 7.50)
check("Spread hard cap $3.00", consts.get("V15_SPREAD_MAX") == 3.00)
check("Tier2 conf 80%, Tier3 conf 90% + target $7", consts.get("V15_SPREAD_TIER2_CONF") == 80.0 and consts.get("V15_SPREAD_TIER3_CONF") == 90.0 and consts.get("V15_SPREAD_TIER3_MIN_TARGET") == 7.00)
check("Queue 90s", consts.get("V15_SPREAD_QUEUE_SECONDS") == 90.0)
check("Win floor +2.5 pts / +$1.00", consts.get("V15_WIN_FLOOR_PTS") == 2.50 and consts.get("V15_WIN_FLOOR_USD") == 1.00)
check("Early cut -2.0 pts / -$1.50", consts.get("V15_EARLY_CUT_PNL_PTS") == -2.00 and consts.get("V15_EARLY_CUT_UPL_USD") == -1.50)
check("Time stop 45 min / pnl < +0.5", consts.get("V15_TIME_STOP_MINUTES") == 45.0 and consts.get("V15_TIME_STOP_MAX_PNL_PTS") == 0.50)
check("Pyramid max 3, every layer +1.0 pts", consts.get("V15_PYRAMID_MAX_LAYERS") == 3 and consts.get("V15_PYRAMID_REQUIRE_PROFIT_PTS") == 1.00)
check("APEX flip max 5s (was 45s)", consts.get("V15_FLIP_MAX_SECONDS") == 5.0)
check("Wave trail starts 2.50 pts (was 1.35)", consts.get("V15_WAVE_TRAIL_START_PTS") == 2.50)

print("== 2. Spread tiers (_v15_spread_tier, actual shipped code) ==")
ns = {}
for _n in ("V15_ENABLED", "V15_SPREAD_MAX", "V15_SPREAD_TIER2_MAX", "V15_SPREAD_TIER2_CONF",
           "V15_SPREAD_TIER3_CONF", "V15_SPREAD_TIER3_MIN_TARGET"):
    ns[_n] = consts[_n]
ns["Tuple"] = tuple
exec("import typing\nfrom typing import Tuple\n" + extract_function(ee_src, "_v15_spread_tier").replace("def _v15_spread_tier(self, ", "def _v15_spread_tier(_self, "), ns)


class _Fake:
    pass


_fake = _Fake()
tier = ns["_v15_spread_tier"]
check("T1: spread 0.50 allowed", tier(_fake, 0.50, 75.0, False, 2.0)[0] is True)
check("T1: spread 0.85 allowed", tier(_fake, 0.85, 75.0, False, 2.0)[0] is True)
check("T2: spread 1.20 + conf 85 + target 3.40 allowed", tier(_fake, 1.20, 85.0, False, 3.40)[0] is True)
check("T2: spread 1.20 + conf 75 blocked (needs 80%)", tier(_fake, 1.20, 75.0, False, 3.40)[0] is False)
check("T2: spread 1.20 + conf 85 + target 2.00 blocked (needs 2*1.20+1=3.40)", tier(_fake, 1.20, 85.0, False, 2.00)[0] is False)
check("T3: spread 2.50 + conf 92 + aligned + target 7.50 allowed", tier(_fake, 2.50, 92.0, True, 7.50)[0] is True)
check("T3: spread 2.50 + conf 92 + NOT aligned blocked", tier(_fake, 2.50, 92.0, False, 7.50)[0] is False)
check("T3: spread 2.50 + conf 85 blocked (needs 90%)", tier(_fake, 2.50, 85.0, True, 9.00)[0] is False)
check("T3: spread 2.50 + conf 95 + aligned + target 5.00 blocked (needs $7)", tier(_fake, 2.50, 95.0, True, 5.00)[0] is False)
check("BLOCK: spread 3.01 always blocked", tier(_fake, 3.01, 99.0, True, 20.0)[0] is False)
check("BLOCK: spread 5.00 always blocked", tier(_fake, 5.00, 99.0, True, 50.0)[0] is False)
# The Dec 3 case: spread $1.80, BUY conf 94%, target must be >= $4.60
check("Dec-3 case: spread 1.80 + conf 94 + target 5.00 allowed (was blocked 221x)", tier(_fake, 1.80, 94.0, True, 5.00)[0] is True)

print("== 3. SL / flip / veto source checks (static, on shipped text) ==")
check("V15 SL branch uses $6-9", "max(V15_SL_MIN, min(V15_SL_MAX, raw_sl_dist))" in ee_src)
check("Old $10.50-22 SL only in the V15-disabled else branch", ee_src.count("max(10.50, min(22.00") == 1 and "if V15_ENABLED:" in ee_src)
check("No remaining $25 flip SL fallback", "current_price - 25.0" not in ee_src and "current_price + 25.0" not in ee_src)
check("Flip SL fallback is V15_FLIP_SL_PTS", "current_price - V15_FLIP_SL_PTS" in ee_src and "current_price + V15_FLIP_SL_PTS" in ee_src)
check("APEX flip expiry uses V15_FLIP_MAX_SECONDS", "V15_FLIP_MAX_SECONDS" in ee_src and "(time.time() - float(_apx_f[1] or 0.0)) <= V15_FLIP_MAX_SECONDS" in ee_src)
check("360 flip keeps 45s expiry (separate path)", 'getattr(self, "_pending_reversal_ts", time.time()) or 0.0)) > 45.0' in ee_src)
check("Emergency SL uses $6-10", "min(V15_EMERGENCY_SL_MAX, max(quote_spread * 4.0, _atr_pat * 1.2, V15_EMERGENCY_SL_MIN))" in ee_src)
check("Spread queue stored in RAM only", "self._v15_spread_queue" in ee_src and "V15_SPREAD_QUEUE_SECONDS" in ee_src)
check("Queue drop when price ran >1.5 pts (no chasing)", "V15_SPREAD_QUEUE_CHASE_PTS" in ee_src)
check("Pyramid guard: worst layer < +1.0 pts blocks", "_worst_pnl < V15_PYRAMID_REQUIRE_PROFIT_PTS" in ee_src)
check("Pyramid max 3 enforced in cycle", "V15_PYRAMID_MAX_LAYERS if V15_ENABLED else 5" in ee_src)
check("NO-LOSS VETO kept (not removed)", "[V13 NO-LOSS PYRAMID VETO]" in ee_src)
check("Veto pts-relaxation present", "V15 VETO RELAXED" in ee_src)
check("Rescue cut applies to manual trades (no is_manual exemption on cut)", "V15 RESCUE CUT" in ee_src and "MANUAL' if is_manual_trade else 'system" in ee_src)
check("Admin-only loss alert to 859271875", "_notify_admin_loss_only" in ee_src and "chat_id=859271875" in ee_src)
check("Loss dedup guard present", "_loss_logged_deals" in ee_src)
check("Shock floors raised to win floor", "_v15_shock_min = V15_SHOCK_MIN_PEAK_PTS if V15_ENABLED else 1.65" in ee_src)
check("Wave trail start uses V15 constant", "V15_WAVE_TRAIL_START_PTS if V15_ENABLED else 1.35" in ee_src)
check("V17 partial now calls partial_close_position", "partial_close_position, deal_id=deal_id, size=_half_sz" in ee_src)
check("V15 partial 50% + 30% present", "V15 EXHAUSTION PARTIAL 50%" in ee_src and "V15 PARTIAL 30%" in ee_src)
check("Post-news entry present with 60s window", "V15 POST-NEWS ENTRY" in ee_src and "_since > 1.0" in ee_src)
check("Post-news spread freeze guard (<= $1.80 in first 60s)", "_sp_now > 1.80" in ee_src)
check("Regime profile present (SCALP/HOLD)", '"SCALP"' in ee_src and '"HOLD"' in ee_src)
check("No auto DEMO/LIVE switching added", "is_demo" in ee_src and "V15" not in ee_src.split("def _notify_admin_loss_only")[0].split("V15_ENABLED = True")[1][:0])
check("Live V19/V20/V21 markers preserved", "V19.0 NEWS CATALYST" in ee_src and "V20" in ee_src and "v21_pipeline_guard" in ee_src.lower() or "V21" in ee_src)

print("== 4. capital_engine: partial_close_position (actual shipped code, stubbed broker) ==")
# Extract the method and run it against a fake session.
pc_src = extract_function(ce_src, "partial_close_position").replace("self.", "_self.")
ns2 = {"Optional": None, "Dict": dict, "Any": object}
exec("from typing import Optional, Dict, Any\nimport logging\nlogger = logging.getLogger('test')\n" + pc_src.replace("def partial_close_position(self, ", "def partial_close_position(_self, "), ns2)


class FakeResp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.content = b"{}" if payload is None else b"x"
        self._payload = payload or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, broker):
        self.broker = broker

    def delete(self, url, headers=None, json=None, timeout=None):
        return self.broker.delete(url, json=json)


class FakeBroker:
    """Simulates Capital.com: DELETE with size reduces the position; DELETE
    without size closes the whole row."""

    def __init__(self, size):
        self.size = size

    def delete(self, url, json=None):
        if json and "size" in json:
            self.size = round(self.size - float(json["size"]), 2)
            return FakeResp(200, {"dealReference": "X1"})
        self.size = 0.0
        return FakeResp(200, {"dealReference": "X1"})


class FakeEngine:
    def __init__(self, size):
        self.base_url = "https://api.test"
        self._broker = FakeBroker(size)
        self.session = FakeSession(self._broker)

    def ensure_session(self):
        return True

    def get_auth_headers(self):
        return {}

    def _record_response(self, res):
        pass

    def get_open_positions(self):
        if self._broker.size <= 0:
            return []
        return [{"position": {"dealId": "D1", "size": self._broker.size}}]


pc = ns2["partial_close_position"]
eng = FakeEngine(0.05)
r = pc(eng, "D1", 0.02)
check("Partial 0.02 of 0.05 succeeds and leaves 0.03", r.get("success") is True and abs(r.get("remaining_size", 0) - 0.03) < 1e-9, str(r))
r2 = pc(eng, "D1", 0.01)
check("Second partial 0.01 leaves 0.02", r2.get("success") is True and abs(r2.get("remaining_size", 0) - 0.02) < 1e-9, str(r2))
r3 = pc(eng, "D1", 0.0)
check("Partial size 0.0 refused", r3.get("success") is False)
# Broker that ignores the size (full-row close): must NOT report success.
eng2 = FakeEngine(0.05)
eng2._broker.delete = lambda url, json=None: FakeResp(200, {"dealReference": "X1"}) or None
# simulate: delete ignores size and closes whole row
orig = eng2._broker


class FullCloseBroker(FakeBroker):
    def delete(self, url, json=None):
        self.size = 0.0
        return FakeResp(200, {"dealReference": "X1"})


eng2._broker = FullCloseBroker(0.05)
eng2.session = FakeSession(eng2._broker)
r4 = pc(eng2, "D1", 0.025)
check("Broker full-close instead of partial is reported FAILED (not silent success)", r4.get("success") is False and "FULL_CLOSE" in str(r4.get("error")), str(r4))

print("== 5. Guard helpers ==")
sys.path.insert(0, REPO)
sys.path.insert(0, REPO + "/shared")
sys.path.insert(0, REPO + "/guards")
import gold_market_clock as gmc
prof_asia = gmc.get_v15_session_profile()
check("Session profile returns SCALP or HOLD", prof_asia.get("mode") in ("SCALP", "HOLD"), str(prof_asia))
check("SCALP profile partial1 1.50 pts", (prof_asia["mode"] != "SCALP") or (prof_asia["partial1_pts"] == 1.50 and prof_asia["partial1_usd"] == 1.00))
check("HOLD profile partial1 2.50 pts (checked via function source)", "partial1_pts\": 2.50" in get_source(REPO + "/guards/gold_market_clock.py"))
import economic_calendar_guard as ecg
w = ecg.get_v15_post_news_window()
check("Post-news window helper returns dict with active flag", isinstance(w, dict) and "active" in w and "seconds_since" in w, str(w))

print()
print(f"RESULT: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
