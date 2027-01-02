"""The offline evidence engine: answers without a language model.

It plans with fixed rules, calls the same tools as a model would and writes each statement from a
template bound to one or more evidence items. It cannot reason beyond its templates, and it says so; in
exchange nothing leaves the deployment and every statement is checkable by construction.
"""

import re
from typing import Any

from core.filings import ITEMS
from modules.analysis.engine import Draft, RunContext
from modules.intelligence import calendar_terms

Statement = tuple[str, list[str], bool]

_STOP = {
    "I",
    "A",
    "AN",
    "THE",
    "WHAT",
    "HOW",
    "WHY",
    "WHICH",
    "WHO",
    "WHEN",
    "IS",
    "ARE",
    "DOES",
    "DO",
    "COMPARE",
    "SHOW",
    "GIVE",
    "TELL",
    "AND",
    "OR",
    "VS",
    "VERSUS",
    "ON",
    "IN",
    "OF",
    "FOR",
    "TO",
    "WITH",
    "ABOUT",
    "IT",
    "ITS",
    "THEIR",
    "EU",
    "US",
    "USA",
    "AI",
    "FY",
    "Q1",
    "Q2",
    "Q3",
    "Q4",
    "ECB",
    "GDP",
    "HICP",
    "CEO",
    "CFO",
    "SEC",
    "ETF",
    "FX",
    "YTD",
    "FCF",
    "ROE",
    "EPS",
    "DEMO",
    "AUREX",
    "PLEASE",
    "CAN",
    "COULD",
    "MY",
    "ME",
    "DATA",
    "CURRENT",
    "MISSING",
    "LATEST",
    "SUMMARIZE",
    "ANALYZE",
    "EXPLAIN",
    "DESCRIBE",
    "LIST",
    "FIND",
    "SPECULATIVE",
    "SPECULATORS",
    "POSITION",
    "POSITIONS",
    "POSITIONING",
    "FUTURES",
    "NET",
    "INSIDER",
    "INSIDERS",
    "DIRECTORS",
    "OFFICERS",
    "EXECUTIVES",
    "FORM",
}
_MACRO = [
    (r"deposit facility|policy rate|ecb rate|interest rates?|rate (?:cut|hike)|monetary policy", "ECBDFR"),
    (r"refinanc", "ECBMRR"),
    (r"inflation|hicp|consumer prices", "EAHICP"),
    (r"\bgdp\b|economic growth", "EAGDP"),
    (r"yield|bund|10-year|ten-year", "EUR10Y"),
    (r"€str|estr|overnight rate", "ESTR"),
    (r"dollar|\busd\b", "EURUSD"),
    (r"zloty|\bpln\b", "EURPLN"),
    (r"sterling|pound|\bgbp\b", "EURGBP"),
    (r"\byen\b|\bjpy\b", "EURJPY"),
    (r"swiss franc|\bchf\b", "EURCHF"),
]
# A question about positions, and the futures market it names.
_POSITIONS = re.compile(r"\bposition(?:s|ed|ing)?\b|speculat|\bnet (?:long|short)\b|\bcftc\b|commitments? of traders")
_FUTURES = [
    (r"\beuro?s?\b", "EUR"),
    (r"\byen\b|\bjpy\b", "JPY"),
    (r"sterling|\bpounds?\b|\bgbp\b", "GBP"),
    (r"swiss franc|\bchf\b", "CHF"),
    (r"canadian dollar|\bcad\b", "CAD"),
    (r"australian dollar|\baud\b", "AUD"),
    (r"mexican peso|\bmxn\b", "MXN"),
    (r"dollar index", "USDX"),
    (r"s&p|\bsp ?500\b", "SP500"),
    (r"nasdaq", "NASDAQ"),
    (r"\brussell\b", "RUSSELL"),
    (r"\bvix\b", "VIX"),
    (r"\bsofr\b", "SOFR"),
    (r"\boil\b|crude|\bwti\b", "WTI"),
    (r"natural gas", "NATGAS"),
    (r"gasoline|\brbob\b", "GASOLINE"),
    (r"\bgold\b", "GOLD"),
    (r"\bsilver\b", "SILVER"),
    (r"\bcopper\b", "COPPER"),
    (r"\bplatinum\b", "PLATINUM"),
    (r"\bcorn\b", "CORN"),
    (r"\bwheat\b", "WHEAT"),
    (r"soybean", "SOYBEANS"),
    (r"\bsugar\b", "SUGAR"),
    (r"\bcoffee\b", "COFFEE"),
    (r"\bcattle\b", "CATTLE"),
    (r"bitcoin|\bbtc\b", "BTC"),
]
# Markets with reports that are not in the data. Their names hold those of others: heating oil is not crude oil.
_OTHER_FUTURES = re.compile(
    r"\b(?:(?:heating|fuel|gas|palm|canola|soy(?:bean|a)?) ?oil|brent(?: crude)?(?: oil)?|soy(?:bean|a)? ?meal"
    r"|feeder cattle|lean hogs?|palladium|cocoa|cotton|ether(?:eum)?)\b"
)
# Treasury futures are named by maturity. "10-year" counts when it names a note or bond ("2- and 10-year Treasury
# notes", "the Treasury 10-year"), not when it is a period ("over the last 10 years", "a 10-year high").
_NUMBER, _YEAR = r"\b(?:\d+|two|five|ten|thirty)", r"[ -]?(?:year|yr|y)\b"
_DEBT = r"(?:u\.?s\.? )?(?:treasur|t-|notes?\b|bonds?\b|futures\b)"
_MATURITIES = re.compile(
    rf"(?:{_NUMBER}(?:{_YEAR}|-)?(?:,? and |,? or |, |/| & ))*{_NUMBER}{_YEAR}(?= {_DEBT})"
    rf"|(?<=treasury ){_NUMBER}{_YEAR}"
)
_BY_MATURITY = {
    "2": "UST2Y", "two": "UST2Y", "5": "UST5Y", "five": "UST5Y",
    "10": "UST10Y", "ten": "UST10Y", "30": "USTBOND", "thirty": "USTBOND",
}  # fmt: skip


def _named_futures(question: str) -> tuple[list[str], list[str]]:
    """The markets a question names: the keys of those in the data and the names of those that are not."""
    listed = _OTHER_FUTURES.sub(" ", question)
    markets = [key for pattern, key in _FUTURES if re.search(pattern, listed)] + _treasury_futures(listed)
    return markets, list(dict.fromkeys(_OTHER_FUTURES.findall(question)))


def _treasury_futures(question: str) -> list[str]:
    """The Treasury futures a question names. Without a maturity or a kind it means the 10-year note, the benchmark."""
    # The "Ultra 10-year" note is another contract, which is not in the data.
    question = re.sub(rf"\bultra (?:10|ten){_YEAR}(?: treasury)?(?: (?:t-)?notes?\b)?", " ", question)
    rest, ultra = re.subn(r"\bultra (?:u\.?s\.? )?(?:treasury |t-)?bonds?\b", " ", question)
    named = [n for phrase in _MATURITIES.findall(rest) for n in re.findall(_NUMBER, phrase)]
    found = [_BY_MATURITY[n] for n in named if n in _BY_MATURITY]
    if not named and re.search(r"\b(?:treasury |t-)bonds?\b", rest):
        found.append("USTBOND")
    if ultra:
        found.append("USTULTRA")
    return found or (["UST10Y"] if not named and "treasur" in rest else [])


# A question about the trades of insiders. In it "sales" are theirs, not the company's revenue.
_INSIDERS = re.compile(
    r"\binsiders?\b|\bform 4\b|"
    r"\b(?:directors?|officers?|executives?|ceo|cfo)\s(?:\w+\s){0,3}(?:buy|buying|bought|sell|selling|sold)\b"
)
_TOPICS = [
    ("growth", r"revenue|sales|growth|grow|top line", ["revenue", "revenue_growth"]),
    ("cash", r"cash|flow|fcf|capex|liquidity", ["operating_cash_flow", "free_cash_flow", "fcf_margin", "cash"]),
    (
        "debt",
        r"debt|leverage|borrow|interest|rates?|coverage|balance sheet|solvency",
        ["total_debt", "debt_to_equity", "net_debt", "interest_coverage"],
    ),
    (
        "margin",
        r"margin|profit|earning|income|return on",
        ["net_income", "operating_margin", "net_margin", "return_on_equity"],
    ),
]
_GRAPH_STARTS = [
    (r"inflation|hicp", "Euro area inflation (HICP)"),
    (r"deposit facility|policy rate|ecb rate", "ECB deposit facility rate"),
    (r"10.?year|long.?term yield", "Euro area 10-year government yield"),
    (r"financing cost|borrowing cost", "Corporate financing costs"),
    (r"monetary policy|ecb decision|rate (?:hike|cut|increase|decrease)", "ECB monetary policy decision"),
]
_QUESTION_WORDS = {
    "say",
    "says",
    "said",
    "about",
    "documents",
    "document",
    "files",
    "notes",
    "uploads",
    "our",
    "my",
    "does",
    "did",
    "what",
    "which",
    "there",
    "any",
    "this",
    "that",
    "these",
    "those",
    "from",
    "into",
    "compare",
    "between",
    "over",
    "last",
    "year",
    "years",
}
_DEFAULT = ["revenue", "revenue_growth", "net_margin", "free_cash_flow", "debt_to_equity", "interest_coverage"]
_RANGE = [
    (r"10.?year|decade", "10Y"),
    (r"5.?year|five.?year", "5Y"),
    (r"3.?year|three.?year", "3Y"),
    (r"6.?month|half.?year", "6M"),
    (r"3.?month|quarter", "3M"),
    (r"1.?month|\bmonth\b", "1M"),
]
# The term of a security, such as "10-year" in "the 10-year Treasury yield", is not a period to look back over.
_MATURITY = re.compile(
    r"\b(?:\d+|two|three|five|seven|ten|twenty|thirty)[ -]?(?:year|yr|y|month)\b"
    r"(?=(?:[ ,]+(?:and|or|vs|versus|minus|to|the|u\.?s\.?|german|euro|area|government|sovereign|aaa|constant|maturity"
    r"|spot|par|real|breakeven|inflation|treasury|\d+[ -]?(?:year|yr|y|month)))*"
    r"[ ,]+(?:yields?|rates?(?! of return)|spreads?|notes?|bonds?|bills?|bunds?|gilts?|tips|frns?|treasur(?:y|ies)"
    r"|auctions?|spot))"
)


def _span(question: str) -> str:
    """The period a question asks about: a year when it names none."""
    text = _MATURITY.sub(" ", question.lower())
    return next((code for pattern, code in _RANGE if re.search(pattern, text)), "1Y")


# What a question asks about a company's filings: a topic of them, one item of Form 8-K or, last, anything.
_FILINGS = [
    (
        r"\bwho (?:owns|holds)\b|\b(?:large(?:st)?|big(?:gest)?|major|main|top|principal|institutional) "
        r"(?:share ?|stock ?)?(?:holders?|owners?|investors?)\b|\bownership\b|\b(?:schedule )?13[dg]\b|\bactivists?\b",
        "owners",
    ),
    (
        r"\b(?:when|what day|which day) (?:do|does|did|will|is|are|was|were)\b.*\b(?:results|earnings|report)\b"
        r"|\b(?:results|earnings) (?:dates?|days?|calendar|season)\b"
        r"|\b(?:who|companies) (?:has |have )?(?:report|publish|announc)\w* (?:results|earnings)\b",
        "results",
    ),
    (
        r"\b(?:new|chang\w+|leav\w+|left|resign\w*|depart\w*|appoint\w*|replac\w+|step\w* down)\b.*"
        r"\b(?:ceo|cfo|chief|directors?|officers?|management|executives?|board)\b"
        r"|\b(?:ceo|cfo|chief \w+ officer|directors?|management|board)\b.*"
        r"\b(?:chang\w+|leav\w+|left|resign\w*|depart\w*|appoint\w*|replac\w+|step\w* down)\b",
        "management",
    ),
    (r"\bwarning signs?\b|\bred flags?\b|\blate (?:filings?|reports?)\b", "warnings"),
    (r"\bcyber\w*|\bdata breach\w*|\bhack(?:ed|ers?|ing)?\b", "1.05"),
    (r"\bauditors?\b", "4.01"),
    (r"\brestate\w*", "4.02"),
    (r"\bimpairments?\b", "2.06"),
    (r"\bbankrupt\w*", "1.03"),
    (r"\bdelist\w*", "3.01"),
    (
        r"\bacqui(?:red?|res|ring|sitions?)\b|\bmergers?\b|\btakeovers?\b|\btender offers?\b|\bmaterial agree\w+",
        "deals",
    ),
    (r"\b(?:shareholder|proxy) (?:votes?|voting|meetings?|proposals?|statements?)\b|\bannual meeting\b", "votes"),
    (r"\bprospectus\b|\bshare offerings?\b|\b(?:issued|sold) (?:new )?(?:debt|bonds?|shares)\b", "financing"),
    (r"\b(?:latest|recent|new|last|any) (?:sec )?filings?\b|\bwhat (?:did|has|have)\b.*\bfiled?\b|\b8-?k\b", None),
]
# It also asks what the company writes, which the list of filings does not tell.
_WRITES = re.compile(
    r"\b(?:says?|said|describ\w+|expla\w+|discuss\w*|mention\w*|risks?|strateg\w+|why|how|a?effects?)\b"
)
# A verb that opens a question is not a part of the name after it. An adjective after it is not a name: "Are European".
_OPENS = re.compile(r"(?:Does|Did|Has|Have|Had|Was|Were|Will|Are|Can|Could|Compare|Any)(?:\s|$)")
_OF_A_PLACE = re.compile(r"\w+(?:an|ish|ese|ern)|French|Dutch|Swiss|Greek")
_NAME = r"[A-Z][A-Za-z]*[a-z]{2,}"  # one word of a name, such as "Apple" or "JPMorgan"
# Words of such a question that could be taken for a company.
_FILING_NOISE = re.compile(r"\b(?:CEO|CFO|COO|SEC|8-?K|10-?[KQ]|13[DG]|[Ss]chedule|[Ff]orm)\b")


def _filing_kinds(question: str) -> list[str | None]:
    """At most two things asked about filings; "the latest filings" only when nothing more exact is asked."""
    found = [kind for pattern, kind in _FILINGS if re.search(pattern, question)]
    return [kind for kind in found if kind][:2] or found[:1]


def _without_dates(question: str) -> str:
    """A question without the parts that ask when results come. "How high are its earnings" is another question."""
    asks = next(pattern for pattern, kind in _FILINGS if kind == "results")
    parts = re.split(r"[?;!]|(?=\b(?:how|what|which|where|why|who|when|show|give|compare)\b)", question)
    return " ".join(re.sub(r"\b(?:earnings|results)\b", " ", p) if re.search(asks, p) else p for p in parts)


def _filing_input(kind: str | None) -> dict[str, str | None]:
    return {"item": kind} if kind in ITEMS else {"topic": kind}


def _money(value: float, unit: str) -> str:
    prefix = f"{unit} " if unit and len(unit) == 3 and unit.isalpha() else ""
    size = abs(value)
    if size >= 1e9:
        return f"{prefix}{value / 1e9:.2f} billion"
    if size >= 1e6:
        return f"{prefix}{value / 1e6:.1f} million"
    return f"{prefix}{value:,.0f}"


def _fmt(value: float, unit: str) -> str:
    if unit == "percent":
        return f"{value:.1f}%"
    if unit == "ratio":
        return f"{value:.2f}x"
    if unit == "correlation":
        return f"{value:.2f}"
    if unit == "percentage points":
        return f"{value:+.2f} percentage points"
    if len(unit) == 3 and unit.isalpha():
        return _money(value, unit)
    return f"{value:,.4f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else "")


def _level(value: float, unit: str) -> str:
    """The value of a series. Interest rates move in quarters of a point, so 2.75% must not become 2.8%."""
    if unit != "percent":
        return _fmt(value, unit)
    text = f"{value:.2f}"
    return f"{text[:-1] if text.endswith('0') else text}%"


def _percent(value: float) -> str:
    """A stake, with the two decimals that owners report."""
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def _demand(value: float, unit: str) -> str:
    return f"{value:.1f}%" if unit == "percent" else f"{value:.2f}"


# Sections that answer a question which names no company or instrument.
_STANDALONE = (
    "Impact paths",
    "Portfolio",
    "Theses",
    "Insider trades in the tracked companies",
    "Filings of the tracked companies",
    "Coming up",
    "Treasury auctions",
)
# What an event would do is a question for the impact graph, its date is not.
_EFFECTS = re.compile(r"\b(?:affect|impact|effect|influence|mean for|consequence|happens? to|transmi|scenario)")


class OfflineEngine:
    name = "offline"
    model_id = "aurex-offline-1"
    external = False

    def draft(self, run: RunContext) -> Draft:
        question = run.question
        lowered = question.lower()
        available = {tool.name for tool in run.tools}
        sections: list[tuple[str, list[Statement]]] = []
        steps = 0

        def call(name: str, **kwargs: Any) -> dict[str, Any]:
            nonlocal steps
            if name not in available:
                return {}
            steps += 1
            return run.call(name, kwargs)

        dates = calendar_terms.read(question) if "upcoming_events" in available else None
        on_calendar = dates is not None and dates.asked
        if run.agent.name == "data_quality":
            sections.append(("Dataset status", self._datasets(call("dataset_status"))))
        for name, heading in (
            ("portfolio_overview", "Portfolio"),
            ("thesis_status", "Theses"),
            ("impact_paths", "Impact paths"),
        ):
            if name == "impact_paths" and on_calendar and not _EFFECTS.search(lowered):
                continue
            if name in available and name in run.agent.tools:
                result = call(name, **self._extra_input(name, run))
                statements = [(s["text"], s["evidence"], False) for s in result.get("statements", [])]
                if statements:
                    sections.append((heading, statements))

        if on_calendar:
            about = question if dates.named.topics or dates.named.auctions else None
            if dates.ahead:
                sections.append(("Coming up", self._events(call("upcoming_events", about=about, period=dates.period))))
            if dates.results:
                security = question if dates.named.securities or dates.named.groups else None
                sections.append(("Treasury auctions", self._auctions(call("auction_results", security=security))))
        # The words that name events are not names of companies or indicators.
        may_file = "company_filings" in available
        text = dates.named.rest if on_calendar else question
        subjects, unmatched = self._subjects(run, call, _FILING_NOISE.sub(" ", text) if may_file else text)
        # A rate or a currency has no filings. Next to dates, filings are only meant when a company is named.
        if (subjects or on_calendar) and not any(subject["has_issuer"] for subject in subjects):
            may_file = False
        insider = "insider_trades" in available and _INSIDERS.search(lowered) is not None
        filed = _filing_kinds(text.lower()) if may_file else []
        topic = re.sub(r"\bsales\b|\binterest(?:ed)? in\b", " ", lowered) if insider else lowered
        if "results" in filed:
            topic = _without_dates(topic)
        wanted = [items for _, pattern, items in _TOPICS if re.search(pattern, topic)]
        # Insiders or filings alone are asked about: the answer is those, without the figures of every company answer.
        only_insiders = (insider or bool(filed)) and not wanted
        metrics = list(dict.fromkeys(m for group in wanted for m in group)) or _DEFAULT
        span = _span(question)

        compared: dict[str, dict[str, dict[str, Any]]] = {}
        for subject in subjects:
            statements: list[Statement] = []
            if insider and (subject["has_issuer"] or only_insiders):
                statements += self._insiders(call("insider_trades", company=subject["symbol"], range=span))
            for kind in filed if subject["has_issuer"] or only_insiders else ():
                result = call("company_filings", company=subject["symbol"], range=span, **_filing_input(kind))
                statements += self._filings(result, kind)
            if subject["has_issuer"] and not only_insiders:
                result = call("get_fundamentals", company=subject["symbol"], years=2)
                statements += self._fundamentals(result, metrics, compared)
            if subject["has_price_data"] and not (only_insiders and subject["has_issuer"]):
                statements += self._series(call("get_series", symbol=subject["symbol"], range=span))
            if statements:
                sections.append((subject["name"], statements))

        if insider and not subjects and not unmatched:
            ranking = self._insider_ranking(call("insider_trades", range=span))
            if ranking:
                sections.append(("Insider trades in the tracked companies", ranking))

        if filed and not subjects and not unmatched:
            latest = [
                statement
                for kind in filed
                for statement in self._filings(call("company_filings", range=span, **_filing_input(kind)), kind)
            ]
            if latest:
                sections.append(("Filings of the tracked companies", latest))

        if len(compared) >= 2:
            sections.append(("Comparison, latest fiscal year", self._comparison(compared, metrics)))
        priced = [s["symbol"] for s in subjects if s["has_price_data"]]
        if len(priced) >= 2 and re.search(r"correlat|co-?move|relationship|together", lowered):
            result = call("correlation", symbols=priced, range=span)
            pairs = [
                (
                    f"Correlation of returns between {p['a']} and {p['b']} over {result['range']} was "
                    f"{_fmt(p['value'], 'correlation')}.",
                    [p["id"]],
                    False,
                )
                for p in result.get("pairs", [])
            ]
            if pairs:
                sections.append(("Co-movement", pairs))

        documents: list[Statement] = []
        targets = [s["symbol"] for s in subjects if s["has_issuer"]] or [None]
        own = re.search(r"\b(?:my|our)\s+(?:own\s+)?(?:documents?|files?|notes?|memos?|uploads?|research)\b", lowered)
        terms = (
            " ".join(
                w
                for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", question)
                if w.upper() not in _STOP and w.lower() not in _QUESTION_WORDS
            )
            or question
        )
        # A question about a named company that is not in the data is not answered from other companies' filings.
        elsewhere = (only_insiders and not (filed and _WRITES.search(lowered))) or (on_calendar and not subjects)
        if (elsewhere or (unmatched and not subjects)) and not own:
            targets = []
        for target in targets[:3]:
            result = call("search_documents", query=terms, company=target, source="organization" if own else "all")
            for passage in result.get("passages", [])[: 3 if target else 4]:
                excerpt = passage["text"][:320].rsplit(" ", 1)[0] if len(passage["text"]) > 320 else passage["text"]
                documents.append(
                    (
                        f"{passage['document']} ({passage['location']}, published "
                        f"{passage['published']}) states: “{excerpt}”",
                        [passage["id"]],
                        False,
                    )
                )
        if documents:
            sections.append(("What the documents say", documents))

        gaps = []
        if unmatched:
            names = ", ".join(f"'{name}'" for name in unmatched[:4])
            gaps.append(f"{names} could not be matched to any company, instrument or indicator in the loaded data.")
        if not subjects and not any(heading in _STANDALONE for heading, _ in sections):
            gaps.append(
                "No company, instrument or indicator in the question could be matched to loaded data"
                + ("; the answer draws on document search only." if sections else ".")
            )
        gaps.append(
            "This answer was assembled by the offline evidence engine from fixed templates. It reports "
            "what the data shows and does not interpret it. Configure a language model for written analysis."
        )
        return Draft(
            title=question[:120], sections=[s for s in sections if s[1]], gaps=gaps, steps=steps, model_id=self.model_id
        )

    # --- planning ---------------------------------------------------------------------------------

    @staticmethod
    def _extra_input(name: str, run: RunContext) -> dict[str, Any]:
        if name == "impact_paths":
            lowered = run.question.lower()
            start = run.context.get("node") or next(
                (node for pattern, node in _GRAPH_STARTS if re.search(pattern, lowered)), "ECB monetary policy decision"
            )
            falls = re.search(r"\b(cut|lower|fall|falls|drop|decline|ease|easing)\b", lowered)
            return {"start": start, "direction": "falls" if falls else "rises"}
        if name == "portfolio_overview":
            return {"portfolio": run.context.get("portfolio")}
        return {"thesis": run.context.get("thesis")}

    def _subjects(self, run: RunContext, call, text: str) -> tuple[list[dict[str, Any]], list[str]]:
        question = text.replace("/", "")
        candidates: list[str] = []
        if run.context.get("symbol"):
            candidates.append(str(run.context["symbol"]))
        lowered = text.lower()
        missing: list[str] = []
        if _POSITIONS.search(lowered):
            markets, missing = _named_futures(lowered)
            candidates += [f"COT.{key}" for key in markets]
        candidates += re.findall(r"\b[A-Z][A-Z0-9]{1,9}(?:\.[A-Z]{1,5})?\b", question)
        for words in re.findall(rf"\b{_NAME}(?:\s{_NAME}){{0,2}}\b", question):
            opened = _OPENS.match(words)  # "Has Tesla" asks about Tesla, and "Has" alone is not Hasbro (HAS)
            name = words[opened.end() :] if opened else words
            if name and not (opened and _OF_A_PLACE.fullmatch(name)):
                candidates.append(name)
        for pattern, symbol in _MACRO:
            if re.search(pattern, lowered):
                candidates.append(symbol)
        found: dict[str, dict[str, Any]] = {}
        unmatched = list(missing)
        candidates = [c for c in candidates if not any(c.lower() in name for name in missing)]
        for candidate in list(dict.fromkeys(candidates))[:10]:
            if candidate.upper() in _STOP or candidate.split()[0].upper() in _STOP or len(found) >= 4:
                continue
            hit = False
            for match in call("find_companies", query=candidate).get("matches", []):
                symbol, name = match["symbol"], match["name"].lower()
                exact = symbol == candidate.upper() or symbol.startswith(candidate.upper() + ".")
                named = re.search(rf"\b{re.escape(candidate.lower())}\b", name) is not None and len(candidate) > 3
                # "Exxon" is the first part of "ExxonMobil".
                named = named or (
                    len(candidate) > 3 and re.search(rf"\b{re.escape(candidate)}(?=[A-Z])", match["name"]) is not None
                )
                if exact or named:
                    found.setdefault(symbol, match)
                    hit = True
                    break
            if not hit and candidate[:1].isupper() and len(candidate) > 3:
                unmatched.append(candidate)
        covered = " ".join(m["name"].lower() + " " + m["symbol"].lower() for m in found.values())
        return list(found.values()), [u for u in unmatched if u.lower() not in covered]

    # --- composition ------------------------------------------------------------------------------

    @staticmethod
    def _fundamentals(result: dict[str, Any], metrics: list[str], compared: dict) -> list[Statement]:
        years = result.get("fiscal_years") or []
        if not years:
            return []
        latest = years[0]
        fy = latest["fiscal_year"]
        values = {r["item"]: r for r in latest["reported"]} | {r["ratio"]: r for r in latest["calculated"]}
        compared[result["company"]] = values
        out: list[Statement] = []
        for metric in metrics:
            row = values.get(metric)
            if row is None:
                continue
            out.append((f"{row['label']} in fiscal {fy} was {_fmt(row['value'], row['unit'])}.", [row["id"]], False))
        if len(years) > 1:
            previous = {r["item"]: r for r in years[1]["reported"]}
            for metric in ("revenue", "net_income"):
                if metric in values and metric in previous and metric in metrics:
                    out.append(
                        (
                            f"{values[metric]['label']} in fiscal {years[1]['fiscal_year']} was "
                            f"{_fmt(previous[metric]['value'], previous[metric]['unit'])}.",
                            [previous[metric]["id"]],
                            False,
                        )
                    )
        return out

    @staticmethod
    def _series(result: dict[str, Any]) -> list[Statement]:
        evidence = result.get("evidence") or []
        if not evidence:
            return []
        by = {e["measure"]: e for e in evidence}
        last = by["latest value"]
        level = _level(last["value"], last["unit"])
        out: list[Statement] = [
            (f"{result['name']} ({result['symbol']}) stood at {level} on {last['date']}.", [last["id"]], False)
        ]
        for measure, item in by.items():
            if measure == "latest value":
                continue
            shown = _level if measure.startswith(("High", "Low")) else _fmt
            out.append((f"{measure}: {shown(item['value'], item['unit'])}.", [item["id"]], False))
        return out

    @staticmethod
    def _insider_side(side: str, row: dict[str, Any], span: str) -> str:
        if not row["trades"]:
            return f"Insiders reported no {side} over {span}."
        by = f"{row['trades']} {'trade' if row['trades'] == 1 else 'trades'}"
        by += f" by {row['people']} {'insider' if row['people'] == 1 else 'insiders'}"
        if row["value"] is None:
            return f"Insiders reported {side} in {by} over {span}; a trade without a price leaves the total open."
        plans = ""
        if side == "sales" and row["planned_share"]:
            plans = f", {row['planned_share']:.0f}% of it under plans set up in advance"
        return f"Insiders reported {side} of {_money(row['value'], row['unit'])} over {span}, in {by}{plans}."

    @classmethod
    def _insiders(cls, result: dict[str, Any]) -> list[Statement]:
        out: list[Statement] = []
        for company in result.get("companies", []):
            for side in ("purchases", "sales"):
                out.append((cls._insider_side(side, company[side], result["range"]), [company[side]["id"]], False))
            for side, who in (("purchases", "Largest buyer"), ("sales", "Largest seller")):
                top = next((p for p in company["people"] if p["side"] == side), None)
                if top and company[side]["people"] > 1:
                    worth = _money(top["value"], top["unit"])
                    out.append((f"{who}: {top['name']} ({top['role']}), {worth}.", [top["id"]], False))
            for trade in company["latest"][:3]:
                did = "bought" if trade["kind"] == "purchase" else "sold"
                price = f" at {trade['unit']} {trade['price']:,.2f}" if trade["price"] is not None else ""
                plan = ", under a plan set up in advance" if trade["planned"] else ""
                text = (
                    f"On {trade['traded']} {trade['name']} ({trade['role']}) {did} {trade['shares']:,.0f} shares{price}"
                    f"{plan}. Filed on {trade['filed']}."
                )
                out.append((text, [trade["id"]], False))
        return out

    @staticmethod
    def _insider_ranking(result: dict[str, Any]) -> list[Statement]:
        """How many companies have purchases and which are the largest, then the same for sales."""
        out: list[Statement] = []
        for side, reporting in (result.get("companies_reporting") or {}).items():
            count = f"{reporting['companies'] or 'None'} of the {result['companies_read']} tracked companies"
            verb = "has" if reporting["companies"] == 1 else "have"
            out.append((f"{count} {verb} insider {side} over {result['range']}.", [reporting["id"]], False))
            rows = [c for c in result.get("companies", []) if c[side]["value"]]
            for company in sorted(rows, key=lambda c: -c[side]["value"])[:3]:
                row = company[side]
                by = f"{row['people']} {'person' if row['people'] == 1 else 'people'}"
                worth = _money(row["value"], row["unit"])
                text = f"{company['company']}: insider {side} of {worth} over {result['range']}, by {by}."
                out.append((text, [row["id"]], False))
        return out

    @staticmethod
    def _filings(result: dict[str, Any], kind: str | None) -> list[Statement]:
        """Large owners, or what was filed, or that nothing was."""
        out: list[Statement] = []
        if kind == "owners":
            for stake in result.get("owners") or []:
                when = f" on {stake['held_on']}" if stake["held_on"] else ""
                before = stake["previous_percent"]
                change = f", after {_percent(before)} in the report before" if before is not None else ""
                fell = ", below the 5% from which owners report" if stake["below"] else ""
                named = stake["stakes"] > 1 and stake["share_class"]  # it holds more than one class
                what = "one class of shares" if stake["classes"] > 1 else named or "the shares"
                text = (
                    f"{stake['holder']} held {_percent(stake['percent'])} of {what}{when}{fell}{change}. "
                    f"Filed on {stake['filed']}."
                )
                out.append((text, [stake["id"]], False))
        count = result.get("count")
        if count is None or out:
            return out
        if again := result.get("a_year_ago"):
            text = f"At this time last year the next results of {again['company']} came on {again['filed']}."
            out.append((text, [again["id"]], False))
        if not count["filings"]:
            about = f" about “{result['topic'].lower()}”" if kind else ""
            since = result.get("covered_from")
            period = f"since {since}, the first day read" if since else f"over {result['range']}"
            out.append((f"{count['of']}: no filings{about} {period}.", [count["id"]], False))
        for filing in result["filings"]:
            of = f", for {filing['event_date']}" if filing["event_date"] not in (None, filing["filed"]) else ""
            # The form can come from an owner or a bidder, so the sentence does not say that the company filed it.
            text = f"{filing['company']}, Form {filing['form']} filed on {filing['filed']}{of}: {filing['reports']}."
            out.append((text, [filing["id"]], False))
        return out

    @staticmethod
    def _events(result: dict[str, Any]) -> list[Statement]:
        out: list[Statement] = []
        for event in result.get("events", []):
            about = "" if event["time_announced"] else "about "
            detail = f", {event['detail']}" if event["detail"] else ""
            size = f", {_money(event['offering_usd'], 'USD')}" if event["offering_usd"] else ""
            text = (
                f"{event['title']}{detail}: {event['weekday']} {event['date']}, {about}{event['time_utc']} UTC{size}."
            )
            out.append((text, [event["id"]], False))
            if latest := event["latest"]:
                value = _level(latest["value"], "percent")
                out.append((f"{latest['name']} stood at {value} on {latest['date']}.", [latest["id"]], False))
        return out

    @staticmethod
    def _auctions(result: dict[str, Any]) -> list[Statement]:
        out: list[Statement] = []
        for row in result.get("auctions", []):
            what = f"{row['name']}{', reopened,' if row['reopening'] else ''}"
            size = f" {_money(row['offering'], 'USD')} of the" if row["offering"] else " the"
            text = f"On {row['date']} the Treasury sold{size} {what} at a {row['rate_kind']} of {row['rate']:.3f}%."
            out.append((text, [row["id"]], False))
            for name, label, unit in (
                ("bid_to_cover", "Bid-to-cover", "ratio"),
                ("indirect", "Indirect bidders", "percent"),
            ):
                if row[name] is None:
                    continue
                shown, ids = _demand(row[name], unit), [row["id"]]
                against = ""
                if usual := row["usual"].get(name):
                    ids.append(usual["id"])
                    against = (
                        f", against an average of {_demand(usual['average_of_six_before'], unit)} in the six before"
                    )
                took = "took" if name == "indirect" else "was"
                out.append((f"{label} {took} {shown}{against} ({row['date']}).", ids, False))
        return out

    @staticmethod
    def _comparison(compared: dict[str, dict[str, dict[str, Any]]], metrics: list[str]) -> list[Statement]:
        out: list[Statement] = []
        for metric in metrics:
            rows = [(name, values[metric]) for name, values in compared.items() if metric in values]
            if len(rows) < 2:
                continue
            text = "; ".join(f"{name} {_fmt(row['value'], row['unit'])}" for name, row in rows)
            out.append((f"{rows[0][1]['label']}: {text}.", [row["id"] for _, row in rows], False))
        return out

    @staticmethod
    def _datasets(result: dict[str, Any]) -> list[Statement]:
        out: list[Statement] = []
        for item in result.get("datasets", []):
            if item["status"] == "ok" and not item["quality_flags"]:
                continue
            detail = f" {item['detail']}" if item.get("detail") else ""
            flags = f" The last run flagged {item['quality_flags']} value(s)." if item["quality_flags"] else ""
            status = item["status"].replace("_", " ")
            out.append((f"{item['dataset']} is {status}.{detail}{flags}", [item["id"]], False))
        healthy = [i for i in result.get("datasets", []) if i["status"] == "ok" and not i["quality_flags"]]
        if healthy:
            out.append(
                (
                    f"{len(healthy)} dataset(s) are current with no quality flags in the last run.",
                    [i["id"] for i in healthy][:12],
                    False,
                )
            )
        return out
