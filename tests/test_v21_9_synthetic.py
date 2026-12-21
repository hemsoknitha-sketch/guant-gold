"""Quant Gold V21.9 synthetic tests (NOT a live/backtest).

V21.9 (Dec 21 2026) adds ONE safety guard on top of V21.7 (live,
commit 8d84995): the account identity guard in
shared/capital_engine.py. It does NOT include V21.8 continuation
re-entry (built, not deployed; Sinath chose to keep V21.7).

Evidence (Dec 21 13:53 PP): one V21 release, but Sinath's account
showed 2 BUY 0.25 positions. Journal: SIZE FLOOR for users
859271875 and 1744387717; order o_bb2ac0d submitted; then
"Auto-switching session to requested account None", "Could not
switch to None, active remains 329832717876539678" (Sinath DEMO),
"Session established successfully [DEMO] Account ID:
329832717876539678", then a second order o_c21c21c submitted
anyway. Broker sync mapped both refs to the same deal and
auto-adopted a second live BUY.

Root causes: (1) factory operator precedence turned a missing
demo_account_id into the literal string "None"; (2) the
constructor kept "None" as a real desired account id;
(3) authenticate() only warned when the switch to the desired
account failed and still claimed success on the wrong account;
(4) place_position()/execute_smart_tradfi_order() never checked
active_account_id == desired_account_id before submitting, so a
VIP demo-sandbox engine built with env (super-admin) demo
credentials could submit onto Sinath's demo account.

V21.9 rule: missing account ids normalize to "" (never "None");
authenticate() fails closed when the desired account cannot be
made active; every order submission is blocked unless the active
account is proven to be the desired account (desired empty: only
the super-admin engine may proceed). Close/stop management is
NOT guarded - SL protection must never be blocked.

ALL other rules unchanged: V21.7 pending direction gate, V21.6
M15+H1 alignment, V21.5 exit, direction veto, R:R, 0.25 oz size
floor / SIZE BLOCK, spread block, loss halt.

No network: database is stubbed before import, engines are built
with dummy credentials, and session/switch methods are stubbed.

Run: python tests/test_v21_9_synthetic.py  (from the repo root)
"""
import ast
import sys
import types
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[1])
MOD = REPO + "/shared/capital_engine.py"

# Stub `database` before importing capital_engine (it imports it
# at module level); the guard paths under test never touch it.
sys.modules.setdefault("database", types.ModuleType("database"))
sys.path.insert(0, REPO + "/shared")
import capital_engine as ce  # noqa: E402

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


def func_segment(source, name):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    return ""


def make_engine(cid, desired, active=None):
    e = ce.CapitalComEngine(
        api_key="dummy-key",
        identifier="dummy@example.com",
        password="dummy-password",
        is_demo=True,
        custom_chat_id=cid,
        desired_account_id=desired,
    )
    e.active_account_id = active
    # No network: session/switch are stubbed per test as needed.
    e.ensure_session = lambda: True
    return e


norm = ce._v21_9_normalize_account_id
ADMIN = ce.SUPER_ADMIN_ID
VIP = 1744387717
ADMIN_DEMO = "329832717876539678"
VIP_ACC = "111222333444555666"

print("== normalize account id ==")
check("None -> ''", norm(None) == "")
check("'' -> ''", norm("") == "")
check("'   ' -> ''", norm("   ") == "")
check("'None' -> ''", norm("None") == "")
check("' none ' -> ''", norm(" none ") == "")
check("'NULL' -> ''", norm("NULL") == "")
check("'undefined' -> ''", norm("undefined") == "")
check("' Undefined ' -> ''", norm(" Undefined ") == "")
check("valid id kept, stripped",
      norm(" 216890638652757188 ") == "216890638652757188")
check("numeric id stringified", norm(12345) == "12345")

print("== Dec 21 factory replay ==")
creds = {"account_id": VIP_ACC}  # demo_account_id missing
is_demo = True
old_expr = str(creds.get("demo_account_id") if is_demo
               else creds.get("account_id") or "").strip()
check("old factory expression produced literal 'None' (the bug)",
      old_expr == "None", old_expr)
new_expr = norm(str((creds.get("demo_account_id") if is_demo
                     else creds.get("account_id")) or ""))
check("new factory expression produces '' (missing stays missing)",
      new_expr == "", repr(new_expr))
creds2 = {"account_id": VIP_ACC, "demo_account_id": ADMIN_DEMO}
check("present demo_account_id still selected",
      norm(str((creds2.get("demo_account_id") if True
                else creds2.get("account_id")) or "")) == ADMIN_DEMO)
check("live account_id still selected",
      norm(str((creds2.get("demo_account_id") if False
                else creds2.get("account_id")) or "")) == VIP_ACC)

print("== constructor normalization ==")
check("desired 'None' -> ''",
      make_engine(VIP, "None").desired_account_id == "")
check("desired ' null ' -> ''",
      make_engine(VIP, " null ").desired_account_id == "")
check("desired None -> ''",
      make_engine(VIP, None).desired_account_id == "")
check("desired valid id kept",
      make_engine(VIP, VIP_ACC).desired_account_id == VIP_ACC)

print("== guard: desired set ==")
e = make_engine(VIP, VIP_ACC, active=ADMIN_DEMO)
e.switch_account = lambda acc: False
ok, why = e._v21_9_account_guard()
check("desired != active + switch fails -> blocked", not ok, why)
check("block reason has guard tag", "[V21.9 ACCOUNT GUARD]" in why, why)
check("block reason names desired and active",
      VIP_ACC in why and ADMIN_DEMO in why, why)

e = make_engine(VIP, VIP_ACC, active=ADMIN_DEMO)
calls = []


def switch_ok(acc):
    calls.append(acc)
    e.active_account_id = acc
    return True


e.switch_account = switch_ok
ok, why = e._v21_9_account_guard()
check("desired != active + switch succeeds -> allowed", ok, why)
check("exactly one switch attempt, to desired",
      calls == [VIP_ACC], str(calls))

e = make_engine(VIP, VIP_ACC, active=VIP_ACC)
e.switch_account = lambda acc: (_ for _ in ()).throw(
    AssertionError("switch must not be called"))
ok, why = e._v21_9_account_guard()
check("desired == active -> allowed, no switch", ok, why)

e = make_engine(VIP, VIP_ACC, active=None)


def ensure_sets_active():
    e.active_account_id = VIP_ACC
    return True


e.ensure_session = ensure_sets_active
e.switch_account = lambda acc: False
ok, why = e._v21_9_account_guard()
check("active unknown, session proves desired -> allowed", ok, why)

e = make_engine(VIP, VIP_ACC, active=None)
e.ensure_session = lambda: False
e.switch_account = lambda acc: False
ok, why = e._v21_9_account_guard()
check("active unknown + switch fails -> blocked", not ok, why)
check("unknown-active block names desired", VIP_ACC in why, why)

print("== guard: desired empty ==")
# Dec 21 replay: VIP demo-sandbox engine on Sinath's demo account.
e = make_engine(VIP, "None", active=ADMIN_DEMO)
e.switch_account = lambda acc: False
ok, why = e._v21_9_account_guard()
check("VIP + no desired + admin demo active -> blocked", not ok, why)
check("empty-desired block has guard tag",
      "[V21.9 ACCOUNT GUARD]" in why, why)
e = make_engine(ADMIN, "", active=ADMIN_DEMO)
ok, why = e._v21_9_account_guard()
check("super admin + no desired -> allowed", ok, why)
e = make_engine(None, "", active=ADMIN_DEMO)
ok, why = e._v21_9_account_guard()
check("unknown chat id + no desired -> blocked", not ok, why)

print("== order entry points blocked end-to-end (no network) ==")
e = make_engine(VIP, VIP_ACC, active=ADMIN_DEMO)
e.switch_account = lambda acc: False
res = e.place_position(epic="GOLD", direction="BUY", size=0.25)
check("place_position blocked on wrong account",
      res.get("success") is False
      and "[V21.9 ACCOUNT GUARD]" in str(res.get("error")), str(res))
res = e.execute_smart_tradfi_order(epic="GOLD", direction="BUY",
                                   size=0.25)
check("execute_smart_tradfi_order blocked on wrong account",
      res.get("success") is False
      and "[V21.9 ACCOUNT GUARD]" in str(res.get("error")), str(res))
e = make_engine(VIP, "None", active=ADMIN_DEMO)
res = e.place_position(epic="GOLD", direction="BUY", size=0.25)
check("place_position blocked for VIP sandbox replay",
      res.get("success") is False
      and "[V21.9 ACCOUNT GUARD]" in str(res.get("error")), str(res))

print("== source wiring ==")
mod = src(MOD)
check("marker comment present",
      "# V21.9: account identity guard" in mod)
check("factory precedence fixed",
      'str((creds.get("demo_account_id") if is_demo '
      'else creds.get("account_id")) or "")' in mod)
check("old buggy factory expression gone",
      'str(creds.get("demo_account_id") if is_demo '
      'else creds.get("account_id") or "")' not in mod)
check("constructor uses normalize",
      "self.desired_account_id: str = "
      "_v21_9_normalize_account_id(desired_account_id)" in mod)

auth = func_segment(mod, "authenticate")
check("authenticate has guard fail-closed return",
      "[V21.9 ACCOUNT GUARD]" in auth and "return False, msg" in auth)
check("authenticate guard runs before success claim",
      0 < auth.find("[V21.9 ACCOUNT GUARD]")
      < auth.find("Session established successfully [{env_mode}]"))
check("authenticate guard runs before DB account-id update",
      0 < auth.find("[V21.9 ACCOUNT GUARD]")
      < auth.find("db.update_user_capital_account_id"))
check("fallback sessions also guarded (.env recovery + live detect)",
      auth.count("[V21.9 ACCOUNT GUARD]") >= 4,
      str(auth.count("[V21.9 ACCOUNT GUARD]")))

pp = func_segment(mod, "place_position")
check("place_position enforces guard",
      "_v21_9_account_guard()" in pp)
check("place_position guard before mutex and core",
      0 < pp.find("_v21_9_account_guard()") < pp.find("_get_asset_lock")
      and pp.find("_v21_9_account_guard()")
      < pp.find("_place_position_core"))

eso = func_segment(mod, "execute_smart_tradfi_order")
check("execute_smart enforces guard",
      "_v21_9_account_guard()" in eso)
check("execute_smart guard after guest check",
      0 < eso.find("is_guest") < eso.find("_v21_9_account_guard()"))
check("execute_smart guard before balance/governor reads",
      eso.find("_v21_9_account_guard()")
      < eso.find("get_account_balance")
      and eso.find("_v21_9_account_guard()")
      < eso.find("CapitalDailyAGIGovernor"))

print("== close/stop management NOT guarded ==")
for fname in ("close_position", "partial_close_position",
              "update_position_stops", "close_all_capital_positions"):
    seg = func_segment(mod, fname)
    check("%s not guarded" % fname,
          bool(seg) and "_v21_9_account_guard" not in seg)

print("\nV21.9 synthetic: %d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
