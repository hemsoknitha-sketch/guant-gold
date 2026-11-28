"""
VIP Gold 24/5 Precision Clarity & Catalyst Strike Shield (v3)
គោលការណ៍ស្នូលសម្រាប់ VIP Users:
  1. បិទដាច់ខាត 100% ពេលទីផ្សារមាសពិភពលោកបិទ (Daily Break & Weekend) — គ្មានសកម្មភាពរំខាន។
  2. មិនបារម្ភ ឬ Block ដោយសារតម្លៃ Gold Spread ឡើយ (អនុញ្ញាត Spread ធម្មតា ឬ Spread រីកពេលព័ត៌មាន/ប្តូរម៉ោងទីផ្សារ ឱ្យតែ Quote ត្រឹមត្រូវ)។
  3. លុបបំបាត់ភាពមិនច្បាស់លាស់ (Uncertainty / Whipsaw) និងកើបចំណេញទាន់ពេលនៅពេល៖
     - ផ្លាស់ប្តូរម៉ោងទីផ្សារ (Asia / Frankfurt / London / NY / London Fix)
     - មានព័ត៌មានសំខាន់ៗសម្រាប់មាស (CPI, PCE, NFP, FOMC, GDP, PMI)
     - មានហេតុការណ៍បន្ទាន់ពិភពលោក (Geopolitical Shock / Central Bank / Financial Crisis)
"""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple

from gold_market_clock import get_gold_market_state


@dataclass
class ShieldVerdict:
    approved: bool
    reason: str
    order_mode: str = "BLOCKED"          # MARKET | CATALYST_STRIKE | SESSION_CONFIRMED | BLOCKED
    risk_multiplier: float = 0.0         # 0.0 - 1.0
    live_spread_usd: float = 0.0
    spread_to_atr_ratio: float = 0.0
    sl_volatility_mult: float = 1.0      # ពង្រីក SL ការពារ Noise ពេលព័ត៌មាន/ហេតុការណ៍បន្ទាន់


class VIPGoldExecutionShield:
    def __init__(self):
        # កម្រិតភាពច្បាស់លាស់ (Clarity Thresholds) — មិន Block ដោយសារ Spread ឡើយ
        self.base_min_clarity_prob = float(os.getenv("GOLD_MIN_CLARITY_PROB", "0.66"))
        self.transition_min_clarity_prob = float(os.getenv("GOLD_TRANSITION_CLARITY_PROB", "0.75"))
        self.catalyst_strike_clarity_prob = float(os.getenv("GOLD_CATALYST_STRIKE_PROB", "0.78"))
        self.min_rr_ratio = float(os.getenv("GOLD_MIN_RR", "1.40"))
        self._news_cache: Tuple[float, bool, str, str] = (0.0, False, "", "NONE")
        self._emergency_cache: Tuple[float, bool, str] = (0.0, False, "")

    def _inspect_news_catalyst(self) -> Tuple[bool, str, str]:
        """
        ពិនិត្យស្ថានភាពព័ត៌មានមាសសំខាន់ៗ:
        Returns (is_active, event_name, phase) where phase in:
          - 'PRE_RELEASE_UNCERTAINTY': មុនតួលេខចេញ / កំពុងវាយ Whipsaw មិនទាន់ច្បាស់ទិស -> រង់ចាំភាពច្បាស់
          - 'POST_RELEASE_IMPULSE': ក្រោយតួលេខចេញ មានទិសដៅ -> អនុញ្ញាត CATALYST_STRIKE ភ្លាមបើ Clarity ខ្ពស់
          - 'NONE': ធម្មតា
        """
        now = time.time()
        if now - self._news_cache[0] < 30.0:
            return self._news_cache[1], self._news_cache[2], self._news_cache[3]

        active, label, phase = False, "", "NONE"
        try:
            import economic_calendar_guard as ecg
            for fn_name in ("get_gold_news_status", "check_gold_news_lockout", "is_high_impact_news_active", "is_news_blackout"):
                fn = getattr(ecg, fn_name, None)
                if not callable(fn):
                    continue
                res = fn()
                if isinstance(res, dict):
                    active = bool(res.get("blocked") or res.get("active") or res.get("lockout") or res.get("high_impact"))
                    label = str(res.get("event") or res.get("title") or res.get("reason") or "HIGH_IMPACT_GOLD_NEWS")
                    mins_to = res.get("minutes_to_event")
                    if active:
                        # បើនៅសល់ <= 10 នាទីមុនព័ត៌មានចេញ ឬទើបចេញមិនទាន់ដល់ 2 នាទី -> រង់ចាំភាពច្បាស់លាស់
                        if mins_to is not None and -2 <= float(mins_to) <= 10:
                            phase = "PRE_RELEASE_UNCERTAINTY"
                        else:
                            phase = "POST_RELEASE_IMPULSE"
                elif isinstance(res, tuple):
                    active = bool(res[0])
                    label = str(res[1] if len(res) > 1 else "HIGH_IMPACT_GOLD_NEWS")
                    phase = "PRE_RELEASE_UNCERTAINTY" if active else "NONE"
                else:
                    active = bool(res)
                    label = "HIGH_IMPACT_GOLD_NEWS"
                    phase = "PRE_RELEASE_UNCERTAINTY" if active else "NONE"
                break
        except Exception:
            pass

        self._news_cache = (now, active, label, phase)
        return active, label, phase

    def _inspect_global_emergency(self) -> Tuple[bool, str]:
        """
        តាមដានហេតុការណ៍បន្ទាន់របស់ពិភពលោកដែលមានឥទ្ធិពលខ្លាំងដល់ទីផ្សារមាស
        (សង្គ្រាម, វិបត្តិធនាគារ, សេចក្តីប្រកាសធនាគារកណ្តាល, Black Swan)។
        """
        now = time.time()
        if now - self._emergency_cache[0] < 20.0:
            return self._emergency_cache[1], self._emergency_cache[2]

        active, label = False, ""
        # 1. Black Swan Gold Guard
        try:
            import black_swan_gold_guard as bsg
            for fn_name in ("is_black_swan_active", "check_black_swan_alert", "evaluate_black_swan"):
                fn = getattr(bsg, fn_name, None)
                if callable(fn):
                    res = fn()
                    if isinstance(res, dict) and (res.get("alert") or res.get("blocked") or res.get("black_swan")):
                        active = True
                        label = str(res.get("reason") or res.get("event") or "GLOBAL_EMERGENCY_SHOCK")
                    elif isinstance(res, tuple) and bool(res[0]):
                        active = True
                        label = str(res[1] if len(res) > 1 else "GLOBAL_EMERGENCY_SHOCK")
                    elif isinstance(res, bool) and res:
                        active = True
                        label = "GLOBAL_EMERGENCY_SHOCK"
                    break
        except Exception:
            pass

        # 2. Macro Catalyst / Geopolitical Intelligence Wire
        if not active:
            try:
                import macro_catalyst_engine as mce
                for fn_name in ("get_active_gold_catalyst", "check_emergency_catalyst"):
                    fn = getattr(mce, fn_name, None)
                    if callable(fn):
                        res = fn()
                        if isinstance(res, dict) and res.get("high_impact"):
                            active = True
                            label = str(res.get("headline") or res.get("catalyst") or "MACRO_CATALYST_SHOCK")
                        break
            except Exception:
                pass

        self._emergency_cache = (now, active, label)
        return active, label

    def evaluate_signal_gate(
        self,
        bid: float,
        offer: float,
        atr_m15: float,
        win_prob_pct: float,
        rr_ratio: float,
        now_utc: Optional[datetime] = None,
        news_override: Optional[Tuple[bool, str, str]] = None,
        emergency_override: Optional[Tuple[bool, str]] = None,
    ) -> ShieldVerdict:
        now_utc = now_utc or datetime.now(timezone.utc)
        spread = round(max(0.0, offer - bid), 4)
        ratio = round(spread / atr_m15, 4) if atr_m15 > 0 else 0.0
        prob = win_prob_pct / 100.0 if win_prob_pct > 1.0 else win_prob_pct

        # 1. HARD 24/5 MARKET CLOCK GATE — បិទដាច់ខាត 100% ពេលទីផ្សារបិទ
        mkt = get_gold_market_state(now_utc)
        if not mkt.is_open:
            return ShieldVerdict(False, f"MARKET_CLOSED:{mkt.status_code}", "BLOCKED", 0.0, spread, ratio, 1.0)

        # 2. QUOTE SANITY ONLY (មិន Block ដោយសារ Spread ធំឡើយ — ការពារតែ Quote ខូច)
        if bid <= 0 or offer <= 0 or offer < bid:
            return ShieldVerdict(False, "INVALID_BROKER_QUOTE", "BLOCKED", 0.0, spread, ratio, 1.0)

        # 3. ពិនិត្យ R:R អប្បបរមា
        if rr_ratio > 0 and rr_ratio < self.min_rr_ratio:
            return ShieldVerdict(False, f"UNCERTAIN_RR({rr_ratio:.2f}<{self.min_rr_ratio:.2f})", "BLOCKED", 0.0, spread, ratio, 1.0)

        # 4. GLOBAL EMERGENCY / GEOPOLITICAL SHOCK HANDLER
        #    -> មិនលេងស្មានពេលមិនច្បាស់ ប៉ុន្តែបើទិសដៅច្បាស់ខ្លាំង (>= 78%) -> STRIKE កើបចំណេញភ្លាមៗ ទោះ Spread ធំក៏ដោយ!
        emerg_active, emerg_label = emergency_override if emergency_override is not None else self._inspect_global_emergency()
        if emerg_active:
            if prob >= self.catalyst_strike_clarity_prob:
                return ShieldVerdict(
                    approved=True,
                    reason=f"EMERGENCY_TREND_STRIKE:{emerg_label}(Clarity={prob:.0%},Spread=${spread:.2f})",
                    order_mode="CATALYST_STRIKE",
                    risk_multiplier=0.85,
                    live_spread_usd=spread,
                    spread_to_atr_ratio=ratio,
                    sl_volatility_mult=1.35,
                )
            return ShieldVerdict(
                approved=False,
                reason=f"EMERGENCY_UNCERTAINTY_WAIT_CLARITY:{emerg_label}({prob:.0%}<{self.catalyst_strike_clarity_prob:.0%})",
                order_mode="BLOCKED",
                risk_multiplier=0.0,
                live_spread_usd=spread,
                spread_to_atr_ratio=ratio,
                sl_volatility_mult=1.0,
            )

        # 5. HIGH-IMPACT GOLD NEWS HANDLER (CPI / NFP / FOMC / PCE / GDP)
        news_active, news_label, news_phase = news_override if news_override is not None else self._inspect_news_catalyst()
        if news_active:
            if news_phase == "PRE_RELEASE_UNCERTAINTY":
                # មុនតួលេខចេញ ឬកំពុងវាយ Whipsaw: រង់ចាំភាពច្បាស់លាស់ លុះត្រាតែ Conviction ខ្ពស់ខ្លាំង (>= 84%)
                if prob >= 0.84:
                    return ShieldVerdict(
                        approved=True,
                        reason=f"HIGH_CONVICTION_NEWS_STRIKE:{news_label}(Clarity={prob:.0%},Spread=${spread:.2f})",
                        order_mode="CATALYST_STRIKE",
                        risk_multiplier=0.80,
                        live_spread_usd=spread,
                        spread_to_atr_ratio=ratio,
                        sl_volatility_mult=1.30,
                    )
                return ShieldVerdict(
                    approved=False,
                    reason=f"NEWS_PRE_RELEASE_UNCERTAINTY_WAIT:{news_label}({prob:.0%}<84%)",
                    order_mode="BLOCKED",
                    risk_multiplier=0.0,
                    live_spread_usd=spread,
                    spread_to_atr_ratio=ratio,
                    sl_volatility_mult=1.0,
                )
            else:
                # ក្រោយតួលេខចេញ (POST_RELEASE_IMPULSE): កើបចំណេញទាន់ពេលភ្លាមពេលទិសដៅច្បាស់ (>= 78%) ដោយមិនខ្វល់ Spread
                if prob >= self.catalyst_strike_clarity_prob:
                    return ShieldVerdict(
                        approved=True,
                        reason=f"POST_NEWS_PROFIT_STRIKE:{news_label}(Clarity={prob:.0%},Spread=${spread:.2f})",
                        order_mode="CATALYST_STRIKE",
                        risk_multiplier=1.0,
                        live_spread_usd=spread,
                        spread_to_atr_ratio=ratio,
                        sl_volatility_mult=1.25,
                    )
                return ShieldVerdict(
                    approved=False,
                    reason=f"POST_NEWS_WHIPSAW_WAIT_CLARITY:{news_label}({prob:.0%}<{self.catalyst_strike_clarity_prob:.0%})",
                    order_mode="BLOCKED",
                    risk_multiplier=0.0,
                    live_spread_usd=spread,
                    spread_to_atr_ratio=ratio,
                    sl_volatility_mult=1.0,
                )

        # 6. SESSION TRANSITION / HANDOVER PRECISION GATE (Asia / London / NY Open / London Fix)
        #    -> ទាមទារភាពច្បាស់លាស់ខ្ពស់ជាងធម្មតា (>= 75%) ដើម្បីកាត់ចោល Liquidity Sweep ហើយចាប់ Trend ពិតទាន់ពេល
        if mkt.is_session_transition:
            if prob < self.transition_min_clarity_prob:
                return ShieldVerdict(
                    approved=False,
                    reason=f"SESSION_TRANSITION_UNCERTAINTY:{mkt.transition_label}({prob:.0%}<{self.transition_min_clarity_prob:.0%})",
                    order_mode="BLOCKED",
                    risk_multiplier=0.0,
                    live_spread_usd=spread,
                    spread_to_atr_ratio=ratio,
                    sl_volatility_mult=1.0,
                )
            return ShieldVerdict(
                approved=True,
                reason=f"SESSION_HANDOVER_CONFIRMED:{mkt.transition_label}(Clarity={prob:.0%},Spread=${spread:.2f})",
                order_mode="SESSION_CONFIRMED",
                risk_multiplier=1.0,
                live_spread_usd=spread,
                spread_to_atr_ratio=ratio,
                sl_volatility_mult=1.15,
            )

        # 7. STANDARD ACTIVE 24/5 SESSION (មិនខ្វល់ Spread — ផ្តោតតែលើភាពច្បាស់លាស់)
        if prob < self.base_min_clarity_prob:
            return ShieldVerdict(
                approved=False,
                reason=f"LOW_SIGNAL_CLARITY({prob:.0%}<{self.base_min_clarity_prob:.0%})",
                order_mode="BLOCKED",
                risk_multiplier=0.0,
                live_spread_usd=spread,
                spread_to_atr_ratio=ratio,
                sl_volatility_mult=1.0,
            )

        risk_mult = 1.0 if prob >= 0.76 else 0.85
        return ShieldVerdict(
            approved=True,
            reason=f"CLEAR_GOLD_TREND_APPROVED:{mkt.session_name}(Clarity={prob:.0%},Spread=${spread:.2f})",
            order_mode="MARKET",
            risk_multiplier=risk_mult,
            live_spread_usd=spread,
            spread_to_atr_ratio=ratio,
            sl_volatility_mult=1.0,
        )

    def evaluate_order_gate(
        self,
        bid: float,
        offer: float,
        is_manual: bool = False,
        now_utc: Optional[datetime] = None,
    ) -> ShieldVerdict:
        """
        Pre-execution gate វិនាទីចុងក្រោយមុនបាញ់ Order ទៅ Capital.com:
        - បិទដាច់ខាត 100% ពេលទីផ្សារមាសពិភពលោកបិទ (24/5 Hard Gate)
        - មិន Block ដោយសារ Spread ឡើយ (VIP Users មិនបារម្ភ Spread)
        """
        now_utc = now_utc or datetime.now(timezone.utc)
        spread = round(max(0.0, offer - bid), 4)

        mkt = get_gold_market_state(now_utc)
        if not mkt.is_open:
            return ShieldVerdict(False, f"MARKET_CLOSED:{mkt.status_code}", "BLOCKED", 0.0, spread, 0.0, 1.0)

        if bid <= 0 or offer <= 0 or offer < bid:
            return ShieldVerdict(False, "INVALID_BROKER_QUOTE", "BLOCKED", 0.0, spread, 0.0, 1.0)

        return ShieldVerdict(True, f"ORDER_APPROVED:{mkt.session_name}(Spread=${spread:.2f})", "MARKET", 1.0, spread, 0.0, 1.0)


_GLOBAL_VIP_SHIELD = VIPGoldExecutionShield()


def get_vip_gold_shield() -> VIPGoldExecutionShield:
    return _GLOBAL_VIP_SHIELD