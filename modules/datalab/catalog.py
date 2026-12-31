"""License register and dataset catalog shipped with the build. Seeding is idempotent.

Terms were checked on 2026-11-10 (docs/data-sources.md). A dataset cannot exist without a license record.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.datalab.models import Dataset, LicenseRecord

# Config keys that list what a dataset loads. A new release replaces them in existing datasets, so a series
# added to the catalog is loaded after the next deployment.
CATALOG_OWNED = ("series", "areas", "indicators", "tenors", "spreads", "contracts", "successors")

# Connectors that import one company at a time, and the job that does it.
PER_COMPANY = {"sec_company": "ingest.company", "sec_insiders": "ingest.insiders"}

# A company that reorganized under a new holding company files under a new number. Both are one company here, with
# the history of the former registrant. Add a pair only after reading the Form 8-K12B.
SUCCESSORS = {"0000034088": "0002115436"}  # Exxon Mobil Corp -> ExxonMobil Holdings Corp, 2026-07-01

# Futures markets of the Commitments of Traders report. ``start`` leaves out years when the same market code had
# another contract size (VIX) or almost no trading (Russell 2000, listed elsewhere from 2008 to 2017).
CFTC_CONTRACTS: list[dict[str, Any]] = [
    {"key": "EUR", "market": "099741", "name": "Euro", "group": "currencies", "size": "EUR 125,000"},
    {"key": "JPY", "market": "097741", "name": "Japanese yen", "group": "currencies", "size": "JPY 12,500,000"},
    {"key": "GBP", "market": "096742", "name": "British pound", "group": "currencies", "size": "GBP 62,500"},
    {"key": "CHF", "market": "092741", "name": "Swiss franc", "group": "currencies", "size": "CHF 125,000"},
    {"key": "CAD", "market": "090741", "name": "Canadian dollar", "group": "currencies", "size": "CAD 100,000"},
    {"key": "AUD", "market": "232741", "name": "Australian dollar", "group": "currencies", "size": "AUD 100,000"},
    {"key": "MXN", "market": "095741", "name": "Mexican peso", "group": "currencies", "size": "MXN 500,000"},
    {
        "key": "USDX",
        "market": "098662",
        "name": "U.S. dollar index",
        "group": "currencies",
        "size": "USD 1,000 x index",
    },
    {"key": "SP500", "market": "13874A", "name": "E-mini S&P 500", "group": "indices", "size": "USD 50 x index"},
    {"key": "NASDAQ", "market": "209742", "name": "E-mini Nasdaq-100", "group": "indices", "size": "USD 20 x index"},
    {
        "key": "RUSSELL",
        "market": "239742",
        "name": "E-mini Russell 2000",
        "group": "indices",
        "size": "USD 50 x index",
        "start": "2017-08-15",
    },
    {
        "key": "VIX",
        "market": "1170E1",
        "name": "VIX",
        "group": "indices",
        "size": "USD 1,000 x index",
        "start": "2009-06-02",
    },
    {"key": "SOFR", "market": "134741", "name": "3-month SOFR", "group": "rates", "size": "USD 2,500 x index"},
    {"key": "UST2Y", "market": "042601", "name": "2-year Treasury note", "group": "rates", "size": "USD 200,000"},
    {"key": "UST5Y", "market": "044601", "name": "5-year Treasury note", "group": "rates", "size": "USD 100,000"},
    {"key": "UST10Y", "market": "043602", "name": "10-year Treasury note", "group": "rates", "size": "USD 100,000"},
    {"key": "USTBOND", "market": "020601", "name": "Treasury bond", "group": "rates", "size": "USD 100,000"},
    {"key": "USTULTRA", "market": "020604", "name": "Ultra Treasury bond", "group": "rates", "size": "USD 100,000"},
    {"key": "WTI", "market": "067651", "name": "WTI crude oil", "group": "energy", "size": "1,000 barrels"},
    {"key": "NATGAS", "market": "023651", "name": "Natural gas", "group": "energy", "size": "10,000 MMBtu"},
    {"key": "GASOLINE", "market": "111659", "name": "RBOB gasoline", "group": "energy", "size": "42,000 gallons"},
    {"key": "GOLD", "market": "088691", "name": "Gold", "group": "metals", "size": "100 troy oz"},
    {"key": "SILVER", "market": "084691", "name": "Silver", "group": "metals", "size": "5,000 troy oz"},
    {"key": "COPPER", "market": "085692", "name": "Copper", "group": "metals", "size": "25,000 lb"},
    {"key": "PLATINUM", "market": "076651", "name": "Platinum", "group": "metals", "size": "50 troy oz"},
    {"key": "CORN", "market": "002602", "name": "Corn", "group": "agriculture", "size": "5,000 bushels"},
    {"key": "SOYBEANS", "market": "005602", "name": "Soybeans", "group": "agriculture", "size": "5,000 bushels"},
    {"key": "WHEAT", "market": "001602", "name": "Wheat (SRW)", "group": "agriculture", "size": "5,000 bushels"},
    {"key": "SUGAR", "market": "080732", "name": "Sugar No. 11", "group": "agriculture", "size": "112,000 lb"},
    {"key": "COFFEE", "market": "083731", "name": "Coffee C", "group": "agriculture", "size": "37,500 lb"},
    {"key": "CATTLE", "market": "057642", "name": "Live cattle", "group": "agriculture", "size": "40,000 lb"},
    {"key": "BTC", "market": "133741", "name": "Bitcoin", "group": "crypto", "size": "5 bitcoin"},
]

_OPEN = {
    "allow_display": True,
    "allow_export": True,
    "allow_api": True,
    "allow_derived": True,
    "allow_model_external": True,
    "allow_model_local": True,
}

LICENSES: list[dict[str, Any]] = [
    {
        "code": "ecb-statistics",
        "provider": "European Central Bank",
        "data_class": "public",
        "terms_url": "https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/"
        "usage_policy.en.html",
        "attribution": "Source: European Central Bank, ECB Data Portal. Statistics are shown unmodified; "
        "derived values are AUREX calculations.",
        "notes": "Free reuse for commercial and non-commercial purposes with citation. Third-party data "
        "inside ECB datasets is excluded. Figures are revised.",
        **_OPEN,
    },
    {
        "code": "ecb-website",
        "provider": "European Central Bank",
        "data_class": "public",
        "terms_url": "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html",
        "attribution": "Source: European Central Bank. Titles and links only; the text is read on ecb.europa.eu.",
        "notes": "Only titles, dates and links are stored.",
        **_OPEN,
    },
    {
        "code": "eurostat",
        "provider": "Eurostat",
        "data_class": "public",
        "terms_url": "https://ec.europa.eu/eurostat/about-us/policies/copyright",
        "attribution": "Source: Eurostat. Statistics are shown unmodified; derived values are AUREX calculations.",
        "notes": "Free reuse for commercial and non-commercial purposes with citation (Commission Decision "
        "2011/833/EU, CC BY 4.0). Figures are revised.",
        **_OPEN,
    },
    {
        "code": "oecd",
        "provider": "OECD",
        "data_class": "public",
        "terms_url": "https://www.oecd.org/en/about/terms-conditions.html",
        # The OECD asks for: OECD (year), (dataset name), (data source) DOI or URL (accessed on (date)).
        "attribution": 'OECD ({year}), "Consumer price indices (CPIs, HICPs), COICOP 2018", "Consumer price indices '
        '(CPIs, HICPs), COICOP 1999", "Monthly unemployment rates", "Quarterly real GDP growth - OECD countries", OECD '
        "Data Explorer, https://data-explorer.oecd.org (accessed on {accessed}), CC BY 4.0. Adapted by AUREX; not an "
        "official view of the OECD or its member countries.",
        "notes": "Reuse, including commercial, with citation in the OECD's format, adaptations marked as such and no "
        "use of the OECD logo (CC BY 4.0). Third-party content is excluded. Figures are revised.",
        **_OPEN,
    },
    {
        "code": "us-treasury",
        "provider": "U.S. Department of the Treasury",
        "data_class": "public",
        "terms_url": "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics",
        "attribution": "Source: U.S. Department of the Treasury, daily Treasury par yield curve rates.",
        "notes": "A work of the U.S. Government, in the public domain (17 U.S.C. 105). Rates are shown unmodified.",
        **_OPEN,
    },
    {
        "code": "cftc",
        "provider": "U.S. Commodity Futures Trading Commission",
        "data_class": "public",
        "terms_url": "https://www.cftc.gov/WebPolicy/index.htm",
        "attribution": "Source: U.S. Commodity Futures Trading Commission, Commitments of Traders (futures only).",
        "notes": "Government information in the public domain. The CFTC asks to be acknowledged; its seal is not used "
        "and it does not endorse AUREX.",
        **_OPEN,
    },
    {
        "code": "aurex-calculated",
        "provider": "AUREX",
        "data_class": "public",
        "attribution": "AUREX calculation from public data: U.S. Department of the Treasury and European Central "
        "Bank yields.",
        "notes": "Derived from public-domain and freely reusable statistics; the inputs' attribution travels with "
        "the series.",
        **_OPEN,
    },
    {
        "code": "sec-edgar",
        "provider": "U.S. Securities and Exchange Commission",
        "data_class": "public",
        "terms_url": "https://www.sec.gov/os/accessing-edgar-data",
        "attribution": "Source: U.S. Securities and Exchange Commission, EDGAR.",
        "notes": "Public filings. At most 10 requests per second; the operator declares a contact in the User-Agent.",
        **_OPEN,
    },
    {
        "code": "aurex-demo",
        "provider": "AUREX",
        "data_class": "demonstration",
        "attribution": "Demonstration data generated by AUREX. Fictional companies; not market data.",
        "notes": "Synthetic. Safe for every channel.",
        **_OPEN,
    },
    {
        "code": "tenant-supplied",
        "provider": "Customer",
        "data_class": "tenant_private",
        "attribution": "Supplied by your organization.",
        "notes": "Private to the supplying tenant. Not sent to external model providers unless the tenant "
        "policy allows it.",
        "allow_display": True,
        "allow_export": True,
        "allow_api": True,
        "allow_derived": True,
        "allow_model_external": False,
        "allow_model_local": True,
    },
]

_RATES = [
    ("FM", "D.U2.EUR.4F.KR.DFR.LEV", "ECB:DFR", "ECBDFR", "ECB deposit facility rate", "rate", "percent", "D"),
    ("FM", "D.U2.EUR.4F.KR.MRR_FR.LEV", "ECB:MRR", "ECBMRR", "ECB main refinancing rate", "rate", "percent", "D"),
    (
        "FM",
        "D.U2.EUR.4F.KR.MLFR.LEV",
        "ECB:MLF",
        "ECBMLF",
        "ECB marginal lending facility rate",
        "rate",
        "percent",
        "D",
    ),
    ("EST", "B.EU000A2X2A25.WT", "ECB:ESTR", "ESTR", "Euro short-term rate (€STR)", "rate", "percent", "B"),
    (
        "YC",
        "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
        "ECB:YC10Y",
        "EUR10Y",
        "Euro area AAA government yield, 10-year spot",
        "yield",
        "percent",
        "B",
    ),
    (
        "YC",
        "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y",
        "ECB:YC2Y",
        "EUR2Y",
        "Euro area AAA government yield, 2-year spot",
        "yield",
        "percent",
        "B",
    ),
    *[
        (
            "YC",
            f"B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{tenor}",
            f"ECB:YC{tenor}",
            f"EUR{tenor}",
            f"Euro area AAA government yield, {label} spot",
            "yield",
            "percent",
            "B",
        )
        for tenor, label in (
            ("3M", "3-month"),
            ("6M", "6-month"),
            ("1Y", "1-year"),
            ("3Y", "3-year"),
            ("5Y", "5-year"),
            ("7Y", "7-year"),
            ("20Y", "20-year"),
            ("30Y", "30-year"),
        )
    ],
]
_MACRO = [
    (
        "MNA",
        "Q.Y.I9.W2.S1.S1.B.B1GQ._Z._Z._Z.EUR.LR.GY",
        "ECB:GDP_YOY",
        "EAGDP",
        "Euro area real GDP, annual growth",
        "macro",
        "percent",
        "Q",
    ),
    (
        "ICP",
        "M.U2.N.000000.4.ANR",
        "ECB:HICP_YOY",
        "EAHICP",
        "Euro area HICP inflation, annual rate (ICP dataset, ends 2025-12)",
        "macro",
        "percent",
        "M",
    ),
]

# Eurostat areas: geo code -> symbol prefix and name. The euro area is EA21 (Bulgaria joined on 2026-01-01);
# Eurostat back-calculates it for the whole history.
_EUROSTAT_AREAS = {
    "EA21": ["EA", "Euro area"],
    "EU27_2020": ["EU", "European Union"],
    "DE": ["DE", "Germany"],
    "FR": ["FR", "France"],
    "IT": ["IT", "Italy"],
    "ES": ["ES", "Spain"],
    "NL": ["NL", "Netherlands"],
    "PL": ["PL", "Poland"],
}
_EUROSTAT_INDICATORS = [
    {
        "dataset": "prc_hicp_minr",
        "dimensions": "M.RCH_A.TOTAL",
        "code": "HICP",
        "symbol": "HICP",
        "name": "{area} HICP inflation, annual rate",
        "unit": "percent",
        "frequency": "M",
    },
    {
        "dataset": "une_rt_m",
        "dimensions": "M.SA.TOTAL.PC_ACT.T",
        "code": "UNEMP",
        "symbol": "UNEMP",
        "name": "{area} unemployment rate, seasonally adjusted",
        "unit": "percent",
        "frequency": "M",
    },
    {
        "dataset": "namq_10_gdp",
        "dimensions": "Q.CLV_PCH_SM.SCA.B1GQ",
        "code": "GDP",
        "symbol": "GDP",
        "name": "{area} real GDP, annual growth",
        "unit": "percent",
        "frequency": "Q",
    },
]

# OECD economies: area code -> symbol prefix and name. European Union members come from Eurostat, except Sweden,
# which the Eurostat dataset does not load.
_OECD_AREAS = {
    "USA": ["US", "United States"],
    "GBR": ["UK", "United Kingdom"],
    "JPN": ["JP", "Japan"],
    "CAN": ["CA", "Canada"],
    "CHE": ["CH", "Switzerland"],
    "SWE": ["SE", "Sweden"],
    "NOR": ["NO", "Norway"],
    "KOR": ["KR", "South Korea"],
}
_OECD_INDICATORS = [
    {
        # Countries move from the older classification to COICOP 2018 one by one; the older flow then stops.
        "flows": [
            "OECD.SDD.TPS,DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL,1.0",
            "OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0",
        ],
        "dimensions": "{areas}.M.N.CPI.PA._T.N.GY",
        "lag_days": 60,
        "code": "CPI",
        "symbol": "CPI",
        "name": "{area} CPI inflation, annual rate",
        "unit": "percent",
        "frequency": "M",
    },
    {
        "flows": ["OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0"],
        "dimensions": "{areas}..._Z.Y._T.Y_GE15..M",
        "except": ["CHE"],  # Switzerland has no monthly rate on this definition
        "lag_days": 90,  # the United Kingdom publishes a three-month average about 75 days after its middle month
        "code": "UNEMP",
        "symbol": "UNEMP",
        "name": "{area} unemployment rate, seasonally adjusted",
        "unit": "percent",
        "frequency": "M",
    },
    {
        "flows": ["OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,1.1"],
        "dimensions": "Q..{areas}.S1..B1GQ......GY.",
        "lag_days": 100,
        "code": "GDP",
        "symbol": "GDP",
        "name": "{area} real GDP, annual growth",
        "unit": "percent",
        "frequency": "Q",
    },
]


def _series(rows: list[tuple]) -> list[dict[str, str]]:
    keys = ("flow", "key", "code", "symbol", "name", "kind", "unit", "frequency")
    return [dict(zip(keys, row, strict=True)) for row in rows]


DATASETS: list[dict[str, Any]] = [
    {
        "code": "demo",
        "name": "AUREX demonstration market",
        "provider": "AUREX",
        "connector": "demo",
        "license": "aurex-demo",
        "freshness_class": "demonstration",
        "interval_minutes": 720,
        "stale_after_minutes": 4320,
        "description": "Fictional companies with generated prices, fundamentals and reports for trying every "
        "module without a data contract.",
    },
    {
        "code": "ecb-fx",
        "name": "Euro foreign exchange reference rates",
        "provider": "European Central Bank",
        "connector": "ecb_fx",
        "license": "ecb-statistics",
        "freshness_class": "end_of_day",
        "interval_minutes": 360,
        "stale_after_minutes": 7200,
        "config": {"start": "2010-01-01"},
        "description": "Daily reference rates against the euro, published around 16:00 CET on TARGET days.",
    },
    {
        "code": "ecb-rates",
        "name": "Euro area interest rates and yields",
        "provider": "European Central Bank",
        "connector": "ecb_series",
        "license": "ecb-statistics",
        "freshness_class": "end_of_day",
        "interval_minutes": 720,
        "stale_after_minutes": 7200,
        "config": {"start": "2005-01-01", "series": _series(_RATES)},
        "description": "Key ECB interest rates, the euro short-term rate and AAA government yield curve points.",
    },
    {
        "code": "ecb-macro",
        "name": "Euro area macroeconomic indicators",
        "provider": "European Central Bank",
        "connector": "ecb_series",
        "license": "ecb-statistics",
        "freshness_class": "historical",
        "interval_minutes": 1440,
        "stale_after_minutes": 60 * 24 * 14,
        "config": {"start": "2000-01-01", "overlap_days": 800, "series": _series(_MACRO)},
        "description": "Quarterly and monthly indicators. Figures are revised; every revision is kept.",
    },
    {
        "code": "us-treasury-yields",
        "name": "U.S. Treasury yield curve",
        "provider": "U.S. Department of the Treasury",
        "connector": "treasury_yields",
        "license": "us-treasury",
        "freshness_class": "end_of_day",
        "interval_minutes": 720,
        "stale_after_minutes": 7200,
        "config": {
            "overlap_days": 14,
            "tenors": {
                "1 Mo": "1M",
                "3 Mo": "3M",
                "6 Mo": "6M",
                "1 Yr": "1Y",
                "2 Yr": "2Y",
                "3 Yr": "3Y",
                "5 Yr": "5Y",
                "7 Yr": "7Y",
                "10 Yr": "10Y",
                "20 Yr": "20Y",
                "30 Yr": "30Y",
            },
        },
        "description": "Daily par yields of U.S. Treasury securities from 1 month to 30 years, since 1990.",
    },
    {
        "code": "curve-spreads",
        "name": "Yield curve spreads",
        "provider": "AUREX",
        "connector": "curve_spreads",
        "license": "aurex-calculated",
        "freshness_class": "end_of_day",
        "interval_minutes": 720,
        "stale_after_minutes": 7200,
        "config": {
            "overlap_days": 14,
            "spreads": [
                {
                    "code": "SPREAD:UST:10Y2Y",
                    "symbol": "UST10Y2Y",
                    "name": "U.S. Treasury 10-year minus 2-year spread",
                    "currency": "USD",
                    "long": "UST:PAR:10Y",
                    "short": "UST:PAR:2Y",
                },
                {
                    "code": "SPREAD:UST:10Y3M",
                    "symbol": "UST10Y3M",
                    "name": "U.S. Treasury 10-year minus 3-month spread",
                    "currency": "USD",
                    "long": "UST:PAR:10Y",
                    "short": "UST:PAR:3M",
                },
                {
                    "code": "SPREAD:EA:10Y2Y",
                    "symbol": "EUR10Y2Y",
                    "name": "Euro area AAA 10-year minus 2-year spread",
                    "currency": "EUR",
                    "long": "ECB:YC10Y",
                    "short": "ECB:YC2Y",
                },
            ],
        },
        "description": "10-year minus 2-year and 10-year minus 3-month spreads of the U.S. Treasury and euro area "
        "curves, calculated by AUREX after each import of their yields. A negative spread is an inverted curve.",
    },
    {
        "code": "cftc-positions",
        "name": "Commitments of Traders",
        "provider": "U.S. Commodity Futures Trading Commission",
        "connector": "cftc_positions",
        "license": "cftc",
        "freshness_class": "delayed",
        "interval_minutes": 240,
        "stale_after_minutes": 2880,
        "config": {"start": "2001-01-01", "overlap_days": 120, "contracts": CFTC_CONTRACTS},
        "description": "Futures positions of large speculators and hedgers in 32 currency, index, interest rate, "
        "energy, metal, agricultural and bitcoin markets since 2001. Published two days or more after the day.",
    },
    {
        "code": "eurostat-macro",
        "name": "European macroeconomic indicators",
        "provider": "Eurostat",
        "connector": "eurostat",
        "license": "eurostat",
        "freshness_class": "historical",
        "interval_minutes": 1440,
        "stale_after_minutes": 60 * 24 * 21,
        "config": {
            "start": "2000-01-01",
            "overlap_days": 800,
            "areas": _EUROSTAT_AREAS,
            "indicators": _EUROSTAT_INDICATORS,
        },
        "description": "Inflation, unemployment and real GDP growth for the euro area, the EU and its six largest "
        "economies including Poland. Figures are revised; every revision is kept.",
    },
    {
        "code": "oecd-macro",
        "name": "OECD macroeconomic indicators",
        "provider": "OECD",
        "connector": "oecd",
        "license": "oecd",
        "freshness_class": "historical",
        "interval_minutes": 1440,
        "stale_after_minutes": 60 * 24 * 21,
        "config": {
            "start": "2000-01-01",
            "overlap_days": 800,
            "areas": _OECD_AREAS,
            "indicators": _OECD_INDICATORS,
        },
        "description": "Inflation, unemployment and real GDP growth for the United States, the United Kingdom, Japan, "
        "Canada, Switzerland, Sweden, Norway and South Korea. Figures are revised; every revision is kept.",
    },
    {
        "code": "ecb-press",
        "name": "ECB press releases and speeches",
        "provider": "European Central Bank",
        "connector": "ecb_press",
        "license": "ecb-website",
        "freshness_class": "delayed",
        "interval_minutes": 60,
        "stale_after_minutes": 2880,
        "description": "Titles and links from the ECB press feed, polled hourly.",
    },
    {
        "code": "sec-index",
        "name": "SEC EDGAR company index",
        "provider": "U.S. Securities and Exchange Commission",
        "connector": "sec_index",
        "license": "sec-edgar",
        "freshness_class": "historical",
        "interval_minutes": 10080,
        "stale_after_minutes": 60 * 24 * 21,
        "description": "Companies that file with the SEC and their tickers. Price data is not part of EDGAR.",
    },
    {
        "code": "sec-companies",
        "name": "SEC EDGAR filings and reported facts",
        "provider": "U.S. Securities and Exchange Commission",
        "connector": "sec_company",
        "license": "sec-edgar",
        "freshness_class": "delayed",
        "interval_minutes": 720,
        "stale_after_minutes": 4320,
        "config": {
            "max_filings": 40,
            "max_bodies": 3,
            "default_ciks": [
                "0000320193",
                "0000789019",
                "0001045810",
                "0001018724",
                "0001652044",
                "0001326801",
                "0001318605",
                "0000019617",
                "0002115436",
                "0000200406",
            ],
            "successors": SUCCESSORS,
        },
        "description": "Filings (10-K, 10-Q, 8-K) and XBRL facts for tracked companies, per company.",
    },
    {
        "code": "sec-insiders",
        "name": "SEC EDGAR insider transactions",
        "provider": "U.S. Securities and Exchange Commission",
        "connector": "sec_insiders",
        "license": "sec-edgar",
        "freshness_class": "delayed",
        "interval_minutes": 720,
        "stale_after_minutes": 4320,
        "config": {"days": 365, "max_new": 200, "successors": SUCCESSORS},
        "description": "Trades in a company's shares reported by its directors, officers and large owners on Form 4, "
        "for tracked companies, per company. Derivatives are not included.",
    },
]


def seed(session: Session) -> None:
    licenses: dict[str, LicenseRecord] = {}
    for spec in LICENSES:
        row = session.scalar(select(LicenseRecord).where(LicenseRecord.code == spec["code"]))
        if row is None:
            row = LicenseRecord(**spec)
            session.add(row)
        else:
            for key in ("attribution", "terms_url", "notes"):
                setattr(row, key, spec.get(key, ""))
        licenses[spec["code"]] = row
    session.flush()
    for spec in DATASETS:
        spec = dict(spec)
        license_code = spec.pop("license")
        row = session.scalar(select(Dataset).where(Dataset.code == spec["code"]))
        if row is None:
            session.add(Dataset(license_id=licenses[license_code].id, **spec))
        else:  # operator changes to enabled, schedule and tracked companies are kept
            row.name, row.description = spec["name"], spec.get("description", "")
            config = spec.get("config", {})
            owned = {key: config[key] for key in CATALOG_OWNED if key in config}
            row.config = {**config, **row.config, **owned}
    session.flush()
