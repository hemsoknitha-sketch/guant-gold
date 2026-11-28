"""
VIP Gold 24/5 Institutional Execution Shield (v2)
ការពារ Spread ធំ 24/5, Daily Rollover, Weekend Gap, ព័ត៌មានក្រហមពិភពលោក និង Black Swan
"""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple


@dataclass
class ShieldVerdict:
    approved: bool
    reason: str
    order_mode: str = "BLOCKED"
    risk_multiplier: float = 0.0
    live_spread_usd: float = 0.0
    spread_to_atr_ratio: float = 0.0


class VIPGoldExecutionShield:
    def __init__(self):
        self.max_abs_spread_london_ny = float(os.getenv("GOLD_MAX_SPREAD_LONDON_NY", "0.65"))
        self.max_abs_spread_asia = float(os.getenv("GOLD_MAX_SPREAD_ASIA", "0.85"))
        self.max_spread_atr_ratio = float(os.getenv("GOLD_MAX_SPREAD_ATR_RATIO", "0.14"))
        self.min_calibrated_win_prob = float(os.getenv("GOLD_MIN_CALIBRATED_PROB", "0.68"))
        self.min_rr_ratio = float(os.getenv("GOLD_MIN_RR", "1.45"))
        self._news_cache: Tuple[float, bool, str] = (0.0, False, "")
        self._swan_cache: Tuple[float, bool, str] = (0.0, False, "")

    def _is_rollover_or_weekend_gap(self, now_utc: datetime) -> Optional[str]:
        wd = now_utc.weekday()  # Mon=0 ... Sun=6
        hm = now_utc.hour * 60 + now_utc.minute
        if wd == 5 or (wd == 6 and hm < 22 * 60):
            return "MARKET_CLOSED_WEEKEND"
        if wd == 6 and 22 * 60 <= hm < 23 * 30:
            return "WEEKEND_OPEN_WIDE_SPREAD_LOCKOUT"
        if wd == 4 and hm >= 20 * 0:
            if hm >= 20 * 60:
                return "FRIDAY_CLOSE_GAP_PROTECTION"
        # Capital.com Gold Daily Rollover: 20:55 - 22:15 UTC (03:55 - 05:15 ព្រឹក ភ្នំពេញ)
        if (20 * 60 + 55) <= hm <= (22 * 60 + 15):
            return "DAILY_ROLLOVER_SPREAD_LOCKOUT"
        return None

    def _current_session_max_spread(self, now_utc: datetime) -> float:
        return self.max_abs_spread_london_ny if 7 <= now_utc.hour < 20 else self.max_abs_spread_asia

    def _check_economic_news_cached(self) -> Tuple[bool, str]:
        now = time.time()
        if now - self._news_cache[0] < 60.0:
            return self._news_cache[1], self._news_cache[2]
        active, label = False, ""
        try:
            import economic_calendar_guard as ecg
            for fn_name in ("is_high_impact_news_active", "check_gold_news_lockout", "is_news_blackout"):
                fn = getattr(ecg, fn_name, None)
                if callable(fn):
                    res = fn()
                    if isinstance(res, tuple):
                        active, label = bool(res[0]), str(res[1] if len(res) > 1 else "RED_NEWS")
                    elif isinstance(res, dict):
                        active = bool(res.get("blocked") or res.get("active") or res.get("lockout"))
                        label = str(res.get("event") or res.get("reason") or "RED_NEWS")
                    else:
                        active, label = bool(res), "HIGH_IMPACT_NEWS"
                    break
        except Exception:
            pass
        self._news_cache = (now, active, label)
        return active, label

    def _check_black_swan_cached(self) -> Tuple[bool, str]:
        now = time.time()
        if now - self._swan_cache[0] < 30.0:
            return self._swan_cache[1], self._swan_cache[2]
        active, label = False, ""
        try:
            import black_swan_gold_guard as bsg
            for fn_name in ("is_black_swan_active", "check_black_swan_alert", "evaluate_black_swan"):
                fn = getattr(bsg, fn_name, None)
                if callable(fn):
                    res = fn()
                    if isinstance(res, tuple):
                        active, label = bool(res[0]), str(res[1] if len(res) > 1 else "BLACK_SWAN")
                    elif isinstance(res, dict):
                        active = bool(res.get("blocked") or res.get("alert") or res.get("black_swan"))
                        label = str(res.get("reason") or "BLACK_SWAN")
                    else:
                        active, label = bool(res), "BLACK_SWAN"
                    break
        except Exception:
            pass
        self._swan_cache = (now, active, label)
        return active, label

    def evaluate_signal_gate(
        self,
        bid: float,
        offer: float,
        atr_m15: float,
        win_prob_pct: float,
        rr_ratio: float,
        now_utc: Optional[datetime] = None,
    ) -> ShieldVerdict:
        now_utc = now_utc or datetime.now(timezone.utc)
        spread = round(max(0.0, offer - bid), 4)
        ratio = round(spread / atr_m15, 4) if atr_m15 > 0 else 0.0
        prob = win_prob_pct / 100.0 if win_prob_pct > 1.0 else win_prob_pct

        rollover = self._is_rollover_or_weekend_gap(now_utc)
        if rollover:
            return ShieldVerdict(False, rollover, "BLOCKED", 0.0, spread, ratio)

        swan_active, swan_label = self._check_black_swan_cached()
        if swan_active:
            return ShieldVerdict(False, f"BLACK_SWAN:{swan_label}", "BLOCKED", 0.0, spread, ratio)

        news_active, news_label = self._check_economic_news_cached()
        if news_active:
            return ShieldVerdict(False, f"RED_NEWS_LOCKOUT:{news_label}", "BLOCKED", 0.0, spread, ratio)

        max_spread = self._current_session_max_spread(now_utc)
        if spread > max_spread:
            return ShieldVerdict(False, f"SPREAD_TOO_WIDE(${spread:.2f}>${max_spread:.2f})", "BLOCKED", 0.0, spread, ratio)

        if atr_m15 > 0 and ratio > self.max_spread_atr_ratio:
            return ShieldVerdict(False, f"SPREAD_TO_ATR_HIGH({ratio:.1%}>{self.max_spread_atr_ratio:.0%})", "LIMIT_ONLY", 0.0, spread, ratio)

        if prob < self.min_calibrated_win_prob:
            return ShieldVerdict(False, f"LOW_PROB({prob:.1%}<{self.min_calibrated_win_prob:.0%})", "BLOCKED", 0.0, spread, ratio)

        if rr_ratio > 0 and rr_ratio < self.min_rr_ratio:
            return ShieldVerdict(False, f"LOW_RR({rr_ratio:.2f}<{self.min_rr_ratio:.2f})", "BLOCKED", 0.0, spread, ratio)

        risk_mult = 1.0 if prob >= 0.78 else 0.75
        return ShieldVerdict(True, "VIP_SHIELD_APPROVED", "MARKET", risk_mult, spread, ratio)

    def evaluate_order_gate(
        self,
        bid: float,
        offer: float,
        is_manual: bool = False,
        now_utc: Optional[datetime] = None,
    ) -> ShieldVerdict:
        """Last-millisecond gate right before Capital.com order placement."""
        now_utc = now_utc or datetime.now(timezone.utc)
        spread = round(max(0.0, offer - bid), 4)

        rollover = self._is_rollover_or_weekend_gap(now_utc)
        if rollover:
            return ShieldVerdict(False, rollover, "BLOCKED", 0.0, spread, 0.0)

        swan_active, swan_label = self._check_black_swan_cached()
        if swan_active:
            return ShieldVerdict(False, f"BLACK_SWAN:{swan_label}", "BLOCKED", 0.0, spread, 0.0)

        # Manual 1-tap VIP orders get slightly higher spread tolerance (+$0.35), still protected from extreme spread spikes
        max_spread = self._current_session_max_spread(now_utc) + (0.35 if is_manual else 0.0)
        if spread > max_spread:
            return ShieldVerdict(False, f"LIVE_SPREAD_WIDE(${spread:.2f}>${max_spread:.2f})", "BLOCKED", 0.0, spread, 0.0)

        if not is_manual:
            news_active, news_label = self._check_economic_news_cached()
            if news_active:
                return ShieldVerdict(False, f"RED_NEWS_LOCKOUT:{news_label}", "BLOCKED", 0.0, spread, 0.0)

        return ShieldVerdict(True, "ORDER_GATE_APPROVED", "MARKET", 1.0, spread, 0.0)


_GLOBAL_VIP_SHIELD = VIPGoldExecutionShield()

def get_vip_gold_shield() -> VIPGoldExecutionShield:
    return _GLOBAL_VIP_SHIELD