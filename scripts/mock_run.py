"""Prova locale del motore con risposte simulate (nessuna rete).

Serve solo a collaudare parser e sito: i numeri generati qui sono finti
e non vengono mai pubblicati.
"""
import json
import math
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
import collect  # noqa: E402

random.seed(7)
FAIL = set(os.environ.get("MOCK_FAIL", "").split(","))  # es. "stooq,stoxx"
BASE = {"^GSPC": 7300, "^NDX": 27800, "^DJI": 48000, "^STOXX50E": 6150, "FTSEMIB.MI": 50100,
        "^GDAXI": 24500, "^STOXX": 645, "^N225": 51000, "^HSI": 25800, "URTH": 195, "EEM": 57,
        "EURUSD=X": 1.069, "JPY=X": 156, "EURCHF=X": 0.93, "EURGBP=X": 0.84, "DX-Y.NYB": 106.3,
        "BTC-USD": 45300, "ETH-USD": 2400, "BNB-USD": 620, "XRP-USD": 1.9, "SOL-USD": 140,
        "TRX-USD": 0.25, "HYPE32196-USD": 65, "ZEC-USD": 380, "XMR-USD": 330, "DOGE-USD": 0.15,
        "BZ=F": 90.5, "CL=F": 86, "GC=F": 4300, "SI=F": 58, "HG=F": 5.4, "TTF=F": 70,
        "AGGH.MI": 4.9, "TLT": 86, "LQD": 108, "HYG": 79, "ES=F": 7400, "NQ=F": 28100,
        "^RUT": 2450, "IWF": 470, "IWD": 205, "KBE": 57, "^VIX": 17.4, "^SKEW": 147,
        "^VVIX": 87, "^MOVE": 87, "^TNX": 4.98, "^TYX": 5.1}


def walk(n, base, vol=0.01):
    v, out = base, []
    for _ in range(n):
        v *= 1 + random.gauss(0, vol)
        out.append(v)
    return [x * base / out[-1] for x in out]


def days(n):
    d, out = date.today(), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def fake_http(url, headers=None, timeout=20, tries=3, source=None):
    kind = ("yahoo" if "yahoo" in url else "fred" if "stlouisfed" in url else
            "treasury" if "treasury.gov" in url else "ecb" if "ecb.europa.eu/service" in url else
            "bundesbank" if "bundesbank" in url else "stooq" if "stooq" in url else
            "cboe" if "cboe" in url else "stoxx" if "stoxx" in url else
            "tv" if "tradingview" in url else "ff" if "faireconomy" in url else "rss")
    if kind in FAIL or (collect.PREV_URL and collect.PREV_URL in url):
        if source:
            collect.mark(source, False, "simulato")
        raise RuntimeError("simulato")
    if source:
        collect.mark(source, True)
    n = 260 if "range=10y" not in url else 900
    ds = days(n)
    if kind == "yahoo":
        sym = url.split("/chart/")[1].split("?")[0].replace("%5E", "^").replace("%3D", "=")
        sym = collect.urllib.parse.unquote(sym)
        vals = walk(n, BASE.get(sym, 100))
        ts = [int(datetime(d.year, d.month, d.day, 21, tzinfo=timezone.utc).timestamp()) for d in ds]
        meta = {"regularMarketPrice": vals[-1] * 1.003, "regularMarketTime": int(datetime.now(timezone.utc).timestamp()) - 600,
                "exchangeTimezoneName": "Europe/Rome"}
        return json.dumps({"chart": {"result": [{"meta": meta, "timestamp": ts,
                                                  "indicators": {"quote": [{"close": vals}]}}]}}).encode()
    if kind == "fred":
        sid = url.split("id=")[1].split("&")[0]
        base = {"DFEDTARU": 4.25, "DGS2": 4.2, "DGS10": 4.98, "DGS30": 5.1, "T10Y2Y": 0.17,
                "DFII10": 2.77, "BAMLC0A0CM": 0.95, "BAMLH0A0HYM2": 3.71, "BAMLHE00EHYIOAS": 3.61}.get(sid, 100)
        vals = walk(n, base, 0.004)
        return ("observation_date," + sid + "\n" + "\n".join(f"{d},{v:.2f}" for d, v in zip(ds, vals))).encode()
    if kind == "treasury":
        rows = ['"Date","1 Mo","2 Yr","10 Yr","30 Yr"']
        for d in ds[-60:]:
            rows.append(f'{d:%m/%d/%Y},4.3,4.21,4.99,5.11')
        return "\n".join(rows).encode()
    if kind == "ecb":
        base = 2.5 if "DFR" in url else 2.4 if "EST" in url else 1.07
        vals = walk(n, base, 0.0005)
        return ("KEY,TIME_PERIOD,OBS_VALUE\n" + "\n".join(f"X,{d},{v:.4f}" for d, v in zip(ds, vals))).encode()
    if kind == "bundesbank":
        vals = walk(n, 3.18, 0.006)
        return ("Header;x\n" + "\n".join(f"{d};{v:.2f}".replace(".", ",") for d, v in zip(ds, vals))).encode()
    if kind == "stooq":
        vals = walk(n, 4.19, 0.006)
        return ("Date,Open,High,Low,Close\n" + "\n".join(f"{d},{v},{v},{v},{v:.3f}" for d, v in zip(ds, vals))).encode()
    if kind == "cboe":
        name = url.split("/")[-1].split("_")[0]
        vals = walk(n, {"VIX": 17.39, "SKEW": 147.39, "VVIX": 87.58}[name], 0.04)
        return ("DATE,CLOSE\n" + "\n".join(f"{d:%m/%d/%Y},{v:.2f}" for d, v in zip(ds, vals))).encode()
    if kind == "stoxx":
        vals = walk(n, 16.61, 0.04)
        return ("Date;Symbol;Indexvalue\n" + "\n".join(f"{d:%d.%m.%Y};V2TX;{v:.2f}" for d, v in zip(ds, vals))).encode()
    if kind == "tv":
        now = datetime.now(timezone.utc)
        ev = []
        for i, (t, c, imp) in enumerate([("Consumer Confidence Flash", "EU", 1), ("Chicago Fed National Activity Index", "US", 0),
                                          ("CPI YoY", "US", 1), ("ISTAT Business Confidence", "IT", 0),
                                          ("GDP Growth Rate QoQ Final", "US", 1), ("Loan Prime Rate 1Y", "CN", 0)]):
            dt = (now + timedelta(hours=3 + i * 20)).replace(minute=30, second=0, microsecond=0)
            ev.append({"id": i, "title": t, "country": c, "date": dt.isoformat().replace("+00:00", ".000Z"),
                       "period": "Dic 2026", "actual": None if i else -16.4, "forecast": -16.6 if i % 2 == 0 else None,
                       "previous": -16.9, "unit": "", "importance": imp, "source": "Esempio"})
        return json.dumps({"status": "ok", "result": ev}).encode()
    if kind == "ff":
        return b"[]"
    # RSS
    now = datetime.now(timezone.utc)
    items = "".join(
        f"<item><title>Titolo di prova {i} su BCE e inflazione</title><link>{url}#{i}</link>"
        f"<pubDate>{(now - timedelta(hours=i * 3)).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>"
        f"<description>Testo di prova.</description></item>" for i in range(4))
    return f"<rss><channel>{items}</channel></rss>".encode()


collect.http = fake_http
if __name__ == "__main__":
    collect.main()
