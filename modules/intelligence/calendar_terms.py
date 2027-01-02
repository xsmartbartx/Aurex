"""Which events of the calendar a text names: "the next Fed decision", "U.S. CPI", "the last 10-year auction".

The offline engine reads questions with it, and a model's tool call its ``about`` argument.
"""

import re
from dataclasses import dataclass
from datetime import date

from core.types import utcnow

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


@dataclass(frozen=True)
class Named:
    topics: tuple[str, ...]  # topics of the calendar, in the order of the text
    auctions: bool  # Treasury auctions are named
    rest: str  # the text without the words that name events

    @property
    def securities(self) -> tuple[str, ...]:
        return tuple(t for t in self.topics if t.partition("-")[0] in ("note", "bond", "bill", "tips", "frn", "cmb"))


def named(text: str) -> Named:
    """The events a text names. A figure of both economies means both, unless the text names one of them."""
    american, european = bool(_UNITED_STATES.search(text)), bool(_EURO_AREA.search(text))
    rest, topics = text, []
    auctions = _AUCTION.search(text) is not None
    if auctions:
        topics += _securities(text)
        for words in (_AUCTION, _LINKERS, _FLOATERS, _TERM):
            rest = words.sub(" ", rest)
    for pattern, us, ea in _TERMS:
        rest, count = re.subn(rf"(?i)(?<![\w-])(?:{pattern})(?![\w-])", " ", rest)
        if not count:
            continue
        both = american == european or not (us and ea)
        topics += [*(us if both or american else ()), *(ea if both or european else ())]
    if topics or auctions:
        rest = _EURO_AREA.sub(" ", _UNITED_STATES.sub(" ", _NOISE.sub(" ", rest)))
    return Named(tuple(dict.fromkeys(topics)), auctions, rest)


def _securities(text: str) -> list[str]:
    found = []
    linked, floating = _LINKERS.search(text) is not None, _FLOATERS.search(text) is not None
    for number, unit in _TERM.findall(text):
        size = int(number) if number.isdigit() else _WORDS[number.lower()]
        if unit[0] in "wW":
            found.append(f"bill-{size}w")
        elif linked:
            found.append(f"tips-{size}y")
        elif floating:
            found.append(f"frn-{size}y")
        elif size in _YEARS:
            found.append(f"{_YEARS[size]}-{size}y")
    return found or (["frn-2y"] if floating else [])


@dataclass(frozen=True)
class Question:
    """What a question wants from the calendar."""

    named: Named
    ahead: bool  # it asks what comes
    results: bool  # it asks how auctions went
    days: int  # how far ahead to look

    @property
    def asked(self) -> bool:
        return self.ahead or self.results


def read(question: str, today: date | None = None) -> Question:
    what, lowered = named(question), question.lower()
    agenda = _AGENDA.search(lowered) is not None
    when = _ASKS_WHEN.search(lowered) is not None or _ASKS_WHEN_DOES.search(lowered) is not None
    ahead = agenda or (when and bool(what.topics or what.auctions))
    if re.search(r"\b(?:today|tomorrow)\b", lowered):
        days = 2
    elif re.search(r"\b(?:this|coming) week\b", lowered):
        days = 7
    elif "next week" in lowered:
        days = 13 - (today or utcnow().date()).weekday()  # until its Sunday
    elif "month" in lowered:
        days = 31
    else:
        days = 365 if what.topics or what.auctions else 14
    # "When is the next auction" is about a date, "how did the last auction go" about its result.
    results = what.auctions and (not ahead or re.search(r"\b(?:last|latest|recent|results?)\b", lowered) is not None)
    return Question(what, ahead, results, days)
