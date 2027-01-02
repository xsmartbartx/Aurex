"""Auction results: how one compares with the ones before it of the same kind of security."""

from collections.abc import Sequence

RECENT = 6  # the number of earlier auctions results are usually compared with


def recent_average(values: Sequence[float | None], count: int = RECENT) -> list[float | None]:
    """For each value, the average of the ``count`` values before it. None while there are fewer, or one is unknown."""
    out: list[float | None] = []
    for i in range(len(values)):
        before = [v for v in values[max(0, i - count) : i] if v is not None]
        out.append(sum(before) / count if len(before) == count else None)
    return out
