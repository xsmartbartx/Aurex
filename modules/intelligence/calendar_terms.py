"""Which events of the calendar a text names: "the next Fed decision", "U.S. CPI", "the last 10-year auction".

The offline engine reads questions with it, and a model's tool call its ``about`` argument.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

# What a text calls an event, and its topics in the United States and in the euro area. The first match takes the
# words, so "Fed minutes" are not also a Fed decision.
_TERMS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        r"(?:fed(?:eral reserve)?|fomc)(?:'s)? (?:meeting )?minutes|minutes of the (?:fed\w*|fomc)",
        ("fomc-minutes",),
        (),
    ),
    (r"fed(?:eral reserve)?(?:'s)? chair\w*|chair of the fed\w*(?: reserve)?", ("fed-chair",), ()),
    (r"beige book", ("beige-book",), ()),
    (r"fomc|fed(?:eral reserve)?(?:'s)?", ("fomc",), ()),
    (r"ecb(?:'s)?|european central bank(?:'s)?|governing council", (), ("ecb",)),
    (r"(?:core )?pce|personal (?:income|spending|consumption)", ("us-pce",), ()),
    (r"ppi|producer prices?", ("us-ppi",), ()),
    (r"import (?:and export )?prices|export prices", ("us-import-prices",), ()),
    (r"cpi|consumer prices?|hicp|inflation", ("us-cpi",), ("ea-hicp-flash", "ea-hicp")),
    (r"jobs?(?: report| data| numbers)?|(?:non-?farm )?payrolls?|employment (?:report|situation)", ("us-jobs",), ()),
    (r"unemployment(?: rate)?|jobless rate", ("us-jobs",), ("ea-unemployment",)),
    (
        r"gdp|gross domestic product|economic growth",
        ("us-gdp-advance", "us-gdp-second", "us-gdp-third"),
        ("ea-gdp-flash", "ea-gdp-second", "ea-gdp"),
    ),
    (r"retail (?:sales|trade)", ("us-retail-sales",), ("ea-retail-trade",)),
    (r"industrial production", ("us-industrial-production",), ("ea-industrial-production",)),
    (r"durable goods(?: orders)?", ("us-durable-goods",), ()),
    (r"factory orders", ("us-factory-orders",), ()),
    (r"housing (?:starts|permits)|building permits", ("us-housing-starts",), ()),
    (r"(?:new )?home sales", ("us-home-sales",), ()),
    (r"construction spending", ("us-construction",), ()),
    (r"wholesale (?:trade|inventories)", ("us-wholesale",), ()),
    (r"business inventories", ("us-business-inventories",), ()),
    (r"consumer credit", ("us-consumer-credit",), ()),
    (r"employment cost(?: index)?", ("us-eci",), ()),
    (r"productivity", ("us-productivity",), ()),
    (r"current account|international transactions", ("us-current-account",), ()),
    (r"(?:international |foreign )?trade (?:balance|deficit|surplus|data|figures)|international trade",
     ("us-trade",), ("ea-trade",)),
)  # fmt: skip
# "US" is a country only in capitals: "tell us when".
_UNITED_STATES = re.compile(r"\bU\.?S\.?(?:A\.?)?(?!\w)|\bAmerica|\bUnited States\b")
_EURO_AREA = re.compile(r"\beuro(?:pean)?[ -]?(?:area|zone|union)?\b|\beurope\b", re.IGNORECASE)

_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "thirteen": 13,
    "twenty": 20, "thirty": 30,
}  # fmt: skip
_TERM = re.compile(rf"\b(\d{{1,2}}|{'|'.join(_WORDS)})[ -]?(year|yr|y|week|wk|w)s?\b", re.IGNORECASE)
_YEARS = {2: "note", 3: "note", 5: "note", 7: "note", 10: "note", 20: "bond", 30: "bond"}
# "The last 5 years" is how far to look back, "the last 5-year auction" a security.
_LOOKBACK = re.compile(
    rf"\b(?:last|past|previous) (?:\d{{1,2}}|{'|'.join(_WORDS)})[ -]?(?:years|yrs|months|weeks)\b", re.IGNORECASE
)
_AUCTION = re.compile(r"\bauction(?:s|ed)?\b", re.IGNORECASE)
_LINKERS = re.compile(r"\btips\b|\binflation[ -](?:protected|linked|indexed)\b", re.IGNORECASE)
_FLOATERS = re.compile(r"\bfrns?\b|\bfloating[ -]rate\b", re.IGNORECASE)

_ASKS_WHEN = re.compile(
    r"\bwhen(?:'s| is| are)\b|\bupcoming\b|\bwhat (?:date|day|time)\b|\bdates? of\b|\bscheduled?\b"
    r"|\bnext\b(?! (?:\d+|few|two|three|five|six|ten|twelve|year|quarter|month|decade)\b)"
)
_ASKS_WHEN_DOES = re.compile(
    r"\bwhen (?:does|do|will)\b.*\b(?:releas|publish|report|announc|decide|meet|speak|vote|auction|sell|come out|due"
    r"|cut|raise|hike|lower|out\b)|\bwhen\b.*\b(?:comes? out|(?:is|are) (?:due|out|released|published|announced))\b"
)
_PERIOD = r"(?:today|tomorrow|(?:this|next|coming) (?:week|month))"
_AGENDA = re.compile(
    r"\bcoming up\b|\b(?:economic|event|release|market) calendar\b|\bon the calendar\b"
    rf"|\b(?:events?|releases?|decisions?|data|statistics)\b[\w ,]*\b{_PERIOD}\b"
    rf"|\b{_PERIOD}(?:'s)?\b[\w ,]*\b(?:events?|releases?|decisions?)\b"
)
# Words of a question about the calendar that could be taken for a company or an indicator.
_NOISE = re.compile(
    r"\b(?:treasur(?:y|ies)|notes?|bonds?|bills?|bid-to-cover|(?:indirect|direct) bidders?|interest rates?"
    r"|policy rates?|rates? (?:decision|cut|hike)|monetary policy|deposit facility|yields?|january|february|march"
    r"|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)


GROUPS = ("note", "bond", "bill", "tips", "frn", "cmb")


@dataclass(frozen=True)
class Named:
    asked: tuple[tuple[str, tuple[str, ...]], ...]  # what the text calls each event, and the topics that answer it
    auctions: bool  # Treasury auctions are named
    groups: tuple[str, ...]  # kinds of securities named without a term, such as "tips"
    rest: str  # the text without the words that name events

    @property
    def topics(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(topic for _, topics in self.asked for topic in topics))

    @property
    def securities(self) -> tuple[str, ...]:
        return tuple(topic for topic in self.topics if topic.partition("-")[0] in GROUPS)


def named(text: str) -> Named:
    """The events a text names. A figure of both economies means both, unless the text names one of them."""
    american, european = bool(_UNITED_STATES.search(text)), bool(_EURO_AREA.search(text))
    rest, groups = text, []
    asked: list[tuple[str, tuple[str, ...]]] = []
    auctions = _AUCTION.search(text) is not None
    if auctions:
        asked += [(f"{name} auction", (topic,)) for topic, name in _securities(text).items()]
        groups = [] if asked else _kinds(text)
        for words in (_AUCTION, _LINKERS, _FLOATERS, _TERM):
            rest = words.sub(" ", rest)
    for pattern, us, ea in _TERMS:
        words = re.compile(rf"(?i)(?<![\w-])(?:{pattern})(?![\w-])")
        found = words.search(rest)
        if not found:
            continue
        rest = words.sub(" ", rest)
        both = american == european or not (us and ea)
        if us and (both or american):
            asked.append((f"{found[0]} (U.S.)" if ea else found[0], us))
        if ea and (both or european):
            asked.append((f"{found[0]} (euro area)" if us else found[0], ea))
    if asked or auctions:
        rest = _EURO_AREA.sub(" ", _UNITED_STATES.sub(" ", _NOISE.sub(" ", rest)))
    return Named(tuple(asked), auctions, tuple(groups), rest)


def _securities(text: str) -> dict[str, str]:
    """The securities a text names with their term: {topic: name}."""
    found = {}
    linked, floating = _LINKERS.search(text) is not None, _FLOATERS.search(text) is not None
    for number, unit in _TERM.findall(_LOOKBACK.sub(" ", text)):
        size = int(number) if number.isdigit() else _WORDS[number.lower()]
        if unit[0] in "wW":
            found[f"bill-{size}w"] = f"{size}-week bill"
        elif linked:
            found[f"tips-{size}y"] = f"{size}-year TIPS"
        elif floating:
            found[f"frn-{size}y"] = f"{size}-year FRN"
        elif size in _YEARS:
            found[f"{_YEARS[size]}-{size}y"] = f"{size}-year {_YEARS[size]}"
    return found or ({"frn-2y": "2-year FRN"} if floating else {})


def _kinds(text: str) -> list[str]:
    found = []
    for kind, words in (("tips", _LINKERS.pattern), ("cmb", r"\bcash management\b")):
        # The noun after the words belongs to them: "inflation-linked notes" are not notes.
        text, named_so = re.subn(rf"(?:{words})(?: (?:notes?|bonds?|bills?))?", " ", text, flags=re.IGNORECASE)
        found += [kind] if named_so else []
    return found + [kind for kind in ("note", "bond", "bill") if re.search(rf"\b{kind}s?\b", text, re.IGNORECASE)]


# The periods a question or a tool call can ask about. Days are those of UTC, and weeks start on Monday.
PERIODS = (
    "today", "tomorrow", "this week", "next week", "this month", "next month", "7 days", "14 days", "31 days",
    "3 months", "year",
)  # fmt: skip


def span(period: str, now: datetime) -> tuple[datetime, datetime, str]:
    """From when to when a period lasts, and what to call it. Nothing before ``now`` is ahead."""
    today = datetime.combine(now.astimezone(UTC).date(), time(0), UTC)
    day = timedelta(days=1)
    monday, first = today - today.weekday() * day, today.replace(day=1)
    next_first = (first + 32 * day).replace(day=1)
    dates = {
        "today": (today, today + day),
        "tomorrow": (today + day, today + 2 * day),
        # At a weekend nothing is left of the week: it means the one about to start as well.
        "this week": (today, monday + (14 if today.weekday() >= 5 else 7) * day),
        "next week": (monday + 7 * day, monday + 14 * day),
        "this month": (today, next_first),
        "next month": (next_first, (next_first + 32 * day).replace(day=1)),
    }
    if period in dates:
        start, end = dates[period]
        return max(start, now), end, period
    days = {"3 months": 92, "year": 365}.get(period) or int(period.split()[0])
    return now, now + days * day, f"the next {period}"


@dataclass(frozen=True)
class Question:
    """What a question wants from the calendar."""

    named: Named
    ahead: bool  # it asks what comes
    results: bool  # it asks how auctions went
    period: str  # how far ahead to look, one of PERIODS

    @property
    def asked(self) -> bool:
        return self.ahead or self.results


def read(question: str) -> Question:
    what, lowered = named(question), question.lower()
    agenda = _AGENDA.search(lowered) is not None
    when = _ASKS_WHEN.search(lowered) is not None or _ASKS_WHEN_DOES.search(lowered) is not None
    ahead = agenda or (when and bool(what.topics or what.auctions))
    period = next((p for p in PERIODS[:6] if re.search(rf"\b{p}\b", lowered)), None)
    if period is None and (coming := re.search(r"\bcoming (week|month)\b", lowered)):
        period = "7 days" if coming[1] == "week" else "31 days"
    if period is None:
        period = "year" if what.topics or what.auctions else "14 days"
    # "When is the next auction" is about a date, "how did the last auction go" about its result.
    results = what.auctions and (not ahead or re.search(r"\b(?:last|latest|recent|results?)\b", lowered) is not None)
    return Question(what, ahead, results, period)
