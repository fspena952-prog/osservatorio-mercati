#!/usr/bin/env python3
"""Osservatorio Mercati - motore dati.

Scarica quotazioni, tassi, volatilita, notizie e calendario da fonti gratuite,
applica una catena di fonti (primaria -> riserva -> ultimo dato salvato) e scrive
i file JSON letti dal sito in site/data/.

Solo libreria standard: nessuna dipendenza da installare.
"""
from __future__ import annotations

import csv
import subprocess
from html import unescape
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

ROME = ZoneInfo("Europe/Rome")
UTC = timezone.utc
NOW = datetime.now(UTC)
TODAY_ROME = NOW.astimezone(ROME).date()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "site", "data")
HIST = os.path.join(OUT, "hist")
PREV_URL = os.environ.get("PREV_URL", "").rstrip("/")  # sito pubblicato: ultimo dato buono
FRED_KEY = os.environ.get("FRED_API_KEY", "").strip()
HISTORY_YEARS = 20

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

STATUS: dict[str, dict] = {}  # fonte -> esito
DEAD: dict[str, int] = {}  # host -> timeout consecutivi (dopo 2 l'host viene saltato)


# --------------------------------------------------------------------------
# Rete
# --------------------------------------------------------------------------
def http(url: str, headers: dict | None = None, timeout: int = 20, tries: int = 3,
         source: str | None = None) -> bytes:
    """GET con tentativi e attesa crescente. Registra l'esito per fonte."""
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"}
    if headers:
        h.update(headers)
    host = urllib.parse.urlparse(url).netloc
    if DEAD.get(host, 0) >= 2:
        if source:
            mark(source, False, "host non raggiungibile in questo giro")
        raise RuntimeError(f"{host}: saltato, non risponde")
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if source:
                mark(source, True)
            DEAD[host] = 0
            return data
        except Exception as e:  # noqa: BLE001
            last = e
            if isinstance(e, TimeoutError) or "timed out" in str(e):
                DEAD[host] = DEAD.get(host, 0) + 1
                if DEAD[host] >= 2:
                    break
            code = getattr(e, "code", None)
            if code in (400, 401, 403, 404):
                break  # inutile riprovare
            time.sleep(1.5 * (i + 1))
    if source:
        mark(source, False, f"{type(last).__name__}: {str(last)[:120]}")
    raise RuntimeError(f"{url}: {last}")


def mark(source: str, ok: bool, err: str = "") -> None:
    s = STATUS.setdefault(source, {"ok": 0, "fail": 0, "lastError": "", "lastOk": None})
    if ok:
        s["ok"] += 1
        s["lastOk"] = datetime.now(UTC).isoformat()
    else:
        s["fail"] += 1
        s["lastError"] = err


def jget(url: str, **kw):
    return json.loads(http(url, **kw).decode("utf-8", "replace"))


# --------------------------------------------------------------------------
# Fonti di serie storiche. Ognuna restituisce (serie, meta) dove serie e'
# una lista ordinata di (YYYY-MM-DD, valore) e meta contiene info sul dato
# piu' recente (es. quotazione in giornata).
# --------------------------------------------------------------------------
def _num(x):
    try:
        if x is None:
            return None
        if isinstance(x, str):
            x = x.strip().replace(",", ".")
            if x in ("", ".", "NA", "NaN", "-"):
                return None
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def yahoo(sym: str, full: bool):
    rng = "10y" if full else "1mo"
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
           f"?range={rng}&interval=1d&includePrePost=false")
    try:
        d = jget(url, source="Yahoo Finance")
    except RuntimeError:
        url = url.replace("query1", "query2")
        d = jget(url, source="Yahoo Finance")
    res = d["chart"]["result"][0]
    meta = res.get("meta", {})
    tz = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
    ts = res.get("timestamp") or []
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    series = {}
    for t, c in zip(ts, closes):
        v = _num(c)
        if v is None:
            continue
        series[datetime.fromtimestamp(t, tz).date().isoformat()] = v
    out = sorted(series.items())
    m = {}
    rp = _num(meta.get("regularMarketPrice"))
    rt = meta.get("regularMarketTime")
    if rp is not None and rt:
        dt = datetime.fromtimestamp(rt, tz)
        dkey = dt.date().isoformat()
        # il prezzo corrente prevale sulla chiusura parziale della seduta
        out = [p for p in out if p[0] != dkey] + [(dkey, rp)]
        out.sort()
        m = {"time": dt.astimezone(UTC).isoformat(), "intraday": (NOW - dt) < timedelta(minutes=40)}
        pct = _num(meta.get("regularMarketChangePercent"))
        if pct is not None:
            m["chgPct"] = pct
    return out, m


def fred(series_id: str, full: bool):
    start = (TODAY_ROME - timedelta(days=365 * HISTORY_YEARS)).isoformat()
    if FRED_KEY:
        url = ("https://api.stlouisfed.org/fred/series/observations?"
               + urllib.parse.urlencode({"series_id": series_id, "api_key": FRED_KEY,
                                         "file_type": "json", "observation_start": start}))
        d = jget(url, source="FRED", tries=2)
        out = [(o["date"], _num(o["value"])) for o in d.get("observations", [])]
    else:
        if DEAD.get("fred.stlouisfed.org", 0) >= 2:
            raise RuntimeError("FRED: serve la chiave API gratuita (FRED_API_KEY)")
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
        try:
            txt = http(url, source="FRED", tries=1, timeout=15).decode("utf-8", "replace")
        except RuntimeError:
            DEAD["fred.stlouisfed.org"] = DEAD.get("fred.stlouisfed.org", 0) + 1
            raise RuntimeError("FRED: accesso negato senza chiave API gratuita (FRED_API_KEY)")
        out = []
        for row in list(csv.reader(io.StringIO(txt)))[1:]:
            if len(row) >= 2:
                out.append((row[0], _num(row[1])))
    return [(a, b) for a, b in out if b is not None], {}


_TREASURY_CACHE: dict[tuple, list[dict]] = {}


def treasury(column: str, full: bool):
    """Curve ufficiali del Tesoro USA. column: '10 Yr' (nominale) o 'real:10 YR' (reale)."""
    kind = "daily_treasury_yield_curve"
    if column.startswith("real:"):
        kind, column = "daily_treasury_real_yield_curve", column[5:]
    years = range(TODAY_ROME.year - (4 if full else 0), TODAY_ROME.year + 1)
    rows = []
    for yr in years:
        if (kind, yr) not in _TREASURY_CACHE:
            url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                   f"daily-treasury-rates.csv/{yr}/all?type={kind}"
                   f"&field_tdr_date_value={yr}&page&_format=csv")
            try:
                txt = http(url, source="Tesoro USA").decode("utf-8", "replace")
                _TREASURY_CACHE[(kind, yr)] = list(csv.DictReader(io.StringIO(txt)))
            except RuntimeError:
                _TREASURY_CACHE[(kind, yr)] = []
        rows += _TREASURY_CACHE[(kind, yr)]
    out = []
    for r in rows:
        try:
            d = datetime.strptime(r["Date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        v = _num(r.get(column))
        if v is not None:
            out.append((d, v))
    if not out:
        raise RuntimeError("Tesoro USA: nessun dato")
    return sorted(out), {}


def ecb(flow: str, key: str, full: bool):
    start = (TODAY_ROME - timedelta(days=365 * (HISTORY_YEARS if full else 1))).isoformat()
    url = f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}?format=csvdata&startPeriod={start}"
    txt = http(url, source="BCE Data API").decode("utf-8", "replace")
    out = []
    for r in csv.DictReader(io.StringIO(txt)):
        v = _num(r.get("OBS_VALUE"))
        d = r.get("TIME_PERIOD", "")
        if v is not None and re.match(r"\d{4}-\d{2}-\d{2}$", d):
            out.append((d, v))
    if not out:
        raise RuntimeError("BCE: nessun dato")
    return sorted(out), {}


def nyfed(field: str, full: bool):
    """Federal Reserve Bank of New York, API pubblica dei tassi di riferimento (EFFR):
    contiene anche l'intervallo obiettivo dei Fed Funds (targetRateFrom/targetRateTo)."""
    last = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/30.json"
    d = None
    if full:
        start = (TODAY_ROME - timedelta(days=365 * 10)).isoformat()
        try:
            d = jget("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?"
                     f"startDate={start}&endDate={TODAY_ROME.isoformat()}", source="Fed di New York", tries=2)
        except RuntimeError:
            d = None
    if not d or not d.get("refRates"):
        d = jget(last, source="Fed di New York")
    out = []
    for r in d.get("refRates", []):
        v = _num(r.get(field))
        if v is not None and r.get("effectiveDate"):
            out.append((r["effectiveDate"], v))
    if not out:
        raise RuntimeError("Fed di New York: nessun dato")
    return sorted(out), {}


def bundesbank(key: str, full: bool):
    url = f"https://api.statistiken.bundesbank.de/rest/data/BBSIS/{key}?format=csv&lang=en"
    if not full:
        url += "&lastNObservations=40"
    txt = http(url, source="Bundesbank").decode("utf-8-sig", "replace")
    out = []
    for line in txt.splitlines():
        m = re.match(r'^"?(\d{4}-\d{2}-\d{2})"?\s*[;,]\s*"?(-?\d+(?:[.,]\d+)?)"?', line)
        if m:
            out.append((m.group(1), _num(m.group(2))))
    out = [(a, b) for a, b in out if b is not None]
    if not out:
        raise RuntimeError("Bundesbank: nessun dato")
    return sorted(out), {}


def stooq(sym: str, full: bool):
    url = f"https://stooq.com/q/d/l/?s={urllib.parse.quote(sym)}&i=d"
    txt = http(url, source="Stooq", timeout=15, tries=2).decode("utf-8", "replace")
    out = []
    for r in csv.DictReader(io.StringIO(txt)):
        v = _num(r.get("Close") or r.get("Zamkniecie"))
        d = r.get("Date") or r.get("Data") or ""
        if v is not None and re.match(r"\d{4}-\d{2}-\d{2}$", d):
            out.append((d, v))
    if not out:
        raise RuntimeError("Stooq: nessun dato")
    return out, {}


_BOND_TICKS = {}
_CNBC: dict[str, list] = {}


def cnbc(sym: str, full: bool):
    """Rendimenti governativi da CNBC (gratuito, non ufficiale): storico + ultimo dato.
    Usa il grafico a 1 anno per i dati giornalieri e quello a 5 anni (settimanale) per il passato."""
    if sym in _CNBC:
        return _CNBC[sym], {}
    daily, weekly = {}, {}
    for rng in (["5Y", "1Y", "1M"] if full else ["1M"]):
        try:
            d = jget(f"https://ts-api.cnbc.com/harmony/app/charts/{rng}.json?symbol={urllib.parse.quote(sym)}",
                     source="CNBC", tries=2)
        except RuntimeError:
            continue
        bars = (d.get("barData") or {}).get("priceBars") or []
        pts = []
        for b in bars:
            t, c = str(b.get("tradeTime", "")), _num(str(b.get("close", "")).replace("%", ""))
            if len(t) >= 8 and c is not None:
                pts.append((f"{t[:4]}-{t[4:6]}-{t[6:8]}", c))
        if pts:
            print(f"  CNBC {sym} {rng}: {len(pts)} barre, da {pts[0][0]} a {pts[-1][0]}, "
                  "")
        (weekly if rng == "5Y" else daily).update(dict(pts))
    try:
        q = jget("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?"
                 + urllib.parse.urlencode({"symbols": sym, "requestMethod": "itv", "noform": 1,
                                           "partnerId": 2, "fund": 1, "exthrs": 1, "output": "json"}),
                 source="CNBC", tries=2)
        fq = q["FormattedQuoteResult"]["FormattedQuote"][0]
        v = _num(str(fq.get("last", "")).replace("%", ""))
        lt = fq.get("last_time") or fq.get("last_timedate") or ""
        m = re.match(r"(\d{4}-\d{2}-\d{2})", lt)
        if v is not None and m and fq.get("symbol")==sym:
            when=datetime.fromisoformat(lt.replace("Z","+00:00"))
            if when.tzinfo is not None and when <= datetime.now(UTC):
                _BOND_TICKS[sym]=(when.astimezone(UTC),v)
                daily[when.astimezone(ROME).date().isoformat()] = v
    except Exception:  # noqa: BLE001
        pass
    if not daily and not weekly:
        raise RuntimeError("CNBC: nessun dato")
    # giornalieri: solo giorni feriali; settimanali (datati nel fine settimana) riportati al venerdì
    # e usati solo prima dell'inizio dello storico giornaliero
    out = {d: v for d, v in daily.items() if date.fromisoformat(d).weekday() < 5}
    for d, v in sorted(daily.items()):
        dd = date.fromisoformat(d)
        if dd.weekday() >= 5:  # quotazione a mercato chiuso: vale per il venerdì solo se manca
            out.setdefault((dd - timedelta(days=dd.weekday() - 4)).isoformat(), v)
    first_daily = min(out) if out else "9999-12-31"
    for d, v in sorted(weekly.items()):
        dd = date.fromisoformat(d)
        fri = (dd - timedelta(days=dd.weekday() - 4)).isoformat() if dd.weekday() >= 5 else d
        if fri < first_daily:
            out.setdefault(fri, v)
    _CNBC[sym] = sorted(out.items())
    return _CNBC[sym], {}


def cnbcspread(pair, full: bool):
    a, _ = cnbc(pair[0], full)
    b, _ = cnbc(pair[1], full)
    db = dict(b)
    out = [(d, round((v - db[d]) * 100, 2)) for d, v in a if d in db]
    if not out:
        raise RuntimeError("CNBC: date comuni mancanti")
    return out, {}


def cboe(name: str, full: bool):
    url = f"https://cdn.cboe.com/api/global/us_indices/daily_prices/{name}_History.csv"
    txt = http(url, source="Cboe").decode("utf-8", "replace")
    rows = list(csv.reader(io.StringIO(txt)))
    out = []
    for r in rows[1:]:
        if len(r) < 2:
            continue
        try:
            d = datetime.strptime(r[0].strip(), "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        v = _num(r[-1])
        if v is not None:
            out.append((d, v))
    if not out:
        raise RuntimeError("Cboe: nessun dato")
    return out, {}


def stoxx(sym: str, full: bool):
    """Chiusure ufficiali STOXX (file storici pubblici, se disponibili)."""
    urls = [f"https://www.stoxx.com/document/Indices/Current/HistoricalData/h_{sym}.txt",
            f"https://stoxx.com/document/Indices/Current/HistoricalData/h_{sym}.txt"]
    for u in urls:
        try:
            txt = http(u, source="STOXX", timeout=35, tries=2).decode("utf-8", "replace")
        except RuntimeError:
            continue
        out = []
        for line in txt.splitlines():
            m = re.match(r"^(\d{2})\.(\d{2})\.(\d{4})\s*;\s*\S+\s*;\s*([\d.]+)", line)
            if m and line.split(";")[1].strip().lower() == sym.lower():
                try:
                    d = date(int(m[3]), int(m[2]), int(m[1]))
                    val = float(m[4])
                    if d <= TODAY_ROME and 0 < val < 1000:
                        out.append((d.isoformat(), val))
                except ValueError:
                    continue
        if out:
            return sorted(out), {}
    raise RuntimeError("STOXX: file non accessibile")


V2TX_HISTORY = "https://www.investing.com/indices/stoxx-50-volatility-vstoxx-eur-historical-data"


def investing_v2tx(sym, full):
    page = http(V2TX_HISTORY, source="Investing V2TX", timeout=15, tries=2,
                headers={"Accept-Language": "en-US,en;q=0.9"}).decode("utf-8", "replace")
    if sym != "v2tx" or not re.search(r"\bV2TX\b", page, re.I):
        raise ValueError("Identificativo indice assente")
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>", page, re.I | re.S):
        rows = []
        close = None
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.I | re.S):
            cells = [" ".join(unescape(re.sub("<[^>]+>", "", x)).split()) for x in
                     re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
            if len(cells) < 3:
                continue
            if cells[0] == "Date" and cells[1] in ("Price", "Close") and "Open" in cells:
                close = 1
                continue
            if close is None:
                continue
            for fmt in ("%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
                try:
                    d = datetime.strptime(cells[0], fmt).date()
                    v = float(cells[close])
                    # Only completed days. Never turn a live tick into a closing price.
                    if d < TODAY_ROME and 0 < v < 1000:
                        rows.append((d.isoformat(), v))
                    break
                except ValueError:
                    continue
        if len(dict(rows)) >= 2:
            return sorted(dict(rows).items()), {}
    raise ValueError("Nessuna chiusura V2TX verificabile")


def validate_v2tx(series, old, fallback):
    if not series:
        raise ValueError("Serie vuota")
    # Require at least the last business day, allowing for market holidays.
    cutoff = TODAY_ROME - timedelta(days=1)
    while cutoff.weekday() >= 5 or (cutoff.month, cutoff.day) in ((1,1),(12,24),(12,25),(12,26),(12,31)):
        cutoff -= timedelta(days=1)
    if series[-1][0] < cutoff.isoformat() or (old and series[-1][0] < old[-1][0]):
        raise ValueError("Chiusura V2TX arretrata")
    if fallback and old:
        original = dict(old)
        overlap = [(d, v) for d, v in series if d in original]
        if not overlap or abs(overlap[-1][1] - original[overlap[-1][0]]) > 0.011:
            raise ValueError("Chiusure V2TX non coerenti")
        series = [(d, v) for d, v in series if d not in original] + old
    return sorted(dict(series).items())


FETCHERS = {"investingv2tx": investing_v2tx, "yahoo": yahoo, "fred": fred, "treasury": treasury, "ecb": ecb,
            "bundesbank": bundesbank, "stooq": stooq, "cboe": cboe, "stoxx": stoxx,
            "cnbc": cnbc, "cnbcspread": cnbcspread, "nyfed": nyfed}

SOURCE_LABEL = {"investingv2tx": "Investing.com · V2TX", "yahoo": "Yahoo Finance", "fred": "FRED", "treasury": "Tesoro USA",
                "ecb": "BCE Data API", "bundesbank": "Bundesbank", "stooq": "Stooq",
                "cboe": "Cboe", "stoxx": "STOXX", "cnbc": "CNBC", "cnbcspread": "CNBC (calcolo)", "nyfed": "Fed di New York",
                "calc": "Calcolo", "prev": "Ultimo dato salvato"}


def src_url(kind: str, arg) -> str:
    a = arg if isinstance(arg, str) else (arg[0] if arg else "")
    return {
        "yahoo": f"https://finance.yahoo.com/quote/{urllib.parse.quote(a)}/history",
        "fred": f"https://fred.stlouisfed.org/series/{a}",
        "treasury": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
        "ecb": "https://data.ecb.europa.eu/",
        "bundesbank": "https://www.bundesbank.de/en/statistics/money-and-capital-markets/interest-rates-and-yields",
        "stooq": f"https://stooq.com/q/?s={a}",
        "cboe": "https://www.cboe.com/tradable-products/vix/vix-historical-data",
        "stoxx": "https://stoxx.com/index/v2tx/", "investingv2tx": V2TX_HISTORY,
        "cnbc": f"https://www.cnbc.com/quotes/{a}",
        "cnbcspread": "https://www.cnbc.com/quotes/IT10Y-IT",
        "nyfed": "https://www.newyorkfed.org/markets/reference-rates/effr",
    }.get(kind, "")


# --------------------------------------------------------------------------
# Strumenti. src: lista di (tipo, argomento) in ordine di preferenza.
# unit: pt (punti/prezzo), pct (rendimento %, variazioni in pb), bp (punti base)
# --------------------------------------------------------------------------
I = []


def inst(id, name, group, unit, src, ccy="", note="", scale=1.0, dec=2, merge=None, policy=False):
    I.append(dict(id=id, name=name, group=group, unit=unit, src=src, ccy=ccy, note=note,
                  scale=scale, dec=dec, merge=merge or [], policy=policy))


G_EQ, G_RT, G_FX, G_CR, G_CM, G_ETF, G_FS, G_VOL = (
    "Azionario", "Tassi e credito", "Valute", "Cripto", "Materie prime",
    "ETF obbligazionari", "Futures e stile", "Volatilità")

inst("msci_world", "MSCI World · ETF proxy (URTH)", G_EQ, "pt", [("yahoo", "URTH")], "USD",
     "Proxy: ETF iShares MSCI World quotato a New York, prezzo e non indice.")
inst("msci_em", "MSCI Emerging · ETF proxy (EEM)", G_EQ, "pt", [("yahoo", "EEM")], "USD",
     "Proxy: ETF iShares MSCI Emerging Markets, prezzo e non indice.")
inst("dji", "Dow Jones", G_EQ, "pt", [("yahoo", "^DJI"), ("fred", "DJIA")], "USD")
inst("spx", "S&P 500", G_EQ, "pt", [("yahoo", "^GSPC"), ("fred", "SP500")], "USD")
inst("ndx", "Nasdaq 100", G_EQ, "pt", [("yahoo", "^NDX"), ("fred", "NASDAQ100")], "USD")
inst("sx5e", "Euro Stoxx 50", G_EQ, "pt", [("yahoo", "^STOXX50E")], "EUR")
inst("ftsemib", "FTSE MIB", G_EQ, "pt", [("yahoo", "FTSEMIB.MI")], "EUR")
inst("dax", "DAX", G_EQ, "pt", [("yahoo", "^GDAXI")], "EUR")
inst("sxxp", "Stoxx Europe 600", G_EQ, "pt", [("yahoo", "^STOXX")], "EUR")
inst("n225", "Nikkei 225", G_EQ, "pt", [("yahoo", "^N225"), ("fred", "NIKKEI225")], "JPY")
inst("hsi", "Hang Seng", G_EQ, "pt", [("yahoo", "^HSI")], "HKD")

inst("dfr", "BCE · tasso sui depositi", G_RT, "pct",
     [("ecb", ("FM", "B.U2.EUR.4F.KR.DFR.LEV"))], dec=2, policy=True,
     note="Livello ufficiale BCE. La data è quella di entrata in vigore; la variazione è l'ultima decisa.")
inst("estr", "€STR", G_RT, "pct", [("ecb", ("EST", "B.EU000A2X2A25.WT"))], dec=3,
     note="Riferito al giorno operativo precedente.")
inst("fed", "Fed Funds · limite superiore", G_RT, "pct", [("nyfed", "targetRateTo"), ("fred", "DFEDTARU")],
     dec=2, policy=True, note="Limite superiore dell'intervallo obiettivo, dalla Fed di New York.")
inst("effr", "Fed Funds effettivo (EFFR)", G_RT, "pct", [("nyfed", "percentRate"), ("fred", "EFFR")], dec=2,
     note="Tasso effettivo sui Fed Funds pubblicato dalla Fed di New York, riferito al giorno operativo precedente.")
inst("ust2", "Treasury 2 anni", G_RT, "pct", [("fred", "DGS2"), ("treasury", "2 Yr")], dec=3,
     merge=[("treasury", "2 Yr")])
inst("ust10", "Treasury 10 anni", G_RT, "pct", [("fred", "DGS10"), ("treasury", "10 Yr"), ("yahoo", "^TNX")],
     dec=3, merge=[("treasury", "10 Yr")])
inst("ust30", "Treasury 30 anni", G_RT, "pct", [("fred", "DGS30"), ("treasury", "30 Yr"), ("yahoo", "^TYX")],
     dec=3, merge=[("treasury", "30 Yr")])
inst("bund10", "Bund 10 anni", G_RT, "pct",
     [("bundesbank", "D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A"), ("cnbc", "DE10Y-DE"),
      ("stooq", "10dey.b")], dec=3,
     note="Bundesbank: rendimento dei titoli federali a 10 anni di vita residua (dato ufficiale, del giorno precedente).")
inst("btp10", "BTP 10 anni", G_RT, "pct", [("cnbc", "IT10Y-IT"), ("stooq", "10ity.b")], dec=3,
     note="Benchmark decennale italiano da CNBC, fonte gratuita non ufficiale.")
inst("spread", "Spread BTP–Bund", G_RT, "bp",
     [("cnbcspread", ("IT10Y-IT", "DE10Y-DE")), ("calc", ("btp10", "bund10"))], dec=1,
     note="Differenza tra i benchmark decennali italiano e tedesco della stessa fonte (CNBC), sulle date comuni.")
inst("curve", "Curva USA 10–2", G_RT, "bp", [("fred", "T10Y2Y"), ("calc", ("ust10", "ust2"))],
     scale=100, dec=0)
inst("tips10", "Tasso reale USA 10 anni", G_RT, "pct", [("fred", "DFII10"), ("treasury", "real:10 YR")], dec=2)
inst("ig_us", "Spread IG USA · OAS", G_RT, "bp", [("fred", "BAMLC0A0CM")], scale=100, dec=0)
inst("hy_us", "Spread HY USA · OAS", G_RT, "bp", [("fred", "BAMLH0A0HYM2")], scale=100, dec=0)
inst("hy_eu", "Spread HY euro · OAS", G_RT, "bp", [("fred", "BAMLHE00EHYIOAS")], scale=100, dec=0)

inst("eurusd", "EUR/USD", G_FX, "pt", [("yahoo", "EURUSD=X"), ("ecb", ("EXR", "D.USD.EUR.SP00.A"))], dec=4)
inst("usdjpy", "USD/JPY", G_FX, "pt", [("yahoo", "JPY=X")], dec=2)
inst("eurchf", "EUR/CHF", G_FX, "pt", [("yahoo", "EURCHF=X"), ("ecb", ("EXR", "D.CHF.EUR.SP00.A"))], dec=4)
inst("eurgbp", "EUR/GBP", G_FX, "pt", [("yahoo", "EURGBP=X"), ("ecb", ("EXR", "D.GBP.EUR.SP00.A"))], dec=4)
inst("dxy", "Dollaro DXY", G_FX, "pt", [("yahoo", "DX-Y.NYB")], dec=2)

for cid, cname, csym, cdec in [
    ("btc", "Bitcoin", "BTC-USD", 0), ("eth", "Ethereum", "ETH-USD", 0),
    ("bnb", "BNB", "BNB-USD", 1), ("xrp", "XRP", "XRP-USD", 4), ("sol", "Solana", "SOL-USD", 2),
    ("trx", "TRON", "TRX-USD", 4), ("hype", "Hyperliquid", "HYPE32196-USD", 2),
    ("zec", "Zcash", "ZEC-USD", 2), ("xmr", "Monero", "XMR-USD", 2), ("doge", "Dogecoin", "DOGE-USD", 4)]:
    inst(cid, f"{cname} · USD", G_CR, "pt", [("yahoo", csym)], "USD", dec=cdec)

inst("brent", "Brent · future", G_CM, "pt", [("yahoo", "BZ=F")], "USD")
inst("wti", "WTI · future", G_CM, "pt", [("yahoo", "CL=F")], "USD")
inst("gold", "Oro · future", G_CM, "pt", [("yahoo", "GC=F")], "USD", dec=1)
inst("silver", "Argento · future", G_CM, "pt", [("yahoo", "SI=F")], "USD")
inst("copper", "Rame · future", G_CM, "pt", [("yahoo", "HG=F")], "USD", dec=3)
inst("ttf", "Gas TTF · future NYMEX", G_CM, "pt", [("yahoo", "TTF=F")], "EUR", dec=2,
     note="Contratto TTF quotato al NYMEX, non il front-month ICE Endex: livelli vicini, non identici.")

inst("aggh", "Bond globali EUR hedged · AGGH", G_ETF, "pt", [("yahoo", "AGGH.MI")], "EUR", dec=3,
     note="ETF iShares Core Global Aggregate EUR Hedged (Borsa Italiana). Prezzo, non total return.")
inst("tlt", "Treasury 20+ anni · TLT", G_ETF, "pt", [("yahoo", "TLT")], "USD")
inst("lqd", "Corporate IG USD · LQD", G_ETF, "pt", [("yahoo", "LQD")], "USD")
inst("hyg", "High yield USD · HYG", G_ETF, "pt", [("yahoo", "HYG")], "USD")

inst("es", "S&P 500 · future", G_FS, "pt", [("yahoo", "ES=F")], "USD")
inst("nq", "Nasdaq 100 · future", G_FS, "pt", [("yahoo", "NQ=F")], "USD")
inst("rut", "Russell 2000", G_FS, "pt", [("yahoo", "^RUT")], "USD")
inst("iwf", "Growth USA · IWF", G_FS, "pt", [("yahoo", "IWF")], "USD")
inst("iwd", "Value USA · IWD", G_FS, "pt", [("yahoo", "IWD")], "USD")
inst("kbe", "Banche USA · KBE", G_FS, "pt", [("yahoo", "KBE")], "USD")

inst("vix", "VIX", G_VOL, "pt", [("cboe", "VIX"), ("yahoo", "^VIX")],
     note="Volatilità implicita S&P 500 a 30 giorni. Incertezza attesa, non previsione di ribasso.")
inst("vstoxx", "VSTOXX", G_VOL, "pt", [("stoxx", "v2tx"), ("investingv2tx", "v2tx")],
     note="Volatilità implicita Euro Stoxx 50 a 30 giorni.")
inst("skew", "SKEW", G_VOL, "pt", [("cboe", "SKEW"), ("yahoo", "^SKEW")],
     note="Prezzo della protezione dagli eventi estremi sull'S&P 500.")
inst("vvix", "VVIX", G_VOL, "pt", [("cboe", "VVIX"), ("yahoo", "^VVIX")],
     note="Volatilità implicita del VIX.")
inst("move", "MOVE", G_VOL, "pt", [("yahoo", "^MOVE")],
     note="Volatilità implicita dei Treasury USA.")

BY_ID = {i["id"]: i for i in I}


# --------------------------------------------------------------------------
# Ultimo dato buono (dal sito pubblicato o dal disco)
# --------------------------------------------------------------------------
def load_prev(path: str):
    local = os.path.join(OUT, path)
    if os.path.exists(local):
        try:
            with open(local, encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            pass
    if PREV_URL:
        try:
            return json.loads(http(f"{PREV_URL}/data/{path}?t={int(time.time())}", tries=1,
                                   timeout=15).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None
    return None


def cut(series):
    lim = (TODAY_ROME - timedelta(days=365 * HISTORY_YEARS + 5)).isoformat()
    return [p for p in series if p[0] >= lim]


def merge_series(old, new):
    d = dict(old or [])
    d.update(dict(new))
    return sorted(d.items())


# --------------------------------------------------------------------------
# Raccolta strumenti
# --------------------------------------------------------------------------
def align_euro_bonds(results, previous):
    """Build the three display quotes atomically. Do not rewrite Bundesbank history."""
    keys = ("btp10", "bund10", "spread")
    it, de = "IT10Y-IT", "DE10Y-DE"
    feeds = [dict(_CNBC.get(sym, [])) for sym in (it, de)]
    now = datetime.now(UTC)
    today = now.astimezone(ROME).date().isoformat()
    def valid(v):
        return isinstance(v, (int,float)) and -5 < v < 30 and v != 0
    days = sorted(d for d in feeds[0].keys() & feeds[1].keys()
                  if d <= today and all(valid(f[d]) for f in feeds))
    ticks = [_BOND_TICKS.get(sym) for sym in (it, de)]
    live = all(ticks) and all(timedelta(0) <= now-t[0] <= timedelta(minutes=40)
                               and t[0].astimezone(ROME).date().isoformat()==today
                               and valid(t[1]) for t in ticks)
    live = live and abs(ticks[0][0]-ticks[1][0]) <= timedelta(minutes=5)
    if live:
        days = [d for d in days if d < today]+[today]
        for feed, tick in zip(feeds,ticks):
            feed[today] = tick[1]
    elif any(t and t[0].astimezone(ROME).date().isoformat()==today
             and timedelta(0)<=now-t[0]<=timedelta(minutes=40) for t in ticks):
        # Never combine one recent tick with an old or undated price.
        days = [d for d in days if d < today]
    saved = [previous.get(k,{}) for k in keys]
    if not live and all(q.get("pairMode") and q.get("asOf")==saved[0].get("asOf") for q in saved):
        if not days or saved[0]["asOf"]>days[-1] or (saved[0]["asOf"]==today and saved[0].get("time")):
            for k,q in zip(keys,saved):
                results[k]=dict(q, pairMode="saved",status="vecchio",intraday=False,
                                ageDays=(date.fromisoformat(today)-date.fromisoformat(q["asOf"])).days)
            return
    if not days:
        for k in keys:
            q=results[k]
            results[k]={field:q[field] for field in ("id","name","group","unit","ccy","note","dec","policy","chain")}
            results[k].update(status="assente",pairMode="missing",errors=["Nessuna data comune CNBC"])
        return
    def values(d):
        a,b=[round(f[d],4) for f in feeds]
        return a,b,round((a-b)*100,2)
    rows=[(d,values(d)) for d in days[-2:]]
    mode="live" if live else "daily"
    stale=any(f and max(f)>days[-1] for f in feeds)
    for idx,k in enumerate(keys):
        spec=next(x for x in I if x["id"]==k)
        meta={}
        if live:
            ts=ticks[idx][0] if idx<2 else min(t[0] for t in ticks)
            meta=dict(time=ts.isoformat(),intraday=True)
        used=("cnbc", (it,de)[idx]) if idx<2 else ("cnbcspread",(it,de))
        q=build_quote(spec,[(d,v[idx]) for d,v in rows],meta,used,stale,results[k].get("errors",[]),None)
        q.update(pairMode=mode,dec=4 if idx<2 else 2,sessionOverlay=True,
                 note="CNBC · BTP e Bund a 10 anni sulla stessa data. Spread in punti base.")
        if live:
            q["pairSkewSeconds"]=int(abs((ticks[0][0]-ticks[1][0]).total_seconds()))
        results[k]=q


def collect_instruments():
    results: dict[str, dict] = {}
    series: dict[str, list] = {}
    prev_quotes = {q["id"]: q for q in ((load_prev("quotes.json") or {}).get("instruments") or [])}

    for it in I:
        prev_hist = load_prev(f"hist/{it['id']}.json") or {}
        old = [tuple(p) for p in prev_hist.get("d", [])]
        full = (bool(os.environ.get("FORCE_FULL")) or prev_hist.get("full") != TODAY_ROME.isoformat()
                or len(old) < 30)
        got, meta, used = None, {}, None
        errors = []
        for kind, arg in it["src"]:
            if kind == "calc":
                a, b = series.get(arg[0]), series.get(arg[1])
                if a and b:
                    db = dict(b)
                    # entrambe le serie in %: differenza in punti base
                    got = [(d, round((v - db[d]) * 100, 2)) for d, v in a if d in db]
                    if got:
                        used = ("calc", arg)
                        break
                errors.append("calcolo: dati di partenza mancanti")
                continue
            fn = FETCHERS[kind]
            try:
                if kind == "ecb":
                    s, meta = fn(arg[0], arg[1], full)
                elif kind == "cnbcspread":
                    s, meta = fn(arg, full)
                else:
                    s, meta = fn(arg, full)
                if it["id"] == "vstoxx":
                    s = validate_v2tx(s, old, kind == "investingv2tx")
                if s:
                    if it["scale"] != 1.0:
                        s = [(d, v * it["scale"]) for d, v in s]
                    got, used = s, (kind, arg)
                    break
            except Exception as e:  # noqa: BLE001
                errors.append(f"{SOURCE_LABEL[kind]}: {str(e)[:90]}")
        # integrazione con fonte ufficiale piu' recente (es. Tesoro USA)
        if got and it["merge"]:
            for kind, arg in it["merge"]:
                if used and used[0] == kind:
                    continue
                try:
                    s, _ = FETCHERS[kind](arg, full)
                    got = merge_series(got, s)
                    used = (used[0], used[1], kind)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{SOURCE_LABEL[kind]}: {str(e)[:90]}")
        stale = False
        if got:
            if used[0] != "calc" and (not full or it["id"] == "vstoxx"):
                got = merge_series(old, got)
            got = cut(got)
        elif old:
            got, stale, meta = old, True, {}
            used = ("prev", None)
        series[it["id"]] = got or []
        q = build_quote(it, got or [], meta, used, stale, errors, prev_quotes.get(it["id"]))
        if it["id"] in ("ust10", "vix") and got and used[0] != "yahoo":
            try:
                q = session_quote(it, got, q, errors)
            except Exception as exc:
                errors.append(f"Yahoo Finance session: {str(exc)[:90]}")
        results[it["id"]] = q
        if got:
            with open(os.path.join(HIST, f"{it['id']}.json"), "w", encoding="utf-8") as f:
                json.dump({"id": it["id"], "full": TODAY_ROME.isoformat() if (full and not stale) else prev_hist.get("full"),
                           "d": [[d, round(v, 6)] for d, v in got]}, f, separators=(",", ":"))
    align_euro_bonds(results, prev_quotes)
    return results, series


def session_quote(it, daily, base, errors):
    """Only time-stamped US observations. Keep daily series independent."""
    ny = ZoneInfo("America/New_York")
    session = datetime.now(ny).date()
    today = session.isoformat()
    if session.weekday() >= 5 or daily[-1][0] >= today:
        return base
    bond = it["id"] == "ust10"
    symbol, ticker = ("^TNX", "US10Y") if bond else ("^VIX", ".VIX")

    def yahoo_live():
        url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol)
        res = jget(url+"?interval=5m&range=1d", source="Yahoo Finance", tries=1, timeout=6)["chart"]["result"][0]
        m = res["meta"]
        if m["symbol"] != symbol:
            raise ValueError("symbol")
        return datetime.fromtimestamp(m["regularMarketTime"], UTC), m["regularMarketPrice"], m.get("previousClose") or m.get("chartPreviousClose")

    def cnbc_live():
        url = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?"
        data = jget(url+urllib.parse.urlencode(dict(symbols=ticker,requestMethod="itv",noform=1,partnerId=2,fund=1,exthrs=1,output="json")),source="CNBC",tries=1,timeout=6)
        row = data["FormattedQuoteResult"]["FormattedQuote"][0]
        if row.get("symbol") != ticker:
            raise ValueError("symbol")
        ts = row.get("last_time") or row["last_timedate"]
        when = datetime.fromisoformat(ts.replace("Z","+00:00"))
        return when, row["last"], row.get("previous_day_closing") or row.get("prev_close")

    def cboe_live():
        obj = jget("https://cdn.cboe.com/api/global/delayed_quotes/quotes/_VIX.json",source="Cboe",tries=1,timeout=6)
        data = obj["data"]
        when = datetime.fromisoformat(obj["timestamp"].replace("Z","+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=ZoneInfo("America/Chicago"))
        return when,data["current_price"],data.get("prev_day_close")

    def monthly():
        rows, meta = FETCHERS["yahoo"](symbol, False)
        if rows[-1][0]!=today:
            raise ValueError("data")
        return datetime.fromisoformat(meta["time"]),rows[-1][1],rows[-2][1] if len(rows)>1 and rows[-2][0]>=daily[-1][0] else None

    sources = [("yahoo", symbol, yahoo_live),("cnbc", ticker, cnbc_live)]
    if not bond:
        sources.append(("cboe","VIX",cboe_live))
    sources.append(("yahoo", symbol, monthly))
    def price(raw):
        v = _num(str(raw).replace("%","").strip())
        return v if v is not None and 0<v<(20 if bond else 250) else None
    for kind, code, fetch in sources:
        try:
            when, raw, prior = fetch()
            if when.tzinfo is None or when.astimezone(ny).date()!=session:
                raise ValueError("data o fuso")
            age = datetime.now(UTC)-when
            if not timedelta(0)<=age<=timedelta(minutes=40):
                raise ValueError("orario fuori soglia")
            last, prev = price(raw), price(prior)
            if last is None:
                raise ValueError("valore")
            rows = [(daily[-1][0],prev)] if prev is not None else []
            q = build_quote(it, rows+[(today,last)], dict(time=when.astimezone(UTC).isoformat(),intraday=True),
                            (kind,code),False,errors,None)
            q.update(sessionOverlay=True,dailySource=base["source"],dailyAsOf=base["asOf"])
            q["chain"] = list(dict.fromkeys(q["chain"]+["CNBC"]))
            if kind=="cboe":
                q["sourceUrl"]="https://www.cboe.com/tradable_products/vix/"
            return q
        except Exception as exc:
            errors.append(f"{fetch.__name__}: {type(exc).__name__} {str(exc)[:65]}")
    return base


def build_quote(it, s, meta, used, stale, errors, prevq):
    q = {k: it[k] for k in ("id", "name", "group", "unit", "ccy", "note", "dec", "policy")}
    q["chain"] = list(dict.fromkeys([SOURCE_LABEL[k] for k, _ in it["src"]] + [SOURCE_LABEL[k] for k, _ in it["merge"]]))
    if not s:
        q.update(status="assente", errors=errors)
        return q
    upcoming = None
    today = TODAY_ROME.isoformat()
    if s[-1][0] > today:
        past = [p for p in s if p[0] <= today]
        if past:
            upcoming = {"value": s[-1][1], "from": s[-1][0]}
            s = past
    last_d, last = s[-1]
    prev = s[-2][1] if len(s) > 1 else None
    last = round(last, 6)
    prev = round(prev, 6) if prev is not None else None
    q.update(last=last, prev=prev, asOf=last_d, status="vecchio" if stale else "ok", errors=errors)
    if upcoming:
        q["next"] = upcoming
    if meta.get("time"):
        q["time"] = meta["time"]
        q["intraday"] = bool(meta.get("intraday"))
    if prev is not None:
        if it["unit"] == "pct":
            q["chg"] = round((last - prev) * 100, 2)  # punti base
        elif it["unit"] == "bp":
            q["chg"] = round(last - prev, 2)
        else:
            q["chg"] = last - prev
            q["chgPct"] = (last / prev - 1) * 100 if prev else None
    if it["unit"] == "pt" and meta.get("chgPct") is not None and last_d == s[-1][0]:
        # variazione dichiarata dalla fonte rispetto alla chiusura precedente
        pc = meta["chgPct"]
        q["chgPct"] = pc
        q["prev"] = round(last / (1 + pc / 100), 6) if pc != -100 else None
        q["chg"] = last - q["prev"] if q["prev"] is not None else None
    kind = used[0] if used else None
    q["source"] = SOURCE_LABEL.get(kind, "")
    if used and len(used) > 2:
        q["source"] += " + " + SOURCE_LABEL[used[2]]
    q["sourceUrl"] = src_url(kind, used[1]) if kind not in ("calc", "prev") else ""
    if stale and prevq:
        q["source"] = prevq.get("source", "").split(" · ultimo dato salvato")[0] + " · ultimo dato salvato"
        q["sourceUrl"] = prevq.get("sourceUrl", "")
    # dato vecchio rispetto ad oggi?
    age = (TODAY_ROME - date.fromisoformat(last_d)).days
    q["ageDays"] = age
    return q


# --------------------------------------------------------------------------
# Notizie
# --------------------------------------------------------------------------
FEEDS = [
    ("Wall Street Italia", "https://www.wallstreetitalia.com/feed/", False),
    ("Il Sole 24 Ore", "https://www.ilsole24ore.com/rss/finanza.xml", False),
    ("Il Sole 24 Ore", "https://www.ilsole24ore.com/rss/economia.xml", False),
    ("Investing Italia", "https://it.investing.com/rss/news.rss", False),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", False),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse", False),
    ("CNBC", "https://www.cnbc.com/id/20910258/device/rss/rss.html", False),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_monetary.xml", True),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/speeches.xml", True),
    ("BCE", "https://www.ecb.europa.eu/rss/press.html", True),
    ("Banca d'Italia", "https://www.bancaditalia.it/util/index.rss.html?lang=it", True),
]

TOPICS = [
    ("Banche centrali", r"\b(bce|ecb|fed|fomc|lagarde|powell|tass[oi]|rate cut|rate hike|"
                        r"monetary|politica monetaria|banca centrale|bank of japan|boj|boe)\b"),
    ("Geopolitica", r"\b(guerra|war|ucraina|ukraine|russia|israel|iran|cina|china|taiwan|"
                    r"dazi|tariff|sanzioni|sanction|nato|elezion|election|trump)\b"),
    ("Macro", r"\b(inflazione|inflation|pil|gdp|occupazione|payroll|jobs|cpi|pmi|"
              r"recession|disoccupazione|unemployment|consumi|retail sales|ism)\b"),
    ("Italia", r"\b(btp|spread|ftse mib|piazza affari|italia|italy|mef|istat|meloni)\b"),
    ("Energia", r"\b(petrolio|oil|brent|opec|gas|ttf|energia|energy)\b"),
]
NOISE = re.compile(r"\b(sponsor|webinar|podcast|quiz|ad\b|promo|advertorial|my (brother|sister|"
                   r"son|daughter|wife|husband|parents|father|mother)|i retired|am i selfish)",
                   re.I)


def parse_date(s: str):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=UTC)
        return d.astimezone(UTC)
    except Exception:  # noqa: BLE001
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            if d.tzinfo is None:
                d = d.replace(tzinfo=UTC)
            return d.astimezone(UTC)
        except ValueError:
            continue
    return None


def strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = (s.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
         .replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " "))
    return re.sub(r"\s+", " ", s).strip()


class FocusNewsParser(HTMLParser):
    """Legge solo le schede editoriali della pagina News di FocusRisparmio."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.card = self.field = self.end_tag = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "article" and "CardList" in classes:
            self.card = {"title": "", "summary": "", "day": "", "href": ""}
            self.field = None
        if self.card is None:
            return
        if tag == "a" and "CardList__link" in classes:
            self.card["href"] = attrs.get("href") or ""
            self.field, self.end_tag = "title", tag
        elif "CardList__date" in classes:
            self.field, self.end_tag = "day", tag
        elif "CardList__abstract" in classes:
            self.field, self.end_tag = "summary", tag

    def handle_data(self, data):
        if self.card is not None and self.field:
            self.card[self.field] += data

    def handle_endtag(self, tag):
        if tag == self.end_tag:
            self.field = None
        if tag == "article" and self.card is not None:
            self.cards.append(self.card)
            self.card = self.field = None


def focus_news(raw: bytes):
    parser = FocusNewsParser()
    parser.feed(raw.decode("utf-8", "replace"))
    parser.close()
    months = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
    items = []
    for card in parser.cards:
        link = urllib.parse.urljoin("https://www.focusrisparmio.com/", card["href"].strip())
        u = urllib.parse.urlsplit(link)
        title = " ".join(card["title"].split())
        if not title or u.scheme != "https" or u.netloc != "www.focusrisparmio.com" or not u.path.startswith("/news/"):
            continue
        label = " ".join(card["day"].split())
        try:
            d, m, y = label.lower().split()
            published = date(int(y), months.index(m) + 1, int(d))
        except ValueError:
            published = None
        if published and (TODAY_ROME - published).days > 10:
            continue
        desc = " ".join(card["summary"].split())
        tags = [t for t, rx in TOPICS if re.search(rx, f"{title} {desc}".lower())]
        # La pagina indica il giorno, senza l'ora di pubblicazione.
        items.append({"source": "FocusRisparmio", "official": False, "title": title,
                      "url": u._replace(fragment="").geturl(), "date": None,
                      "dateOnly": published.isoformat() if published else None,
                      "summary": ((label + " · " if published else "") + desc)[:240].strip(" ·"),
                      "tags": tags})
    if not items:
        raise ValueError("FocusRisparmio: nessuna scheda News recente riconosciuta")
    return items


def collect_news():
    items, seen = [], set()
    srcstat = {}
    for name, url, official in FEEDS:
        try:
            raw = http(url, source=f"Notizie · {name}", timeout=15, tries=2)
            root = ET.fromstring(raw)
        except Exception as e:  # noqa: BLE001
            srcstat.setdefault(name, {"ok": False, "count": 0, "error": str(e)[:100]})
            continue
        st = srcstat.setdefault(name, {"ok": True, "count": 0})
        st["ok"] = True
        st.pop("error", None)
        ns = {"atom": "http://www.w3.org/2005/Atom", "dc": "http://purl.org/dc/elements/1.1/"}
        nodes = root.findall(".//item") or root.findall(".//atom:entry", ns)
        for n in nodes[:40]:
            title = strip_tags(n.findtext("title") or n.findtext("atom:title", namespaces=ns) or "")
            link = (n.findtext("link") or "").strip()
            if not link:
                le = n.find("atom:link", ns)
                link = le.get("href") if le is not None else ""
            dt = parse_date(n.findtext("pubDate") or n.findtext("dc:date", namespaces=ns)
                            or n.findtext("atom:updated", namespaces=ns) or "")
            desc = strip_tags(n.findtext("description") or "")[:240]
            if not title or not link or link in seen:
                continue
            if dt and (NOW - dt).days > 10:
                continue
            if not official and NOISE.search(title):
                continue
            seen.add(link)
            text = f"{title} {desc}".lower()
            tags = [t for t, rx in TOPICS if re.search(rx, text)]
            items.append({"source": name, "official": official, "title": title, "url": link,
                          "date": dt.isoformat() if dt else None, "summary": desc, "tags": tags})
            st["count"] += 1
    name = "FocusRisparmio"
    source = f"Notizie · {name}"
    try:
        raw = http("https://www.focusrisparmio.com/news", timeout=15, tries=2)
        cards = focus_news(raw)
        count = 0
        for item in cards:
            if item["url"] in seen or NOISE.search(item["title"]):
                continue
            seen.add(item["url"])
            items.append(item)
            count += 1
        srcstat[name] = {"ok": True, "count": count}
        mark(source, True)
    except Exception as e:  # Un errore HTML non deve bloccare gli altri feed.
        srcstat[name] = {"ok": False, "count": 0, "error": str(e)[:100]}
        mark(source, False, str(e)[:120])
    items.sort(key=lambda x: x["date"] or x.get("dateOnly") or "", reverse=True)
    return {"checkedAt": NOW.isoformat(), "sources": srcstat, "items": items[:250]}


# --------------------------------------------------------------------------
# Calendario macro
# --------------------------------------------------------------------------
COUNTRIES = ["US", "EU", "DE", "IT", "FR", "GB", "JP", "CN", "CH"]


def collect_calendar():
    start = datetime.combine(TODAY_ROME - timedelta(days=3), datetime.min.time(), ROME).astimezone(UTC)
    end = datetime.combine(TODAY_ROME + timedelta(days=10), datetime.min.time(), ROME).astimezone(UTC)
    url = ("https://economic-calendar.tradingview.com/events?"
           + urllib.parse.urlencode({"from": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                                     "to": end.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                                     "countries": ",".join(COUNTRIES)}))
    try:
        d = jget(url, source="TradingView calendario",
                 headers={"Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"})
        ev = []
        for e in d.get("result", []):
            ev.append({"id": str(e.get("id")), "title": e.get("title"), "country": e.get("country"),
                       "date": e.get("date"), "period": e.get("period"),
                       "actual": e.get("actual"), "forecast": e.get("forecast"),
                       "previous": e.get("previous"), "unit": e.get("unit") or "",
                       "scale": e.get("scale") or "", "importance": e.get("importance", -1),
                       "source": e.get("source") or ""})
        if ev:
            return {"source": "TradingView", "sourceUrl": "https://www.tradingview.com/economic-calendar/",
                    "checkedAt": NOW.isoformat(), "events": sorted(ev, key=lambda x: x["date"] or "")}
    except Exception:  # noqa: BLE001
        pass
    # riserva: Forex Factory (settimana corrente, senza dato effettivo)
    try:
        d = jget("https://nfs.faireconomy.media/ff_calendar_thisweek.json", source="Forex Factory calendario")
        cmap = {"USD": "US", "EUR": "EU", "GBP": "GB", "JPY": "JP", "CNY": "CN", "CHF": "CH"}
        imap = {"High": 1, "Medium": 0, "Low": -1}
        ev = []
        for i, e in enumerate(d):
            c = cmap.get(e.get("country"))
            if not c:
                continue
            dt = parse_date(e.get("date", ""))
            ev.append({"id": f"ff{i}", "title": e.get("title"), "country": c,
                       "date": dt.isoformat() if dt else None, "period": "",
                       "actual": None, "forecast": e.get("forecast") or None,
                       "previous": e.get("previous") or None, "unit": "", "scale": "",
                       "importance": imap.get(e.get("impact"), -1), "source": ""})
        return {"source": "Forex Factory (riserva, senza dato effettivo)",
                "sourceUrl": "https://www.forexfactory.com/calendar", "checkedAt": NOW.isoformat(),
                "events": sorted(ev, key=lambda x: x["date"] or "")}
    except Exception:  # noqa: BLE001
        prev = load_prev("calendar.json")
        if prev:
            prev["stale"] = True
            return prev
        return {"source": "non disponibile", "checkedAt": NOW.isoformat(), "events": []}


# --------------------------------------------------------------------------
# Guida del consulente (sintesi automatica a regole, nessun testo inventato)
# --------------------------------------------------------------------------
def fmt(v, dec=2):
    if v is None:
        return "—"
    s = f"{v:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def sgn(v, dec=2):
    if v is None:
        return "—"
    r = round(v, dec)
    return ("+" if r > 0 else "") + fmt(0.0 if r == 0 else r, dec)


def dlabel(q):
    d = date.fromisoformat(q["asOf"])
    if q.get("intraday"):
        t = datetime.fromisoformat(q["time"]).astimezone(ROME)
        return f"in giornata, {t:%H:%M}"
    return "oggi" if d == TODAY_ROME else f"chiusura del {d:%d/%m}"


def mv(q):
    if q.get("pairMode") and q["unit"]=="pct":
        return f"{fmt(q['last'], 4)}% ({sgn(q.get('chg'), 2)} pb)"
    if q.get("unit") == "pct":
        return f"{fmt(q['last'], 2)}% ({sgn(q.get('chg'), 1)} pb)"
    if q.get("unit") == "bp":
        return f"{fmt(q['last'], 0)} pb ({sgn(q.get('chg'), 1)})"
    return f"{fmt(q['last'], q.get('dec', 2))} ({sgn(q.get('chgPct'), 2)}%)"


def ok(Q, k):
    q = Q.get(k)
    return q if q and q.get("status") in ("ok", "vecchio") and q.get("last") is not None else None


def build_briefing(Q, news, cal):
    lines = []

    def add(kind, text, ids=(), links=()):
        lines.append({"kind": kind, "text": text, "ids": list(ids), "links": list(links)})

    eq = [ok(Q, k) for k in ("spx", "ndx", "sx5e", "ftsemib", "dax", "n225", "hsi")]
    eq = [q for q in eq if q and q.get("chgPct") is not None]
    if eq:
        up = sum(1 for q in eq if q["chgPct"] > 0)
        parts = ", ".join(f"{q['name']} {sgn(q['chgPct'], 2)}%"
                          + ("" if q["asOf"] == TODAY_ROME.isoformat() else f" ({date.fromisoformat(q['asOf']):%d/%m})")
                          for q in eq)
        tone = ("prevalgono i rialzi" if up >= len(eq) * 0.7 else
                "prevalgono i ribassi" if up <= len(eq) * 0.3 else "andamento misto")
        add("fatto", f"Azionario, {tone}: {parts}.", [q["id"] for q in eq])
    rates = [q for q in (ok(Q, "ust10"), ok(Q, "bund10"), ok(Q, "btp10")) if q]
    if rates:
        add("fatto", "Governativi 10 anni: " + "; ".join(f"{q['name'].replace(' 10 anni','')} {mv(q)}, {dlabel(q)}"
                                                         for q in rates) + ".", [q["id"] for q in rates])
    sp = ok(Q, "spread")
    if sp:
        trend = "variazione non disponibile" if sp.get("chg") is None else "si allarga" if (sp.get("chg") or 0) > 0.5 else "si restringe" if (sp.get("chg") or 0) < -0.5 else "stabile"
        add("fatto", f"Spread BTP–Bund a {fmt(sp['last'], 2)} pb ({sgn(sp.get('chg'), 2)} pb), {trend}; "
                     f"dato {dlabel(sp)}.", ["spread"])
    fx = [q for q in (ok(Q, "eurusd"), ok(Q, "dxy")) if q]
    cm = [q for q in (ok(Q, "brent"), ok(Q, "gold")) if q]
    if fx or cm:
        add("fatto", "Cambio e materie prime: " + "; ".join(f"{q['name']} {mv(q)}" for q in fx + cm) + ".",
            [q["id"] for q in fx + cm])
    vix = ok(Q, "vix")
    if vix:
        lvl = vix["last"]
        band = ("bassa" if lvl < 15 else "nella norma" if lvl < 20 else "elevata" if lvl < 30 else "da stress")
        add("lettura", f"VIX a {fmt(lvl, 2)} ({sgn(vix.get('chgPct'), 1)}%): volatilità attesa {band} "
                       f"rispetto alle soglie usuali (15, 20, 30). Indica incertezza, non direzione.", ["vix"])
    hy = ok(Q, "hy_us")
    if hy and hy.get("chg") is not None:
        add("fatto", f"Credito: spread high yield USA {fmt(hy['last'], 0)} pb ({sgn(hy['chg'], 0)} pb), "
                     f"{dlabel(hy)}.", ["hy_us"])
    rates_cb = [q for q in (ok(Q, "dfr"), ok(Q, "fed")) if q]
    if rates_cb:
        add("fatto", "Tassi ufficiali: " + "; ".join(
            f"{q['name']} {fmt(q['last'], 2)}%" + (f", {fmt(q['next']['value'], 2)}% dal "
                                                    f"{date.fromisoformat(q['next']['from']):%d/%m}" if q.get("next") else "")
            for q in rates_cb) + ".",
            [q["id"] for q in rates_cb])
    items = news.get("items", [])
    recent = [n for n in items if n.get("date") and (NOW - datetime.fromisoformat(n["date"])) < timedelta(hours=72)]
    off = [n for n in recent if n["official"]]
    if off:
        n = off[0]
        add("fatto", f"Ultimo comunicato ufficiale ({n['source']}, {fdate(n['date'])}): «{n['title']}».",
            links=[n["url"]])
    used_urls = {off[0]["url"]} if off else set()
    for tag in ("Banche centrali", "Macro", "Geopolitica", "Italia"):
        cand = [n for n in recent if tag in n["tags"] and not n["official"] and n["url"] not in used_urls]
        if cand:
            n = cand[0]
            used_urls.add(n["url"])
            add("titolo", f"{tag} · {n['source']}: «{n['title']}» ({fdate(n['date'])}).", links=[n["url"]])
    today = [e for e in cal.get("events", []) if e.get("date") and
             datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(ROME).date() == TODAY_ROME
             and (e.get("importance") if e.get("importance") is not None else -1) >= 1]
    if today:
        evs = "; ".join(f"{datetime.fromisoformat(e['date'].replace('Z', '+00:00')).astimezone(ROME):%H:%M} "
                        f"{e['country']} {e['title']}" for e in today[:5])
        add("agenda", f"Agenda di oggi, eventi ad alto impatto: {evs}.")
    else:
        add("agenda", "Agenda di oggi: nessun evento ad alto impatto nel calendario disponibile.")
    # sintesi del sentiment
    sig = []
    if eq:
        sig.append(1 if sum(q["chgPct"] for q in eq) > 0 else -1)
    if vix and vix.get("chgPct") is not None:
        sig.append(-1 if vix["chgPct"] > 3 else 1 if vix["chgPct"] < -3 else 0)
    if hy and hy.get("chg") is not None:
        sig.append(-1 if hy["chg"] > 3 else 1 if hy["chg"] < -3 else 0)
    if len(sig) >= 2:
        s = sum(sig)
        txt = ("segnali coerenti di propensione al rischio" if s >= 2 else
               "segnali coerenti di avversione al rischio" if s <= -2 else
               "segnali misti, nessuna direzione netta")
        add("lettura", f"Sintesi: {txt} tra azioni, volatilità e credito. Dati con orari diversi; "
                       f"movimenti simultanei non provano un rapporto causale.")
    missing = [it["name"] for it in I if Q.get(it["id"], {}).get("status") == "assente"]
    return {"date": TODAY_ROME.isoformat(), "generatedAt": NOW.isoformat(), "lines": lines,
            "coverage": {"total": len(I), "available": len(I) - len(missing), "missing": missing}}


def fdate(iso):
    try:
        return datetime.fromisoformat(iso).astimezone(ROME).strftime("%d/%m %H:%M")
    except Exception:  # noqa: BLE001
        return ""


# --------------------------------------------------------------------------
SEAL = r"""const crypto=require('node:crypto');
const {pub,report}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const key=crypto.randomBytes(32),iv=crypto.randomBytes(12);
const cipher=crypto.createCipheriv('aes-256-gcm',key,iv);
const blob=Buffer.concat([cipher.update(JSON.stringify(report),'utf8'),cipher.final(),cipher.getAuthTag()]);
const wrapped=crypto.publicEncrypt({key:crypto.createPublicKey({key:pub,format:'jwk'}),oaepHash:'sha256',padding:crypto.constants.RSA_PKCS1_OAEP_PADDING},key);
console.log(JSON.stringify({iv:iv.toString('base64'),wrapped:wrapped.toString('base64'),cipher:blob.toString('base64')}));
"""

def main():
    os.makedirs(HIST, exist_ok=True)
    t0 = time.time()
    Q, _ = collect_instruments()
    news = collect_news()
    cal = collect_calendar()
    brief = build_briefing(Q, news, cal)

    def dump(name, obj):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))

    issues = {k: q.get("errors") for k, q in Q.items() if q.get("errors")}
    for q in Q.values():
        q.pop("errors", None)
    for src in news.get("sources", {}).values():
        src.pop("error", None)
    dump("quotes.json", {"generatedAt": NOW.isoformat(), "instruments": [Q[i["id"]] for i in I]})
    dump("news.json", news)
    dump("calendar.json", cal)
    dump("briefing.json", brief)
    ok_n = sum(1 for q in Q.values() if q.get("status") == "ok")
    report = {"generatedAt": NOW.isoformat(), "seconds": round(time.time() - t0, 1),
                         "instruments": {"total": len(I), "ok": ok_n,
                                         "stale": sum(1 for q in Q.values() if q.get("status") == "vecchio"),
                                         "missing": sum(1 for q in Q.values() if q.get("status") == "assente")},
                         "sources": STATUS, "issues": issues}
    packet = {"generatedAt": report["generatedAt"], "instruments": report["instruments"]}
    try:
        pub = jget("https://osservatorio-mercati-francesco.limitlesspuppy2.chatgpt.site/api/diagnostic-key",
                   timeout=12, tries=2)
        payload = json.dumps({"pub": pub, "report": report}, ensure_ascii=False)
        if FRED_KEY:
            payload = payload.replace(FRED_KEY, "[redacted]")
        packet["sealed"] = json.loads(subprocess.check_output(
            ["node", "-e", SEAL], input=payload.encode(), timeout=12))
    except Exception:
        print("Diagnostica privata non disponibile. Pubblico solo i conteggi.")
    dump("status.json", packet)
    print(f"Strumenti: {ok_n}/{len(I)} aggiornati · notizie {len(news['items'])} · "
          f"eventi {len(cal.get('events', []))} · {time.time() - t0:.0f}s")
    print("\nGUIDA DEL CONSULENTE")
    for ln in brief["lines"]:
        print(f"  [{ln['kind']}] {ln['text']}")
    print("\nQUOTAZIONI")
    for q in Q.values():
        if q.get("last") is not None:
            print(f"  {q['name'][:34]:34} {q['last']:>14.4f} {q.get('chgPct') or q.get('chg') or 0:>9.2f} "
                  f"{q['asOf']} {q.get('time', '')[:16]:16} {q.get('source', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())



