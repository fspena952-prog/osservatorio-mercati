# Osservatorio Mercati

Osservatorio personale sui mercati: Guida del consulente, quotazioni, tassi, volatilità, notizie, calendario macro e screener. Ogni dato riporta fonte e data.

## Come funziona

- `scripts/collect.py` raccoglie i dati da fonti gratuite (BCE, FRED, Tesoro USA, Bundesbank, Cboe, Yahoo Finance, Stooq, feed RSS, calendario TradingView) con una catena di riserva per ogni strumento: fonte primaria → fonte di riserva → ultimo dato salvato, segnalato come non aggiornato.
- `.github/workflows/aggiorna.yml` lo esegue ogni 30 minuti nei giorni feriali (6–23 ora italiana) e due volte al giorno nel fine settimana, poi pubblica `site/` su GitHub Pages.
- La Guida del consulente del mattino viene archiviata ogni giorno in `archive/`.

## Opzionale

Una chiave gratuita FRED (https://fred.stlouisfed.org/docs/api/api_key.html) salvata come secret `FRED_API_KEY` rende più stabili i dati FRED.

## Prova locale

`python scripts/mock_run.py` genera dati simulati in `site/data/` per controllare l'interfaccia senza rete. Non pubblicarli.
