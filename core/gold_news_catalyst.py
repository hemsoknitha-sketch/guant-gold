import time, urllib.request, json, logging

logger = logging.getLogger("QUANT_GOLD_NEWS")

class GoldNewsCatalystEngine:
    def __init__(self):
        self._cache_ts = 0.0
        self._state = {
            "macro_bias": "NEUTRAL",
            "macro_score": 0.0,
            "dxy_chg": 0.0,
            "tnx_chg": 0.0,
            "silver_chg": 0.0,
            "news_mode": "NORMAL",
            "headline": "Real-Time Cross-Asset Macro Engine Active",
        }

    def _fetch_yahoo_pct(self, symbol: str) -> float:
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=15m&range=1d"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            closes = [c for c in data["chart"]["result"][0]["indicators"]["quote"][0]["close"] if c is not None]
            if len(closes) >= 4:
                return ((closes[-1] - closes[-4]) / closes[-4]) * 100.0
        except Exception:
            pass
        return 0.0

    def get_catalyst_state(self) -> dict:
        now = time.time()
        if (now - self._cache_ts) < 60.0:
            return self._state
        self._cache_ts = now
        dxy_pct = self._fetch_yahoo_pct("DX-Y.NYB")
        tnx_pct = self._fetch_yahoo_pct("%5ETNX")
        sil_pct = self._fetch_yahoo_pct("SI%3DF")

        # Institutional Cross-Asset Formula:
        # DXY & 10Y Yield falling + Silver rising = Bullish Gold (+)
        # DXY & 10Y Yield rising + Silver falling = Bearish Gold (-)
        macro_score = (-dxy_pct * 45.0) + (-tnx_pct * 10.0) + (sil_pct * 18.0)
        macro_score = round(max(-35.0, min(35.0, macro_score)), 2)

        if macro_score >= 12.0:
            bias = "STRONG_BUY"
        elif macro_score >= 5.0:
            bias = "BUY"
        elif macro_score <= -12.0:
            bias = "STRONG_SELL"
        elif macro_score <= -5.0:
            bias = "SELL"
        else:
            bias = "NEUTRAL"

        news_mode = "CATALYST_SURGE" if abs(macro_score) >= 16.0 else "NORMAL"
        summary = f"DXY {dxy_pct:+.2f}% | 10Y {tnx_pct:+.2f}% | Silver {sil_pct:+.2f}%"

        self._state = {
            "macro_bias": bias,
            "macro_score": macro_score,
            "dxy_chg": round(dxy_pct, 3),
            "tnx_chg": round(tnx_pct, 3),
            "silver_chg": round(sil_pct, 3),
            "news_mode": news_mode,
            "headline": summary,
        }
        return self._state

_CATALYST_SINGLETON = None
def get_gold_news_catalyst() -> GoldNewsCatalystEngine:
    global _CATALYST_SINGLETON
    if _CATALYST_SINGLETON is None:
        _CATALYST_SINGLETON = GoldNewsCatalystEngine()
    return _CATALYST_SINGLETON
