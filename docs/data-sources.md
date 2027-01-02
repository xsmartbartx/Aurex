# Data sources and licenses

Terms checked on 2026-11-10. The license register (`modules/datalab/catalog.py`, visible in DataLab →
License register) is the source of truth the system enforces.

| Dataset | Provider | Content | Freshness | License class | Uses permitted |
|---|---|---|---|---|---|
| `demo` | AUREX | Ten fictional companies, an index, generated prices, fundamentals and reports | demonstration | demonstration | all |
| `ecb-fx` | European Central Bank | Euro reference exchange rates (about 30 currencies) since 2010 | end of day | public | all, with attribution |
| `ecb-rates` | European Central Bank | Deposit, refinancing and marginal lending rates, €STR, AAA yields 2Y and 10Y | end of day | public | all, with attribution |
| `ecb-macro` | European Central Bank | Real GDP growth; HICP inflation (ICP dataset ends 2025-12) | historical | public | all, with attribution |
| `eurostat-macro` | Eurostat | HICP inflation, unemployment rate and real GDP growth for the euro area (EA21), the EU and Germany, France, Italy, Spain, the Netherlands and Poland, since 2000 | historical | public | all, with attribution |
| `oecd-macro` | OECD | CPI inflation, unemployment rate and real GDP growth for the United States, the United Kingdom, Japan, Canada, Switzerland (no monthly unemployment rate), Sweden, Norway and South Korea, since 2000 | historical | public | all, with attribution |
| `us-treasury-yields` | U.S. Department of the Treasury | Daily par yields, 1 month to 30 years (11 maturities), since 1990 | end of day | public | all, with attribution |
| `curve-spreads` | AUREX calculation | 10Y-2Y and 10Y-3M U.S. Treasury spreads, 10Y-2Y euro area AAA spread, recomputed after each yield import | end of day | public | all, with attribution |
| `cftc-positions` | U.S. CFTC | Commitments of Traders, futures only: long and short positions of large speculators and hedgers, and open interest, in 32 markets since 2001 | delayed | public | all, with attribution |
| `us-treasury-auctions` | U.S. Department of the Treasury | Auctions of bills, notes, bonds, TIPS and floating rate notes: planned ones, and results since 2010 (rate, demand, who bought) | delayed, read hourly | public | all, with attribution |
| `fed-calendar` | Federal Reserve Board | FOMC decisions and minutes, Beige Book, appearances of the Chair, industrial production, consumer credit | delayed | public | all, with attribution |
| `bea-calendar` | U.S. Bureau of Economic Analysis | Release dates of GDP, personal income with PCE prices, and trade | delayed | public | all, with attribution |
| `census-calendar` | U.S. Census Bureau | Release dates of retail sales, durable goods, housing and inventories | delayed | public | all, with attribution |
| `bls-calendar` | U.S. Office of Management and Budget | Release dates of the jobs report, consumer and producer prices and labor costs, for 2027 | yearly schedule | public | all, with attribution |
| `ecb-calendar` | European Central Bank | Interest rate decisions of the Governing Council | delayed | public | titles, dates and links only |
| `eurostat-calendar` | Eurostat | Release dates of euro area inflation, unemployment, GDP, production and trade | delayed | public | all, with attribution |
| `ecb-press` | European Central Bank | Titles and links of press releases, speeches and interviews | delayed | public | titles and links only |
| `sec-index` | U.S. SEC (EDGAR) | Companies with tickers | historical | public | all |
| `sec-companies` | U.S. SEC (EDGAR) | Filings (10-K, 10-Q, 8-K, 20-F) and XBRL facts for tracked companies | delayed | public | all |
| `sec-insiders` | U.S. SEC (EDGAR) | Purchases, sales and other share transactions of directors, officers and 10% owners (Form 4, Table I) for tracked companies, from one year before the first import | delayed | public | all |
| `sec-filings` | U.S. SEC (EDGAR) | Form, date and event items of what tracked companies file, and the owners and stakes in Schedules 13D and 13G, up to three years back | delayed | public | all |
| `uploads-*` | The customer | Documents uploaded by one organization | historical | tenant private | not sent to external models |

## Obligations

- **ECB:** cite the source; do not modify statistics; derived values are labeled as AUREX calculations.
  Third-party data inside ECB datasets is excluded from reuse.
- **Eurostat:** cite the source; do not modify statistics. Reuse, including commercial, is free under
  Commission Decision 2011/833/EU (CC BY 4.0). Values Eurostat flags as estimated, provisional or a Eurostat
  estimate (`e`, `p`, `s`) are stored as `estimated`, and low reliability (`u`) as `suspect`.
- **OECD:** CC BY 4.0 since 1 July 2024, commercial reuse included (terms confirmed by the owner in December 2026).
  Cite as `OECD (year), (dataset name), (data source) DOI or URL (accessed on (date))`; AUREX fills in the year and
  the date from the last import. Mark adaptations and state that they are not an official view of the OECD or its
  member countries. Do not use the OECD logo. Third-party content is excluded: the descriptions of the four datasets
  name no such restriction (checked 2026-12-21); check them again before adding another one.
  Consumer prices are read from the COICOP 2018 flow first and the older flow second, because countries move
  between them one by one. Status `E`, `F`, `I` and `P` is stored as `estimated`, `U` and `V` as `suspect`.
- **U.S. Treasury:** a work of the U.S. Government, in the public domain; the source is cited. Maturities
  appear only for the years they were issued (no 20-year in 1987-1993, no 30-year in 2002-2006).
- **CFTC:** government information in the public domain; the CFTC asks to be acknowledged. Do not use its seal or
  suggest that it endorses AUREX. Both sides of a report must equal the open interest; a report where they do not is
  stored as `suspect`. The market codes are in `CFTC_CONTRACTS` in the catalog. Read the history of a code before
  adding it: the size of the contract may have changed (terms and codes checked on 2026-12-31).
- **Calendars and auctions** (terms and formats checked on 2027-01-02): the Federal Reserve Board, the BEA and the
  Census Bureau ask to be cited; TreasuryDirect is a work of the U.S. Government in the public domain. The times of
  FOMC decisions (2 p.m. Eastern), ECB decisions (14:15 in Frankfurt), Euro indicators (11:00) and BLS releases
  (8:30 a.m. Eastern) are the usual ones; the publishers' calendars give the day only.
- **U.S. Bureau of Labor Statistics:** bls.gov refuses automated clients, and AUREX respects that: it sends no request
  there. The dates are copied by hand from the yearly "Schedule of Release Dates for Principal Federal Economic
  Indicators" of the Office of Management and Budget (`BLS_RELEASES` in the catalog). A later change of a date is not in
  it, and the page says so. See [operations](operations.md#yearly-release-schedule) for the next year.
- **AUREX calculations** (`curve-spreads`): differences of two stored yields on days both exist, labeled as
  AUREX calculations that cite the Treasury and the ECB. A spread is known once both of its yields are known.
- **SEC:** at most 10 requests per second (the connector paces at 4); automated clients send a
  User-Agent naming the operator and a contact (`AUREX_SEC_USER_AGENT`). Without it the SEC datasets
  stay "not configured" and make no requests.
  A company that reorganizes under a new holding company files under a new number (CIK), and the history stays
  under the former one. The pair goes into `successors` of `sec-companies` in the catalog, after its Form 8-K12B
  has been read. The next import joins them: the company keeps its record and links, takes the new number, name
  and ticker, and has the filings and figures of both. Since 2026-07-01: Exxon Mobil Corp, now ExxonMobil Holdings
  Corp.
- **Commercial price data** (for example Financial Modeling Prep) requires a display and redistribution
  agreement before more than one person sees it. Add such a dataset with its own license record, a
  `licensed` data class, and the delay and channel flags from the contract; only Enterprise tenants hold
  the `data.licensed` entitlement.

## Publication times

Point-in-time reads use `known_at`. Where the provider states no publication time a conservative estimate
is used: daily ECB series +36 hours, monthly +35 days, quarterly +50 days; Eurostat monthly +60 days and
quarterly +100 days (later than its usual releases: HICP about 17 days after the month, unemployment about 30,
GDP 45 to 65 days after the quarter); OECD prices +60 days, unemployment +90 days (the United Kingdom
publishes about 75 days after the month) and GDP +100 days. ECB reference rates are known
at 15:00 UTC on their day, U.S. Treasury yields at 23:00 UTC (published by 6 p.m. Eastern time). CFTC
reports carry the time the CFTC wrote them to its database, which is their publication, from September
2022, delays included. Older ones are estimated at six days after their day (they came out after three, or
six in a week with a holiday), and the reports held back by the shutdowns of 2013 and 2018-2019 at the
dates the CFTC announced (for four reports of October 2013 it announced only the week, so they count from
the day its archive says they were updated). An estimate is never later than the moment AUREX stores the value, so a value fetched on its
own day counts as known from then. Revisions, and changes of a value's status, are stored as new versions
with the time they were seen.
