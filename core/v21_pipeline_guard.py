import time
from typing import Dict, Optional

PULLBACK_SETUPS = {
    "LIMIT_GOLDEN_POCKET_BUY",
    "LIMIT_GOLDEN_POCKET_SELL",
    "POS2_M15_FVG_RETEST",
}

SURGE_SETUPS = {
    "CATALYST_SURGE",
    "NEWS_SURGE_PRIORITY",
    "V17_TRUE_BREAKOUT",
}

class V21PipelineGuard:
    def __init__(self) -> None:
        self._closed_tombstones: Dict[str, float] = {}
        self._limit_cooldowns: Dict[str, float] = {}
        self._log_throttles: Dict[str, float] = {}
        self._user_live_mode: Dict[str, bool] = {}

    def is_deal_already_closed(self, deal_id: str, now: Optional[float] = None) -> bool:
        ts = now if now is not None else time.time()
        expired = [k for k, v in self._closed_tombstones.items() if ts - v > 86400]
        for k in expired:
            self._closed_tombstones.pop(k, None)
        return deal_id in self._closed_tombstones

    def mark_deal_closed(self, deal_id: str, now: Optional[float] = None) -> None:
        self._closed_tombstones[deal_id] = now if now is not None else time.time()

    def should_log(self, key: str, cooldown_sec: float = 60.0) -> bool:
        now = time.time()
        last = self._log_throttles.get(key, 0.0)
        if now - last >= cooldown_sec:
            self._log_throttles[key] = now
            return True
        return False
