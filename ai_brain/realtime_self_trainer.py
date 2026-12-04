"""
Immediate Self-Training & Adaptive Apex Memory Engine (V9)
Learns instantaneously (sub-millisecond) from every closed position and peak-pullback event:
1. Mistake Zone Lockout: If a BUY or SELL closes at a loss or slips back from profit to BE,
   locks out repeating the same direction in that price zone (±$2.50) for 15 minutes unless 88%+ breakout.
2. Adaptive Apex Sensitivity: If recent trades hit +1.80 pts peak but fell back to BE without harvesting,
   automatically tightens the Apex TP trigger threshold so the next trade harvests right at the top/bottom.
3. Setup Win-Rate Weighting: Tracks live rolling win-rate per setup/direction and dynamically adjusts
   confidence (+/- 8%) to suppress underperforming setups and boost winning ones.
"""
import time
import sqlite3
from collections import deque
from typing import Any, Dict, Tuple


class RealtimeSelfTrainer:
    def __init__(self, db_path: str = "data/bot_database.db"):
        self.db_path = db_path
        self.recent_outcomes = deque(maxlen=40)
        self.mistake_zones = deque(maxlen=25)  # (ts, direction, entry_price, exit_price, pnl_pts, reason)
        self.setup_stats: Dict[str, Dict[str, float]] = {}
        # V15 (adopted from V13, never deployed): APEX floor 3.50 pts (was 1.65).
        # The old trainer LEARNED the wrong lesson: after a missed peak it
        # tightened APEX to 1.30 pts, which is why every win was harvested at
        # ~$0.55 while losses ran to a $17 SL. Floor 3.00, cap 3.80.
        self.adaptive_apex_min_pts: float = 3.50
        self.adaptive_retention_ratio: float = 0.78

    def record_trade_outcome(
        self,
        deal_id: str,
        direction: str,
        entry_price: float,
        exit_price: float,
        peak_pts: float = 0.0,
        setup: str = "GENERAL",
        close_reason: str = "CLOSE",
    ) -> Dict[str, Any]:
        now = time.time()
        dir_u = str(direction or "").upper()
        ep = float(entry_price or 0.0)
        xp = float(exit_price or 0.0)
        pk = float(peak_pts or 0.0)
        pnl_pts = ((xp - ep) if dir_u == "BUY" else (ep - xp)) if (ep > 0 and xp > 0) else 0.0

        st = self.setup_stats.setdefault(setup, {"wins": 0.0, "losses": 0.0, "pnl_pts": 0.0})
        st["pnl_pts"] += pnl_pts

        lesson = "PROFIT_HARVESTED"
        if pnl_pts < -0.35:
            st["losses"] += 1.0
            self.mistake_zones.append((now, dir_u, ep, xp, pnl_pts, "LOSS_AVOIDANCE"))
            lesson = f"LEARNED_LOSS_LOCKOUT({dir_u}@${ep:.2f}, {pnl_pts:+.2f}pts)"
        elif pk >= 3.50 and pnl_pts <= 1.50:
            # Had +3.50+ pts profit at top/bottom, but gave it back to BE/small floor -> tighten Apex TP immediately!
            # V15: floor is 3.00 pts (was 1.30) — never re-learn the $0.55 harvest.
            st["losses"] += 0.5
            self.mistake_zones.append((now, dir_u, ep, xp, pnl_pts, "MISSED_APEX_BE_SLIP"))
            self.adaptive_apex_min_pts = max(3.00, round(self.adaptive_apex_min_pts - 0.15, 2))
            self.adaptive_retention_ratio = min(0.86, round(self.adaptive_retention_ratio + 0.03, 2))
            lesson = f"LEARNED_FASTER_APEX_TP(min_pts->{self.adaptive_apex_min_pts:.2f}, ret->{self.adaptive_retention_ratio:.2f})"
        else:
            st["wins"] += 1.0
            # Gradually relax back toward balanced target after clean harvests
            # V15: cap 3.80 (was 1.85), floor stays >= 3.00.
            self.adaptive_apex_min_pts = min(3.80, round(self.adaptive_apex_min_pts + 0.04, 2))
            self.adaptive_retention_ratio = max(0.76, round(self.adaptive_retention_ratio - 0.01, 2))

        self.recent_outcomes.append({
            "ts": now,
            "deal_id": str(deal_id),
            "direction": dir_u,
            "entry": ep,
            "exit": xp,
            "peak_pts": pk,
            "pnl_pts": round(pnl_pts, 3),
            "setup": setup,
            "lesson": lesson,
        })

        try:
            conn = sqlite3.connect(self.db_path, timeout=2.0)
            conn.execute(
                "INSERT INTO capital_signals_audit_ledger "
                "(timestamp, datetime_utc, engine, epic, direction, gate_verdict, rejection_reason, entry_price, outcome_pnl_r, created_at) "
                "VALUES (?, datetime('now'), ?, 'GOLD', ?, ?, ?, ?, ?, datetime('now'))",
                (now, f"SELF_TRAINER:{setup}", dir_u, close_reason, lesson, ep, round(pnl_pts, 3)),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

        return {
            "lesson": lesson,
            "pnl_pts": round(pnl_pts, 2),
            "adaptive_apex_min_pts": self.adaptive_apex_min_pts,
            "adaptive_retention_ratio": self.adaptive_retention_ratio,
        }

    def evaluate_entry_lesson(
        self,
        direction: str,
        curr_p: float,
        confidence: float,
        setup: str = "GENERAL",
    ) -> Tuple[bool, float, str]:
        now = time.time()
        dir_u = str(direction or "").upper()
        px = float(curr_p or 0.0)
        adj_conf = float(confidence or 0.0)

        # 1. Check recent mistake zones (15-min memory window)
        for m_ts, m_dir, m_ep, m_xp, m_pnl, m_tag in reversed(self.mistake_zones):
            age = now - m_ts
            if age > 900.0:
                continue
            if m_dir == dir_u and (abs(px - m_ep) <= 2.50 or abs(px - m_xp) <= 2.20):
                if adj_conf < 88.0:
                    return (
                        False,
                        adj_conf,
                        f"SELF_TRAINER_MISTAKE_LOCKOUT: Blocked repeat {dir_u} @ ${px:.2f} near prior {m_tag} (${m_ep:.2f}, {int(age)}s ago)",
                    )

        # 2. Apply rolling setup performance adjustment
        st = self.setup_stats.get(setup)
        if st:
            tot = st["wins"] + st["losses"]
            if tot >= 3.0:
                wr = st["wins"] / tot
                if wr < 0.35:
                    adj_conf = max(40.0, adj_conf - 6.0)
                elif wr >= 0.70:
                    adj_conf = min(95.0, adj_conf + 4.0)

        return True, round(adj_conf, 1), "SELF_TRAINER_APPROVED"


_GLOBAL_SELF_TRAINER = RealtimeSelfTrainer()


def get_realtime_self_trainer() -> RealtimeSelfTrainer:
    return _GLOBAL_SELF_TRAINER
