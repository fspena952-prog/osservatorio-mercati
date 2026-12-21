# Istruzioni per assistenti AI (ChatGPT/Codex, Claude e simili)

Leggi tutto questo file prima di modificare il progetto. Rispondi e scrivi i testi del sito in italiano.

## Cos'è

Osservatorio Mercati: sito personale di un direttore di filiale bancaria per seguire mercati, tassi, volatilità, notizie e calendario macro, con una "Guida del consulente" generata a regole. Pubblicato su GitHub Pages: https://fspena952-prog.github.io/osservatorio-mercati/

## Come funziona

1. `.github/workflows/aggiorna.yml` gira ogni 30 minuti nei giorni feriali (6–23 ora italiana), due volte al giorno nel fine settimana, a ogni push su `site/`, `scripts/` o sul workflow, e a richiesta (workflow_dispatch).
2. Esegue `scripts/collect.py` (solo libreria standard Python, nessuna dipendenza), che scrive i JSON in `site/data/`.
3. Il workflow archivia la Guida del mattino in `archive/guida-AAAA-MM-GG.json` (unico commit automatico, tiene vivo il repository) e pubblica `site/` su Pages.
4. Il sito (`site/index.html`, `site/app.js`, `site/style.css`) è statico, senza framework né build: legge solo i JSON in `site/data/`.

`site/data/` è generata: è in `.gitignore` e non va mai committata.

## File di dati (contratto: non rompere questi campi)

Tutti sotto `https://fspena952-prog.github.io/osservatorio-mercati/data/`, aggiornati ogni 30 minuti.

- `quotes.json`: `{generatedAt, instruments:[...]}`. Ogni strumento: `id, name, group, unit` (`pt` prezzo/punti, `pct` rendimento in %, `bp` punti base), `dec, ccy, last, prev, chg` (per `pct` e `bp` in punti base), `chgPct` (solo `pt`), `asOf` (data AAAA-MM-GG), `time` (ISO, se in giornata), `intraday, status` (`ok`, `vecchio` = ultimo dato salvato, `assente`), `source, sourceUrl, chain` (fonti in ordine), `note, policy` (tassi ufficiali: `asOf` = data di entrata in vigore), `next` (`{value, from}` per un tasso già deciso ma non ancora in vigore), `errors`.
- `hist/<id>.json`: `{id, full, d:[["AAAA-MM-GG", valore], ...]}`, fino a 20 anni.
- `news.json`: `{checkedAt, sources:{nome:{ok,count,error}}, items:[{source, official, title, url, date, summary, tags, dateOnly?}]}`. `date` è ISO con ora oppure `null`; le fonti senza ora (FocusRisparmio, letta dalla pagina News perché non ha un feed RSS) hanno `dateOnly` (AAAA-MM-GG).
- `calendar.json`: `{source, sourceUrl, checkedAt, events:[{id, title, country, date (UTC ISO), period, actual, forecast, previous, unit, scale, importance (-1 bassa, 0 media, 1 alta), source}]}`.
- `briefing.json`: `{date, generatedAt, lines:[{kind (fatto|lettura|titolo|agenda), text, ids, links}], coverage}`.
- `status.json`: esito di ogni fonte e conteggi degli strumenti.
- `archivio.json` e `archivio/`: edizioni passate della Guida.

## Fonti (solo gratuite, scelta del proprietario)

Catena per ogni strumento: fonte primaria → riserve → ultimo dato salvato (status `vecchio`). Mai stimare o inventare numeri.

- Ufficiali: BCE Data API (DFR, €STR, cambi di riferimento), Fed di New York (Fed Funds: limite superiore, EFFR), Tesoro USA (curva nominale e reale), Bundesbank (Bund 10 anni), Cboe (VIX, SKEW, VVIX), STOXX (VSTOXX), FRED via API con chiave (spread OAS ICE BofA; chiave nel secret `FRED_API_KEY`, mai nel codice).
- Non ufficiali, etichettate come indicative: Yahoo Finance (indici, cambi, future, ETF, cripto, MOVE), CNBC (BTP 10 anni e spread BTP–Bund).
- Notizie: feed RSS pubblici (Wall Street Italia, Il Sole 24 Ore, Investing Italia, MarketWatch, CNBC, Fed, BCE, Banca d'Italia). Calendario: TradingView, riserva Forex Factory.

## Regole

- Non aggirare blocchi o limiti di un sito (403, accesso negato, endpoint interni, CAPTCHA). Se una fonte blocca, usa una riserva autorizzata o segnala il dato come non disponibile.
- Non usare fonti che vietano il riuso automatico (per esempio le pagine storiche di Investing.com).
- Ogni dato mostrato deve avere fonte e data visibili. Le interpretazioni vanno etichettate come «Lettura». Niente consigli di investimento.
- Le date e gli orari mostrati sono in ora italiana (Europe/Rome); i numeri seguono il formato italiano (virgola decimale).
- Non mettere chiavi, password o dati personali nel codice o nei file pubblicati.
- Mantieni il sito senza framework e senza passaggi di build; niente librerie esterne se non servono davvero.
- Per aggiungere uno strumento: una riga `inst(...)` in `scripts/collect.py` con la sua catena di fonti; il sito lo mostra da solo nel gruppo indicato.

## Identità visiva (non stravolgerla)

- Nome: OSSERVATORIO. Logo: anello avorio (la «O») con un traguardo in ottone che punta a una stella, come uno strumento d'osservazione. È disegnato in SVG dentro `index.html` e in `icon.svg`.
- Colori: notte `#0F1B2D` (testata e piede), ottone `#C9A468` su fondo scuro e `#8A6830` su fondo chiaro (accento, usato con parsimonia), avorio `#F3EEE4`, carta rosata `#FBF0E8` solo per la Guida (richiamo ai quotidiani economici), serie dei grafici `#1D3F70`. Rialzi e ribassi: verde `#0C7653`, rosso `#B3261E`. Tutti i colori sono variabili in `style.css`, con versione per il tema scuro.
- Caratteri, ospitati in `site/fonts/` (licenza OFL, nessuna chiamata a Google): Newsreader per titoli, Guida e grandi numeri; IBM Plex Sans (anche nella larghezza stretta) per dati, tabelle e comandi.
- Stile: filetti sottili invece di riquadri arrotondati e ombre; etichette in minuscolo, non in maiuscolo; niente nuovi colori o caratteri senza motivo.

## Come verificare una modifica

1. `python scripts/mock_run.py`: genera dati simulati in `site/data/` (solo per prova locale, mai da pubblicare); con `MOCK_FAIL=fred,stooq` simula fonti che non rispondono.
2. Servi `site/` in locale (`python -m http.server` dentro `site/`) e controlla tutte le sezioni da desktop e da telefono.
3. Dopo il push controlla il registro del job «Raccolta dati» su GitHub Actions: stampa gli strumenti non aggiornati, l'esito di ogni fonte, la Guida e le quotazioni.
