# Modules

Each entry lists responsibilities, interface, boundaries and security controls. Code paths are relative to
the repository root.

## Platform modules

| Module | Path | Responsibilities | Must not |
|---|---|---|---|
| core | `core/` | Settings, canonical interface objects, errors, money, database primitives, row-level security setup | Contain business logic or call external systems |
| validation | `modules/validation` | Strict and lenient schemas, text cleaning, symbol checks, untrusted CSV parsing | Repair data |
| logging | `modules/logging` | Structured JSON logs with sanitization; append-only audit events | Record credentials, personal data or document text |
| integration | `modules/integration` | ECB, SEC and demonstration connectors; HTTP with allow-list and SSRF guard; Anthropic model adapter; SMTP | Pass unvalidated responses onward |
| processing | `modules/processing` | Series statistics, indicators, fundamentals and ratios, portfolio accounting and TWR, scenarios, backtests, Monte Carlo | Read or write storage; return a figure without its inputs |
| analysis | `modules/analysis` | Tool registry, budgets, model loop, evidence ledger, claim verifier | Call external systems directly; originate figures |

## Product modules

### Markets (`modules/markets`)
Charts with interval, range and indicator overlays; watchlists with pinning and sharing; alert rules and
notifications (above, below, a daily move, or crosses above or below once, for example when a curve inverts); screener; yield curves (`GET /markets/curves?date=`: each curve on a day as known at its end, 1 month and 1 year earlier, and the 10-year minus 2-year spread from the financial engine; the spreads are also stored series `UST10Y2Y`, `UST10Y3M` and `EUR10Y2Y`, recomputed after each yield import, so they chart and alert like any instrument); macro comparison (`GET /markets/macro?date=` and `/markets/macro/{indicator}?area=&years=`: inflation, unemployment and GDP growth of 16 economies from Eurostat and the OECD, with changes in percentage points; a past date shows the periods published by then, in the figures as first loaded, so earlier revisions are included); futures positioning and the calendar with Treasury auctions (below); correlations; saved workspaces. Every chart carries provenance.

#### Calendar and Treasury auctions (`modules/markets/calendar.py`)
`GET /markets/calendar?days_back=&days_ahead=&kind=&region=&major=` lists, oldest first, interest rate decisions of the
Fed and the ECB (`policy`), releases of U.S. and euro area statistics (`release`), U.S. Treasury auctions (`auction`) and
filings of tracked companies (`filing`). `GET /markets/auctions?days=` gives the auction results of the last days and
`GET /markets/auctions/{security}?years=` every auction of one kind of security, such as `note-10y`, since 2010.

- **Seven publishers, seven datasets:** one that is down or changes its page does not hide the others. The page names
  the ones that are not up to date, and how far ahead each has published its dates.
- **Dates that move:** each import names every future event of its publisher. A stored one that is no longer named is
  deleted, so a release that was moved or called off does not stay on its old day. Past events stay.
- **Names that change:** the connectors look for releases by name. When a major one is no longer found, the run fails
  and the stored calendar stays, instead of the release vanishing in silence.
- **Times** are stored in UTC from the publisher's own zone, and shown in the reader's. An auction whose closing time is
  not announced yet carries `usual_time`, and the page marks it with `~`.
- **Latest value:** the next release of a figure AUREX stores shows its last value: euro area and U.S. inflation,
  unemployment and GDP growth, and the ECB's deposit facility rate.
- **Comparing auctions:** bid-to-cover and the share of indirect bidders stand against the average of the six auctions
  before of the same kind of security. A reopened 10-year note, with 9 years and 10 or 11 months left, counts as a
  10-year note; bills go by the weeks they have left. Cash management bills have no average: their terms differ.
- **Shares of bidders** are of what competitive bidders got. They are left out when they do not add up.

Reminders before events (`POST /markets/alerts/events`; they share the list, the plan limit and the notifications of
the other alerts):
- A reminder names a topic of `GET /markets/calendar/topics` (one release, one decision, the auctions of one security,
  or every major event) and how long before to tell its owner, from 5 minutes to 7 days.
- The worker looks every 30 seconds, in a thread of its own, so that a long import holds nothing back. Events at one
  moment make one notification. An event that is already nearer than the notice is told at once.
- A rule remembers what it told and for which time. An event that moves is told again, marked as a new time.
- When two rules of one member with the same notice find the same event, only the wider one is reported.
- Times in the message are in the time zone of the browser that set the reminder.

#### Futures positioning (`modules/markets/positioning.py`)
`GET /markets/positioning?date=` gives, for 32 futures markets, the last CFTC report published by a day: long and
short contracts of large speculators (the CFTC's non-commercial traders), their net position, its share of open
interest, its change over one and four weeks, and the net positions of hedgers (commercial traders) and small traders.
`GET /markets/positioning/{market}?years=&date=` gives the history for the chart.

- **Range:** `level` places the share of open interest between its lowest (0) and highest (100) value of the last three
  years. It uses the lowest and highest report only, so it does not depend on how often reports come. A market with less
  than a year of reports has no level.
- **Suspect reports:** a report whose two sides do not add up to the open interest is marked `suspect`. Its reported
  figures are shown; the net position of small traders, which follows from the balance of both sides, is left out.
- **Corrections:** a correction is a new version, known from the day AUREX read it. `published` stays the time the
  report first came out.
- **Rhythm:** a report described a Tuesday and came out on Friday until December 2026. Since then there are two a week.
  Days come from the reports, and the page shows both the day and the publication.
- **Stored series:** the net position is an instrument (`COT.EUR`, `COT.GOLD`), so it charts, alerts and answers
  questions like any other. It is a count, not a price: portfolios, backtests, simulations, correlations and the
  screener refuse or skip it.

### Intelligence (`modules/intelligence`)
Questions are stored as answer records and run by the worker. Six agents with allow-listed tools; the
offline evidence engine or the model engine writes; the verifier checks every statement. Also document
search and upload (screened), company fundamentals, and theses monitored after each import.

Company comparison (`GET /intelligence/companies/compare?basis=&date=`, history of one figure at
`/compare/{metric}?company=&years=`) is computed on each request from the facts filed by the chosen day:
- `latest` is the last 12 months: the last fiscal year, plus the part of the next one reported so far, less the
  same part of the year before. Each of the three must be reported under one concept. `annual` is the last
  fiscal year. Earnings per share and 3-year growth exist only for fiscal years.
- 12-month totals that a company gives in its 10-Q are not fiscal years. A year that ends in the first days of
  January carries the number of the year before.
- A sum without one of its reported parts, a ratio to negative equity and growth from a loss or across a missing
  year are gaps, never estimates.
- Figures repeated in proxy and information statements (schedules 14A and 14C) are not used.

Insider transactions (`GET /intelligence/insiders?days=&date=`, one company at `/companies/{id}/insiders`):
- A trade counts from the day it was filed. Parts of one trade in a filing are added up at their average price.
- Totals hold purchases (code P) and sales (code S) only. Awards, exercises, tax withholding and gifts are apart.
- A line of an amended form (4/A) is listed but not added, because the form does not say which line it corrects. A
  block that related owners report separately counts once. A trade without a price leaves its total empty.
- `covered_since` is the first day from which every filing was read. Owners' addresses are not stored.
- The Research and Earnings agents read the same trades (tool `insider_trades`): totals, the largest buyers and
  sellers and the latest trades of one company, or the tracked companies with the most. A company whose filings are
  not read, or whose data is not cleared for the engine in use, is reported as a gap, never as one without trades.

Company filings by event (`GET /intelligence/filings?topic=&days=&date=`, one company at `/companies/{id}/filings`):
- `core/filings.py` gives each form, and each item of a Form 8-K, a topic and a plain description. A Form 8-K has the
  topics of its items. Forms that are not listed there, such as a bank's prospectuses of structured notes, are not
  stored. AUREX does not read what the company says about the event.
- A filing counts from the day it was filed. `covered_since` is the first day from which every filing was read: the SEC
  lists about 1,000 recent filings of a company, which is ten years for most and one for a large bank.
- Large owners come from Schedules 13D and 13G about the company (file number 005-). The forms carry the owner and the
  stake as data since December 2024. An older form is listed without its owner, and an owner whose last form is older
  is not in the table. An owner that falls below 5% says so once; later holdings are unknown.
- Members of a group each report the same shares, so the largest stake in a form counts. Stakes of one owner in
  several classes of shares are shown one by one and not compared with the report before.
- `results.a_year_ago` is the day, last year, of the results published at this time of the year. It is a fact about last
  year, not a forecast: companies announce the next day themselves, and that day is not in the data.
- The Research and Earnings agents read the same filings (tool `company_filings`): about one topic or one item of Form
  8-K, in one company or in every tracked one. A company whose filings are not read is reported as a gap.

Questions about the calendar: the Research and Macro agents read the next events (tool `upcoming_events`) and the last
auctions, with demand against the six before (tool `auction_results`). `modules/intelligence/calendar_terms.py` says
which words name which event and when "next week" is. Each event without an announced date is reported as a gap.

Alerts on insider trades (`POST /markets/alerts/insiders`; they share the list, the plan limit and the notifications
of the other alerts, and Markets evaluates them after each import):
- A rule watches purchases or sales, in one company or in every tracked one, from a least value in USD. The value is
  that of the counted trades in one filing. Trades under a plan can be left out.
- New filings about one company make one notification per rule; two rules of one member that find the same filings
  make one. Each filing is checked once
  (`insider_filings.alerts_checked_at`), in the transaction that stores the notifications.
- A rule sees filings imported after it was set and filed in the last 14 days, so the first import of a company does
  not report a year of trades. A rule about every company leaves out the demonstration ones.
- A trade without a price has no value to compare, so it answers only to a rule of any amount.

Alerts on company filings (`POST /markets/alerts/filings`, `modules/markets/filing_alerts.py`) name a topic, or `any`, in
one company or in every tracked one. Otherwise they follow the same rules: one notification per rule and company, each
filing once per member, only filings of the last 14 days imported after the rule was set.

### Portfolio (`modules/portfolio`)
Virtual portfolios and transactions (manual or CSV), average-cost accounting, valuation in a base currency
with ECB rates, time-weighted return, benchmark, exposures, concentration, limits, scenarios.

### Quant (`modules/quant`)
Declarative strategies (buy and hold, moving-average crossover, momentum, RSI reversion) backtested on
point-in-time data with explicit costs and latency; variants counted per strategy and instrument; seeded
Monte Carlo on instruments or portfolios. Runs are stored with their data cut-off for reproduction.

### Graph (`modules/graph`)
Nodes and typed links with source, method, confidence and review status; curated macro transmission links;
company exposures taken from filings with the passage as evidence; statistical co-movement estimates with
window and standard error; scenario paths with weakest-link confidence; proposals and review.

### DataLab (`modules/datalab`)
License register, dataset catalog, ingestion runs with quality summaries, the canonical store with
versioned observations and facts, and the access interface that enforces licenses per channel.
