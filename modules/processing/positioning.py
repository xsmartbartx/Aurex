"""Futures positioning: how large a net position is, how it moved and where it stands in its own range.

A net position in contracts grows with the market, so markets and years are compared on its share of open interest.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from modules.processing.series import value_on

RANGE_DAYS = 1096  # three years
RANGE_LEAST_DAYS = 365  # a shorter history says little about what is usual
WEEK, MONTH = 7, 28


def share(net: float, open_interest: float) -> float | None:
    """A net position in percent of open interest."""
    return net / open_interest * 100 if open_interest > 0 else None


def standing(net: Sequence[tuple[date, float]], open_interest: Sequence[tuple[date, float]]) -> dict[str, Any] | None:
    """The latest net position against its own last three years.

    ``level`` runs from 0, the lowest share of open interest in that time, to 100, the highest. It depends on the
    lowest and highest report only, so it means the same whether reports come once or twice a week. It is empty for a
    market with less than a year of reports.
    """
    if not net:
        return None
    day, value = net[-1]
    held = dict(open_interest)
    shares = [(when, s) for when, v in net if when in held and (s := share(v, held[when])) is not None]
    window = [(when, s) for when, s in shares if when >= day - timedelta(days=RANGE_DAYS)]
    current = window[-1][1] if window and window[-1][0] == day else None
    level = low = high = None
    if current is not None and (day - window[0][0]).days >= RANGE_LEAST_DAYS:
        low, high = min(s for _, s in window), max(s for _, s in window)
        level = (current - low) / (high - low) * 100 if high > low else None
    changes = {}
    for name, days in (("change_week", WEEK), ("change_month", MONTH)):
        earlier = value_on(net, day - timedelta(days=days))
        changes[name] = value - earlier[1] if earlier else None
    return {
        "date": day,
        "net": value,
        "share": current,
        "range_low": low,
        "range_high": high,
        "level": level,
        "range_since": window[0][0] if level is not None else None,
        **changes,
    }
